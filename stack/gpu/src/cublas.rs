// SPDX-License-Identifier: Apache-2.0

//! cuBLAS, loaded when a program asks for it. **Each declaration and constant here is taken from `cublas_api.h` and
//! `library_types.h` of CUDA 12 and 13 and trusted**, as is the library.

use crate::driver::{platform, Address, Handle};
use crate::{Buffer, Element, Error, Gpu};
use std::ffi::{c_int, c_void};

const CUBLAS_OP_N: c_int = 0;

const CUDA_R_32F: c_int = 0;
const CUDA_R_16F: c_int = 2;

const CUBLAS_COMPUTE_32F: c_int = 68;
const CUBLAS_COMPUTE_32F_FAST_TF32: c_int = 77;

const CUBLAS_GEMM_DEFAULT: c_int = -1;
const CUBLAS_GEMM_DEFAULT_TENSOR_OP: c_int = 99;

#[cfg(windows)]
fn open() -> Option<*mut c_void> {
    use std::os::windows::ffi::OsStrExt;

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LoadLibraryExW(name: *const u16, file: *mut c_void, flags: u32) -> *mut c_void;
    }

    /// The folder of the library itself, where `cublasLt` is, and System32: never the current folder, the program's or
    /// `PATH`, so a file of this name there isn't loaded.
    const DLL_LOAD_DIR_AND_SYSTEM32: u32 = 0x100 | 0x800;

    // The toolkit's installer sets it.
    let root = std::path::PathBuf::from(std::env::var_os("CUDA_PATH")?);
    if !root.is_absolute() {
        return None;
    }
    ["cublas64_13.dll", "cublas64_12.dll"].into_iter().flat_map(|name| [("bin\\x64", name), ("bin", name)]).find_map(
        |(folder, name)| {
            let path: Vec<u16> = root.join(folder).join(name).as_os_str().encode_wide().chain([0]).collect();
            // SAFETY: the path is whole and ends in 0, and the other arguments are as the function's page asks.
            let library = unsafe { LoadLibraryExW(path.as_ptr(), std::ptr::null_mut(), DLL_LOAD_DIR_AND_SYSTEM32) };
            (!library.is_null()).then_some(library)
        },
    )
}

#[cfg(target_os = "linux")]
fn open() -> Option<*mut c_void> {
    #[link(name = "dl")]
    unsafe extern "C" {
        fn dlopen(name: *const std::ffi::c_char, flags: c_int) -> *mut c_void;
    }

    const RTLD_NOW: c_int = 2;

    [c"libcublas.so.13", c"libcublas.so.12", c"libcublas.so"].into_iter().find_map(|name| {
        // SAFETY: the name ends in 0.
        let library = unsafe { dlopen(name.as_ptr(), RTLD_NOW) };
        (!library.is_null()).then_some(library)
    })
}

/// There is no cuBLAS for the other systems.
#[cfg(not(any(windows, target_os = "linux")))]
fn open() -> Option<*mut c_void> {
    None
}

macro_rules! api {
    ($($field:ident = $symbol:literal ($($argument:ty),*);)*) => {
        struct Api {
            $($field: unsafe extern "system" fn($($argument),*) -> c_int,)*
        }

        impl Api {
            /// The library's functions. It stays loaded until the process ends, so they stay good.
            fn load() -> Result<Api, Error> {
                let library = open().ok_or(Error::NoCublas)?;
                Ok(Api {
                    $($field: {
                        // SAFETY: the library is from `open`, and the name ends in 0.
                        let symbol = unsafe { platform::symbol(library, concat!($symbol, "\0")) };
                        if symbol.is_null() {
                            return Err(Error::NoCublas);
                        }
                        // SAFETY: `cublas_api.h` declares the function of this name with these types.
                        unsafe { std::mem::transmute::<*mut c_void, unsafe extern "system" fn($($argument),*) -> c_int>(symbol) }
                    },)*
                })
            }
        }
    };
}

api! {
    create = "cublasCreate_v2"(*mut Handle);
    destroy = "cublasDestroy_v2"(Handle);
    sgemm = "cublasSgemm_v2"(
        Handle, c_int, c_int, c_int, c_int, c_int, *const f32, Address, c_int, Address, c_int, *const f32, Address, c_int
    );
    gemm_ex = "cublasGemmEx"(
        Handle, c_int, c_int, c_int, c_int, c_int, *const c_void, Address, c_int, c_int, Address, c_int, c_int,
        *const c_void, Address, c_int, c_int, c_int, c_int
    );
    sdot = "cublasSdot_v2"(Handle, c_int, Address, c_int, Address, c_int, *mut f32);
    saxpy = "cublasSaxpy_v2"(Handle, c_int, *const f32, Address, c_int, Address, c_int);
}

fn check(call: &'static str, code: c_int) -> Result<(), Error> {
    if code == 0 { Ok(()) } else { Err(Error::Cublas { call, code }) }
}

fn dim(value: usize) -> Result<c_int, Error> {
    c_int::try_from(value).map_err(|_| Error::TooLarge)
}

/// The sizes of a product as cuBLAS takes them, if the lengths of the three buffers are `m * k`, `k * n` and `m * n`.
pub(crate) fn gemm_sizes(
    (m, n, k): (usize, usize, usize),
    (a, b, c): (usize, usize, usize),
) -> Result<(c_int, c_int, c_int), Error> {
    for (buffer, rows, columns) in [(a, m, k), (b, k, n), (c, m, n)] {
        let slice = rows.checked_mul(columns).ok_or(Error::TooLarge)?;
        if buffer != slice {
            return Err(Error::Lengths { buffer, slice });
        }
    }
    Ok((dim(m)?, dim(n)?, dim(k)?))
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

/// cuBLAS on one GPU. Each call waits until the GPU is done, as `Module::launch` does.
pub struct Blas<'g> {
    gpu: &'g Gpu,
    api: Api,
    handle: Handle,
}

impl<'g> Blas<'g> {
    pub(crate) fn new(gpu: &'g Gpu) -> Result<Self, Error> {
        gpu.enter()?;
        let api = Api::load()?;
        let mut handle = std::ptr::null_mut();
        // SAFETY: the pointer leads to a handle.
        check("cublasCreate_v2", unsafe { (api.create)(&mut handle) })?;
        Ok(Self { gpu, api, handle })
    }

    fn mine<T: Element>(&self, buffer: &Buffer<'_, T>) -> Result<(), Error> {
        if std::ptr::eq(buffer.gpu, self.gpu) { Ok(()) } else { Err(Error::OtherGpu) }
    }

    /// Waits also when the call failed, so that nothing uses the buffers once their borrows end.
    fn finish(&self, call: &'static str, code: c_int) -> Result<(), Error> {
        let waited = self.gpu.synchronize();
        check(call, code)?;
        waited
    }

    /// `C = alpha * A * B + beta * C`, where `A` is `m x k`, `B` is `k x n` and `C` is `m x n`, all row-major.
    #[allow(clippy::too_many_arguments)]
    pub fn sgemm(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'_, f32>,
        b: &Buffer<'_, f32>,
        beta: f32,
        c: &mut Buffer<'_, f32>,
    ) -> Result<(), Error> {
        self.mine(a)?;
        self.mine(b)?;
        self.mine(c)?;
        let (m, n, k) = gemm_sizes((m, n, k), (a.len(), b.len(), c.len()))?;
        if m == 0 || n == 0 {
            return Ok(());
        }
        self.gpu.enter()?;
        // cuBLAS is column-major, so this is `C^T = alpha * B^T * A^T + beta * C^T`. It wants a leading dimension of at
        // least 1, also where `k` is 0.
        // SAFETY: the buffers are of this GPU and have the sizes given, and `finish` waits while they are borrowed.
        let code = unsafe {
            (self.api.sgemm)(
                self.handle, CUBLAS_OP_N, CUBLAS_OP_N, n, m, k, &alpha, b.address, n, a.address, k.max(1), &beta,
                c.address, n,
            )
        };
        self.finish("cublasSgemm_v2", code)
    }

    /// As `sgemm`, but the GPU may round the inputs to TF32, which keeps 10 bits of the fraction and is faster.
    #[allow(clippy::too_many_arguments)]
    pub fn gemm_tf32(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'_, f32>,
        b: &Buffer<'_, f32>,
        beta: f32,
        c: &mut Buffer<'_, f32>,
    ) -> Result<(), Error> {
        let how = (CUDA_R_32F, CUBLAS_COMPUTE_32F_FAST_TF32, CUBLAS_GEMM_DEFAULT_TENSOR_OP);
        self.gemm_ex((m, n, k), alpha, a, b, beta, c, how)
    }

    /// As `sgemm`, with the bits of binary16 numbers in `a` and `b` (see `f32_to_f16_bits`). The sums are `f32`.
    #[allow(clippy::too_many_arguments)]
    pub fn gemm_f16_f32(
        &self,
        m: usize,
        n: usize,
        k: usize,
        alpha: f32,
        a: &Buffer<'_, u16>,
        b: &Buffer<'_, u16>,
        beta: f32,
        c: &mut Buffer<'_, f32>,
    ) -> Result<(), Error> {
        self.gemm_ex((m, n, k), alpha, a, b, beta, c, (CUDA_R_16F, CUBLAS_COMPUTE_32F, CUBLAS_GEMM_DEFAULT))
    }

    /// `input` has to be cuBLAS's name for a type of the size of `T`.
    #[allow(clippy::too_many_arguments)]
    fn gemm_ex<T: Element>(
        &self,
        sizes: (usize, usize, usize),
        alpha: f32,
        a: &Buffer<'_, T>,
        b: &Buffer<'_, T>,
        beta: f32,
        c: &mut Buffer<'_, f32>,
        (input, compute, algorithm): (c_int, c_int, c_int),
    ) -> Result<(), Error> {
        self.mine(a)?;
        self.mine(b)?;
        self.mine(c)?;
        let (m, n, k) = gemm_sizes(sizes, (a.len(), b.len(), c.len()))?;
        if m == 0 || n == 0 {
            return Ok(());
        }
        self.gpu.enter()?;
        let (alpha, beta): (*const f32, *const f32) = (&alpha, &beta);
        // SAFETY: as in `sgemm`, and with these compute types the two factors are `f32`.
        let code = unsafe {
            (self.api.gemm_ex)(
                self.handle, CUBLAS_OP_N, CUBLAS_OP_N, n, m, k, alpha.cast(), b.address, input, n, a.address, input,
                k.max(1), beta.cast(), c.address, CUDA_R_32F, n, compute, algorithm,
            )
        };
        self.finish("cublasGemmEx", code)
    }

    /// The sum of `x[i] * y[i]`.
    pub fn sdot(&self, x: &Buffer<'_, f32>, y: &Buffer<'_, f32>) -> Result<f32, Error> {
        self.mine(x)?;
        self.mine(y)?;
        x.matching(y.len())?;
        if x.is_empty() {
            return Ok(0.0);
        }
        let n = dim(x.len())?;
        self.gpu.enter()?;
        let mut sum = 0.0;
        // SAFETY: both buffers are of this GPU and have `n` numbers, and the pointer leads to an `f32`.
        let code = unsafe { (self.api.sdot)(self.handle, n, x.address, 1, y.address, 1, &mut sum) };
        self.finish("cublasSdot_v2", code)?;
        Ok(sum)
    }

    /// `y[i] += alpha * x[i]`.
    pub fn saxpy(&self, alpha: f32, x: &Buffer<'_, f32>, y: &mut Buffer<'_, f32>) -> Result<(), Error> {
        self.mine(x)?;
        self.mine(y)?;
        x.matching(y.len())?;
        if x.is_empty() {
            return Ok(());
        }
        let n = dim(x.len())?;
        self.gpu.enter()?;
        // SAFETY: both buffers are of this GPU and have `n` numbers, and `finish` waits while they are borrowed.
        let code = unsafe { (self.api.saxpy)(self.handle, n, &alpha, x.address, 1, y.address, 1) };
        self.finish("cublasSaxpy_v2", code)
    }
}

impl Drop for Blas<'_> {
    fn drop(&mut self) {
        if self.gpu.enter().is_ok() {
            // SAFETY: the handle was created once.
            unsafe { (self.api.destroy)(self.handle) };
        }
    }
}
