# SPDX-License-Identifier: Apache-2.0
"""Run with python test_dlpack.py PATH_TO_LIBRARY."""

import ctypes
import gc
import sys
import unittest

import numpy as np
import torch
from rattle_dlpack import (
    DLDataType,
    DLDevice,
    DLManagedTensor,
    DLTensor,
    KDL_CPU,
    RattleDLPackLibrary,
    _DLDeleter,
    _PyCapsule_New,
    _dltensor_capsule_destructor,
    squared_relu_dlpack,
    squared_relu_dlpack_inplace,
)


class TestDLPack(unittest.TestCase):
    lib = None

    def setUp(self):
        self.assertEqual(self.lib.live_allocations(), 0)

    def tearDown(self):
        gc.collect()
        self.assertEqual(self.lib.live_allocations(), 0)

    def test_torch_roundtrip_zero_copy(self):
        cases = (
            torch.tensor(-1.5),
            torch.tensor(3.0),
            torch.tensor([-2.0, 0.0, 3.0]),
            torch.arange(-6.0, 6.0).reshape(3, 4),
            torch.empty(3, 0, dtype=torch.float32),
            torch.tensor([0.0, -float("inf"), float("inf"), float("nan")]),
            torch.arange(-6.0, 6.0)[2:10],  # non-zero byte_offset
        )
        for x in cases:
            with self.subTest(shape=tuple(x.shape), offset=x.storage_offset()):
                before = x.clone()
                rt = squared_relu_dlpack(self.lib, x)
                expected_addr = rt.data_ptr
                self.assertEqual(rt.__dlpack_device__(), (1, 0))
                y = torch.from_dlpack(rt)
                self.assertEqual(y.shape, before.shape)
                self.assertEqual(y.dtype, torch.float32)
                self.assertTrue(y.is_contiguous())
                if before.numel() > 0:
                    self.assertEqual(y.data_ptr(), expected_addr)
                    self.assertNotEqual(y.data_ptr(), x.data_ptr())
                torch.testing.assert_close(y, before.relu().square(), equal_nan=True)
                torch.testing.assert_close(x, before, equal_nan=True)
                self.assertEqual(self.lib.live_allocations(), 1)
                del y, rt
                gc.collect()
                self.assertEqual(self.lib.live_allocations(), 0)

    def test_numpy_roundtrip_zero_copy(self):
        for x_np in (
            np.array(-2.5, dtype=np.float32),
            np.array([-3.0, -0.0, 0.0, 2.5, 4.0], dtype=np.float32),
            np.arange(-6.0, 6.0, dtype=np.float32).reshape(3, 4),
            np.empty((2, 0), dtype=np.float32),
            np.array([0.0, -np.inf, np.inf, np.nan], dtype=np.float32),
        ):
            with self.subTest(shape=x_np.shape):
                before = x_np.copy()
                rt = squared_relu_dlpack(self.lib, x_np)
                expected_addr = rt.data_ptr
                y_np = np.from_dlpack(rt)
                self.assertEqual(y_np.shape, before.shape)
                self.assertEqual(y_np.dtype, np.float32)
                if before.size > 0:
                    self.assertEqual(y_np.ctypes.data, expected_addr)
                expected = np.where(before <= 0.0, 0.0, before * before).astype(np.float32)
                np.testing.assert_allclose(y_np, expected, equal_nan=True)
                np.testing.assert_allclose(x_np, before, equal_nan=True)
                del y_np, rt
                gc.collect()
                self.assertEqual(self.lib.live_allocations(), 0)

    def test_inplace_torch_and_slice(self):
        x = torch.tensor([-2.0, 0.0, 3.0, 4.0])
        ptr = x.data_ptr()
        squared_relu_dlpack_inplace(self.lib, x)
        self.assertEqual(x.data_ptr(), ptr)
        torch.testing.assert_close(x, torch.tensor([0.0, 0.0, 9.0, 16.0]))

        backing = torch.tensor([99.0, -2.0, 0.0, 3.0, -5.0, 77.0])
        view = backing[1:5]
        view_ptr = view.data_ptr()
        squared_relu_dlpack_inplace(self.lib, view)
        self.assertEqual(view.data_ptr(), view_ptr)
        torch.testing.assert_close(
            backing, torch.tensor([99.0, 0.0, 0.0, 9.0, 0.0, 77.0])
        )

    def test_unconsumed_dlpack_frees_memory(self):
        x = torch.tensor([1.0, 2.0, 3.0])

        rt = squared_relu_dlpack(self.lib, x)
        self.assertEqual(self.lib.live_allocations(), 1)
        del rt
        gc.collect()
        self.assertEqual(self.lib.live_allocations(), 0)

        rt2 = squared_relu_dlpack(self.lib, x)
        self.assertEqual(self.lib.live_allocations(), 1)
        cap = rt2.__dlpack__()
        self.assertEqual(self.lib.live_allocations(), 1)
        del cap, rt2
        gc.collect()
        self.assertEqual(self.lib.live_allocations(), 0)

    def test_error_cases(self):
        with self.assertRaisesRegex(TypeError, "float32"):
            squared_relu_dlpack(self.lib, torch.ones(4, dtype=torch.float64))
        with self.assertRaisesRegex(TypeError, "float32"):
            squared_relu_dlpack(self.lib, torch.ones(4, dtype=torch.int32))
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            squared_relu_dlpack(self.lib, torch.arange(6.0).reshape(2, 3).t())
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            squared_relu_dlpack_inplace(self.lib, torch.arange(6.0).reshape(2, 3).t())

        rt = squared_relu_dlpack(self.lib, torch.tensor([1.0, 2.0]))
        cap = rt.__dlpack__()
        with self.assertRaisesRegex(BufferError, "consumed"):
            rt.__dlpack__()
        del cap, rt
        gc.collect()
        self.assertEqual(self.lib.live_allocations(), 0)

        if torch.cuda.is_available():
            with self.assertRaisesRegex(ValueError, "CPU"):
                squared_relu_dlpack(
                    self.lib, torch.ones(4, dtype=torch.float32, device="cuda")
                )

    def test_producer_deleter_runs_once(self):
        def make_producer(code=2, bits=32, shape=(2, 2), strides=(2, 1)):
            buf = (ctypes.c_float * 4)(-2.0, 0.0, 3.0, 4.0)
            shape_arr = (ctypes.c_int64 * len(shape))(*shape)
            strides_arr = (ctypes.c_int64 * len(strides))(*strides)
            calls = [0]

            @_DLDeleter
            def deleter(_ptr):
                calls[0] += 1

            managed = DLManagedTensor(
                dl_tensor=DLTensor(
                    data=ctypes.cast(buf, ctypes.c_void_p),
                    device=DLDevice(KDL_CPU, 0),
                    ndim=len(shape),
                    dtype=DLDataType(code, bits, 1),
                    shape=ctypes.cast(shape_arr, ctypes.POINTER(ctypes.c_int64)),
                    strides=ctypes.cast(strides_arr, ctypes.POINTER(ctypes.c_int64)),
                    byte_offset=0,
                ),
                manager_ctx=None,
                deleter=deleter,
            )

            class FakeProducer:
                def __dlpack__(self, stream=None):
                    return _PyCapsule_New(
                        ctypes.cast(ctypes.pointer(managed), ctypes.c_void_p),
                        b"dltensor",
                        _dltensor_capsule_destructor,
                    )

            # Keep ctypes buffers and callback alive until test completes.
            return FakeProducer(), calls, (buf, shape_arr, strides_arr, managed, deleter)

        prod, calls, _keep = make_producer()
        rt = squared_relu_dlpack(self.lib, prod)
        self.assertEqual(calls[0], 1)
        del rt
        gc.collect()
        self.assertEqual(self.lib.live_allocations(), 0)

        prod_ip, calls_ip, keep_ip = make_producer()
        squared_relu_dlpack_inplace(self.lib, prod_ip)
        self.assertEqual(calls_ip[0], 1)
        self.assertEqual(list(keep_ip[0]), [0.0, 0.0, 9.0, 16.0])

        prod_dt, calls_dt, _keep_dt = make_producer(code=2, bits=64)
        with self.assertRaisesRegex(TypeError, "float32"):
            squared_relu_dlpack(self.lib, prod_dt)
        self.assertEqual(calls_dt[0], 1)

        prod_ly, calls_ly, _keep_ly = make_producer(shape=(2, 2), strides=(1, 2))
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            squared_relu_dlpack(self.lib, prod_ly)
        self.assertEqual(calls_ly[0], 1)


if __name__ == "__main__":
    TestDLPack.lib = RattleDLPackLibrary(sys.argv.pop(1))
    unittest.main()
