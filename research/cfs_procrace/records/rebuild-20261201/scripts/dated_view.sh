#!/usr/bin/env bash
# dated_view.sh -- makes, under /home/user/work/rebuild/rederive/dated/, copies of every file of the three reference builds
# the five extractions read that carries the build date (found with grep -rla <date>), with the date of the 2026-10-29
# build that the 2026-11-19 outputs were made from: text and object files by replacing the 12 digits (one or two
# occurrences), the linked binaries by relinking with the recorded link command (relink_date.sh).  bind.tsv lists
# copy<TAB>original for the bind mounts of run_dated.sh.  The build trees are not changed.
set -euo pipefail
D=/home/user/work/rebuild/rederive/dated; rm -rf "$D"; mkdir -p "$D"; : > "$D/bind.tsv"
RL=/home/user/work/rebuild/scripts/relink_date.sh
sub() { # SRC NEWDATE OLDDATE
  local o="$D/f$(wc -l < "$D/bind.tsv")"; python3 -I -c 'import sys;d=open(sys.argv[1],"rb").read();n=sys.argv[3].encode();assert 1<=d.count(n)<=2,d.count(n);open(sys.argv[2],"wb").write(d.replace(n,sys.argv[4].encode()))' "$1" "$o" "$2" "$3"
  printf '%s\t%s\n' "$o" "$1" >> "$D/bind.tsv"; }
bin() { # TARGETDIR NAME OLDDATE INSTALLED...
  local t=$1 n=$2 od=$3; shift 3; local o="$D/r$(wc -l < "$D/bind.tsv")"
  "$RL" "$t" "$n" "$od" "$o" >> "$D/relink.txt"
  printf '%s\t%s\n' "$o/$n.olddate" "$t/$n" >> "$D/bind.tsv"
  for i in "$@"; do printf '%s\t%s\n' "$o/$n.olddate" "$i" >> "$D/bind.tsv"; done; }
B=/home/user/work/procrace/cfs_ref/cFS/build-native_std; N=$(grep -ao '20[0-9]\{10\}' $B/src/cfe_build_env_table.c | head -1); O=202610290151
sub $B/src/cfe_build_env_table.c $N $O
for c in 1 2; do sub $B/native/default_cpu$c/cpu$c/cfe_build_env_table.c $N $O
  sub $B/native/default_cpu$c/cpu$c/CMakeFiles/core-cpu$c.dir/cfe_build_env_table.c.o $N $O
  bin $B/native/default_cpu$c/cpu$c core-cpu$c $O $B/exe/cpu$c/core-cpu$c; done
for x in pre:202610290202 post:202610290203; do C=/home/user/work/procrace/c1_build/${x%%:*}/1df262a; O=${x##*:}
  N=$(grep -ao '20[0-9]\{10\}' $C/build/src/cfe_build_env_table.c | head -1)
  sub $C/build/src/cfe_build_env_table.c $N $O
  for t in tx rx; do sub $C/build/native/default/$t/cfe_build_env_table.c $N $O
    sub $C/build/native/default/$t/CMakeFiles/core-$t.dir/cfe_build_env_table.c.o $N $O
    bin $C/build/native/default/$t core-$t $O $C/exe/$t/core-$t; done; done
cat "$D/relink.txt"; wc -l < "$D/bind.tsv"
