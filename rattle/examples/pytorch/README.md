# A Rattle operator for PyTorch

This example registers `torch.ops.rattle.squared_relu` for strided CPU
float32 tensors. It computes `relu(x) ** 2` in Rattle. PyTorch owns the
output and supplies the backward formula and fake implementation.

## Run on x86-64 Linux

Follow the [Rattle build instructions](../../README.md#building-from-source)
and use a Python environment with PyTorch 2.4 or newer. From the directory
containing Rattle's `MODULE.bazel`, run

```sh
bazel build //examples/pytorch:shared
python examples/pytorch/test_ops.py bazel-bin/examples/pytorch/shared
```

Load the **joined** file named `shared` once per Python process. The
intermediate image lacks the Rattle code. For example, from the same directory

```python
import torch
from examples.pytorch.rattle_ops import register

register("bazel-bin/examples/pytorch/shared")
x = torch.tensor([-2.0, 0.0, 3.0], requires_grad=True)
y = torch.ops.rattle.squared_relu(x)
y.sum().backward()
print(y, x.grad)  # [0, 0, 9] and [0, 0, 6]
```

## Boundary and limitations

The [shared image](../../tests/ffi/images/BUILD.bazel) pattern lets Python
call the C export directly. The kernel uses Rattle's Rust dialect. The wrapper
clones the input into contiguous storage before taking a pointer, so the
kernel can write the result without changing the input or handling strides.
The call is synchronous and keeps the tensor alive. Empty tensors return
before the kernel forms a slice. The fake implementation accesses no data.

The kernel is built unproved (`proved = False`). This example relies on the
caller to satisfy the safety requirements of `core::slice::from_raw_parts_mut`.
For a nonempty tensor, the pointer must be aligned and valid for exclusive
access to the specified number of initialized `f32` elements in one allocation
for the duration of the call. The joined library has no executable-level proof.

This example does not require a Python extension generator, NumPy, or a GPU.

## DLPack tensor exchange (zero-copy out, one copy in)

`src/dlpack.rs` and `rattle_dlpack.py` add DLPack v0.8 (`DLManagedTensor`)
import and export for CPU C-contiguous `float32` tensors:

- `rattle_dlpack_squared_relu_alloc`: **zero-copy out, one copy in** —
  validates the input `DLTensor` (device, dtype, shape, C-contiguous strides,
  `byte_offset` overflow, and 4-byte alignment), copies the input into a fresh
  buffer, computes `relu(x) ** 2`, and returns a `DLManagedTensor` with a
  deleter callback that PyTorch (`torch.from_dlpack`) or NumPy
  (`np.from_dlpack`) consumes with no extra copy. Because DLPack v0.8 carries
  no buffer size, ensuring `byte_offset + byte_len` stays inside the
  underlying allocation is the caller's duty.
- `rattle_dlpack_squared_relu_inplace`: **zero-copy** — applies
  `rattle_squared_relu` directly to the buffer described by a `DLManagedTensor`
  (including sliced views with a nonzero `byte_offset`). Because DLPack v0.8
  has no read-only flag, the caller must ensure the buffer is writable.
- `rattle_dlpack_live_allocations`: tracks live Rattle-owned
  `DLManagedTensor` allocations so tests verify zero leaks on both consumed
  and unconsumed capsules.

Run the DLPack tests against the built shared library (with PyTorch and NumPy
installed):

```sh
python examples/pytorch/test_dlpack.py PATH_TO_LIBRARY
```

On Windows with `rustc` and Python 3.12 (without Bazel), the library exports
can be compiled directly from `src/kernel.rs` and `src/dlpack.rs` as a `cdylib`
and tested with both `test_ops.py` and `test_dlpack.py`.
