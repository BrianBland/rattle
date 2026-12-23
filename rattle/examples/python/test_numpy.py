# SPDX-License-Identifier: Apache-2.0
"""NumPy and PEP 3118 buffer tests for the installed rattle_py wheel."""

import array
import ctypes
import sys
import unittest

import numpy as np
import rattle_py


class TestNumPyInterop(unittest.TestCase):
    def test_dot_numpy(self):
        a = np.array([1.0, -2.0, 3.0], dtype=np.float32)
        b = np.array([4.0, 5.0, 6.0], dtype=np.float32)
        self.assertAlmostEqual(rattle_py.dot(a, b), 12.0, places=5)
        # Read-only aliasing is allowed for dot(x, x).
        self.assertAlmostEqual(rattle_py.dot(a, a), 14.0, places=5)

        a2 = np.arange(1, 7, dtype=np.float32).reshape(2, 3)
        b2 = np.full((2, 3), 2.0, dtype=np.float32)
        self.assertAlmostEqual(rattle_py.dot(a2, b2), 42.0, places=5)

        empty = np.empty((0,), dtype=np.float32)
        self.assertEqual(rattle_py.dot(empty, empty), 0.0)

        s1 = np.array(3.0, dtype=np.float32)
        s2 = np.array(-4.0, dtype=np.float32)
        self.assertAlmostEqual(rattle_py.dot(s1, s2), -12.0, places=5)

        nans = np.array([np.nan, 1.0], dtype=np.float32)
        self.assertTrue(np.isnan(rattle_py.dot(nans, nans)))

        ro = np.array([2.0, 3.0], dtype=np.float32)
        ro.flags.writeable = False
        self.assertAlmostEqual(rattle_py.dot(ro, ro), 13.0, places=5)

    def test_squared_relu_into_numpy(self):
        src = np.array([-3.0, 0.0, 2.5, np.nan, -np.inf, np.inf], dtype=np.float32)
        dst = np.full_like(src, -1.0)
        ptr = dst.ctypes.data
        rattle_py.squared_relu_into(src, dst)
        self.assertEqual(dst.ctypes.data, ptr)
        expected = np.array([0.0, 0.0, 6.25, np.nan, 0.0, np.inf], dtype=np.float32)
        np.testing.assert_allclose(dst, expected, equal_nan=True)

        src2 = np.arange(-6.0, 6.0, dtype=np.float32).reshape(3, 4)
        dst2 = np.empty_like(src2)
        rattle_py.squared_relu_into(src2, dst2)
        np.testing.assert_allclose(
            dst2, np.where(src2 <= 0.0, 0.0, src2 * src2), equal_nan=True
        )

        # Non-overlapping slices in one backing array are allowed.
        buf = np.array([-2.0, 0.0, 3.0, 9.0, 9.0, 9.0], dtype=np.float32)
        rattle_py.squared_relu_into(buf[:3], buf[3:6])
        np.testing.assert_allclose(buf, np.array([-2.0, 0.0, 3.0, 0.0, 0.0, 9.0], dtype=np.float32))

        empty_s = np.empty((2, 0), dtype=np.float32)
        empty_d = np.empty((0,), dtype=np.float32)
        rattle_py.squared_relu_into(empty_s, empty_d)

    def test_scale_inplace_numpy(self):
        arr = np.array([1.0, -2.0, 3.5], dtype=np.float32)
        ptr = arr.ctypes.data
        rattle_py.scale_inplace(arr, -2.0)
        self.assertEqual(arr.ctypes.data, ptr)
        np.testing.assert_allclose(arr, np.array([-2.0, 4.0, -7.0], dtype=np.float32))

        arr2 = np.arange(6, dtype=np.float32).reshape(2, 3)
        rattle_py.scale_inplace(arr2, 0.5)
        np.testing.assert_allclose(
            arr2, np.arange(6, dtype=np.float32).reshape(2, 3) * 0.5
        )

        empty = np.empty((0,), dtype=np.float32)
        rattle_py.scale_inplace(empty, 5.0)

    def test_stdlib_buffers(self):
        a = array.array("f", [1.0, 2.0, 3.0])
        b = array.array("f", [4.0, 5.0, 6.0])
        self.assertAlmostEqual(rattle_py.dot(a, b), 32.0, places=5)
        out = array.array("f", [0.0, 0.0, 0.0])
        rattle_py.squared_relu_into(memoryview(a), out)
        self.assertEqual(list(out), [1.0, 4.0, 9.0])
        rattle_py.scale_inplace(out, 2.0)
        self.assertEqual(list(out), [2.0, 8.0, 18.0])

        # Native explicit endianness (<f on little-endian, >f on big-endian) is accepted.
        native_dt = np.dtype("<f4" if sys.byteorder == "little" else ">f4")
        explicit_np = np.array([1.0, 2.0, 3.0], dtype=native_dt)
        self.assertAlmostEqual(rattle_py.dot(explicit_np, explicit_np), 14.0, places=5)
        c_buf = (ctypes.c_float * 3)(1.0, 2.0, 3.0)
        self.assertAlmostEqual(rattle_py.dot(c_buf, c_buf), 14.0, places=5)

        # bytes, read-only memoryview, and strided memoryview map BufferError -> ValueError.
        with self.assertRaises(ValueError):
            rattle_py.scale_inplace(b"1234", 2.0)
        ro_mv = memoryview(array.array("f", [1.0, 2.0, 3.0])).toreadonly()
        with self.assertRaises(ValueError):
            rattle_py.scale_inplace(ro_mv, 2.0)
        with self.assertRaises(ValueError):
            rattle_py.squared_relu_into(a, ro_mv)
        strided_mv = memoryview(array.array("f", [1.0, 2.0, 3.0, 4.0]))[::2]
        with self.assertRaises(ValueError):
            rattle_py.dot(strided_mv, strided_mv)
        with self.assertRaises(ValueError):
            rattle_py.scale_inplace(strided_mv, 2.0)

    def test_dtype_layout_and_readonly_errors(self):
        f32 = np.ones(4, dtype=np.float32)
        f64 = np.ones(4, dtype=np.float64)
        i32 = np.ones(4, dtype=np.int32)
        with self.assertRaisesRegex(TypeError, "float32"):
            rattle_py.dot(f64, f64)
        with self.assertRaisesRegex(TypeError, "float32"):
            rattle_py.dot(i32, i32)
        with self.assertRaisesRegex(TypeError, "float32"):
            rattle_py.squared_relu_into(f32, f64)
        with self.assertRaisesRegex(TypeError, "float32"):
            rattle_py.scale_inplace(f64, 2.0)

        non_native = np.ones(4, dtype=np.dtype(">f4" if sys.byteorder == "little" else "<f4"))
        with self.assertRaisesRegex(TypeError, "float32"):
            rattle_py.dot(non_native, non_native)

        misaligned = memoryview(bytearray(16))[1:13].cast("f")
        with self.assertRaisesRegex(ValueError, "aligned"):
            rattle_py.dot(misaligned, misaligned)

        non_contig = np.arange(6, dtype=np.float32).reshape(2, 3).T
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            rattle_py.dot(non_contig, non_contig)
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            rattle_py.scale_inplace(non_contig, 2.0)

        strided = np.arange(8, dtype=np.float32)[::2]
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            rattle_py.squared_relu_into(strided, f32)

        ro = np.array([1.0, 2.0, 3.0, 4.0], dtype=np.float32)
        ro.flags.writeable = False
        with self.assertRaisesRegex(ValueError, "read-only"):
            rattle_py.scale_inplace(ro, 2.0)
        with self.assertRaisesRegex(ValueError, "read-only"):
            rattle_py.squared_relu_into(f32, ro)

        dst = np.full(3, 9.0, dtype=np.float32)
        with self.assertRaisesRegex(ValueError, "lengths do not match"):
            rattle_py.dot(f32, dst)
        with self.assertRaisesRegex(ValueError, "lengths do not match"):
            rattle_py.squared_relu_into(f32, dst)
        np.testing.assert_allclose(dst, np.full(3, 9.0, dtype=np.float32))

    def test_aliasing_rejected(self):
        x = np.array([1.0, 2.0, 3.0, 4.0, 5.0, 6.0], dtype=np.float32)
        before = x.copy()
        with self.assertRaisesRegex(ValueError, "aliased"):
            rattle_py.squared_relu_into(x, x)
        with self.assertRaisesRegex(ValueError, "aliased"):
            rattle_py.squared_relu_into(x[:4], x[2:6])
        with self.assertRaisesRegex(ValueError, "aliased"):
            rattle_py.squared_relu_into(x[2:6], x[:4])
        np.testing.assert_allclose(x, before)

    def test_wrong_arg_counts(self):
        with self.assertRaises(TypeError):
            rattle_py.dot(np.ones(2, dtype=np.float32))
        with self.assertRaises(TypeError):
            rattle_py.squared_relu_into(np.ones(2, dtype=np.float32))
        with self.assertRaises(TypeError):
            rattle_py.scale_inplace(np.ones(2, dtype=np.float32))


if __name__ == "__main__":
    unittest.main()
