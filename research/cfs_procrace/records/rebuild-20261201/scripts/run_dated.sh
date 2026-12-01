#!/usr/bin/env bash
# run_dated.sh STEP... -- run_rbd.sh STEP (outputs obs1/rb1201d_<step>) in a private mount namespace in which every file
# of dated/bind.tsv (the reference-build files that carry the build date) is replaced by its copy with the 2026-10-29
# date (dated_view.sh); the build trees themselves are not changed.  Shows whether the build date explains every
# difference of the plain re-derivation (run_rb.sh) from the 2026-11-19 outputs.
H=/home/user/work/rebuild/rederive
exec unshare -m --propagation private bash -c '
while IFS=$(printf "\t") read -r c o; do mount --bind "$c" "$o" || exit 3; done < '"$H"'/dated/bind.tsv
for s in "$@"; do echo "== $s $(date -u +%FT%TZ)"; '"$H"'/run_rbd.sh "$s"; echo "rc=$?"; done' run_dated "$@"
