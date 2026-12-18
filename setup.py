# Builds the C part (obf6.c) as a plain shared library that obf6.py loads with ctypes.
# It needs x86-64 with AVX2 and BMI2 (any Intel or AMD processor since about 2015). LOBPACK_CFLAGS overrides the flags,
# for example LOBPACK_CFLAGS="-O3 -DNOSIMD -mbmi2" for the plain C path.
import os, shlex
from setuptools import setup, Extension
from setuptools.command.build_ext import build_ext
flags = shlex.split(os.environ.get("LOBPACK_CFLAGS", "-O3 -march=native"))
class BuildLib(build_ext):
    def get_export_symbols(self, ext): return []           # a ctypes library, not a Python module: no PyInit_ to export
setup(ext_modules=[Extension("lobpack._libobf6", sources=["lobpack/obf6.c"], extra_compile_args=flags + ["-w"]),
                   Extension("lobpack.experimental._libordc", sources=["lobpack/experimental/ordc.c"], extra_compile_args=flags + ["-w"]),
                   Extension("lobpack.benchmarks._libitch", sources=["lobpack/benchmarks/_itch.c"], extra_compile_args=["-O2", "-w"])],
      cmdclass={"build_ext": BuildLib})
