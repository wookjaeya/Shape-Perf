# 대신 보내는 메시지 기록 2026-12-07 (모델 확장 2단계)

`tool/scripts/run_dev.sh --records` 가 쓴 개발 대상의 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/final`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 같은 코드로 한 번 더 돌렸다(`$RESDEP_WORK/run/final2`). 사건, 관계, same_actor, unprovided, `rows_without_key.jsonl`, `contexts.json`, `unresolved.json`, facts 가 바이트까지 같다. 다른 것은 경로와 걸린 시간을 담은 파일뿐이다.

계획은 `docs/model_extension_plan.md` 의 단계 2 다. 규칙은 `docs/design.md` 3.14 절에 있다. 단계 3–4 는 하지 않았다.

이 디렉터리에 더 둔 것:

- `c1-pre/`, `c1-post/`: 보류 대상 C1 의 두 빌드를 이번 도구로 돌린 요약(`counts.json`, `params.json`, `sha256.tsv`, `times.tsv`, `relations_start_order.tsv`). 명령은 같고 `RESDEP_TARGET` 만 다르다. 시험 수는 개발 대상과 같다.
- `vs_start_order.tsv`: 세 빌드를 앞 기록 `../start-order-20261207/` 의 출력과 견준 바뀐 것 모두. 열은 대상, 파일, 바뀜(added, removed, changed), 묶음, 수다. 묶음의 이름은 그 행이 든 새 사건의 종류(`side_transmit`, `step_pre`, `trigger`)와 등급, 순서 값이다. 바뀐 행은 바뀐 필드의 이름이다.

## 목표와 결과

목표는 한 행위자의 자원 동작이 다른 행위자의 동작이 전제하는 상태를 만드는 의존을 더 찾는 것이다. 단계 2 가 더한 것은 셋이다.

1. API 가 호출 안에서 보내는 메시지. 구독 API 는 보고가 켜져 있으면 구독 보고를 보낸다. 도구는 이것을 부른 task 의 송신 사건으로 낸다. 그 ID 를 받거나 구독하는 행위자와 관계가 생긴다.
2. 명령 코드. 송신 사건의 메시지 키에 명령 코드를 붙인다. 명령이 일으키는 서비스 동작(SB 의 보고 켜기·끄기, ES 의 앱 시작)의 사건을 ID 와 코드로 낸다. 두 쪽의 코드가 다르면 관계를 만들지 않는다.
3. 단계 5 의 전제(E05 의 앞 고리). ES 의 기동 단계 5 는 앞서 만든 앱 기록이 모두 RUNNING 이 되기를 기다린다. 기록마다 사건을 낸다.

검토 뒤 한 번 고쳤다(아래 "검토 뒤 고친 것").

### 사례별 변화 (앱 사이 사례)

| 사례 | 1단계 뒤 판정 | 2단계 뒤 | 바뀐 것 |
|---|---|---|---|
| E02 | 일부 찾음 | 찾음 | SBN 명령 → 보고 켜기 → TO_LAB 구독 안의 보고 → SBN 수신. 아래 |
| E05 | 일부 찾음 | 찾음 | 다른 앱의 RUNNING → 단계 5 → 앱의 대기. 아래 |
| E08 | 일부 찾음 | 일부 찾음 | association 40 행이 더해졌다(단계 5 의 전제와 HS). 모두 꺼짐 |
| E07 | 기대대로 없음 | 같음 | CF 의 구독도 보고를 보낸다(`cf#11+tx0`, 키 2062). CF 의 입력 ID 의 행은 그대로 |
| C1, R2, C3, C5, E01, E04, E06, E09, E11, E13, E16 | (그대로) | 같음 | 바뀐 행 없음 |

**E02** (개발 대상). 고리 셋이 모두 resource_dependency 이고 필수 순서 후보가 아니다.

1. `sbn#55`(`sbn_subs.c:46`, 키 6158, 코드 9 `must`. 코드는 `sbn_subs.c:45`) → `model:sb_cmd_enable_sub_reporting+trigger/k2`. `checks.command_code.match: same`, `may_run_before`, `unmet_pre_tolerated`.
2. `model:sb_cmd_enable_sub_reporting` → `to_lab#18+also2`(`sub_reporting`). 1단계와 같다. `unmet_pre_tolerated`.
3. `to_lab#18+tx0`(`CFE_SB_SubscribeEx`, `to_lab_app.c:477`, 키 2062. ID 는 `cfe_sb_task.c:661` 의 `CFE_MSG_Init`) → `sbn#57+also0/k1`(`sbn_subs.c:346`). `may_run_before`. 이 고리는 `unmet_pre_tolerated` 가 거짓이다. 후보가 아닌 까닭은 `other_providers`, `consumer_tests_unmet_code`, `consumer_called_again` 이다.

- 1 과 2 는 같은 동작의 두 사건이고, 2 와 3 은 같은 호출의 두 사건이다. 이름과 호출 id 로 이어진다. 관계 행으로 잇지는 않는다.
- 뒤 절반(이전 구독 요청 `sbn#56`, 코드 11 → SB task 가 2061 을 보냄)은 모델에 없다. 호출 안의 송신이 아니다(아래 "열린 한계"). 판정 "찾음"은 사례의 원인인 앞 절반에 대한 것이다.

**E05** (개발 대상). 앱의 RUNNING → `step:5:es_main_start+pre:<앱>` 24 행이다. 시작 스크립트의 앱 15 개의 20 행은 `may_run_before`, 코어 앱 넷의 4 행은 `always_after` 다. 예: `to_lab#7+also0`(`to_lab_app.c:67`) → `step:5:es_main_start+pre:TO_LAB`. 뒤 고리 `step:5:es_main_start` → 앱의 대기 5 행은 1단계 그대로다.

## 모델에 넣은 것

근거 줄은 모두 v7.0.1 구현의 것이다. `check_model.py` 와 `resdep model check` 가 새 필드를 검사한다. 앱 이름, 메시지 ID 의 값, 명령을 보내는 앱은 모델에 없다.

**호출 안의 송신.** cFE fsw 의 `CFE_SB_TransmitMsg` 호출 23 곳을 모두 보았다(`CFE_SB_TransmitBuffer` 는 0). 앱이 부르는 공개 API 의 코드가 닿는가로 갈랐다.

| 송신 함수 | 닿는 API | 처리 |
|---|---|---|
| `CFE_SB_SendSubscriptionReport`(`cfe_sb_task.c:652-681`) | `CFE_SB_Subscribe`, `CFE_SB_SubscribeEx`(`cfe_sb_api.c:1192-1195`) | 넣음(`sb.yaml` 의 `side_effects[].sent_in`, `requires: sb_service/sub_reporting`). 범위 global 이고 보고가 켜졌을 때. ID 2062 는 빌드에서 읽는다 |
| 같은 함수 | `CFE_SB_SubscribeLocal` | 닿지만 보내지 않음(범위 local, `cfe_sb_api.c:911-914`). `transmits_not_made` |
| 같은 함수 | `CFE_SB_Unsubscribe` 와 그 갈래 | 닿지 않음. 부르는 곳은 `CFE_SB_SubscribeFull` 안의 한 곳뿐이다(`cfe_sb_api.c:1194`) |
| `EVS_GenerateEventTelemetry`(`cfe_evs_utils.c:437-514`) | 이벤트를 보내는 모든 API | 넣지 않음(`evs.yaml` 의 `transmits_not_modelled`). 아래 |
| `CFE_TIME_ToneSendMET`, `GPS`, `Time` | `CFE_TIME_ExternalMET` 등 | 외부 시각원 구성에서만 컴파일된다. 세 빌드에 없다(`time.yaml`) |
| 나머지(HK, 통계, 이전 구독, TIME 의 톤과 1 Hz, TBL 의 알림) | 없음 | 서비스 task 의 명령·주기 처리에서만 보낸다 |

- EVS 를 넣지 않은 까닭: 서비스 모듈 밖에서 이벤트를 보내는 호출이 개발 대상 1392, C1 269 다. 넣으면 관계가 약 27,000 행 는다. 등록(`CFE_EVS_Register`)과 필터의 모델이 없어 등급을 가리지 못한다. 단계 3 으로 미룬다.
- TBL 의 알림(`CFE_TBL_SendNotificationMsg`)은 TBL task 가 validate(`cfe_tbl_task_cmds.c:595`), activate(`:643`), dump(`cfe_tbl_dump.c:313`) 명령을 처리할 때 보낸다. load 는 보내지 않는다. API 호출 안이 아니다.
- 덮음 기록(`run.json` 의 `side_effect_transmits.coverage`)이 모델을 빌드와 견준다. 모델이 설명하지 못한 송신(`not_accounted`)은 세 빌드 모두 0 이다.

**명령이 일으키는 동작.** `trigger_message: {msgid, command_code}` 는 매크로 이름만 적는다.

| 동작 | 명령 | 근거 | 도구 |
|---|---|---|---|
| `sb_cmd_enable_sub_reporting` | `CFE_SB_SUB_RPT_CTRL_MID`, `CFE_SB_ENABLE_SUB_REPORTING_CC`(9) | `cfe_sb_dispatch.c:93-98`, `232-236`, `cfe_sb_task.c:294-298` | 읽음 |
| `sb_cmd_disable_sub_reporting` | 같은 ID, `CFE_SB_DISABLE_SUB_REPORTING_CC`(10) | `cfe_sb_dispatch.c:100-105`, `cfe_sb_task.c:306-310` | 읽음 |
| `es_cmd_start_app` | `CFE_ES_CMD_MID`, `CFE_ES_START_APP_CC`(4) | `cfe_es_dispatch.c:108-113`, `280-301` | 읽음 |
| TBL 의 load, activate, validate, abort-load, dump | `CFE_TBL_CMD_MID` 와 각 코드 | `cfe_tbl_dispatch.c:90-121` | 못 읽음. 처리 함수를 표에서 꺼내 부른다 |

- 코드를 쓰는 함수: `CFE_MSG_SetFcnCode`(`cfe_msg_sechdr_fc.c:70-97`), 0 으로 지우는 함수 `CFE_MSG_Init`(`cfe_msg_init.c:35-66`), 읽는 함수 `CFE_MSG_GetFcnCode`(`cfe_msg_sechdr_fc.c:34-62`). `sb.yaml` 의 `command_code`.
- 추출기는 `CFE_MSG_SetFcnCode` 의 호출을 인자 값, 조건, 루프와 함께 적는다(`apis.json` 의 `recorded_calls`).
- `check_model.py` 는 `trigger_message` 의 매크로가 인용한 줄에 있는지도 본다(모든 필드에 대한 검사 `check_named_in_evidence`). 모델 사본에서 `CFE_SB_ENABLE_SUB_REPORTING_CC` 를 `CFE_SB_SEND_HK_CC` 로 바꾸면 "is not in the cited lines" 로 걸린다(이번에 다시 확인).

**단계 5 의 전제.** `es.yaml` 의 `es_main_start` 단계 5 에 `pre: es_app/use/running`, 키 `{created_before_step: true}`, `tolerated: true`(근거 `cfe_es_start.c:218-234`, `869-913`). 기록은 도구가 코어 표의 행과 시작 스크립트의 줄에서 읽는다(라이브러리 줄은 뺀다).

**넣지 않은 것과 까닭.**

- SB 의 "이전 구독 보내기" 명령(6158, 코드 11, `cfe_sb_dispatch.c:86-91`). SB task 가 2061 을 보낸다(`cfe_sb_task.c:1137`, `1188`). 호출 안의 송신이 아니다. `sb.yaml` 주석.
- TIME task 를 깨워 보내게 하는 두 API(`CFE_TIME_ExternalTone`, `cfe_time_api.c:600-606` → `cfe_time_tone.c:1033`, `1091`. `CFE_TIME_Local1HzISR`, `cfe_time_tone.c:1238-1246` → `:1290`). 세마포어를 주고 task 가 보낸다. 세 빌드의 앱은 부르지 않는다. `time.yaml` 주석.
- `es_cmd_delete_cds` 의 trigger. ES(코드 21, `cfe_es_dispatch.c:234`)와 TBL(코드 8, `cfe_tbl_dispatch.c:112-116`)의 두 명령이다. `trigger_message` 는 한 서비스 task 의 메시지 하나를 적는다. 보내는 앱이 없어 출력은 같다. `es.yaml` 주석.
- 단계 4(LATE_INIT)의 전제. `es_app` 에 그 상태가 없다.

## 달라진 것

`../start-order-20261207/` 과 견준다. 모든 수는 `vs_start_order.tsv` 에 있다. 행은 (제공, 사용, 자원 유형, 키, 상태, 등급)으로, 사건은 id 로 맞추었다.

**개발 대상**

| 파일 | 1단계 | 2단계 | 바뀐 것과 까닭 |
|---|---|---|---|
| 사건 | 1709 | 1793 | +56 대신 보낸 보고(구독 호출 56 곳, `side_effects[].sent_in`), +20 단계 5 의 전제(코어 5, 시작 스크립트 앱 15, `steps[].pre`), +8 trigger(`trigger_message` 셋 × 받는 ID). 빠진 것 0. 기존 송신 사건 82 개에 `resource.command_code` 만 더해졌다 |
| 관계 | 1742 | 2129 | +279 대신 보낸 보고(resource_dependency 186: `may_run_before` 166, `always_after` 10, `always_before` 10. association 93), +102 단계 5 의 전제(resource_dependency 24: `may_run_before` 20, `always_after` 4. association 78), +6 trigger(resource_dependency 1 `may_run_before`, association 5). 빠진 것 0 |
| same_actor | 855 | 865 | +9 대신 보낸 보고(같은 앱의 2062 수신과 구독), +1 단계 5 의 전제(CFE_ES 자신) |
| unprovided | 84 | 89 | +7 trigger 의 `no_provider`, −2 2062 의 수신 둘(`ds#31+also0/k11`, `sbn#57+also0/k1`. 전에는 제공자 `sb#17` 에 행위자가 없었다. 이제 보고가 제공한다) |

- 대신 보낸 보고 56 개 가운데 7 개는 보고가 켜질 수 없는 때의 송신이라 관계를 만들지 않는다(아래 "검토 뒤 고친 것"). 사건은 남는다.
- 대신 보낸 보고의 `always_after` 10, `always_before` 10 행은 모두 남은 코어의 보고 5 개(TBL, TIME)의 것이다. 이 보고도 실제로는 보낼 수 없다(아래 "열린 한계").
- 제자리에서 바뀐 관계는 2 행뿐이다. 키를 모르는 SBN 수신 둘(`sbn#17+also0`, `sbn#43+also0`, `published`, level unknown)의 후보 제공자가 64 → 112 다(보고 48 개, 그중 꺼짐 1). 등급, 키, 순서 값이 바뀐 기존 관계는 0 이다.
- 등급별: resource_dependency 835 → 1046, association 781 → 957, unknown 126 → 126. required_candidate 0.
- 순서 값(`relations_start_order.tsv`): `always_after` 583 → 597, `always_before` 16 → 26, `may_run_before` 236 → 423.
- `compare.tsv`: 기준선과 겹친 수는 그대로다. 도구 쪽 수만 는다(`es_app` 326 → 428, `sb_route` 456 → 723, 모듈 쌍 61 → 87). `baselines.tsv` 는 같다.
- `bounds.tsv`: 추출기의 새 수 세 묶음(`recorded_call_cuts`, `call_guard_cuts`, `store_guard_cuts`)이 더해졌다. 다른 값은 같다.
- facts: 모든 모듈의 `params` 에 위 세 칸이 더해졌다. 다섯 모듈(LC, SBN, SC, SCH_LAB, TBL)의 `CFE_MSG_SetFcnCode` 호출 6 개에 `args`, `loops`(넷은 `guards` 도)가 더해졌다. 나머지는 바이트까지 같다.
- 대조 실행 `variant_indirect`: 사건 1714 → 1798, 관계 1806 → 2197.
- 매개변수(`params.json`): 모델 파일 `es.yaml`, `evs.yaml`, `sb.yaml`, `tbl.yaml`, `time.yaml`(새 파일)의 sha256 이 바뀌었다.
- 시험: 실행 395 → 431, 건너뜀 1(추출기 88 → 90, resdep 283 → 317, 기준선 23, facts 형식 1).

**C1 의 두 빌드** (같은 차이)

| 파일 | 1단계 | 2단계 | 바뀐 것과 까닭 |
|---|---|---|---|
| 사건 | 717 | 759 | +24 대신 보낸 보고, +10 단계 5 의 전제(코어 5, 앱 5), +8 trigger. 기존 송신 사건 41 개에 코드만 더해졌다 |
| 관계 | 469 | 504 | +32 단계 5 의 전제(resource_dependency 9: `always_after` 4, `may_run_before` 5. association 23), +3 trigger(association 3). 대신 보낸 보고의 관계는 0 이다. C1 에 2062 를 구독하거나 받는 앱이 없다 |
| same_actor | 210 | 211 | +1 단계 5 의 전제(CFE_ES 자신) |
| unprovided | 60 | 87 | +19 대신 보낸 보고의 `subscribed`(구독자 없음. 보통 송신과 같은 규칙. 보고 24 개 가운데 켜질 수 없는 5 개는 빠진다), +8 trigger 의 `no_provider` |

- 등급: 수정 전 resource_dependency 271 → 280, required_candidate 2, association 118 → 144, unknown 78. 수정 뒤 273 → 282.
- 순서 값: `always_after` 175 → 179, `always_before` 8, `may_run_before` 90 → 95.
- `crossbuild`(수정 전 vs 뒤): 다른 관계는 BP 생성 → CF 조회 2 행뿐이다. 앞 기록과 같다.

### 검토 뒤 고친 것

검토 둘(소스 대조, 출력 대조)의 지적을 재현했다. 출력을 바꾼 것은 하나다. 아래 수는 검토 전 출력과 견준 것이다.

- 켜질 수 없는 상태에 달린 송신(Pass 5, `infer.py` 의 `drop_never_enabled_transmits`). `requires` 의 상태를 처음 상태가 주지 않고, 그 상태를 주는 사건이 모두 송신 호출이 끝난 뒤에 시작하면, 그 송신 사건은 관계도 제공 없는 행도 만들지 않는다. "뒤에 시작"은 둘로 가른다.
  - 기동 순서(3.13 절의 `always_before`). 근거: 보고는 `CFE_SB_EarlyInit` 에서 꺼지고(`cfe_sb_init.c:59-60`) SB task 의 명령으로만 켜진다(`cfe_sb_task.c:294-298`). ES, EVS 는 SB task 가 서기 전에 구독한다(`cfe_es_task.c:377`, `387`, `cfe_evs_task.c:297`, `304`, `cfe_es_start.c:835`).
  - 같은 task 안의 순서(`order.task_order`). 송신이 task 의 기동을 끝내는 호출 앞의 부분에만 있고 제공 사건이 그 호출부터의 부분에만 있을 때다. 송신의 행위자가 코어 앱일 때만 쓴다. 코어 앱은 다시 시작하지 못한다(`cfe_es_apps.c:81-86`). 근거: SB 는 명령 루프(`cfe_sb_task.c:102-110`) 앞의 `CFE_SB_AppInit`(`:190-206`)에서 구독한다. 두 위치는 같은 시각에 시작해 기동 순서만으로는 가르지 못했다.
  - 개발 대상: 7 사건(기동 순서 4: `es#50+tx0`, `es#51+tx0`, `evs#11+tx0`, `evs#12+tx0`. task 안의 순서 3: `sb#11+tx0`–`sb#13+tx0`). 관계 −42(resource_dependency `always_after` 14, `always_before` 14, association 14). 보고끼리의 association 센 수 1471 → 1112. SBN 수신 둘의 후보 119 → 112. 2062 수신의 관계 93 행과 same_actor 5 행에서 `other_providers`, `other_provider_actors`, `providers_off` 가 줄었다(등급은 그대로).
  - C1: 5 사건(기동 순서 2: `evs#9+tx0`, `evs#10+tx0`. task 안의 순서 3: SB 의 셋). 제공 없는 행 −5, 보고끼리의 association 센 수 254 → 153. 관계와 same_actor 는 바이트까지 같다.
- 추출기: 깊이 한계가 API 호출 밖에서 자른 횟수를 센다. 출력의 관계는 같다. 개발 대상의 `guard_depth` 는 기록 호출 2, 모듈 함수 호출의 조건 6399, `stores` 의 조건 4489 다. C1 은 0, 11857, 7277 이다(`c1-*/counts.json` 의 `extractor.cuts_outside_api_calls`).
- 시험을 더함: `scope_ok` 의 코드 검사(다른 코드의 송신은 제공자가 아니다. 그 두 줄을 지운 도구에서 실패한다), `dev_summary.py` 의 `stage2_counts`, 위 두 규칙.
- 문서만 고친 것: 송신 곳의 수(26 → 23), TBL 알림을 보내는 명령(validate, activate, dump), 구독 해제는 보고를 보내지 않음, E02 의 셋째 고리의 까닭, trigger 행의 까닭, `always_after` 인 보고 행의 뜻.

받지 않은 것(근거와 함께):

- "C1 의 보고는 보낼 수 없다": C1 에도 지상 명령이 CI_LAB 을 거쳐 보고를 켤 수 있다. CI_LAB 은 소켓에서 받은 메시지를 그대로 보낸다(C1 소스 `ci_lab_app.c:348`, 사건 `ci_lab#9`, 키를 모름). 그래서 C1 의 남은 보고 19 개는 보통 송신처럼 구독자가 없는 행으로 둔다. 코어의 초기화 보고는 이 말이 맞다(아래 "열린 한계").
- "`check_model.py` 가 `trigger_message` 의 매크로를 소스와 견주지 않는다": 견준다(위 "명령이 일으키는 동작").

## 실제 코드에서 쓰인 수

개발 대상 / C1 수정 전 / C1 수정 뒤. 출처는 `counts.json` 의 `stage2`(Pass 4 는 `run.json`, Pass 5 는 `infer_run.json`).

| 규칙 | 수 |
|---|---|
| 단계 5 의 전제 사건(빼고 센 줄, 키 꼴이 없는 일) | 20(0, 0) / 10(0, 0) / 10(0, 0) |
| 그 관계: resource_dependency, association, same_actor | 24, 78, 1 / 9, 23, 1 / 같음 |
| 대신 보낸 보고 사건(그런 호출. ID 는 모두 2062) | 56(56) / 24(24) / 24(24) |
| 켜질 수 없어 관계에서 뺀 보고(그중 task 안의 순서, 제공 사건이 없어 남긴 것) | 7(3, 0) / 5(3, 0) / 5(3, 0) |
| 남은 보고의 관계: resource_dependency, association, same_actor | 186, 93, 9 / 0, 0, 0 / 같음 |
| 남은 보고의 제공 없는 행(`subscribed`) | 0 / 19 / 19 |
| 보고끼리 적지 않은 association | 1112 / 153 / 153 |
| 덮음: 서비스 모듈 밖에서 부르는 함수, `modelled`, `not_made`, `not_modelled`, `not_accounted` | 106: 2, 1, 18, 0 / 52: 2, 1, 11, 0 / 같음 |
| 덮음: 이벤트 송신에 닿는 밖의 호출(`calls_from_outside_reaching_not_modelled`) | 1392 / 269 / 269 |
| 송신 사건의 코드 `must`, `may`, `unknown` | 70, 61, 7 / 27, 36, 2 / 같음 |
| 그 규칙 `last_write_before_the_send`, `every_write_of_the_message` | 70, 62 / 27, 36 / 같음 |
| 행 결합(하지 못한 것) | 1(0) / 1(0) / 1(0) |
| 송신 뒤라서 뺀 쓰기 | 1 / 0 / 0 |
| trigger 사건(읽은 동작 셋, 못 읽은 동작 다섯) | 8 / 8 / 8 |
| trigger 의 관계 resource_dependency, association, 제공 없는 행 | 1, 5, 7 / 0, 3, 8 / 같음 |
| 코드가 달라 뺀 쌍 | 10 / 6 / 6 |
| `checks.command_code` 가 붙은 관계 | 1 / 0 / 0 |
| 추출기: 기록 호출에서 자른 `guard_depth`(`max_depth`, `max_alts`, `max_nodes`) | 2(0, 0, 0) / 0 / 0 |
| 추출기: 모듈 함수 호출의 조건, `stores` 의 조건에서 자른 `guard_depth` | 6399, 4489 / 11857, 7277 / 같음 |

실제 코드로 확인되지 않음(세 빌드 모두 0 번. 시험 예제로만 시험했다): 덮음의 `not_accounted` 와 `reached_only_through_resolved_indirect_calls`, `side_effects_not_reached`, `side_effects_without_transmit_call`, 송신 호출이 둘 이상인 `sent_in` 의 코드 합치기, 모든 경로에서 도는 쓰기가 없어 `unknown` 이 된 송신, `row_joins_not_made`, 단계 전제의 `entries_left_out` 과 `actions_without_key`, 제공 사건이 없어 남긴 보고(`side_transmits_requires_without_provider`).

## 열린 한계

- 도구가 가르지 못하는 코어의 보고. 개발 대상 5 사건(TBL 2, TIME 3), C1 7 사건(ES 2, TBL 2, TIME 3)이다. 실제로는 보낼 수 없다. 켜는 명령을 보낼 수 있는 것(SBN 같은 앱, 지상 명령을 넘기는 CI_LAB)은 모두 단계 3 뒤에 뜨는 앱이고, 이 구독은 코어 기동 중에 끝난다. 그러나 SB 의 켜기 동작은 SB task 의 명령 루프가 서면 돌 수 있는 위치에 놓인다. 명령이 일으키는 동작의 위치를 그 명령을 보낼 수 있는 송신으로 늦추는 규칙은 넣지 않았다. 넣어도 TBL 알림 송신(`tbl#12`, 키와 위치를 모름)이 막아 세 빌드에서 한 번도 가르지 못한다. 개발 대상에서 이 사건들의 관계 30 행이 남는다(`always_after` 10, `always_before` 10, association 10). `always_after` 행의 `ordered_by_start_up` 은 순서만 본 것이다. C1 에서는 제공 없는 행 7 이다.
- trigger 의 메시지 ID 를 디스패치에서 하나로 읽지 못한다. 디스패치는 ID 를 실행 중에 정적 변수에 둔 값과 견준다(`cfe_sb_dispatch.c:202-247`). 그 task 가 받는 ID 를 모두 대안으로 둔다. 틀린 ID 다섯(6147 의 켜기·끄기, 6155 의 켜기·끄기, 6152 의 앱 시작)이 세 빌드 모두 제공 없는 행 5 와 association 3 을 만든다. 실제 ID 의 trigger 는 개발 대상에서 제공 없는 행 2, association 2, resource_dependency 1, C1 에서 제공 없는 행 3 을 만든다.
- 같은 task 안의 순서는 켜질 수 없는 송신을 가를 때만 쓴다. 관계의 순서 값(`consumer_may_run_before_provider`)에는 쓰지 않는다. 다른 행위자 사이의 관계는 같은 task 에 있지 않다.
- `must` 코드 규칙은 `set_by`, `cleared_by` 호출만 쓰기로 본다. `CFE_MSG_Init` 뒤의 `memcpy` 나 구조체 복사를 보지 못한다. 세 빌드의 `must` 송신은 `CFE_MSG_Init` 과 `CFE_MSG_SetFcnCode` 만 쓴다. 시험 예제에도 없다.
- 받는 쪽(구독, 수신)은 코드를 갖지 않는다. 그래서 앱 송신 → 앱 수신의 관계는 코드로 갈리지 않는다.
- trigger 사건과 그 동작의 사건, 보고와 같은 호출의 `also` 사건은 관계 행이 아니라 이름과 호출 id 로 이어진다.
- EVS 의 이벤트 메시지, TIME task 를 깨우는 API, TBL 의 알림, SB 의 이전 구독 보내기, `es_cmd_delete_cds`, 단계 4 의 전제는 넣지 않았다(위 "모델에 넣은 것").

## lead 가 정할 것과 정한 것

lead 가 정한 것 가운데 결과를 바꾸는 둘(PI 는 핵심이 아닌 선택을 묻지 말라고 했다. 둘 다 지금 값으로 둔다):

1. **두 행위자의 대신 보낸 보고끼리의 association.** 보고의 ID 는 서비스의 것이라 그런 쌍은 구독 API 를 부른 모든 쌍이다. (a) 적지 않고 센다(지금, `singleton_associations: drop` 을 따른다). (b) 적는다. (b) 면 association 이 개발 대상 1112, C1 153 행 는다. (a) 로 둔다. 그런 쌍은 "둘 다 같은 서비스 API 를 불렀다"는 것밖에 말하지 않는다. 같은 까닭으로 버리는 다른 association 과 같다.
2. **trigger 의 메시지 ID.** 디스패치는 ID 를 실행 중에 정적 변수에 둔 값과 견주고 facts 에 그 값이 없다. (a) 그 task 가 받는 ID 를 모두 대안으로 둔다(지금). (b) 디스패치의 ID 조건을 읽는 규칙을 더한다(추출기와 도구의 일). (a) 는 틀린 ID 의 제공 없는 행 5 와 association 3 을 더한다. (a) 로 둔다. 넓은 쪽이라 놓치는 trigger 가 없다. 더해지는 행은 열린 한계로 적는다.

그 밖에 lead 가 정한 것:

- 코드가 서로 다른 두 사건은 association 도 만들지 않는다. 같은 ID 의 다른 메시지다.
- EVS 는 단계 3 으로 미룬다(잰 수는 위).
- 덮음 기록은 메시지 송신만 센다. OSAL 의 세마포어 주기와 큐 넣기는 메시지가 아니다.
- TBL 의 trigger 는 읽지 않는다. `es_cmd_delete_cds` 에는 trigger 를 적지 않는다.
- 켜질 수 없는 보고는 사건을 지우지 않고 Pass 5 에서 관계만 뺀다. 사건은 호출의 사실이고, 판정은 관계의 일이다. 제공 사건이 하나도 없으면 남긴다.
- 같은 task 안의 순서는 코어 앱의 송신에만 쓴다. 앱은 다시 시작하면 앞 부분이 다시 돈다.
- C1 의 보고 19 개는 보통 송신처럼 제공 없는 행으로 둔다(위 "받지 않은 것").
- 추출기의 새 수는 `bound_hits` 에 넣지 않고 따로 센다. `bound_hits` 의 뜻(API 인자, API 호출의 조건, 전역 값)을 지킨다.

## 다시 만드는 법

`$RESDEP_WORK` 는 저장소 밖의 작업 디렉터리다. 그 아래 `targets/` 에 세 대상의 bitcode 디렉터리가 있어야 한다. 저장소의 `research/cfs_resdep` 에서:

```sh
export PYTHONDONTWRITEBYTECODE=1
# 개발 대상 (이 기록). 요약을 $RESDEP_WORK/records 에 쓰고 여기로 옮겼다.
RESDEP_OUT=$RESDEP_WORK/run/final tool/scripts/run_dev.sh --records $RESDEP_WORK/records
RESDEP_OUT=$RESDEP_WORK/run/final2 tool/scripts/run_dev.sh --no-tests

# C1 의 두 빌드 (c1-pre/, c1-post/ 에는 counts.json, params.json, sha256.tsv, times.tsv,
# relations_start_order.tsv 만 옮겼다)
for c in pre post; do
    RESDEP_TARGET=$RESDEP_WORK/targets/c1-bpxfer-$c-1df262a-tx RESDEP_OUT=$RESDEP_WORK/c1/$c \
        tool/scripts/run_dev.sh --records $RESDEP_WORK/c1_records/$c
done
(cd tool && python3 -m resdep crossbuild $RESDEP_WORK/c1/pre/pipeline $RESDEP_WORK/c1/post/pipeline)
```

`vs_start_order.tsv` 는 이 출력과 앞 기록의 실행(같은 명령, 1단계 코드)의 `pipeline/` 의 `events.jsonl`, `relations.jsonl`, `same_actor.jsonl`, `unprovided.jsonl` 을 견주어 센 것이다. 사건은 id, 관계와 same_actor 는 (제공, 사용, 자원 유형, 키, 상태, 등급), 제공 없는 행은 (사용, 상태)로 맞춘다. 더해진 행은 그 행이 든 새 사건의 종류와 등급, 순서 값으로 묶는다.
