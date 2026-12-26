# Builds the C parts (level_blocks.c, experimental/ordc.c and the benchmark's ITCH reader) as plain shared libraries that the Python
# code loads with ctypes. The compiler flags depend on the compiler and on who the build is for:
#   GCC or Clang (Linux, macOS)  -O3. On x86-64 also -march=x86-64: baseline x86-64, without AVX2 or BMI2, so the library runs
#                                on any 64-bit PC; on ARM (Apple silicon, Graviton) it targets baseline ARMv8.
#   MSVC (Windows)               /O2 /std:c11.
#   x86-64 also gets a second    each codec is built a second time for x86-64-v3 processors (AVX2, BMI1, BMI2, LZCNT, POPCNT:
#   copy of each codec           Intel from 2013, AMD from 2015) as _liblevel_blocks_x86v3 and _libordc_x86v3. carnet/_cpu.py asks the
#                                processor at import which copy it can run and loads that one, so a wheel is portable and fast
#                                (docs/decisions/0007-runtime-cpu-dispatch.md). CARNET_CPU=baseline at run time forces the first.
#   CARNET_NATIVE=1             one library per C file, built with -march=native (-mcpu=native on ARM, /arch:AVX2 with MSVC)
#                                and no second copy: it runs only on processors like this one, so use it for a build you run
#                                yourself (local work, benchmarks) and never for wheels you hand to others.
#   CARNET_CFLAGS="..."         replaces -O3 or /O2 above for every copy (each copy still names its target first, so the flags
#                                may name their own), e.g. "-O1 -g -fsanitize=address" or "-O3 -DNOSIMD".
# Every build writes the same bytes: the AVX2 and BMI2 paths and their plain C fallbacks give the same results.
import os, platform, shlex, sys
from setuptools import setup, Extension
from setuptools.command.build_ext import build_ext

# The kind of each library, which it reports through carnet_build() and ordc_build() (carnet/_cpu.py BUILD_KINDS).
BASELINE, X86V3, NATIVE = 0, 1, 2
# The C libraries: (module name, source file, whether it gets an x86-64-v3 copy). The ITCH reader only parses bytes.
LIBRARIES = [("carnet._liblevel_blocks", "carnet/level_blocks.c", True),
             ("carnet.experimental._libordc", "carnet/experimental/ordc.c", True),
             ("carnet.benchmarks._libitch", "carnet/benchmarks/_itch.c", False)]
V3_SUFFIX = "_x86v3"                              # the x86-64-v3 copy of _liblevel_blocks is _liblevel_blocks_x86v3
DEPENDS = ["carnet/portable.h"]                  # rebuild every library when the portability header changes
GNU_OPT, MSVC_OPT = ["-O3"], ["/O2", "/std:c11"]  # optimisation flags of every build
# Both x86-64 copies name their target first: setup.py's flags come after the ones Python was built with (and any CFLAGS),
# which may name a -march of their own. The GitHub Actions Python on Linux made the baseline copy an AVX2 one without this.
GNU_BASELINE_X86 = ["-march=x86-64"]
# The x86-64-v3 copy: the instructions the C code uses, and no more. Not -march=x86-64-v3, which GCC before 11 lacks and which
# also turns on FMA (fused multiply-add would let the compiler round some floating-point sums differently).
V3_GNU = ["-mavx2", "-mbmi", "-mbmi2", "-mlzcnt", "-mpopcnt"]
V3_MSVC = ["/arch:AVX2"]
GNU_QUIET, MSVC_QUIET = ["-w"], ["/w"]            # the C is checked by the tests and fuzzers, not by compiler warnings
ARM_MACHINES = ("arm64", "aarch64")               # platform.machine() on Apple silicon and on Linux ARM
X86_64_MACHINES = ("x86_64", "amd64")             # platform.machine() on x86-64 Linux, macOS and Windows


def native():
    """Whether CARNET_NATIVE asks for one build for this processor only."""
    return os.environ.get("CARNET_NATIVE", "") not in ("", "0")


def targets_x86_64(machine=None):
    """Whether the libraries are built for x86-64.

    Parameters
    ----------
    machine : str, optional
        The target, as `platform.machine` names it; this machine by default. macOS cross builds (cibuildwheel) name their
        target in ARCHFLAGS instead, which wins.

    Returns
    -------
    bool
    """
    machine = (machine or platform.machine()).lower()
    arch = os.environ.get("ARCHFLAGS", "")
    if sys.platform == "darwin" and arch: return "x86_64" in arch and "arm64" not in arch
    return machine in X86_64_MACHINES


def cflags(compiler_type, kind=BASELINE, machine=None):
    """The compiler flags for one copy of a C library.

    Parameters
    ----------
    compiler_type : str
        setuptools' name for the compiler: ``'msvc'``, or ``'unix'`` for GCC and Clang.
    kind : {BASELINE, X86V3, NATIVE}
        Which copy: the baseline one, the x86-64-v3 one, or the one CARNET_NATIVE=1 asks for.
    machine : str, optional
        The target, as `platform.machine` names it; this machine by default.

    Returns
    -------
    list of str
        The target (``-march=x86-64`` for both x86-64 copies with GCC and Clang), the optimisation flags or CARNET_CFLAGS,
        the x86-64-v3 instruction sets for that copy, ``CARNET_BUILD=kind`` for the library to report, and the flag that
        silences warnings.
    """
    machine = (machine or platform.machine()).lower()
    msvc = compiler_type == "msvc"
    flags = list(GNU_BASELINE_X86) if kind != NATIVE and not msvc and targets_x86_64(machine) else []
    if "CARNET_CFLAGS" in os.environ: flags += shlex.split(os.environ["CARNET_CFLAGS"])
    else:
        flags += MSVC_OPT if msvc else GNU_OPT
        if kind == NATIVE:
            flags.append("/arch:AVX2" if msvc else "-mcpu=native" if machine in ARM_MACHINES else "-march=native")
    if kind == X86V3: flags += V3_MSVC if msvc else V3_GNU
    return flags + ["/DCARNET_BUILD=%d" % kind if msvc else "-DCARNET_BUILD=%d" % kind] + (MSVC_QUIET if msvc else GNU_QUIET)


def _kinds():
    """The copies to build of a library that may have an x86-64-v3 copy: (module name suffix, kind)."""
    if native(): return [("", NATIVE)]
    if targets_x86_64(): return [("", BASELINE), (V3_SUFFIX, X86V3)]
    return [("", BASELINE)]


def extensions():
    """Every library to build, each tagged with its kind (``carnet_kind``) for `BuildLib`.

    Returns
    -------
    list of setuptools.Extension
    """
    out = []
    for name, src, has_v3 in LIBRARIES:
        for suffix, kind in _kinds() if has_v3 else [("", NATIVE if native() else BASELINE)]:
            e = Extension(name + suffix, sources=[src], depends=DEPENDS); e.carnet_kind = kind; out.append(e)
    return out


class BuildLib(build_ext):
    """Builds plain shared libraries for ctypes, each copy with the flags `cflags` gives its kind."""

    def get_export_symbols(self, ext):
        """None: a ctypes library, not a Python module, so there is no PyInit_ function to export."""
        return []

    def build_extension(self, ext):
        """Build one copy, in an object folder of its own: two copies compile the same source file, and the second would
        otherwise link the first one's objects."""
        ext.extra_compile_args = cflags(self.compiler.compiler_type, ext.carnet_kind)
        if self.compiler.compiler_type != "msvc": ext.extra_link_args = ["-pthread"]      # pthread_once: in its own library before glibc 2.34
        temp = self.build_temp; self.build_temp = os.path.join(temp, ext.name)
        try: super().build_extension(ext)
        finally: self.build_temp = temp


setup(ext_modules=extensions(), cmdclass={"build_ext": BuildLib})
