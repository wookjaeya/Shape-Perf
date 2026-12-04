#!/usr/bin/env bash
# C5 derived builds (CB 8.4) run as on 2026-10-29: derive_c5.sh from the agent worktree path the C5 tools branch used
# (/home/user/Shape-Perf/.claude/worktrees/agent-ad69fdf4d231a355d, the path in the kept CMakeCache of the C5 verify
# build), recreated only inside a private mount namespace (tmpfs over the empty /home/user/Shape-Perf/.claude, the
# kairos tree of 90220b6 bind-mounted there).  The script derives the manifest path from its own location, and that path
# is written into every object's DW_AT_producer.  V = 1|2; STEP = instr|check (instr requires <W>/b absent).
V=$1; STEP=$2; WT=/home/user/Shape-Perf/.claude/worktrees/agent-ad69fdf4d231a355d; S=/home/user/work/rebuild/src_k90220/research/cfs_procrace
W=/home/user/work/c5tools/build/64$V; A=; [ "$STEP" = instr ] && A="/home/user/work/c5tools/plugin-build/kzgcc.so $W/rt32"
exec unshare -m --propagation private bash -c "mount -t tmpfs none /home/user/Shape-Perf/.claude && mkdir -p $WT/research/cfs_procrace/kairos && mount --bind $S/kairos $WT/research/cfs_procrace/kairos && $WT/research/cfs_procrace/kairos/instrument/gcc/scripts/derive_c5.sh $( [ $STEP = instr ] && echo build ) $( [ $STEP = check ] && echo check ) $V $W $( [ $STEP = instr ] && echo instr ) $A"
