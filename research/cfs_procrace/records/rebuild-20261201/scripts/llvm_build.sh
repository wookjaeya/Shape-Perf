#!/usr/bin/env bash
# LLVM rebuild at the configuration recorded in Architecture/background/07_env_feasibility.md §2.1 (2026-10-12 record).
set -u
L=/home/user/work/rebuild/logs
cd /home/user/work/llvm-project || exit 2
{ date -u +%FT%TZ
  cmake -S llvm -B build -G Ninja \
    -DCMAKE_BUILD_TYPE=Release -DLLVM_ENABLE_ASSERTIONS=ON \
    -DLLVM_ENABLE_RTTI=ON -DLLVM_ENABLE_EH=OFF \
    "-DLLVM_ENABLE_PROJECTS=mlir;clang" -DLLVM_ENABLE_RUNTIMES=openmp \
    -DLLVM_TARGETS_TO_BUILD=host -DBUILD_SHARED_LIBS=OFF \
    -DLLVM_ENABLE_PLUGINS=ON -DCLANG_PLUGIN_SUPPORT=ON -DMLIR_ENABLE_BINDINGS_PYTHON=OFF \
    -DCMAKE_C_COMPILER=/usr/bin/clang -DCMAKE_CXX_COMPILER=/usr/bin/clang++
  echo "configure rc=$?"; date -u +%FT%TZ; } > $L/llvm_configure.log 2>&1
grep -q '^configure rc=0' $L/llvm_configure.log || { echo "configure failed" > $L/llvm_done; exit 1; }
{ date -u +%FT%TZ; ninja -C build -j3; echo "ninja rc=$?"; date -u +%FT%TZ; } > $L/llvm_build.log 2>&1
tail -3 $L/llvm_build.log > $L/llvm_done
