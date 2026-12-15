#!/bin/bash
# Build script for debugpy Linux attach shared libraries.
#
# Compiles attach.c into a shared object for the current architecture.
# Designed to run natively or inside a manylinux container for broad
# glibc compatibility.
#
# Usage:
#   ./build_linux.sh          - build for current architecture
#
# Output goes to: src/debugpy/server/injection/binaries/

set -e

ARCH="$(uname -m)"
case $ARCH in
    i*86)    SUFFIX=x86;;
    x86_64)  SUFFIX=amd64;;
    aarch64) SUFFIX=aarch64;;
    arm*)    SUFFIX=arm;;
    *)       echo >&2 "Unsupported architecture: $ARCH"; exit 1;;
esac

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="$SRC_DIR/../binaries"

mkdir -p "$OUT_DIR"

echo "Building attach_linux_${SUFFIX}.so ..."
gcc -std=c11 -shared -fPIC -O2 -D_FORTIFY_SOURCE=2 \
    -nostartfiles -fstack-protector-strong \
    "$SRC_DIR/attach.c" \
    -o "$OUT_DIR/attach_linux_${SUFFIX}.so" \
    -ldl

echo "OK: $OUT_DIR/attach_linux_${SUFFIX}.so"
