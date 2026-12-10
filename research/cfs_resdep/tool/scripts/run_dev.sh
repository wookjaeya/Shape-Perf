#!/bin/sh
# Reproduces the development run from the per-module bitcode: tests, model check, apis.json,
# the build's symbol list (build_symbols.json, design.md 3.12), extractor over every module,
# format check of the facts it wrote, passes 4-5, report, baselines, comparison, one variant run,
# sha256 of the outputs, the step times and what the test suites ran (tests.tsv: executed, skipped).
#
#   tool/scripts/run_dev.sh [--no-tests] [--records DIR] [--indirect-target-rule exact|module]
#                           [--member-extent-unsummarised not_applied|handoff_applied|applied]
#
#   --records DIR   also write the small summary files (counts, sha256, times) into DIR
#   --indirect-target-rule R   the extractor's rule for resolving the targets of indirect calls
#                   (default exact; design.md 3.3); the facts record it in params
#   --member-extent-unsummarised R   what the member-extent assumption does when the callee's code
#                   is not summarised completely (default not_applied; design.md 5); recorded in params
#
# Environment:
#   RESDEP_WORK    work directory outside the repository (default <repo>/../work/resdep)
#   RESDEP_TARGET  bitcode directory with modules.json (default $RESDEP_WORK/targets/cfs-v7.0.1-native_std-cpu1)
#   RESDEP_OUT     output directory (default $RESDEP_WORK/run/dev)
#
# The model (model/cfs-v7.0.1) is checked against the source of the bundle it was written for, the bundle of the
# development target (its bitcode directory under $RESDEP_WORK/targets), whatever RESDEP_TARGET is; another build
# such as a C1 target is not the model's source (targets/<name>/model_applicability.md compares it).
#
# The startup script is the bitcode directory's own cfe_es_startup.scr (a materialised variant has one), else that
# of the target description targets/<name of the bitcode directory>/, else that of the development target. The
# parameters of passes 4-5 that a target description sets (`analysis_params` of targets/<name>/target.yaml, as
# run_c1.py passes them) are passed with --param.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
SPACE=$(cd "$HERE/../.." && pwd)
REPO=$(cd "$SPACE/../.." && pwd)
W=${RESDEP_WORK:-$(cd "$REPO/.." && pwd)/work/resdep}
TARGET=${RESDEP_TARGET:-$W/targets/cfs-v7.0.1-native_std-cpu1}
OUT=${RESDEP_OUT:-$W/run/dev}
MODEL=$SPACE/model/cfs-v7.0.1
TNAME=$(basename "$TARGET")
if [ -f "$TARGET/cfe_es_startup.scr" ]; then
    STARTUP=$TARGET/cfe_es_startup.scr
elif [ -f "$SPACE/targets/$TNAME/cfe_es_startup.scr" ]; then
    STARTUP=$SPACE/targets/$TNAME/cfe_es_startup.scr
else
    STARTUP=$SPACE/targets/cfs-v7.0.1-native_std-cpu1/cfe_es_startup.scr
fi
BUILD=$W/build/extract
TESTS=1
RECORDS=
INDIRECT_RULE=exact
MEMBER_UNSUMMARISED=not_applied

while [ $# -gt 0 ]; do
    case "$1" in
        --no-tests) TESTS=0 ;;
        --records) RECORDS=$2; shift ;;
        --indirect-target-rule) INDIRECT_RULE=$2; shift ;;
        --member-extent-unsummarised) MEMBER_UNSUMMARISED=$2; shift ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done

mkdir -p "$OUT"
export PYTHONDONTWRITEBYTECODE=1 RESDEP_WORK="$W"
TIMES=$OUT/times.tsv
printf 'step\tseconds\n' >"$TIMES"
now() { python3 -c 'import time; print(f"{time.time():.3f}")'; }
step() {  # step <name> <command...>: runs the command and records its wall time
    name=$1; shift
    echo "== $name"
    t0=$(now)
    "$@"
    t1=$(now)
    python3 -c "import sys; print(f'{sys.argv[1]}\t{float(sys.argv[3]) - float(sys.argv[2]):.2f}')" "$name" "$t0" "$t1" >>"$TIMES"
}
resdep() { (cd "$SPACE/tool" && python3 -m resdep "$@"); }
# the target's analysis_params as --param arguments, one per line (none for a target without them)
PARAMS_FILE=$OUT/analysis_params.args
python3 - "$SPACE/targets/$TNAME/target.yaml" >"$PARAMS_FILE" <<'PY'
import json, os, sys
import yaml
path = sys.argv[1]
d = yaml.safe_load(open(path)) if os.path.exists(path) else {}
for k, v in sorted(((d or {}).get("analysis_params") or {}).items()):
    print("--param")
    print(f"{k}={json.dumps(v, sort_keys=True)}")
PY
params() { # params <command...>: runs the command with the target's --param arguments appended
    set -- "$@"
    while IFS= read -r a; do set -- "$@" "$a"; done <"$PARAMS_FILE"
    "$@"
}
MODEL_TARGET=$W/targets/cfs-v7.0.1-native_std-cpu1   # the build the model was written for
[ -f "$MODEL_TARGET/modules.json" ] || MODEL_TARGET=$TARGET
CFS_DIR=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["cfs_dir"])' "$MODEL_TARGET/modules.json")

build() {
    cmake -S "$SPACE/tool/extract" -B "$BUILD" -G Ninja -DCMAKE_BUILD_TYPE=Release >"$OUT/build.log"
    cmake --build "$BUILD" >>"$OUT/build.log"
}
step build build

# tests.tsv: what each test suite ran. A skipped test is counted as skipped, not as run.
TESTS_TSV=$OUT/tests.tsv
printf 'suite\texecuted\tskipped\tresult\tdetail\n' >"$TESTS_TSV"
suite() {  # suite <name> <unittest command...>: shows the output and records executed/skipped/result
    suite_name=$1; shift   # not "name": step keeps its own in that variable
    suite_rc=0
    "$@" >"$OUT/test_$suite_name.log" 2>&1 || suite_rc=$?
    cat "$OUT/test_$suite_name.log"
    python3 - "$suite_name" "$OUT/test_$suite_name.log" "$suite_rc" >>"$TESTS_TSV" <<'PY'
import re, sys
name, log, rc = sys.argv[1], open(sys.argv[2]).read(), int(sys.argv[3])
ran = re.search(r"^Ran (\d+) tests?", log, re.M)
skipped = re.search(r"skipped=(\d+)", log)
detail = re.search(r"^facts files checked: \d+", log, re.M)
ran, skipped = int(ran.group(1)) if ran else 0, int(skipped.group(1)) if skipped else 0
print(f"{name}\t{ran - skipped}\t{skipped}\t{'ok' if rc == 0 else 'failed'}\t{detail.group(0) if detail else ''}")
PY
    return $suite_rc
}
if [ "$TESTS" = 1 ]; then
    step test_extract suite extract sh "$SPACE/tool/tests/extract/run_tests.sh"
    step test_resdep suite resdep sh -c "cd '$SPACE/tool/tests/resdep' && python3 -m unittest discover -s . -p 'test_*.py'"
    step test_baselines suite baselines python3 -m unittest discover -s "$SPACE/tool/tests/baselines"
fi

step model_check resdep model check "$MODEL"
step model_check_source python3 "$MODEL/check_model.py" "$MODEL" "$CFS_DIR"
step apis resdep model apis "$MODEL" -o "$OUT/apis.json"

rm -rf "$OUT/facts" "$OUT/symbols"
step extract python3 "$SPACE/tool/tests/extract/run_target.py" --extract "$BUILD/resdep-extract" \
    --target "$TARGET" --apis "$OUT/apis.json" --out "$OUT/facts" --startup "$STARTUP" -- --indirect-target-rule "$INDIRECT_RULE" --member-extent-unsummarised "$MEMBER_UNSUMMARISED" \
    >"$OUT/extract.txt"
if [ "$TESTS" = 1 ]; then
    # the format check of the extractor tests, on the facts that were just written (design.md 3.3-3.5, 3.10)
    step test_facts_format suite facts_format env RESDEP_FACTS_DIR="$OUT/facts" \
        sh "$SPACE/tool/tests/extract/run_tests.sh" FactsDirTests
fi

P=$OUT/pipeline
mkdir -p "$P"
step resolve params resdep resolve --model "$MODEL" --facts "$OUT/facts" --modules "$TARGET/modules.json" \
    --startup "$STARTUP" -o "$P" >"$P/resolve.txt"
step infer resdep infer --model "$MODEL" --events "$P/events.jsonl" -o "$P" >"$P/infer.txt"
step report resdep report "$P"

# Variant: follow the indirect calls whose targets the extractor resolved (design.md 4 does not).
V=$OUT/variant_indirect
mkdir -p "$V"
step variant_resolve params resdep resolve --model "$MODEL" --facts "$OUT/facts" --modules "$TARGET/modules.json" \
    --startup "$STARTUP" -o "$V" --param follow_resolved_indirect_calls=true >"$V/resolve.txt"
step variant_infer resdep infer --model "$MODEL" --events "$V/events.jsonl" -o "$V" >"$V/infer.txt"
resdep report "$V" >/dev/null

step baselines python3 "$SPACE/tool/baselines/run_baselines.py" --target-dir "$TARGET" --startup "$STARTUP" \
    --out "$OUT/baselines" >"$OUT/baselines.txt"
# The comparison counts the tool's dependency levels (resource_dependency, required_candidate), with the SB
# publisher read from the relation's state (compare.py). Two earlier forms are kept beside it for the record:
# compare_earlier.json (every level, publisher by API name: the table of the records before 2026-12-10) and
# compare_level_only.json (dependency levels, publisher by API name).
LEVELS="--level resource_dependency --level required_candidate"
cmp_() { python3 "$SPACE/tool/baselines/compare.py" --relations "$P/relations.jsonl" --events "$P/events.jsonl" \
    --baselines "$OUT/baselines" --modules-json "$TARGET/modules.json" "$@"; }
step compare cmp_ $LEVELS --json "$OUT/compare.json" >"$OUT/compare.txt"
cmp_ --sb-direction api_name --json "$OUT/compare_earlier.json" >"$OUT/compare_earlier.txt"
cmp_ --sb-direction api_name $LEVELS --json "$OUT/compare_level_only.json" >"$OUT/compare_level_only.txt"

(cd "$OUT" && find apis.json build_symbols.json facts pipeline variant_indirect baselines compare.json \
    compare_earlier.json compare_level_only.json -type f | LC_ALL=C sort \
    | xargs sha256sum) >"$OUT/sha256.txt"

if [ -n "$RECORDS" ]; then
    python3 "$HERE/dev_summary.py" --out "$OUT" --records "$RECORDS"
fi
echo "outputs in $OUT"
