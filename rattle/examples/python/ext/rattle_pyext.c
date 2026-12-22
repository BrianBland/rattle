// SPDX-License-Identifier: Apache-2.0
//
// CPython stable ABI (abi3) boundary for the Rattle Python/NumPy example.
// Enforces the checks described in rfcs/0000-python-interop.md §2:
//   - float32 itemsize and PEP 3118 format
//   - C-contiguity and writeability for &mut buffers
//   - non-aliasing between mutable and other buffer arguments
//   - buffer lifetime held for the duration of the call
//   - default floating-point environment saved and restored around the call

#define Py_LIMITED_API 0x030B0000
#include <Python.h>

#include <fenv.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

extern int32_t rattle_dot_f32(
    const float *a, size_t a_len,
    const float *b, size_t b_len,
    float *out);

extern int32_t rattle_squared_relu_into(
    const float *src, size_t src_len,
    float *dst, size_t dst_len);

extern int32_t rattle_scale_f32_inplace(
    float *data, size_t len,
    float factor);

static int acquire_f32_buffer(PyObject *obj, Py_buffer *view, int writable) {
    int flags = PyBUF_FORMAT | PyBUF_C_CONTIGUOUS;
    if (writable) {
        flags |= PyBUF_WRITABLE;
    }
    if (PyObject_GetBuffer(obj, view, flags) != 0) {
        if (PyErr_ExceptionMatches(PyExc_BufferError)) {
            PyObject *type = NULL;
            PyObject *val = NULL;
            PyObject *tb = NULL;
            PyErr_Fetch(&type, &val, &tb);
            PyErr_NormalizeException(&type, &val, &tb);
            PyObject *msg = val ? PyObject_Str(val) : NULL;
            Py_XDECREF(type);
            Py_XDECREF(val);
            Py_XDECREF(tb);
            if (msg != NULL) {
                PyErr_SetObject(PyExc_ValueError, msg);
                Py_DECREF(msg);
            } else {
                PyErr_SetString(PyExc_ValueError, "invalid buffer");
            }
        }
        return -1;
    }
    const uint16_t endian_probe = 1;
    const char *native_fmt = (*(const uint8_t *)&endian_probe == 1) ? "<f" : ">f";
    if (view->itemsize != (Py_ssize_t)sizeof(float) ||
        view->format == NULL ||
        (strcmp(view->format, "f") != 0 &&
         strcmp(view->format, "@f") != 0 &&
         strcmp(view->format, "=f") != 0 &&
         strcmp(view->format, native_fmt) != 0)) {
        PyBuffer_Release(view);
        PyErr_SetString(PyExc_TypeError, "expected a float32 buffer");
        return -1;
    }
    if (view->len < 0 || ((size_t)view->len % sizeof(float)) != 0) {
        PyBuffer_Release(view);
        PyErr_SetString(PyExc_ValueError, "buffer length is not a multiple of sizeof(float32)");
        return -1;
    }
    if (view->len > 0 && ((uintptr_t)view->buf % _Alignof(float)) != 0) {
        PyBuffer_Release(view);
        PyErr_SetString(PyExc_ValueError, "buffer pointer is not 4-byte aligned");
        return -1;
    }
    return 0;
}

static int buffers_overlap(const Py_buffer *a, const Py_buffer *b) {
    if (a->len <= 0 || b->len <= 0) {
        return 0;
    }
    uintptr_t a_start = (uintptr_t)a->buf;
    uintptr_t b_start = (uintptr_t)b->buf;
    uintptr_t a_len = (uintptr_t)a->len;
    uintptr_t b_len = (uintptr_t)b->len;
    if (a_start <= b_start) {
        return (b_start - a_start) < a_len;
    }
    return (a_start - b_start) < b_len;
}

static PyObject *py_dot(PyObject *Py_UNUSED(self), PyObject *const *args, Py_ssize_t nargs) {
    if (nargs != 2) {
        PyErr_SetString(PyExc_TypeError, "dot() takes exactly 2 arguments");
        return NULL;
    }
    Py_buffer a, b;
    if (acquire_f32_buffer(args[0], &a, 0) != 0) {
        return NULL;
    }
    if (acquire_f32_buffer(args[1], &b, 0) != 0) {
        PyBuffer_Release(&a);
        return NULL;
    }

    size_t a_len = (size_t)a.len / sizeof(float);
    size_t b_len = (size_t)b.len / sizeof(float);
    float out = 0.0f;

    fenv_t saved;
    int got_env = (fegetenv(&saved) == 0);
    if (got_env) {
        fesetenv(FE_DFL_ENV);
    }
    int32_t rc = rattle_dot_f32(
        (const float *)a.buf, a_len,
        (const float *)b.buf, b_len,
        &out);
    if (got_env) {
        fesetenv(&saved);
    }

    PyBuffer_Release(&b);
    PyBuffer_Release(&a);

    if (rc == 1) {
        PyErr_SetString(PyExc_ValueError, "buffer lengths do not match");
        return NULL;
    }
    if (rc != 0) {
        PyErr_Format(PyExc_RuntimeError, "rattle_dot_f32 failed with code %d", (int)rc);
        return NULL;
    }
    return PyFloat_FromDouble((double)out);
}

static PyObject *py_squared_relu_into(
    PyObject *Py_UNUSED(self),
    PyObject *const *args,
    Py_ssize_t nargs) {
    if (nargs != 2) {
        PyErr_SetString(PyExc_TypeError, "squared_relu_into() takes exactly 2 arguments");
        return NULL;
    }
    Py_buffer src, dst;
    if (acquire_f32_buffer(args[0], &src, 0) != 0) {
        return NULL;
    }
    if (acquire_f32_buffer(args[1], &dst, 1) != 0) {
        PyBuffer_Release(&src);
        return NULL;
    }
    if (buffers_overlap(&src, &dst)) {
        PyBuffer_Release(&dst);
        PyBuffer_Release(&src);
        PyErr_SetString(PyExc_ValueError, "aliased buffers: mutable destination overlaps source");
        return NULL;
    }

    size_t src_len = (size_t)src.len / sizeof(float);
    size_t dst_len = (size_t)dst.len / sizeof(float);

    fenv_t saved;
    int got_env = (fegetenv(&saved) == 0);
    if (got_env) {
        fesetenv(FE_DFL_ENV);
    }
    int32_t rc = rattle_squared_relu_into(
        (const float *)src.buf, src_len,
        (float *)dst.buf, dst_len);
    if (got_env) {
        fesetenv(&saved);
    }

    PyBuffer_Release(&dst);
    PyBuffer_Release(&src);

    if (rc == 1) {
        PyErr_SetString(PyExc_ValueError, "buffer lengths do not match");
        return NULL;
    }
    if (rc != 0) {
        PyErr_Format(
            PyExc_RuntimeError,
            "rattle_squared_relu_into failed with code %d",
            (int)rc);
        return NULL;
    }
    Py_RETURN_NONE;
}

static PyObject *py_scale_inplace(
    PyObject *Py_UNUSED(self),
    PyObject *const *args,
    Py_ssize_t nargs) {
    if (nargs != 2) {
        PyErr_SetString(PyExc_TypeError, "scale_inplace() takes exactly 2 arguments");
        return NULL;
    }
    double factor_d = PyFloat_AsDouble(args[1]);
    if (factor_d == -1.0 && PyErr_Occurred()) {
        return NULL;
    }
    Py_buffer buf;
    if (acquire_f32_buffer(args[0], &buf, 1) != 0) {
        return NULL;
    }

    size_t len = (size_t)buf.len / sizeof(float);
    float factor = (float)factor_d;

    fenv_t saved;
    int got_env = (fegetenv(&saved) == 0);
    if (got_env) {
        fesetenv(FE_DFL_ENV);
    }
    int32_t rc = rattle_scale_f32_inplace((float *)buf.buf, len, factor);
    if (got_env) {
        fesetenv(&saved);
    }

    PyBuffer_Release(&buf);

    if (rc != 0) {
        PyErr_Format(
            PyExc_RuntimeError,
            "rattle_scale_f32_inplace failed with code %d",
            (int)rc);
        return NULL;
    }
    Py_RETURN_NONE;
}

static PyMethodDef rattle_py_methods[] = {
    {"dot", (PyCFunction)(void (*)(void))py_dot, METH_FASTCALL,
     "Compute the dot product of two contiguous float32 buffers."},
    {"squared_relu_into", (PyCFunction)(void (*)(void))py_squared_relu_into, METH_FASTCALL,
     "Write relu(src)^2 into a non-overlapping writable float32 buffer."},
    {"scale_inplace", (PyCFunction)(void (*)(void))py_scale_inplace, METH_FASTCALL,
     "Scale a writable contiguous float32 buffer in place."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef rattle_py_module = {
    PyModuleDef_HEAD_INIT,
    "_rattle_py",
    "CPython abi3 binding for the Rattle Python/NumPy example.",
    -1,
    rattle_py_methods,
    NULL,
    NULL,
    NULL,
    NULL,
};

PyMODINIT_FUNC PyInit__rattle_py(void) {
    return PyModule_Create(&rattle_py_module);
}
