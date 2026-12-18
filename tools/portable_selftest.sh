#!/bin/sh
# Compiles tools/portable_selftest.c three times and runs it: the plain C helpers of lobpack/portable.h against the builtins.
# CFLAGS for the builtin side may name a target with BMI2 (as CI does) so that lp_bzhi's bzhi instruction is compared too.
set -e
cd "$(dirname "$0")"; cc=${CC:-cc}; d=$(mktemp -d)
$cc -O2 -DSIDE=G -DLOBPACK_GENERIC -c portable_selftest.c -o "$d/g.o"
$cc -O2 ${CFLAGS:--march=x86-64-v3} -DSIDE=N -c portable_selftest.c -o "$d/n.o"
$cc -O2 portable_selftest.c "$d/g.o" "$d/n.o" -o "$d/selftest"
"$d/selftest"; rm -rf "$d"
