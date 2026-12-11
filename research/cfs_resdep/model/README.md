# 공통 API 의미 모델

cFE 와 OSAL 의 공개 API 가 자원에 무엇을 하는지 적은 자료다. 분석은 이 자료만으로 "등록은 등록 상태를 만든다, 공유는 등록 상태를 전제한다"를 안다. 앱 사이의 순서는 여기에 적지 않는다.

## 규칙

- 디렉터리 하나가 대상 버전 하나이고, 그 안에 서비스마다 파일 하나다. 파일 머리의 `meta` 에 cFE, OSAL, 번들의 커밋을 적는다.
- 항목마다 `evidence` 에 그 버전 소스의 파일과 줄을 적는다. 근거를 대지 못하는 항목은 넣지 않는다.
- 근거는 구현(`.c`)에서 든다. 헤더의 설명과 구현이 다르면 구현을 따르고, 다르다는 것을 `header_diff` 에 적는다.
- 버전에 따라 동작이 다르면 버전 디렉터리마다 따로 적는다. 한 곳에 섞지 않는다.
- 앱의 이름이나 앱 사이의 순서는 적지 않는다. API 가 하는 일만 적는다.
- 형식은 `docs/design.md` 3.6 절이다. 거기에 더한 필드는 각 파일 머리의 주석에 적었다.

## 파일

| 디렉터리 | 대상 |
|---|---|
| `cfs-v7.0.1/` | cFS 번들 v7.0.1(`088b2fa8`)의 cFE `c5fb2b4d`, OSAL `d2d877a6` |
| `cfe-6.4.1/` | cFE 6.4.1 OSS 릴리스와 OSAL 4.1.1(pc-linux). v7.0.1 모델을 한 규칙으로 옮겼다(`records/old-version-20261210/README.md`). 옮긴 것, 바뀐 이름, 뺀 것, 버전 차이는 각 파일 머리 주석에 있다. `check_model.py` 는 v7.0.1 의 것에 상태 코드 헤더와 코드 꼴, 찍기 함수 원형의 꼴만 바꾼 사본이다 |

`cfs-v7.0.1/` 안의 파일(v0):

| 파일 | 서비스 | 자원 유형 | API 항목 |
|---|---|---|---|
| `tbl.yaml` | Table Services | `table`, `tbl_service` | 15 |
| `sb.yaml` | Software Bus, 메시지 ID 를 다루는 CFE_MSG 함수 | `sb_pipe`, `sb_route`, `sb_service` | 14 |
| `osal.yaml` | 이름으로 찾는 OSAL 객체 | `osal_queue`, `osal_binsem`, `osal_countsem`, `osal_mutex`, `osal_task`, `osal_timebase`, `osal_timer` | 34 |
| `es.yaml` | Executive Services | `es_app`, `es_lib`, `es_system_state`, `cds` | 20 |
| `evs.yaml` | Event Services 의 메시지 찍기 함수(`print_functions`)와 일부러 넣지 않은 이벤트 메시지 송신(`transmits_not_modelled`) | | 0 |
| `time.yaml` | Time Services 의 일부러 넣지 않은 송신(`transmits_not_modelled`)만 | | 0 |
| `libc.yaml` | C 라이브러리의 서식 함수(`format_functions`: `snprintf`)와 읽기만 하는 함수(`read_only_functions`: `strlen`). G3 에 쓰는 것만이고 최소 목록이다(아래 "목록의 선택 기준"). 근거는 C 표준의 절(`standard`) | | 0 |
| `check_model.py` | 모델을 대상 소스와 대조하는 검사 | | |

## 읽는 법

- `resource_types`: 자원 유형마다 키의 꼴, 상태, 상태를 만들고 없애는 동작, 처음 상태(`initial_state`)를 적는다.
- `apis`: API 마다 자원 유형, 동작(`op`), 인자의 역할, 전제(`pre`), 결과(`post`), 없애는 상태(`removes`), 성공으로 보는 반환값(`success`)을 적는다.
- 키 인자: 이름이나 ID 를 그대로 받으면 `normalize` 로 키를 만든다. 핸들이나 메시지 버퍼로 받으면 `via` 만 적는다. 그때 키는 그 핸들을 만든 호출, 또는 그 버퍼에 메시지 ID 를 묶은 호출(`op: bind`)의 키다.
- `on_unmet_pre`: 전제가 서지 않았을 때 API 가 하는 일이다. 전제 상태의 이름마다 반환값, 이벤트, 카운터를 적는다. API 가 그 경우를 정상으로 넘기면 `tolerated: true` 다.
- `pre_absent`, `on_present`: 있으면 안 되는 상태와, 있을 때의 결과다(같은 이름으로 다시 만들기 등).
- `also`: 한 호출이 다른 자원에도 미치는 효과다(파이프를 만들면 같은 이름의 OSAL 큐가 생긴다 등).
- `side_effects`: 호출이 일으키는 송신, 콜백, 이벤트다. 콜백과 함수 인자는 어느 문맥에서 도는지(`runs_in`)를 적는다.
- `non_api_ops`: 앱의 API 호출이 아닌 동작이다. 코어 기동, 시작 스크립트의 항목, 지상 명령, 앱을 지울 때의 정리가 여기에 든다. 앱 기록(`es_app`)을 만드는 것은 시작 스크립트의 항목이다.
- `print_functions`: 메시지와 기록을 찍는 함수다(`evs.yaml` 의 셋, `es.yaml` 의 `CFE_ES_WriteToSysLog`, `osal.yaml` 의 `OS_printf`). `format` 은 서식 인자의 번호(원형의 `OS_PRINTF` 속성)이고, 그 뒤의 가변 인자는 메시지 글로 서식화된다(`vsnprintf` 로 지역 버퍼나 메시지의 글 칸에 쓴다). `vsnprintf` 가 인자를 포인터로 따라가는 것은 `%s`(읽음)와 `%n`(씀)뿐이고, 정수 변환으로 찍는 인자는 서식화될 뿐이다. 근거는 원형과 구현이다. 추출기의 요약은 주소를 정수로 바꾸어 이 함수로 찍기만 하고 상수 서식이 그 인자를 정수 변환으로 찍는 것을 메모리에 닿지 않는 것으로 본다(`docs/design.md` 5 절). 인자와 변환의 짝은 순서로 정하므로, 서식의 변환이 모두 C 의 변환이고 인자마다 그 변환이 받는 종류일 때만이다(3.12 절). `check_model.py` 는 인용한 헤더 범위에서 그 함수 이름의 원형(이름이 한 낱말로 맞고 `;` 까지)에 `OS_PRINTF(format + 1, format + 2)` 가 붙었는지 본다.
- `extent_arg`(인자): 그 함수가 그 포인터 인자로 닿는 바이트가 [0, 그 번호의 인자) 이다(`CFE_MSG_Init` 0 번, `OS_QueuePut`·`OS_QueueGet` 1 번. 근거는 `memset`·`mq_timedsend`·`mq_receive` 줄). 코드가 빌드에 없는 피호출 함수에 멤버 범위 가정을 쓸 때 호출의 크기가 멤버보다 크면 쓰지 않는다(design.md 5).
- `message_size`(sb.yaml): 메시지 머리말의 크기 칸(바이트 4–5, 크기 = 값 + 7. `check_model.py` 가 칸의 자리를 `field.member` 로 인용한 머리 파일의 구조체에서, `size_offset` 을 `size_offset_macro` 의 정의에서, `field_max` 를 `CFE_MSG_SetSize` 가 거절하는 크기에서 읽어 견준다), 그것을 정하는 함수(`set_by`: `CFE_MSG_Init`), 머리말이 주는 만큼 복사하는 함수(`copies_by_size`: `CFE_SB_TransmitMsg`, 복사 줄 `cfe_sb_api.c:1628`, 메시지를 쓰지 않음 `reads_only`). 호출 지점에서 크기 칸이 보일 때만 쓴다(design.md 5). `check_model.py` 가 정의 범위, 복사 줄, `const` 원형을 본다. `reads_only` 의 근거는 `const` 원형만이 아니라 소스를 읽은 것이다(`const` 를 떼고 쓸 수 있으므로 원형만으로는 쓰지 않는다는 것이 보이지 않는다). `check_model.py` 는 `const` 만 본다.
- `format_functions`, `read_only_functions`(libc.yaml): C 라이브러리 함수다. 근거는 번들 줄이 아니라 `standard`(C 표준의 절)이고 `check_model.py` 는 꼴만 본다.
- `codes`: 파일에 나온 상태 코드의 값이다. 헤더에서 기계적으로 뽑는다.
- 기동 순서(`docs/design.md` 3.13 절). 규칙만 적고 값은 적지 않는다. 코어 객체 표의 순서와 시작 스크립트의 순서는 빌드 설정이라 도구가 빌드에서 읽는다.
  - `es_main_start.sequence`: 기동 문맥이 하는 일의 차례. 항목은 `{ops, order_from}`(되풀이되는 일. `order_from` 은 `core object table` 또는 `startup script`) 또는 `{step: 키}`.
  - `steps[].key` 와 `key: {from_steps: key}`: 단계마다 사건 하나. 단계에도 `evidence` 를 단다.
  - `start_order`: 한 일이 끝나야 다음 일이 시작되는가. `next_after` 는 `{resource, state}`(띄운 task 가 그 상태가 될 때까지 기다림), `created`(task 를 만들고 바로 다음), `returned`(함수가 끝난 뒤 다음). `early_init: first` 는 모든 EarlyInit 이 첫 주 task 전에 돈다는 뜻이다.
  - `performed_in`: 서비스 task 에서 도는 비 API 동작을 하는 함수(`{function, evidence}` 또는 그 목록). `runs_in: service task` 인 동작 모두에 적었다.
  - `initial_state.holds_from: {op, step, evidence}`: 처음 상태가 그 단계부터 성립한다.
  - `post_if[].if_arg: {index, core: {min, max}, app: {min, max}}`: 상태를 만드는 조건이 인자의 범위일 때. `max` 가 없으면 위 끝이 없다.

- 대신 보내는 메시지와 명령 코드, 단계의 전제(`docs/design.md` 3.14 절). 메시지 ID 의 값과 명령을 보내는 앱은 적지 않는다. 도구가 빌드에서 읽는다.
  - `side_effects[]` 의 `sent_in: {function, evidence}`: API 가 호출 안에서 보내는 메시지를 실제로 보내는 서비스 함수. 도구는 그 함수 안 송신 호출의 키를 메시지 ID 로 읽는다. `requires: {resource, key, states}` 는 그 송신이 서는 서비스 상태다(구독 보고는 `sub_reporting`).
  - `transmits_not_made[]`(API): 코드가 그 함수에 닿지만 이 API 로는 보내지 않는 것. `{function, why, evidence}`.
  - `transmits_not_modelled.<함수>`(파일): 호출 안에서 보내지만 일부러 넣지 않은 것. `{what, msgid, reached_from, why, evidence}`. EVS 의 이벤트 메시지(단계 3 으로 미룸)와 세 빌드에 없는 TIME 의 외부 시각원 송신이다.
  - `command_code`(sb.yaml): 명령 메시지의 코드를 쓰는 함수(`set_by`: `CFE_MSG_SetFcnCode`), 0 으로 지우는 함수(`cleared_by`: `CFE_MSG_Init`), 읽는 함수(`read_by`: `CFE_MSG_GetFcnCode`)의 인자 번호, 그리고 명령이 일으키는 동작이 전제하는 것(`trigger`: 그 메시지가 보내졌음, `sb_route`/`published`).
  - `non_api_ops.<동작>.trigger_message: {msgid, command_code}`: 그 동작을 일으키는 명령의 매크로 이름이다. 값은 적지 않는다. 도구는 코드를 디스패치의 조건에서, ID 를 그 task 가 받는 메시지에서 읽는다.
  - `steps[].pre`: 단계가 서기 전에 필요한 것. `{resource, op, states, on_unmet_pre, evidence}` 와 키 `{created_before_step: true}`(단계 앞의 일이 만드는 그 자원 모두. 도구가 빌드에서 읽는다). 단계 5 에만 적었다.

## 목록의 선택 기준

몇몇 목록은 완전한 목록이 아니다. CS 검출의 사슬(`docs/design.md` 5 절)을 따라 필요한 항목만 넣은 최소 목록이다.

- `libc.yaml` 의 `format_functions`(`snprintf`)와 `read_only_functions`(`strlen`).
- `sb.yaml` 의 `message_size.set_by`(`CFE_MSG_Init` 하나. `CFE_MSG_SetSize` 는 없다)와 `copies_by_size`(`CFE_SB_TransmitMsg` 하나).
- 인자의 `extent_arg`(API 셋: `CFE_MSG_Init`, `OS_QueuePut`, `OS_QueueGet`).

목록에 없는 함수는 그 규칙을 받지 못한다. 그래서 목록이 짧으면 더 많이 거절한다. 건전성은 그대로이고 정밀도만 낮다. 항목을 C 표준이나 cFE 에서 더 채우지 않은 것은, 시험하지 않은 항목이 늘기 때문이다.

이 목록들이 판정을 바꾼 일은 개발 대상과 C1 의 두 빌드에서 없다(`docs/design.md` 7 절 "실제 코드에서 확인되지 않은 규칙"). 받아들인 서식 변환은 0 이고(`applied_with_formatted_conversions`), 크기를 보인 복사도 0 이다(`applied_with_message_size`). 가정을 쓴 호출은 모두 피호출 함수의 코드가 빌드에 있어서 `extent_arg` 로 정한 것이 없다. `snprintf` 항목은 서식 함수를 알아보는 데 쓰였다. 그러나 모두 거절되었다. 버퍼가 그 함수의 지역 객체가 아니기 때문이다(`print_refused`: 개발 대상의 `cfe_sb_priv.c:733`, `cfe_psp_exception.c:309`. C1 의 두 빌드의 `cfe_psp_exception.c:308`, `cfe_tbl_api.c:724`).

추출기는 이 밖에도 C 라이브러리 함수 15 개를 코드에 적어 둔다(`tool/extract/src/symbols.cpp` 의 `kLibSizes`, `kLibInto`). 모델 파일이 아니다. 함수 이름과 C 표준의 절은 `libc.yaml` 머리의 주석과 `docs/design.md` 3.12 절에 있다.

## 검사

```sh
python3 model/cfs-v7.0.1/check_model.py model/cfs-v7.0.1 <번들 뿌리>
```

- YAML 이 읽히는지, 같은 키가 두 번 나오지 않는지 본다.
- 항목마다 필요한 필드가 있고, 상태 이름이 자원 유형에 선언된 것인지 본다.
- `evidence` 의 파일과 줄이 대상 소스에 있는지, API 항목이 그 함수의 정의가 든 범위를 인용했는지 본다.
- 항목에 적은 상태 코드, 이벤트 ID, 매크로, 카운터가 그 항목이나 그것을 품은 항목이 인용한 줄에 나오는지 본다.
- 상태 코드의 값이 헤더와 같은지 본다. `--fix-codes` 를 주면 `codes` 를 헤더에서 다시 만든다.
- 찍기 함수마다 `format` 이 0 이상의 정수이고, 인용한 헤더 줄에 그 원형과 `OS_PRINTF(format + 1, format + 2)` 가 있고, 인용한 `.c` 범위에 그 함수의 정의가 있는지 본다.
- 기동 순서의 필드: `sequence` 의 동작 이름과 `order_from`, 단계의 키와 근거, `start_order` 의 값, `holds_from` 의 동작과 단계, `if_arg` 의 꼴, `performed_in` 함수의 정의가 인용한 `.c` 범위에 있는지.
- 3.14 절의 필드: `sent_in` 함수와 `transmits_not_modelled` 함수의 정의가 인용한 `.c` 범위에 있는지, `transmits_not_made` 의 함수가 인용한 줄에 나오는지, `requires` 와 `trigger` 와 단계 `pre` 의 상태가 선언된 것인지, `command_code` 의 함수마다 인자 번호와 정의가 든 근거가 있는지, `trigger_message` 의 두 칸이 `{macro: M}` 인지. 그 매크로 이름이 인용한 줄(그 칸의 `evidence` 또는 동작의 `evidence`)에 나오는지는 모든 필드에 대한 일반 검사(`check_named_in_evidence`)가 본다. 틀린 매크로를 넣으면 "is not in the cited lines" 로 걸린다(2단계 검토에서 확인).

## v0 에 없는 것

- 파일과 파일 시스템, EVS(이벤트 등록과 필터), TIME(동기 콜백, 1 Hz), FS, 메모리 풀, 범용 카운터, 성능 기록.
- 이벤트 송신이 Software Bus 로 나가는 경로. 지금은 이벤트의 이름과, 넣지 않았다는 기록(`evs.yaml` 의 `transmits_not_modelled`)만 있다.
- 서비스 task 가 앱 대신 보내는 메시지(TBL 의 알림 메시지. API 호출 안이 아니라 TBL task 의 명령 처리에서 보낸다).
- 단계 4(앱 기록이 모두 LATE_INIT)의 전제. `es_app` 에 LATE_INIT 상태가 없다.
- SB 의 "이전 구독 보내기" 명령(SB task 가 2061 을 보낸다)과 TIME task 를 세마포어로 깨워 보내게 하는 두 API(`CFE_TIME_ExternalTone`, `CFE_TIME_Local1HzISR`). 호출 안의 송신이 아니다. `sb.yaml`, `time.yaml` 의 주석에 근거 줄과 함께 적었다.
- `es_cmd_delete_cds` 의 `trigger_message`. 두 서비스의 명령이라 하나로 적지 못한다. `es.yaml` 의 주석에 두 명령의 근거 줄을 적었다.
- 모델에 든 서비스의 나머지 API 가운데 대상 구성의 앱이 부르는 것: `CFE_SB_AllocateMessageBuffer`, `CFE_SB_SetPipeOpts`, `CFE_TBL_DumpToBuffer`, `CFE_ES_GetTaskInfo`, `OS_TaskInstallDeleteHandler` 등.
