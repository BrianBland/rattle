# SPDX-License-Identifier: Apache-2.0
"""Zero-copy DLPack v0.8 tensor exchange for the Rattle PyTorch example."""

import ctypes
from pathlib import Path
import threading

KDL_CPU = 1

DLPACK_OK = 0
DLPACK_ERR_NULL = 1
DLPACK_ERR_DEVICE = 2
DLPACK_ERR_DTYPE = 3
DLPACK_ERR_LAYOUT = 4
DLPACK_ERR_ALIGNMENT = 5
DLPACK_ERR_ALLOC = 6

_DLPACK_ERROR_MESSAGES = {
    DLPACK_ERR_NULL: "null pointer in DLPack tensor",
    DLPACK_ERR_DEVICE: "DLPack tensor must reside on CPU",
    DLPACK_ERR_DTYPE: "DLPack tensor must have dtype float32 (1 lane)",
    DLPACK_ERR_LAYOUT: "DLPack tensor must be C-contiguous with valid shape and offset",
    DLPACK_ERR_ALIGNMENT: "DLPack tensor data pointer is not 4-byte aligned",
    DLPACK_ERR_ALLOC: "failed to allocate DLPack output buffer",
}


class DLDevice(ctypes.Structure):
    _fields_ = [
        ("device_type", ctypes.c_int32),
        ("device_id", ctypes.c_int32),
    ]


class DLDataType(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_uint8),
        ("bits", ctypes.c_uint8),
        ("lanes", ctypes.c_uint16),
    ]


class DLTensor(ctypes.Structure):
    _fields_ = [
        ("data", ctypes.c_void_p),
        ("device", DLDevice),
        ("ndim", ctypes.c_int32),
        ("dtype", DLDataType),
        ("shape", ctypes.POINTER(ctypes.c_int64)),
        ("strides", ctypes.POINTER(ctypes.c_int64)),
        ("byte_offset", ctypes.c_uint64),
    ]


class DLManagedTensor(ctypes.Structure):
    pass


_DLDeleter = ctypes.CFUNCTYPE(None, ctypes.POINTER(DLManagedTensor))
DLManagedTensor._fields_ = [
    ("dl_tensor", DLTensor),
    ("manager_ctx", ctypes.c_void_p),
    ("deleter", _DLDeleter),
]

_CapsuleDestructor = ctypes.CFUNCTYPE(None, ctypes.c_void_p)

_PyCapsule_New = ctypes.pythonapi.PyCapsule_New
_PyCapsule_New.argtypes = (ctypes.c_void_p, ctypes.c_char_p, _CapsuleDestructor)
_PyCapsule_New.restype = ctypes.py_object

_PyCapsule_GetPointer = ctypes.pythonapi.PyCapsule_GetPointer
_PyCapsule_GetPointer.argtypes = (ctypes.py_object, ctypes.c_char_p)
_PyCapsule_GetPointer.restype = ctypes.c_void_p

_PyCapsule_SetName = ctypes.pythonapi.PyCapsule_SetName
_PyCapsule_SetName.argtypes = (ctypes.py_object, ctypes.c_char_p)
_PyCapsule_SetName.restype = ctypes.c_int

# Create independent raw-pointer bindings for the capsule destructor so it
# never touches ctypes.py_object on a borrowed PyObject* during deallocation.
_PyCapsule_IsValidRaw = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p
)(ctypes.cast(ctypes.pythonapi.PyCapsule_IsValid, ctypes.c_void_p).value)
_PyCapsule_GetPointerRaw = ctypes.CFUNCTYPE(
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p
)(ctypes.cast(ctypes.pythonapi.PyCapsule_GetPointer, ctypes.c_void_p).value)


def _call_deleter(managed_addr):
    if not managed_addr:
        return
    managed_ptr = ctypes.cast(managed_addr, ctypes.POINTER(DLManagedTensor))
    deleter = managed_ptr.contents.deleter
    if deleter:
        deleter(managed_ptr)


@_CapsuleDestructor
def _dltensor_capsule_destructor(capsule_ptr):
    if not capsule_ptr:
        return
    if _PyCapsule_IsValidRaw(capsule_ptr, b"dltensor"):
        managed_addr = _PyCapsule_GetPointerRaw(capsule_ptr, b"dltensor")
        _call_deleter(managed_addr)


def _raise_for_code(code):
    if code == DLPACK_OK:
        return
    msg = _DLPACK_ERROR_MESSAGES.get(code, f"DLPack error code {code}")
    if code == DLPACK_ERR_DTYPE:
        raise TypeError(msg)
    if code == DLPACK_ERR_ALLOC:
        raise MemoryError(msg)
    raise ValueError(msg)


class RattleDLPackLibrary:
    """Wrapper around the Rattle DLPack C exports in the shared library."""

    def __init__(self, library):
        cdll = ctypes.CDLL(str(Path(library).resolve()))
        self._inplace = cdll.rattle_dlpack_squared_relu_inplace
        self._inplace.argtypes = (ctypes.POINTER(DLManagedTensor),)
        self._inplace.restype = ctypes.c_int32

        self._alloc = cdll.rattle_dlpack_squared_relu_alloc
        self._alloc.argtypes = (
            ctypes.POINTER(DLTensor),
            ctypes.POINTER(ctypes.POINTER(DLManagedTensor)),
        )
        self._alloc.restype = ctypes.c_int32

        self._live = cdll.rattle_dlpack_live_allocations
        self._live.argtypes = ()
        self._live.restype = ctypes.c_size_t

    def live_allocations(self):
        return int(self._live())


class DLPackTensor:
    """Owns a Rattle-allocated DLManagedTensor until exported via __dlpack__."""

    def __init__(self, managed_addr):
        self._lock = threading.Lock()
        self._managed_addr = int(managed_addr)
        managed_ptr = ctypes.cast(self._managed_addr, ctypes.POINTER(DLManagedTensor))
        self.data_ptr = managed_ptr.contents.dl_tensor.data or 0

    def __dlpack_device__(self):
        return (KDL_CPU, 0)

    def __dlpack__(self, stream=None):
        if stream is not None:
            raise ValueError("CPU DLPack tensors do not support a stream argument")
        with self._lock:
            if not self._managed_addr:
                raise BufferError("DLPackTensor was already consumed")
            managed_addr = self._managed_addr
            self._managed_addr = 0
        return _PyCapsule_New(
            ctypes.c_void_p(managed_addr),
            b"dltensor",
            _dltensor_capsule_destructor,
        )

    def __del__(self):
        lock = getattr(self, "_lock", None)
        if lock is None:
            managed_addr = getattr(self, "_managed_addr", 0)
            if managed_addr:
                self._managed_addr = 0
                _call_deleter(managed_addr)
            return
        with lock:
            managed_addr = getattr(self, "_managed_addr", 0)
            if managed_addr:
                self._managed_addr = 0
        if managed_addr:
            _call_deleter(managed_addr)


def _extract_consumed_capsule(tensor):
    cap = tensor.__dlpack__()
    managed_addr = _PyCapsule_GetPointer(cap, b"dltensor")
    if not managed_addr:
        raise ValueError("failed to extract DLManagedTensor pointer from capsule")
    if _PyCapsule_SetName(cap, b"used_dltensor") != 0:
        raise ValueError("failed to mark DLPack capsule as consumed")
    return managed_addr


def squared_relu_dlpack(lib, tensor):
    """Consume a DLPack producer and return a zero-copy DLPackTensor result."""
    managed_addr = _extract_consumed_capsule(tensor)
    try:
        managed_ptr = ctypes.cast(managed_addr, ctypes.POINTER(DLManagedTensor))
        out_ptr = ctypes.POINTER(DLManagedTensor)()
        code = lib._alloc(ctypes.byref(managed_ptr.contents.dl_tensor), ctypes.byref(out_ptr))
        _raise_for_code(code)
        return DLPackTensor(ctypes.cast(out_ptr, ctypes.c_void_p).value)
    finally:
        _call_deleter(managed_addr)


def squared_relu_dlpack_inplace(lib, tensor):
    """Apply squared_relu in place via DLPack.

    Caller must ensure the underlying buffer is writable; DLPack v0.8
    DLManagedTensor does not carry a read-only flag.
    """
    managed_addr = _extract_consumed_capsule(tensor)
    try:
        managed_ptr = ctypes.cast(managed_addr, ctypes.POINTER(DLManagedTensor))
        code = lib._inplace(managed_ptr)
        _raise_for_code(code)
    finally:
        _call_deleter(managed_addr)
