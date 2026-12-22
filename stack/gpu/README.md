# gpu

Runs kernels on NVIDIA GPUs through the CUDA driver: it loads a module of PTX, allocates the device's memory, copies to and from it, and launches kernels, at once or on a stream that events time. It loads `nvcuda.dll` or `libcuda.so.1` when a program asks for a GPU, so it needs no CUDA toolkit, and a program that has it starts on a machine with no driver. Tracked in [#41](https://github.com/rattle-foundation/rattle/issues/41).

`Gpu::blas` adds dynamic cuBLAS bindings (`cublas64_13.dll` / `cublas64_12.dll` with `%CUDA_PATH%` fallbacks on Windows; `libcublas.so.13` / `libcublas.so.12` / `libcublas.so` on Linux) for row-major `sgemm`, `gemm_tf32`, `gemm_f16_f32` (with IEEE-754 helper `f32_to_f16_bits`), `sdot`, `saxpy`, and stream binding via `Blas::set_stream`. On a machine without cuBLAS, `Gpu::blas` returns `Error::NoCublas`.

**Nothing here is proved.** It trusts the driver, cuBLAS, the GPU and the declarations of `src/driver.rs` and `src/cublas.rs`. On Linux `libcuda.so.1` and `libcublas.so` are found by name, as by every CUDA program, so whoever sets `LD_LIBRARY_PATH` for the process chooses the library. A launch is `unsafe`: the number and types of a kernel's arguments are checked against its PTX, and nothing checks what the kernel does with them.

The PTX may come from [`emit_ptx`](../../rattle/docs/REFERENCE.md), which writes it from Rattle, or be written by hand. `gpu FILE.ptx` runs the kernel `vector_add` of a module and compares each sum with the host's.

## Tests

The tests that launch kernels need a GPU. Where there is none, as on CI, they say so and launch nothing, so CI checks that this builds and refuses cleanly, not that kernels run. They were run on Windows 11 with an RTX 5070. No one has run them on Linux.
