# Builds the C parts (obf6.c, experimental/ordc.c and the benchmark's ITCH reader) as plain shared libraries that the Python
# code loads with ctypes.
# The compiler flags depend on the compiler and on who the build is for:
#   GCC or Clang (Linux, macOS)  -O3. On x86-64 also -march=x86-64: baseline x86-64, without AVX2 or BMI2, so a wheel runs on
#                                any 64-bit PC; on ARM (Apple silicon, Graviton) it targets baseline ARMv8.
#   MSVC (Windows)               /O2 /std:c11.
#   LOBPACK_NATIVE=1             also -march=native (-mcpu=native on ARM, /arch:AVX2 with MSVC): the AVX2 and BMI2 paths where the
#                                processor has them. The library then runs only on processors like this one, so use it for a
#                                build you run yourself (local work, benchmarks) and never for wheels you hand to others.
#   LOBPACK_CFLAGS="..."         replaces the flags above (after -march=x86-64 on x86-64, so it may name its own target), e.g. "-O1 -g -fsanitize=address" or "-O3 -march=native -DNOSIMD".
# Every build writes the same bytes: the AVX2 and BMI2 paths and their plain C fallbacks give the same results.
import os, platform, shlex, sys
from setuptools import setup, Extension
from setuptools.command.build_ext import build_ext

# the C libraries the Python code loads with ctypes: (module name, source file)
LIBRARIES = [("lobpack._libobf6", "lobpack/obf6.c"),
             ("lobpack.experimental._libordc", "lobpack/experimental/ordc.c"),
             ("lobpack.benchmarks._libitch", "lobpack/benchmarks/_itch.c")]      # the benchmark's ITCH reader
DEPENDS = ["lobpack/portable.h"]                  # rebuild every library when the portability header changes
GNU_OPT, MSVC_OPT = ["-O3"], ["/O2", "/std:c11"]  # optimisation flags of every build
GNU_BASELINE_X86 = ["-march=x86-64"]              # the baseline target, named so no -march in Python's own flags can widen it
GNU_QUIET, MSVC_QUIET = ["-w"], ["/w"]            # the C is checked by the tests and fuzzers, not by compiler warnings
ARM_MACHINES = ("arm64", "aarch64")               # platform.machine() on Apple silicon and on Linux ARM
X86_64_MACHINES = ("x86_64", "amd64")             # platform.machine() on x86-64 Linux, macOS and Windows


def _native():
    """Whether LOBPACK_NATIVE asks for a build for this processor only."""
    return os.environ.get("LOBPACK_NATIVE", "") not in ("", "0")


def _targets_x86_64(machine):
    """Whether the libraries are built for x86-64; macOS cross builds (cibuildwheel) name their target in ARCHFLAGS."""
    arch = os.environ.get("ARCHFLAGS", "")
    if sys.platform == "darwin" and arch: return "x86_64" in arch and "arm64" not in arch
    return machine in X86_64_MACHINES


def cflags(compiler_type, machine=None):
    """The compiler flags for every C library of the package.

    Parameters
    ----------
    compiler_type : str
        setuptools' name for the compiler: ``'msvc'``, or ``'unix'`` for GCC and Clang.
    machine : str, optional
        The target, as `platform.machine` names it; this machine by default.

    Returns
    -------
    list of str
        The flags, which come after the ones Python itself was built with. A GCC or Clang build for x86-64 names
        ``-march=x86-64`` first (unless LOBPACK_NATIVE is set), so a ``-march`` in Python's flags cannot compile the AVX2
        paths into a library meant for any processor; LOBPACK_CFLAGS comes after it and may name a target of its own.
    """
    machine = (machine or platform.machine()).lower()
    msvc = compiler_type == "msvc"
    flags = list(GNU_BASELINE_X86) if not msvc and not _native() and _targets_x86_64(machine) else []
    if "LOBPACK_CFLAGS" in os.environ: flags += shlex.split(os.environ["LOBPACK_CFLAGS"])
    else:
        flags += MSVC_OPT if msvc else GNU_OPT
        if _native():
            flags.append("/arch:AVX2" if msvc else "-mcpu=native" if machine in ARM_MACHINES else "-march=native")
    return flags + (MSVC_QUIET if msvc else GNU_QUIET)


class BuildLib(build_ext):
    """Builds plain shared libraries for ctypes, with the flags `cflags` chooses for the compiler at hand."""

    def get_export_symbols(self, ext):
        """None: a ctypes library, not a Python module, so there is no PyInit_ function to export."""
        return []

    def build_extensions(self):
        """Set every library's flags for this compiler, then build them."""
        flags = cflags(self.compiler.compiler_type)
        for ext in self.extensions: ext.extra_compile_args = flags
        super().build_extensions()


setup(ext_modules=[Extension(name, sources=[src], depends=DEPENDS) for name, src in LIBRARIES],
      cmdclass={"build_ext": BuildLib})
