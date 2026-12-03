#!/usr/bin/env bash
# Fetch and build the pinned mission build of case C1 (applications BP and CF on a cFS bundle).
#
#   fetch_target_c1.sh <work-dir> [pre|post] [1df262a|1b0b338]
#
# Defaults: pre 1df262a (the main target, targets/c1-bpxfer-pre-1df262a-tx/target.yaml).
# post 1df262a is targets/c1-bpxfer-post-1df262a-tx/target.yaml.
#   pre  = CF 281a941, before the change that added a retry to the semaphore lookup
#   post = CF 833fdbb, the change itself
#   1df262a, 1b0b338 = the two cFS bundle commits of the time window; the BP workflow tracked the
#   bundle's main branch and no record says which commit it used.
#
# Result, all under <work-dir>/c1-<pre|post>-<bundle>:
#   bundle/           the cFS bundle with its submodules; PSP at the commit the BP workflow built
#   app_path/         bp, bplib, cf (the CFS_APP_PATH of the build)
#   ws/bpxfer_defs/   the mission configuration directory
#   ws/build/         the build tree; ws/build/native/default/compile_commands.json is what
#                     build_bitcode.py reads
#   ws/exe/           the installed images
#
# The steps are those of the BP repository's own workflow at the pinned BP commit
# (.github/workflows/build-run-bp-common.yml: "Prepare cFS configuration", cmake, make
# mission-install), with these recorded differences:
#   * every moving reference is replaced by the commit in the table below;
#   * PSP: the workflow merges the branch techdev-iodriver of github.com/jphickey/PSP into the
#     bundle's PSP commit; this script checks out the commit that merge gave at the time;
#   * CMAKE_EXPORT_COMPILE_COMMANDS=ON is set, so that the build writes its compile database;
#   * CFLAGS=-Wno-error=restrict is set. A newer gcc than the workflow's reports one -Wrestrict
#     warning in OSAL, which the sample build options turn into an error. The option changes the
#     diagnostic level only. build_bitcode.py drops every -W option in any case.
# TinyCBOR: bplib needs it at /usr/local (pkg-config, and the mission's extra_install.cmake copies
# /usr/local/lib/libtinycbor.so). The workflow builds v0.6.0 and copies it into /. This script does
# the same only when C1_IMPORT_TINYCBOR=1 is set, because that changes the host; otherwise it stops
# when TinyCBOR is not there. TinyCBOR is not in the compile database and is not analysed.
#
# Nothing is written inside this repository.
set -euo pipefail

work="${1:?usage: fetch_target_c1.sh <work-dir> [pre|post] [1df262a|1b0b338]}"
cfg="${2:-pre}"
cand="${3:-1df262a}"

BUNDLE_URL="https://github.com/nasa/cFS.git"
case "$cand" in
    1df262a) BUNDLE_COMMIT="1df262a64a09f128357482d8f2e06b0fdfe84d37" ;;
    1b0b338) BUNDLE_COMMIT="1b0b338fd14030038fe1aa0e873c485bf5c851e2" ;;
    *) echo "error: bundle is 1df262a or 1b0b338" >&2; exit 2 ;;
esac
PSP_FORK_URL="https://github.com/jphickey/PSP.git"
PSP_FORK_BRANCH="techdev-iodriver"
PSP_COMMIT="bd4a2ea239cff013b24bf93a5e8c451dbcb7cf97"
BP_URL="https://github.com/nasa/bp.git"
BP_COMMIT="b051eb0d12bfe76c0230215c2ff851cfaa553ce4"
BPLIB_URL="https://github.com/nasa/bplib.git"
BPLIB_COMMIT="d4c6db9f0d197f78967455fbc83bf1c5e5c31c9c"
CF_URL="https://github.com/nasa/CF.git"
case "$cfg" in
    pre)  CF_COMMIT="281a94188cd7d885a5aed01ee041f3ece2b0486f" ;;
    post) CF_COMMIT="833fdbb27a26f15f2429e79392e7eb73d61abdea" ;;
    *) echo "error: configuration is pre or post" >&2; exit 2 ;;
esac
TINYCBOR_URL="https://github.com/intel/tinycbor.git"
TINYCBOR_COMMIT="d393c16f3eb30d0c47e6f9d92db62272f0ec4dc7"   # tag v0.6.0

mkdir -p "$work"
top="$(cd "$work" && pwd)/c1-$cfg-$cand"
if [ -e "$top" ]; then
    echo "error: $top already exists" >&2
    exit 2
fi
mkdir -p "$top/app_path" "$top/ws"

at_commit() {  # <url> <dir> <commit>
    git clone "$1" "$2"
    git -C "$2" checkout --detach "$3"
    test "$(git -C "$2" rev-parse HEAD)" = "$3"
}

# --- sources
git clone "$BUNDLE_URL" "$top/bundle"
git -C "$top/bundle" checkout --detach "$BUNDLE_COMMIT"
git -C "$top/bundle" submodule update --init
test "$(git -C "$top/bundle" rev-parse HEAD)" = "$BUNDLE_COMMIT"
git -C "$top/bundle/psp" fetch "$PSP_FORK_URL" "$PSP_FORK_BRANCH"
git -C "$top/bundle/psp" merge-base --is-ancestor "$PSP_COMMIT" FETCH_HEAD
git -C "$top/bundle/psp" checkout --detach "$PSP_COMMIT"
git -C "$top/bundle" submodule status
at_commit "$BP_URL" "$top/app_path/bp" "$BP_COMMIT"
at_commit "$BPLIB_URL" "$top/app_path/bplib" "$BPLIB_COMMIT"
at_commit "$CF_URL" "$top/app_path/cf" "$CF_COMMIT"

# --- TinyCBOR
if ! pkg-config --exists tinycbor || [ ! -f /usr/local/lib/libtinycbor.so ]; then
    if [ "${C1_IMPORT_TINYCBOR:-0}" != 1 ]; then
        echo "error: TinyCBOR is not installed at /usr/local. Set C1_IMPORT_TINYCBOR=1 to build" >&2
        echo "       v0.6.0 and copy it into / as the BP workflow does (needs root)." >&2
        exit 3
    fi
    at_commit "$TINYCBOR_URL" "$top/tinycbor-source" "$TINYCBOR_COMMIT"
    (cd "$top/tinycbor-source" && make all && make DESTDIR="$top/tinycbor-staging" install)
    cp -rv -t / "$top/tinycbor-staging"/*
fi
echo "tinycbor: $(pkg-config --modversion tinycbor) $(sha256sum "$(readlink -f /usr/local/lib/libtinycbor.so)")" \
    | tee "$top/tinycbor.record"

# --- mission configuration directory (the seven commands of the workflow step, paths replaced)
cd "$top/ws"
BUNDLE="$top/bundle"
SRC="$top/app_path"
mkdir ./bpxfer_defs
cp -v $BUNDLE/cfe/cmake/sample_defs/sample_perfids.h ./bpxfer_defs/cfe_perfids.h
cp -v $BUNDLE/cfe/cmake/sample_defs/cpu1_msgids.h ./bpxfer_defs/cfe_msgids.h
cp -v $BUNDLE/cfe/cmake/sample_defs/cpu1_platform_cfg.h ./bpxfer_defs/default_platform_cfg.h
cp -v -t ./bpxfer_defs $BUNDLE/cfe/cmake/sample_defs/*{osconfig,custom,options}.cmake
cp -v -t ./bpxfer_defs $SRC/bp/.github/buildconfig/*.{cmake,scr}
cp -rv -t ./bpxfer_defs $SRC/bp/.github/buildconfig/{tx,rx,tables}
cat $BUNDLE/cfe/cmake/sample_defs/sample_mission_cfg.h $SRC/bp/.github/buildconfig/bp_msgids_extra.h \
    > ./bpxfer_defs/bpxfer_mission_cfg.h

# --- build
export CFS_APP_PATH="$SRC"
export CMAKE_EXPORT_COMPILE_COMMANDS=ON
export CFLAGS="-Wno-error=restrict"
cmake -DCMAKE_BUILD_TYPE=Release -DSIMULATION=native -DCMAKE_INSTALL_PREFIX=/exe -DMISSIONCONFIG=bpxfer \
      -DMISSION_DEFS="$PWD/bpxfer_defs" -B build -S "$BUNDLE/cfe"
(cd build && make DESTDIR="$top/ws" -j2 mission-install)

ls "$top/ws/build/native/default/compile_commands.json"
sha256sum "$top/ws/exe/tx/cf/cfe_es_startup.scr" "$top/ws/exe/rx/cf/cfe_es_startup.scr"
cat <<EOF

Next:
  tool/scripts/build_bitcode.py \\
      --cfs-dir   $top/bundle \\
      --build-dir $top/ws/build/native/default \\
      --target-yaml targets/c1-bpxfer-$cfg-1df262a-tx/target.yaml \\
      --root app_path=$top/app_path \\
      --root mission_defs=$top/ws/bpxfer_defs \\
      --root build=$top/ws/build \\
      --out <work>/targets/c1-bpxfer-$cfg-$cand-tx \\
      --sha256-list <work>/targets/c1-bpxfer-$cfg-$cand-tx/modules.sha256
(the two target descriptions are written for bundle 1df262a; a build of bundle 1b0b338 has the same shape
and is built with the description of the same CF commit. --cpu rx gives the image of the other cpu.)
EOF
