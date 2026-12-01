#!/usr/bin/env bash
# oldplugin.sh COMMIT BUILDDIR TAG -- build the kzgcc plugin of the kairos tree at COMMIT (git archive into
# /home/user/work/rebuild/src_<TAG>, a path other than the original) into BUILDDIR; no test inputs.
set -uo pipefail
C=$1; PB=$2; T=$3; S=/home/user/work/rebuild/src_$T; L=/home/user/work/rebuild/logs
rm -rf "$S"; mkdir -p "$S"; ( cd /home/user/Shape-Perf && git archive "$C" research/cfs_procrace/kairos ) | tar -x -C "$S"
mkdir -p "$PB"
cmake -S "$S/research/cfs_procrace/kairos/instrument/gcc" -B "$PB" > "$L/04_kzgcc_${T}_configure.log" 2>&1 && cmake --build "$PB" -j1 > "$L/04_kzgcc_${T}_build.log" 2>&1
echo "build rc=$? $(sha256sum "$PB/kzgcc.so" | cut -c1-64) $(strings "$PB/kzgcc.so" | grep -E '^kzgcc [0-9]+\.[0-9]+$' | sort -u)"
