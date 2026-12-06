#!/usr/bin/env bash
E=/home/user/Shape-Perf/research/cfs_procrace/env/c1
echo "== tinycbor $(date -u +%FT%TZ)"; "$E/tinycbor.sh" > /dev/null 2>&1; echo "rc=$?"
for b in pre:1df262a post:1df262a pre:1b0b338 post:1b0b338; do
  echo "== $b $(date -u +%FT%TZ)"; "$E/build_one.sh" ${b%%:*} ${b##*:} > /dev/null 2>&1; echo "rc=$?"
done
echo "done $(date -u +%FT%TZ)"
