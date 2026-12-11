# 잔여 실험·구현 계획의 타당성 분석

2026-12-10. 대상: PI 가 2026-12-10 에 준 "논문 완성을 위한 잔여 실험과 구현" 계획(구현 A·B·C, 실험 1–5). 기준 커밋 `cf59875`.

이 문서는 분석만 담는다. 도구, 모델, 기록은 바꾸지 않았다. 수정과 실험은 이 문서를 받아 따로 한다.

> **주의(2026-12-11)**: 이 문서의 수는 판독 전의 값이다(도구 단독 모듈 쌍 7, 기준선만 찾은 쌍 6 등). 판독에서 `sbgraph_tables` 가 테이블 쌍만 담는 결함이 드러나 최종 수는 도구 단독 4, 기준선만 찾은 쌍 8 이다. 논문에는 `records/reading-20261210/README.md` 의 수를 쓴다.

## 0. 요약

1. 계획이 짚은 결함 셋은 모두 실제로 있다. 명령 코드 누락 둘은 작은 입력으로 재현됐다. 비교기의 방향 오류는 계획이 적은 것보다 넓다.
2. 명령 코드 누락 둘은 세 빌드(개발, C1 수정 전, C1 수정 뒤)의 결과를 바꾸지 않을 것으로 보인다. 해당 조건의 송신이 세 빌드 모두 0 건이다.
3. 등급과 방향을 바로잡으면 기준선 대비 도구 단독 모듈 쌍은 39 → 34 가 되고, 그중 27 은 구독 보고(MID 2062) 하나에서 나온다. 보고를 보낸 코드를 SB 모듈로 세면(공통 단위, PI 결정) 도구 단독 후보는 7 쌍이다. 27 쌍은 기준선이 표현하지 못하는 호출자 관계로 따로 보고한다(4.4).
4. 기준선만 찾은 6 쌍의 원인은 셋으로 나뉜다. 기준선의 방향 오인 2, 도구의 키 미해결 2, 간접 호출을 따르지 않는 기본값 2 다.
5. 실험 4 는 C1 변형의 facts 를 다시 만들어야 한다. 지금 작업 디렉터리의 변형 facts 는 2단계 이전 추출기로 만든 것이다.
6. 계획은 실행할 수 있다. 실행 시간은 짧다(빌드당 2 분 안). 비용은 판독에 든다.

## 1. 방법

- 최종 코드로 세 빌드를 저장소 밖에서 다시 돌렸다(`tool/scripts/run_dev.sh --no-tests`). 출력 위치는 개발 빌드 `$RESDEP_WORK/run/feas`, C1 두 빌드 `$RESDEP_WORK/run/feas-c1-pre`, `$RESDEP_WORK/run/feas-c1-post` 다.
- 세 빌드의 `pipeline/events.jsonl`, `pipeline/relations.jsonl` 은 `records/side-effects-20261207` 의 sha256 과 같다. 따라서 아래 수는 기록된 결과에 대한 것이다.
- 명령 코드 누락은 `tool/tests/resdep` 의 시험 도구(`fixture.py`, `test_command_code.py` 의 모델)로 작은 입력을 만들어 재현했다(부록 A).
- 실제 빌드에 대한 영향은 Pass 4 를 그대로 돌리면서 `CommandCodes._decide`, `_row_join` 의 입력만 세는 탐침으로 쟀다(부록 B). 탐침은 출력을 바꾸지 않는다. 탐침 실행의 `events.jsonl` sha256 이 기록과 같다.
- 비교기의 수정 효과는 `compare.py` 의 함수를 불러 다시 센 **임시 계산**이다. 도구 출력이 아니므로 수정 뒤 다시 내야 한다.

## 2. 계획 문서의 수치 대조

| 계획의 주장 | 확인 |
|---|---|
| 기동 앱 15, bitcode 모듈 77 | 같다. 시작 스크립트에 앱 15, 라이브러리 2. 모듈은 table 33, app 17, psp 10, core 9, osal 4, generated 3, lib 1 |
| 구조적 의존성 1,046 행(앱–앱 250, 코어–앱 699, 코어–코어 91, 기타 6) | 같다(`relations_level_layer_activity.tsv`) |
| 앱 간 84 → 250, 새 166 행이 27 연결이고 모두 2062 | 같다. `dependencies_app_app_connections.tsv` 에서 키 2062 는 27 연결, 166 행. 전체는 69 연결, 250 행 |
| 기존 비교표 87 / 50 / 48 / 39 / 2 | 같다(`compare.tsv` 의 `sbgraph_tables` 모듈 쌍) |
| 비교기 기본 실행에 등급 제한이 없다 | 맞다. `run_dev.sh` 의 compare 호출에 `--level` 이 없다 |
| 이전 826 행 중 646 행이 지점 없음, 코어–코어 83 전부 | `eval/README.md` 의 기록과 같다 |
| TBL·TIME 보고 5 사건이 30 행, 그중 의존성 20 | 같다(`records/side-effects-20261207/README.md` "열린 한계": `always_after` 10, `always_before` 10, association 10) |

## 3. 구현 A: 명령 코드

### 3.1 누락 ① 두 버퍼 중 하나를 보내는 송신

입력: 한 함수 안의 지역 버퍼 A, B. A 에 `CFE_MSG_Init`(ID CMD) 뒤 코드 9, B 에 `CFE_MSG_Init`(ID CMD) 뒤 코드 11. 송신의 메시지 인자를 A, B, 또는 둘 중 하나(PHI)로 바꿨다. 받는 쪽 서비스는 코드 9 일 때만 동작을 일으킨다.

| 송신 인자 | 도구의 코드 | 코드 9 동작과의 관계 |
|---|---|---|
| A | `[9]`, `must` | resource_dependency |
| B | `[11]`, `must` | 없음(맞음) |
| A 또는 B | `[11]`, `must` | **없음(틀림)** |

원인(`tool/resdep/commands.py` `_decide`, 158–178 행): 메시지 위치가 모두 이 함수의 지역 객체이면 "송신 전 마지막 쓰기" 규칙을 쓴다. 이때 위치를 가리지 않고 모든 위치의 쓰기를 한 줄로 세워 마지막 하나(B 의 11)만 고른다. 위치마다 마지막 쓰기를 구해 합쳐야 한다. 위치가 둘 이상이면 `must` 가 아니라 `may` 다.

### 3.2 누락 ② 테이블 행의 코드를 모르는 경우

입력: `test_command_code.py` 의 ROW 앱과 같다. ID 배열 `[CMD, HK]`, 코드 배열 `[9, 0]` 을 같은 행 변수로 읽는다. 코드 배열의 첫 값만 알 수 없는 값으로 바꿨다.

| 코드 배열 | CMD 행 송신의 코드 | 코드 9 동작과의 관계 |
|---|---|---|
| `[9, 0]` | `[0, 9]`, `may` | resource_dependency |
| `[미상, 0]` | `[0]`, `may` | **없음(틀림)** |

원인:
- `_row_join`(242–249 행)은 행의 코드를 정수만 모은다. 미상이면 빈 집합을 넣고 까닭을 남기지 않는다.
- 그래서 `_decide` 에는 `CFE_MSG_Init` 의 0 만 남고 `why_unknown` 이 없다.
- `infer.py` 의 `command_codes()` 는 `resolution` 이 `unknown` 이 아니면 값 집합을 완전한 것으로 본다. `codes_compatible()` 이 {0} 과 {9} 를 겹치지 않는다고 보고 쌍을 뺀다(`command_code_excluded_pairs`).
- 행 결합에서 미상이 나오면 그 ID 의 코드를 `unknown` 으로 두든지, 값과 함께 "불완전" 표시를 넘겨 `command_codes()` 가 `None` 을 돌려주게 해야 한다.

### 3.3 실제 빌드에 미치는 영향(탐침)

| 빌드 | 송신 호출 | 위치가 둘 이상인 송신 | 그중 "마지막 쓰기" 규칙 | 행 결합(ID 수, 코드 없는 ID) |
|---|---|---|---|---|
| 개발 | 116 | 3 | 0 | 1 회(22, 0) |
| C1 수정 전 | 55 | 0 | 0 | 1 회(10, 0) |
| C1 수정 뒤 | 55 | 0 | 0 | 1 회(10, 0) |

- 개발 빌드의 위치 여럿인 송신 3 개는 "모든 쓰기" 규칙으로 가므로 누락 ① 과 무관하다.
- 예상: 두 수정 뒤 세 빌드의 출력 변화는 0 행이다. 수정 뒤 실제로 돌려 확인해야 한다. 계획 문서도 "0 행이어도 유효한 결과"라고 적었다.
- 논문에는 "결함을 시험으로 막았고 세 빌드의 결과는 바뀌지 않았다"고 적으면 된다.

### 3.4 수정할 때 볼 곳

- `merge()`: 여러 송신 호출의 기록을 합칠 때 하나라도 `unknown` 이면 `unknown` 이다. 새 "불완전" 표시도 같은 규칙을 따라야 한다.
- `code_check()`(`infer.py`): 관계에 붙는 기록이다. 불완전 표시를 `match` 값에 반영할지 정해야 한다.
- 회귀 시험: 계획 문서 A 절의 통과 기준을 그대로 쓰면 된다. 같은 버퍼에 9 를 쓰고 11 로 덮은 경우(11 로 좁혀짐)는 기존 `snd#tx1`, `snd#tx2` 시험이 이미 다룬다.

## 4. 구현 B: 비교기

### 4.1 지금의 방향 결정이 하는 일

`tool/baselines/compare.py` `sb_module_pairs()`(289–306 행)는 두 API 이름으로 발행자를 정한다.
- 한쪽만 구독 API(`CFE_SB_Subscribe`, `SubscribeEx`, `SubscribeLocal`)이면 다른 쪽을 발행자로 본다.
- 그 밖이면 `tool_unaligned_relations` 로 세고 버린다.

개발 빌드의 앱 사이 SB 의존성 행 341 개(같은 앱 제외)를 API 짝으로 나누면 다음과 같다.

| 처리 | 행 | API 짝(제공 → 사용) |
|---|---|---|
| 방향 맞음 | 78 | `SubscribeEx`→`TransmitMsg` 44, `Subscribe`→`TransmitMsg` 30, `SubscribeEx`→`TransmitBuffer` 3, `SubscribeLocal`→`TransmitMsg` 1 |
| **방향 뒤집힘** | 93 | 구독 안의 보고 송신 → 수신: `Subscribe`+tx→`ReceiveBuffer` 79, `SubscribeEx`+tx→`ReceiveBuffer` 14 |
| **버려짐** | 170 | 일반 송신 → 수신: `TransmitMsg`→`ReceiveBuffer` 73, `TransmitBuffer`→`ReceiveBuffer` 3, `TransmitMsg`→`receive` 1. 구독 → 구독 안의 보고: `SubscribeLocal`→`Subscribe`+tx 40, `SubscribeEx`→`Subscribe`+tx 39, `SubscribeLocal`→`SubscribeEx`+tx 8, `SubscribeEx`→`SubscribeEx`+tx 6 |

- 계획은 E02 하나의 방향 오류를 적었다. 실제로는 보고 송신 행 93 개가 모두 뒤집히고, 일반 송신 → 수신 행 77 개는 아예 비교에 들어가지 않는다.
- 모듈 쌍의 수가 크게 틀리지 않은 것은 같은 쌍이 `구독 → 송신` 행으로도 나오기 때문이다.

### 4.2 고치는 방법: 관계의 `state` 로 방향을 정한다

- 관계 행의 `state` 가 `published` 이면 제공 쪽이 발행자, `subscribed` 이면 사용 쪽이 발행자다.
- 개발 빌드의 의존성 등급 SB 행은 모두 둘 중 하나다(미결정 0).
- association 행 591 개는 `state` 가 없다. 이 방식에서는 등급 제한과 같은 효과로 자연히 빠진다.
- 모듈이 없는 사건이 하나 있다. SBN 의 명령 송신(`sbn_subs.c:46`, 키 6158) → SB 의 `sb_cmd_enable_sub_reporting` trigger 사건이다. 모델 사건이라 `module` 이 없다. 행위자(`CFE_SB`)로 모듈(`sb`)을 정해야 한다. 그러면 이미 있는 `sbn->sb` 쌍에 합쳐진다.
- 계획 문서가 적은 시험 네 경우(일반 송신, 구독 안의 송신, 같은 MID 의 역방향 전제, 방향 미결정)에 "모듈이 없는 모델 사건" 하나를 더 시험해야 한다.

### 4.3 단계별 결과(임시 계산, `sbgraph_tables`, 같은 모듈 쌍 제외)

| 비교 방식 | 도구 | 기준선 | 공통 | 도구 단독 | 기준선 단독 |
|---|---|---|---|---|---|
| 지금(등급 제한 없음, API 이름 방향) | 87 | 50 | 48 | 39 | 2 |
| 등급만 제한(`--level`) | 79 | 50 | 44 | 35 | 6 |
| 등급 제한 + `state` 방향 + 모델 사건의 모듈 | 78 | 50 | 44 | 34 | 6 |

- 등급 제한이 수를 바꾼다. association 만으로 생긴 도구 쌍이 8 개, association 으로만 맞던 기준선 쌍이 4 개다.
- 방향 수정은 수보다 내용을 바꾼다. 등급만 제한하면 2062 쌍 27 개가 모두 거꾸로(`ds->cf`, `sbn->cf` 등) 적힌다.
- `sbgraph`(테이블 없는 SB 그래프)는 기준선 3 쌍, 공통 3 쌍으로 세 방식 모두 같다.

### 4.4 정해야 할 것: 구독 안의 보고를 어느 모듈에 귀속하나

구독 API 안의 보고 송신은 구독을 부른 앱의 task 에서 돈다. 그러나 송신 코드(`CFE_MSG_Init` 과 `TransmitMsg`)는 SB 모듈(`cfe_sb_task.c`)에 있다. 기준선의 모듈 쌍은 코드가 있는 모듈 단위다.

| 귀속 | 도구 | 기준선 | 공통 | 도구 단독 | 기준선 단독 |
|---|---|---|---|---|---|
| 구독을 부른 앱 | 78 | 50 | 44 | 34(2062 만 27) | 6 |
| SB 모듈 | 49 | 50 | 42 | 7 | 8 |

- 앱 귀속에서 도구 단독 34 중 27 은 "앱 X 의 구독 → DS 또는 SBN 수신"이다. SB 귀속이면 이들은 `sb->ds`(기준선에도 있음)와 `sb->sbn` 둘로 접힌다.
- 앱 귀속의 공통 44 가운데 `tbl->ds`, `ds->sbn` 두 쌍은 도구 쪽 근거가 2062 뿐이다. 기준선은 다른 MID 로 이 쌍을 찾았다. 모듈 쌍 단위에서는 서로 다른 메시지가 우연히 맞은 것이다. SB 귀속으로 바꾸면 이 둘이 기준선 단독으로 넘어간다(그래서 8).
- **정함(PI, 2026-12-10)**: 기준선 비교표는 공통 단위인 SB 귀속으로 센다.
  - 7 쌍은 공통 단위에서의 **도구 단독 후보**다. 비교기 수정본에서 다시 내고, 소스로 판독한 뒤 확인 수로 확정한다. 기준선 단독 8 쌍도 같다.
  - 2062 의 27 쌍은 **호출자 추적으로 드러난 MID 2062 관계**로 따로 보고한다. 송신 코드는 SB 에 있다. 분석기가 밝힌 것은 그 송신을 일으킨 앱이다.
  - 표현: "기준선은 TO_LAB → SBN 을 만들 수 없다"가 아니다. 같은 모듈 쌍이 다른 메시지로 이어질 수 있기 때문이다(아래 `tbl->ds`, `ds->sbn` 이 그 예다). 맞는 표현은 "기준선은 TO_LAB 의 구독 호출이 SB 내부의 MID 2062 송신을 일으킨다는 관계를 표현하지 못한다"이다.
  - 계획 문서의 판독 단위 ②(방향 있는 제공 지점·자원·사용 지점)가 이 구분을 담는다.
- 공통 쌍도 MID 단위로 맞는지 봐야 한다. 기준선의 키는 매크로 이름이고 도구의 키는 값이므로, 빌드의 헤더에서 매크로 → 값 표를 만들어야 MID 단위로 비교할 수 있다. 위 두 쌍이 그렇게 하지 않으면 보이지 않는 예다.

### 4.5 함께 볼 것

- `callgraph_visibility` 도 등급 제한 없이 센다. SB 932 행(association 포함), `sb_service` 409, `tbl_service` 182 행은 모듈이 없는 모델 사건이라 `no_module` 이다. 호출 그래프 기준선으로는 서비스 상태 의존을 판정할 수 없다.
- `apistring` 기준선은 개발 빌드에서 `osal_timebase` 2 관계만 낸다(도구 8). `es_app` 은 도구 428, 기준선 0 이다. SB 밖에서 "기준선 대비 추가"를 수로 내면 허수아비 비교로 읽힐 수 있다. 실험 2 에서는 "그 유형을 기준선이 표현하는가"를 먼저 적는 것이 맞다(계획 문서의 방향과 같다).

## 5. 기준선만 찾은 6 쌍(4.3 의 마지막 줄)

| 쌍(발행 → 구독) | 기준선의 근거 | 도구 쪽 사정 | 판단(판독으로 확인할 것) |
|---|---|---|---|
| `ds->hs` | DS 필터 테이블(`ds_filter_tbl.c:134`)의 `CFE_EVS_LONG_EVENT_MSG_MID` 언급을 발행으로 봄 → HS 의 `SubscribeEx`(`hs_app.c:90`, `hs_cmds.c:305`) | 2056 에서 association 만 있음 | 기준선 오인으로 보임. DS 필터 테이블은 DS 가 저장할 메시지 목록이다. 실제 발행자는 EVS 이고 도구는 `evs->hs` 를 찾았다 |
| `to_lab->hs` | TO_LAB 구독 테이블(`to_lab_sub.c:73` 등 3 개 테이블)의 같은 MID 를 발행으로 봄 | 2056 association. 반대 방향 `hs->to_lab`(2221) 은 의존성 | 기준선 오인으로 보임. TO_LAB 테이블은 TO_LAB 이 구독할 목록이다 |
| `hs->es` | HS 메시지 동작 테이블(`hs_mat.c:78`)의 `CFE_ES_CMD_MID` → ES 구독(`cfe_es_task.c:387`) | HS 의 테이블 메시지 송신 `hs#4`(`hs_monitors.c:202`), `hs#10`(`:373`)의 키가 미해결("no bind call on the location"). 기본 테이블에서 구성 판정은 `off` | 도구의 실제 누락(테이블에 든 메시지의 키). 기본 구성에서는 실행 불가로 판정되는 경로다 |
| `hs->tbl` | 같은 테이블(`hs_mat.c:71–118`)의 `CFE_TBL_CMD_MID` → TBL 구독 | 같음 | 같음 |
| `tbl->hk` | TBL 의 `CFE_MSG_Init`(`cfe_tbl_task.c:199`) → HK 복사 테이블 | TBL HK 송신 `tbl#26`(`cfe_tbl_task_cmds.c:93`, 키 2052)과 등록 송신 `tbl#27`(`:112`, 2060)에 행위자가 없다. 명령 처리기가 포인터로 불린다 | 기본값(간접 호출을 따르지 않음, `design.md` 4)의 결과. `follow_resolved_indirect_calls=true` 변형(`variant_indirect`)에서는 행위자 `CFE_TBL` 이 붙고 hk 2, to_lab 4, ds 4 의 의존성 행이 생긴다 |
| `tbl->to_lab` | 같은 송신 → TO_LAB 구독 테이블 3 개 | 같음 | 같음 |

- 6 쌍은 기준선 오인 2, 키 미해결 2, 기본값 2 로 나뉜다. 모두 소스 판독으로 확정해야 한다.
- 행위자 없는 사건은 개발 빌드 133 개이고, 간접 호출 변형에서 116 개로 준다(`STATUS.md` 의 "PSP 와 플랫폼이 만드는 자원의 행위자" 항목). 논문의 알려진 미검출에 이 기본값의 효과를 수로 적을 수 있다. 변형 실행은 관계 2129 → 2197 이다.

## 6. 도구만 찾은 쌍 가운데 2062 가 아닌 7 쌍

| 쌍 | 키 | 발행 지점 → 구독·수신 지점 | 층, 구성 판정 |
|---|---|---|---|
| `evs->hs` | 2056, 2057 | `cfe_evs_utils.c:498`, `:513` → `hs_app.c:90`, `:107`, `hs_cmds.c:305`, `:311`, 수신 `hs_app.c:677` | 코어–앱, 무조건 |
| `sb->sbn` | 2061 | `cfe_sb_task.c:1188` → `sbn_app.c:1473`(`SubscribeLocal`), 수신 `sbn_subs.c:346` | 코어–앱, 무조건 |
| `sbn->sb` | 6158 | `sbn_subs.c:46`, `:55` → `cfe_sb_task.c:206`, 수신 `:104`. 코드 9 송신은 `sb_cmd_enable_sub_reporting` trigger 도 제공(E02 첫 고리) | 코어–앱, 무조건 |
| `sbn->to_lab` | 2299–2303 | `sbn_cmds.c:301`, `:356`, `:430` 등 → `to_lab_app.c:477`, 수신 `:317` | 앱–앱, 무조건 |
| `lc->sc` | 6313 | `lc_custom.c:53` → `sc_app.c:226`, 수신 `:92` | 앱–앱, 무조건 |
| `sch_lab->cf` | 6324, 6325 | `sch_lab_app.c:131` → `cf_app.c:243`, 수신 `:301` | 앱–앱, 가능(`on`) |
| `time->sch_lab` | 6161 | `cfe_time_tone.c:1290` → `sch_lab_app.c:296`, 수신 `:102` | 코어–앱, 무조건 |

- 기준선이 왜 놓쳤는지는 아직 보지 않았다. 판독 과제다. 예를 들어 `evs->hs` 는 기준선이 같은 MID 의 구독은 찾았는데(5 절 첫 줄) EVS 의 발행을 못 찾았다. EVS 가 MID 를 매크로가 아닌 값이나 변수로 넣는지 볼 필요가 있다.
- `sb->sbn`(2061)은 SB 의 "이전 구독 보내기" 응답 경로다. 일반 송신 수준의 관계는 이미 있다. 계획 문서 5 절이 "구현하지 않음"으로 둔 것은 코드 11 명령이 이 송신을 일으키는 고리다.

## 7. 구현 C: 소스 줄이 없는 행

| 층 | 의존성 행 | 양 끝에 줄이 있는 행 | 줄 없는 행 | 판독 단위(중복 제거) |
|---|---|---|---|---|
| 앱–앱 | 250 | 250 | 0 | 250 |
| 코어–앱 | 699 | 110 | 589 | 462 |
| 코어–코어 | 91 | 0 | 91 | 59 |
| 기타 | 6 | 6 | 0 | 6 |
| 합 | 1,046 | 366 | 680 | 777 |

- "줄이 있다"는 사건의 `loc` 에 파일과 줄이 있다는 뜻으로 셌다. 채점기의 정의(행위자·파일·줄)로 다시 세야 한다.
- 판독 단위는 (제공 지점 또는 모델 동작, 자원 유형, 키, 사용 지점 또는 모델 동작)으로 중복을 지운 수다. 계획 문서의 단위 ②에 가깝다.
- 줄 없는 행 680 개는 모두 한쪽만 줄이 없다. 빠진 쪽의 사건 종류(행 기준으로 센 수)는 다음과 같다.

| 줄 없는 쪽 | 행 | 모델의 근거 위치 |
|---|---|---|
| `sb_task_init`(SB 준비) | 356 | `sb.yaml` `performed_in: CFE_SB_AppInit`, `cfe_sb_task.c:130-160` |
| `tbl_task_init`(TBL 준비) | 182 | `tbl.yaml` 의 `performed_in` |
| 코어 기동표의 행(`core:CFE_*:es_core_start`, 다섯 서비스) | 55 | `params.py` 의 `core_entry_evidence`(`target_objtab.h:47-55`), `core_start_function`(`cfe_es_start.c:751-773,775-847`) |
| `sb_cmd_enable_sub_reporting`(보고 켜기 trigger) | 54 | `performed_in: CFE_SB_EnableSubReportingCmd`, `cfe_sb_task.c:294-298` |
| 기동 단계 5 | 29 | `es.yaml` 의 `es_main_start` 단계 근거 |
| 기동 단계 3 | 4 | 같음 |

- 모든 모델 동작에 cFE 근거 범위가 이미 있다. 구현 C 는 이 범위를 판독표에 붙이는 생성기면 된다. 채점기는 "줄 하나" 대신 "근거 범위"를 받도록 입력 형식만 넓히면 된다.
- 표본 설계에 주의할 점: `sb_task_init` 한 동작이 356 행을 만든다. 행 단위로 무작위 추출하면 SB 준비 상태가 과대 표집된다. 단위 ②로 중복을 지운 뒤 뽑거나, 동작별로 층을 나눠야 한다.

## 8. 실험별 판단

| 실험 | 실행 가능성 | 비용과 주의 |
|---|---|---|
| 1. 기준선 대비 추가 발견 판독 | 가능 | 4.4 의 귀속 단위를 먼저 정해야 한다. 판독 대상은 SB 귀속 기준 7 + 8 쌍, 앱 귀속 기준 34 + 6 쌍. 5·6 절에 지점과 1차 원인을 적어 두었다. 공통 쌍의 MID 일치 확인에는 매크로 → 값 표가 필요하다 |
| 2. SB 밖과 앱–코어 의존 | 가능. 논문의 중심이 되어야 한다 | 기존 기준선은 SB 밖을 거의 표현하지 못한다(4.5). "기준선이 표현하는가 / 왜 못하는가"를 유형별로 적는 표가 맞다. 코어–앱 699 행은 판독 단위 462 이고, 그중 SB 준비·TBL 준비·보고 켜기가 대부분이다 |
| 3. 어떤 추론이 발견을 만들었나 | 대부분 기록에 있다 | 1→2단계 증가분의 출처(보고 +279, 단계 5 전제 +102, trigger +6)와 코드로 뺀 쌍(개발 10, C1 6)이 `records/side-effects-20261207/README.md` 에 있다. 규칙을 끄는 실행 옵션은 없다. 같은 입력의 대조가 필요하면 모델 사본에서 `side_effects`, `command_code` 를 지워 돌린다. 모델 사본이 `check_model.py` 를 통과하는지 먼저 본다 |
| 4. 임무 구성에 따른 차이 | 가능. **변형 facts 를 다시 만들어야 한다** | `$RESDEP_WORK/variants/c1-*/V*/facts` 는 2026-12-03 것이고, 2단계 추출기의 facts 와 32 개 중 31 개 파일이 다르다. 이것으로 Pass 4 를 돌리면 행 결합이 0 회로 나온다(최신 facts 는 1 회). `make_variants.py --facts` 로 다시 만든 뒤 `run_c1.py` 를 돌려야 한다 |
| 5. 표본 정밀도 | 가능 | 모집단은 판독 단위 777(층별 250 / 462 / 59 / 6). 2062 무리와 `sb_task_init` 무리가 크므로 동작별 층을 둔다. C 가 끝나야 코어–코어 층을 판독할 수 있다 |

## 9. 계획 문서와 다르게 보는 점

1. 판독표의 사례 구분은 "사례 연구 / 그 밖" 두 값으로 둔다. 문서의 "개발 중 사용한 사례 여부" 칸 대신이다.
2. 비교기 결함은 문서가 적은 것(E02 방향)보다 넓다. 보고 송신 행 93 개가 뒤집히고 일반 송신 → 수신 행 77 개가 비교에서 빠진다(4.1).
3. 2062 의 귀속 단위를 정해야 했다(4.4). 정하지 않으면 "도구 단독"의 수가 34 와 7 사이에서 바뀐다. PI 가 SB 귀속(공통 단위)으로 정했고, 27 쌍은 호출자 추적의 결과로 따로 보고한다.
4. 실험 4 의 변형 facts 가 오래됐다(8 절).
5. 사례 연구로 쓸 E 사례가 v7.0.1 에서도 해당하는지 확인하는 일이 문서에 없다. 사례를 정리할 때 함께 한다.
6. EVS·TIME 확장은 실험 2 결과를 본 뒤 정한다. SB 밖의 의존이 충분히 서면 하지 않는다.

## 10. 권하는 순서와 완료 기준

| 순서 | 일 | 완료 기준 |
|---|---|---|
| 1 | 구현 A 두 건 | 계획 문서 A 절 시험 통과. 세 빌드 재실행, 출력 변화 기록(예상 0 행) |
| 2 | 구현 B | 시험 다섯 경우(4.2) 통과. 지금 / 등급만 / 등급·방향의 세 결과를 나란히 산출. 귀속 단위 둘을 모두 산출 |
| 3 | 실험 1 | 양쪽 단독 쌍의 확인·기각·미결과 이유. 5 절의 1차 판단을 소스로 확정 |
| 4 | 구현 C, 실험 2 | 유형 / 적용 기준선 / 빠진 이유 / 확인 수 / 대표 코드 표 |
| 5 | 실험 5 | 단위 ②의 층별 모집단, 시드, 표본 판정, 정밀도와 범위 |
| 6 | 변형 facts 재생성, 실험 4 | 변형별 호출 조건, 이름, 제공자 유무, 등급 표 |
| 7 | 실험 3 정리 | 기존 기록으로 규칙별 효과 표. 필요할 때만 모델 사본 대조 |

## 부록 A. 명령 코드 누락 재현 입력

`tool/` 에서 실행한다. 시험 도구를 그대로 쓴다.

```python
import sys
sys.dont_write_bytecode = True
sys.path[:0] = ["tests/resdep", "."]
from fixture import ADDR, ARRAY, GUARD, I, LOAD, OUT, S, UNKNOWN, PHI, Case, Mod, core_module
import test_command_code as t

def base():
    """코드 9 일 때만 EnableCmd 를 부르는 서비스(test_command_code.build 의 SVC 와 같다)."""
    c = Case(t.MODEL)
    svc = c.add(core_module("svc", "CFE_SVC", "SVC_Main"), kind="core")
    svc.fn("Dispatch").fn("EnableCmd").fn("ResetCmd")
    svc.api("SVC_Main", "CFE_SB_CreatePipe", {0: ADDR("@SVC_Pipe"), 2: S("SVC_PIPE")}, id="svc#pipe")
    pipe = LOAD("@SVC_Pipe", frm=[OUT("svc#pipe")])
    svc.api("SVC_Main", "SUB", {0: I(t.CMD), 1: pipe}, id="svc#sub1")
    svc.api("SVC_Main", "CFE_SB_ReceiveBuffer", {0: ADDR("local:SVC_Main:Buf"), 1: pipe}, id="svc#recv")
    svc.call("SVC_Main", "Dispatch")
    code = LOAD("local:Dispatch:Fc", frm=[{"passed_to": "GET_CODE", "arg": 1,
                                           "site": {"file": "x.c", "line": 40, "col": 1}}], bits=16)
    svc.call("Dispatch", "EnableCmd", guards=[GUARD(code, "eq", I(9), switch=True)])
    return c

# 누락 ①: 버퍼 A(코드 9), B(코드 11), 송신 인자 PHI(A, B)
c = base(); m = c.add(Mod("two")); m.fn("TWO_Main")
a, b = ADDR("local:TWO_Main:A"), ADDR("local:TWO_Main:B")
t.api_at(m, "TWO_Main", "CFE_MSG_Init", {0: a, 1: I(t.CMD)}, 10, "two#initA")
t.set_code(m, "TWO_Main", a, I(9), 11)
t.api_at(m, "TWO_Main", "CFE_MSG_Init", {0: b, 1: I(t.CMD)}, 12, "two#initB")
t.set_code(m, "TWO_Main", b, I(11), 13)
t.api_at(m, "TWO_Main", "CFE_SB_TransmitMsg", {0: PHI(a, b)}, 14, "two#tx")
c.app("two", "TWO_Main", "TWO")
out = c.run()   # two#tx 의 command_code: [11] must, trigger 와의 관계 없음

# 누락 ②: test_command_code.build 의 ROW 앱에서 ROW_Codes 를 ARRAY(2, UNKNOWN("not constant"), I(0, 16)) 로
#          row#tx/k0(키 CMD)의 command_code: [0] may, trigger 와의 관계 없음
```

## 부록 B. 실제 빌드 탐침

- `resdep.commands.CommandCodes._decide` 와 `_row_join` 을 감싸 원래 함수를 부른 뒤 다음을 센다. 그다음 `python3 -m resdep resolve` 의 진입점(`resdep.cli.main`)을 그대로 실행한다.
  - 메시지 위치(`pairs` 의 위치 id)가 둘 이상인 송신과, 그중 규칙이 `last_write_before_the_send` 인 것.
  - 행 결합 결과에서 코드 집합이 빈 ID.
- 입력:
  - 개발 빌드: `$RESDEP_WORK/run/feas/facts`.
  - C1: `$RESDEP_WORK/run/feas-c1-{pre,post}/facts`. 인자는 `targets/c1-bpxfer-*/target.yaml` 의 `analysis_params` 를 `--param` 으로 넘긴다.
- 탐침 실행의 `events.jsonl` sha256 은 기록과 같다(개발 `14ef99da…`, C1 수정 전 `6350bc67…`, 수정 뒤 `77fd8fde…`).
