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

`cfs-v7.0.1/` 안의 파일(v0):

| 파일 | 서비스 | 자원 유형 | API 항목 |
|---|---|---|---|
| `tbl.yaml` | Table Services | `table`, `tbl_service` | 15 |
| `sb.yaml` | Software Bus, 메시지 ID 를 다루는 CFE_MSG 함수 | `sb_pipe`, `sb_route`, `sb_service` | 14 |
| `osal.yaml` | 이름으로 찾는 OSAL 객체 | `osal_queue`, `osal_binsem`, `osal_countsem`, `osal_mutex`, `osal_task`, `osal_timebase`, `osal_timer` | 34 |
| `es.yaml` | Executive Services | `es_app`, `es_lib`, `es_system_state`, `cds` | 20 |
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
- `codes`: 파일에 나온 상태 코드의 값이다. 헤더에서 기계적으로 뽑는다.

## 검사

```sh
python3 model/cfs-v7.0.1/check_model.py model/cfs-v7.0.1 <번들 뿌리>
```

- YAML 이 읽히는지, 같은 키가 두 번 나오지 않는지 본다.
- 항목마다 필요한 필드가 있고, 상태 이름이 자원 유형에 선언된 것인지 본다.
- `evidence` 의 파일과 줄이 대상 소스에 있는지, API 항목이 그 함수의 정의가 든 범위를 인용했는지 본다.
- 항목에 적은 상태 코드, 이벤트 ID, 매크로, 카운터가 그 항목이나 그것을 품은 항목이 인용한 줄에 나오는지 본다.
- 상태 코드의 값이 헤더와 같은지 본다. `--fix-codes` 를 주면 `codes` 를 헤더에서 다시 만든다.

## v0 에 없는 것

- 파일과 파일 시스템, EVS(이벤트 등록과 필터), TIME(동기 콜백, 1 Hz), FS, 메모리 풀, 범용 카운터, 성능 기록.
- 이벤트 송신이 Software Bus 로 나가는 경로. 지금은 이벤트의 이름만 적는다.
- 명령 코드로 갈리는 메시지. 지금의 키는 메시지 ID 까지다.
- 모델에 든 서비스의 나머지 API 가운데 대상 구성의 앱이 부르는 것: `CFE_SB_AllocateMessageBuffer`, `CFE_SB_SetPipeOpts`, `CFE_TBL_DumpToBuffer`, `CFE_ES_GetTaskInfo`, `OS_TaskInstallDeleteHandler` 등.
