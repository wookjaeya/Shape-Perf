#!/usr/bin/env bash
# tries MC configure variants in /home/user/work/merge-check/kz-llvm (fresh each time) and prints the CMakeCache sha256
K=/home/user/Shape-Perf/research/cfs_procrace/kairos; B=/home/user/work/merge-check/kz-llvm; L=/home/user/work/llvm-project/build/lib/cmake
for bt in none rwdi; do for cl in no yes; do for cc in names paths env; do
  rm -rf "$B"; A=(-S "$K" -B "$B" -G "Unix Makefiles" -DKZ_BUILD_LLVM_TOOLS=ON -DLLVM_DIR=$L/llvm)
  [ $bt = rwdi ] && A+=(-DCMAKE_BUILD_TYPE=RelWithDebInfo)
  [ $cl = yes ] && A+=(-DClang_DIR=$L/clang)
  E=()
  case $cc in names) A+=(-DCMAKE_C_COMPILER=gcc -DCMAKE_CXX_COMPILER=g++);; paths) A+=(-DCMAKE_C_COMPILER=/usr/bin/gcc -DCMAKE_CXX_COMPILER=/usr/bin/g++);; env) E=(CC=gcc CXX=g++);; esac
  env "${E[@]}" cmake "${A[@]}" > /dev/null 2>&1
  echo "$(sha256sum $B/CMakeCache.txt | cut -c1-16) bt=$bt clang_dir=$cl cc=$cc"
done; done; done
