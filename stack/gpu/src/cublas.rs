// SPDX-License-Identifier: Apache-2.0

//! Dynamic cuBLAS bindings (`cublas64_13.dll` / `cublas64_12.dll` on Windows;
//! `libcublas.so.13` / `libcublas.so.12` / `libcublas.so` on Linux).
//!
//! **Nothing here is proved.** Every constant and signature follows CUDA 12/13
//! `cublas_api.h` and `library_types.h`, and both cuBLAS and the GPU driver are
//! trusted.

use crate::driver::{Address, Handle};
use crate::{Buffer, Error, Gpu, Stream};
use std::ffi::{c_int, c_void};

const CUBLAS_STATUS_SUCCESS: c_int = 0;

const CUBLAS_OP_N: c_int = 0;

const CUDA_R_32F: c_int = 0;
const CUDA_R_16F: c_int = 2;

const CUBLAS_COMPUTE_32F: c_int = 68;
const CUBLAS_COMPUTE_32F_FAST_TF32: c_int = 77;

const CUBLAS_GEMM_DEFAULT: c_int = -1;
const CUBLAS_GEMM_DEFAULT_TENSOR_OP: c_int = 99;

#[cfg(windows)]
mod platform {
    use std::ffi::{c_char, c_void};
    use std::path::PathBuf;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LoadLibraryW(name: *const u16) -> *mut c_void;
        fn LoadLibraryExW(name: *const u16, file: *mut c_void, flags: u32) -> *mut c_void;
        fn GetProcAddress(library: *mut c_void, name: *const c_char) -> *mut c_void;
        fn FreeLibrary(library: *mut c_void) -> i32;
    }

    const LOAD_WITH_ALTERED_SEARCH_PATH: u32 = 0x0000_0008;

    fn wide(s: &str) -> Vec<u16> {
        s.encode_utf16().chain(std::iter::once(0)).collect()
    }

    pub fn open() -> Option<*mut c_void> {
        for name in ["cublas64_13.dll", "cublas64_12.dll"] {
            let w = wide(name);
            // SAFETY: nul-terminated UTF-16 DLL name.
            let h = unsafe { LoadLibraryW(w.as_ptr()) };
            if !h.is_null() {
                return Some(h);
            }
        }
        if let Some(root) = std::env::var_os("CUDA_PATH") {
            let base = PathBuf::from(root);
            for rel in [
                "bin\\x64\\cublas64_13.dll",
                "bin\\x64\\cublas64_12.dll",
                "bin\\cublas64_13.dll",
                "bin\\cublas64_12.dll",
            ] {
                let candidate = base.join(rel);
                if candidate.is_file() {
                    let w = wide(&candidate.to_string_lossy());
                    // SAFETY: altered search path lets Windows locate cublasLt beside cublas.
                    let h = unsafe {
                        LoadLibraryExW(w.as_ptr(), std::ptr::null_mut(), LOAD_WITH_ALTERED_SEARCH_PATH)
                    };
                    if !h.is_null() {
                        return Some(h);
                    }
                }
            }
        }
        None
    }

    pub unsafe fn symbol(library: *mut c_void, name: &core::ffi::CStr) -> *mut c_void {
        // SAFETY: library was returned by LoadLibrary and name is nul-terminated.
        unsafe { GetProcAddress(library, name.as_ptr()) }
    }

    pub unsafe fn close(library: *mut c_void) {
        if !library.is_null() {
            // SAFETY: library was returned by LoadLibrary and is freed once.
            unsafe {
                let _ = FreeLibrary(library);
            }
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use std::ffi::{CStr, c_char, c_int, c_void};

    const RTLD_NOW: c_int = 2;

    unsafe extern "C" {
        fn dlopen(filename: *const c_char, flags: c_int) -> *mut c_void;
        fn dlsym(handle: *mut c_void, symbol: *const c_char) -> *mut c_void;
        fn dlclose(handle: *mut c_void) -> c_int;
    }

    pub fn open() -> Option<*mut c_void> {
        for name in [c"libcublas.so.13", c"libcublas.so.12", c"libcublas.so"] {
            // SAFETY: static nul-terminated soname.
            let h = unsafe { dlopen(name.as_ptr(), RTLD_NOW) };
            if !h.is_null() {
                return Some(h);
            }
        }
        None
    }

    pub unsafe fn symbol(library: *mut c_void, name: &CStr) -> *mut c_void {
        // SAFETY: library was returned by dlopen and name is nul-terminated.
        unsafe { dlsym(library, name.as_ptr()) }
    }

    pub unsafe fn close(library: *mut c_void) {
        if !library.is_null() {
            // SAFETY: library was returned by dlopen and is closed once.
            unsafe {
                let _ = dlclose(library);
            }
        }
    }
}

type FnCreate = unsafe extern "C" fn(*mut Handle) -> c_int;
type FnDestroy = unsafe extern "C" fn(Handle) -> c_int;
type FnSetStream = unsafe extern "C" fn(Handle, Handle) -> c_int;
type FnSgemm = unsafe extern "C" fn(
    Handle,
    c_int,
    c_int,
    c_int,
    c_int,
    c_int,
    *const f32,
    Address,
    c_int,
    Address,
    c_int,
    *const f32,
    Address,
    c_int,
) -> c_int;
type FnGemmEx = unsafe extern "C" fn(
    Handle,
    c_int,
    c_int,
    c_int,
    c_int,
    c_int,
    *const c_void,
    Address,
    c_int,
    c_int,
    Address,
    c_int,
    c_int,
    *const c_void,
    Address,
    c_int,
    c_int,
    c_int,
    c_int,
) -> c_int;
type FnSdot = unsafe extern "C" fn(Handle, c_int, Address, c_int, Address, c_int, *mut f32) -> c_int;
type FnSaxpy =
    unsafe extern "C" fn(Handle, c_int, *const f32, Address, c_int, Address, c_int) -> c_int;

struct Api {
    library: *mut c_void,
    create: FnCreate,
    destroy: FnDestroy,
    set_stream: FnSetStream,
    sgemm: FnSgemm,
    gemm_ex: FnGemmEx,
    sdot: FnSdot,
    saxpy: FnSaxpy,
}

impl Drop for Api {
    fn drop(&mut self) {
        // SAFETY: library was opened in Api::load and is closed once.
        unsafe { platform::close(self.library) };
    }
}

macro_rules! sym {
    ($lib:expr, $name:expr, $ty:ty) => {{
        let p = unsafe { platform::symbol($lib, $name) };
        if p.is_null() {
            unsafe { platform::close($lib) };
            return Err(Error::NoCublas);
        }
        // SAFETY: symbol matches the cublas_api.h C signature in $ty.
        unsafe { std::mem::transmute::<*mut c_void, $ty>(p) }
    }};
}

impl Api {
    fn load() -> Result<Self, Error> {
        let library = platform::open().ok_or(Error::NoCublas)?;
        let create = sym!(library, c"cublasCreate_v2", FnCreate);
        let destroy = sym!(library, c"cublasDestroy_v2", FnDestroy);
        let set_stream = sym!(library, c"cublasSetStream_v2", FnSetStream);
        let sgemm = sym!(library, c"cublasSgemm_v2", FnSgemm);
        let gemm_ex = sym!(library, c"cublasGemmEx", FnGemmEx);
        let sdot = sym!(library, c"cublasSdot_v2", FnSdot);
        let saxpy = sym!(library, c"cublasSaxpy_v2", FnSaxpy);
        Ok(Self {
            library,
            create,
            destroy,
            set_stream,
            sgemm,
            gemm_ex,
            sdot,
            saxpy,
        })
    }
}

fn check(call: &'static str, code: c_int) -> Result<(), Error> {
    if code == CUBLAS_STATUS_SUCCESS {
        Ok(())
    } else {
        Err(Error::Cublas { call, code })
    }
}

fn dim(value: usize) -> Result<c_int, Error> {
    c_int::try_from(value).map_err(|_| Error::TooLarge)
}

/// Convert an IEEE-754 `f32` to binary16 (`f16`) bits using round-to-nearest-even.
pub fn f32_to_f16_bits(x: f32) -> u16 {
    let bits = x.to_bits();
    let sign = ((bits >> 16) & 0x8000) as u16;
    let exp = ((bits >> 23) & 0xFF) as i32;
    let mant = bits & 0x007F_FFFF;

    if exp == 0xFF {
        return if mant == 0 {
            sign | 0x7C00
        } else {
            sign | 0x7E00
        };
    }

    let unb = exp - 127 + 15;
    if unb >= 31 {
        return sign | 0x7C00;
    }
    if unb <= 0 {
        if unb < -10 {
            return sign;
        }
        let m = (mant | 0x0080_0000) as u64;
        let shift = (14 - unb) as u32;
        let half = 1u64 << (shift - 1);
        let rem = m & ((1u64 << shift) - 1);
        let mut out = m >> shift;
        if rem > half || (rem == half && (out & 1) != 0) {
            out += 1;
        }
        return sign | (out as u16);
    }

    let mut out_exp = unb as u32;
    let mut out_mant = mant >> 13;
    let rem = mant & 0x1FFF;
    if rem > 0x1000 || (rem == 0x1000 && (out_mant & 1) != 0) {
        out_mant += 1;
        if out_mant == 0x0400 {
            out_mant = 0;
            out_exp += 1;
            if out_exp >= 31 {
                return sign | 0x7C00;
            }
        }
    }
    sign | ((out_exp << 10) as u16) | (out_mant as u16)
}

/// A cuBLAS handle bound to one `Gpu`.
pub struct Blas<'g> {
    gpu: &'g Gpu,
    api: Api,
    handle: Handle,
}

impl<'g> Blas<'g> {
    pub(crate) fn new(gpu: &'g Gpu) -> Result<Self, Error> {
        gpu.enter()?;
        let api = Api::load()?;
        let mut handle: Handle = std::ptr::null_mut();
        // SAFETY: `handle` points to writable memory of type `cublasHandle_t`.
        check("cublasCreate_v2", unsafe { (api.create)(&mut handle) })?;
        Ok(Self { gpu, api, handle })
    }

    /// Bind subsequent cuBLAS calls on this handle to `stream`, or the default stream when `None`.
    pub fn set_stream(&mut self, stream: Option<&Stream<'g>>) -> Result<(), Error> {
        self.gpu.enter()?;
        let raw = match stream {
            Some(s) => {
                if !std::ptr::eq(s.gpu, self.gpu) {
                    return Err(Error::InvalidArgument("stream belongs to a different GPU"));
                }
                s.handle
            }
            None => std::ptr::null_mut(),
        };
        // SAFETY: `self.handle` is live and `raw` is null or a live stream on the same GPU.
        check("cublasSetStream_v2", unsafe { (self.api.set_stream)(self.handle, raw) })
    }

    fn check_gemm_buffers<T: crate::Element, U: crate::Element>(
        &self,
        m: usize,
        n: usize,
        k: usize,
        a: &Buffer<'g, T>,
        b: &Buffer<'g, T>,
        c: &Buffer<'g, U>,
    ) -> Result<(c_int, c_int, c_int), Error> {
        if !std::ptr::eq(a.gpu, self.gpu)
            || !std::ptr::eq(b.gpu, self.gpu)
            || !std::ptr::eq(c.gpu, self.gpu)
        {
            return Err(Error::InvalidArgument("buffer belongs to a different GPU"));
        }
        let mk = m.checked_mul(k).ok_or(Error::TooLarge)?;
        let kn = k.checked_mul(n).ok_or(Error::TooLarge)?;
        let mn = m.checked_mul(n).ok_or(Error::TooLarge)?;
        if a.len() != mk {
            return Err(Error::Lengths { buffer: a.len(), slice: mk });
        }
        if b.len() != kn {
            return Err(Error::Lengths { buffer: b.len(), slice: kn });
        }
        if c.len() != mn {
            return Err(Error::Lengths { buffer: c.len(), slice: mn });
        }
        if mn > 0 && ((mk > 0 && c.address == a.address) || (kn > 0 && c.address == b.address)) {
            return Err(Error::InvalidArgument("output buffer aliases an input buffer"));
        }
        Ok((dim(m)?, dim(n)?, dim(k)?))
    }

    /// Row-major `C = alpha * A * B + beta * C` (`f32`, exact FP32 CUDA cores).
    #[allow(clippy::too_many_arguments)]
    pub fn sgemm(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'g, f32>,
        b: &Buffer<'g, f32>,
        beta: f32,
        c: &mut Buffer<'g, f32>,
    ) -> Result<(), Error> {
        let (mi, ni, ki) = self.check_gemm_buffers(m, n, k, a, b, c)?;
        if m == 0 || n == 0 {
            return Ok(());
        }
        self.gpu.enter()?;
        // Column-major C^T (n x m) = alpha * B^T (n x k) * A^T (k x m) + beta * C^T.
        // SAFETY: validated non-aliasing device buffers of exact row-major sizes.
        check("cublasSgemm_v2", unsafe {
            (self.api.sgemm)(
                self.handle,
                CUBLAS_OP_N,
                CUBLAS_OP_N,
                ni,
                mi,
                ki,
                &alpha,
                b.address,
                ni,
                a.address,
                ki,
                &beta,
                c.address,
                ni,
            )
        })
    }

    /// Row-major `C = alpha * A * B + beta * C` (`f32` I/O, TF32 Tensor Cores).
    #[allow(clippy::too_many_arguments)]
    pub fn gemm_tf32(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'g, f32>,
        b: &Buffer<'g, f32>,
        beta: f32,
        c: &mut Buffer<'g, f32>,
    ) -> Result<(), Error> {
        let (mi, ni, ki) = self.check_gemm_buffers(m, n, k, a, b, c)?;
        if m == 0 || n == 0 {
            return Ok(());
        }
        self.gpu.enter()?;
        // SAFETY: validated non-aliasing device buffers of exact row-major sizes.
        check("cublasGemmEx(TF32)", unsafe {
            (self.api.gemm_ex)(
                self.handle,
                CUBLAS_OP_N,
                CUBLAS_OP_N,
                ni,
                mi,
                ki,
                (&alpha as *const f32).cast(),
                b.address,
                CUDA_R_32F,
                ni,
                a.address,
                CUDA_R_32F,
                ki,
                (&beta as *const f32).cast(),
                c.address,
                CUDA_R_32F,
                ni,
                CUBLAS_COMPUTE_32F_FAST_TF32,
                CUBLAS_GEMM_DEFAULT_TENSOR_OP,
            )
        })
    }

    /// Row-major `C = alpha * A * B + beta * C` (`f16` bits inputs in `u16`, `f32` accumulate/output).
    #[allow(clippy::too_many_arguments)]
    pub fn gemm_f16_f32(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'g, u16>,
        b: &Buffer<'g, u16>,
        beta: f32,
        c: &mut Buffer<'g, f32>,
    ) -> Result<(), Error> {
        let (mi, ni, ki) = self.check_gemm_buffers(m, n, k, a, b, c)?;
        if m == 0 || n == 0 {
            return Ok(());
        }
        self.gpu.enter()?;
        // SAFETY: validated non-aliasing device buffers; u16 holds binary16 bits.
        check("cublasGemmEx(F16->F32)", unsafe {
            (self.api.gemm_ex)(
                self.handle,
                CUBLAS_OP_N,
                CUBLAS_OP_N,
                ni,
                mi,
                ki,
                (&alpha as *const f32).cast(),
                b.address,
                CUDA_R_16F,
                ni,
                a.address,
                CUDA_R_16F,
                ki,
                (&beta as *const f32).cast(),
                c.address,
                CUDA_R_32F,
                ni,
                CUBLAS_COMPUTE_32F,
                CUBLAS_GEMM_DEFAULT,
            )
        })
    }

    /// Dot product `sum(x[i] * y[i])` using `cublasSdot_v2`.
    pub fn sdot(&self, x: &Buffer<'g, f32>, y: &Buffer<'g, f32>) -> Result<f32, Error> {
        if !std::ptr::eq(x.gpu, self.gpu) || !std::ptr::eq(y.gpu, self.gpu) {
            return Err(Error::InvalidArgument("buffer belongs to a different GPU"));
        }
        if x.len() != y.len() {
            return Err(Error::Lengths { buffer: x.len(), slice: y.len() });
        }
        if x.is_empty() {
            return Ok(0.0);
        }
        let n = dim(x.len())?;
        self.gpu.enter()?;
        let mut out = 0.0_f32;
        // SAFETY: validated buffers on the same GPU with matching length `n`.
        check("cublasSdot_v2", unsafe {
            (self.api.sdot)(self.handle, n, x.address, 1, y.address, 1, &mut out)
        })?;
        Ok(out)
    }

    /// `y[i] += alpha * x[i]` using `cublasSaxpy_v2`.
    pub fn saxpy(
        &self,
        alpha: f32,
        x: &Buffer<'g, f32>,
        y: &mut Buffer<'g, f32>,
    ) -> Result<(), Error> {
        if !std::ptr::eq(x.gpu, self.gpu) || !std::ptr::eq(y.gpu, self.gpu) {
            return Err(Error::InvalidArgument("buffer belongs to a different GPU"));
        }
        if x.len() != y.len() {
            return Err(Error::Lengths { buffer: x.len(), slice: y.len() });
        }
        if x.is_empty() {
            return Ok(());
        }
        let n = dim(x.len())?;
        self.gpu.enter()?;
        // SAFETY: validated buffers on the same GPU with matching length `n`.
        check("cublasSaxpy_v2", unsafe {
            (self.api.saxpy)(self.handle, n, &alpha, x.address, 1, y.address, 1)
        })
    }
}

impl Drop for Blas<'_> {
    fn drop(&mut self) {
        if self.gpu.enter().is_ok() {
            // SAFETY: handle was created in Blas::new and is destroyed once.
            unsafe {
                let _ = (self.api.destroy)(self.handle);
            }
        }
    }
}
