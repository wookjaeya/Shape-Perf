# 모델 적용 가능성: C1 빌드

모델 `model/cfs-v7.0.1/` 은 cFS v7.0.1 의 소스를 인용한다(cFE `c5fb2b4d`, OSAL `d2d877a6`).
C1 빌드의 소스는 그보다 앞선 것이다(cFE `6cccb3f5`, OSAL `f34759d6`).
이 문서는 C1 관계에 필요한 모델 항목이 C1 의 소스에도 맞는지 본 결과다.

## 방법

- 비교할 항목은 `target.yaml` 의 `model_applicability.entries` 에 적었다. BP 와 CF 가 부르는 세마포어 API, CF 가 자기 테이블에 쓰는 테이블 API, 앱과 라이브러리를 띄우는 ES 의 동작이다.
- `tool/scripts/model_applicability.py` 가 항목마다 셋을 비교한다: 공개 헤더의 원형, 함수 정의, 근거 문자열(`파일:줄`)이 가리키는 줄.
- 판정은 글자 비교다. 뜻은 판정하지 않는다.

| 판정 | 뜻 |
|---|---|
| 같음 | 같은 줄에 같은 글이 있다 |
| 옮겨짐 | 같은 글이 같은 파일의 다른 줄에 있다 |
| 주석만 다름 | 주석, 공백, 줄 나눔을 빼면 코드가 같다 |
| 다름 | 코드가 다르다. 사람이 diff 를 읽어야 한다 |
| 없음 | 그 파일이나 함수가 C1 소스에 없다 |

- "읽은 결과" 열은 "다름"과 "없음"의 diff 와 C1 소스를 사람이 읽고 적은 것이다. 모델이 쓰는 것(키, 전제 상태, 결과 상태, 반환 코드)이 C1 에서도 서는지만 보았다.
- 다시 만드는 법은 `README.md` 에 있다. 0.9 초 걸린다. 결과 JSON 의 sha256 은 `ebdb10ea5d48a2b2b993933c01c464ed9f2caeb2152b4253fa88393cfa1e6d9c` 이다(`$RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/model_applicability.json`).
- 번들 `1b0b338` 의 소스(cFE `fef4a0da`, OSAL `b44f4ce7`)로 돌려도 표와 JSON 이 같다.

## 결과 요약

- OSAL 의 계수 세마포어: 원형과 정의가 다섯 API 모두 같다. 모델을 그대로 쓸 수 있다. 근거 줄 번호는 일부가 옮겨졌다.
- 테이블 API: 원형은 다섯 API 모두 같다. 구현은 구조가 다르다. 읽어 본 범위에서 모델의 상태와 반환 코드는 C1 에서도 선다. 다른 점이 하나 있다(아래 "확인한 차이" 1).
- ES 의 앱 기동: 시작 스크립트를 읽는 규칙과 앱 기록을 만드는 순서는 같다. 코어 서비스를 선언하는 방식이 다르다(아래 "코어 서비스의 선언").
- 근거 줄 번호는 C1 소스에 맞지 않는다. 모델의 자체 검사는 C1 소스에서 422 건을 낸다. C1 용 근거가 필요하면 모델 디렉터리를 따로 두어야 한다(`model/README.md` 의 규칙).

## 항목별 표

근거 줄의 수는 "전체: 같음 / 옮겨짐 / 주석만 다름 / 다름 / 없음"이다.

| 모델 항목 | 원형 | 정의 (v7.0.1 → C1) | 근거 줄 | 읽은 결과 |
|---|---|---|---|---|
| `osal.yaml` 자원 유형 `osal_countsem` | - | - | 15: 8 / 5 / 0 / 2 / 0 | 다른 둘은 뜻이 같다. `osapi-idmap.c:173-208`(C1 `168-203`)은 v7.0.1 에 객체 유형 하나가 더 있을 뿐이다. `cfe_es_apps.c:1664-1734`(C1 `1551-1648`)는 정리 콜백이 오류 코드를 고르는 꼴만 다르고, 계수 세마포어를 `OS_CountSemDelete` 로 지우는 것은 같다 |
| `OS_CountSemCreate` | 같음 (`osapi-countsem.h:73`) | 같음 (`osapi-countsem.c:83-110`) | 4: 2 / 1 / 0 / 1 / 0 | 다른 하나는 `osapi-idmap.c:1159-1223`(C1 `1146-1211`)이다. `else` 가 `if (return_code == OS_SUCCESS)` 로 적혀 있다. 뜻은 같다 |
| `OS_CountSemGetIdByName` | 같음 (`:162`) | 같음 (`:204-215`) | 3: 1 / 2 / 0 / 0 / 0 | 그대로 쓴다 |
| `OS_CountSemTimedWait` | 같음 (`:131`) | 같음 (`:183-196`) | 5: 2 / 3 / 0 / 0 / 0 | 그대로 쓴다 |
| `OS_CountSemTake` | 같음 (`:111`) | 같음 (`:162-175`) | 5: 2 / 3 / 0 / 0 / 0 | 그대로 쓴다. BP 와 CF 는 이 API 를 부르지 않는다 |
| `OS_CountSemGive` | 같음 (`:92`) | 같음 (`:141-154`) | 5: 2 / 3 / 0 / 0 / 0 | 그대로 쓴다 |
| `tbl.yaml` 자원 유형 `table` | - | - | 23: 0 / 0 / 0 / 9 / 14 | 파일 구조가 다르다. v7.0.1 의 `cfe_tbl_transaction.c`, `cfe_tbl_load.c`, `cfe_tbl_registry.c`, `cfe_tbl_regrec.c`, `cfe_tbl_accdesc.c` 가 C1 에 없다. C1 은 같은 일을 `cfe_tbl_api.c` 와 `cfe_tbl_internal.c` 에서 한다. 등록 이름을 `"%s.%s"` 로 만드는 것은 같다(C1 `cfe_tbl_internal.c:570-581`) |
| `CFE_TBL_Register` | 같음 (`cfe_tbl.h:234` → `:189`) | 다름 (`cfe_tbl_api.c:48-176` → `47-498`) | 23: 0 / 5 / 2 / 9 / 7 | C1 은 한 함수 안에 다 있다. 이름 길이 검사(`:75-79`), 같은 이름일 때의 세 코드(`:176`, `:184`, `:206`), 소유자를 마지막에 적는 것(`:475`), 오류일 때의 핸들과 이벤트(`:488-493`)는 모델과 같다 |
| `CFE_TBL_Load` | 같음 (`:372` → `:324`) | 다름 (`287-348` → `670-891`) | 29: 0 / 4 / 2 / 8 / 15 | 접근 검사와 그 이벤트(`:686-690`, `cfe_tbl_internal.c:218-288`), 적재 중일 때의 코드(`:742`), 검증 함수 호출(`:803`), 접근자에게 알림(`:866`), 성공 이벤트(`:881`), 파일이 없을 때의 코드(`cfe_tbl_internal.c:801-804`)는 모델과 같다 |
| `CFE_TBL_Manage` | 같음 (`:459` → `:411`) | 옮겨짐 (`731-781` → `1278-1328`) | 14: 0 / 9 / 2 / 1 / 2 | 정의의 글이 같다 |
| `CFE_TBL_GetAddress` | 같음 (`:567` → `:519`) | 다름 (`439-470` → `974-1004`) | 9: 0 / 0 / 0 / 3 / 6 | 반환 코드는 같다(`cfe_tbl_internal.c:413`, `:464-473`). 잠금 표시도 같다(`:421`). 출력 인자가 다르다: 아래 "확인한 차이" 1 |
| `CFE_TBL_ReleaseAddress` | 같음 (`:597` → `:549`) | 다름 (`478-509` → `1012-1039`) | 6: 0 / 0 / 0 / 3 / 3 | 접근 검사(`:1018`), 잠금 해제(`:1023`), 알림 코드(`:1026`)는 모델과 같다 |
| `es.yaml` 자원 유형 `es_app` | - | - | 23: 2 / 9 / 3 / 5 / 4 | 없는 넷은 코어 서비스의 `*_objtab.c` 다. 아래 "코어 서비스의 선언" |
| `es.yaml` 자원 유형 `es_lib` | - | - | 8: 1 / 7 / 0 / 0 / 0 | 그대로 쓴다 |
| `es_app.es_core_start` | - | - | 2: 0 / 0 / 0 / 2 / 0 | 코어 앱을 표의 순서로 하나씩 띄우고 RUNNING 을 기다리는 것은 같다(C1 `cfe_es_start.c:716-811`). 표가 다르다 |
| `es_app.es_startup_entry` | - | - | 9: 0 / 3 / 1 / 5 / 0 | 읽는 규칙은 같다(C1 `cfe_es_apps.c:167-271`). 같은 이름일 때의 코드도 같다(`:697-701`). 다른 곳은 긴 줄의 처리, 스택 인자, 실패 때 모듈을 내리는 일이다 |
| `es_lib.es_startup_lib_entry` | - | - | 3: 0 / 2 / 0 / 1 / 0 | 다른 하나(`cfe_es_apps.c:910-1055` → `817-963`)는 변수 초기화 한 줄과 줄 모양이다 |

도구가 모델 밖에서 기대는 근거:

| 근거 | 쓰는 곳 | 판정 | 읽은 결과 |
|---|---|---|---|
| `cfe/cmake/target/inc/target_objtab.h:47-55` | `tool/resdep/params.py` `core_entry_evidence` | 없음 | 이 파일과 형이 C1 에 없다. 아래 "코어 서비스의 선언" |
| `cfe/modules/core_api/fsw/inc/cfe_tbl_filedef.h:58-113` | `params.py` `table_filedef_evidence` | 주석만 다름 (C1 `56-65`) | 필드 다섯 개와 그 순서가 같다 |
| `cfe/modules/core_api/fsw/inc/cfe_tbl_filedef.h:149-150` | 같음 | 다름 (C1 `95-97`) | 매크로가 만드는 전역의 이름(`CFE_TBL_FileDef`)과 초기값의 순서는 같다. C1 은 `static OS_USED` 가 붙는다. 추출한 사실에는 그대로 나온다(linkage `internal`) |
| `cfe/modules/es/fsw/src/cfe_es_apps.c:222-326` | `tool/resdep/startup.py` | 다름 (C1 `167-271`) | 구분 문자와 끝 문자의 규칙은 같다. 다른 곳은 너무 긴 줄을 다루는 조건 둘이다 |
| `cfe/modules/es/fsw/src/cfe_es_apps.c:340-445` | 같음 | 다름 (C1 `281-386`) | 필드의 수와 순서는 같다. 다른 곳은 지역 변수 초기화 한 줄과 줄 모양이다 |

## 확인한 차이

1. **`CFE_TBL_GetAddress`, 한 번도 적재되지 않은 테이블.** 모델은 출력 인자에 NULL 이 쓰인다고 적는다(`tbl.yaml` `on_unmet_pre.loaded.out`, v7.0.1 `cfe_tbl_registry.c:194-195`). C1 은 버퍼 주소를 쓴 뒤 `CFE_TBL_ERR_NEVER_LOADED` 를 돌려준다(`cfe_tbl_internal.c:428`, `:464-467`). 반환 코드는 같다. 이 항목의 출력 인자 값은 C1 에 맞지 않는다.
2. **코어 앱을 띄우는 순서.** C1 의 표는 EVS, SB, ES, TIME, TBL 순이다(`cfe_es_objtab.c:100-128`). v7.0.1 의 순서와 다르다. 모델도 이 순서를 빌드 구성이라고 적는다.
3. **`NULL` 진입점.** 시작 스크립트의 라이브러리 항목이 진입점을 `NULL` 로 적으면 초기화 함수를 부르지 않는다. 두 버전이 같다(v7.0.1 `cfe_es_apps.c:520`, C1 `:457`). C1 의 시작 스크립트 1–2 행이 이렇게 적혀 있다. v7.0.1 대상에는 이런 항목이 없었다.
4. **테이블 핸들의 형.** C1 은 `int16` 이다(`cfe_tbl_api_typedefs.h:87`). v7.0.1 도 이 빌드 설정에서는 `int16` 이다(`cfe_tbl_api_typedefs.h:170`). 잘못된 핸들의 값은 적는 꼴이 다르다(C1 `:79`, v7.0.1 `:173`).

## 모델의 자체 검사

`python3 model/cfs-v7.0.1/check_model.py model/cfs-v7.0.1 <C1 번들 뿌리>` 의 결과다.

| | 건수 |
|---|---|
| 전체 | 422 |
| 파일별 | `es.yaml` 43, `osal.yaml` 35, `sb.yaml` 126, `tbl.yaml` 218 |
| 근거 파일이 없음 | 104 |
| 근거 줄이 파일 길이를 넘음 | 76 |
| 인용한 범위에 함수 정의가 없음 | 51 |
| 항목에 적은 코드 이름이 인용한 줄에 없음 | 190 |
| 그 밖 | 1 |
| 위 표의 항목에 속한 것 | 123 |

- `osal.yaml` 에서 위 표의 항목에 속한 것은 셋이다. 모두 `osapi-idmap.c:1464-1500` 이 C1 파일의 길이(1485 줄)를 넘는 것이고, 같은 글은 `1448-1484` 에 있다.
- 나머지 120 건은 `tbl.yaml` 113 건, `es.yaml` 7 건이다. 줄 번호와 파일 구조가 달라서 생긴다.
- 이 검사는 줄 번호가 맞는지를 본다. 모델의 내용이 C1 에 맞는지는 위 표가 본다.

## 코어 서비스의 선언

도구는 코어 서비스를 이름이 `CFE_<X>_ModuleEntry` 인 전역의 초기값에서 찾는다(`tool/resdep/params.py` `core_entry_global`, `tool/resdep/config.py:108-132`). C1 의 cFE 에는 그런 전역이 없다. 매개변수 없이 도구를 C1 에 돌리면 코어 서비스가 0 개로 나오고, 기동 문맥의 행위자(`CFE_ES`)가 이 구성의 코어 서비스가 아니라는 문제가 기록된다.

그래서 이 대상은 `target.yaml` 의 `analysis_params.core_object_table` 로 아래 표의 꼴을 준다(`docs/design.md` 3.11 절). 그렇게 돌리면 코어 서비스 5 개가 나오고 구성 문제는 0 이다(`records/c1-run-20261203/`).

| | v7.0.1 | C1 (cFE `6cccb3f5`) |
|---|---|---|
| 선언 | 서비스마다 전역 하나: `const Target_ObjectTable_t CFE_<X>_ModuleEntry` (`cfe/modules/es/fsw/src/cfe_es_objtab.c:35-42` 등) | 표 하나: `CFE_ES_ObjectTable_t CFE_ES_ObjectTable[CFE_PLATFORM_ES_OBJECT_TABLE_SIZE]` (`cfe/modules/es/fsw/src/cfe_es_objtab.c:53-136`). 크기는 30 (`mission_defs/default_platform_cfg.h:561`) |
| 행의 형 | `Target_ObjectTable_t` (`cfe/cmake/target/inc/target_objtab.h:47-55`): Name, EarlyInit, TaskMain, Cleanup, Priority, StackSize | `CFE_ES_ObjectTable_t` (`cfe/modules/es/fsw/src/cfe_es_start.h:68-76`): ObjectType, ObjectName, FuncPtrUnion, ObjectPriority, ObjectSize, ObjectFlags |
| 코어 앱인 행 | TaskMain 이 NULL 이 아닌 것 | ObjectType 이 `CFE_ES_CORE_TASK`(1) 인 것 (`cfe_es_start.h:48-52`). 행은 `cfe_es_objtab.c:100-128`: `CFE_EVS`, `CFE_SB`, `CFE_ES`, `CFE_TIME`, `CFE_TBL` |
| 초기화 함수 | 같은 행의 EarlyInit | 따로 된 행, ObjectType 이 `CFE_ES_FUNCTION_CALL`(4) (`cfe_es_objtab.c:62-90`, 일곱 개) |
| 읽는 곳 | `cfe_es_start.c:741-850` | `CFE_ES_CreateObjects` (`cfe_es_start.c:707-871`): 반복 `:716`, 갈래 `:718-721`, 앱 기록의 이름 `:738`, 주 task 의 진입점 `:767-768`, RUNNING 대기 `:811`, 함수 호출 `:831-839` |
| 선언이 든 모듈 | 서비스 자신의 모듈 | 모두 모듈 `es` |

추출한 사실에는 이미 다 있다(`facts/es.json` 의 전역 `CFE_ES_ObjectTable`).

- 초기값은 길이 30 의 배열이다. 원소는 구조체이거나 0 으로 찬 행의 묶음(`zeros`)이다.
- 구조체의 필드는 위치로 나온다: 0 ObjectType(정수), 1 ObjectName(문자열), 2 FuncPtrUnion(필드 하나짜리 구조체, 그 안이 함수), 3 ObjectPriority, 4 ObjectSize, 5 ObjectFlags.
- 코어 앱인 행 다섯: 색인 17 `CFE_EVS`/`CFE_EVS_TaskMain`, 19 `CFE_SB`/`CFE_SB_TaskMain`, 21 `CFE_ES`/`CFE_ES_TaskMain`, 23 `CFE_TIME`/`CFE_TIME_TaskMain`, 25 `CFE_TBL`/`CFE_TBL_TaskMain`.

도구에 필요했던 것(1–4 는 `tool/resdep/config.py` 에 구현되었다):

1. 코어 서비스를 찾는 둘째 방법. 전역의 이름(`CFE_ES_ObjectTable`), 행의 필드 위치(ObjectType 0, ObjectName 1, FuncPtrUnion 2), 코어 앱을 뜻하는 ObjectType 의 값(1, 근거 `cfe_es_start.h:49`)을 기록되는 매개변수로 둔다. 대상마다 고를 수 있어야 한다.
2. 배열의 원소를 행으로 읽는다. `zeros` 원소는 빈 행이다(ObjectType 0 은 `CFE_ES_NULL_ENTRY`, `cfe_es_start.h:48`).
3. 진입점은 필드 2 안의 첫 필드다(공용체가 필드 하나짜리 구조체로 나온다).
4. 행위자의 모듈은 선언이 든 모듈(`es`)이 아니다. 진입 함수가 정의된 모듈을 사실에서 찾아야 한다(`CFE_EVS_TaskMain` 은 모듈 `evs`).
5. `es.yaml` 의 `initial_state.instances` 다섯 개는 이름이 같아서 그대로 맞는다. 근거 줄만 C1 에 없다.

## 기동 순서의 필드 (`docs/design.md` 3.13 절)

v7.0.1 의 근거로 적은 필드가 C1 에서 어떻게 맞는지 본 것이다. 줄 번호는 C1 소스(`cfe/modules/es/fsw/src/`)의 것이다.

| 필드 | v7.0.1 | C1 | 이 빌드에서 |
|---|---|---|---|
| `es_core_start.start_order.early_init: first` | EarlyInit 을 모두 먼저 부르고, 그 뒤에 주 task 행을 돈다(`cfe_es_start.c:751-773`, `775-847`) | 한 반복이 표를 행 순서대로 돈다. 함수 호출 행과 주 task 행이 섞일 수 있다(`cfe_es_start.c:716-858`) | 맞는다. 함수 호출 행(`cfe_es_objtab.c:62-90`)이 모두 주 task 행(`:100-128`) 앞에 있다. 도구는 C1 의 함수 호출 행을 읽지 않으므로 EarlyInit 의 일도 없다 |
| `es_core_start.start_order.next_after: {es_app, running}` | 주 task 를 띄운 뒤 RUNNING 을 기다린다. 제한 `CFE_PLATFORM_CORE_MAX_STARTUP_MSEC`, 넘으면 Panic | 같다. 다만 제한이 `CFE_PLATFORM_CORE_MAX_STARTUP_MSEC * 1000` 이다(`cfe_es_start.c:811`) | 맞는다. 코어 task 의 CORE_READY 대기는 그대로 `CFE_PLATFORM_CORE_MAX_STARTUP_MSEC` 다(`es_task.c:110`, `evs_task.c:222`, `sb_task.c:80`, `tbl_task.c:116`, `time_task.c:87`). 대기 시간을 순서로 세지 않으므로(`waits_counted_for_start_order: none`) 결과는 같다 |
| 일이 띄운 task 는 그 일 안에서 시작 | 기록을 task 를 만든 뒤에 끝낸다(`cfe_es_start.c:800-818`, `cfe_es_apps.c:848-869`) | 같다(`cfe_es_start.c:767-780`, `cfe_es_apps.c:768-788`) | 맞는다 |
| `es_startup_entry.next_after: created`, `es_startup_lib_entry.next_after: returned` | `cfe_es_apps.c:313`, `427`, `1010-1020` | 비교하지 않았다 | 이 빌드의 시작 스크립트에는 라이브러리 초기화 함수가 없다 |
| `WaitForSystemState` 의 `if_arg` | 코어 3 이상, 앱 5 (`cfe_es_api.c:545-563`) | 코어는 3 이상이 같다(`cfe_es_api.c:583-603`). 앱 쪽은 보지 않았다 | 나눈 코어 task 다섯(0 놓침)은 위 대기 줄에서 나뉜다 |

## 한계

- 비교한 것은 위 표의 항목뿐이다. Software Bus 와 나머지 API 는 보지 않았다. 모델의 자체 검사가 `sb.yaml` 에서 126 건을 내므로, SB 관계를 C1 에서 쓰려면 같은 비교가 필요하다.
- "읽은 결과"는 한 사람이 읽은 것이다. 독립된 검토를 거치지 않았다.
- 원형이 같다는 것은 헤더의 선언문이 같다는 뜻이다. 인자의 형 이름이 같아도 그 형의 정의는 다를 수 있다(위 4).
