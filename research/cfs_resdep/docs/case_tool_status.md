# 사례별 도구 출력 현황

2026-12-07. `docs/model_extension_plan.md` 단계 0 의 기록이다.
지금 도구(HEAD `f087bda`)가 앱 사이 레이스 사례마다 무엇을 내는지 출력 파일과 하나씩 대조했다.
손으로 적용한 판정은 `docs/case_applicability.md` 에 있다. 기대한 원인 관계는 거기서 옮겼다.
이 단계에서는 도구와 모델을 고치지 않았다.
단계 1(기동 순서) 뒤의 출력과 다시 대조한 것은 "1단계 뒤" 절에, 단계 2 뒤의 것은 맨 끝의 "2단계 뒤" 절에 있다. 그 위의 절은 단계 0 의 기록 그대로다.

## 대조한 출력

| 대상 | 사건 | 관계 | same_actor | unprovided |
|---|---|---|---|---|
| 개발 대상 `cfs-v7.0.1-native_std-cpu1` | 1706 | 1733 (resource_dependency 826, association 781, unknown 126) | 854 | 90 |
| C1 수정 전 `c1-bpxfer-pre-1df262a-tx` | 714 | 465 | 209 | 61 |
| C1 수정 뒤 `c1-bpxfer-post-1df262a-tx` | 714 | 465 | 209 | 61 |

- 파일: `pipeline/` 의 `events.jsonl`, `relations.jsonl`, `same_actor.jsonl`, `unprovided.jsonl`, `unresolved.json`.
- 네 jsonl 파일의 sha256 은 `records/cs-close-20261206/` 의 `sha256.tsv` 와 같다(맨 아래 표). 세 대상을 다시 돌려 바이트까지 같은 것을 확인했다.
- 사건 id, 파일, 줄 번호는 이 출력의 것이다. 개발 대상은 cFS 번들 v7.0.1, C1 은 그 빌드의 소스 기준이다.
- cFE 6.4.1 의 코드(C3, C5, E11)는 이번에 보지 않았다. 단계 4 를 독립 확인으로 남기기 위해서다(계획 4 절 4).

## 판정의 말

| 판정 | 뜻 |
|---|---|
| 찾음 | 기대한 원인 관계가 `relations.jsonl` 에 있다 |
| 일부 찾음 | 원인 관계의 일부만 있다. 빠진 것을 적는다 |
| 연관만 | association 만 있다 |
| 못 찾음 | 없다. 까닭의 갈래를 적는다 |
| 기대대로 없음 | 손 적용에서도 의존성이 없다고 한 사례다. 도구도 내지 않는다 |
| 이 대상에 없음 | 사례의 코드가 이 대상의 버전에 없다. 비슷한 v7.0.1 관계를 따로 적는다 |

까닭의 갈래:

- (가) 모델에 그 상태나 API 가 없다.
- (나) 모델에 적혀 있으나 도구가 사건으로 만들지 않는다. 비 API 동작 13 개가 `unresolved.json` 의 `non_api_ops_skipped` 에 "key is not machine-readable" 로 남는다(`es_app_control`, `es_app_cleanup`, `es_main_start` 등).
- (다) 키를 모른다(`why_unknown`).
- (라) 사건에 행위자가 없다(`context_reason`).
- (마) 같은 행위자로 묶여 `same_actor.jsonl` 로 간다.
- (바) 순서를 가리지 못한다. 기동 순서는 모델의 글(`notes`)에만 있다.
- (사) 이 대상에 그 코드가 없다.
- (아) 메시지 키가 ID 까지라 명령 코드를 가리지 못한다.

## 요약

| 사례 | 기대한 원인 관계 | 판정 | 까닭 |
|---|---|---|---|
| C1 | BP `OS_CountSemCreate` → CF `OS_CountSemGetIdByName`. `osal_countsem`/`created`, 키 `BP0_tsem`, `BP1_tsem` | 찾음. 수정 뒤 빌드의 등급은 손 적용 기대와 다르다 | |
| R2 | SB `sb_task_init` → ES, EVS 의 `CFE_SB_CreatePipe`. `sb_service`/`app_id_set` | 일부 찾음 | (바) |
| C3 | SB·EVS 의 ID 설정 → TIME 의 `CFE_SB_CreatePipe` 안 이벤트 | 이 대상에 없음. v7.0.1 의 비슷한 관계는 SB 쪽만 나온다 | (사). EVS 쪽은 (가) |
| C5 | ES 의 앱 생성 → 새 앱 task 의 `CFE_ES_GetAppID` | 이 대상에 없음. v7.0.1 의 비슷한 관계 5 행이 나온다 | (사) |
| E01 | 대상 앱 등록 → CS 의 이름 조회. 재적재가 CS 가 쥔 값을 낡게 함 | 못 찾음 | (다). 수명은 (나), 세대는 (가) |
| E11 | TIME 초기화 → 1 Hz 처리기가 쓰는 세마포어 | 이 대상에 없음. v7.0.1 의 비슷한 관계는 same_actor 에만 있다 | (사), (마) |
| E08 | HS 의 제어 요청 → ES 의 스캔. 이름은 `CFE_ES_GetAppIDByName` 으로 찾음 | 일부 찾음(조회만, 이 구성에서 꺼짐) | 요청 → 스캔은 (나) |
| E02 | SBN 명령 → 보고 켜짐 → TO_LAB 의 구독 안 보고 송신 → SBN 수신 | 일부 찾음 | (아), (라) |
| E05 | 다른 앱들의 상태 → 앱의 `CFE_ES_WaitForStartupSync` | 연관만 | (나) |
| E06 | 앱의 `CFE_TIME_RegisterSynchCallback` → TIME 의 통지 | 못 찾음 | (사), (가) |
| E09 | SAMPLE_APP `CFE_TBL_Register` → CS `CFE_TBL_Share` | 못 찾음 | (다) |
| E07 | 같은 메시지 ID 를 구독한 앱들 | 기대대로 없음 | |
| E04, E13, E16 | 전제·결과 관계가 아님 | 기대대로 없음 | |

순서 문제 6 건(C1, C3, C5, R2, E01, E11): 찾음 1(C1), 일부 찾음 1(R2), 이 대상에 없음 3(C3, C5, E11), 못 찾음 1(E01).
원인이 다른 종류인 5 건(E02, E05, E06, E08, E09): 일부 찾음 2(E02, E08), 연관만 1(E05), 못 찾음 2(E06, E09).

## 사례별

### C1 (C1 두 빌드)

- 기대: BP 의 `OS_CountSemCreate`(`bp_flow.c:132`) → CF 의 `OS_CountSemGetIdByName`(`cf_cfdp.c:993`). 수정 전은 필수 순서 후보, 수정 뒤는 재시도 창이 붙은 필수 순서 후보.
- 사건(두 빌드에서 id 가 같다):

| id | API | 위치 | task | 키 |
|---|---|---|---|---|
| `bp#16/k0`, `bp#16/k1` | `OS_CountSemCreate` | `app_path/bp/fsw/src/bp_flow.c:132` | `BP:main` | `BP0_tsem`, `BP1_tsem`. `may`, 행 하나씩(`initializer of BP_Throttles[0]`, `[1]`) |
| `cf#5/k0`, `cf#5/k1` | `OS_CountSemGetIdByName` | `app_path/cf/fsw/src/cf_cfdp.c:993`(수정 뒤 `:1003`) | `CF:main` | 같은 둘. 행 하나씩(`default table image CF.config_table[0]`, `[1]`). activity `on` |

- 관계(키마다 한 행, k0 → k0, k1 → k1):

| 빌드 | 관계 | level | state | match | not_required_because | activity |
|---|---|---|---|---|---|---|
| 수정 전 | `bp#16/k0` → `cf#5/k0`, `bp#16/k1` → `cf#5/k1` | required_candidate | created | may | 없음 | on |
| 수정 뒤 | 같은 둘 | resource_dependency | created | may | `consumer_retries`, `consumer_tests_unmet_code` | on |

- 수정 뒤의 checks: `consumer_on_failure: retries`, `consumer_tests_unmet_codes: [OS_ERR_NAME_NOT_FOUND]`, 키를 첨자로 쓰지 않는 루프 하나(한도 25, `cf_cfdp.c:1001`).
- 같은 쌍의 다른 행(두 빌드 같다): `bp#16` → `cf#22`(`OS_CountSemTimedWait`, `cf_cfdp_sbintf.c:93`) created·given, `bp#32`(`OS_CountSemGive`, `bp_flow.c:184`) → `cf#22` given. 셋 다 resource_dependency, `consumer_called_again`. BP 자신의 조회 `bp#15`(`bp_flow.c:126`) → `cf#5` 와 `bp#32` → `cf#5` 는 association.
- 판정: 찾음. 수정 전은 기대와 같다. 수정 뒤는 관계가 같고 등급이 다르다. 도구는 재시도 루프를 읽으면 필수 순서 후보에서 내린다. 재시도가 25 번으로 끝난다는 "재시도 창"의 등급은 도구에 없다.

### R2 (개발 대상)

- 기대: SB 가 자기 앱 ID 를 정함(`cfe_sb_task.c:138`) → ES, EVS task 의 `CFE_SB_CreatePipe`(`cfe_es_task.c:367`, `cfe_evs_task.c:289`) 안에서 보내는 이벤트. 실패를 견디므로 필수 순서가 아니다. ES, EVS 가 SB 보다 먼저 떠서 전제는 부팅마다 충족되지 않는다.
- 사건: `model:sb_task_init`(비 API 동작, 행위자 CFE_SB, task `CFE_SB:main`, 위치 없음. 모델 근거 `cfe_sb_task.c:137-138`). `es#49+also1`(`CFE_SB_CreatePipe`, `cfe_es_task.c:367`, `CFE_ES:main`). `evs#10+also1`(`cfe_evs_task.c:289`, `CFE_EVS:main`).
- 관계: `model:sb_task_init` → `es#49+also1`, → `evs#10+also1`. 상태 `app_id_set`, `evs_registered` 마다 한 행, 모두 4 행. 키 `CFE_SB`, match must, level resource_dependency, layer core-core. not_required_because `unmet_pre_tolerated`, `consumer_callers_not_seen`. `provider_starts_consumer`, `provider_runs_before_consumer` 는 false. activity ungated.
- 판정: 일부 찾음. 관계와 "실패를 견딤"은 기대와 같다. 빠진 것은 "ES, EVS 만 SB 보다 먼저 돌 수 있다"는 것이다(바). 같은 꼴, 같은 checks 의 관계가 TIME(`time#17+also1`, `cfe_time_task.c:186`), TBL(`tbl#19+also1`, `cfe_tbl_task.c:135`)과 앱에도 나온다. `app_id_set` 관계 178 행(사용 쪽 코어 32: ES 7, EVS 7, TBL 4, TIME 14. 앱 146)이 순서로 갈리지 않는다.
- C1 두 빌드에도 같은 꼴이 있다(`es#47+also1` `cfe_es_task.c:330`, `evs#8+also1` `cfe_evs_task.c:281`, `time#15+also1` `cfe_time_task.c:172`).

### C3 (cFE 6.4.1 사례)

- 기대: SB 와 EVS 가 자기 ID 를 정하는 초기화 → TIME 주 task 의 `CFE_SB_CreatePipe`(6.4.1 `cfe_time_task.c:308`) 안에서 보내는 이벤트. 키는 서비스 안의 필드.
- v7.0.1 의 비슷한 관계: `model:sb_task_init` → `time#17+also1`(`CFE_SB_CreatePipe`, `cfe_time_task.c:186`, `CFE_TIME:main`). 상태 `app_id_set`, `evs_registered`. resource_dependency, not_required_because `unmet_pre_tolerated`, `consumer_callers_not_seen`. activity ungated.
- EVS 가 자기 ID 를 정했다는 상태는 모델에 없다. `evs.yaml` 에는 찍기 함수만 있다(가).
- 판정: 이 대상에 없음(사). 비슷한 관계는 SB 쪽만 나온다. 사례는 6.4.1 빌드로 확인해야 한다(단계 4).

### C5 (cFE 6.4.1 사례)

- 기대: ES 의 앱 생성(6.4.1 `cfe_es_apps.c:649`) → 새 앱 task 의 `CFE_ES_GetAppID`(`cfe_es_api.c:861`). 결함의 창은 ES 안의 원자성이라 보이지 않는다.
- v7.0.1 의 비슷한 관계: 시작 스크립트 항목 → `CFE_ES_GetAppID` 5 행. 모두 `es_app`/`registered`, must, resource_dependency, layer core-app, activity ungated.

| 제공 | 사용 | 위치 | task | not_required_because |
|---|---|---|---|---|
| `startup:16:es_startup_entry`(CS) | `cs#3` | `apps/cs/fsw/src/cs_table_processing.c:626` | 없음("reached only through indirect calls") | `provider_starts_consumer`, `consumer_callers_not_seen` |
| `startup:9:es_startup_entry`(DS) | `fs#1@DS` | `cfe/modules/fs/fsw/src/cfe_fs_api.c:217`(`CFE_FS_WriteHeader` 안) | `DS:main` | 같음 |
| `startup:10:es_startup_entry`(FM) | `fs#1@FM` | 같은 줄 | `FM:child:FM_ChildTask` | 같음 |
| `startup:13:es_startup_entry`(MM) | `fs#1@MM` | 같은 줄 | `MM:main` | 같음 |
| `startup:17:es_startup_entry`(SBN) | `sbn#18` | `apps/sbn/fsw/src/sbn_app.c:1590` | `SBN:main` | `provider_starts_consumer` |

- 코어 앱에 대한 같은 꼴: `core:CFE_*:es_core_start` → 코어 서비스 안의 `CFE_ES_GetAppID` 10 행.
- 판정: 이 대상에 없음(사). 비슷한 관계는 나오고, 도구는 "제공 쪽이 사용 쪽 task 를 시작한다"로 필수 순서가 아니라고 한다. 6.4.1 의 창(기록이 다 차기 전에 task 가 돈다)은 이 판정에 들어가지 않는다. `case_applicability.md` 가 예상한 그대로다.

### E01 (개발 대상)

- 기대: 대상 앱·라이브러리의 등록 → CS 의 `CFE_ES_GetAppIDByName`, `CFE_ES_GetLibIDByName`, `CFE_ES_GetModuleInfo`(`cs_compute.c:307`, `:311`, `:317`). 수명: ES 의 재시작·재적재. 이 구성에서는 풀린 앱 이름이 없어야 한다.
- 사건: `cs#46`(`:307`, `es_app`), `cs#47`(`:311`, `es_lib`), `cs#48`, `cs#48+also0`(`:317`, `es_app`, `es_lib`). task `CS:child:CS_RecomputeAppChildTask`, `CS:main`. 키는 모두 unknown. `why_unknown` 은 "run-time value: table of cs#5: buffer written by (indirect)" 로 시작하고 "unsupported pattern: no default table image named CS.ResAppTbl" 를 담는다.
- 관계: 제공 없음 → `cs#46`, `cs#47`, `cs#48`, `cs#48+also0`. 4 행, level unknown, state registered.
- 수명: 모델에는 `es_app_control`(삭제·재시작·재적재, `removes: [running, registered]`)이 있다. 도구는 이것을 사건으로 만들지 않는다(나). 새 ID(세대)는 모델의 `handle.scope` 글에만 있다(가).
- 판정: 못 찾음(다). "풀린 이름이 없다"는 겉으로 기대와 맞다. 그러나 까닭은 "빈 이미지"가 아니라 "키를 모름"이다.

### E11 (cFE 6.4.1 사례)

- 기대: TIME 과 ES 의 초기화가 전역에 둔 값(세마포어 ID, 포인터) → 플랫폼 타이머 신호 처리기가 부르는 TIME 의 1 Hz 함수(6.4.1 `cfe_time_tone.c:1168`, `:1271`).
- v7.0.1 의 비슷한 관계(`same_actor.jsonl` 에만):
  - `time#14`(`OS_BinSemCreate` `TIME_ONEHZ_SEM`, `cfe_time_task.c:150`, `CFE_TIME:main`) → `time#32`(`OS_BinSemGive`, `CFE_TIME_Local1HzISR`, `cfe_time_tone.c:1245`, task `CFE_TIME:callback:CFE_TIME_Local1HzTimerCallback`). `osal_binsem`/`created`, must, resource_dependency, not_required_because `consumer_callers_not_seen`, layer same-app.
  - `time#32` → `time#37`(`OS_BinSemTake`, `cfe_time_tone.c:1266`, `CFE_TIME:child:CFE_TIME_Local1HzTask`), `given`.
  - 톤 쪽: `time#13`(`TIME_TONE_SEM`, `cfe_time_task.c:140`) → `time#33`(`OS_BinSemGive`, `CFE_TIME_Tone1HzISR`, `cfe_time_tone.c:1033`). `time#33` 의 task 는 `CFE_TIME:main` 뿐이다. 공개 API `CFE_TIME_ExternalTone`(`cfe_time_api.c:600-605`)에서 오는 경로는 따라가지 않았다(call_paths: "no call site of the function in its module", "the function is called through a pointer").
- 왜 same_actor 인가: 도구는 콜백을 그 콜백을 건 호출의 행위자 것으로 본다(`tool/resdep/contexts.py` 의 `discover`. task 이름 `<행위자>:callback:<함수>`). v7.0.1 에서는 TIME 이 1 Hz 콜백을 직접 건다(`OS_TimerAdd`, `time#25`, `cfe_time_task.c:315`). 세마포어 생성(`:150`)이 같은 함수에서 그보다 앞이다.
- TIME 서비스의 상태(`time.yaml`)는 모델에 없다(가). TIME 이 부르는 OSAL 함수는 모델에 있어서 위 관계가 나온다.
- 판정: 이 대상에 없음(사). 비슷한 관계는 같은 행위자로 묶인다(마). 6.4.1 에서 앱 사이 관계가 되는지는 콜백 소유자 규칙(계획 단계 3 의 PI 결정)과 6.4.1 빌드에 달렸다.

### E08 (개발 대상)

- 기대: 앱의 제어 요청(`CFE_ES_RestartApp` 등) → ES 의 스캔이 처리. 이름은 `CFE_ES_GetAppIDByName` 으로 찾는다(`hs_monitors.c:69`, `:159`). HS 의 감시 테이블은 코어 앱 다섯을 가리키고 동작이 NOACT 라 조회는 꺼짐이어야 한다.
- 사건: `hs#1/k0`..`k4`(`CFE_ES_GetAppIDByName`, `hs_monitors.c:69`, `HS:main`). 키 `CFE_ES`, `CFE_EVS`, `CFE_TIME`, `CFE_TBL`, `CFE_SB`(may, 행 하나씩). activity off(basis `default table image HS.AppMon_Tbl`). 이름이 빈 27 행은 `rows_without_key.jsonl` 에 있다. `hs#3/k0`..`k4`(`CFE_ES_RestartApp`, `:159`)도 off.
- 관계:
  - `core:CFE_<X>:es_core_start` → `hs#1/kN`: `es_app`/`registered`, may, resource_dependency, not_required_because `initial_state_satisfies`, `consumer_called_again`, off. 5 행.
  - 같은 제공 → `hs#3/kN`: not_required_because `initial_state_satisfies`, `consumer_retries`, `consumer_called_again`, off. 코어 앱의 `CFE_ES_WaitForSystemState` +also0 → `hs#3/kN` 은 `running`.
  - `es_core_start` → HS 사건 45 행(HS 사건 9 개 × 코어 앱 5). off 40, on 5(`hs#40`, `CFE_ES_GetTaskIDByName`, `hs_cmds.c:148`, `osal_task`/`created`).
- 빠진 것: 요청 → ES 의 스캔. ES 의 처리는 모델에 `es_app_control` 로 있으나 사건이 되지 않는다(나). 그래서 `hs#3` 에서 ES 로 가는 관계가 없다.
- 판정: 일부 찾음. 조회 관계와 "이 구성에서 꺼짐"은 기대와 같다. 보고된 결함(잠금 없는 기록 수정)은 어느 쪽이든 관계로 설명되지 않는다.

### E02 (개발 대상)

- 기대: SBN 의 보고 메시지 구독(`sbn_app.c:1473`, `:1481`) → TO_LAB 의 구독 호출이 그 안에서 보내는 구독 보고(`to_lab_app.c:477` → `cfe_sb_api.c:1194`). 보고는 SBN 의 명령으로 켜진다(`sbn_subs.c:45`). 필수 순서가 아니다.
- 나오는 것:
  1. 보고 켜짐 → TO_LAB 의 구독: `model:sb_cmd_enable_sub_reporting` → `to_lab#18+also2`(`CFE_SB_SubscribeEx`, `to_lab_app.c:477`, `TO_LAB:main`). `sb_service`/`sub_reporting`, must, resource_dependency, not_required_because `unmet_pre_tolerated`, `consumer_retries`, ungated. 같은 꼴이 구독 호출마다 53 행.
  2. SBN 의 명령 송신 → SB 의 명령 파이프: `sbn#55`(`CFE_SB_TransmitMsg`, `sbn_subs.c:46`, 키 6158 = `CFE_SB_SUB_RPT_CTRL_MID` 0x180E) → `sb#5+also0/k2`(`CFE_SB_ReceiveBuffer`, `cfe_sb_task.c:104`), `published`. SB 의 구독 `sb#13`(`cfe_sb_task.c:206`) → `sbn#55`, `subscribed`. (`sbn_subs.c:45` 는 명령 코드를 넣는 줄이고 송신은 `:46` 이다.)
  3. SBN 의 구독: `sbn#50`(2061 = `CFE_SB_ALLSUBS_TLM_MID`, `sbn_app.c:1473`) → `sb#19`(SB 의 이전 구독 보고 송신, `cfe_sb_task.c:1188`), `subscribed`. `sbn#51`(2062 = `CFE_SB_ONESUB_TLM_MID`, `:1481`)은 DS 와의 association 3 행과 same_actor 1 행뿐이다.
- 빠진 것:
  - SBN 의 명령 → `sb_cmd_enable_sub_reporting`. 키가 메시지 ID 까지라 명령 코드 `CFE_SB_ENABLE_SUB_REPORTING_CC` 를 가리지 못한다. 모델의 `trigger_message` 를 도구가 읽지 않는다(아).
  - 보고 송신 → SBN. 보고 송신 `sb#17`(`CFE_SB_TransmitMsg`, `cfe_sb_task.c:670`, 키 2062)에 행위자가 없다. `context_reason`: "core service code not reached from the service's entries (callers in other modules are not followed)"(라). 그래서 TO_LAB task 의 것으로 잡히지 않고 `sbn#51` 과 이어지지 않는다. 모델의 `messages.sb_subscription_report`(`runs_in: caller task`)는 근거 검사에만 쓰인다.
- 판정: 일부 찾음.

### E05 (개발 대상)

- 기대: 다른 앱들의 상태 전이 → ES → 앱의 `CFE_ES_WaitForStartupSync`. 키 없음. 필수 순서가 아니다.
- 사건: `cs#17`(`cs_app.c:77`), `hs#12`(`hs_app.c:75`), `sbn#23`(`sbn_app.c:1647`), `to_lab#7`(`to_lab_app.c:67`). `es_system_state`, 키 5(OPERATIONAL), op use. 각 `+also0` 은 자기 `es_app` 을 `running` 으로 바꾼다.
- 관계: `es_system_state` association 9 행(대기끼리 6, `CFE_ES_WaitForSystemState` 와 3). `+also0` 과 `es_startup_entry` 의 `es_app` association 4 행. resource_dependency 는 없다.
- unprovided: 4 행. `no_provider`, state `reached`, 키 5, `unmet_pre_tolerated: true`, `consumer_on_failure: ignores`.
- 까닭: 상태를 올리는 ES 의 동작 `es_main_start`(모든 앱 기록이 RUNNING 이면 5)는 모델에 있으나 사건이 되지 않는다(나).
- 판정: 연관만.

### E06 (개발 대상, C1)

- 기대: 앱의 `CFE_TIME_RegisterSynchCallback` → TIME 의 1 Hz 통지. 수명: `Unregister`.
- 출력: 개발 대상과 C1 두 빌드의 어느 앱도 `CFE_TIME_RegisterSynchCallback` 을 부르지 않는다. facts 는 모델 밖 함수의 호출도 적는데(예: `CFE_EVS_SendEvent`), 세 대상 모두 이 이름은 `time` 모듈의 정의에만 나온다. 그 함수 안의 `time#29`(`CFE_ES_GetAppID`, `cfe_time_api.c:625`. C1 `:743`)과 `time#30`(`:664`. C1 `:782`)은 행위자가 없다. 까닭(`context_reason`)은 "core service code not reached from the service's entries (callers in other modules are not followed)" 이다. "no execution context: the key is the calling application, which is not known" 은 키의 `why_unknown` 이다. 관계는 제공 없음 → `time#29`, unknown.
- 판정: 못 찾음. 등록하는 앱이 이 대상에 없다(사). TIME 의 API 도 모델에 없다(가).

### E09 (개발 대상)

- 기대: SAMPLE_APP 의 `CFE_TBL_Register`(`sample_app.c:188`) → CS 의 `CFE_TBL_Share`(`cs_compute.c:222`). 키 `SAMPLE_APP.ExampleTable`. 기본 이미지에서 그 행은 DISABLED.
- 출력: `sample_app#8`(키 `SAMPLE_APP.ExampleTable`, must)은 same_actor 행만 있다. `cs#45`(`CFE_TBL_Share`, `cs_compute.c:222`, task `CS:child:CS_RecomputeTablesChildTask`, `CS:main`)의 키는 unknown 이다. `why_unknown` 에 "unsupported pattern: no default table image named CS.ResTablesTbl" 등. 관계는 제공 없음 → `cs#45`, unknown, state registered.
- 판정: 못 찾음(다). CS 공유 키 검출은 PI 가 닫았다(`records/cs-close-20261206/`).

### E07 (개발 대상)

- 기대: 같은 메시지 ID 를 구독한 앱들의 연관. 이 구성에서는 CF 의 입력 메시지 ID 를 구독하는 다른 앱이 없어 아무것도 나오지 않아야 한다.
- 출력: CF 의 구독 `cf#11/k0`..`k2`(`cf_app.c:243`, 키 6323, 6324, 6325), `cf#23/k0`, `k1`(`cf_cfdp.c:1257`, 6344, 6345). 다른 앱의 구독과 이어진 행이 없다. 이 키의 관계는 SCH_LAB 의 송신과의 것뿐이다(`cf#11/k1` → `sch_lab#4/k8` 등). 구독끼리의 association 은 다른 키에서는 나온다(`CFE_SB_SubscribeEx` 끼리 16 행).
- 판정: 기대대로 없음.

### E04, E13, E16

- E04(여러 송신 task ↔ SB 의 버퍼 풀): 버퍼 풀 자원 유형이 없다. `sb_service` 행은 모두 `model:sb_task_init`, `model:sb_cmd_enable_sub_reporting` 에서 오는 resource_dependency 이고, 송신자끼리의 연관은 없다. 기대대로 없음.
- E13(종료 때의 취소 ↔ SB 잠금을 쥔 송신): 잠금은 모델에 없다. 정리 동작 `es_app_cleanup` 은 사건이 되지 않는다. 기대대로 없음.
- E16(ES 의 task 삭제·모듈 내리기 ↔ 아직 도는 앱 task): `es_app_cleanup` 이 사건이 되지 않고, 모듈의 코드를 실행하는 것은 API 호출이 아니다. 기대대로 없음.

## 같은 앱 안의 사례(대상 밖)

E03, E10, E12, E14, E15 는 같은 행위자 안의 task 사이라 대상 밖이다(`CHARTER.md` 7 절 2). E03 은 지금 도구에서도 같은 행위자다. 기동 문맥의 사건은 CFE_ES 의 task `CFE_ES:startup` 으로 잡힌다.

## 계획 1.1 표와 다른 점

1. C1: "필수 순서 후보"는 수정 전 빌드의 것이다. 수정 뒤 빌드의 같은 관계는 resource_dependency(`consumer_retries`, `consumer_tests_unmet_code`)다. 손 적용 기대("재시도 창이 붙은 후보")와 다르다. 키의 match 는 may 다(두 행의 대안, 행마다 고정).
2. R2: "찾음"보다 "일부 찾음"이 맞다. 전제가 부팅마다 충족되지 않는다는 것이 없다. 계획도 "빠진 것 1"로 적었다.
3. C3, C5: 예로 든 "`es_startup_entry` → `CFE_ES_GetAppID` 5 건"은 수가 맞지만 C5 의 비슷한 관계다. 그 가운데 3 건은 앱이 직접 부른 것이 아니라 `CFE_FS_WriteHeader` 안의 호출이고, 5 건 모두 `provider_starts_consumer` 로 필수가 아니다. C3 의 비슷한 관계는 `model:sb_task_init` → `time#17+also1` 이고 EVS 쪽 상태는 모델에 없다.
4. E11: "TIME 과 콜백 주체가 모델에 없다"는 반만 맞다. TIME 서비스는 없지만 TIME 의 OSAL 호출은 모델에 있다. 콜백 주체 규칙도 도구에 이미 있다(건 쪽의 것). 그래서 v7.0.1 의 비슷한 관계(`time#14` → `time#32`)가 `same_actor.jsonl` 에 나온다.
5. E08: "찾음"은 조회 관계만이다. 기대한 원인 관계의 "요청 → ES 스캔"은 `es_app_control` 이 사건이 되지 않아 없다. "일부 찾음"이 맞다.
6. E06: "TIME 이 모델에 없음" 말고 더 앞선 까닭이 있다. 개발 대상과 C1 에는 등록하는 앱이 없다. TIME 을 모델에 넣어도 이 대상에서는 E06 의 관계가 나오지 않는다.
7. E01: "수명·세대도 모델에 없다"에서 수명은 모델에 있다(`es_app_control`). 도구가 사건으로 만들지 않을 뿐이다. 세대는 모델에 없다.
8. E05: "연관만"은 맞다. 더할 것: 대기 4 곳이 `unprovided.jsonl` 에 `no_provider` 로 남는다. 상태를 올리는 `es_main_start` 가 사건이 되지 않기 때문이다.
9. 1 절 머리의 "ES 의 앱 등록, 실행, 삭제·재시작(`es_app_control`)이 모델에 있다"는 맞다. 다만 도구는 `es_app_control` 을 쓰지 않는다. 같은 까닭으로 빠지는 비 API 동작이 13 개다.
10. 5 절 표의 "원인이 다른 종류인 5 건 중 관계가 나오는 수 1(E08)": E08 과 E02 둘 다 일부만 나온다. 같은 기준이면 다 찾은 것 0, 일부 찾은 것 2 다.

## 다시 만드는 법

`$RESDEP_WORK` 는 저장소 밖의 작업 디렉터리다. 그 아래 `targets/` 에 세 대상의 bitcode 디렉터리가 있어야 한다(`tool/scripts/fetch_target.sh`, `fetch_target_c1.sh`, `build_bitcode.py`).
저장소 뿌리에서:

```sh
export PYTHONDONTWRITEBYTECODE=1 RESDEP_WORK=<작업 디렉터리>
# 개발 대상
RESDEP_OUT=$RESDEP_WORK/run/dev research/cfs_resdep/tool/scripts/run_dev.sh --no-tests
# C1 두 빌드
for b in pre post; do
  RESDEP_TARGET=$RESDEP_WORK/targets/c1-bpxfer-$b-1df262a-tx RESDEP_OUT=$RESDEP_WORK/run/c1-$b \
    research/cfs_resdep/tool/scripts/run_dev.sh --no-tests
done
sha256sum $RESDEP_WORK/run/*/pipeline/{events,relations,same_actor,unprovided}.jsonl
```

이 문서의 행을 찾는 법(예):

```sh
P=$RESDEP_WORK/run/dev/pipeline
grep -F '"id": "es#49+also1"' $P/events.jsonl
grep -F '"consumer": "es#49+also1"' $P/relations.jsonl
grep -F '"consumer": "time#32"' $P/same_actor.jsonl
grep -F '"consumer": "to_lab#7"' $P/unprovided.jsonl
python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["non_api_ops_skipped"])' $P/unresolved.json
```

기대하는 sha256(`records/cs-close-20261206/` 과 같다):

| 대상 | 파일 | sha256 |
|---|---|---|
| dev | events.jsonl | `11baafe27a8fd8fd159380ae1ee25f44b5479c067eb4b2c9fcb10ffdd8400075` |
| dev | relations.jsonl | `d813a6bfbf514cd43aee5da17151dab1a03bad41126257d16bfb0084eeb04aae` |
| dev | same_actor.jsonl | `526b5f3a1c451f2e4047515f0fc712a424ebb6f25581a797e563012d86378990` |
| dev | unprovided.jsonl | `188000a813d3bd623ddd38b100a54bbc9c92341dc122c150f7538a8a09d94078` |
| c1-pre | events.jsonl | `3701d7945fdd74ab4b38d6652d36d428ec94196b9599faa781dc25058c91ef21` |
| c1-pre | relations.jsonl | `15e4e1fc53d87830350257d81a7a768cbd672fe715a5f9b68e22a5ed41cd01da` |
| c1-pre | same_actor.jsonl | `34b54fb62f6bc6f28ea2703255f0c3295739cec0f66ea8f24419b85ee0f77cca` |
| c1-pre | unprovided.jsonl | `7acdb0d87549b96b32a6820882be8ec1c7f693177498b6129d1e4086a869391d` |
| c1-post | events.jsonl | `5ed1c3ed8f0c0440d24dfccf8b9f1c240a1e471ba1feceedeb9d0d4ff1f5c36b` |
| c1-post | relations.jsonl | `e7801930e9ffc1df4ddb01472f64aa73b6557d08a0e0cc0749971d73ff6e6e56` |
| c1-post | same_actor.jsonl | `02f14a01d0802c5c8bf61e814eddc9be2a283ed6e3833724e7541804593b669b` |
| c1-post | unprovided.jsonl | `84b5730590d0c103a202b6717570a913ba952f643eb9e5caf52188821f305c59` |

## 1단계 뒤 (2026-12-07)

단계 1(기동 순서, `docs/design.md` 3.13 절)을 넣은 도구로 세 대상을 다시 돌려 같은 행을 대조했다. 실행 기록은 `records/start-order-20261207/` 이다.

| 대상 | 사건 | 관계 | same_actor | unprovided |
|---|---|---|---|---|
| 개발 대상 | 1709 | 1742 (resource_dependency 835, association 781, unknown 126) | 855 | 84 |
| C1 수정 전 | 717 | 469 (resource_dependency 271, required_candidate 2, association 118, unknown 78) | 210 | 60 |
| C1 수정 뒤 | 717 | 469 (resource_dependency 273, association 118, unknown 78) | 210 | 60 |

- 바뀐 등급은 세 대상 모두 0 이다. 관계는 더해지기만 했다(개발 대상 9, C1 4. 모두 ES 의 기동 단계 사건에서 나온 것).
- 새 값은 `checks.consumer_may_run_before_provider` 다. `always_after`(제공이 먼저 끝남), `always_before`(사용이 먼저 끝남), `may_run_before`, `unknown`. association 과 제공자 없는 unknown 행에는 없다.

| 사례 | 0단계 판정 | 1단계 뒤 판정 | 근거 행 |
|---|---|---|---|
| C1 | 찾음 | 찾음(그대로) | `bp#16/kN` → `cf#5/kN` 두 빌드 모두 `may_run_before`. 등급 그대로(수정 전 required_candidate, 수정 뒤 resource_dependency) |
| R2 | 일부 찾음 | 찾음 | 아래 |
| C3 | 이 대상에 없음 | 이 대상에 없음 | 비슷한 관계 `model:sb_task_init` → `time#17+also1` 2 행이 `always_after`(`ordered_by_start_up`). C1 의 `time#15+also1` 도 같다 |
| C5 | 이 대상에 없음 | 이 대상에 없음 | 비슷한 5 행 모두 `may_run_before`. 일이 띄운 task 는 그 일 안에서 시작한다고 본다(ES 가 앱 기록을 task 를 만든 뒤 끝낸다, `cfe_es_apps.c:848-869`). 등급 그대로(`provider_starts_consumer`) |
| E01 | 못 찾음 | 못 찾음(그대로) | 제공자 없는 unknown 4 행. 순서 검사 없음 |
| E11 | 이 대상에 없음 | 이 대상에 없음 | `time#14` → `time#32` 는 same_actor, `may_run_before`. same_actor 855 행은 모두 `may_run_before` 다(같은 앱 안의 순서는 보지 않는다) |
| E08 | 일부 찾음 | 일부 찾음 | `core:CFE_*:es_core_start` → `hs#1/kN`, `hs#3/kN` 10 행과 코어 앱 대기 `+also0` → `hs#3/kN` 5 행이 `always_after`. 모두 꺼짐 그대로. 요청 → ES 스캔은 여전히 없다(나) |
| E02 | 일부 찾음 | 일부 찾음 | `model:sb_cmd_enable_sub_reporting` → `to_lab#18+also2` 가 `may_run_before`. `sb#13` → `sbn#55` 는 `always_after`, `sbn#55` → `sb#5+also0/k2` 와 `sbn#50` → `sb#19` 는 `may_run_before`. (아), (라)는 그대로 |
| E05 | 연관만 | 일부 찾음 | `step:5:es_main_start` → `cs#17`, `hs#12`, `sbn#23`, `to_lab#7`, `sbn#35` resource_dependency 5 행. 아래 |
| E06 | 못 찾음 | 못 찾음(그대로) | `time#29` 의 unknown 행 그대로 |
| E09 | 못 찾음 | 못 찾음(그대로) | `cs#45` 의 unknown 행 그대로 |
| E07, E04, E13, E16 | 기대대로 없음 | 같음 | 바뀐 행 없음 |

순서 문제 6 건: 찾음 2(C1, R2), 이 대상에 없음 3(C3, C5, E11), 못 찾음 1(E01).
원인이 다른 종류인 5 건: 일부 찾음 3(E02, E05, E08), 못 찾음 2(E06, E09).

### R2 (1단계 뒤)

- 제공 `model:sb_task_init` 의 위치는 `[21, 21]` 이다. 모델의 `performed_in`(`CFE_SB_AppInit`)이 SB 의 주 task 에서 대기(`cfe_sb_task.c:93`) 앞에 놓인다.
- `app_id_set` 관계 178 행이 갈린다. `evs_registered` 178 행도 같다.
  - ES 7 행: 초기화 3 행(`es#49+also1` `cfe_es_task.c:367`, `es#50+also1` `:377`, `es#51+also1` `:387`)이 `always_before`. 반복 쪽 4 행(`es#44+also1`, `es#52+also0`, `es#62+also0`, `es#64+also0`)은 `may_run_before`.
  - EVS 7 행: 초기화 3 행(`evs#10+also1` `cfe_evs_task.c:289`, `evs#11+also1` `:297`, `evs#12+also1` `:304`)이 `always_before`. 반복 쪽 4 행(`evs#7+also1`, `evs#13+also0`, `evs#19+also0`, `evs#21+also0`)은 `may_run_before`.
  - TBL 4, TIME 14, 앱 146 행은 `always_after` 다.
- 등급은 resource_dependency 그대로다(`unmet_pre_tolerated`). 실패를 견디는 것과 "ES, EVS 만 SB 보다 먼저 돈다"가 둘 다 나온다. 0단계에서 빠졌던 (바)가 채워졌다.
- 계획은 ES, EVS 의 `CreatePipe` 를 `may_run_before` 로 기대했다. 도구는 초기화 쪽을 `always_before` 로 적는다. ES 는 띄운 코어 앱이 RUNNING 이 되어야 다음 행을 띄운다(`cfe_es_start.c:833-846`). ES, EVS 의 초기화는 SB 행보다 앞에서 끝난다.
- C1 의 두 빌드는 코어 표의 순서가 EVS, SB, ES, TIME, TBL 이다(도구가 빌드에서 읽음). EVS 초기화 3 행(`evs#8+also1` `cfe_evs_task.c:281` 등)이 `always_before`, 반복 쪽 4 행이 `may_run_before` 다. ES 7 행(`es#47+also1` `cfe_es_task.c:330` 등)은 `always_after` 다.
- 대조 실험 V_CORE_ORDER(EVS 와 SB 의 행을 바꾼 빌드)에서는 EVS 의 12 행이 순서를 따라 바뀌고 ES 는 그대로다(`records/start-order-20261207/README.md`).

### E05 (1단계 뒤)

- ES 의 기동 단계 3, 4, 5 가 사건이 되었다(`step:<키>:es_main_start`). 대기 API 의 전제 `reached` 에 제공자가 생겼다.
- 단계 5 → 앱의 대기 5 행이 resource_dependency, `may_run_before` 다. `cs#17`(`cs_app.c:77`), `hs#12`, `sbn#23`, `to_lab#7` 은 `unmet_pre_tolerated`. `sbn#35`(`CFE_ES_WaitForSystemState`, `sbn_app.c:1536`)는 `consumer_retries`, `consumer_tests_unmet_code`, `consumer_callers_not_seen`.
- 그 다섯은 `unprovided.jsonl` 에서 빠졌다. ES 자신의 `es#67`(`cfe_es_api.c:618`)도 빠졌다. 행위자가 없어 관계는 되지 않는다(`infer_run.json` 의 `consumers_without_actor_provided`).
- 빠진 것: 다른 앱들의 RUNNING → 단계 5. 모델은 단계 5 의 전제를 적지 않았다. lead 가 2단계에서 함께 다루기로 했다(`STATUS.md`).
- 판정은 "일부 찾음"이다. 뒤 고리(단계 → 대기)는 나오고 앞 고리(앱의 상태 → 단계)는 없다.
- C1 의 앱은 이 대기를 부르지 않는다. C1 의 새 단계 관계는 단계 3 → 코어 앱의 대기 4 행이다.

### 1단계 뒤 출력의 sha256

`records/start-order-20261207/` 의 `sha256.tsv`, `c1-pre/sha256.tsv`, `c1-post/sha256.tsv` 와 같다.

| 대상 | 파일 | sha256 |
|---|---|---|
| dev | events.jsonl | `e50ede3a784debbaeade15b03a14a2331ec57757a73a6d085f5df6e306340f3b` |
| dev | relations.jsonl | `b9768bd5042cd33fc967eb2ce1defb88a5462a0b5ccf79d8512da48e0d3761af` |
| dev | same_actor.jsonl | `fa61f6770e563cc33823d380ea6380361ba01c7ecd7e547e3ef5fb94f5b42482` |
| dev | unprovided.jsonl | `3f346a3a28e03bbfd20e3bb10590ac069b7ac06ad27407e9350fb3fd6ac0baeb` |
| c1-pre | events.jsonl | `2a7979d7072acce449e7715a026d6ad8c367f0d4f25ff7d65244991799011d08` |
| c1-pre | relations.jsonl | `cd075525f8c258e2f80bef05c9554fc4455b03775185e413ef388f22e87b08cf` |
| c1-pre | same_actor.jsonl | `0668a6956a8f4d98a728ed6f7f5996ec488f5eefbe0dc0509991f45c72549755` |
| c1-pre | unprovided.jsonl | `dacd29db45929859c407276f0d6d040f2254107b83be758a4c1b0c5b216de03b` |
| c1-post | events.jsonl | `69330ffe8046ac1fcee9f85e135dc6858061dbdbc740e74d14741658be4466d4` |
| c1-post | relations.jsonl | `86d3fdbff663f972e2ee71b4f5f6350af15ab96432d47b99f2b1c764dd15b513` |
| c1-post | same_actor.jsonl | `5e2eb3e07d9f160c55989d569bc5400ab1b3da4ba8f16cd214fc03f34e705e26` |
| c1-post | unprovided.jsonl | `857e4701a1c3184eb9a2ba8925bdeeb90d4ab9fc99906bcf1c63c10738c7965d` |

## 2단계 뒤 (2026-12-07)

단계 2(대신 보내는 메시지, 명령 코드, 단계 5 의 전제. `docs/design.md` 3.14 절)를 넣은 도구로 세 대상을 다시 돌려 같은 행을 대조했다. 견준 것은 1단계 뒤의 출력이다. 검토 뒤 한 번 고친 도구의 출력이다(보고가 켜질 수 없는 때의 송신을 관계에서 뺌). 기록은 `records/side-effects-20261207/` 다.

| 대상 | 사건 | 관계 | same_actor | unprovided |
|---|---|---|---|---|
| 개발 대상 | 1793 | 2129 (resource_dependency 1046, association 957, unknown 126) | 865 | 89 |
| C1 수정 전 | 759 | 504 (resource_dependency 280, required_candidate 2, association 144, unknown 78) | 211 | 87 |
| C1 수정 뒤 | 759 | 504 (resource_dependency 282, association 144, unknown 78) | 211 | 87 |

- 기존 관계의 등급, 키, 순서 값은 세 대상 모두 바뀌지 않았다. 관계는 더해지기만 했다. 바뀐 기존 행은 개발 대상의 2 행이다(키를 모르는 SBN 수신 둘의 후보 제공자 목록 64 → 112. 3.14 절).
- 더한 것(개발 대상 / C1 의 빌드마다):
  - 사건 +84 / +42: 단계 5 의 전제 20 / 10, 대신 보낸 메시지 56 / 24, trigger 8 / 8. 기존 송신 사건 82 / 41 개에 명령 코드가 붙었다.
  - 관계 +387 / +35: 대신 보낸 메시지 279(resource_dependency 186, association 93) / 0, 단계 5 의 전제 102(24, 78) / 32(9, 23), trigger 6(1, 5) / 3(0, 3).
  - same_actor +10 / +1: 대신 보낸 메시지 9 / 0, 단계 5 의 전제 1 / 1.
  - unprovided +7 −2 / +27: trigger 의 제공 없는 행 7 / 8. C1 은 대신 보낸 보고 19 개도 구독자가 없어 제공 없는 행이 된다. 개발 대상의 −2 는 2062 의 수신 둘이 이제 대신 보낸 보고로 제공되는 것이다.
- 켜질 수 없는 상태에 달려 관계에서 뺀 보고 송신: 개발 대상 7(ES, EVS 의 초기화 구독 4 는 기동 순서로, SB 자신의 구독 3 은 task 안의 순서로), C1 5(EVS 2, SB 3). 이것이 없었다면 개발 대상에 관계 42 행(`always_after` 14, `always_before` 14, association 14)이 더 있었다. C1 은 제공 없는 행 5 가 더 있었다.
- 남은 코어의 보고(TBL, TIME 의 초기화 구독. C1 은 ES 도)도 실제로는 보낼 수 없다. 도구가 가르지 못한다(3.14 절의 열린 한계). 개발 대상에서 그 관계 30 행(`always_after` 10, `always_before` 10, association 10)이 남는다.

| 사례 | 1단계 뒤 판정 | 2단계 뒤 판정 | 근거 행 |
|---|---|---|---|
| C1 | 찾음 | 찾음(그대로) | `bp#16/kN` → `cf#5/kN` 두 빌드 모두 그대로 |
| R2 | 찾음 | 찾음(그대로) | `sb_service` 관계는 바뀌지 않았다 |
| C3, C5 | 이 대상에 없음 | 그대로 | 비슷한 관계 그대로 |
| E01 | 못 찾음 | 그대로 | `cs#46`–`cs#48` 의 unknown 행 그대로 |
| E11 | 이 대상에 없음 | 그대로 | same_actor 행 그대로 |
| E08 | 일부 찾음 | 일부 찾음(그대로) | 새 association 40 행(`step:5:es_main_start+pre:CFE_*` 와 HS 의 `hs#1/kN`, `hs#3/kN` 등). 모두 꺼짐. 요청 → ES 스캔은 여전히 없다 |
| E02 | 일부 찾음 | 찾음 | 아래 |
| E05 | 일부 찾음 | 찾음 | 아래 |
| E06, E09 | 못 찾음 | 그대로 | 바뀐 행 없음 |
| E07 | 기대대로 없음 | 그대로 | CF 의 구독 호출도 보고를 보낸다(`cf#11+tx0`). 키는 2062 다. CF 의 입력 ID 의 행은 바뀌지 않았다 |
| E04, E13, E16 | 기대대로 없음 | 그대로 | 바뀐 행 없음 |

순서 문제 6 건: 찾음 2(C1, R2), 이 대상에 없음 3(C3, C5, E11), 못 찾음 1(E01). 그대로다.
원인이 다른 종류인 5 건: 찾음 2(E02, E05), 일부 찾음 1(E08), 못 찾음 2(E06, E09).

### E02 (2단계 뒤)

기대한 사슬의 고리가 모두 관계 행으로 나온다. 모두 resource_dependency 이고 필수 순서 후보가 아니다. 1, 2 는 `unmet_pre_tolerated` 때문이다. 3 은 `unmet_pre_tolerated` 가 거짓이다. 다른 까닭으로 후보가 아니다(`other_providers`, `consumer_tests_unmet_code`, `consumer_called_again`).

1. SBN 의 명령 → 보고 켜기: `sbn#55`(`CFE_SB_TransmitMsg`, `sbn_subs.c:46`, 키 6158, 코드 9 `must`. 코드는 `sbn_subs.c:45` 의 `CFE_MSG_SetFcnCode`) → `model:sb_cmd_enable_sub_reporting+trigger/k2`(키 6158, 코드 9). `published`, `checks.command_code.match: same`, `may_run_before`.
2. 보고 켜짐 → TO_LAB 의 구독: `model:sb_cmd_enable_sub_reporting` → `to_lab#18+also2`(`sb_service`/`sub_reporting`). 1단계와 같다.
3. TO_LAB 의 구독 안에서 보낸 보고 → SBN 의 수신: `to_lab#18+tx0`(`CFE_SB_SubscribeEx`, `to_lab_app.c:477`, task `TO_LAB:main`, 키 2062. ID 는 `cfe_sb_task.c:661` 의 `CFE_MSG_Init` 에서 읽음) → `sbn#57+also0/k1`(`CFE_SB_ReceiveBuffer`, `sbn_subs.c:346`). `published`, 조건 "subscription reporting is enabled", `may_run_before`. SBN 의 구독 `sbn#51`(`sbn_app.c:1481`) → `to_lab#18+tx0` 은 `subscribed`.

- 고리 사이: 1 의 trigger 사건과 2 의 동작 사건은 같은 동작(`sb_cmd_enable_sub_reporting`)의 두 사건이다. 2 의 `to_lab#18+also2` 와 3 의 `to_lab#18+tx0` 은 같은 호출의 두 사건이다. 이 둘은 관계 행이 아니라 이름과 호출 id 로 이어진다.
- 명령 코드가 가른 것: SBN 의 이전 구독 요청 `sbn#56`(코드 11)과 SCH_LAB 의 SB HK 요청(6155, 코드 0)은 보고 켜기·끄기의 trigger 와 관계를 만들지 않는다. 코드가 없었다면 resource_dependency 가 되었을 쌍이다.
- 구독 맞춤의 뒤 절반은 아직 없다. SBN 의 이전 구독 요청 `sbn#56`(6158, 코드 11, `sbn_subs.c:54-55`)을 받은 SB task 는 2061 을 보낸다(`CFE_SB_SendPrevSubsCmd`, `cfe_sb_task.c:1137`, `1188`). 이 명령이 일으키는 동작은 모델에 없다(`sb.yaml` 의 주석, 3.14 절 "하지 않은 것"). 그래서 `sbn#56` 은 어느 행과도 이어지지 않는다. 판정 "찾음"은 사례의 원인인 앞 절반(보고 켜기 → 구독 안의 보고 → 수신)에 대한 것이다.
- 검토 뒤 고침의 영향: 켜질 수 없는 상태에 달린 보고(ES, EVS 의 초기화 구독, SB 자신의 구독)를 관계에서 뺐다. E02 의 고리는 바뀌지 않았다. `to_lab#18+tx0` 은 시작 스크립트의 앱이고 켜기 동작(위치 21 부터, 끝 없음)이 그 앞에서 돌 수 있다(`may_run_before`).
- 같은 꼴의 보고 송신은 개발 대상에서 56 곳이다. 2062 를 구독하거나 받는 DS 와도 이어진다(`ds#23/k11` → `to_lab#18+tx0` 등).
- 0단계의 까닭 (아)(명령 코드), (라)(보고 송신의 행위자 없음)가 채워졌다.

### E05 (2단계 뒤)

- 앞 고리: 앱의 RUNNING → `step:5:es_main_start+pre:<앱>`. 개발 대상 24 행(resource_dependency, `unmet_pre_tolerated`). 시작 스크립트의 앱 15 개의 20 행(RUNNING 을 올리는 호출이 둘 이상인 앱이 있다)은 `may_run_before` 다. ES 는 시간이 지나면 넘어가기 때문이다. 코어 앱 넷(EVS, SB, TBL, TIME)의 4 행은 `always_after`(`ordered_by_start_up`)다. CFE_ES 자신의 것은 same_actor 1 행이다.
  - 예: `to_lab#7+also0`(`CFE_ES_WaitForStartupSync` 가 RUNNING 을 올림, `to_lab_app.c:67`) → `step:5:es_main_start+pre:TO_LAB`. `sbn#23+also0`, `cs#17+also0`, `hs#12+also0` 도 같다. `CFE_ES_RunLoop` 로 RUNNING 이 되는 앱(CI_LAB, DS, FM 등)도 같다.
- 뒤 고리: `step:5:es_main_start` → `cs#17`, `hs#12`, `sbn#23`, `to_lab#7`, `sbn#35`(1단계와 같다).
- 두 고리는 같은 단계의 두 사건으로 이어진다. 그래서 "다른 앱의 RUNNING → 단계 5 → 앱의 대기" 사슬이 나온다.
- C1 의 앱은 이 대기를 부르지 않는다. C1 의 앞 고리 9 행은 앱 다섯의 `CFE_ES_RunLoop` 과 코어 앱 넷의 대기에서 온다.

### 2단계 뒤 출력의 sha256

`run_dev.sh` 로 두 번 돌린 개발 대상의 출력은 바이트까지 같다(시간을 담은 기준선 요약과 비교 파일만 다르다).

| 대상 | 파일 | sha256 |
|---|---|---|
| dev | events.jsonl | `14ef99daae5de6decc15035422918593113b20b4db443ed0c0b4ca813e4480e6` |
| dev | relations.jsonl | `2d22afa7966ed07700481e57b96b6127949c6ffefccc5ea8c9c9f6daec07915a` |
| dev | same_actor.jsonl | `62a8678edde39f07d7e4ec11f99ba2fc0660cd3478615c5f75fbaf1b3522c25e` |
| dev | unprovided.jsonl | `4d977599eaa42c242b515cd72e2e9973d65bbd1cd425cfd97276be38016bd167` |
| c1-pre | events.jsonl | `6350bc677bafca32a939540955cbbda5c088bed9d95c040fa1bac7762c0ce06f` |
| c1-pre | relations.jsonl | `b33caaedbdae6663694c8d36d7006b9e48100168f3f56f55e1c71583353c40b7` |
| c1-pre | same_actor.jsonl | `61442a4c5938151eeaa2f02d05e9d4acae934b2a5bf652380a35f73f6df2fcc6` |
| c1-pre | unprovided.jsonl | `45cb3ea255769da38ae747992bbb3a54762d56cd8e40373f4df5c3ed97c779fc` |
| c1-post | events.jsonl | `77fd8fded17f775b30600a2afe323f9363db0a421f9e6848008b2a83b915b081` |
| c1-post | relations.jsonl | `c9c17bdf04cc97d8658dcefafaf95e9997654ac56e8cc1478e319bb8d6ffe5f4` |
| c1-post | same_actor.jsonl | `f33424abac34f50ee1de94ab57bdefee2659b93f2c2fc499a0f8d6e857d27557` |
| c1-post | unprovided.jsonl | `f310ee41601fae2c3d317709c968082eafea77594f9bc710216427208ace9833` |

## cFE 6.4.1 로 돌린 뒤 (2026-12-10)

도구 규칙은 그대로이고 모델만 6.4.1 의 것이다(`model/cfe-6.4.1`). [기록](../records/old-version-20261210/README.md)

| 사례 | 판정 | 근거 |
|---|---|---|
| C3 | 일부 찾음 | `model:sb_task_init` → `time#8+also1`(`cfe_time_task.c:308`), `sb_service`/`app_id_set`·`evs_registered`, resource_dependency, `may_run_before`. EVS 쪽 상태는 모델에 없다 |
| C5 | 비슷한 꼴만 | 코어 앱의 `es_core_start` → 그 task 의 `CFE_ES_GetAppID` 7 행. 시작 스크립트 앱은 `GetAppID` 를 API 안에서만 불러 그 앱으로 잡히지 않는다 |
| E11 | 못 찾음 | `OS_BinSemGive`(`cfe_time_tone.c:1271`, `TIME_1HZ_SEM`)는 나오나, PSP 의 SIGALRM 처리기(`cfe_psp_start.c:281-282`, `:441`)는 실행 문맥이 아니다 |

