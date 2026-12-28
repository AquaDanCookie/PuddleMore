#!/usr/bin/env bash
# Build static zlib and TagLib into PREFIX, for TAGLIB_STATIC_DIR=PREFIX.
# Usage: build-taglib.sh PREFIX
set -euo pipefail

prefix="${1:?usage: build-taglib.sh PREFIX}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

options=(
  -DCMAKE_BUILD_TYPE=Release
  -DCMAKE_INSTALL_PREFIX="$prefix"
  -DCMAKE_INSTALL_LIBDIR=lib
  -DCMAKE_POSITION_INDEPENDENT_CODE=ON
)
if [ "${OS:-}" = Windows_NT ]; then
  options+=(
    -DCMAKE_POLICY_DEFAULT_CMP0091=NEW
    -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded
  )
fi

build() {
  cmake -S "$work/$1" -B "$work/$1-build" "${options[@]}" "${@:2}"
  cmake --build "$work/$1-build" --config Release --parallel 4
  cmake --install "$work/$1-build" --config Release
}

git -c advice.detachedHead=false clone --depth 1 --branch v1.3.1 \
  https://github.com/madler/zlib.git "$work/zlib"
build zlib -DZLIB_BUILD_EXAMPLES=OFF
# zlib always builds its shared library too. Only the static one may be found.
rm -f "$prefix"/lib/libz.so* "$prefix"/lib/zlib.lib "$prefix"/bin/zlib.dll

git -c advice.detachedHead=false clone --depth 1 --branch v2.0.2 \
  --recurse-submodules --shallow-submodules \
  https://github.com/taglib/taglib.git "$work/taglib"
zlib="$prefix/lib/libz.a"
[ -f "$zlib" ] || zlib="$prefix/lib/zlibstatic.lib"
build taglib -DBUILD_SHARED_LIBS=OFF -DBUILD_TESTING=OFF -DBUILD_EXAMPLES=OFF \
  -DZLIB_INCLUDE_DIR="$prefix/include" -DZLIB_LIBRARY="$zlib"
