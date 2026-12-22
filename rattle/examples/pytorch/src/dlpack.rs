// SPDX-License-Identifier: Apache-2.0

use core::ffi::c_void;
use core::mem::{align_of, size_of};
use core::sync::atomic::{AtomicUsize, Ordering};

pub const KDL_CPU: i32 = 1;

pub const KDL_INT: u8 = 0;
pub const KDL_UINT: u8 = 1;
pub const KDL_FLOAT: u8 = 2;
pub const KDL_BFLOAT: u8 = 4;

pub const DLPACK_OK: i32 = 0;
pub const DLPACK_ERR_NULL: i32 = 1;
pub const DLPACK_ERR_DEVICE: i32 = 2;
pub const DLPACK_ERR_DTYPE: i32 = 3;
pub const DLPACK_ERR_LAYOUT: i32 = 4;
pub const DLPACK_ERR_ALIGNMENT: i32 = 5;
pub const DLPACK_ERR_ALLOC: i32 = 6;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DLDevice {
    pub device_type: i32,
    pub device_id: i32,
}

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DLDataType {
    pub code: u8,
    pub bits: u8,
    pub lanes: u16,
}

#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub struct DLTensor {
    pub data: *mut c_void,
    pub device: DLDevice,
    pub ndim: i32,
    pub dtype: DLDataType,
    pub shape: *mut i64,
    pub strides: *mut i64,
    pub byte_offset: u64,
}

#[repr(C)]
pub struct DLManagedTensor {
    pub dl_tensor: DLTensor,
    pub manager_ctx: *mut c_void,
    pub deleter: Option<unsafe extern "C" fn(*mut DLManagedTensor)>,
}

struct ManagedCtx {
    _data: Vec<f32>,
    _shape: Vec<i64>,
    _strides: Vec<i64>,
}

static LIVE_ALLOCATIONS: AtomicUsize = AtomicUsize::new(0);

/// Validate that a `DLTensor` describes a dense, C-contiguous, aligned CPU `float32` tensor.
///
/// # Safety
/// If `tensor.ndim > 0`, `tensor.shape` must be readable for `ndim` `i64` elements when non-null.
/// If `tensor.strides` is non-null and `numel > 0`, it must be readable for `ndim` `i64` elements.
unsafe fn validate_cpu_f32_contiguous(tensor: &DLTensor) -> Result<(*mut f32, usize), i32> {
    if tensor.device.device_type != KDL_CPU {
        return Err(DLPACK_ERR_DEVICE);
    }
    if tensor.dtype.code != KDL_FLOAT || tensor.dtype.bits != 32 || tensor.dtype.lanes != 1 {
        return Err(DLPACK_ERR_DTYPE);
    }
    if tensor.ndim < 0 {
        return Err(DLPACK_ERR_LAYOUT);
    }
    let ndim = tensor.ndim as usize;
    if ndim > 0 && tensor.shape.is_null() {
        return Err(DLPACK_ERR_NULL);
    }

    let mut numel: usize = 1;
    if ndim > 0 {
        // SAFETY: ndim > 0 and tensor.shape was checked non-null; caller guarantees ndim elements.
        let shape = unsafe { core::slice::from_raw_parts(tensor.shape, ndim) };
        for &dim in shape {
            if dim < 0 {
                return Err(DLPACK_ERR_LAYOUT);
            }
            let dim_usize = usize::try_from(dim).map_err(|_| DLPACK_ERR_LAYOUT)?;
            numel = numel.checked_mul(dim_usize).ok_or(DLPACK_ERR_LAYOUT)?;
        }
    }

    if numel == 0 {
        return Ok((core::ptr::null_mut(), 0));
    }

    if ndim > 0 && !tensor.strides.is_null() {
        // SAFETY: ndim > 0 and both shape and strides are non-null for a nonempty tensor.
        let shape = unsafe { core::slice::from_raw_parts(tensor.shape, ndim) };
        // SAFETY: caller guarantees ndim elements when strides is non-null.
        let strides = unsafe { core::slice::from_raw_parts(tensor.strides, ndim) };
        let mut expected: i64 = 1;
        for i in (0..ndim).rev() {
            if shape[i] > 1 {
                if strides[i] != expected {
                    return Err(DLPACK_ERR_LAYOUT);
                }
                expected = expected.checked_mul(shape[i]).ok_or(DLPACK_ERR_LAYOUT)?;
            }
        }
    }

    if tensor.data.is_null() {
        return Err(DLPACK_ERR_NULL);
    }

    let byte_len = numel.checked_mul(size_of::<f32>()).ok_or(DLPACK_ERR_LAYOUT)?;
    if byte_len > isize::MAX as usize {
        return Err(DLPACK_ERR_LAYOUT);
    }
    if tensor.byte_offset > isize::MAX as u64 {
        return Err(DLPACK_ERR_LAYOUT);
    }
    let byte_offset = tensor.byte_offset as usize;
    if byte_offset.checked_add(byte_len).is_none_or(|end| end > isize::MAX as usize) {
        return Err(DLPACK_ERR_LAYOUT);
    }

    // SAFETY: caller guarantees tensor.data + byte_offset stays within the tensor allocation.
    let ptr = unsafe { (tensor.data as *mut u8).add(byte_offset) };
    if !(ptr as usize).is_multiple_of(align_of::<f32>()) {
        return Err(DLPACK_ERR_ALIGNMENT);
    }

    Ok((ptr as *mut f32, numel))
}

unsafe extern "C" fn dlpack_deleter(managed: *mut DLManagedTensor) {
    if managed.is_null() {
        return;
    }
    // SAFETY: managed was allocated with Box::into_raw in rattle_dlpack_squared_relu_alloc
    // and DLPack guarantees the deleter is called at most once.
    let managed_box = unsafe { Box::from_raw(managed) };
    if !managed_box.manager_ctx.is_null() {
        // SAFETY: manager_ctx was allocated with Box::into_raw as Box<ManagedCtx>.
        let _ctx = unsafe { Box::from_raw(managed_box.manager_ctx as *mut ManagedCtx) };
    }
    LIVE_ALLOCATIONS.fetch_sub(1, Ordering::SeqCst);
}

/// Return the number of live `DLManagedTensor` allocations owned by this library.
#[unsafe(no_mangle)]
pub extern "C" fn rattle_dlpack_live_allocations() -> usize {
    LIVE_ALLOCATIONS.load(Ordering::SeqCst)
}

/// Apply `rattle_squared_relu` in place to a CPU C-contiguous `float32` `DLManagedTensor`.
///
/// # Safety
/// If non-null, `managed` must point to a valid `DLManagedTensor` whose buffer is exclusively
/// writable for the duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rattle_dlpack_squared_relu_inplace(managed: *mut DLManagedTensor) -> i32 {
    if managed.is_null() {
        return DLPACK_ERR_NULL;
    }
    // SAFETY: caller guarantees managed points to a valid DLManagedTensor.
    let tensor = unsafe { &(*managed).dl_tensor };
    // SAFETY: caller guarantees tensor metadata pointers are valid.
    let (ptr, numel) = match unsafe { validate_cpu_f32_contiguous(tensor) } {
        Ok(pair) => pair,
        Err(code) => return code,
    };
    if numel > 0 {
        // SAFETY: validated aligned, contiguous, CPU float32 buffer of `numel` elements.
        unsafe { crate::kernel::rattle_squared_relu(ptr, numel) };
    }
    DLPACK_OK
}

/// Compute `squared_relu` on a CPU C-contiguous `float32` `DLTensor` and export the result
/// as a newly allocated `DLManagedTensor` with `deleter` set.
///
/// # Safety
/// If non-null, `input` must point to a valid `DLTensor` readable for the duration of the call,
/// and `out_managed` must be valid for writing one `*mut DLManagedTensor`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rattle_dlpack_squared_relu_alloc(
    input: *const DLTensor,
    out_managed: *mut *mut DLManagedTensor,
) -> i32 {
    if input.is_null() || out_managed.is_null() {
        return DLPACK_ERR_NULL;
    }
    // SAFETY: caller guarantees out_managed is writable; clear it on error paths.
    unsafe { *out_managed = core::ptr::null_mut() };

    // SAFETY: caller guarantees input points to a valid DLTensor.
    let tensor = unsafe { &*input };
    // SAFETY: caller guarantees tensor metadata pointers are valid.
    let (src_ptr, numel) = match unsafe { validate_cpu_f32_contiguous(tensor) } {
        Ok(pair) => pair,
        Err(code) => return code,
    };

    let mut data: Vec<f32> = Vec::new();
    if numel > 0 {
        if data.try_reserve_exact(numel).is_err() {
            return DLPACK_ERR_ALLOC;
        }
        data.resize(numel, 0.0_f32);
        // SAFETY: validated aligned, contiguous source buffer of `numel` elements,
        // and freshly allocated destination buffer of `numel` elements.
        unsafe {
            core::ptr::copy_nonoverlapping(src_ptr, data.as_mut_ptr(), numel);
            crate::kernel::rattle_squared_relu(data.as_mut_ptr(), numel);
        }
    }

    let ndim = tensor.ndim as usize;
    let mut shape: Vec<i64> = Vec::new();
    let mut strides: Vec<i64> = Vec::new();
    if ndim > 0 {
        if shape.try_reserve_exact(ndim).is_err() || strides.try_reserve_exact(ndim).is_err() {
            return DLPACK_ERR_ALLOC;
        }
        // SAFETY: validate_cpu_f32_contiguous verified tensor.shape is non-null for ndim > 0.
        let src_shape = unsafe { core::slice::from_raw_parts(tensor.shape, ndim) };
        shape.extend_from_slice(src_shape);
        strides.resize(ndim, 1_i64);
        let mut stride: i64 = 1;
        for i in (0..ndim).rev() {
            strides[i] = stride;
            let dim = src_shape[i];
            if dim > 0 {
                stride = stride.saturating_mul(dim);
            }
        }
    }

    let data_ptr = data.as_mut_ptr() as *mut c_void;
    let shape_ptr = if ndim == 0 {
        core::ptr::null_mut()
    } else {
        shape.as_mut_ptr()
    };
    let strides_ptr = if ndim == 0 {
        core::ptr::null_mut()
    } else {
        strides.as_mut_ptr()
    };

    let ctx = Box::new(ManagedCtx {
        _data: data,
        _shape: shape,
        _strides: strides,
    });
    let ctx_ptr = Box::into_raw(ctx) as *mut c_void;

    let managed = Box::new(DLManagedTensor {
        dl_tensor: DLTensor {
            data: data_ptr,
            device: DLDevice {
                device_type: KDL_CPU,
                device_id: 0,
            },
            ndim: tensor.ndim,
            dtype: DLDataType {
                code: KDL_FLOAT,
                bits: 32,
                lanes: 1,
            },
            shape: shape_ptr,
            strides: strides_ptr,
            byte_offset: 0,
        },
        manager_ctx: ctx_ptr,
        deleter: Some(dlpack_deleter),
    });

    LIVE_ALLOCATIONS.fetch_add(1, Ordering::SeqCst);
    // SAFETY: caller guarantees out_managed is valid for writing one pointer.
    unsafe { *out_managed = Box::into_raw(managed) };
    DLPACK_OK
}

#[cfg(test)]
mod tests {
    use super::*;

    static TEST_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

    fn f32_dtype() -> DLDataType {
        DLDataType {
            code: KDL_FLOAT,
            bits: 32,
            lanes: 1,
        }
    }

    fn cpu_device() -> DLDevice {
        DLDevice {
            device_type: KDL_CPU,
            device_id: 0,
        }
    }

    #[test]
    fn abi_layout_matches_dlpack_v0_8() {
        assert_eq!(size_of::<DLDevice>(), 8);
        assert_eq!(size_of::<DLDataType>(), 4);
        assert_eq!(size_of::<DLTensor>(), 48);
        assert_eq!(size_of::<DLManagedTensor>(), 64);
    }

    #[test]
    fn rejects_invalid_inputs() {
        let _guard = TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let mut buf = [1.0_f32, -2.0, 3.0, 4.0];
        let mut shape = [2_i64, 2];
        let mut non_contig_strides = [1_i64, 2];
        let mut neg_shape = [-1_i64, 2];

        unsafe {
            assert_eq!(rattle_dlpack_squared_relu_inplace(core::ptr::null_mut()), DLPACK_ERR_NULL);

            let mut out: *mut DLManagedTensor = core::ptr::null_mut();
            assert_eq!(
                rattle_dlpack_squared_relu_alloc(core::ptr::null(), &mut out),
                DLPACK_ERR_NULL
            );

            let base = DLTensor {
                data: buf.as_mut_ptr() as *mut c_void,
                device: cpu_device(),
                ndim: 2,
                dtype: f32_dtype(),
                shape: shape.as_mut_ptr(),
                strides: core::ptr::null_mut(),
                byte_offset: 0,
            };
            assert_eq!(
                rattle_dlpack_squared_relu_alloc(&base, core::ptr::null_mut()),
                DLPACK_ERR_NULL
            );

            let cuda = DLTensor {
                device: DLDevice { device_type: 2, device_id: 0 },
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&cuda, &mut out), DLPACK_ERR_DEVICE);
            assert!(out.is_null());

            let f64_t = DLTensor {
                dtype: DLDataType { code: KDL_FLOAT, bits: 64, lanes: 1 },
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&f64_t, &mut out), DLPACK_ERR_DTYPE);

            let non_contig = DLTensor {
                strides: non_contig_strides.as_mut_ptr(),
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&non_contig, &mut out), DLPACK_ERR_LAYOUT);

            let neg = DLTensor {
                shape: neg_shape.as_mut_ptr(),
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&neg, &mut out), DLPACK_ERR_LAYOUT);

            let misaligned = DLTensor {
                byte_offset: 1,
                ..base
            };
            assert_eq!(
                rattle_dlpack_squared_relu_alloc(&misaligned, &mut out),
                DLPACK_ERR_ALIGNMENT
            );

            let null_shape = DLTensor {
                shape: core::ptr::null_mut(),
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&null_shape, &mut out), DLPACK_ERR_NULL);

            let null_data = DLTensor {
                data: core::ptr::null_mut(),
                ..base
            };
            assert_eq!(rattle_dlpack_squared_relu_alloc(&null_data, &mut out), DLPACK_ERR_NULL);
        }
    }

    #[test]
    fn alloc_and_deleter_lifecycle_and_byte_offset() {
        let _guard = TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let mut buf = [99.0_f32, -2.0, 0.0, 3.0, -5.0];
        let mut shape = [3_i64];
        let mut strides = [1_i64];
        let tensor = DLTensor {
            data: buf.as_mut_ptr() as *mut c_void,
            device: cpu_device(),
            ndim: 1,
            dtype: f32_dtype(),
            shape: shape.as_mut_ptr(),
            strides: strides.as_mut_ptr(),
            byte_offset: size_of::<f32>() as u64,
        };

        let before = rattle_dlpack_live_allocations();
        let mut out: *mut DLManagedTensor = core::ptr::null_mut();
        unsafe {
            assert_eq!(rattle_dlpack_squared_relu_alloc(&tensor, &mut out), DLPACK_OK);
            assert!(!out.is_null());
            assert_eq!(rattle_dlpack_live_allocations(), before + 1);
            let res = core::slice::from_raw_parts((*out).dl_tensor.data as *const f32, 3);
            assert_eq!(res, &[0.0, 0.0, 9.0]);
            assert_eq!((*out).dl_tensor.byte_offset, 0);
            let del = (*out).deleter.expect("deleter must be set");
            del(out);
            assert_eq!(rattle_dlpack_live_allocations(), before);
        }
        assert_eq!(buf[0], 99.0);
    }

    #[test]
    fn zero_d_scalar_and_empty_tensor() {
        let _guard = TEST_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let mut scalar = 4.0_f32;
        let scalar_t = DLTensor {
            data: (&mut scalar as *mut f32) as *mut c_void,
            device: cpu_device(),
            ndim: 0,
            dtype: f32_dtype(),
            shape: core::ptr::null_mut(),
            strides: core::ptr::null_mut(),
            byte_offset: 0,
        };
        let mut out: *mut DLManagedTensor = core::ptr::null_mut();
        unsafe {
            assert_eq!(rattle_dlpack_squared_relu_alloc(&scalar_t, &mut out), DLPACK_OK);
            assert_eq!(*((*out).dl_tensor.data as *const f32), 16.0);
            assert!((*out).dl_tensor.shape.is_null());
            assert!((*out).dl_tensor.strides.is_null());
            ((*out).deleter.unwrap())(out);
        }

        let mut empty_shape = [3_i64, 0];
        let empty_t = DLTensor {
            data: core::ptr::null_mut(),
            device: cpu_device(),
            ndim: 2,
            dtype: f32_dtype(),
            shape: empty_shape.as_mut_ptr(),
            strides: core::ptr::null_mut(),
            byte_offset: 0,
        };
        unsafe {
            assert_eq!(rattle_dlpack_squared_relu_alloc(&empty_t, &mut out), DLPACK_OK);
            assert_eq!((*out).dl_tensor.ndim, 2);
            ((*out).deleter.unwrap())(out);
        }
    }
}
