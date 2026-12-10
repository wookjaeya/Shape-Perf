# 판독 준비(2026-12-10)

판독 전에 고정한 입력이다. 판독 결과는 아직 없다. 대상은 개발 빌드(`cfs-v7.0.1-native_std-cpu1`)이다.

## 무엇을 고정했나

| 파일 | 내용 |
|---|---|
| `units_summary.json` | 판독 단위의 모집단. 의존성 등급(resource_dependency, required_candidate) 1,046 행을 777 단위로 묶었다 |
| `sample.jsonl` | 층별 표본 99 단위. 판독자가 `verdict`, `reason`, `reader`, `case` 를 채운다 |
| `compare_module_pairs.tsv` | SB 모듈 쌍 비교의 네 형태(전 규칙, 등급만, `state` 방향의 두 귀속) |
| `compare_module_pairs_lists.tsv` | 공통 단위(서비스 귀속)와 호출자 귀속의 도구 단독·기준선 단독 쌍과 도구 쪽 키 |
| `types.tsv` | 실험 2 의 집계: 자원 유형별 의존 행·단위, 층, 줄 없는 단위, 그 유형을 찾는 기준선과 같은 단위를 찾은 수, 호출 그래프에서 보이는지 |
| `sha256.tsv` | 입력과 출력의 해시. `units.jsonl` 은 커밋하지 않았다. 아래 명령으로 다시 만든다 |

## 판독 단위와 표본

- 단위: (제공 지점, 자원 유형, 키, 사용 지점). 지점은 줄이 있으면 (행위자, 파일, 줄)이다. 줄이 없는 모델 사건(서비스 동작, 기동 단계, 코어 기동표의 행)이면 (행위자, 동작, 효과)이고 모델의 cFE 근거 범위가 붙는다. 같은 단위의 다른 상태, task, 대안은 `rows` 와 `states` 에 모은다(`eval/reading_sheet.py`).
- 모집단: 777 단위(앱–앱 250, 코어–앱 462, 코어–코어 59, 기타 6). 줄이 없는 쪽이 있는 단위 411 개는 모두 근거 범위가 있다.
- 층: 층 × 출처(줄 없는 쪽의 모델 동작, 아니면 API 안의 송신 `side_transmit`, 아니면 자원 유형). 16 층이다.
- 추출: 시드 20261210, 층마다 6 단위, 10 단위 이하인 층은 전부. 99 단위(앱–앱 12, 코어–앱 48, 코어–코어 33, 기타 6).

| 층 | 모집단 | 표본 |
|---|---|---|
| app-app/sb_route | 84 | 6 |
| app-app/side_transmit | 166 | 6 |
| core-app/es_app | 20 | 6 |
| core-app/es_core_start | 45 | 6 |
| core-app/es_main_start | 25 | 6 |
| core-app/sb_cmd_enable_sub_reporting | 45 | 6 |
| core-app/sb_route | 70 | 6 |
| core-app/sb_task_init | 146 | 6 |
| core-app/side_transmit | 20 | 6 |
| core-app/tbl_task_init | 91 | 6 |
| core-core/es_core_start | 10 | 10 |
| core-core/es_main_start | 8 | 8 |
| core-core/sb_cmd_enable_sub_reporting | 9 | 9 |
| core-core/sb_task_init | 32 | 6 |
| other/osal_mutex | 2 | 2 |
| other/osal_timebase | 4 | 4 |

- 채점: `reading_sheet.py score` 가 층별 참·거짓·미결, 결정된 단위의 정밀도, 미결을 모두 거짓·모두 참으로 둔 범위, Wilson 95% 구간을 낸다. 전체는 층의 모집단 크기로 가중한다. 양성만 읽으므로 재현율은 내지 않는다.

## 기준선 대비 판독(실험 1)

공통 단위(API 안의 송신을 보내는 서비스 모듈에 귀속)의 SB 모듈 쌍이다. 두 쪽 모두 판독으로 확인·기각·미결을 정한다.

| 쪽 | 쌍 |
|---|---|
| 도구 단독 후보 7 | `evs->hs`, `lc->sc`, `sb->sbn`, `sbn->sb`, `sbn->to_lab`, `sch_lab->cf`, `time->sch_lab` |
| 기준선 단독 8 | `ds->hs`, `ds->sbn`, `hs->es`, `hs->tbl`, `tbl->ds`, `tbl->hk`, `tbl->to_lab`, `to_lab->hs` |

1차 원인은 `docs/remaining_plan_feasibility.md` 5, 6 절에 있다. `ds->sbn`, `tbl->ds` 는 호출자 귀속에서는 MID 2062 로만 "공통"이 되던 쌍이다.

호출자 귀속의 도구 단독 34 쌍 가운데 27 쌍은 MID 2062 이다. 이들은 기준선 대비 추가분이 아니다. 호출자 추적으로 드러난 관계(앱의 구독 호출이 SB 안의 2062 송신을 일으킴)로 따로 보고한다(PI 결정, 2026-12-10).

## SB 밖의 의존(실험 2, 집계만)

`types.tsv` 에서. 대표 사례 판독은 아직 하지 않았다.

- SB 서비스 상태(`sb_service`) 231 단위, TBL 서비스 상태(`tbl_service`) 91 단위, ES 기동 상태(`es_system_state`) 9 단위는 찾는 기준선이 없다. 모두 모델 동작에서 오며 모듈이 없어 호출 그래프로도 판정할 수 없다.
- ES 앱(`es_app`) 94 단위와 OSAL task 5 단위는 API 문자열 기준선이 찾는 유형이지만, 같은 단위를 찾은 것은 0 이다. 74 단위는 한쪽이 코어 기동표나 기동 단계라 문자열로 보이는 호출이 없다.
- OSAL 시간 기준(`osal_timebase`) 4 단위 중 2 단위를 API 문자열 기준선도 찾는다.

## 비교 형태별 수(개발 빌드, `sbgraph_tables`)

| 형태 | 도구 | 기준선 | 공통 | 도구 단독 | 기준선 단독 | 방향을 정하지 못한 도구 행 |
|---|---|---|---|---|---|---|
| 전 규칙(모든 등급, API 이름 방향) | 87 | 50 | 48 | 39 | 2 | 485 |
| 등급만 제한 | 79 | 50 | 44 | 35 | 6 | 170 |
| `state` 방향, 서비스 귀속 | 49 | 50 | 42 | 7 | 8 | 0 |
| `state` 방향, 호출자 귀속 | 78 | 50 | 44 | 34 | 6 | 0 |

전 규칙의 수는 `records/side-effects-20261207/compare.tsv` 와 같다.

## 추론별 효과(실험 3, 기존 기록에서)

`records/side-effects-20261207/README.md` 의 1단계 → 2단계 비교(개발 빌드)다. 새 실행은 하지 않았다.

| 추론 | 관계 변화 | 그중 resource_dependency |
|---|---|---|
| API 안의 송신(구독 보고) | +279 | 186 |
| 기동 단계 5 의 전제(E05 앞 고리) | +102 | 24 |
| 명령 trigger | +6 | 1 |
| 명령 코드가 달라 뺀 쌍 | −10 쌍 | |
| 켜질 수 없는 보고를 뺌(기동 순서·task 순서) | −42 | 28 |

## 명령 코드 수정의 영향

`commands.py` 의 두 수정(커밋 `8857353`) 뒤 세 빌드(개발, C1 수정 전·뒤)의 Pass 4·5 출력은 기록과 바이트 단위로 같다. `row_join_ids_with_unresolved_code` 는 세 빌드 모두 0 이다.

## 하지 않은 것

- C1 변형 V1–V4b 재실행(실험 4): 작업 디렉터리의 변형 facts 가 2단계 전 추출기로 만든 것이다. 다시 하려면 `make_variants.py --facts` 부터 해야 한다. C1 은 수정 전·뒤 두 빌드(`records/side-effects-20261207/c1-pre`, `c1-post`)로 사례 연구를 한다.
- 규칙을 하나씩 끄는 대조 실행: 위 기존 기록으로 대신한다.

## 다시 만들기

```sh
RESDEP_WORK=... RESDEP_OUT=$RESDEP_WORK/run/<dir> tool/scripts/run_dev.sh --no-tests --records <dir>
python3 eval/reading_sheet.py units $RESDEP_WORK/run/<dir>/pipeline --model model/cfs-v7.0.1 \
    -o units.jsonl --summary units_summary.json
python3 eval/reading_sheet.py sample units.jsonl --seed 20261210 --per-stratum 6 --all-below 10 -o sample.jsonl
# 판독 뒤
python3 eval/reading_sheet.py score sample.jsonl --units units.jsonl -o score.json
```
