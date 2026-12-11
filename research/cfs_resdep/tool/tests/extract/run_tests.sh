#!/bin/sh
# Builds resdep-extract and runs its fixture tests (python3 unittest).
#
#   tool/tests/extract/run_tests.sh [unittest arguments]
#
# Environment:
#   RESDEP_WORK       work directory outside the repository
#                     (default: <repository>/../work/resdep)
#   RESDEP_EXTRACT    use this extractor binary instead of building one
#   RESDEP_FACTS_DIR  also check every facts file under this directory
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
SPACE=$(cd "$HERE/../../.." && pwd)
REPO=$(cd "$SPACE/../.." && pwd)
W=${RESDEP_WORK:-$(cd "$REPO/.." && pwd)/work/resdep}

if [ -z "${RESDEP_EXTRACT:-}" ]; then
    BUILD=$W/build/extract
    mkdir -p "$BUILD"
    if [ ! -f "$BUILD/build.ninja" ]; then
        cmake -S "$SPACE/tool/extract" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release >"$BUILD/cmake.log"
    fi
    cmake --build "$BUILD" >"$BUILD/build.log" 2>&1 || { cat "$BUILD/build.log"; exit 1; }
    RESDEP_EXTRACT=$BUILD/resdep-extract
fi
export RESDEP_EXTRACT
RESDEP_TEST_WORK=${RESDEP_TEST_WORK:-$W/build/extract-tests}
export RESDEP_TEST_WORK
mkdir -p "$RESDEP_TEST_WORK"

exec python3 "$HERE/test_extract.py" "$@"
