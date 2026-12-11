# 판독(2026-12-10)

대상은 개발 빌드(`cfs-v7.0.1-native_std-cpu1`)이다. 판독 전에 입력(모집단, 표본, 비교 쌍)을 고정해 커밋했고(`fad00a7`), 그 뒤 판독했다.

## 결과 요약

- 표본 정밀도: 99 단위 중 89 단위가 의존, 10 단위가 의존 아님, 미결 0. 층의 모집단으로 가중한 정밀도는 0.946(777 단위)이다. 미결이 없어 범위도 0.946 이다. 이 값에는 구간이 없다. 층 가중 추정의 근사 95% 구간(층별 분산, 유한 모집단 보정, 정규 근사)은 0.91–0.98(표준오차 0.020)이다. 층마다 표본이 6 이라 근사일 뿐이다(`records/audit-20261211/README.md`).
- 기준선 대비(공통 단위, SB 그래프 전체와 모듈 쌍 비교): 도구 49, 기준선 53, 공통 45, 도구 단독 4, 기준선 단독 8. 도구 단독 4 쌍은 모두 확인됐다. 기준선 단독 8 쌍은 도구의 실제 누락 5, 기준선 오류 3 이다.
- 호출자 추적으로 드러난 MID 2062 관계(앱의 구독 호출 → SB 안의 보고 송신 → DS·SBN 수신)는 27 쌍이다(호출하는 쪽이 앱 25, 코어 서비스 2: TBL, TIME). 표본의 해당 층(`app-app/side_transmit`, `core-app/side_transmit`) 12 단위는 모두 의존으로 확인됐다.
- 판독자: lead 가 맡긴 판독자 넷이 한 번씩 읽었다(층 묶음 셋, 비교 쌍 하나). 판독자는 도구의 주석을 볼 수 있었다(내부 판독). lead 는 "의존 아님" 판정의 근거 넷을 소스에서 다시 확인했다(아래 표의 원인).

## 표본 판독(실험 5)

`sample_read.jsonl`(표본과 판정), `score.json`(채점).

| 층 | 모집단 | 판독 | 의존 | 아님 | 정밀도 | Wilson 95% |
|---|---|---|---|---|---|---|
| app-app/sb_route | 84 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| app-app/side_transmit | 166 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/es_app | 20 | 6 | 1 | 5 | 0.17 | 0.03–0.56 |
| core-app/es_core_start | 45 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/es_main_start | 25 | 6 | 4 | 2 | 0.67 | 0.30–0.90 |
| core-app/sb_cmd_enable_sub_reporting | 45 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/sb_route | 70 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/sb_task_init | 146 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/side_transmit | 20 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| core-app/tbl_task_init | 91 | 6 | 5 | 1 | 0.83 | 0.44–0.97 |
| core-core/es_core_start | 10 | 10 | 10 | 0 | 1.00 | 0.72–1.00 |
| core-core/es_main_start | 8 | 8 | 8 | 0 | 1.00 | 0.68–1.00 |
| core-core/sb_cmd_enable_sub_reporting | 9 | 9 | 9 | 0 | 1.00 | 0.70–1.00 |
| core-core/sb_task_init | 32 | 6 | 6 | 0 | 1.00 | 0.61–1.00 |
| other/osal_mutex | 2 | 2 | 0 | 2 | 0.00 | 0.00–0.66 |
| other/osal_timebase | 4 | 4 | 4 | 0 | 1.00 | 0.51–1.00 |

판정은 구조 기준이다. 제공 동작이 그 자원의 그 상태를 실제로 만들고 사용 동작이 실제로 그 상태를 쓰면 의존이다. 기동 순서와 구성(기본 테이블)은 판정에 쓰지 않고 `feasibility_note` 에 적었다.

"의존 아님" 10 단위의 원인(넷):

| 원인 | 단위 | 근거 |
|---|---|---|
| 사용 호출이 상태와 무관하게 항상 실패한다. HS 가 코어 앱(CFE_TBL, CFE_ES, CFE_TIME)을 재시작·삭제하는 호출은 ES 가 코어 앱이면 거절한다 | 5(`core-app/es_app`) | `cfe_es_apps.c:81-86`(RUNNING 검사 `:88` 앞) |
| 앞선 호출이 이미 상태를 만들어 이 제공 호출은 아무것도 주지 않는다. CS, SBN 의 `CFE_ES_RunLoop` 앞에 무조건 `CFE_ES_WaitForStartupSync` 가 있어 RUNNING 을 이미 세운다 | 2(`core-app/es_main_start`) | `cfe_es_api.c:556-573`, `cs_app.c:77`, `sbn_app.c:1647` |
| 이 빌드의 드라이버가 뮤텍스 함수를 두지 않아 take/give 가 돌지 않는다(HS 의 `DriverMutex-01`) | 2(`other/osal_mutex`) | `iodriver.c:105-121`. 이 빌드에서 `DeviceMutex` 를 정하는 드라이버가 없다 |
| 덤프 전용 테이블이라 `CFE_TBL_Manage` 가 TBL 초기화가 세운 상태를 쓰는 경로가 없다(SC 의 `AtsInfoHandle`) | 1(`core-app/tbl_task_init`) | `sc_app.c:378-383` |

- 뮤텍스 둘은 구성이 아니라 빌드의 코드(드라이버 API 표)로 정해져 바꿀 수 없으므로 "의존 아님"으로 두었다. 구조 기준을 넓게 잡아 의존으로 세면 가중 정밀도는 조금 오른다(이 층의 모집단 2).
- 판독에서 함께 나온 것(판정에는 쓰지 않음):
  - 코어 앱은 ES 가 하나씩 띄우고 각 앱이 RUNNING 이 될 때까지(시간 제한 있음) 다음 앱을 띄우지 않는다(`cfe_es_start.c:835` 근처 `CFE_ES_MainTaskSyncDelay`). 도구는 시간 제한이 있는 대기를 기동 순서로 세지 않으므로(lead 결정, 1단계) 코어–코어 관계 일부에 `may_run_before` 를 낸다. 판독자는 이들이 실제로는 늘 충족되거나 늘 충족되지 않는다고 적었다.
  - 2062 보고는 SBN 이 OPERATIONAL 뒤에 보고를 켜므로, 코어와 앱 초기화 중의 구독 보고는 보통의 기동에서 보내지지 않는다.

## 사례 연구의 v7.0.1 확인

GitHub 이슈는 이 세션에서 열 수 없었다. 고정한 번들 소스로 기제가 남아 있는지 보았다. 로컬 기록에서 이슈 번호를 단 고침 커밋은 찾지 못했다.

| 사례 | v7.0.1 |
|---|---|
| C1 | 수정 전·뒤 빌드를 따로 고정했다(`records/side-effects-20261207/c1-pre`, `c1-post`) |
| R2 | 남아 있다. `CFE_SB_CreatePipe` 는 SB 초기화가 정하는 `CFE_SB_Global.AppId` 로 이벤트를 보낸다(`cfe_sb_api.c:226-281`, 성공 시 `:275`). SB 는 자기 초기화에서 그 값을 정한다(`cfe_sb_task.c:138`). 코어 기동표는 ES, EVS 를 SB 보다 먼저 둔다(빌드가 만드는 `cfe_static_module_list.c:36-48`, 소스 트리의 파일이 아니다) |
| E02 | 의존 사슬은 남아 있다(SBN 의 켜기 명령 `sbn_subs.c:44-46` → 구독 안의 보고 `cfe_sb_task.c:659-670` → SBN 수신 `sbn_subs.c:346`). SBN 은 켜기 직후 이전 구독 목록도 요청한다(`sbn_subs.c:53-61`). 보고를 켜기 전에 한 구독을 놓치는 일은 이 요청이 메운다 |
| E05 | 앱 사이의 대기는 남아 있다. 앱은 OPERATIONAL 을 기다리고(`cfe_es_api.c:616-619`), ES 는 모든 앱이 RUNNING 이거나 시간 제한이 지나야 올린다(`cfe_es_start.c:218-234`). 앱이 자신을 기다리는 꼴은 대기 호출이 자기 상태를 먼저 올려 막는다(`cfe_es_api.c:566-573`) |

## 무엇을 고정했나

| 파일 | 내용 |
|---|---|
| `units_summary.json` | 판독 단위의 모집단. 의존성 등급(resource_dependency, required_candidate) 1,046 행을 777 단위로 묶었다 |
| `sample.jsonl` | 층별 표본 99 단위. 판독 전에 고정한 것 |
| `sample_read.jsonl`, `score.json` | 표본의 판정(`verdict`, `reason`, `feasibility_note`, `reader`)과 채점 |
| `pairs_verdicts.jsonl` | 기준선 비교 쌍의 판정 |
| `compare_module_pairs.tsv` | SB 모듈 쌍 비교의 형태별 수(전 규칙, 등급만, `state` 방향의 두 귀속), 기준선 파일별과 합 |
| `compare_module_pairs_lists.tsv` | SB 그래프 전체(`sbgraph_all`)와 비교한 두 귀속의 도구 단독·기준선 단독 쌍과 도구 쪽 키 |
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

`pairs_verdicts.jsonl`. 공통 단위(API 안의 송신을 보내는 서비스 모듈에 귀속)의 SB 모듈 쌍이다.

판독에서 비교의 결함이 하나 더 나왔다. `sbgraph_tables` 는 테이블 언급이 낀 쌍만 담는다(`sbgraph.py` `pair_tables`). 호출끼리의 쌍은 `sbgraph` 에만 있다. 그래서 `sbgraph_tables` 하나와 비교하면 `evs->hs`, `sb->sbn`, `time->sch_lab` 이 도구 단독으로 잘못 셈된다. 비교기에 두 파일의 합(`sbgraph_all`)을 더했다. 아래는 그 합과의 비교다.

| 쪽 | 쌍 | 판정 |
|---|---|---|
| 도구 단독 4 | `lc->sc`(6313) | 확인. `lc_custom.c:53` 이 `LC_RTS_REQ_MID` 를 보내고 그 값이 `SC_CMD_MID` 와 같다 → `sc_app.c:226`. 기준선은 매크로 이름이 달라 잇지 못한다 |
| | `sbn->sb`(6158) | 확인. `sbn_subs.c:46`, `:55` → `cfe_sb_task.c:206`. SBN 은 ID 를 정적 변수에 담아 `CFE_MSG_Init` 에 넘긴다 |
| | `sbn->to_lab`(2299–2303) | 확인. `sbn_cmds.c:301` 등 → `to_lab_app.c:477`(테이블 `to_lab_sub.c:97-101`). ID 를 정적 변수에 담는다 |
| | `sch_lab->cf`(6324, 6325) | 확인. `sch_lab_app.c:131`(테이블 `sch_lab_table.c:67-68`) → `cf_app.c:243`. CF 는 배열 `MID_VALUES[i]` 를 돌며 구독한다 |
| 기준선 단독 8 | `tbl->ds`, `tbl->hk`, `tbl->to_lab` | 도구의 누락. TBL 의 HK·등록 송신(`cfe_tbl_task_cmds.c:93`, `:112`)은 포인터로만 불려 행위자가 없다(기본값은 간접 호출을 따르지 않음, `design.md` 4). 간접 호출 변형에서는 잡힌다 |
| | `hs->es`(6150), `hs->tbl`(6148) | 도구의 누락. HS 메시지 동작 테이블의 메시지(`hs_mat.c:71`, `:78`)를 보내는 `hs_monitors.c:202`, `:373` 의 키를 풀지 못한다("no bind call on the location"). 기본 테이블에서는 꺼진 경로다 |
| | `ds->hs`, `ds->sbn`, `to_lab->hs` | 기준선 오류. DS 필터 테이블과 TO_LAB 구독 테이블은 그 앱이 받는 메시지의 목록인데 기준선이 발행으로 읽었다 |

- 호출자 귀속(같은 합과 비교): 도구 78, 기준선 53, 공통 47, 도구 단독 31(그중 27 이 MID 2062), 기준선 단독 6. 2062 의 27 쌍은 기준선 대비 추가분이 아니라 호출자 추적으로 드러난 관계로 따로 보고한다(PI 결정, 2026-12-10).
- `ds->sbn`, `tbl->ds` 는 호출자 귀속에서 MID 2062 로만 "공통"이 되던 쌍이다. 기준선은 다른 메시지로 찾았고, `ds->sbn` 은 그마저 기준선 오류다.

## SB 밖의 의존(실험 2)

`types.tsv` 의 집계와 표본에서 확인한 대표 사례다.

| 유형 | 단위 | 기준선 | 대표 사례(표본에서 의존으로 확인) |
|---|---|---|---|
| SB 서비스 상태 `sb_service` | 231 | 없음 | SB 의 보고 켜기 명령(`cfe_sb_task.c:294-298`, `:1226`) → SC 의 구독(`sc_app.c:204`)이 보고를 보낼지 정함(`cfe_sb_task.c:659`) |
| TBL 서비스 상태 `tbl_service` | 91 | 없음 | TBL 초기화가 정하는 앱 ID(`cfe_tbl_task.c:196`, 호출은 `:119`)와 EVS 등록(`:124`) → DS 의 `CFE_TBL_Register`(`ds_table.c:70`)가 그 ID 로 오류 이벤트를 보냄 |
| ES 기동 상태 `es_system_state` | 9 | 없음 | 단계 5 의 OPERATIONAL(`cfe_es_start.c:234`) → TO_LAB 의 `CFE_ES_WaitForStartupSync`(`to_lab_app.c:67`) |
| ES 앱 기록 `es_app` | 94 | API 문자열(같은 단위 0) | 시작 스크립트 16 행이 만드는 CS 기록 → CS 의 `CFE_ES_GetAppID`(`cs_table_processing.c:626`) |
| OSAL task `osal_task` | 5 | API 문자열(같은 단위 0) | 코어 기동이 만드는 task `CFE_ES`(`cfe_es_apps.c:664-670`) → HS 의 `CFE_ES_GetTaskIDByName`(`hs_cmds.c:148`) |
| OSAL 시간 기준 `osal_timebase` | 4 | API 문자열(2) | PSP 의 `OS_TimeBaseCreate("cFS-Master")`(`cfe_psp_soft_timebase.c:53`) → TIME 의 `OS_TimeBaseGetIdByName`(`cfe_time_task.c:311`) |
| SB 경로 `sb_route` | 341 | SB 그래프(모듈 쌍) | MM 의 HK 송신(`mm_cmds.c:65`, 2183) → TO_LAB 수신(`to_lab_app.c:317`) |

- 서비스 상태(SB, TBL)와 ES 기동 상태는 모델 동작에서 오며 모듈이 없어 호출 그래프로도 판정할 수 없다.
- ES 앱 74 단위는 한쪽이 코어 기동표나 기동 단계라 문자열로 보이는 호출이 없다.

## 비교 형태별 수(개발 빌드)

`compare_module_pairs.tsv`. `sbgraph_all` 은 `sbgraph` 와 `sbgraph_tables` 의 합이다.

| 형태 | 기준선 | 도구 | 기준선 | 공통 | 도구 단독 | 기준선 단독 | 방향을 정하지 못한 도구 행 |
|---|---|---|---|---|---|---|---|
| 전 규칙(모든 등급, API 이름 방향) | tables | 87 | 50 | 48 | 39 | 2 | 485 |
| 등급만 제한 | tables | 79 | 50 | 44 | 35 | 6 | 170 |
| `state` 방향, 서비스 귀속 | tables | 49 | 50 | 42 | 7 | 8 | 0 |
| `state` 방향, 호출자 귀속 | tables | 78 | 50 | 44 | 34 | 6 | 0 |
| 전 규칙 | all | 87 | 53 | 51 | 36 | 2 | 485 |
| `state` 방향, 서비스 귀속 | all | 49 | 53 | 45 | **4** | **8** | 0 |
| `state` 방향, 호출자 귀속 | all | 78 | 53 | 47 | 31 | 6 | 0 |

전 규칙과 tables 의 수는 `records/side-effects-20261207/compare.tsv` 와 같다.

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

- C1 변형 V1–V4b 재실행(실험 4): 이 기록 뒤에 했다(PI, 2026-12-10). 변형 facts 를 최신 추출기로 다시 만들어 12 조합을 돌렸다. `records/c1-variants-20261210/README.md`.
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
