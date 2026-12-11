# CS 공유 키 검출 마감 기록 2026-12-06

`tool/scripts/run_dev.sh --records records/cs-close-20261206` 가 쓴 개발 대상의 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/final`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 같은 코드로 다른 작업 디렉터리에서 한 번 더 돌렸다. 추출기 바이너리가 같게 빌드되었고, 시험 수가 같고, facts·사건·관계·same_actor·unprovided 파일이 바이트까지 같다. 달라지는 것은 경로와 시간이 든 파일(`run.json`, `report.md`, `resolve.txt`, 기준선 요약, `compare.json` 따위)뿐이다.

이 디렉터리에 더 둔 것:

- `c1-pre/`, `c1-post/`: 보류 대상 C1 의 두 빌드를 이번 도구로 돌린 요약(`counts.json`, `params.json`, `sha256.tsv`, `times.tsv`). 명령은 같고 `RESDEP_TARGET` 만 다르다.
- `controls.tsv`: 대조 실험 셋의 수.
- `c1_compare.tsv`: C1 의 두 빌드를 도구 세 판(`92c80ef`, `26684b2`, 이번)으로 돌린 수.

앞 기록 `../cs-detect-20261204/`(CS 검출 1단계, 커밋 `26684b2`)와 견준다.

## 목표와 결과

목표는 SAMPLE_APP 이 등록한 테이블(`sample_app.c:188`, 이름 `SAMPLE_APP.ExampleTable`)과 CS 가 그 테이블을 공유하는 호출(`cs_compute.c:222`, 사건 `cs#45`)을 잇는 관계였다. 소스의 근거 사슬은 `../cs-followup-20261204/source-witness.md` 에 있다.

- **찾지 못했다.** PI 가 CS 검출을 여기서 닫았다. 건전한 기본 설정에서 `cs#45` 의 키는 없다(`resolution: unknown`). SAMPLE_APP → CS 관계도 없다.
- 표시한 설정 `--member-extent-unsummarised applied` 에서도 찾지 못한다. 이번 도구로 다시 돌렸다. 사건·관계·same_actor·unprovided 가 기본 설정과 바이트까지 같다. CS 에는 멤버 범위 가정이 한 번도 쓰이지 않는다(`not_applied`: `addresses into the variable are kept in memory` 2).
- 채점기(`eval/score_relations.py`, `../cs-followup-20261204/annotations.jsonl`): 거짓 음성 1, 재현율 0/1, 사건 없는 주석 1. 위치가 있는 예측은 180 이다.
- CS 에 닿으려고 규칙을 더하지 않는다(PI 결정).

막는 것은 갱신 콜백 호출 `cs_table_processing.c:252`(`tw->UpdateHandler(tw)`)이 묶이지 않는 것이다. 이 호출이 묶여야 처리기가 결과 행에 옮긴 이름이 공유 호출에 닿는다. 지금 `facts/cs.json` 의 까닭은 `writers_of_unknown_extent` 1 과 `writes_not_placed` 1 이다. 사슬은 `docs/design.md` 5 절에 있다. 뒤의 고리는 앞의 고리를 진단 빌드(저장소 밖)로 건너뛰어야 보인다.

1. HK 패킷의 송신 `CFE_SB_TransmitMsg(CFE_MSG_PTR(CS_AppData.HkPacket.TelemetryHeader), true)`(`cs_cmds.c:52`)에서 메시지 크기 칸을 보이지 못한다. 그 칸을 `memset(&CS_AppData, 0, sizeof(CS_AppData))`(`cs_app.c:168`)도 쓴다. 바로 앞의 `CFE_SB_TimeStampMsg`(`cs_cmds.c:51`)는 크기 칸을 쓰지 않는다. 그 함수는 `CFE_MSG_SetMsgTime` 만 부르고(`cfe_sb_util.c:120-123`), 그 함수는 2차 머리말의 시각만 쓴다(`cfe_msg_sechdr_time.c:60-65`). 한계는 도구 쪽이다. 요약이 읽기와 쓰기를 나누지 않아, 그 함수가 크기 칸을 쓰지 않는다는 것을 보이지 못한다. 초기값 표의 행은 HK 패킷 안 칸의 주소를 담는다(`cs_init.c:107-162`). 그 주소를 거친 쓰기(`*tw->GlobalState = ...`)는 자리를 정하지 못한다.
2. `CFE_SB_TransmitMsg` 안에서 `CFE_SB_TransmitTxn_Init` 이 지역 객체의 주소를 그 객체 안에 담는다(`cfe_sb_priv.c:536-548`, `969-971`). 그래서 받은 주소를 넘기는 함수로 본다.
3. `CFE_SB_MessageTxn_GetEventDetails` 가 그 주소를 매개변수로 받은 버퍼에 서식화한다(`cfe_sb_priv.c:733`). 규칙 G3 은 함수 자신의 지역 버퍼만 받는다.
4. `CFE_TBL_Load(tw->DefHandle, CFE_TBL_SRC_ADDRESS, tw->DefaultDefinitionPtr)`(`cs_table_processing.c:832`)의 복사 길이를 모른다.
5. 행에서 읽은 포인터를 거친 8 비트 읽기 `PreviousState = *tw->GlobalState`(`cs_table_processing.c:509`)가 담긴 처리기 주소를 읽을 수 있다. 그래서 묶음이 정해지지 않는다(`not_settled`).
6. 마감 고침 뒤에는 `&CS_AppData.OSCodeSeg`(`cs_init.c:119`)가 표 `Tbl` 의 끝 다음 주소로도 세어진다. 그래서 `Tbl` 이 주소가 담긴 멤버가 되고, 버린 색인에서도 `:252` 가 묶이지 않는다.

## 단계별로 한 것

**1단계** (`26684b2`, `../cs-detect-20261204/`). 행 복사의 필드 거리, 간접 호출의 매개변수 묶음(P1), 포인터 칸, "테이블 내용은 기본 이미지" 가정의 기록을 넣었다. 묶음 규칙의 기본값은 `exact` 로 정했다(PI 결정. `module` 은 선택 인자로 남았다). `cs#4`·`cs#5`·`cs#10`·`cs#12`·`cs#14` 의 키가 결과 테이블 이름(`CS.Res*Tbl`)이 되었다. `:252` 는 묶이지 않았다.

**2단계** (`d5933b8` 에 든 앞부분). PI 결정 D1–D3 과 `key_at` 을 넣었다. D1 은 받는 쪽 행 고정이다. `p->fn(p)` 에서 `p` 를 처리기 칸이 그 함수를 가질 수 있는 행으로 고정한다. D2 는 빌드의 닫힌 세계다. 빌드의 다른 모듈이 정의하지도 참조하지도 않는 외부 기호는 그 모듈 안의 것으로 본다(`build_symbols.json`). D3 은 멤버 범위 가정이다. 다른 모듈의 함수가 멤버 X 의 주소를 받으면 X 에만 닿는다고 보고, `run.json` 의 가정으로 적는다. `key_at` 은 쓴 호출의 키를 고정한 행에서 읽는다. 결과: 기본 설정에서 `:252` 는 묶이지 않았다. D2 로 ES 의 `cfe_es_backgroundtask.c:164` 가 묶였다. 빌드 전체에서 묶인 간접 호출은 지금도 이것 하나다. 그때 `applied` 설정에서는 `cs#45` 가 `SAMPLE_APP.ExampleTable`(`may`)로 나왔다. 뒤 단계에서 건전성의 빈 곳(E2 따위)을 메우자 `applied` 에서도 나오지 않게 되었다.

**2b 단계** (`d5933b8`). E2: 피호출 함수가 받은 바이트에서 읽은 포인터를 따라간다(건전성의 빈 곳). E1: 받은 주소를 정수로 찍기만 하는 함수는 그 주소로 쓰지 않는다고 본다(PI 결정. 찍기 함수는 지금 `evs.yaml`, `es.yaml`, `osal.yaml` 의 `print_functions` 다섯이다). E3: 닫힌 세계가 실행 중 이름으로 찾는 것을 보지 못한다는 가정을 적는다. 결과: `CFE_SB_CreatePipe` 가 막던 것이 풀렸다. 다음 막는 것은 `cs_cmds.c:52` 의 `CFE_SB_TransmitMsg` 였다.

**2c 단계** (`a5fc88f`). PI 결정 G1–G5 를 넣었다. G1: 자리를 정하지 못한 16 비트 이상의 읽기는 포인터 칸의 주소를 읽지 않는다(C11 6.5p7). G2: 메시지 크기로 정하는 복사(`sb.yaml` 의 `message_size`). G3: 버퍼로 서식화한 정수 변환(`libc.yaml` 의 `snprintf`). G4: 받은 값을 종류대로 따라간다(포인터만큼 넓은 정수는 주소일 수 있다). G5: 코드가 빌드에 없는 함수의 크기 인자(`extent_arg`). G6 은 검증이 찾은 결함의 고침이다. 결과: 위 사슬의 1–5 가 남았다. 관계는 바뀌지 않았다.

**마감** (`81d4982` 와 그 뒤 고침). 검증이 fixture 로만 드러낸 결함 넷을 고쳤다. 칸의 형과 맞지 않는 구조체 겹쳐 보기, 배열 끝 다음 주소의 보관, 다시 읽은 포인터를 거친 포인터 읽기, 비트 필드 읽기(문자 읽기로 본다)다. PI 가 CS 검출을 닫았다. 사슬의 6 이 여기서 생겼다. 관계는 바뀌지 않았다.

**점검 답** (이번, 커밋 전 작업 트리). 점검 넷(임의 설정, 논리의 비약, 과적합, 대조 실험)과 그 종합, 반론 검토가 끝난 뒤 PI 가 H1–H7 로 답했다.

- H1: 메모리에서 다시 읽은 포인터를 바이트 거리로 움직여 쓰면, 그 멤버를 담은 변수 어디에나 닿을 수 있다고 본다. 객체를 모르는 포인터 모두에 쓴다(보수적인 쪽). 움직인 포인터나 그 정수를 메모리에 저장한 모듈에서는 객체를 모르는 포인터를 거친 쓰기를 모두 이렇게 센다. 메모리, 매개변수, 호출의 결과에서 온 포인터만큼 넓은 정수는 모두 포인터의 정수일 수 있다고 본다. D3 의 범위를 모르는 쓰기도 멤버 X 를 뺀 변수 전체에 남긴다. PI 의 기준은 "관계가 하나라도 바뀌면 멈춘다"였다. 개발 대상과 C1 의 두 빌드에서 관계가 바뀌지 않아 넣었다. `moved_by_bytes` 는 개발 대상 809, C1 의 빌드마다 658 이다.
- H2, H3: 쓰인 대로 둔다. 문서에 열린 한계로 적혀 있다.
- H4: "기본 이미지가 없는 테이블은 프로그램이 쓴 것을 내용으로 본다"는 조항(1단계에서 들어옴)을 뺐다. 개발 대상과 C1 에서 0 번 쓰였다. 테이블의 내용은 기본 이미지뿐이다.
- H5: `__func__` 같은 컴파일러가 만든 함수 이름 문자열도 닫힌 세계의 문자열 훑기에서 센다. OSAL 의 `named_by_strings` 0 → 51 이고, `es#4`·`es#5` 의 조건만 바뀌었다.
- H6: 문자열 훑기의 이름 길이 한계를 없앴다. 개수 한계(초기값마다 65536)에 닿으면 그 모듈이 이름 댈 수 있는 정의를 모두 이름 붙은 것으로 보고 닿은 수를 센다. 닿은 수는 0 이다.
- H7: 추출기의 모든 수 한계를 값과 닿은 수로 적는다(`extract_run.json` 의 `limits` 24 개와 `reach_limits` 6 개). 닿은 것은 `store_gap_blocks`(개발 대상 3, C1 의 빌드마다 4)와 `reach_widen`(개발 대상 15, C1 13)이다. `reach_widen` 으로 잘린 요약(개발 대상 22, C1 23)에는 `lo_hi_partial` 을 붙인다. `reach_calls` 는 64 → 128 로 올렸다. 출력이 같고 128 에는 닿지 않는다. 그 밖에 실제 코드로 확인되지 않은 규칙(아래), 표 꼴의 한계와 그 fixture, 모델 목록의 선택 기준(`model/README.md`), `variants.yaml` 의 V_CS_EMPTY 글을 고쳤다.
- 반론 검토가 남긴 사실 고침(A1–A13)은 `docs/design.md`, `model/`, `variants.yaml`, `tool/resdep/resolve.py` 의 글에 넣었다. A8(이 상태 글)과 A14(C1 의 사건 차이)는 이 기록에서 했다.
- 검증이 두 번 돌았다. 첫째 검증이 찾은 결함 넷(움직인 포인터를 저장했다 다시 읽는 것, H1 아래의 D3 쓰는 이, `lo_hi_partial` 의 전달, 기록되지 않던 한계 일곱)을 고쳤다. 각 고침에는 고치기 전 도구에서 실패하는 시험이 있다. 둘째 검증은 둘을 더 찾았다. lead 결정에 따라 둘 다 고쳤다(아래 "둘째 검증 뒤에 고친 것").

## 그대로인 것

1단계 기록과 견준다.

- 사건 1706, 관계 1733(resource_dependency 826, association 781, unknown 126, required_candidate 0). 관계를 (제공, 사용, 자원 유형, 키, 상태)로 맞추면 모두 같고 등급도 같다. 더해지거나 빠진 관계는 없다.
- 풀지 못한 키 188, same_actor 854, 키 없는 행 11. unprovided 90 은 파일이 바이트까지 같다.
- 구성 조건 판정: 사건은 켜짐 85, 꺼짐 69, 일부 2, 판단 못 함 2, 조건 없음 1548 이다. 관계의 상태별 수도 같다.
- LC, SC, SB 의 사건은 1단계와 같다. 2단계·2b 단계에서 좁혔던 쓰기(`lc_app.c:284`, `sc_app.c:193`, `cfe_sb_init.c:52`)가 H1 로 다시 넓어져 1단계와 같아졌다.

## 달라진 것

- **사건 324 개가 바뀌었다.** 키가 바뀐 것은 `cs#40` 의 대안 순서뿐이다.
  - HS 101(조건 82, `resource.counts` 74, `activity.other_writers` 19), TO_LAB 86(`resource.counts` 82, `unresolved_parts` 37, 조건 4), DS 80(조건 76, `resource.counts` 62): `CFE_SB_CreatePipe` 의 쓰기가 파이프 ID 멤버로 좁아졌다(E1, D3. `hs_app.c:372`, `to_lab_app.c:215`, `ds_app.c:209`). 그 전역의 다른 멤버를 읽는 곳에서 약한 쓰는 이가 빠졌다.
  - HK 34(조건 19, `resource.counts` 30), MM 3(`resource.counts` 3): HK 패킷에 대한 `CFE_MSG_Init`·`CFE_SB_TimeStampMsg` 의 쓰기가 그 멤버로 좁아졌다(D3).
  - CS 14. `cs#16`·`cs#16+also0` 은 조건만 바뀐다. 행 복사의 행 고정(`copy_rows_pinned`)으로 `Tbl[4].ResAddr` 가 `INIT[4].ResAddr`(NULL, `cs_init.c:146-157`)만 읽는다. `cs#40/k0`–`k3` 은 대안의 순서가 바뀐다(키 집합은 같다). `cs#41`, `cs#43`–`cs#48`, `cs#48+also0` 여덟은 까닭 글만 바뀐다. `handle written by (indirect)` 와 `CS.ResEepromTbl`·`CS.ResMemoryTbl` 의 이미지 이름이 빠졌다(`key_at` 과 행 4 고정, `cs_utils.h:683`).
  - ES 6(`es#4`–`es#7`, `es#37`, `es#42`): 조건만 바뀐다. 닫힌 세계(D2)로 `cfe_es_backgroundtask.c:164` 가 묶여 그 인자가 작업 표의 값이 되었다(`cfe_es_backgroundtask.c:75-95`). `es#4`·`es#5` 는 H5 로 한 번 더 바뀌었다.
- 관계 113 행은 등급과 키 밖의 필드만 바뀐다. HS 가 낀 105 행의 `activity.other_writers`(위의 좁아진 쓰기)와, CS 가 사용 쪽인 unknown 8 행의 `why_unknown` 글이다.
- same_actor 15 행(서로 다른 쌍 12)은 `cs#40` 의 대안 번호가 바뀌어 다른 번호로 나온다. 키 집합은 같다.
- `unresolved.tsv`: 결과 테이블의 "no default table image" 까닭이 32 → 8 이다(`CS.ResTablesTbl` 4, `CS.ResAppTbl` 4. `key_at` 과 행 고정). `table of cs#5: handle written by (indirect)` 는 8 → 0 이다. 실행 중 값 까닭은 597 → 560 이다(TO_LAB 37).
- 한계(`bounds.tsv`): 추출기 `guard_depth` 에 닿은 수 173 → 225. ES 25 → 75(2단계에서 55, 점검 답 고침에서 75), CS 41 → 43(2단계)이다. Pass 4 의 `weak_sources_dropped` 는 364 → 246 이다(약한 쓰는 이 자체가 줄었다). 조건 쪽은 `guard_depth` 로 잘린 호출 72 → 75, 잘린 조건 96 → 103, 조건에서 뺀 약한 원천 117 → 62 이다.
- 간접 호출(`extract_run.json` 의 `rule_counts`): 93 곳 가운데 묶인 것 1(ES `cfe_es_backgroundtask.c:164`)이다. 1단계는 0 이었다.
  - 묶지 못한 까닭(한 곳에 여럿일 수 있음): 값이 함수가 아님 61, 묶을 수 있는 대상이 없음 19(1단계 6), 놓지 못한 쓰기 19(새 까닭), 다른 모듈의 호출자 14(1단계 30. 닫힌 세계), 범위를 모르는 쓰기 10.
  - 주소가 샘 18 → 40, 묶지 않은 호출이 닿음 2 → 22, 정의가 없는 대상 4 → 5 다. 2단계부터 샘 판정에 더한 규칙이 더 많은 함수를 샌 것으로 본다. 요약이 완전하지 않은 다른 모듈 함수에 넘긴 주소, 받은 바이트에서 읽은 포인터, 링크 때 바뀔 수 있는 함수 따위다. 늘어난 곳을 하나씩 소스와 맞추지는 않았다.
- 가정 기록(`run.json` 의 `assumptions`): 1단계의 `table_contents_are_the_default_image` 하나에 `member_extent_of_calls_to_other_modules`, `c_type_rule_for_reads_not_placed`, `closed_world_does_not_see_names_looked_up_at_run_time` 이 더해졌다.
- 새 수: `member_extent`(가정을 쓴 호출 12, 찍기만 하는 변환이 쓰인 것 5, H1 로 넓힌 것 3), `closed_world`(외부 정의 2318 가운데 내부로 본 것 1623, 그것으로 정해진 것 51, 문자열이 이름을 댄 것 215), `type_rule`(0), `unplaced_writes`(놓지 못한 쓰기 1043, 그 가운데 `moved_by_bytes` 809, 움직인 포인터의 저장 132).
- 모델: `evs.yaml`(새 파일)과 `es.yaml`·`osal.yaml` 의 `print_functions`, `libc.yaml`(새 파일, `snprintf`·`strlen`), `sb.yaml` 의 `message_size`, `extent_arg`(`OS_QueuePut`·`OS_QueueGet`·`CFE_MSG_Init`).
- 매개변수(`params.json`): `member_extent_unsummarised: not_applied` 가 더해졌다.
- 시험: 실행 267 → 328, 건너뜀 1(추출기 34 → 88, resdep 209 → 216, 기준선 23, facts 형식 1).
- 추출기 시간(`counts.json` 의 `extractor.wall_seconds`): 0.38 → 1.45 초.

## 실제 코드로 확인되지 않은 규칙

아래 규칙은 CS 작업에서 더한 것이다. 첫 두 항목의 규칙은 개발 대상(77 모듈)과 C1 의 두 빌드(35 모듈)에서 CS 에서만 돌았거나 한 번도 돌지 않았다. fixture 로만 시험했다. 뒤의 두 항목의 규칙은 실제 코드에서 돌았다. 그러나 돌았다는 것이 맞다는 증거는 아니다. 어느 것도 실제 코드로 확인된 것으로 읽지 않는다(`docs/design.md` 7 절).

- CS 에서만 돈 것(개발 대상. C1 에서는 0. fixture 로만 시험했고 실제 코드로 확인되지 않았다): 행 복사의 행 고정 `copy_rows_pinned` 51, 쓴 호출의 키 `api_out_key_at` 40, `cell: "may"` 쓰기 123. 모두 `facts/cs.json` 에만 있다. `cs#40` 의 키 넷은 그대로이고, 사건에 `cell_may_writers` 가 붙은 것은 없다.
- 세 빌드 모두 0 번인 것: 받는 쪽 행 고정(`receiver_selected`, `receiver_pinned`, `receiver_not_pinned`), `alternatives_set_aside`, `escapes_by_pointer_distance`, `not_settled`, `deref_cells_generalised`, `views_not_reconciled`, G1(`type_rule.reads`, `discarded_pass_reads`), G2(`applied_with_message_size`), G3(`applied_with_formatted_conversions`. 빌드 전체에서 받은 것 0, 받지 않은 것 2), G5(크기 때문에 가정을 쓰지 않은 것), 다른 적재 경로(`events_with_other_load_paths`). 뺀 조항(H4)도 0 번이었다.
- 실제 코드에서 돌았으나 관계를 바꾸지 않은 것(위 둘과 달리 출력을 바꾼다): H1(`moved_by_bytes` 개발 대상 809, C1 658). 묶음은 바뀌지 않았다. 넓힌 쓰기로 마감 커밋(`81d4982`)과 견주어 개발 대상의 사건 53 개(LC 38, SC 12, SB 3)는 조건과 수가, C1 의 사건 3 개(`sb#20`, `sb#21`, `sb#21+also0`)는 조건만 달라졌다.
- CS 밖에서 쓰인 것(견줌): 멤버 범위 가정(D3)과 찍기만 하는 변환(E1)은 개발 대상의 12 호출(10 모듈), C1 의 5 호출(5 모듈)에 쓰였다. 모두 변수의 시작(멤버 0)이다. 쓰였다는 것이 맞다는 증거는 아니다. 묶음(P1)은 두 대상 모두 ES 의 것 하나다(개발 대상 `cfe_es_backgroundtask.c:164`, C1 `cfe_es_backgroundtask.c:134`). 행 복사의 필드 거리(1단계)는 C1 에서 BP↔CF 의 `sb_route` 관계 18 개를 더 냈다(아래).

## 대조 실험

두 통제는 PI 가 고른 것이다(`targets/cfs-v7.0.1-native_std-cpu1/variants.yaml`). 지금의 `variants.yaml` 로 `tool/scripts/make_variants.py` 를 돌려 V0, V_CS_EMPTY, V_CS_ELSEWHERE 를 다시 만들었다. 해시 목록은 `variants.sha256` 과 같다. 셋을 이번 도구와 1단계 도구(`26684b2`)로 기본 설정에서 돌렸다(`controls.tsv`).

- V0 은 각 도구의 개발 실행과 같다. 다른 것은 경로, 시간, `modules.json` 의 sha256 이다(V0 의 목록에는 `variant` 항목이 더 있다).
- 두 통제 모두 바뀐 facts 는 고친 테이블 모듈의 것뿐이다. 사건, 관계, same_actor, unprovided, `contexts.json`, `rows_without_key.jsonl`, 코드 모듈의 facts, `build_symbols.json` 은 두 도구 모두 V0 과 바이트까지 같다. `cs#45` 는 `unknown` 이고 SAMPLE_APP 과 CS·MD 사이의 관계는 0 이다.

| 변형 | 바꾼 것 | 실제 CS 에서 기대하는 것 | 관찰(두 도구 같음) | 판별했나 |
|---|---|---|---|---|
| V_CS_EMPTY | CS Tables 정의 이미지 0 행의 State 를 DISABLED → EMPTY. 이름은 그대로 | 공유하지 않는다. 검증이 실패해 적재가 실패하고 CS 는 모든 행이 EMPTY 인 내장 표로 돈다. 기본 이미지 가정을 지키고 행 상태 검사를 따르지 않는 분석은 관계를 낸다(그 가정이 만든 거짓 양성) | facts `tables/cs_tablestbl.json` 의 0 행 State 2 → 0 만 바뀐다. 관계 없음 | 아니다 |
| V_CS_ELSEWHERE | 0 행을 비우고 이름을 MD 체류 표 1 의 항목 1 기호 이름으로 옮김 | 공유하지 않는다. 결과 표가 비고 CS 는 `CFE_TBL_Share` 를 부르지 않는다 | facts `tables/cs_tablestbl.json`, `tables/md_dw01.json` 만 바뀐다. 관계 없음 | 아니다 |

왜 판별하지 못하는가:

- V0 에도 관계가 없다. 그래서 V_CS_EMPTY 에서 가정의 거짓 양성이 나타날 수 없다.
  - `cs#45` 의 까닭은 결과 표의 읽기(`no default table image named CS.ResTablesTbl`)에서 멈춘다. 통제가 바꾼 정의 이미지를 읽는 사건은 0 이다. 이 통제를 가정의 증거로 세지 않는다.
  - 이 통제의 결과는 행 상태 검사에도 걸린다. 결과 행으로의 복사(`cs_table_processing.c:688-696`)가 행 상태 검사(`:655-697`) 안에 있다.
  - 가정만 따로 보려면 다른 변형이 필요하다. 0 행은 DISABLED 와 이름을 두고 다른 행을 무효로 만든다(CS 를 다시 열 때).
- V_CS_ELSEWHERE 는 기대대로 관계가 없다. 그러나 V0 에도 없으므로 판별 시험이 아니다. MD 의 `OS_SymbolLookup`(`md_utils.c:214`)은 모델에 없다. 그래서 facts 에 인자 없는 호출로만 남고 사건이 되지 않는다. 이름은 MD 이미지의 초기값에만 있다. 이름에 `.` 이 있어 닫힌 세계의 문자열 훑기가 식별자로 보지 않는다(`build_symbols.json` 이 같다).
- V_CS_ELSEWHERE 에서 IR 의 형이 바뀌었다. clang 은 `MD_Default_Dwell1_Tbl` 을 이름 없는 구조체(4 바이트 `undef` 채움과 묶인 25 원소)로, `CS_TablesTable` 을 `[24 x ...] zeroinitializer` 로 냈다. facts 는 디버그 정보로 같은 꼴을 낸다(크기 2040, 필드 셋, 원소 25).
- 문자열 `SAMPLE_APP.ExampleTable` 의 다른 쓰임(SAMPLE_APP 이 자기 테이블에 부르는 `CFE_TBL_GetInfo`, `sample_app_cmds.c:119` → `sample_app_utils.c:65`. 테이블 파일 머리말)은 같은 앱 안의 행만 낸다(same_actor 8 행, 모두 SAMPLE_APP → SAMPLE_APP). 세 변형과 두 도구에서 같다.

## 보류 대상 C1

C1 의 두 빌드(`targets/c1-bpxfer-pre-1df262a-tx`, `targets/c1-bpxfer-post-1df262a-tx`)를 도구 세 판으로 다시 돌렸다(`c1_compare.tsv`). V0 만이다. 옛 도구는 그 판의 소스(`git archive`)와 모델, 대상의 시작 스크립트와 `analysis_params` 로 돌렸다. 옛 두 판의 이번 실행은 점검 때의 실행과 facts·출력이 바이트까지 같다.

| 빌드 | 도구 | 사건 | 관계 | rd | assoc | req | unknown | same_actor | unprovided |
|---|---|---|---|---|---|---|---|---|---|
| 수정 전 | `92c80ef` | 714 | 447 | 263 | 104 | 2 | 78 | 211 | 63 |
| 수정 전 | `26684b2` | 714 | 465 | 267 | 118 | 2 | 78 | 209 | 61 |
| 수정 전 | 이번 | 714 | 465 | 267 | 118 | 2 | 78 | 209 | 61 |
| 수정 뒤 | `92c80ef` | 714 | 447 | 265 | 104 | 0 | 78 | 211 | 63 |
| 수정 뒤 | `26684b2` | 714 | 465 | 269 | 118 | 0 | 78 | 209 | 61 |
| 수정 뒤 | 이번 | 714 | 465 | 269 | 118 | 0 | 78 | 209 | 61 |

- 두 빌드는 같은 차이를 보인다. 중심 결과는 그대로다. BP 의 생성(`bp_flow.c:132`) → CF 의 조회, 키 `BP0_tsem`·`BP1_tsem`, 켜짐이다. 수정 전 빌드는 required_candidate(`cf_cfdp.c:993`), 수정 뒤 빌드는 resource_dependency(`cf_cfdp.c:1003`)다.
- `92c80ef` → `26684b2`(1단계의 행 복사 필드 거리): 관계 447 → 465 다. 더해진 18 개는 모두 BP↔CF 의 `sb_route` 다(association 14, resource_dependency 4. 키 2090 이 12, 6186 이 6). 빠진 관계는 없다. unprovided 63 → 61 은 CF 의 두 행(`cf_cfdp_sbintf.c:159` 의 송신, `:186` 의 수신)에 제공자가 생긴 것이다. 사건은 18 개가 바뀐다(BP 17, OSAL 1).
  - **BP 키 고침.** BP 사건 8 개의 키가 `'CFDP'` 에서 2090(6 개)과 6186(2 개)으로 바뀌었다. 옛 키는 흐름 표 행의 첫 필드 `Name = "CFDP"`(`bp_flowtable.c:47`)를 읽은 것이라 틀렸다. 행은 `memcpy(&FlowPtr->Config, StagingEntryPtr, sizeof(BP_FlowTblEntry_t))`(`bp_flow.c:635`)로 복사된다. 새 키는 `PktTbl` 의 메시지 ID 0x082a(= 2090, `bp_flowtable.c:58`)와 `RecvStreamId` 0x182a(= 6186, `:59`)다. CF 쪽은 `cf_def_config.c:36-37`(0x182a, 0x082a)이다. 소스와 맞는다.
  - BP 의 `bp#24`·`bp#26` 과 그 `+also` 11 사건은 조건 없음에서 판단 못 함이 된다. 조건 `FlowPtr->Config.PktTbl[i].BuffLim == 0` 이 이제 복사된 테이블 값(0, 10)을 읽지만 키의 행과 묶이지 않는다. `bp#24` 쪽은 `bp_flow.c:763`, `bp#26` 쪽은 `bp_flow.c:847` 의 조건이다. 그 사건의 SB 서비스 관계 5 행도 판단 못 함이 된다.
  - OSAL 1(`osal#3`, `OS_TimeBaseDelete`)은 까닭 글만 바뀐다. 개발 대상의 1단계 기록과 같이 인자가 토큰 복사(`osapi-idmap.c:1232`)를 따라간다.
- `26684b2` → 이번: 관계의 키와 등급, unprovided 는 같다. 관계 9 행과 same_actor 8 행의 `activity.other_writers` 만 다르다. 사건은 74 개가 다르다(BP 65, ES 6, TO_LAB 3. 조건 64, `unresolved_parts` 49, `resource.counts` 34, `activity.other_writers` 11). BP 의 65 개는 모두 `CFE_SB_CreatePipe`(`bp_app.c:167`)의 쓰기가 파이프 ID 멤버로 좁아진 것이다(E1, D3). 중심 사건 `bp#15`·`bp#16` 의 풀지 못한 부분 "contents behind a pointer written by CFE_SB_CreatePipe (bp#8)" 도 이것으로 빠졌다. TO_LAB 3 은 `to_lab_app.c:195` 의 같은 좁힘, ES 6 은 개발 대상과 같은 D2·H5 다. SB 의 3 사건은 마감 커밋에서 달랐으나 H1 로 1단계와 다시 같아졌다.
- 옛 기록 `../c1-run-20261203/` 은 그때의 도구로 관계 443 을 보인다. 이 기록의 수가 이번 도구의 것이다.
- 추출 시간은 빌드마다 169–170 초다(`c1-pre/times.tsv`, `c1-post/times.tsv`). 정수 관문을 빼기 전의 도구도 같은 기계에서 다른 실행 없이 170 초였다. 그 전 실행의 158–159 초와의 차이는 관문 때문이 아니다. 이번에 다시 돈 `92c80ef` 는 116–117 초였으나 다른 실행과 같이 돌아 견주기 어렵다.
- CS 를 위해 만든 규칙이 보류 대상에서 키를 바꾼 것은 이것(행 복사의 필드 거리)뿐이다. D3·E1 은 C1 에서 관계의 키와 등급을 바꾸지 않는다. 사건에서는 조건과 수 말고도 `resource.unresolved_parts`(BP 49)와 `activity.other_writers`(11)가 바뀐다(위).

## 열린 한계와 lead 가 정한 것

### 둘째 검증 뒤에 고친 것

- **H1 의 정수 관문을 뺐다(lead 결정).** 전에는 메모리에서 읽은 포인터만큼 넓은 정수를 포인터의 정수로 세는 것이, 모듈 자신이 포인터를 정수로 바꿔(`ptrtoint`) 저장할 때뿐이었다(`pointerIntegersStored`). 이 관문은 건전하지 않았다. 포인터의 바이트는 다른 길로도 정수 칸에 들어간다. 공용체의 멤버, 정수 칸으로의 `memcpy`, 정적 초기값 안의 변환, 다른 모듈의 코드다.
  - 실제 예는 MD 의 `md_utils.c:214-217` 이다. `OS_SymbolLookup` 이 기호 주소를 쓰고, `*ResolvedAddr += SymAddr->Offset` 이 그것을 움직여 다시 저장한다. MD 는 포인터를 정수로 바꿔 저장하지 않으므로 관문이 이 저장을 세지 않았다.
  - 이제 메모리, 매개변수, 호출의 결과에서 온 포인터만큼 넓은 정수는 모두 포인터의 정수일 수 있다고 본다. 시험 예제 `zc_v149.c`(공용체), `zc_v150.c`(`memcpy`), `zc_v151.c`(초기값)를 더했다. 관문이 있던 도구는 149, 150 을 묶었다.
  - 이번 실행으로 잰 결과: 사건, 관계, same_actor, unprovided, 묶음은 개발 대상과 C1 의 두 빌드에서 바이트까지 같다. facts 에서는 수와 저장한 곳의 목록만 바뀌었다. `moved_by_bytes` 는 개발 대상 685 → 809, C1 의 빌드마다 646 → 658 이다. 움직인 포인터의 저장은 97 → 132, 190 → 216 곳이다. 더해진 저장 가운데 주소인 것은 MD 의 `md_utils.c:217` 이고, 나머지는 크기나 시간의 계산이다.
- **`docs/design.md` 7 절의 머리 문장을 고쳤다.** 머리는 목록의 규칙이 출력을 바꾸지 않았다고 썼다. 그러나 그 아래 H1 항목은 사건을 바꾸었다. 이제 머리는 처음 두 항목만 CS 에서만 돌았거나 한 번도 돌지 않았다고 쓴다. H1 항목은 C1 의 사건 3 개가 조건만 바뀌었다고 쓴다.

### lead 가 정한 것

PI 에게 남겼던 H1 의 두 질문은 lead 가 보수적인 쪽으로 정했다. 관계는 바뀌지 않는다.

- H1 의 범위: 메모리에서 읽은 포인터만이 아니라 객체를 모르는 포인터 모두에 쓴다(좁히지 않음). 처음 재었을 때 좁힌 쪽과 출력이 같았다. 지금 규칙에서 좁힌 쪽은 재지 않았다.
- 포인터만큼 넓은 정수의 관문: 뺐다(위). 비용은 수뿐이다(`moved_by_bytes` 개발 대상 +124, C1 +12).

### 열린 한계

`docs/design.md` 5 절의 "열린 한계"를 줄여 적는다.

- G3 의 버퍼는 서식 함수를 부르는 함수 자신의 지역 객체만이다(사슬 3).
- 상수 `memset` 을 메시지 크기 칸의 쓰는 이로 받지 않는다. 요약은 쓰기의 범위를 적지 않는다(사슬 1).
- 값이 모두 상수 주소인 칸에서 읽은 포인터를 거친 쓰기와 읽기도 자리를 정하지 못한 것으로 본다.
- `CFE_SB_TransmitMsg` 의 트랜잭션이 `MsgPtr` 을 사건 글에만 쓴다는 것, `CFE_TBL_Load` 의 복사 길이(등록한 크기), `CFE_ES_CalculateCRC` 의 데이터 인자가 읽기만 한다는 것을 모델에 적지 않았다.
- 마감 고침의 "끝 다음 멤버"는 상수 거리만 본다. 그래서 담긴 멤버 시작의 주소마다 앞 멤버도 센다(사슬 6).
- 배열 끝 다음 주소를 코드가 없는 다른 모듈의 함수에 바로 넘기는 것(H3), 맞지 않는 보기에도 G1 을 쓰는 것(H2)은 쓰인 대로 둔다.
- H1 이 보지 못하는 것: 다른 모듈의 코드가 움직여 메모리에 둔 포인터, 포인터보다 좁게 잘랐다가 다시 넓힌 정수.
- 표 꼴의 한계(점검의 합성 사례 25 개): 행 안 배열 이름(`char Name[24]`)은 묶지 않는다. 행 고정은 같은 첨자의 통째 복사와 포인터·카운터가 나란히 걷는 것에서만 된다. 표를 채우는 모듈과 부르는 모듈이 다르면 묶지 않는다. `strncpy` 로 옮긴 이름에는 정적 0 초기값에서 온 키 `'0'` 이 붙는다(전부터 있던 것). 지금 동작을 `zs_*` fixture 로 고정했다.

CS 를 다시 열 때는 `docs/design.md` 5 절의 열린 한계에서 시작한다. V_CS_EMPTY 를 가정만 보는 변형으로 바꾸는 것도 그때 정한다.

## 다시 만드는 법

```sh
# 개발 대상 (이 기록)
RESDEP_OUT=$RESDEP_WORK/run/final tool/scripts/run_dev.sh --records records/cs-close-20261206
python3 eval/score_relations.py records/cs-followup-20261204/annotations.jsonl $RESDEP_WORK/run/final/pipeline

# 표시한 설정 (기본 설정과 출력이 같다)
RESDEP_OUT=$RESDEP_WORK/run/applied tool/scripts/run_dev.sh --no-tests --member-extent-unsummarised applied

# 대조 실험
tool/scripts/make_variants.py --target-yaml targets/cfs-v7.0.1-native_std-cpu1/target.yaml \
    --base $RESDEP_WORK/targets/cfs-v7.0.1-native_std-cpu1 --out $RESDEP_WORK/variants \
    --only V0,V_CS_EMPTY,V_CS_ELSEWHERE --sha256-list $RESDEP_WORK/variants.sha256 \
    --check targets/cfs-v7.0.1-native_std-cpu1/variants.sha256
for v in V0 V_CS_EMPTY V_CS_ELSEWHERE; do
    RESDEP_TARGET=$RESDEP_WORK/variants/$v RESDEP_OUT=$RESDEP_WORK/run/ctrl_$v tool/scripts/run_dev.sh --no-tests
done

# C1 의 두 빌드 (이번 도구)
for c in pre post; do
    RESDEP_TARGET=$RESDEP_WORK/targets/c1-bpxfer-$c-1df262a-tx RESDEP_OUT=$RESDEP_WORK/c1/$c \
        tool/scripts/run_dev.sh --records records/cs-close-20261206/c1-$c
done

# 옛 도구 (저장소 밖에 풀어서 돌린다)
git archive 26684b2 research/cfs_resdep | tar -x -C $RESDEP_WORK/src_26684b2
```

옛 도구로 대조 실험을 돌릴 때는 풀어 둔 판의 `run_dev.sh` 를 다른 `RESDEP_WORK` 로 돌린다(빌드 디렉터리가 `$RESDEP_WORK/build/extract` 이기 때문이다). 옛 도구로 C1 을 돌릴 때는 그 판의 `apis.json`, `tool/tests/extract/run_target.py`(그 판에 `--startup` 이 있으면 대상의 시작 스크립트), `resdep resolve`(대상 `target.yaml` 의 `analysis_params` 를 `--param` 으로), `infer`, `report` 를 차례로 부른다. `run_dev.sh` 의 같은 단계에서 시험만 뺀 것이다.
