#!/usr/bin/env bash
# relink_date.sh TARGETDIR NAME OLDDATE OUTDIR -- relink TARGETDIR/NAME with the build date in its cfe_build_env_table.c.o
# replaced by OLDDATE (12 digits; the one occurrence), with the recorded link command (CMakeFiles/NAME.dir/link.txt), into
# OUTDIR; the build tree is not changed. Prints the sha256 of the relinked file and of a plain relink (determinism).
set -euo pipefail
T=$1; N=$2; OLD=$3; O=$4; mkdir -p "$O"; cd "$T"
OBJ=CMakeFiles/$N.dir/cfe_build_env_table.c.o
NEW=$(grep -ao '20[0-9]\{10\}' "$OBJ" | head -1)
python3 -I -c 'import sys;d=open(sys.argv[1],"rb").read();n=sys.argv[3].encode();assert d.count(n)==1;open(sys.argv[2],"wb").write(d.replace(n,sys.argv[4].encode()))' "$OBJ" "$O/$N.env.o" "$NEW" "$OLD"
L=$(sed "s#\"$OBJ\"#$O/$N.env.o#; s# -o $N # -o $O/$N.olddate #" CMakeFiles/$N.dir/link.txt); eval "$L"
L2=$(sed "s# -o $N # -o $O/$N.same #" CMakeFiles/$N.dir/link.txt); eval "$L2"
echo "$N date_now=$NEW date_set=$OLD relinked=$(sha256sum "$O/$N.olddate" | cut -c1-64) plain_relink=$(sha256sum "$O/$N.same" | cut -c1-64) built=$(sha256sum "$N" | cut -c1-64)"
