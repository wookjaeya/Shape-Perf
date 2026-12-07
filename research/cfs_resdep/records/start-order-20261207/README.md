# 기동 순서 기록 2026-12-07 (모델 확장 0·1단계)

`tool/scripts/run_dev.sh --records records/start-order-20261207` 가 쓴 개발 대상의 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/final`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 같은 코드로 한 번 더 돌렸다(`$RESDEP_WORK/run/final2`). 사건, 관계, same_actor, unprovided, `rows_without_key.jsonl`, `contexts.json` 이 바이트까지 같다. facts 는 앞 기록 `../cs-close-20261206/` 의 실행과 개발 대상, C1 의 두 빌드 모두 같다. 이번 단계는 추출기를 고치지 않았다.

계획은 `docs/model_extension_plan.md` 다. PI 결정으로 단계 0 과 1 만 했다. 단계 2–4 는 하지 않았다.

이 디렉터리에 더 둔 것:

- `c1-pre/`, `c1-post/`: 보류 대상 C1 의 두 빌드를 이번 도구로 돌린 요약(`counts.json`, `params.json`, `sha256.tsv`, `times.tsv`, `relations_start_order.tsv`). 명령은 같고 `RESDEP_TARGET` 만 다르다. 시험 수는 개발 대상과 같다.
- `controls.tsv`: 대조 실행의 수(아래 "대조 실험").
- `vs_cs_close.tsv`: 세 빌드를 앞 기록의 도구와 이번 도구로 견준 수.
- `relations_start_order.tsv`(새 표): 관계를 새 검사 값과 등급/층으로 나눈 수.

## 목표와 결과

목표는 기동 순서를 도구가 쓰게 하는 것이다. 전에는 순서가 모델의 글(`notes`)에만 있었다. 그래서 SB 를 부르는 178 곳이 모두 똑같이 SB 의 앱 ID 설정에 달린다고 나왔다(`docs/case_tool_status.md` R2).

단계 0 은 사례마다 도구 출력을 대조한 기록이다(`docs/case_tool_status.md`, 이번에 "1단계 뒤" 절을 더했다).

단계 1 이 더한 것:

- 사건마다 기동 차례 안의 위치(`start_position`, 구간 `[from, to]`). 끝이 없으면 `to` 가 `null` 이다.
- 관계마다 `checks.consumer_may_run_before_provider`. 값은 넷이다.
  - `always_after`: 제공 쪽이 끝난 뒤에만 사용 쪽이 시작한다. `not_required_because` 에 `ordered_by_start_up` 을 더한다.
  - `always_before`: 사용 쪽이 제공 쪽 시작 전에 끝난다. 그 호출 때는 매번 전제가 서지 않았다.
  - `may_run_before`: 둘 다 아니다.
  - `unknown`: 한쪽 위치를 모른다.
- ES 의 기동 단계 3, 4, 5 를 사건으로 낸다(`step:<키>:es_main_start`). 그래서 대기 API 의 전제 `reached` 에 제공자가 생긴다.

관계의 등급은 세 빌드 모두 하나도 바뀌지 않았다. `ordered_by_start_up` 이 붙은 관계(개발 대상 583, C1 175 씩)에는 모두 다른 까닭이 이미 있었다.

### 사례별 변화 (앱 사이 사례)

| 사례 | 0단계 판정 | 1단계 뒤 | 바뀐 것 |
|---|---|---|---|
| R2 | 일부 찾음 | 찾음 | 순서가 갈린다. 아래 |
| C3 (비슷한 v7.0.1 관계) | 이 대상에 없음 | 이 대상에 없음 | `model:sb_task_init` → `time#17+also1` 이 `always_after`. 6.4.1 확인은 단계 4 |
| C5 (비슷한 v7.0.1 관계) | 이 대상에 없음 | 이 대상에 없음 | 5 행 모두 `may_run_before`. 등급은 그대로 |
| E05 | 연관만 | 일부 찾음 | 단계 5 → 앱의 대기 5 행(resource_dependency). 앞 고리는 없다 |
| C1 | 찾음 | 찾음 | BP 생성 → CF 조회가 `may_run_before`. 등급 그대로 |
| E08 | 일부 찾음 | 일부 찾음 | 코어 앱 기동 → HS 조회 15 행이 `always_after` |
| E02 | 일부 찾음 | 일부 찾음 | 보고 켜짐 → TO_LAB 구독이 `may_run_before` |
| E01, E06, E09 | 못 찾음 | 못 찾음 | 없음(제공자 없는 unknown 행에는 순서 검사가 없다) |
| E07, E04, E13, E16 | 기대대로 없음 | 같음 | 없음 |

**R2** (개발 대상). 제공은 `model:sb_task_init` 이다. 위치는 SB 의 주 task 에서 `CFE_SB_AppInit` 이 도는 곳, `[21, 21]` 이다(대기 `cfe_sb_task.c:93` 앞). 사용 쪽 178 행(상태 `app_id_set`)이 이렇게 갈린다.

- ES 7 행: 초기화의 `CFE_SB_CreatePipe`(`es#49+also1`, `cfe_es_task.c:367`)와 구독 둘(`:377`, `:387`)이 `always_before`. 반복 쪽 4 행(`es#44+also1`, `es#52+also0`, `es#62+also0`, `es#64+also0`)은 `may_run_before`.
- EVS 7 행: 초기화 3 행(`evs#10+also1` `cfe_evs_task.c:289`, `:297`, `:304`)이 `always_before`. 반복 쪽 4 행은 `may_run_before`.
- TBL 4, TIME 14, 앱 146 행: 모두 `always_after`.
- 상태 `evs_registered` 도 같은 수로 갈린다(178 행).
- 등급은 그대로 resource_dependency 다(`unmet_pre_tolerated`).
- 계획은 ES, EVS 의 `CreatePipe` 를 `may_run_before` 로 기대했다. 소스에서는 ES, EVS 의 초기화가 SB 의 행보다 앞에서 끝난다. ES 는 띄운 코어 앱이 RUNNING 이 될 때까지 다음 행을 띄우지 않는다(`cfe_es_start.c:833-846`). 그래서 도구는 초기화 쪽을 `always_before` 로 적는다. 이것이 R2 의 결함이다. 매 부팅마다 전제가 서지 않은 채 불린다.
- C1 의 두 빌드는 코어 표의 순서가 다르다(EVS, SB, ES, TIME, TBL. 도구가 빌드에서 읽은 것, `contexts.json` 의 `configuration.core_order`). 그래서 EVS 만 앞이다. EVS 초기화 3 행이 `always_before`, 반복 쪽 4 행이 `may_run_before` 다. ES 7 행은 `always_after` 다.

**C3, C5** (비슷한 v7.0.1 관계).

- C3: `model:sb_task_init` → `time#17+also1`(`cfe_time_task.c:186`) 2 행이 `always_after` 다. v7.0.1 에서는 TIME 의 행이 SB 뒤라 순서가 선다. C1 의 `time#15+also1` 도 같다. 6.4.1 의 사례는 단계 4 에서 확인한다.
- C5: 시작 스크립트 줄 → `CFE_ES_GetAppID` 5 행(`cs#3`, `fs#1@DS`, `fs#1@FM`, `fs#1@MM`, `sbn#18`)이 모두 `may_run_before` 다. 일이 띄운 task 는 그 일 안에서 시작한다고 본다. ES 는 task 를 만든 뒤에 앱 기록을 끝내기 때문이다(`cfe_es_apps.c:848-869`). 그래서 그 기록과 새 task 의 코드 사이에 순서를 두지 않는다. 등급은 그대로다(`provider_starts_consumer`). 코어 앱의 같은 꼴 10 행도 `may_run_before` 다.

**E05** (개발 대상).

- 전: `es_system_state` 의 association 만 있었다. 대기 4 곳(`cs#17`, `hs#12`, `sbn#23`, `to_lab#7`)이 `unprovided.jsonl` 에 `no_provider` 로 남았다.
- 뒤: `step:5:es_main_start` → 그 넷과 `sbn#35`(`CFE_ES_WaitForSystemState`, `sbn_app.c:1536`)의 resource_dependency 5 행이 생겼다. 모두 `may_run_before` 다. 넷은 `unmet_pre_tolerated`, `sbn#35` 는 `consumer_retries`, `consumer_tests_unmet_code`, `consumer_callers_not_seen` 이다. 그 다섯은 unprovided 에서 빠졌다.
- 없는 것: "단계 5 는 모든 앱의 RUNNING 을 전제한다"는 앞 고리다. 단계 5 는 제공 쪽으로만 나온다. 2단계에서 함께 다룬다(아래 "lead 가 정한 것" 2).
- C1 의 앱은 이 대기를 부르지 않는다. C1 에서 새 단계 관계는 단계 3 → 코어 앱 대기 4 행뿐이다.

**그 밖**: C1 의 BP 생성 → CF 조회 2 행(`bp#16/kN` → `cf#5/kN`)은 두 빌드 모두 `may_run_before` 다. 두 앱 모두 시작 스크립트로 뜨고, ES 는 task 를 만들고 바로 다음 줄로 간다. 수정 전 빌드는 required_candidate 그대로다. E08 의 `core:CFE_*:es_core_start` → `hs#1/kN`, `hs#3/kN` 10 행과 코어 앱 대기 `+also0` → `hs#3/kN` 5 행이 `always_after` 다. 모두 꺼짐 그대로다. E02 의 `model:sb_cmd_enable_sub_reporting` → `to_lab#18+also2` 는 `may_run_before` 다. 명령은 SB task 가 돈 뒤 언제든 올 수 있다. E11 의 비슷한 관계(`time#14` → `time#32`)는 same_actor 이고 `may_run_before` 다(대상 밖).

## 규칙과 근거

규칙은 모델(`model/cfs-v7.0.1/es.yaml`, `sb.yaml`, `tbl.yaml`)에 근거 줄과 함께 적었다. `check_model.py` 와 `resdep model check` 가 새 필드를 검사한다. 앱 이름과 앱 사이 순서는 모델에도 도구 코드에도 없다. 자세한 설명은 `docs/design.md` 3.13 절이다.

모델에 적은 규칙(v7.0.1):

- 기동 문맥의 차례(`es_main_start.sequence`): 코어 표의 행마다 `es_core_start`, 단계 3, 시작 스크립트 줄마다 항목, 단계 4, 단계 5. 근거 `cfe_es_start.c:183-234`, `cfe_es_apps.c:222-326`.
- 코어 앱(`es_core_start.start_order`): 모든 EarlyInit 이 표 순서로 먼저 돈다(`cfe_es_start.c:751-773`). 주 task 를 띄운 뒤 그 앱이 RUNNING 이 될 때까지 다음 행을 띄우지 않는다. 안 되면 시스템을 멈춘다(`cfe_es_start.c:775-847`, `860-918`).
- 시작 스크립트의 앱(`es_startup_entry`): task 를 만들고 바로 다음 줄로 간다(`cfe_es_apps.c:313`, `427`, `876-902`).
- 라이브러리(`es_startup_lib_entry`): 초기화 함수가 끝나야 다음 줄을 읽는다(`cfe_es_apps.c:313`, `1010-1020`).
- 단계 사건(`key: {from_steps: key}`): 단계 3 `cfe_es_start.c:188-194`, 4 `:201-216`, 5 `:218-234`.
- `CFE_ES_WaitForSystemState` 의 `post_if[].if_arg`: 코어 앱은 인자가 3 이상이면, 다른 앱은 5 이면 부른 앱을 RUNNING 으로 올린다(`cfe_es_api.c:545-563`).
- `initial_state.holds_from`: `es_app` 과 `es_system_state` 의 처음 상태는 단계 3 부터 성립한다(`cfe_es_start.c:183-194`).
- `performed_in`: 서비스 task 에서 도는 비 API 동작 13 개에 그 일을 하는 함수를 적었다. 예: `sb_task_init` 은 `CFE_SB_AppInit`(`cfe_sb_task.c:130-160`), `tbl_task_init` 은 `CFE_TBL_TaskInit`(`cfe_tbl_task.c:111-185`).

빌드에서 읽는 것(모델에 값을 적지 않는다):

- 코어 표의 순서. 개발 대상은 매개변수 `core_start_function`(`CFE_ES_CreateObjects`)의 간접 호출(`cfe_es_start.c:762`)이 읽는 상수 표 `CFE_CORE_MODULE_OBJTAB` 를 배열 순서대로 읽는다. 10 행, EarlyInit 7, 주 task 5. C1 은 `core_object_table` 의 행 번호 순서다(주 task 5 행).
- C1 의 함수 호출 행. 새 선택 필드 `core_object_table.function_call_types`(`[4]`, 근거 `cfe_es_start.h:52`, `cfe_es_start.c:718`, `831-839`)가 있으면 그 칸을 부르는 간접 호출(`cfe_es_start.c:839`)을 읽은 호출로 본다. 그 호출의 대상은 EarlyInit 7 개다.
- 시작 스크립트의 줄(개발 대상 17, C1 7).
- PSP 의 시작 함수와 그것을 부르는 BSP 의 `main`(`platform_start_functions` 3).
- task 진입 함수(`task_entry_functions`: `CFE_ES_TaskEntryPoint` `cfe_es_apps.c:573-601,613-641,664-666`, `OS_TaskEntryPoint` `osapi-task.c:78-90,124-134,195-197`) 안의 간접 호출. 그 호출은 task 기록의 진입 함수를 부른다.

위치를 정하는 규칙(요약):

- 일 i 의 시각은 2i+1 이다. 일이 띄운 task 는 그 일 안에서 시작한다.
- 코어 앱의 주 task 는 RUNNING 을 만드는 첫 호출(대기)에서 앞뒤로 나눈다. 앞은 `[2c+1, 2c+1]`, 뒤는 끝이 없다. 개발 대상과 C1 모두 다섯 task 를 나눴고 놓친 것은 0 이다.
- 끝없이 넓히는 규칙 셋: 행위자 없는 코드가 부르는 코드, 그래프가 따라가지 않는 모듈로 가는 직접 호출로 다른 task 가 부르는 코드, 따라가지 않는 간접 호출이 닿을 수 있는 코드. 모두 보수적인 쪽이다.
- 가정 여덟은 `contexts.json` 의 `start_order.assumed` 와 `docs/design.md` 3.13 절에 있다. 첫째는 "RUNNING 을 만드는 호출보다 소스에서 앞의 호출은 앞에 돈다(그 호출에 조건과 루프가 없을 때)"이다. facts 에 제어 흐름 순서가 없어서다.

## 달라진 것

`../cs-close-20261206/` 과 견준다. 수는 `vs_cs_close.tsv` 에 있다.

**개발 대상**

- 사건 1706 → 1709. 더해진 셋은 단계 사건 `step:3`, `step:4`, `step:5`(까닭: `es_main_start` 의 `key: {from_steps: key}`). 원래 1706 개는 `start_position` 필드만 더해졌다. 위치가 있는 것 1576, 모르는 것 133(모두 "no execution context").
- 관계 1733 → 1742. 더해진 9 행은 모두 resource_dependency, `es_system_state`/`reached` 다. 빠진 것은 없다.
  - 단계 3 → 코어 앱의 CORE_READY 대기 4 행(`evs#6` `cfe_evs_task.c:229`, `sb#4` `cfe_sb_task.c:93`, `tbl#16` `cfe_tbl_task.c:74`, `time#10` `cfe_time_task.c:88`).
  - 단계 5 → 앱의 대기 5 행(E05, 위).
  - 까닭: 대기 API 의 전제 `reached` 는 모델에 있었다. 제공 사건이 없었을 뿐이다.
- 등급별: resource_dependency 826 → 835, association 781, unknown 126, required_candidate 0. 바뀐 등급은 0 이다.
- 새 검사 값(관계 1742 가운데 순서 검사가 있는 835 행): `always_after` 583, `always_before` 16, `may_run_before` 236, `unknown` 0. association 과 unknown 907 행에는 검사가 없다.
  - `always_after` 583 은 코어→앱 541, 코어끼리 36, 층 `other` 6 이다. 모두 `ordered_by_start_up` 이 붙고, 그것만이 까닭인 것은 0 이다.
  - `always_before` 16 은 모두 코어끼리다. R2 의 ES·EVS 초기화 12 행(상태 둘씩)과 같은 초기화의 구독 보고 4 행(`model:sb_cmd_enable_sub_reporting` → `es#50+also2` 등)이다.
  - 앱끼리 resource_dependency 84 행은 모두 `may_run_before` 다. 앱은 모두 시작 스크립트로 뜨고 ES 는 기다리지 않는다.
- `initial_state_satisfies` 참 → 거짓 3 행: 코어 앱이 초기화에서 자기 ID 를 묻는 관계다(`evs#9` `cfe_evs_task.c:273`, `sb#7` `cfe_sb_task.c:138`, `tbl#22` `cfe_tbl_task.c:196`). 단계 3 전에 끝나므로 처음 상태(`holds_from` 단계 3)가 아직 없다. 등급은 그대로다(`provider_starts_consumer`). `checks.initial_state_from` 이 79 행에 붙었다(사용 쪽이 단계 3 뒤 62, 걸침 14, 앞 3). C1 은 빌드마다 14 행이다(걸침 10, 앞 3, 뒤 1).
- same_actor 854 → 855. 더해진 것은 단계 3 → ES 자신의 대기 `es#43`(`cfe_es_task.c:134`)이다(제공 행위자가 CFE_ES). 855 행 모두 `may_run_before` 다. 같은 앱 안의 순서는 보지 않는다.
- unprovided 90 → 84. 빠진 6 행: 앱의 대기 5(위)와 `es#67`(ES 의 `CFE_ES_WaitForStartupSync` 본문, `cfe_es_api.c:618`, 행위자 없음). `es#67` 은 제공자가 생겼으나 행위자가 없어 관계가 되지 않는다. `infer_run.json` 의 `consumers_without_actor_provided` 33 에 든다.
- `unresolved.json` 의 `non_api_ops_skipped` 13 → 12(`es_main_start` 가 사건이 됨). `unresolved.tsv`, `bounds.tsv`, `compare.tsv`(기준선)는 바이트까지 같다.
- 매개변수(`params.json`): `core_start_function`, `task_entry_functions`, `waits_counted_for_start_order: none`, `core_entry_fields.EarlyInit` 이 더해졌다. 모델 파일 `es.yaml`, `sb.yaml`, `tbl.yaml` 의 sha256 이 바뀌었다.
- 대조 실행 `variant_indirect`(`follow_resolved_indirect_calls: true`): 관계 1797 → 1806. 값은 `always_after` 583, `always_before` 16, `may_run_before` 256 이다. 따라가지 않는 간접 호출이 보여 끝이 없어진 사건이 59 개다.
- 시험: 실행 328 → 395, 건너뜀 1(추출기 88, resdep 216 → 283, 기준선 23, facts 형식 1). 새 시험은 모두 `tool/tests/resdep/test_start_order.py` 에 있다.

**C1 의 두 빌드** (같은 차이)

- 사건 714 → 717(단계 사건 셋). 원래 사건은 `start_position` 만 더해졌다. 위치가 있는 것 601, 모르는 것 116.
- 관계 465 → 469. 더해진 4 행은 단계 3 → 코어 앱 대기(`evs#4`, `sb#4`, `tbl#15`, `time#8`)다.
- 등급: 수정 전 resource_dependency 267 → 271, required_candidate 2, association 118, unknown 78. 수정 뒤 269 → 273. 바뀐 등급은 0 이다.
- 값: `always_after` 175, `always_before` 8, `may_run_before` 90, `unknown` 0. `ordered_by_start_up` 175, 그것만이 까닭인 것 0.
- `initial_state_satisfies` 참 → 거짓 3 행(개발 대상과 같은 꼴). same_actor 209 → 210(단계 3 → ES 자신의 대기 `es#41`). unprovided 61 → 60(`es#67`, 같은 까닭).
- `crossbuild`(수정 전 vs 뒤): 관계 469 가운데 다른 것은 BP 생성 → CF 조회 2 행뿐이다. 앞 기록과 같다.

## 대조 실험

수는 `controls.tsv` 에 있다.

**V_CORE_ORDER** (`targets/cfs-v7.0.1-native_std-cpu1/variants.yaml`). 빌드가 만든 `cfe_static_module_list.c` 에서 CFE_EVS 와 CFE_SB 의 행을 바꾼다.

| | 소스에서 본 기대 | 관찰 |
|---|---|---|
| 표 순서 | 도구가 바뀐 순서를 읽는다(SB 행 2, EVS 행 4) | 맞다. `contexts.json` 의 일 목록에서 SB 의 주 task 가 EVS 보다 앞이다 |
| EVS 의 SB 관계 | EVS 초기화가 SB 의 ID 설정 뒤에 돈다(`cfe_sb_task.c:77`, `138`, 대기 `:93` 앞) | 12 행이 바뀐다. EVS 초기화의 `app_id_set`·`evs_registered` 6 행이 `always_before` → `always_after`. EVS 반복 쪽 4 행(`evs#7+also1`, `evs#13+also0`)이 `may_run_before` → `always_after`. EVS 초기화의 구독 보고 2 행이 `always_before` → `may_run_before`. 새 `always_after` 10 행에 `ordered_by_start_up` |
| ES 의 SB 관계 | ES 초기화는 여전히 SB 보다 먼저 | `always_before` 그대로 |
| 순서에 달리지 않는 것 | 그대로 | 관계의 집합, 키, 등급, same_actor 의 값, unprovided 가 같다. `resdep crossbuild` 로도 관계 12 개만 다르다. facts 는 `core-cpu1.json` 하나만 다르다. 사건은 위치만 71 개 다르다 |

- `EVS_GenerateEventTelemetry` 의 4 행(`evs#19+also0`, `evs#21+also0`)은 `may_run_before` 그대로다. 그 코드는 다른 모듈이 부르는 EVS API 구현에서도 닿아 끝이 없다. 보수적인 쪽이다.
- 판별했다. 순서에 달린 값만 순서를 따라 바뀌었다.

**C1 에서 `function_call_types` 를 뺀 실행** (수정 전 빌드). `cfe_es_start.c:839` 의 대상에 이름이 있는 코어 task 진입 함수 다섯을 빼지 못한다. 관계 181 행의 값이 바뀐다(`always_after` → `may_run_before` 173, `always_before` → `may_run_before` 8). 등급은 바뀌지 않는다. 그래서 C1 의 순서 결과는 이 매개변수가 적은 갈림(`cfe_es_start.c:718`, `831-839`)에 기댄다.

**시간 제한 대기를 순서로 셀 때**(`waits_counted_for_start_order`, 기본값 `none`). 이번 도구로 다시 쟀다.

- `core`: 개발 대상에서 관계 17 행의 값이 바뀐다(`may_run_before` → `always_after` 12, → `always_before` 5). C1 의 두 빌드는 11 행씩이다(`always_before` 7, `always_after` 4). 등급은 바뀌지 않는다.
- `all`: `core` 와 같은 수다(개발 대상에서 센 대기만 5 → 6).
- 이것은 "대기는 상태에 닿아서 끝난다"는 시간 가정 위의 수다. 순서의 사실이 아니다. 기본값 `none` 으로 둔다(아래 "lead 가 정한 것" 1).

## 실제 코드에서 쓰인 수

개발 대상 / C1 수정 전 / C1 수정 뒤. 출처는 `counts.json` 의 `start_order`(Pass 4 는 `run.json`, Pass 5 는 `infer_run.json`).

| 규칙 | 수 |
|---|---|
| 읽은 코어 행(EarlyInit 있는 행, 주 task 있는 행) | 10(7, 5) / 5(0, 5) / 5(0, 5) |
| 시작 스크립트의 줄 | 17 / 7 / 7 |
| 일의 수 | 33 / 16 / 16 |
| 단계 사건 | 3 / 3 / 3 |
| RUNNING 호출로 나눈 코어 task(놓친 것) | 5(0) / 5(0) / 5(0) |
| 나누는 호출에서 양쪽에 놓인 사건 | 5 / 5 / 5 |
| 위치가 있는 사건(모르는 사건) | 1576(133) / 601(116) / 601(116) |
| task 가 닿지 않은 앱 코드 | 19 / 10 / 10 |
| `performed_in` 으로 놓은 사건 | 4 / 4 / 4 |
| 행위자 없는 코드도 닿아 넓힌 사건 | 52 / 77 / 77 |
| 다른 task 가 따라가지 않는 직접 호출로도 불러 넓힌 사건 | 21 / 18 / 18 |
| 따라가지 않는 간접 호출이 닿을 수 있어 넓힌 사건 | 33 / 50 / 50 |
| 가장 이른 따라가지 않는 간접 호출의 때 | 1 / 1 / 1 |
| 플랫폼의 시작 코드 | 3 / 3 / 3 |
| 대상을 빌드에서 읽은 간접 호출 | 3 / 3 / 3 |
| 시작을 읽어 뺀 진입 함수(main, startup, child, callback) | 5, 8, 12, 19 / 5, 5, 6, 3 / 5, 5, 6, 3 |
| 그중 읽은 호출의 대상에 이름만 있는 것 | 0 / 5 / 5 |
| 시작 자리의 대상 읽기가 있는 뺀 진입 함수 | 1 / 6 / 6 |
| `task_entry_functions` 안의 간접 호출 | 2 / 2 / 2 |
| 행위자 없는 코드도 만드는 자식 task 의 사건 | 2 / 2 / 2 |
| 따라가지 않는 간접 호출로도 만들어지는 자식 task 의 사건 | 2 / 2 / 2 |
| 관계 값 `always_after` / `always_before` / `may_run_before` / `unknown` | 583 / 16 / 236 / 0, 175 / 8 / 90 / 0, 175 / 8 / 90 / 0 |
| `ordered_by_start_up` (그것만이 까닭) | 583(0) / 175(0) / 175(0) |
| `holds_from` 으로 `initial_state_satisfies` 가 거짓이 된 관계 | 3 / 3 / 3 |
| 행위자 없는 사용 쪽인데 제공자가 있는 것 | 33 / 23 / 23 |
| 센 시간 제한 대기(기본값 `none`) | 0 / 0 / 0 |

실제 코드로 확인되지 않음(세 빌드 모두 0 번. 시험 예제로만 시험했다):

- 라이브러리 초기화 코드의 위치. 개발 대상의 라이브러리 초기화 코드에 모델 API 사건이 없고, C1 의 라이브러리는 초기화 함수가 없다.
- 코어 표가 상수가 아님, 매개변수 `None`, 알 수 없는 대기 매개변수 값.
- RUNNING 호출에 조건이 있어 나누지 못함(`split_missed` 0).
- 나누는 호출 앞에서 만든 자식 task·콜백이나 따라가지 않는 직접 호출로 닿는 코드가 RUNNING 을 만들 수 있어 나누지 못함.
- 다른 task 의 따라가지 않는 직접 호출로 만들어지는 자식 task(`created_also_across_modules`).
- 다른 간접 호출의 풀린 대상에 있어 빼지 않은 진입 함수(`entries_named_by_other_indirect_calls`).
- 자식 task 안의 따라가지 않는 간접 호출이 가장 이른 때를 정함. 세 빌드 모두 그 때는 플랫폼의 시작 코드가 주는 첫 일(1)이다.
- EarlyInit 의 일은 개발 대상의 목록에 7 개 들어가나, 그 자리에 놓인 사건은 0 이다.

C1 에서만 쓰인 것: `function_call_types` 로 읽은 호출(빌드마다 1). 개발 대상에는 이 표 꼴이 없다.

## 열린 한계와 정하지 않은 질문

열린 한계:

- 단계 2–4 는 하지 않았다(PI 결정).
- EarlyInit 과 `CFE_ES_Main` 자신의 코드에는 행위자가 없다. 그 코드의 사건은 관계를 만들지 않는다.
- 시각은 빌드 전체에 하나다. 그래서 `variant_indirect` 에서 TBL 의 `CFE_TBL_SendNotificationMsg` 와 하우스키핑 처리기(명령 표에 주소가 있다)의 관계 6 행이 빌드마다 `always_after` → `may_run_before` 가 된다.
- `ordered_by_start_up` 은 그 사이에 상태가 없어질 수 있는지 보지 않는다. 값은 같은 행의 `checks.state_can_be_removed` 에 있다.
- 함수 주소를 호출 인자가 아닌 곳에 저장하는 것은 facts 에 없다(가정).
- 대기가 막는다(`blocks`)는 것은 등급에 쓰지 않는다.
- 검증 셋째 회차까지 남은 빈 곳 넷. 모두 시험 예제에서만 드러나고, 개발 대상과 C1 의 두 빌드에서 바뀌는 값은 없다(검증자가 잰 것). 이 빈 곳에서는 `always_after` 가 너무 이르게 나올 수 있다.
  - 자식 task 를 만드는 호출이 둘 이상이면 첫째만 본다(`order.py` 의 `_created`, `_root_lo`, `_created_before`).
  - RUNNING 을 만드는 호출 앞을 볼 때 따라가지 않는 간접 호출을 보지 않는다(`_find_split`).
  - 주소가 잡힌 코드가 그래프가 따라가지 않는 모듈로 직접 부르는 함수는 가장 이른 때를 첫 일(1)이 아니라 차례의 첫 단계(3)로 본다(`_address_taken_reach`).
  - 그래프가 따라가지 않는 다른 모듈에서 오는 직접 호출은 그 함수의 사건 위치에 넣지 않는다.
- C1 의 `CFE_ES_TaskEntryPoint` 는 C1 소스의 다른 줄(`cfe_es_apps.c:548-566`)에 있다. 같은 방식이다. C1 `target.yaml` 에 근거를 따로 적지 않았다.

lead 가 정한 것(PI 는 핵심이 아닌 선택을 묻지 말라고 했다):

1. **시간 제한이 있는 대기를 순서로 셀까?** 코어 앱은 RUNNING 을 만든 뒤 CORE_READY 를 30 초까지 기다리고 결과를 보지 않는다. 앱의 대기도 시간이 지나면 끝난다.
   - (a) 모든 대기를 센다. (b) 코어 앱의 대기만 센다. (c) 세지 않는다.
   - 지금은 (c) 다. (a), (b) 로 바꾸면 위 "대조 실험"의 수만큼 값이 바뀐다. 등급은 바뀌지 않는다.
   - (c) 로 둔다. 대기가 끝나는 것은 순서가 아니라 시간에 달려 있다.
2. **E05 의 앞 고리: 단계 5 가 모든 앱의 RUNNING 을 전제한다고 모델에 적을까?** 그러면 "다른 앱의 RUNNING → 단계 5 → 앱의 대기" 사슬이 이어진다.
   - (a) 적는다. (b) 적지 않는다.
   - (a) 가 맞다고 본다. 근거는 `cfe_es_start.c:218-234` 다. 시간이 지나면 넘어가므로 그 전제는 견디는 쪽(`tolerated`)이다.
   - 지금은 (b) 로 두고 2단계에서 함께 다룬다. 단계 5 의 제공자는 ES 하나다.

## 다시 만드는 법

`$RESDEP_WORK` 는 저장소 밖의 작업 디렉터리다. 그 아래 `targets/` 에 세 대상의 bitcode 디렉터리가 있어야 한다. 저장소의 `research/cfs_resdep` 에서:

```sh
export PYTHONDONTWRITEBYTECODE=1
# 개발 대상 (이 기록)
RESDEP_OUT=$RESDEP_WORK/run/final tool/scripts/run_dev.sh --records records/start-order-20261207

# C1 의 두 빌드
for c in pre post; do
    RESDEP_TARGET=$RESDEP_WORK/targets/c1-bpxfer-$c-1df262a-tx RESDEP_OUT=$RESDEP_WORK/c1/$c \
        tool/scripts/run_dev.sh --records records/start-order-20261207/c1-$c
done
(cd tool && python3 -m resdep crossbuild $RESDEP_WORK/c1/pre/pipeline $RESDEP_WORK/c1/post/pipeline)

# 대조 실험 V_CORE_ORDER
tool/scripts/make_variants.py --target-yaml targets/cfs-v7.0.1-native_std-cpu1/target.yaml \
    --base $RESDEP_WORK/targets/cfs-v7.0.1-native_std-cpu1 --out $RESDEP_WORK/variants \
    --only V_CORE_ORDER --sha256-list $RESDEP_WORK/variants.sha256 \
    --check targets/cfs-v7.0.1-native_std-cpu1/variants.sha256
RESDEP_TARGET=$RESDEP_WORK/variants/V_CORE_ORDER RESDEP_OUT=$RESDEP_WORK/ctrl tool/scripts/run_dev.sh --no-tests
(cd tool && python3 -m resdep crossbuild $RESDEP_WORK/run/final/pipeline $RESDEP_WORK/ctrl/pipeline)
```

대기 모드와 `function_call_types` 를 뺀 실행은 위 실행의 facts 로 `resdep resolve` 와 `infer` 만 다시 돈다. 대상 `target.yaml` 의 `analysis_params` 를 `--param` 으로 넘기고, `--param waits_counted_for_start_order=core`(또는 `all`)를 더하거나 `core_object_table` 에서 `function_call_types` 를 뺀다. `run_dev.sh` 의 resolve·infer 단계와 같다.
