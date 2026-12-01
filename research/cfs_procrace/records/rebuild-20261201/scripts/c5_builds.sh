#!/usr/bin/env bash
# C5 reference builds (plan/c5_execution_basis_20261028.md section 8.4 command block: prepare, build ref, build keep),
# then the E-ST inputs (env/c5/est_inputs.sh, as est_run.sh step 1). No instr build (kzgcc 0.3 not rebuilt). No boot.
R=/home/user/Shape-Perf/research/cfs_procrace; S=$R/kairos/instrument/gcc/scripts; T=/home/user/work/c5tools
for V in 1 2; do W=$T/build/64$V
  echo "== $V prepare $(date -u +%FT%TZ)"; $S/derive_c5.sh prepare $V $W; echo "prepare rc=$?"
  echo "== $V ref $(date -u +%FT%TZ)"; $S/derive_c5.sh build $V $W ref; echo "ref rc=$?"
  echo "== $V keep $(date -u +%FT%TZ)"; $S/derive_c5.sh build $V $W keep; echo "keep rc=$?"
  echo "== $V est_inputs $(date -u +%FT%TZ)"; $R/env/c5/est_inputs.sh $W/build_keep.log $W/keep/cFE-6.4.$V-OSS-release $W/est; echo "est_inputs rc=$?"
done
echo "done $(date -u +%FT%TZ)"
