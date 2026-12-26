"""Choose which copy of each C library to load.

On x86-64 setup.py builds every codec twice: a baseline copy that runs on any 64-bit PC and an x86-64-v3 copy (AVX2, BMI1,
BMI2, LZCNT, POPCNT) that is faster where the processor has them. The baseline copy of level_blocks asks the processor (cpuid, and
xgetbv for the operating system's support of AVX), and the x86-64-v3 copies are loaded only if every feature is there. Both
copies write the same bytes. See docs/decisions/0007-runtime-cpu-dispatch.md.

``CARNET_CPU=baseline`` forces the baseline copy (for tests and comparisons); ``CARNET_CPU=x86-64-v3`` insists on the other
one and fails if the processor or the build does not have it; unset or ``auto`` chooses. It is read when carnet is imported.
"""
import ctypes as ct
import glob
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE, V3 = 'baseline', 'x86-64-v3'          # the names of the two copies, as CARNET_CPU and cpu_features() give them
AUTO = 'auto'                                    # CARNET_CPU's default: the x86-64-v3 copy where it can run
CHOICE_VAR = 'CARNET_CPU'                       # the environment variable that picks a copy
V3_SUFFIX = '_x86v3'                             # the x86-64-v3 copy of _liblevel_blocks is _liblevel_blocks_x86v3 (setup.py V3_SUFFIX)
HAND_BUILT = 'liblevel_blocks.so'                   # a library built by hand next to level_blocks.py, which takes precedence
# What carnet_cpu() reports: the LP_CPU_* bits in portable.h. FEATURES are the ones the x86-64-v3 copy needs.
FEATURES = dict(avx2=1, bmi1=2, bmi2=4, lzcnt=8, popcnt=16, os_avx=32)
CPU_SLOW_PDEP = 64                               # AMD Zen 1 and Zen 2, where pdep is slow microcode
CPU_X86_64 = 128                                 # the processor is x86-64 (0 elsewhere: ARM)
# What carnet_build() and ordc_build() report: the kind setup.py gave in the low bits, then what was compiled in.
BUILD_KIND_MASK = 15
BUILD_KINDS = {0: BASELINE, 1: V3, 2: 'native'}  # setup.py's BASELINE, X86V3, NATIVE
AVX2_CODE, BMI2_CODE = 16, 32          # carnet_build(): the AVX2 paths, BMI2 instructions
ORDC_PDEP_ON = 32                                # ordc_build(): pdep compiled in and switched on
# The file names a built library can have: stem.<abi tag>.so (.pyd on Windows) and the plain forms; never stem_x86v3.*.
_LIBRARY_PATTERNS = ('{}.*.so', '{}.*.pyd', '{}.so', '{}.pyd', '{}.*.dylib')

_cpu_bits = None                                 # cpu_flags(), asked once


def _find(folder, stem):
    """The built library `stem` in `folder` (its baseline or only copy), or None."""
    for pattern in _LIBRARY_PATTERNS:
        for p in sorted(glob.glob(os.path.join(folder, pattern.format(stem)))): return p
    return None


def _baseline_library():
    """The path of the baseline level_blocks library, which runs on every processor, or None."""
    p = os.path.join(HERE, HAND_BUILT)
    return p if os.path.exists(p) else _find(HERE, '_liblevel_blocks')


def _wanted():
    """CARNET_CPU, checked: 'auto', 'baseline' or 'x86-64-v3'."""
    want = os.environ.get(CHOICE_VAR, AUTO).strip().lower() or AUTO
    if want not in (AUTO, BASELINE, V3): raise ImportError(f'{CHOICE_VAR}={want!r}: use {AUTO}, {BASELINE} or {V3}')
    return want


def _insist_on_v3(have_build):
    """Check that CARNET_CPU=x86-64-v3 can be honoured, or raise ImportError saying why not."""
    if not have_build: raise ImportError(f'{CHOICE_VAR}={V3}, but this build has no {V3} copy (it is built only on x86-64, '
                                         'and not with CARNET_NATIVE=1)')
    if not supports_v3(): raise ImportError(f'{CHOICE_VAR}={V3}, but this processor lacks AVX2, BMI1, BMI2, LZCNT or POPCNT, '
                                            'or the operating system does not enable AVX')


def cpu_flags():
    """What this processor offers, asked once through the baseline level_blocks library.

    Returns
    -------
    int
        The LP_CPU_* bits of portable.h: `FEATURES`, `CPU_SLOW_PDEP` and `CPU_X86_64`. 0 on ARM, and with a library too old
        to answer.

    Raises
    ------
    ImportError
        If the C part is not built.
    """
    global _cpu_bits
    if _cpu_bits is None:
        p = _baseline_library()
        if p is None: raise ImportError('the C part of carnet is not built: run "pip install ." in the project folder')
        f = getattr(ct.CDLL(p), 'carnet_cpu', None)
        _cpu_bits = int(f()) if f is not None else 0
    return _cpu_bits


def supports_v3(flags=None):
    """Whether the processor can run the x86-64-v3 copy.

    Parameters
    ----------
    flags : int, optional
        LP_CPU_* bits; this processor's (`cpu_flags`) by default.

    Returns
    -------
    bool
        True if AVX2, BMI1, BMI2, LZCNT and POPCNT are all there and the operating system enables AVX.
    """
    f = cpu_flags() if flags is None else flags
    return all(f & b for b in FEATURES.values())


def choice():
    """Which copy to load, from CARNET_CPU and the processor.

    Returns
    -------
    str
        ``'x86-64-v3'`` where this build has that copy and the processor runs it (or CARNET_CPU insists on it), else
        ``'baseline'``.

    Raises
    ------
    ImportError
        If CARNET_CPU is not ``auto``, ``baseline`` or ``x86-64-v3``, or insists on an x86-64-v3 copy that the build lacks
        or the processor cannot run.
    """
    want = _wanted()
    if want == BASELINE: return BASELINE
    have_build = _find(HERE, '_liblevel_blocks' + V3_SUFFIX) is not None
    if want == V3:
        _insist_on_v3(have_build); return V3
    return V3 if have_build and supports_v3() else BASELINE


def load(folder, stem):
    """Load the copy of a library that `choice` names.

    Parameters
    ----------
    folder : str
        The folder the library was built into.
    stem : str
        The library's module name, such as ``'_liblevel_blocks'``.

    Returns
    -------
    ctypes.CDLL or None
        The x86-64-v3 copy if chosen and present, else the baseline (or only) copy; None if neither is built.
    """
    if choice() == V3:
        p = _find(folder, stem + V3_SUFFIX)
        if p is not None: return ct.CDLL(p)
    p = _baseline_library() if stem == '_liblevel_blocks' else _find(folder, stem)
    return ct.CDLL(p) if p else None


def describe(level_blocks_lib, ordc_lib=None):
    """The dictionary `carnet.cpu_features` returns.

    Parameters
    ----------
    level_blocks_lib : ctypes.CDLL
        The loaded price-level codec.
    ordc_lib : ctypes.CDLL, optional
        The loaded per-order codec; adds ``'ordc_pdep'``.

    Returns
    -------
    dict
        See `carnet.cpu_features`.
    """
    f = cpu_flags(); b = int(level_blocks_lib.carnet_build())
    d = {k: bool(f & v) for k, v in FEATURES.items()}
    d.update(x86_64=bool(f & CPU_X86_64), x86_64_v3=supports_v3(f), slow_pdep=bool(f & CPU_SLOW_PDEP),
             build=BUILD_KINDS.get(b & BUILD_KIND_MASK, 'unknown'), avx2_code=bool(b & AVX2_CODE),
             bmi2_code=bool(b & BMI2_CODE), choice=os.environ.get(CHOICE_VAR, AUTO) or AUTO)
    if ordc_lib is not None: d['ordc_pdep'] = bool(int(ordc_lib.ordc_build()) & ORDC_PDEP_ON)
    return d
