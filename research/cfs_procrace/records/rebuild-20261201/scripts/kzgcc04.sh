#!/usr/bin/env bash
# kzgcc 0.4 rebuild: the plugin source of commit 139330e (the tree at the 2026-11-19 07:41 build, before 116654d) is
# bind-mounted, in a private mount namespace only, over kairos/instrument/gcc so that the build sees the same paths;
# the repository working tree is not changed.  $1 = build | ctest
R=/home/user/Shape-Perf/research/cfs_procrace; S=/home/user/work/rebuild/src_k04/research/cfs_procrace/kairos/instrument/gcc
PB=/home/user/work/instr/kzgcc-0.4/plugin-build; L=/home/user/work/rebuild/logs
case "$1" in
build) unshare -m --propagation private bash -c "mount --bind '$S' '$R/kairos/instrument/gcc' && grep -c 'kzgcc 0.4' '$R/kairos/instrument/gcc/kzgcc.cpp' && mkdir -p '$PB' && cmake -S '$R/kairos/instrument/gcc' -B '$PB' -DKZGCC_KZ=/home/user/work/merge-check/kz-llvm/tools/kz/kz > '$L/04_kzgcc04_configure.log' 2>&1 && cmake --build '$PB' -j1 > '$L/04_kzgcc04_build.log' 2>&1" ;;
ctest) unshare -m --propagation private bash -c "mount --bind '$S' '$R/kairos/instrument/gcc' && cd '$PB' && ctest -V > '$L/04_kzgcc04_ctest.log' 2>&1"; echo "ctest rc=$?"; tail -3 "$L/04_kzgcc04_ctest.log" ;;
esac
