#!/bin/bash
# Build script for debugpy macOS attach dynamic libraries.
#
# Compiles attach.c into dylibs for both arm64 and x86_64 architectures.
#
# Usage:
#   ./build_mac.sh            - build for both architectures
#   ./build_mac.sh arm64      - build ARM64 only
#   ./build_mac.sh x86_64     - build x86_64 only
#
# Output goes to: src/debugpy/server/injection/binaries/

set -e

SRC_DIR="$(cd "$(dirname "$0")" && pwd)"
OUT_DIR="$SRC_DIR/../binaries"
ARCH="${1:-all}"

mkdir -p "$OUT_DIR"

build_arch() {
    local arch="$1"
    local output="$2"
    echo "Building ${output} (${arch}) ..."
    gcc -std=c11 -dynamiclib -fPIC -O2 -D_FORTIFY_SOURCE=2 \
        -nostartfiles -arch "$arch" \
        "$SRC_DIR/attach.c" \
        -o "$OUT_DIR/$output" \
        -ldl
    echo "OK: $OUT_DIR/$output"
}

case "$ARCH" in
    all)
        build_arch arm64  attach_arm64.dylib
        build_arch x86_64 attach_x86_64.dylib
        ;;
    arm64)
        build_arch arm64  attach_arm64.dylib
        ;;
    x86_64)
        build_arch x86_64 attach_x86_64.dylib
        ;;
    *)
        echo >&2 "Unknown architecture: $ARCH (use arm64, x86_64, or all)"
        exit 1
        ;;
esac
