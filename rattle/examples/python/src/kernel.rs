// SPDX-License-Identifier: Apache-2.0

pub const ERR_OK: i32 = 0;
pub const ERR_LEN_MISMATCH: i32 = 1;
pub const ERR_NULL_PTR: i32 = 2;

/// Compute the dot product of two `f32` slices into `out`.
///
/// Returns `0` on success, `1` if `a_len != b_len` (without writing `out`),
/// or `2` if a required pointer is null.
///
/// # Safety
/// For `a_len > 0`, `a` and `b` must be valid, aligned, initialized pointers
/// for `a_len` elements for the duration of the call. When non-null, `out`
/// must be valid and exclusively writable for one `f32`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rattle_dot_f32(
    a: *const f32,
    a_len: usize,
    b: *const f32,
    b_len: usize,
    out: *mut f32,
) -> i32 {
    if out.is_null() {
        return ERR_NULL_PTR;
    }
    if a_len != b_len {
        return ERR_LEN_MISMATCH;
    }
    if a_len == 0 {
        // SAFETY: caller guarantees out is valid and exclusively writable.
        unsafe { *out = 0.0 };
        return ERR_OK;
    }
    if a.is_null() || b.is_null() {
        return ERR_NULL_PTR;
    }
    // SAFETY: caller guarantees non-null pointers cover a_len initialized f32 values.
    let xs = unsafe { core::slice::from_raw_parts(a, a_len) };
    // SAFETY: caller guarantees non-null pointers cover a_len initialized f32 values.
    let ys = unsafe { core::slice::from_raw_parts(b, a_len) };
    let mut acc = 0.0_f32;
    for i in 0..a_len {
        acc += xs[i] * ys[i];
    }
    // SAFETY: caller guarantees out is valid and exclusively writable.
    unsafe { *out = acc };
    ERR_OK
}

/// Write `relu(src[i])^2` into `dst[i]`.
///
/// Returns `0` on success, `1` if `src_len != dst_len`,
/// or `2` if a required pointer is null when `src_len > 0`.
///
/// # Safety
/// For `src_len > 0`, `src` must be valid for reading `src_len` `f32` values,
/// and `dst` must be valid for exclusively writing `src_len` `f32` values,
/// with no overlap between `src` and `dst`.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rattle_squared_relu_into(
    src: *const f32,
    src_len: usize,
    dst: *mut f32,
    dst_len: usize,
) -> i32 {
    if src_len != dst_len {
        return ERR_LEN_MISMATCH;
    }
    if src_len == 0 {
        return ERR_OK;
    }
    if src.is_null() || dst.is_null() {
        return ERR_NULL_PTR;
    }
    // SAFETY: caller guarantees valid non-overlapping buffers of src_len f32 values.
    let xs = unsafe { core::slice::from_raw_parts(src, src_len) };
    // SAFETY: caller guarantees valid non-overlapping mutable buffer of src_len f32 values.
    let ys = unsafe { core::slice::from_raw_parts_mut(dst, src_len) };
    for i in 0..src_len {
        let x = xs[i];
        ys[i] = if x <= 0.0 { 0.0 } else { x * x };
    }
    ERR_OK
}

/// Multiply every element of `data` by `factor` in place.
///
/// Returns `0` on success or `2` if `len > 0` and `data` is null.
///
/// # Safety
/// For `len > 0`, `data` must be valid, aligned, initialized, and exclusively
/// writable for `len` `f32` values for the duration of the call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn rattle_scale_f32_inplace(
    data: *mut f32,
    len: usize,
    factor: f32,
) -> i32 {
    if len == 0 {
        return ERR_OK;
    }
    if data.is_null() {
        return ERR_NULL_PTR;
    }
    // SAFETY: caller guarantees exclusive access to len initialized f32 values.
    let values = unsafe { core::slice::from_raw_parts_mut(data, len) };
    for value in values {
        *value *= factor;
    }
    ERR_OK
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dot_handles_values_empty_and_errors() {
        let a = [1.0_f32, -2.0, 3.0];
        let b = [4.0_f32, 5.0, 6.0];
        let mut out = 99.0_f32;
        unsafe {
            assert_eq!(rattle_dot_f32(a.as_ptr(), a.len(), b.as_ptr(), b.len(), &mut out), ERR_OK);
            assert_eq!(out, 12.0);

            out = 77.0;
            assert_eq!(
                rattle_dot_f32(a.as_ptr(), a.len(), b.as_ptr(), 2, &mut out),
                ERR_LEN_MISMATCH
            );
            assert_eq!(out, 77.0);

            assert_eq!(
                rattle_dot_f32(core::ptr::null(), 0, core::ptr::null(), 0, &mut out),
                ERR_OK
            );
            assert_eq!(out, 0.0);

            assert_eq!(
                rattle_dot_f32(a.as_ptr(), 3, b.as_ptr(), 3, core::ptr::null_mut()),
                ERR_NULL_PTR
            );
            assert_eq!(
                rattle_dot_f32(core::ptr::null(), 1, b.as_ptr(), 1, &mut out),
                ERR_NULL_PTR
            );
        }
    }

    #[test]
    fn squared_relu_into_and_scale_inplace() {
        let src = [-3.0_f32, 0.0, 2.5, f32::NAN, f32::NEG_INFINITY, f32::INFINITY];
        let mut dst = [0.0_f32; 6];
        unsafe {
            assert_eq!(
                rattle_squared_relu_into(src.as_ptr(), src.len(), dst.as_mut_ptr(), dst.len()),
                ERR_OK
            );
            assert_eq!(dst[0], 0.0);
            assert_eq!(dst[1], 0.0);
            assert_eq!(dst[2], 6.25);
            assert!(dst[3].is_nan());
            assert_eq!(dst[4], 0.0);
            assert!(dst[5].is_infinite() && dst[5] > 0.0);

            assert_eq!(
                rattle_squared_relu_into(src.as_ptr(), 3, dst.as_mut_ptr(), 2),
                ERR_LEN_MISMATCH
            );
            assert_eq!(
                rattle_squared_relu_into(core::ptr::null(), 0, core::ptr::null_mut(), 0),
                ERR_OK
            );
            assert_eq!(
                rattle_squared_relu_into(core::ptr::null(), 1, dst.as_mut_ptr(), 1),
                ERR_NULL_PTR
            );

            let mut vals = [1.0_f32, -2.0, 3.5];
            assert_eq!(rattle_scale_f32_inplace(vals.as_mut_ptr(), vals.len(), -2.0), ERR_OK);
            assert_eq!(vals, [-2.0, 4.0, -7.0]);
            assert_eq!(rattle_scale_f32_inplace(core::ptr::null_mut(), 0, 5.0), ERR_OK);
            assert_eq!(rattle_scale_f32_inplace(core::ptr::null_mut(), 1, 5.0), ERR_NULL_PTR);
        }
    }
}
