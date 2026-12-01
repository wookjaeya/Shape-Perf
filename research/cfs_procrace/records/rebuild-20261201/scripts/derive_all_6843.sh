#!/usr/bin/env bash
# The 2026-10-29 derived builds (env/REBUILD_20261029.md section 6, driver_scripts/derive_all.sh of
# records/rebuild-20261029-records) with the kairos tree of 6843d2d (the repository state of those builds) bind-mounted
# over kairos/ in a private mount namespace; the working tree is not changed.
R=/home/user/Shape-Perf/research/cfs_procrace; S=/home/user/work/rebuild/src_k6843/research/cfs_procrace/kairos
exec unshare -m --propagation private bash -c "mount --bind '$S' '$R/kairos' && bash /home/user/work/rebuild/prev20261029/rebuild-20261029-records/driver_scripts/derive_all.sh"
