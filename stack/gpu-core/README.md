# gpu-core

What launching a kernel on an NVIDIA GPU needs and no GPU: the shape of a launch, a kernel's parameters as its PTX declares them, and the check of the arguments against them. It has no `unsafe` code. [`gpu`](../gpu/README.md) does the calls of the driver. Tracked in [#41](https://github.com/rattle-foundation/rattle/issues/41).

**Nothing here is proved.**
