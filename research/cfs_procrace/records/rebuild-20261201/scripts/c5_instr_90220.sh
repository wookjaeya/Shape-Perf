#!/usr/bin/env bash
# C5 6.4.1/6.4.2 derived builds of plan/c5_execution_basis_20261028.md section 8.4 (rt32, build instr, check) and the
# E-ST inputs of the derived tree (est_inputs.sh, as est_run.sh ... instr step 1), with the kairos tree of 90220b6 (the
# commit of derive_c5.sh and the draft manifests, 2026-10-29 06:07) bind-mounted over kairos/ in a private mount
# namespace, the kzgcc 0.3 plugin rebuilt from 74e271d.  No boot.
R=/home/user/Shape-Perf/research/cfs_procrace; S=/home/user/work/rebuild/src_k90220/research/cfs_procrace/kairos
exec unshare -m --propagation private bash -c "mount --bind '$S' '$R/kairos' && K=$R/kairos; G=\$K/instrument/gcc/scripts; T=/home/user/work/c5tools
for V in 1 2; do W=\$T/build/64\$V
  echo \"== \$V rt32 \$(date -u +%FT%TZ)\"; \$G/build_runtime.sh -m32 \$W/rt32 \$K/profiles/c5-cfe-6.4.x/instr/sites-64\$V.draft.kzs \$T/plugin-build/kzgcc.so > /dev/null; echo \"rt32 rc=\$?\"
  echo \"== \$V instr \$(date -u +%FT%TZ)\"; \$G/derive_c5.sh build \$V \$W instr \$T/plugin-build/kzgcc.so \$W/rt32 > /dev/null; echo \"instr rc=\$?\"
  \$G/derive_c5.sh check \$V \$W > /dev/null; echo \"check rc=\$?\"
  $R/env/c5/est_inputs.sh \$W/build_instr.log \$W/b/cFE-6.4.\$V-OSS-release \$W/est_instr > /dev/null; echo \"est_inputs instr rc=\$?\"
done; echo \"done \$(date -u +%FT%TZ)\""
