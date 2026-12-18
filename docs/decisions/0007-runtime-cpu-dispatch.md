# 0007. Wheels carry a baseline and an x86-64-v3 build and the processor picks one at import

**Status:** Accepted (December 2026)

## Context
The C core has AVX2 and BMI2 paths with plain C fallbacks that write the same bytes. Building with `-march=native` makes a
library that crashes on older processors, so the portable build targets baseline x86-64, which leaves the faster paths out of
every wheel: reads on Coinbase ETH went from about 10 ms to 15-17 ms in a rough check, and writes were about 15% slower. Almost
every x86-64 machine in use today has AVX2 and BMI2. NumPy, simdjson and others solve this by compiling the hot code more than
once and choosing at run time.

## Decision
On x86-64, `setup.py` compiles each C file twice: a baseline library (`_libobf6`, `_libordc`) and an x86-64-v3 copy
(`_libobf6_x86v3`, `_libordc_x86v3`) built with `-mavx2 -mbmi -mbmi2 -mlzcnt -mpopcnt` (GCC, Clang) or `/arch:AVX2` (MSVC).
At import, `lobpack/_cpu.py` asks the baseline library, which runs everywhere, what the processor offers (`cpuid`, plus
`xgetbv` to check that the operating system saves the AVX registers) and loads the x86-64-v3 copies only if AVX2, BMI1, BMI2,
LZCNT and POPCNT are all there. `LOBPACK_CPU=baseline` forces the baseline copy and `LOBPACK_CPU=x86-64-v3` insists on the
other; `lobpack.cpu_features()` and `lobpack info` say which is loaded. ARM has one build.

Whole libraries are duplicated rather than single functions (`__attribute__((target))` clones or function pointers inside one
library) because the Python side already reaches the C through ctypes by name: choosing a file at import needs no change to
the C code, works the same with GCC, Clang and MSVC, and lets the compiler inline the bit helpers into the hot loops of each
copy. FMA is left out of the x86-64-v3 flags, so the compiler cannot fuse a multiply and an add and round differently.

AMD Zen 1 and Zen 2 have BMI2 but run `pdep` as slow microcode. The per-order codec's x86-64-v3 copy keeps `pdep` and
`lobpack/_cpu.py` switches it off on those processors (`ordc_use_pdep`), as a `-march=native` build there already left it out.

## Consequences
Wheels for x86-64 are portable and get the fast paths on processors from about 2015 on. Each wheel holds two copies of the
libraries (a few hundred KB more). Both copies must give the same bytes: a test runs both in separate processes and compares
everything they write and read, and CI fuzzes both under AddressSanitizer. `LOBPACK_NATIVE=1` still builds one library for
the machine at hand, without the second copy. AVX-512 or ARM NEON paths would be further copies chosen the same way.
