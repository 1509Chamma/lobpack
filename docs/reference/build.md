# Build

On x86-64 lobpack carries two copies of its C code and loads the faster one the processor can run. See
[choosing options](../user-guide/options.md#build-flags) and [decision 0007](../decisions/0007-runtime-cpu-dispatch.md).

::: lobpack.cpu_features
