#!/usr/bin/env python3
"""rb_compare.py LIST NEWDIR OLDDIR [--map NEW=OLD]... -- the outputs of the 2026-12-01 re-derivation (NEWDIR) against the
sha256 list committed for the 2026-11-19 outputs (LIST, paths relative to OLDDIR).  Every NEWDIR string in a file is
replaced by OLDDIR (and every --map NEW by its OLD) before hashing, so that a file that names its own output directory
compares with its recorded twin; a second pass adds, for each file whose replaced bytes match while its own bytes differ,
(its own sha256 -> the listed sha256) to the map (a plan sidecar's sha256 is written into the plan and the tables;
the method of records/closure-kzstatic-mc-20261119/twin_sha.py).  Left out as in twin_sha.py: space_guard.log and
status.txt (times, free bytes, repository HEAD; status.txt is checked for 'result PASS' when it exists) and again/.
Output: 'same|DIFF|only-listed|only-new <path>' and a summary; rc 0 when all compared files are the same."""
import hashlib, os, sys
SKIP = {"space_guard.log", "status.txt"}
def sha(b): return hashlib.sha256(b).hexdigest()
def main(a):
    if len(a) < 4: print(__doc__, file=sys.stderr); return 2
    lst, new, old = a[1], a[2].rstrip("/"), a[3].rstrip("/")
    subst = [(new.encode(), old.encode())]
    i = 4
    while i < len(a):
        if a[i] != "--map" or i + 1 >= len(a): print(__doc__, file=sys.stderr); return 2
        x, y = a[i + 1].split("=", 1); subst.append((x.encode(), y.encode())); i += 2
    listed = {}
    for l in open(lst, encoding="utf-8"):
        h, p = l.rstrip("\n").split("  ", 1); listed[p[2:] if p.startswith("./") else p] = h
    real = set()
    for d, ds, fs in os.walk(new):
        ds.sort()
        for f in fs: real.add(os.path.relpath(os.path.join(d, f), new))
    def skip(r): parts = r.split("/"); return parts[-1] in SKIP or "again" in parts[:-1]
    names = sorted(set(listed) | real)
    for pas in (1, 2):
        subst.sort(key=lambda p: -len(p[0])); out = []; extra = []; c = {"same": 0, "DIFF": 0, "only-listed": 0, "only-new": 0, "skipped": 0}
        for r in names:
            if skip(r):
                c["skipped"] += 1; continue
            if r not in real: out.append("only-listed " + r); c["only-listed"] += 1; continue
            if r not in listed: out.append("only-new " + r); c["only-new"] += 1; continue
            raw = open(os.path.join(new, r), "rb").read(); b = raw
            for x, y in subst: b = b.replace(x, y)
            if sha(b) == listed[r]:
                out.append("same " + r); c["same"] += 1
                if b != raw: extra.append((sha(raw).encode(), listed[r].encode()))
            else: out.append("DIFF " + r); c["DIFF"] += 1
        if pas == 1: subst.extend(e for e in extra if e not in subst)
    bad = []
    for r in sorted(real):
        if r.endswith("status.txt") and "again" not in r.split("/")[:-1]:
            if "result PASS" not in open(os.path.join(new, r), encoding="utf-8", errors="replace").read(): bad.append(r)
    for l in out: print(l)
    for r in bad: print("status-not-PASS " + r)
    print("summary listed=%d same=%d diff=%d only-listed=%d only-new=%d skipped=%d status-not-PASS=%d (map entries %d)" % (
        len(listed), c["same"], c["DIFF"], c["only-listed"], c["only-new"], c["skipped"], len(bad), len(subst)))
    return 0 if c["DIFF"] == c["only-listed"] == c["only-new"] == len(bad) == 0 else 1
if __name__ == "__main__": sys.exit(main(sys.argv))
