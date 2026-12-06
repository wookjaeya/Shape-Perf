#!/usr/bin/env bash
# Fetch and build the pinned cFS bundle that this research analyses.
#
#   fetch_target.sh <work-dir>
#
# Result: <work-dir>/cFS, the bundle at the pinned commit with its submodules
# at the commits the bundle records, built with the bundle's own README steps
# (make native_std.prep, make native_std.install). The build writes
# build-native_std/native/default_cpu1/compile_commands.json, which
# build_bitcode.py reads. Nothing is written inside this repository.
set -euo pipefail

BUNDLE_URL="https://github.com/nasa/cFS.git"
BUNDLE_COMMIT="088b2fa828db9ff7e00733f1908e0eeb59f66ce3"   # tag v7.0.1

work="${1:?usage: fetch_target.sh <work-dir>}"
mkdir -p "$work"
cd "$work"
if [ -e cFS ]; then
    echo "error: $work/cFS already exists" >&2
    exit 2
fi
git clone "$BUNDLE_URL" cFS
cd cFS
git checkout --detach "$BUNDLE_COMMIT"
git submodule update --init
test "$(git rev-parse HEAD)" = "$BUNDLE_COMMIT"
git submodule status
make native_std.prep
make native_std.install
ls build-native_std/native/default_cpu1/compile_commands.json
