#!/bin/sh
# Builds tools/first_use_selftest.c with the thread sanitizer and runs it on a sample file: a data race is an error.
set -e
cd "$(dirname "$0")"; d=$(mktemp -d)
${CC:-cc} -O1 -g -fsanitize=thread first_use_selftest.c -o "$d/selftest" -lpthread -lm
setarch -R "$d/selftest" ../lobpack/tests/tiny_plain.obf6      # -R: fixed addresses, which older thread sanitizers need on new kernels
rm -rf "$d"
