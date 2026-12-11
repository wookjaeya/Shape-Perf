# C1 대상 실행 기록 2026-12-03 — 수정 전·후 빌드와 통제 변형

> 덧붙임(2026-12-06). 아래 수는 그때의 도구의 것이다. CS 검출을 마감한 도구로 두 빌드의 V0 을 다시 돌린 수는 `../cs-close-20261206/README.md` 의 "보류 대상 C1"과 `../cs-close-20261206/c1_compare.tsv` 에 있다(관계 465, same_actor 209, unprovided 61. `92c80ef` 의 도구와 견주면 BP 사건 8 개의 키가 `'CFDP'` 에서 2090·6186 으로 바뀌었다). 생성→조회 행(`BP0_tsem`, `BP1_tsem`)은 그대로다. 이 기록은 고치지 않았다.

`tool/scripts/run_c1.py --records` 가 쓴 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/c1`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 두 번 돌려 같은 값이 나오는 것을 확인했다.

- 대상: `targets/c1-bpxfer-pre-1df262a-tx`(수정 전, 주 대상)와 `targets/c1-bpxfer-post-1df262a-tx`(수정 뒤).
- 실행 12 개: 두 빌드 × 변형 V0, V1, V2, V3, V4a, V4b. Pass 4–5 와 비교까지 23 초.
- 사실은 호출을 둘러싼 루프를 적는 추출기(`loops`, `docs/design.md` 3.3 절)로 다시 뽑았다. 두 빌드에 157 초씩 걸렸다(모듈 `bplib` 가 거의 전부다).
- **V0 만 빌드된 그대로다. 나머지 변형은 실험 통제다.** 변형에서 나온 수는 임무에 대한 사실이 아니다(`targets/c1-bpxfer-pre-1df262a-tx/variants.yaml`). `RESDEP_CTRL_NOPROV` 는 통제 문자열이다.
- 모델은 v7.0.1 의 것이다. 이 빌드의 소스와 대조한 항목만 "확인됨"으로 읽는다(아래 "모델에 기댄 정도").
- 표에 보이는 행은 `target.yaml` 의 `focus`(자원 유형 `osal_countsem`, 제공 BP, 사용 CF)로 고른 것이다. 분석의 입력이 아니다.

## 다시 만드는 법

```sh
# 앞 단계(소스, bitcode, 사실, 변형)는 targets/c1-bpxfer-pre-1df262a-tx/README.md 의 1–5
tool/scripts/run_c1.py --out $RESDEP_WORK/run/c1 --records records/c1-run-20261203
```

## 변형 × 결과 (수정 전 빌드, `variants.tsv`)

CF 의 조회는 `cf_cfdp.c:993`, 그 조건은 `:991`(`sem_name[0] != 0`), BP 의 생성은 `bp_flow.c:132` 다. 행은 CF 테이블의 채널이다.

| 변형 | 행 | 조회의 키 | 조회 상태 | 조건이 읽은 값 | 생성→조회 행 | 등급 | 관계 상태 (정한 쪽) | unprovided 행 | 제공자 모두 꺼짐 표시 |
|---|---|---|---|---|---|---|---|---|---|
| V0 | 0 | `BP0_tsem` | on | 66, holds | 있음 | required_candidate | on (사용 쪽) | 없음 | 아니오 |
| V0 | 1 | `BP1_tsem` | on | 66, holds | 있음 | required_candidate | on (사용 쪽) | 없음 | 아니오 |
| V1 | 0 | (빈 이름) | off | 이 행에서 조건 불성립 | 없음 | - | - | 없음 | - |
| V1 | 1 | `BP1_tsem` | on | 66, holds | 있음 | required_candidate | on (사용 쪽) | 없음 | 아니오 |
| V2 | 0, 1 | (빈 이름) | off | 0, fails | 없음 | - | - | 없음 | - |
| V3 | 0 | `RESDEP_CTRL_NOPROV` | on | holds | 없음 | - | - | `no_provider` | - |
| V3 | 1 | `BP1_tsem` | on | holds | 있음 | required_candidate | on (사용 쪽) | 없음 | 아니오 |
| V4a | 0, 1 | `BP0_tsem`, `BP1_tsem` | on | 66, holds | 없음 | - | - | `providers_without_actor` | - |
| V4b | 0, 1 | `BP0_tsem`, `BP1_tsem` | on | 66, holds | 없음 | - | - | `no_provider` | - |

- 66 은 이름의 첫 글자 `B` 다. 조건은 이름의 첫 바이트를 읽는다.
- V1 의 0 행은 사건이 되지 않는다. 흔적은 둘이다: `rows_without_key.jsonl` 의 한 줄(`focus_rows_without_key.tsv`: 호출 `cf#5`, 행 `CF.config_table[0]`, 소스 `variant/V1/mission_defs/tx/tables/cf_def_config.c`, 그 행에서 조건이 off)과, 1 행의 관계에 든 `evidence.consumer.rows_without_key`. 핸들로 닿는 대기 호출 `cf#22` 에도 같은 줄이 하나 있다.
- V2 는 조회가 키 없는 사건 하나(`cf#5`, off, `why_unknown` 이 `empty key`)로 나온다. 관계는 unknown 등급 행 셋(조회 1, 대기 2)이고 모두 off 다.
- V3 의 1 행은 `on` 이고 생성→조회 행이 있다. `on` 은 그 행에서 구성 조건이 성립한다는 뜻이다. 수정 전 코드는 0 행의 조회가 실패하면 채널 루프를 나간다(`cf_cfdp.c:995-1000`). 그러면 1 행의 조회는 실행되지 않는다. 도구는 앞 행의 실패 뒤에 그 호출에 닿는가를 보지 않는다.
- V4a 는 BP 의 코드가 분석되지만 띄우는 항목이 없다. 그래서 BP 의 생성 사건에 행위자가 없다. `providers_without_actor` 는 "도구가 그 사건의 행위자를 찾지 못했다"는 뜻이다(행의 `provider_contexts` 에 까닭이 있다). V4b 는 모듈이 없다. V4b 에서는 시작 스크립트 7 행이 "모듈 없는 항목"이라는 구성 문제로 남는다.
- "제공자 모두 꺼짐"은 어느 변형에서도 나오지 않는다. 제공 쪽을 끄는 변형이 없다. 이 표시는 시험 fixture 로만 확인된 상태다.
- 수정 뒤 빌드는 등급만 다르다. 생성→조회 행이 resource_dependency 다. 조회의 줄은 `:1003` 이다(아래 "수정 전·후").

## BP→CF 관계 행의 갈래 (V0, `focus_relations.tsv`)

키 둘(`BP0_tsem`, `BP1_tsem`)마다 일곱 행, 모두 14 행이다. 아래는 수정 전 빌드다.

| 갈래 | 제공 (BP) | 사용 (CF) | 상태 | 등급 | 등급의 까닭 | 관계 상태 | 정한 쪽 | 행 수 |
|---|---|---|---|---|---|---|---|---:|
| 생성→조회 | `OS_CountSemCreate` `bp_flow.c:132` | `OS_CountSemGetIdByName` `cf_cfdp.c:993` | created | required_candidate | 아래 | on | 사용 쪽 | 2 |
| 생성→대기(핸들) | 같음 | `OS_CountSemTimedWait` `cf_cfdp_sbintf.c:93` | created | resource_dependency | `consumer_called_again` | ungated | - | 2 |
| 생성→대기(핸들) | 같음 | 같음 | given (초기값이 0 보다 클 때) | resource_dependency | `consumer_called_again` | ungated | - | 2 |
| 반납→대기 | `OS_CountSemGive` `bp_flow.c:184` | 같음 | given | resource_dependency | `consumer_called_again` | ungated | - | 2 |
| 조회↔조회 | `OS_CountSemGetIdByName` `bp_flow.c:126` | `cf_cfdp.c:993` | - | association | - | on | 사용 쪽 | 2 |
| 조회↔대기 | `bp_flow.c:126` | `cf_cfdp_sbintf.c:93` | - | association | - | ungated | - | 2 |
| 반납↔조회 | `bp_flow.c:184` | `cf_cfdp.c:993` | - | association | - | undecided | 제공 쪽 | 2 |

생성→조회 행이 후보인 까닭(`checks`):

- 초기 상태가 전제를 만족하지 않는다. 다른 제공자가 없다. API 가 그 실패를 견디지 않는다.
- `consumer_on_failure` 는 `returns_error` 다. 조회를 둘러싼 루프는 하나이고 채널을 도는 루프다(`consumer_loop`: `every_loop_indexes_the_key`). 한 이름을 다시 조회하지 않는다.
- `consumer_call_paths` 는 `once_from_a_task_entry` 다. 경로는 둘이다. 하나는 주 task 의 진입 함수에서 루프 없이 온다(`CF_AppMain` → `CF_Init` → `CF_CFDP_InitEngine`, `cf_app.c:330`, `:252`). 다른 하나는 따라가지 못했다(포인터로 불리는 명령 처리기 `CF_CmdEnableEngine`, `cf_cmd.c:1119`).
- 그래서 후보는 기동 경로에 대한 것이다. 명령으로 엔진을 다시 켜는 경로에서는 조회가 다시 실행된다. 도구는 그 경로를 "보지 못했다"로만 적는다.

대기 행 6 개가 후보가 아닌 까닭:

- 대기 호출이 든 함수에 닿는 경로 10 개 가운데 task 진입 함수에서 루프 없이 오는 것이 없다. 1 개는 호출한 쪽의 루프를 지나고 9 개는 진입 함수까지 따라가지 못했다(`called_again`).
- 소스로 보아도 그렇다. 대기는 타임아웃 0 의 시도이고, 실패하면 다음 주기에 다시 한다(`cf_cfdp_sbintf.c:93`, `:101-115`).

이 표가 말하지 않는 것(소스를 읽어 확인한 것. 도구의 출력이 아니다):

- **반납은 이 구성에서 실행되지 않는다.** BP 의 `MsgId` 기본값은 `CFE_SB_MSGID_RESERVED` 다(`bp_semcfg.c:51-57`, `:69-70`). 계수는 받은 메시지 ID 가 그것과 같을 때만 오른다(`bp_flow.c:155-161`). 그 값은 유효한 ID 와 같지 않다(`cfe_sb_api_typedefs.h:95-100`). 그래서 `bp_flow.c:182` 의 루프는 0 바퀴다. 도구는 이것을 보지 못한다. 루프 한도에 든 값의 쓰기 조건을 따라가지 않기 때문이다. 반납 사건은 `ungated` 로 나오고, 반납→대기 행은 resource_dependency 로 남는다.
- **given 상태의 조건은 평가하지 않았다.** "초기값이 0 보다 클 때"는 모델이 적은 인자 조건이다. 그 인자는 `BP_Throttles[i].Max` 이고 키를 읽은 것과 같은 초기값에 있다(`bp_semcfg.c:69-70`). 도구는 그 값을 조건에 넣어 보지 않는다.
- **BP 는 자기 조회가 실패했을 때만 만든다**(`bp_flow.c:126-132`). 이 조건은 관계의 `evidence.provider.other_guards` 에 있다(아래).
- 대기 쪽 호출 경로에는 평가하지 못한 조건이 하나 있다(`guards_not_evaluated.consumer` 1). 구성 조건이 없어 `ungated` 로 남는다.
- 반납↔조회의 `undecided` 는 관계 규칙에서 온다: BP 의 반납은 구성 조건이 없고 평가하지 못한 조건이 하나 있다.
- 같은 행위자 안의 행(`focus_same_actor.tsv`)은 결과가 아니고 부산물이다. BP 안에서 생성→조회 2, 생성→반납 2 다.
- 이 대상의 required_candidate 는 생성→조회 2 행뿐이다.

## 한 줄로 따라가기

관계 `bp#16/k0 → cf#5/k0` 한 줄에 든 것(`relations.jsonl`, 필드는 `docs/design.md` 3.11 절).

| 항목 | 값 |
|---|---|
| 제공 쪽 | `OS_CountSemCreate`, `app_path/bp/fsw/src/bp_flow.c:132`, 함수 `initialize_throttling`, 키의 행 `initializer of BP_Throttles[0]` |
| 사용 쪽 | `OS_CountSemGetIdByName`, `app_path/cf/fsw/src/cf_cfdp.c:993`, 함수 `CF_CFDP_InitEngine`, 키의 행 `default table image CF.config_table[0]` |
| 테이블 | 테이블 `CF.config_table`, 모듈 `tables/cf_def_config`, 객체 `CF_config_table`, 소스 `mission_defs/tx/tables/cf_def_config.c` |
| 사용 쪽 조건 | `cf_cfdp.c:991`, `ne`, holds, 읽은 값 66 |
| 제공 쪽 조건 (`other_guards`) | `bp_flow.c:124` 루프 계수기 `< 2`. `bp_flow.c:126` "`OS_CountSemGetIdByName` (`bp#15`) 의 결과 `eq 0`, `taken: false`": 자기 조회가 실패한 쪽에서만 만든다 |
| 판정 | 키 `BP0_tsem`, 상태 created, required_candidate, on, 정한 쪽은 사용 쪽 |
| 등급의 근거 | `checks.consumer_on_failure`, `consumer_loop`, `consumer_call_paths`(위) |

한 줄에 없는 것:

- 테이블 소스 안에서 그 행의 줄 번호(40, 54). 사실에 초기값의 위치가 없다. 파일과 행 번호까지만 나온다.
- BP 의 이름 목록이 든 파일과 줄(`bp_semcfg.c`). 전역 초기값의 위치도 사실에 없다. 전역의 이름과 행 번호만 나온다.
- 제공 쪽 조건이 성립하는가. `other_guards` 는 조건을 보여 줄 뿐이고 평가하지 않는다. 관계의 제공 쪽 상태는 `ungated` 다.
- 모델이 적은 제공 쪽 인자 조건(`provider_condition`)의 값.

## 수정 전·후 (`crossbuild.tsv`, `crossbuild_focus.tsv`)

사건과 관계를 id 가 아니라 (행위자, 모듈, 파일, 함수, API, 함수 안에서 몇 번째 호출인가, 효과, 자원 유형, 키)로 맞추었다. 줄은 맞추는 데 쓰지 않았다.

| 변형 | 사건 (맞춘 수 / 그 가운데 다른 것) | 관계 (맞춘 수 / 다른 것) | unprovided (맞춘 수 / 다른 것) | 한쪽에만 있는 것 |
|---|---|---|---|---|
| V0 | 714 / 2 | 443 / 2 | 67 / 0 | 0 |
| V1 | 712 / 1 | 436 / 1 | 67 / 0 | 0 |
| V2 | 712 / 1 | 432 / 0 | 67 / 0 | 0 |
| V3 | 714 / 2 | 436 / 1 | 70 / 0 | 0 |
| V4a | 701 / 2 | 391 / 0 | 99 / 0 | 0 |
| V4b | 612 / 2 | 382 / 0 | 70 / 0 | 0 |

- 다른 사건은 CF 의 조회 사건이다(`cf#5`, `cf_cfdp.c:993` 과 `:1003`). 다른 필드는 `loop.depth`(둘러싼 루프 1 과 2)와 `loop.counters`(`< 2` 와 `< 2`, `< 25`)다. 수정 뒤에 재시도 루프가 하나 더 있다.
- 사건에서 견준 필드는 `resolution`, `source`, `op`, `in_loop`, `activity.status`, `why_unknown`, 키 없는 행의 수, `tasks`, `loop.depth`, `loop.counters` 다. `cond`, `result.tests`, 조건 기록은 견주지 않았다. "같다"는 이 필드가 같다는 뜻이다. 사건이 똑같다는 뜻이 아니다. 조회 사건은 `cond` 와 `result.tests` 도 다르다.

다른 관계는 생성→조회 행뿐이다. 다른 필드는 다섯이다.

| 필드 | 수정 전 (`cf_cfdp.c:993`) | 수정 뒤 (`cf_cfdp.c:1003`) |
|---|---|---|
| `level` | required_candidate | resource_dependency |
| `checks.consumer_on_failure` | `returns_error` | `retries` |
| `checks.consumer_loop.reading` | `every_loop_indexes_the_key` (루프 1 개) | `a_loop_does_not_index_the_key` (루프 2 개. 키의 첨자가 아닌 루프의 계수기 `< 25`, `cf_cfdp.c:1001`) |
| `checks.consumer_tests_unmet_codes` | `[]` | `[OS_ERR_NAME_NOT_FOUND]` |
| `checks.not_required_because` | 없음 | `consumer_retries`, `consumer_tests_unmet_code` |

- 수정 전: 조회는 채널마다 한 번이고, 실패하면 루프를 나가 초기화가 실패한다(`cf_cfdp.c:991-1001`, `cf_app.c:252`, `:330-334`). 도구는 이것을 "둘러싼 루프가 모두 키의 첨자다"와 "task 진입 함수에서 루프 없이 닿는 경로가 있다"로 읽어 후보로 올린다.
- 수정 뒤: 조회를 둘러싼 루프가 하나 더 있고 그 루프는 키를 바꾸지 않는다. 한도는 25 다. 도구는 `retries` 로 읽어 후보에서 내린다. 재시도 사이의 지연은 기록에 없다.
- `a_loop_does_not_index_the_key` 는 "그 루프에서 호출이 되풀이된다"까지만 말한다. 바퀴마다 키가 같다는 증명은 아니다.
- 대기 행 6 개는 두 빌드에서 같다(resource_dependency, `consumer_called_again`).
- V2, V4a, V4b 에는 생성→조회 행이 없어 다른 관계가 없다.

## 검토 기준과 결과

| 기준 | 결과 | 근거 |
|---|---|---|
| 빈 이름이면 조회가 off | 충족 | V1 의 0 행(그 행에서 조건 off), V2(사건 off, `:991` fails, 값 0) |
| 이름이 맞으면 BP 생성 지점 → CF 조회 지점, 같은 키, 상태 created | 충족 | V0 두 행 |
| 테이블 행과 소스 근거가 관계 한 줄에 | 일부 충족 | 호출 지점 둘, 행 번호, 테이블 소스 파일, 사용 쪽 조건과 값, 제공 쪽의 다른 조건은 한 줄에 있다. 소스 안의 줄 번호, BP 이름 목록의 위치, 제공 쪽 조건의 평가는 없다 |
| 제공자가 없거나 이름이 다르면 BP→CF 행이 없고 unprovided 행이 있다 | 충족 | V3 의 0 행, V4a, V4b |
| 두 채널 가운데 하나만 비우면 그 행의 흔적이 남는다 | 충족 | V1: `rows_without_key.jsonl`, 관계의 `evidence.consumer.rows_without_key` |
| 수정 전·후를 파일·키로 맞추어 견준다 | 충족 | `crossbuild.tsv` |
| 수정 전 빌드에 필수 순서 후보(`docs/case_applicability.md`) | 충족 (기동 경로에 대해) | 생성→조회 2 행이 required_candidate 다. 근거는 `consumer_loop` 와 `consumer_call_paths` 다. 명령 처리기에서 오는 경로는 따라가지 못했다 |
| 수정 뒤 빌드에 재시도 창이 붙은 후보 | 일부 충족 | 후보로 올리지 않는다(`retries`). 재시도 루프의 한도 25 와 검사하는 코드(`OS_ERR_NAME_NOT_FOUND`)는 기록에 나온다. 지연은 없다 |
| 모델에 기댄 정도를 기록에 표시 | 충족 | 아래 |

## 모델에 기댄 정도 (`counts.json` 의 `by_model_label`, `by_resource_type`)

주 대상 V0 의 사건 714, 관계 443 을 모델 항목의 대조 결과로 나누었다.

- 표시는 사건마다 붙인다. 사건의 API(또는 모델 동작)가 대조한 항목(`target.yaml` 의 `model_applicability.entries`)이면 그 자원 유형의 표시를 받는다. 아니면 "not compared" 다. 자원 유형이 같아도 대조하지 않은 API 의 사건은 확인된 것이 아니다.
- 관계는 양쪽 사건이 모두 대조한 항목일 때만 표시를 받는다. 한쪽이라도 아니면 "not compared" 다.

| 표시 | 뜻 | 사건 | 관계 |
|---|---|---:|---:|
| same | 원형과 정의가 같다. 근거 줄 가운데 글자가 다른 것은 한 사람이 읽어 뜻이 같다고 보았다 | 14 | 14 |
| read, differs | 구현이 다르다. 한 사람이 읽어 뜻이 선다고 본 것 | 32 | 0 |
| not compared | 대조하지 않았다 | 668 | 429 |

- "same" 의 관계 14 행은 위 BP→CF 14 행이다. 양쪽이 `OS_CountSemCreate`, `OS_CountSemGetIdByName`, `OS_CountSemTimedWait`, `OS_CountSemGive` 다.
- 그 가운데 4 행(created 상태의 행)은 `checks.removed_by_non_api_ops` 에 `es_app_cleanup` 을 적는다. 이 모델 동작은 대조하지 않았다. 등급은 이 항목을 쓰지 않는다(`counts.json` 의 `relations_with_a_check_on_an_operation_not_compared`).
- `osal_countsem` 유형의 사건 15 개 가운데 13 개가 대조한 항목이다. 나머지 2 개는 `OS_CountSemDelete` 다(대조하지 않았다). `es_lib` 유형은 4 개 가운데 1 개만이다(`CFE_ES_GetLibIDByName`, `CFE_ES_GetModuleInfo` 는 대조하지 않았다).
- `osal_countsem` 의 근거 줄은 15 개 가운데 2 개, `OS_CountSemCreate` 는 4 개 가운데 1 개가 글자로 다르다. `es_startup_lib_entry` 는 3 개 가운데 1 개가 다르다. 한 사람이 읽어 뜻이 같다고 보았다. 독립된 검토는 없다.
- CF 의 키는 테이블 이미지에서 온다. 그 경로는 테이블 API 항목(`CFE_TBL_Register`, `CFE_TBL_GetAddress`)에 기댄다. 이 항목은 "read, differs" 다. 알려진 차이는 한 번도 적재되지 않은 테이블의 출력 인자 하나다. 키를 푸는 경로는 테이블 이름으로 기본 이미지를 읽을 뿐이고 그 출력 값을 쓰지 않는다.
- **"not compared" 의 수는 이 빌드에서 확인된 결과가 아니다.** SB 관계 282 행이 여기에 든다. 모델의 자체 검사는 이 빌드의 소스에서 `sb.yaml` 126 건을 낸다.

## 전체 수 (`counts.json`)

| | 수정 전 V0 |
|---|---|
| 앱 / 코어 서비스 / 라이브러리 | 5 / 5 / 1 |
| 분석하지 않은 모듈 | `tinycbor`(시작 스크립트 1 행, 미리 빌드된 것) |
| 구성 문제 | 0 |
| 사건 | 714: 구성 조건 없음 691, on 22, some 1 |
| 풀지 못한 키 | 101 |
| 관계 | 443: association 104, resource_dependency 259, required_candidate 2, unknown 78 |
| 관계 상태 | 구성 조건 없음 395, on 44, some 2, undecided 2 |
| unprovided | 67: `no_provider` 27, `providers_without_actor` 40. 사용 쪽 사건에 행위자가 있는 행 54, 없는 행 13 |
| 키 없는 행의 기록 | V0 는 0. V1 과 V2 는 호출 2 개씩(`cf#5`, `cf#22`) |
| 추출기 한계에 닿은 수 | max_depth 29, guard_depth 83, max_alts 3, max_nodes 8 |
| Pass 4 한계에 닿은 수 | 0 |

- 코어 서비스 5 개는 `CFE_ES_ObjectTable` 의 행에서 찾았다(`analysis_params.core_object_table`). 이 매개변수를 주지 않으면 0 개다.
- 수정 뒤 V0 는 등급만 다르다: resource_dependency 261, required_candidate 0.
- unprovided 의 수에는 사용 쪽 사건에 행위자가 없는 행이 들어 있다. 그 사용 쪽도 도구가 귀속하지 못한 코드다. V4a 는 99 행 가운데 46 행이 그렇다(BP 자신의 조회가 여기에 든다: `bp#15`, `bp_flow.c:126`). `counts.json` 의 `unprovided_by_consumer_actor` 에 나누어 적었다.

## 한계

- 후보는 "실패한 호출이 다시 실행되는 것이 보이지 않는다"는 뜻이다. 본 것은 호출이 든 함수의 루프와, 그 모듈 안의 직접 호출로 이어진 경로다. 포인터 호출과 다른 모듈에서 오는 호출 위는 보지 못한다. task 가 다시 시작되는 경우도 보지 않는다.
- 수정 전의 후보는 기동 경로의 것이다. 같은 조회에 명령 처리기에서 오는 경로가 하나 더 있고, 도구는 그 경로를 따라가지 못했다.
- 반납이 이 구성에서 실행되지 않는다는 것을 도구는 보지 못한다. 반납→대기 2 행과 반납↔조회 2 행은 그 사실 없이 나온 행이다.
- 모델이 적은 제공 쪽 인자 조건("초기값이 0 보다 클 때")은 평가하지 않았다.
- "on" 은 기본 테이블 이미지에서 CF 의 조건이 성립한다는 뜻이다. BP 쪽은 구성 조건이 없어 아무것도 확인해 주지 않는다. 실행 중 조건과 실행 순서는 말하지 않는다. 앞 행의 조회가 실패한 뒤에 뒤 행의 조회에 닿는가도 보지 않는다(V3).
- 변형은 CF 테이블 한 장, 시작 스크립트, 모듈 집합만 바꾼다. BP 쪽 이름을 바꾸는 변형, 제공 쪽을 끄는 변형, 다른 앱이 만든 이름과 맞추는 변형은 없다.
- 통제 문자열이 어느 모듈에도 없다는 확인은 문자열 상수만 본다.
- 모듈 `bplib` 의 사실 추출에 150 초쯤 걸린다.
- `params.json` 의 `modules_json_sha256` 은 기계마다 다르다(그 파일에 작업 디렉터리의 경로가 든다). 다시 만들 때 견줄 것은 `modules_sha256_list` 와 `sha256.tsv` 다.
- 번들 커밋 `1b0b338` 과 cpu `rx` 의 빌드는 돌리지 않았다.
- 판독자의 정답과 대조한 것이 아니다. 개발 자료다.
