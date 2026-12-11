# 자원 의존에서 순서 위반 후보로: 집계 (2026-12-11)

`docs/paper_notes.md` 6절 5항과 `docs/limitations.md` 7 절의 수를 다시 내는 기록이다. 도구 출력은 바꾸지 않고 `relations.jsonl` 만 읽는다. 용어는 `docs/terminology.md` 2.5, 2.7, 2.9 절이다.

```sh
python3 eval/dependency_filter.py dev=<개발 빌드 pipeline>/relations.jsonl \
    c1_pre_V0=<C1 수정 전 V0>/relations.jsonl c1_post_V0=<C1 수정 뒤 V0>/relations.jsonl \
    -o records/filter-20261211/filter.json
```

입력은 기록에 해시가 있는 출력이다. `filter.json` 의 `input_sha256` 이 다음과 같다.
- 개발 빌드: `records/reading-20261210/sha256.tsv` 의 `pipeline/relations.jsonl`
- C1 두 빌드의 V0: `records/c1-variants-20261210/sha256.tsv`

## 결과

| | 개발 빌드 | C1 수정 전 V0 | C1 수정 뒤 V0 |
|---|---|---|---|
| 자원 의존 | 1,046 | 282 | 282 |
| 기동 선행(*p* ≺ *q*) | 597(그중 infeasible 61) | 179 | 179 |
| 역선행(*q* ≺ *p*) | 26 | 8 | 8 |
| 기동 구간으로는 순서 비보장 | 423 | 95 | 95 |
| ㄴ infeasible under *c* | 5 | 0 | 0 |
| ㄴ 필요하지 않음 | 334 | 60 | 60 |
| ㄴ 필요하지만 순서에 둔감 | 76 | 29 | 31 |
| ㄴ task 생성 규칙 등으로 선행이 서는 것(위 갈래에 들지 않은 것만 셈) | 8 | 4 | 4 |
| ㄴ 필요하고 순서에 민감(네 조건 만족) | 0 | 2(`BP0_tsem`, `BP1_tsem`) | 0 |

의존 전체를 필요성으로 나누면 다음과 같다(`by_necessity`).

| | 개발 빌드 | C1 수정 전 V0 | C1 수정 뒤 V0 |
|---|---|---|---|
| 필요하지 않음 | 951 | 243 | 243 |
| 필요하지만 순서에 둔감 | 81 | 29 | 31 |
| 필요하고 순서에 민감, 기동 선행 있음 | 14 | 8 | 8 |
| 필요하고 순서에 민감, 기동 선행 없음 | 0 | 2 | 0 |

- 위 갈래는 겹치지 않게 위에서 아래로 먼저 맞는 갈래에 센 것이다. 기동 구간으로는 순서 비보장이지만 task 생성 규칙이나 초기화 단계 선행으로 선행이 서는 의존은 모두 개발 빌드 15, C1 두 빌드 각 10 이고(`unordered_but_ordered_by_other_rule`), 그중 나머지는 필요하지 않음이나 순서에 둔감 갈래에 센다.
- 한 의존에 까닭이 여럿이면 "필요하지 않음"을 먼저, 그다음 "순서에 둔감"을 센다.
- C1 수정 뒤의 두 의존은 CF 의 재시도 때문에 "순서에 둔감"으로 옮겨 갔다(29 → 31).
