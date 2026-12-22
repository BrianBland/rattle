//! The tests that launch kernels run where there is a GPU, and say so where there is none, as on CI.

use super::*;
use gpu_core::{Dim3, Param};

/// `vector_add(a, b, out, n)` adds two arrays of `f32`, one thread for each element.
const ADD: &str = "
.version 8.0
.target sm_70
.address_size 64
.visible .entry vector_add(.param .u64 a, .param .u64 b, .param .u64 out, .param .u32 n)
{
    .reg .pred %p;
    .reg .u32 %r<5>;
    .reg .u64 %rd<8>;
    .reg .f32 %f<3>;
    mov.u32 %r0, %ctaid.x;
    mov.u32 %r1, %ntid.x;
    mov.u32 %r2, %tid.x;
    mad.lo.u32 %r3, %r0, %r1, %r2;
    ld.param.u32 %r4, [n];
    setp.ge.u32 %p, %r3, %r4;
    @%p ret;
    ld.param.u64 %rd0, [a];
    ld.param.u64 %rd1, [b];
    ld.param.u64 %rd2, [out];
    mul.wide.u32 %rd3, %r3, 4;
    add.u64 %rd4, %rd0, %rd3;
    add.u64 %rd5, %rd1, %rd3;
    add.u64 %rd6, %rd2, %rd3;
    ld.global.f32 %f0, [%rd4];
    ld.global.f32 %f1, [%rd5];
    add.f32 %f2, %f0, %f1;
    st.global.f32 [%rd6], %f2;
    ret;
}
";

/// The first GPU, unless this machine has no driver or no GPU.
fn first() -> Option<Gpu> {
    match Gpu::new(0) {
        Ok(gpu) => Some(gpu),
        // `CUDA_ERROR_NO_DEVICE`.
        Err(Error::NoDriver | Error::Driver { code: 100, .. }) => {
            eprintln!("no GPU here: nothing was launched");
            None
        }
        Err(error) => panic!("{error}"),
    }
}

fn numbers(count: usize, step: f32) -> Vec<f32> {
    (0..count).map(|i| i as f32 * step).collect()
}

fn add_arguments(a: &Buffer<f32>, b: &Buffer<f32>, out: &Buffer<f32>, count: usize) -> [Arg; 4] {
    [a.arg(), b.arg(), out.arg(), Arg::U32(count as u32)]
}

#[test]
fn a_gpu_that_is_not_there_is_an_error() {
    assert!(Gpu::new(10_000).is_err());
    assert!(matches!(Gpu::new(u32::MAX), Err(Error::TooLarge | Error::NoDriver | Error::OldDriver(_))));
}

#[test]
fn a_kernel_adds_two_arrays_and_leaves_what_is_past_them() {
    let Some(gpu) = first() else { return };
    assert!(!gpu.name().unwrap().is_empty());
    let module = gpu.load(ADD).unwrap();
    for count in [1, 3, 256, 300, 10_000] {
        let a = gpu.buffer_from(&numbers(count, 1.0)).unwrap();
        let b = gpu.buffer_from(&numbers(count, 0.5)).unwrap();
        let out = gpu.buffer_from(&vec![-1.0f32; count + 37]).unwrap();
        let launch = Launch::over(count as u32, 256).unwrap();
        // SAFETY: each buffer has `count` numbers or more.
        unsafe { module.launch("vector_add", &launch, &add_arguments(&a, &b, &out, count)).unwrap() };
        let mut got = vec![0.0; count + 37];
        out.read(&mut got).unwrap();
        let mut expected = numbers(count, 1.5);
        expected.resize(count + 37, -1.0);
        assert_eq!(got, expected, "{count}");
    }
}

#[test]
fn a_stream_copies_launches_and_times() {
    let Some(gpu) = first() else { return };
    let module = gpu.load(ADD).unwrap();
    let count = 100_000;
    let mut host = gpu.pinned::<f32>(count).unwrap();
    host.copy_from_slice(&numbers(count, 1.0));
    let mut back = gpu.pinned::<f32>(count).unwrap();
    let a = gpu.buffer::<f32>(count).unwrap();
    let out = gpu.buffer::<f32>(count).unwrap();
    let stream = gpu.stream().unwrap();
    let (before, after) = (gpu.event().unwrap(), gpu.event().unwrap());

    stream.record(&before).unwrap();
    stream
        .scope(|scope| {
            scope.write(&a, &host)?;
            let launch = Launch::over(count as u32, 256).unwrap();
            // SAFETY: the buffers have `count` numbers and live longer than the scope.
            unsafe { scope.launch(&module, "vector_add", &launch, &add_arguments(&a, &a, &out, count))? };
            scope.read(&out, &mut back)
        })
        .unwrap();
    stream.record(&after).unwrap();
    after.synchronize().unwrap();

    assert_eq!(&back[..], &numbers(count, 2.0)[..]);
    let milliseconds = after.since(&before).unwrap();
    assert!(milliseconds >= 0.0, "{milliseconds}");
}

#[test]
fn what_cannot_be_right_is_refused_before_the_driver_runs_it() {
    let Some(gpu) = first() else { return };
    let module = gpu.load(ADD).unwrap();
    let a = gpu.buffer::<f32>(4).unwrap();
    let launch = Launch::over(4, 4).unwrap();
    let launched = |kernel: &str, launch: &Launch, arguments: &[Arg]| {
        // SAFETY: nothing of this is launched.
        unsafe { module.launch(kernel, launch, arguments) }
    };
    let right = add_arguments(&a, &a, &a, 4);
    assert!(matches!(launched("absent", &launch, &right), Err(Error::NoKernel(_))));
    let short = launched("vector_add", &launch, &right[..3]);
    assert!(matches!(short, Err(Error::Arguments(ArgError::Count { declared: 4, given: 3 }))));
    let wrong = launched("vector_add", &launch, &[right[0], right[1], right[2], Arg::U64(4)]);
    assert!(matches!(wrong, Err(Error::Arguments(ArgError::Type { at: 3, declared: Param::Bits(32) }))));
    let large = Launch { block: Dim3::line(2048), ..launch };
    assert!(matches!(launched("vector_add", &large, &right), Err(Error::Launch(LaunchError::BlockTooLarge))));

    assert!(matches!(a.write(&[0.0; 5]), Err(Error::Lengths { buffer: 4, slice: 5 })));
    assert!(matches!(gpu.load(".version 8.0\nnonsense"), Err(Error::Module(_))));
    assert!(matches!(gpu.buffer::<f64>(usize::MAX), Err(Error::TooLarge)));
    assert!(gpu.buffer::<f32>(0).unwrap().is_empty());
    assert!(gpu.pinned::<f32>(0).unwrap().is_empty());
}

#[test]
fn f32_to_f16_bits_rounds_to_the_nearest_and_ties_to_even() {
    assert_eq!(f32_to_f16_bits(0.0), 0x0000);
    assert_eq!(f32_to_f16_bits(-0.0), 0x8000);
    assert_eq!(f32_to_f16_bits(1.0), 0x3C00);
    assert_eq!(f32_to_f16_bits(-2.0), 0xC000);
    assert_eq!(f32_to_f16_bits(0.5), 0x3800);
    assert_eq!(f32_to_f16_bits(f32::INFINITY), 0x7C00);
    assert_eq!(f32_to_f16_bits(f32::NEG_INFINITY), 0xFC00);
    assert_eq!(f32_to_f16_bits(f32::NAN) & 0x7C00, 0x7C00);
    assert_ne!(f32_to_f16_bits(f32::NAN) & 0x03FF, 0);
    // Halfway between two numbers, the even one; past it, the nearest.
    assert_eq!(f32_to_f16_bits(2049.0), 0x6800);
    assert_eq!(f32_to_f16_bits(2051.0), 0x6802);
    assert_eq!(f32_to_f16_bits(2049.0_f32.next_up()), 0x6801);
    // The carry goes into the exponent, and at the top to infinity.
    assert_eq!(f32_to_f16_bits(4095.0), 0x6C00);
    assert_eq!(f32_to_f16_bits(65520.0_f32.next_down()), 0x7BFF);
    assert_eq!(f32_to_f16_bits(65520.0), 0x7C00);
    assert_eq!(f32_to_f16_bits(-f32::MAX), 0xFC00);
    // Subnormal numbers: the smallest, half of it (a tie, to 0), and the step up to the normal ones.
    let least = 2.0_f32.powi(-24);
    assert_eq!(f32_to_f16_bits(least), 0x0001);
    assert_eq!(f32_to_f16_bits(least / 2.0), 0x0000);
    assert_eq!(f32_to_f16_bits((least / 2.0).next_up()), 0x0001);
    assert_eq!(f32_to_f16_bits(least * 1.5), 0x0002);
    assert_eq!(f32_to_f16_bits(least * 1023.5), 0x0400);
    assert_eq!(f32_to_f16_bits(-least / 4.0), 0x8000);
}

#[test]
fn a_product_takes_only_buffers_of_its_sizes() {
    use crate::cublas::gemm_sizes;
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 12, 8)), Ok((2, 4, 3))));
    assert!(matches!(gemm_sizes((2, 4, 3), (5, 12, 8)), Err(Error::Lengths { buffer: 5, slice: 6 })));
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 8, 8)), Err(Error::Lengths { buffer: 8, slice: 12 })));
    assert!(matches!(gemm_sizes((2, 4, 3), (6, 12, 12)), Err(Error::Lengths { buffer: 12, slice: 8 })));
    assert!(matches!(gemm_sizes((usize::MAX, 1, 2), (0, 2, 0)), Err(Error::TooLarge)));
    assert!(matches!(gemm_sizes((1 << 31, 0, 0), (0, 0, 0)), Err(Error::TooLarge)));
}

fn cpu_gemm(m: usize, n: usize, k: usize, alpha: f32, a: &[f32], b: &[f32], beta: f32, c: &[f32]) -> Vec<f32> {
    let mut out = vec![0.0_f32; m * n];
    for i in 0..m {
        for j in 0..n {
            let mut acc = 0.0_f32;
            for p in 0..k {
                acc += a[i * k + p] * b[p * n + j];
            }
            out[i * n + j] = alpha * acc + beta * c[i * n + j];
        }
    }
    out
}

#[test]
fn cublas_multiplies_and_adds_as_the_host_does() {
    let Some(gpu) = first() else { return };
    let blas = match gpu.blas() {
        Ok(b) => b,
        Err(Error::NoCublas) => {
            eprintln!("no cuBLAS library here: skipping cuBLAS GPU test");
            return;
        }
        Err(e) => panic!("{e}"),
    };

    // Rectangular sgemm 17x23 * 23x19 with alpha and beta.
    let (m, n, k) = (17, 19, 23);
    let a_h: Vec<f32> = (0..m * k).map(|i| ((i % 11) as f32 - 5.0) * 0.25).collect();
    let b_h: Vec<f32> = (0..k * n).map(|i| ((i % 7) as f32 - 3.0) * 0.5).collect();
    let c_h: Vec<f32> = (0..m * n).map(|i| ((i % 5) as f32) * 0.1).collect();
    let a_d = gpu.buffer_from(&a_h).unwrap();
    let b_d = gpu.buffer_from(&b_h).unwrap();
    let mut c_d = gpu.buffer_from(&c_h).unwrap();
    blas.sgemm(m, n, k, 1.5, &a_d, &b_d, -0.5, &mut c_d).unwrap();
    let mut got = vec![0.0_f32; m * n];
    c_d.read(&mut got).unwrap();
    let exp = cpu_gemm(m, n, k, 1.5, &a_h, &b_h, -0.5, &c_h);
    for (i, (&g, &e)) in got.iter().zip(exp.iter()).enumerate() {
        assert!((g - e).abs() < 1e-4, "sgemm rect mismatch at {i}: {g} vs {e}");
    }

    // 256x256x256 sgemm.
    let s = 256;
    let a2: Vec<f32> = (0..s * s).map(|i| ((i * 7) % 13) as f32 * 0.0625 - 0.3).collect();
    let b2: Vec<f32> = (0..s * s).map(|i| ((i * 5) % 11) as f32 * 0.0625 - 0.2).collect();
    let c2 = vec![0.0_f32; s * s];
    let a2_d = gpu.buffer_from(&a2).unwrap();
    let b2_d = gpu.buffer_from(&b2).unwrap();
    let mut c2_d = gpu.buffer_from(&c2).unwrap();
    blas.sgemm(s, s, s, 1.0, &a2_d, &b2_d, 0.0, &mut c2_d).unwrap();
    let mut got2 = vec![0.0_f32; s * s];
    c2_d.read(&mut got2).unwrap();
    let exp2 = cpu_gemm(s, s, s, 1.0, &a2, &b2, 0.0, &c2);
    for (i, (&g, &e)) in got2.iter().zip(exp2.iter()).enumerate() {
        assert!((g - e).abs() < 1e-3, "sgemm 256 mismatch at {i}: {g} vs {e}");
    }

    // 64x64x64 TF32 GEMM.
    let t = 64;
    let at: Vec<f32> = (0..t * t).map(|i| ((i % 9) as f32 - 4.0) * 0.125).collect();
    let bt: Vec<f32> = (0..t * t).map(|i| ((i % 7) as f32 - 3.0) * 0.125).collect();
    let ct = vec![0.0_f32; t * t];
    let at_d = gpu.buffer_from(&at).unwrap();
    let bt_d = gpu.buffer_from(&bt).unwrap();
    let mut ct_d = gpu.buffer_from(&ct).unwrap();
    blas.gemm_tf32(t, t, t, 1.0, &at_d, &bt_d, 0.0, &mut ct_d).unwrap();
    let mut gott = vec![0.0_f32; t * t];
    ct_d.read(&mut gott).unwrap();
    let expt = cpu_gemm(t, t, t, 1.0, &at, &bt, 0.0, &ct);
    for (i, (&g, &e)) in gott.iter().zip(expt.iter()).enumerate() {
        assert!((g - e).abs() < 1e-1, "tf32 mismatch at {i}: {g} vs {e}");
    }

    // 32x32x32 FP16->FP32 GEMM.
    let h = 32;
    let ah_f: Vec<f32> = (0..h * h).map(|i| ((i % 5) as f32 - 2.0) * 0.5).collect();
    let bh_f: Vec<f32> = (0..h * h).map(|i| ((i % 7) as f32 - 3.0) * 0.25).collect();
    let ah_u16: Vec<u16> = ah_f.iter().copied().map(f32_to_f16_bits).collect();
    let bh_u16: Vec<u16> = bh_f.iter().copied().map(f32_to_f16_bits).collect();
    let ch = vec![0.0_f32; h * h];
    let ah_d = gpu.buffer_from(&ah_u16).unwrap();
    let bh_d = gpu.buffer_from(&bh_u16).unwrap();
    let mut ch_d = gpu.buffer_from(&ch).unwrap();
    blas.gemm_f16_f32(h, h, h, 1.0, &ah_d, &bh_d, 0.0, &mut ch_d).unwrap();
    let mut goth = vec![0.0_f32; h * h];
    ch_d.read(&mut goth).unwrap();
    let exph = cpu_gemm(h, h, h, 1.0, &ah_f, &bh_f, 0.0, &ch);
    for (i, (&g, &e)) in goth.iter().zip(exph.iter()).enumerate() {
        assert!((g - e).abs() < 1e-2, "f16->f32 mismatch at {i}: {g} vs {e}");
    }

    // sdot and saxpy on 1000 elements.
    let len = 1000;
    let x: Vec<f32> = (0..len).map(|i| (i % 13) as f32 * 0.25 - 1.5).collect();
    let y: Vec<f32> = (0..len).map(|i| (i % 7) as f32 * 0.5 - 1.0).collect();
    let x_d = gpu.buffer_from(&x).unwrap();
    let mut y_d = gpu.buffer_from(&y).unwrap();
    let dot_gpu = blas.sdot(&x_d, &y_d).unwrap();
    let dot_cpu: f32 = x.iter().zip(y.iter()).map(|(&a, &b)| a * b).sum();
    assert!((dot_gpu - dot_cpu).abs() < 1e-3, "sdot mismatch: {dot_gpu} vs {dot_cpu}");

    blas.saxpy(2.25, &x_d, &mut y_d).unwrap();
    let mut y_out = vec![0.0_f32; len];
    y_d.read(&mut y_out).unwrap();
    for i in 0..len {
        let e = y[i] + 2.25 * x[i];
        assert!((y_out[i] - e).abs() < 1e-4, "saxpy mismatch at {i}: {} vs {e}", y_out[i]);
    }

    // With nothing to sum, `beta * C` is left.
    let none = gpu.buffer::<f32>(0).unwrap();
    let none_f16 = gpu.buffer::<u16>(0).unwrap();
    let mut left = gpu.buffer_from(&[1.0_f32, 2.0, 3.0, 4.0]).unwrap();
    blas.sgemm(2, 2, 0, 1.0, &none, &none, 0.5, &mut left).unwrap();
    blas.gemm_tf32(2, 2, 0, 1.0, &none, &none, 0.5, &mut left).unwrap();
    blas.gemm_f16_f32(2, 2, 0, 1.0, &none_f16, &none_f16, 0.5, &mut left).unwrap();
    let mut got_left = [0.0_f32; 4];
    left.read(&mut got_left).unwrap();
    assert_eq!(got_left, [0.125, 0.25, 0.375, 0.5]);

    let other = Gpu::new(0).unwrap();
    let theirs = other.buffer::<f32>(len).unwrap();
    assert!(matches!(blas.sdot(&x_d, &theirs), Err(Error::OtherGpu)));

    // Empty and mismatch paths.
    let e0 = gpu.buffer::<f32>(0).unwrap();
    let mut e1 = gpu.buffer::<f32>(0).unwrap();
    assert_eq!(blas.sdot(&e0, &e0).unwrap(), 0.0);
    blas.saxpy(1.0, &e0, &mut e1).unwrap();
    let b_12 = gpu.buffer::<f32>(12).unwrap();
    blas.sgemm(0, 4, 3, 1.0, &e0, &b_12, 0.0, &mut e1).unwrap();
    assert!(matches!(blas.sdot(&e0, &x_d), Err(Error::Lengths { buffer: 0, slice: 1000 })));
    assert!(matches!(blas.saxpy(1.0, &e0, &mut y_d), Err(Error::Lengths { buffer: 0, slice: 1000 })));
    assert!(matches!(blas.sgemm(2, 2, 2, 1.0, &a_d, &b_d, 0.0, &mut c_d), Err(Error::Lengths { .. })));
}
