#!/usr/bin/env bash
# manifest_cmp.sh MANIFEST.tsv ROOT -- for every row (sha256 TAB bytes TAB path) whose ROOT/path exists now, same/differs;
# rows whose file is absent are counted as absent.
M=$1; ROOT=$2
while IFS=$'\t' read -r h n p; do
  f="$ROOT/$p"
  if [ -f "$f" ]; then s=$(sha256sum "$f" | cut -c1-64); [ "$s" = "$h" ] && echo "same $p" || echo "DIFFERS $p recorded=${h:0:16} now=${s:0:16}"
  else echo "absent $p"; fi
done < "$M"
