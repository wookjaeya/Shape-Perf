# 설계 (v0)

`CHARTER.md` 의 다섯 pass 를 어떤 프로그램과 파일로 나누는지 적는다. 여기 적힌 파일 형식은 구성 요소 사이의 계약이다. 형식을 바꾸면 이 문서를 같은 커밋에서 고친다.

## 1. 흐름

```
cFS 빌드 트리(compile_commands.json)
   │  tool/scripts/build_bitcode.py          clang 으로 다시 컴파일, 모듈별 링크
   ▼
modules.json + bc/<module>.bc + bc/tables/<table>.bc
   │  tool/extract (resdep-extract, C++/LLVM)  Pass 1–3: 모듈마다 따로
   ▼
facts/<module>.json
   │  tool/resdep (Python)                     Pass 4: 임무 설정과 결합
   ▼                                          Pass 5: API 모델로 추론
events.jsonl, relations.jsonl, report
```

- 모듈은 빌드 대상 하나다(앱 하나, 라이브러리 하나, 코어 서비스 하나, 테이블 이미지 하나). 모듈끼리는 링크하지 않는다.
- 모듈을 넘는 연결은 Pass 4 에서 요약(`facts`)과 임무 설정으로만 한다.

## 2. 입력

| 입력 | 어디서 | 쓰는 곳 |
|---|---|---|
| 모듈별 bitcode | `build_bitcode.py` | Pass 1–3 |
| API 의미 모델 | `model/*.yaml` | Pass 1(관심 API 목록), Pass 4–5 |
| Startup Script | 대상 구성의 `cfe_es_startup.scr` | Pass 4: 앱 이름, 진입 함수, 모듈 파일 |
| 코어 서비스 표 | 코어 모듈 bitcode 의 `CFE_*_ModuleEntry` 초기값. 서비스를 표 하나의 행으로 선언하는 cFE 에서는 그 표의 초기값(3.11 절) | Pass 4: 코어 앱 이름, 주 task 진입 함수 |
| 테이블 이미지 | `bc/tables/*.bc` 의 전역 초기값과 `CFE_TBL_FileDef` | Pass 4: 테이블에 담긴 이름·메시지 ID |

## 3. 계약

### 3.1 `modules.json`

`build_bitcode.py` 가 쓴다. 모듈마다 `name`, `kind`(`app`, `lib`, `core`, `osal`, `psp`, `generated`, `table`), `sources`, `bitcode`, `sha256`.

문서 수준의 항목 가운데 Pass 4 가 읽는 것(없어도 된다):

- `not_analysed`: 시작 스크립트에 있으나 bitcode 가 없는 모듈의 목록. 항목마다 `name` 과 `reason`.
- `cfs_dir`, `source_roots`(`dir`, `in_bitcode`): 소스 경로를 bitcode 안의 이름으로 바꾸는 데 쓴다.
- 모듈의 `sources_in_bitcode`: 변형에서 다시 컴파일한 모듈이 직접 적는 bitcode 안의 이름(`variant/<V>/...`).

테이블 이미지를 가리는 규칙. 기본은 빌드 타깃 이름의 앞머리 `tblobj_` 다. 한 빌드 디렉터리를 여러 cpu 가 같이 쓰는 빌드는 대상 설명(`target.yaml` 의 `bitcode`)에 규칙을 적는다.

- `table_target`: 빌드 타깃 이름의 정규식. cpu 가 여럿이면 이름 붙은 그룹 `cpu` 가 있어야 한다(없으면 오류). cpu 이름은 긴 것부터 맞춘다.
- `table_output`: 그 cFE 의 테이블 규칙이 이미지마다 쓰는 파일(단위의 빌드 디렉터리 기준). 적혀 있으면 이름이 맞고 그 파일이 있을 때만 테이블이다. 이름만 우연히 맞는 앱 타깃을 테이블로 잡지 않기 위한 것이다.
- 두 단위가 한 테이블 모듈이 되면 오류로 멈춘다.

### 3.2 추출기 입력: API 목록

모델에서 기계적으로 만든다(`resdep model apis`).

```json
{ "CFE_TBL_Share": { "args": [ {"index": 0, "role": "out"}, {"index": 1, "role": "key"} ] } }
```

`role`: `key`(자원을 가리키는 이름·ID·경로), `out`(API 가 값을 써 주는 포인터), `fn`(함수 포인터), `val`(그 밖에 기록할 값).

### 3.3 `facts/<module>.json`

추출기(Pass 1–3)가 모듈 하나에서 쓴다.

```json
{
  "module": "cs",
  "functions": [
    {"name": "CS_AppMain", "file": "apps/cs/fsw/src/cs_app.c", "line": 71, "linkage": "external"}
  ],
  "calls": [
    {"caller": "CS_AppMain", "callee": "CS_AppInit", "site": {"file": "...", "line": 80, "col": 14},
     "indirect": false, "fn_args": [ {"index": 2, "fn": "CS_RecomputeAppChildTask"} ]}
  ],
  "api_calls": [
    {"id": "cs#12", "api": "CFE_TBL_Share", "caller": "CS_AttemptTableReshare",
     "site": {"file": "apps/cs/fsw/src/cs_compute.c", "line": 222, "col": 18},
     "args": [ {"index": 0, "value": AV}, {"index": 1, "value": AV} ],
     "result": {"used": true, "tests": [ {"op": "eq", "rhs": AV} ]},
     "guards": [ GUARD ],
     "in_loop": false, "loops": []}
  ],
  "globals": [
    {"name": "CS_TablesTable", "constant": false, "init": AV}
  ],
  "param_flows": [
    {"func": "CreateResource", "param": 0, "to_api_call": "x#3", "to_arg": 1}
  ]
}
```

- `calls` 에는 정의된 함수와 외부 함수로 가는 직접 호출을 모두 적는다. 간접 호출은 `callee: null`, `indirect: true`.
- `fn_args` 는 인자로 넘긴 함수 포인터 상수다. task 진입 함수와 콜백을 찾는 데 쓴다.
- `loops` 는 그 호출을 둘러싼 루프의 머리 블록 번호다. 안쪽 루프가 먼저다. 번호는 함수 안에서 블록이 놓인 순서이고, 루프 계수기 이름 `<함수>:iv<b>:<c>:<s>` 의 `b` 와 같은 수다. 루프는 LoopInfo 의 자연 루프다. `api_calls` 의 호출과, `calls` 가운데 그 모듈에 정의된 함수(API 가 아닌 것)로 가는 직접 호출에 적는다. `in_loop` 은 `loops` 가 비어 있지 않다는 뜻이다. 이 필드가 없는 facts(전에 쓴 것)도 읽는다(3.11 절).
- `globals` 에는 추상 값이 가리킨 전역과, 상수 초기값이 문자열·정수·함수 포인터를 담은 전역을 적는다.
- `param_flows` 는 함수의 매개변수가 API 의 `key` 인자로 흘러가는 경우다. 호출하는 쪽에서 실제 값을 풀 때 쓴다.
- 간접 호출의 매개변수 묶음(`calls[].bound`), 받는 쪽이 고르는 콜백의 행 고정(`calls[].pinned`, `calls[].not_pinned`), 포인터 칸의 일반화(SRC 의 `cell`), 행 복사의 필드 거리와 행, 쓴 호출의 키(SRC 의 `key_at`), 빌드의 닫힌 세계와 멤버 범위 가정의 기록, 그 수(`params`)는 3.12 절이다.

### 3.4 추상 값 `AV` 와 위치 `LOC`

```
AV :=
  {"k":"int","v":2176,"bits":32}
  {"k":"str","v":"SAMPLE_APP.ExampleTable"}        상수 바이트열(NUL 앞까지)
  {"k":"fn","v":"CS_RecomputeAppChildTask"}
  {"k":"addr","loc":LOC}                            어떤 위치를 가리키는 포인터
  {"k":"load","loc":LOC,"from":[SRC,...]}           어떤 위치에서 읽은 값과, 그 위치에 쓴 것들
  {"k":"param","func":"F","index":1}
  {"k":"ret","callee":"G","site":{...}}             접지 못한 호출의 반환값
  {"k":"binop","op":"or","lhs":AV,"rhs":AV}         접지 못한 산술
  {"k":"phi","alts":[AV,...]}                       여러 값 가운데 하나
  {"k":"unknown","why":"indirect call"}

LOC := {"base": "@Global" | "local:<함수>:<이름>" | AV, "path": [ {"field":n} | {"index":n} | {"index":"*"} ]}

SRC :=
  {"init":AV}                                       전역의 초기값
  {"store":AV,"site":{...}}                         일반 저장
  {"api_out":"cs#7","arg":0}                        API 호출이 out 포인터로 써 준 값(핸들, ID, 테이블 주소)
  {"fmt":"%s.%s","args":[AV,...],"site":{...}}      snprintf, strncpy 류로 버퍼에 만든 문자열
  {"copy_from":AV,"site":{...}}                     memcpy, 구조체 대입
  {"bounded_string":AV,"default":AV,"source_size":AV,"dest_size":AV,"fn":...,"site":{...}}  길이 제한 문자열 복사
```

- 모델의 `buffer_transforms`는 자원 사건을 만들지 않는 메모리 보조 API를 정의한다. `CFE_SB_MessageStringGet`은 목적 버퍼 시작 위치를 읽을 때 두 길이 한도와 마지막 NUL을 적용해 이름을 구한다. 길이를 모르는 경우, 복사 쓰기의 위치가 읽는 위치와 정확히 같지 않은 경우(`scope`), 스칼라로 읽는 경우는 값 해소를 보류한다. 다만 문자열을 읽을 때 추출기는 포인터가 가리키는 첫 바이트 하나를 읽는 것으로 보고 그 바이트를 겹치는 쓰기만 모으므로, 복사 뒤에 첫 바이트가 아닌 곳을 덮는 쓰기는 보류되지 않고 보이지도 않는다(아래 "알려진 빈 곳").
- `CFE_TBL_FileDef`의 첫 필드에 이름이 들어 있는 테이블 객체는 초기값이 전부 0이어도 출력한다. 기본 이미지에 비어 있는 테이블이 있는 경우 그 객체의 구조와 행 수를 볼 수 있다. 익명 LLVM 구조체에서 선두 구조체의 디버그 멤버와 IR 필드의 비트 오프셋·폭이 모두 맞고, 건너뛰는 필드가 모두 `undef`일 때는 명시적으로 삽입된 패딩을 제외한다.

- SRC 의 `"cell":"may"`: 포인터를 읽은 칸이 읽기의 칸일 수도 있는 쓰기다(3.12 절). 가능한 쓰기일 뿐이고, 그 값은 `may` 다.
- `api_out` SRC 의 `key_at`: `[{"index": i, "value": AV}]`. 읽은 위치를 쓴 그 호출의 키 인자다(3.12 절). 호출 자신의 인자와 다를 때만 붙는다.
- `LOC.base` 가 `AV` 이면 포인터 값을 거친 접근이다. 예: 테이블 주소를 담은 전역에서 포인터를 읽고, 그 포인터의 `[*].Name` 을 읽는다.
- 전역과 그 필드의 `from` 은 모듈 전체에서 모은다(흐름을 가리지 않는다). 지역 변수의 `from` 은 그 함수 안에서 모은다.
- `index` 가 상수가 아니면 `"*"` 로 적는다.
- `unknown` 에는 까닭을 적는다. 추적 한계에 닿은 것도 까닭으로 적는다.

두 가지 전형:

```
CFE_TBL_GetAddress(&G.TblPtr, G.TblHandle);  name = G.TblPtr[i].Name;  CFE_TBL_Share(&h, name);
  → Share 의 key = {"k":"addr","loc":{"base":{"k":"load","loc":{"base":"@G","path":[{"field":2}]},
                    "from":[{"api_out":"m#4","arg":0}]},"path":[{"index":"*"},{"field":1}]}}

CFE_MSG_Init(&G.Msg, MsgId, Size);  ...  CFE_SB_TransmitMsg(&G.Msg, true);
  → 두 호출의 arg 0 이 같은 {"k":"addr","loc":{"base":"@G","path":[{"field":5}]}} 이다
```

### 3.5 `GUARD`

호출 지점을 지배하는 조건 분기다.

```json
{"lhs": AV, "op": "eq|ne|lt|le|gt|ge", "rhs": AV, "taken": true, "site": {...}}
```

`lhs` 가 앞선 API 호출의 결과이면 `{"k":"ret","callee":"CFE_TBL_Register",...}` 꼴이 되어 "그 호출이 성공한 경로"를 나타낸다. 결과를 지역 변수에 담았다가 검사해도 같은 꼴로 적는다.

### 3.6 API 의미 모델 `model/<버전>/*.yaml`

```yaml
meta:
  cfe: c5fb2b4d
  osal: d2d877a6
resource_types:
  table:
    key: "APP.TableName"
    states: [registered, loaded]
apis:
  CFE_TBL_Register:
    resource: table
    op: register
    args:
      - {index: 0, role: out, what: handle}
      - {index: 1, role: key, normalize: "{app}.{value}"}
    pre: []
    post: [registered]
    success: [CFE_SUCCESS]
    evidence: ["cfe/modules/tbl/fsw/src/cfe_tbl_api.c:57-151"]
  CFE_TBL_Share:
    resource: table
    op: acquire
    args:
      - {index: 0, role: out, what: handle}
      - {index: 1, role: key, normalize: "{value}"}
    pre: [registered]
    post: []
    on_unmet_pre: {returns: CFE_TBL_ERR_INVALID_NAME}
    evidence: ["cfe/modules/tbl/fsw/src/cfe_tbl_api.c:213-229"]
```

- 항목마다 `evidence` 에 대상 버전 소스의 파일과 줄을 적는다. 근거 없는 항목은 넣지 않는다.
- `pre` / `post` 는 자원 상태의 이름이다. 상태를 없애는 동작은 `removes: [registered]` 로 적는다.
- 핸들이나 ID 로 자원을 가리키는 API 는 `role: key, via: handle` 로 적는다. 그 값은 `api_out` 을 따라 그것을 만든 호출의 자원으로 되돌린다.
- 메시지 버퍼처럼 위치로 이어지는 자원은 `via: location` 으로 적는다(`CFE_MSG_Init` 이 그 위치에 메시지 ID 를 묶는다).
- 모델은 대상 버전마다 디렉터리 하나(`model/<버전>/`)이고, 그 안에 서비스마다 파일 하나다.
- `print_functions` 는 메시지와 기록을 찍는 함수다(`CFE_EVS_SendEvent`, `CFE_EVS_SendEventWithAppID`, `CFE_EVS_SendTimedEvent`, `CFE_ES_WriteToSysLog`, `OS_printf`). `format` 은 서식 인자의 번호이고(원형의 `OS_PRINTF` 속성), 그 뒤의 가변 인자는 메시지 글로 서식화된다(구현에서 `vsnprintf` 로 지역 버퍼나 메시지의 글 칸에 쓴다). `vsnprintf` 가 인자를 주소로 따라가는 것은 `%s`(읽음)와 `%n`(씀)뿐이므로, 추출기는 호출마다 상수 서식의 변환을 보고 정수 변환으로 찍는 인자만 받는다(3.12 절). 근거는 원형(헤더)과 구현이다. `check_model.py` 는 인용한 헤더 범위에서 그 함수 이름의 원형(`;` 까지)에 `OS_PRINTF(format + 1, format + 2)` 가 붙었는지 본다. `apis.json` 의 `print_functions` 로 추출기에 간다(5 절, 찍기만 하는 정수 변환).
- 인자의 `extent_arg: k` 는 그 함수가 그 포인터 인자로 닿는 바이트가 [0, k 번 인자) 라는 뜻이다(`what` 이 크기인 인자를 가리킨다. 근거는 `memset`·`memcpy`·메시지 큐 호출의 줄). 코드가 빌드에 없는 피호출 함수의 멤버 범위 판정에 쓴다(5 절).
- `message_size`(sb.yaml)는 메시지 머리말의 크기 칸(`field`: 바이트 위치와 길이, `size_offset`: 크기 = 칸의 값 + 이 수, `field_max`)과, 그 칸을 정하는 함수(`set_by`: 메시지 인자와 크기 인자)와, 머리말이 주는 만큼 메시지를 복사하는 함수(`copies_by_size`: 메시지 인자, 복사 줄 `sites`, 메시지를 쓰지 않으면 `reads_only`)다. 추출기는 호출 지점에서 크기 칸이 보일 때만 쓴다(5 절). `check_model.py` 는 정의를 담은 .c 범위, `sites` 가 인용한 범위 안의 `memcpy`·`memmove` 줄인지, `reads_only` 의 원형이 메시지를 `const` 포인터로 받는지 본다. `const` 원형만으로는 쓰지 않는다는 것이 보이지 않는다(C 에서 `const` 를 뗀 포인터로 쓸 수 있다). 그래서 `reads_only` 의 근거는 소스를 읽은 것이고 항목의 `evidence` 와 `notes` 에 적는다. `check_model.py` 는 `const` 만 본다.
- `format_functions`, `read_only_functions`(libc.yaml)는 C 라이브러리 함수다(서식화해 버퍼에 쓰는 함수: `destination`, `size`, `format`. 문자열을 읽기만 하는 함수: `args`). 근거는 번들의 줄이 아니라 C 표준의 절(`standard`: `C11 7.21.6.5` 따위)이다. `apis.json` 으로 추출기에 간다(3.12 절, 5 절). 이 파일은 G3 에 쓰는 함수만 적은 최소 목록이다(`model/README.md` "목록의 선택 기준"). 추출기가 기대는 C 라이브러리 함수는 이 밖에도 코드에 있다(3.12 절 요약의 `kLibSizes`, `kLibInto`).

### 3.7 `events.jsonl`

Pass 4 의 출력. 한 줄이 사건 `e = (a, t, r, o, c, l)` 하나다.

```json
{"id": "cs#12", "app": "CS", "layer": "user-app", "module": "cs",
 "tasks": ["CS:main"],
 "resource": {"type": "table", "key": "SAMPLE_APP.ExampleTable",
              "resolution": "must|may|unknown", "source": "table-image CS.DefTablesTbl", "alts": []},
 "op": "acquire", "api": "CFE_TBL_Share",
 "cond": [GUARD], "in_loop": false,
 "loc": {"file": "apps/cs/fsw/src/cs_compute.c", "line": 222}}
```

- `app` 은 Startup Script 의 앱 이름, 또는 코어 서비스 표의 이름이다.
- `layer`: `user-app`, `core-service`, `library`.
- `tasks`: 이 호출이 든 함수에 닿는 진입 함수들. 주 task, 자식 task(`APP:child:<진입 함수>`), 콜백(`APP:callback:<함수>`).

### 3.8 `relations.jsonl`

Pass 5 의 출력.

```json
{"provider": "sample_app#3", "consumer": "cs#12",
 "resource": {"type": "table", "key": "SAMPLE_APP.ExampleTable"},
 "match": "must|may",
 "level": "association|resource_dependency|required_candidate|unknown",
 "state": "registered",
 "layer": "app-app|core-app|core-core|same-app",
 "checks": {"other_providers": 0, "initial_state_satisfies": false,
            "consumer_on_failure": "returns_error|retries|ignores|unknown",
            "state_can_be_removed": true},
 "why_unknown": null}
```

- `association`: 같은 자원에 닿는다.
- `resource_dependency`: 제공 쪽 `post` 가 사용 쪽 `pre` 의 상태를 만든다. 이 연구가 찾는 관계다(`CHARTER.md` 0.1 절).
- `required_candidate`: `resource_dependency` 이고, 초기 상태가 전제를 만족하지 않고, 다른 제공자가 없고, 사용 쪽이 실패를 견디지 않고, 실패한 호출이 다시 실행되는 것이 보이지 않는다(3.11 절 "재시도 검사"). `checks` 에 판단 근거를 남긴다.
- 모델이 어떤 상태를 다른 자원 유형의 인스턴스마다 있다고 적으면(`resource_types.<t>.scoped_by`), 제공 쪽과 사용 쪽 호출이 둘 다 그 유형의 키를 가지고 그것이 다를 때 짝짓지 않는다. 예: 구독은 파이프 하나의 수신 대상이라, 다른 앱의 구독은 이 앱 파이프의 수신을 충족하지 않는다. 송신은 파이프를 가리키지 않으므로 이 제약을 받지 않는다.
- 모델의 키가 상수인 유형(서비스 하나의 상태)에서 전제·결과로 이어지지 않는 쌍은 모든 호출자 쌍이므로 association 으로 쓰지 않고 센다(`singleton_associations`).
- `same-app` 층은 후보 조건(`a_i != a_j`)의 밖이다. 같은 행위자 안의 task 사이는 고전적인 경쟁 조건이라 이 연구의 결과에 넣지 않는다(`CHARTER.md` 7 절 2). 범위를 보여 주는 부산물로만 센다.
- 행위자는 그 동작을 실행하는 task 의 소유자(앱 또는 서비스)다. 코드가 든 모듈로 정하지 않는다.

### 3.9 v0 구현이 더한 것

첫 통합 실행(2026-12-02)에서 맞춘 계약이다. 자세한 것은 각 구성 요소의 README 에 있다.

- API 목록(3.2): 인자에 모델의 `via` 를 싣는다. `via: location` 인 키는 주소 자체가 키라서 추출기가 그 바이트의 쓰기를 모으지 않는다.
- facts(3.3): `tool`, `params`(한계값, `bound_hits`, `api_args_cut`) 절. 간접 호출의 `target`. 이름에 `/` 가 든 모듈은 `facts/tables/<name>.json`.
- AV(3.4): 초기값의 `struct`, `array`, `zeros`. `int` 의 `s`(부호 있는 값), `load` 의 `bits`, 한계에 닿은 값의 `cut`. 비교도 `binop`.
- LOC(3.4): 끝의 0 오프셋 단계(`{field:0}`, `{index:0}`)는 적지 않는다(IR 이 `&G.첫필드` 를 `@G` 로 접는다). 바이트 거리는 `{offset:n}`. 루프에서 원소 단위로 나아가는 포인터는 `{index:"*"}` 다.
- SRC(3.4): `fn`(쓴 라이브러리 함수), `scope`(`enclosing`, `maybe_enclosing`, `part`), `{passed_to, arg, site}`(주소가 정의 없는 함수로 넘어감).
- GUARD(3.5): `unsigned`. switch 는 `eq` 와 경우 값의 `phi`. 비교가 아닌 조건은 `lhs != 0`.
- 모델(3.6): `on_unmet_pre` 는 상태마다 `{returns, events, tolerated, ...}`. 키 꼴 `{arg, normalize|via}`, `{const}`, `{caller: true}`, `{script_field: i}`, `{core_entry_field: F}`, `{through_link: l, of_arg: i}`. `links`(파이프-메시지 ID 구독 연결), `non_api_ops`(API 가 아닌 동작: 기동, 명령, 정리), `codes`, `value_wrappers`.
- 사건(3.7): `call`, `actor`, `actor_kind`, `function`, `context_reason`, `effect`(`api` 또는 `also[i]`), `when`, `result`, `non_api_op`, `start_position`(3.13 절). id 는 `<call>`, 키 대안마다 `/k<j>`, 라이브러리 코드를 부른 행위자마다 `@<ACTOR>`, `also` 효과마다 `+also<i>`, 모델 동작은 `startup:<줄>:<op>`, `core:<이름>:<op>`, `step:<키>:<op>`(3.13 절), `model:<op>`. `resource` 에 `reasons`, `unresolved_parts`, `counts`.
- 관계(3.8): `provider_actor`, `consumer_actor`, `provider_op`, `consumer_op`, `removals`, `candidate_providers`(unknown 행). `checks` 에 `other_provider_actors`, `unmet_pre_tolerated`, `consumer_tests_unmet_codes`, `provider_starts_consumer`, `provider_runs_before_consumer`, `consumer_may_run_before_provider`·`start_order`·`initial_state_from`(3.13 절), `removed_by_non_api_ops`, `not_required_because`. 층 `other`(구성에 없는 행위자), unknown 행은 층 `null`.
- 필수 후보의 두 검사: 사용 쪽이 결과를 그 상태가 없을 때의 반환 코드와 비교하면(`consumer_tests_unmet_codes`) 그 결과를 따로 다루는 것이라 후보로 올리지 않는다. 제공 동작이 사용 쪽 행위자의 주 task 를 띄우는 동작이면(`provider_starts_consumer`: 모델의 `fn.runs_in: new task` 이고 키가 그 행위자) 순서가 구조로 정해져 있어 후보로 올리지 않는다. 제공 동작이 플랫폼 시작 task 에서만 도는 플랫폼의 동작이면(`provider_runs_before_consumer`, 4.1 절) 사용 쪽 행위자는 그때 아직 없어 순서가 구조로 정해져 있다. 이 관계는 `resource_dependency` 로 두고 `not_required_because` 에 `provider_runs_before_consumer` 를 적는다.
- 출력 파일: `unresolved.json`, `contexts.json`, `run.json`(매개변수, 입력 sha256, 한계에 닿은 수), `same_actor.jsonl`, `unprovided.jsonl`, `rows_without_key.jsonl`(3.11 절), `infer_run.json`, `report.md`, `report.json`.

### 3.10 구성 값으로 본 켜짐·꺼짐 `activity`

사건의 `cond` 는 그대로 둔다. Pass 4 가 그 조건들을 구성 값으로 평가한 결과를 사건의 `activity` 에 붙이고, Pass 5 가 관계에 옮긴다. 4.1 절의 넷째 규칙을 구현한 것이다.

추출기가 덧붙이는 것(모두 더해진 필드다. 없어도 Pass 4 는 돈다):

- 변수 첨자 걸음에 그 첨자인 SSA 값의 이름: `{"index":"*","var":"<함수>:<이름>","n":<원소 수>}`. 이름은 명령이면 `%<번호>`, 매개변수면 `arg<k>` 이고 확장(`zext`, `sext`)을 거쳤으면 `:z`, `:s` 가 붙는다. 루프 머리 블록 `b` 에서 상수 `c` 로 시작해 한 바퀴에 상수 `s` 씩 나아가는 계수기는 정수든 포인터든 `iv<b>:<c>:<s>` 다. 같은 머리의 두 계수기가 `c` 와 `s` 가 같으면 매 바퀴 같은 행을 가리키므로 이름이 같다(`++ConfigEntry; ++LocalStateEntry;`). `n` 은 배열 길이를 알 때만 적는다.
- 쓰기 `SRC` 에 `dst`, `in`: 읽은 위치를 꼭 맞게 쓴 `store` 또는 `bounded_string`의 목적지 경로(첨자 변수 포함)와 그 쓰기가 든 함수.
- guard 의 피연산자 안에 든 쓰기(`store`, `copy_from`, `fmt`, `passed_to`)에 `sid`, `in`: 그 쓰기의 번호와 그 쓰기가 든 함수. 번호는 `stores` 절의 기록을 가리킨다.
- `dst` 와 `sid` 는 서로 따로 붙는다. 한 쓰기가 둘 다 가질 수 있고, `sid` 와 `in` 만 있고 `dst` 가 없을 수 있다(첨자 변수가 없는 목적지). `dst` 나 `sid` 가 있으면 `in` 이 있다. 추출기 시험의 형식 검사(`tool/tests/extract/test_extract.py` 의 `check_facts`)가 이 규칙을 본다.
- `stores` 절: `{"sid": n, "in": "<함수>", "site": {...}, "sure": true|false, "guards": [GUARD]}`. `guards` 는 그 쓰기를 지배하는 분기다(호출의 guard 와 같은 방법). `sure` 는 "그 함수에 들어와서(루프라면 그 바퀴에서) guard 가 모두 성립하면 그 쓰기가 반드시 실행된다"를 추출기가 보였다는 뜻이다. 보이는 방법은 아래 "복사의 증명"에 있다.
- `GUARD` 에 `bits`(비교하는 폭), `lext`/`rext`(피연산자가 좁은 값의 확장이면 `z` 또는 `s`), `switch`(switch 에서 온 조건: `rhs` 는 case 값의 집합이다), `lvar`/`rvar`(피연산자가 첨자 변수 그 자체이면 그 이름. 루프의 `i < N` 이 여기에 든다), `gap`(`stores` 에서만. 아래).
- `calls` 의 직접 호출 가운데 그 모듈에 정의된 함수를 부르는 것에 `guards`: 그 호출 지점을 지배하는 분기. 호출한 쪽의 조건을 볼 때 쓴다.
- guard 의 피연산자 안에서만: 상수가 아닌 값을 자르는 형 변환은 그 값에 `"trunc": <비트>`, `binop` 에는 연산이 이루어지는 폭 `"bits"`.

첨자 변수를 지우는 곳(추출기). 이름이 남아 있으면 "그 호출 지점에서 그 변수의 지금 값"이라는 뜻이어야 하기 때문이다.

- `phi` 를 지날 때: 변수를 정의한 블록이 그 `phi` 의 블록을 엄격히 지배하지 않으면 지운다. 앞 바퀴에서 읽은 값을 다음 바퀴에 검사하는 경우가 여기서 걸린다.
- 매개변수를 호출 지점의 인자로 바꿀 때: 그 호출 명령이 든 함수의 변수만 남긴다. 불리는 함수 자신의 변수는 지운다(재귀).
- 정의된 함수의 반환값을 접을 때: 호출한 함수의 변수만 남긴다.
- 변수만 다른 두 대안은 하나로 합치고 변수를 지운다. 그래서 값의 구조와 대안의 수는 변수를 적기 전과 같다.

조건의 갈래(Pass 4, 호출마다 조건 하나씩):

| 갈래 | 뜻 |
|---|---|
| `configuration` | 피연산자가 구성 값을 읽는다. 구성 값은 기본 테이블 이미지의 값과 전역의 0 이 아닌 초기값이다. 읽기가 구성 객체에 닿았으나 값을 내지 못한 것도 여기에 든다(판정은 `undecided`). 갈래는 읽기가 성공했는가가 아니라 무엇을 읽는가로 정한다 |
| `run-time` | API 반환값, 루프 계수기, 매개변수, 메시지에서 온 값, 프로그램이 쓰기만 하는 위치, 기본 이미지가 없는 테이블의 내용, 제어 흐름이 고른 상수. 손대지 않고 까닭별로 센다 |
| `not evaluated` | 구성 값을 읽는지 알 수 없고 평가도 못 했다(한계, 지원하지 않는 꼴). 까닭별로 센다 |

구성 조건의 판정(`taken` 쪽으로 가는가):

| 판정 | 뜻 |
|---|---|
| `holds` | 검사 지점에 닿는다고 본 구성 원천의 값 모두가 조건을 만족한다 |
| `fails` | 그 값 가운데 만족하는 것이 없다 |
| `some` | 섞여 있다 |
| `undecided` | 구성 값을 읽지만 정하지 못했다. 까닭을 적는다(예: 좁은 값의 확장 방식이 기록되지 않았고 최상위 비트가 1 이다. 검사하는 함수 안에서 그 위치를 쓴다. 테이블 이미지에서 값을 읽지 못했다) |

"검사 지점에 닿는다고 본 구성 원천"은 아래 "같은 위치의 다른 쓰기"의 규칙으로 정한다. 판정은 모든 실행에 대한 말이 아니다. 아래 "가정"과 "`on` 이 말하는 것과 말하지 않는 것"을 같이 읽는다.

- 값은 읽은 폭으로 다룬다. 비교는 `bits` 폭에서 하고 `unsigned` 가 없으면 부호 있는 비교다. 좁은 값은 `lext`/`rext` 대로 늘린다. 기록이 없으면 두 방식의 결과가 같을 때만 쓴다.
- 문자 배열을 8 비트로 읽으면 첫 바이트다(`if (chan[i].sem_name[0])`).
- 모두 0 인 행도 값이다(키를 풀 때는 건너뛰지만 조건에서는 0 으로 읽는다).
- `switch` 는 값이 case 집합에 드는가로 본다.

같은 위치의 다른 쓰기. 구성 값을 복사해 둔 위치(`Local[i].Rate = Tbl[i].Rate`)를 읽는 조건은, 그 위치에 쓰는 것들을 다음과 같이 나누어 판정한다.

| 쓰기 | 다루는 법 |
|---|---|
| 구성 값의 복사 | 값의 원천이다. 다만 그 복사를 지배하는 조건(`stores` 의 `guards`)이 읽는 행에서 `fails` 이면 그 행의 원천이 아니다(뺀 수 `copies_excluded_by_their_guards`) |
| 복사하는 함수 안의 상수 저장 | 같은 초기화의 일부로 본다(`if (...) x = Tbl.v; else x = 0;`). 그 저장의 조건이 `fails` 가 아니면 그 상수도 가능한 값이다 |
| 처음 0 (0 초기값, 0 으로 채우는 `memset`) | 가능한 값이다. 읽는 행에 대해 복사가 실행된다고 증명될 때만 뺀다(아래 "복사의 증명"). 매개변수 `guard_initial_zero`, 뺀 수와 남긴 수를 센다 |
| 자기 값으로 계산한 저장 (`x--`, `x = x + c`) | 어느 함수에 있든 판정을 `undecided` 로 만든다. 검사하는 값이 복사된 값이 아니기 때문이다 |
| 순환이 끊긴 값으로 계산한 저장 | 추출기는 값을 적다가 지금 적고 있는 읽기로 돌아오면 그 자리를 `{"k":"unknown","why":"cyclic value"}` 로 끊는다. 산술의 피연산자가 그렇게 끊긴 저장(`add(cyclic value, -1)`)도 어느 함수에 있든 판정을 `undecided` 로 만든다. 끊긴 자리는 그 저장이 읽는 위치의 쓰기 안까지 따라가 찾는다. `Tmp = x; x = Tmp - 1` 은 끊긴 값이 `Tmp` 의 쓰기에 있고 뺄셈이 그 위에 있다. `Tmp = x - 1; x = Tmp` 는 뺄셈이 `Tmp` 의 쓰기 안에 있다. facts 는 끊긴 읽기가 어느 위치의 것인지 적지 않는다. 그래서 자기 참조라고 부르지 않고 "순환이 끊긴 값으로 계산했다"고 적고 센다(`writes_computed_from_a_cyclic_value`). 같은 까닭으로, 스스로 세는 다른 위치를 복사해 넣는 저장(`x = Ticks`, 다른 곳에서 `Ticks++`)은 둘째 꼴과 facts 가 같아 구별하지 못하고, 똑같이 `undecided` 다. 산술 없이 끊긴 값만 고르거나 돌려 놓는 것(`x = c ? x : 3`, `Tmp = x; x = Tmp`)은 값을 그대로 두는 것이라 여기에 들지 않는다 |
| 검사하는 함수 안의 저장, API 의 out 인자, 주소 전달 | 판정을 `undecided` 로 만든다. 검사 앞에서 실행될 수 있고, 함수 안의 순서는 보지 않는다 |
| 검사하는 함수 안의 구성 값 복사 | 값의 원천이지만 처음 0 을 빼지 않는다(복사가 검사 뒤에 있을 수 있다) |
| 다른 함수의 상수 저장, 계산한 값, API 의 out 인자, 주소가 넘어간 함수 | 판정에 넣지 않고 `other_writers` 에 위치와 함께 적는다. 명령 처리기가 켜는 경우가 여기에 든다 |
| 범위를 정하지 못한 쓰기(`scope: maybe_enclosing`) | `other_writers` 에 `weak: true` 로 적는다. 그 위치를 쓰는지 추출기가 정하지 못한 것이다. 정확히 맞는 API out 이 있으면 키와 같은 규칙(5 절 `weak_sources`)으로 뺀다 |

그래서 `off` 는 "기본 구성으로는 꺼져 있고, 이 위치들에서 바뀔 수 있다"로 읽는다.

복사의 증명. 처음 0 을 빼려면 읽는 행에 대해 복사가 실행된다는 것을 보여야 한다. 다음이 모두 성립해야 한다.

1. 추출기가 그 저장에 `sure: true` 를 주었다. 조건은 둘이다. 그 저장을 둘러싼 루프마다 나가는 곳이 루프 머리 하나뿐이다(`break` 나 `return` 이 없다). 함수 입구에서 그 저장까지 지배 사슬의 이웃한 두 블록 사이에서, 뒤 블록이 앞 블록을 뒤지배하거나, 앞 블록의 조건 분기 가운데 그 저장을 지배하는 쪽으로 가면 뒤 블록에 반드시 닿는다. `a || b` 뒤의 저장은 이것을 통과하지 못한다.
2. 사슬의 두 블록 사이가 그렇게 이어지지 않으면 그 사이의 분기를 `gap: true` 로 `guards` 에 적는다. 이 분기가 모두 호출 결과의 검사(`ret`)일 때만 인정한다. API 가 실패해 일찍 돌아가는 경우를 넘기기 위한 것이다.
3. 그 저장의 `guards` 가 읽는 행에서 모두 성립한다. 구성 조건은 `holds` 여야 한다. 첨자 변수와 상수의 비교(`lvar`/`rvar`)는 고정된 행 값으로 계산하고, 0 에서 1 씩 세는 계수기이면 그 행 앞의 모든 행에서도 성립해야 한다. 호출 결과의 검사는 통과한다고 가정한다(수 `copy_guards_on_call_results_assumed`). 그 밖의 실행 시점 조건이 있으면 증명하지 못한 것이다.
4. 그 저장이 검사하는 함수 안에 있지 않다.

복사의 조건은 한 단계만 평가한다. 복사의 조건이 다시 복사된 위치를 읽으면 그 안쪽 복사는 증명하지 않는다(처음 0 이 남는다). `if (x == 0) { 호출; x = Tbl.v; }` 를 다른 함수에서 읽는 경우가 여기서 `some` 이 된다.

쓰는 호출이 꺼진 위치. 어떤 위치를 쓰는 것이 처음 0 과 API 의 out 인자뿐이고 그 API 호출의 사건이 모두 `off` 이면, 그 위치는 기본 구성에서 0 으로 남는다고 본다. `basis` 에 그 호출을 적는다(수 `writers_that_are_off_calls`). CF 의 `sem_id` 가 이 경우다.

호출한 쪽의 조건. API 호출이 든 함수의 호출 지점이 모두 그 모듈 안의 직접 호출이면, 호출 지점의 `guards` 를 같은 방법으로 평가해 사건에 더한다(`activity.callers`).

- 호출 지점을 모두 아는 경우만이다. 주소가 잡힌 함수, 다른 모듈에서 불리는 함수, 호출 지점이 없는 함수는 보지 않는다. 그런 사건에는 `activity.callers_unknown` 에 까닭을 적는다. 수는 단위별로 셋이다: 함수(`callers.functions_without_known_callers_by_reason`), 효과(`effects_…`), 사건(`events_…`).
- 진입 함수는 다르다. 그 위에 호출한 쪽이 없으므로 "모르는" 것이 아니다. 그런 사건에는 `activity.entry_function: true` 를 적고 따로 센다(`functions_that_are_entry_functions`, `effects_in_entry_functions`, `events_in_entry_functions`).
- 판정의 단위는 호출 경로다. 경로는 API 호출이 든 함수에서 한도까지 거슬러 오른 호출 지점의 사슬 하나이고, 그 위의 조건(자기 함수의 것과 각 호출 지점의 것)은 모두 통과해야 한다. 경로의 상태는 `off` > `undecided` > `some` > `on` > `ungated` 순으로 합친다.
- 평가하지 못한 조건은 그것이 놓인 경로 전체에 센다. 자기 함수에 있든 호출한 쪽에 있든 같다. 경로의 구성 조건이 `on` 이나 `some` 을 주는데 그 경로에 평가하지 못한 조건이 하나라도 있으면 그 경로는 `undecided` 다(`status_reason`, 호출한 쪽에서 온 수는 `callers.guards_not_evaluated`). `on` 은 "조건이 모두 성립한다", `some` 은 "행에 따라 성립한다"는 말인데, 평가하지 못한 조건이 성립하지 않는 구성 조건이면 둘 다 틀린 말이 되기 때문이다. `off` 는 그대로다(성립하지 않는 조건 하나로 충분하다). `ungated` 도 그대로다(아무 말도 하지 않는 상태이고 수만 남긴다).
- 경로가 여럿이면 함수는 그 가운데 어느 것으로든 불리므로 가장 너그러운 경로를 쓴다. 순서는 조건이 없는 경로 > `on` > `some` > 구성 조건 없이 평가하지 못한 조건만 있는 경로 > `undecided` > `off` 다. 평가하지 못한 조건만 있는 경로는 아무것도 알려진 것이 없는 경로다. 그래서 조건이 모두 평가되어 성립하는 경로의 자리를 빼앗지 않는다. 한 경로는 성립하는 구성 조건 아래에 있고 다른 경로는 평가하지 못한 조건 아래에 있으면 사건은 `on` 이다.
- 조건도 없고 평가하지 못한 조건도 없는 경로가 하나라도 있으면 호출한 쪽은 아무 말도 하지 않는다.
- 경로들이 서로 같지 않을 때, 곧 조건 없는 경로 옆에 다른 경로가 있거나 평가하지 못한 조건이 일부 경로에만 있을 때, 사건의 `activity.caller_paths` 에 수를 남긴다(`paths`, `without_guards`, `with_guards_not_evaluated`, `with_configuration_guards`). `callers.guards_not_evaluated` 는 상태를 준 경로 하나의 수다.
- 위로 `caller_guard_depth` 단계까지 본다. `callers.bound_hits.caller_guard_depth` 는 걸음이 멈춘 (모듈, 함수, 행위자, 깊이)의 수다. 그 아래에 있는 효과와 사건의 수는 `effects_below_caller_guard_depth`, `events_below_caller_guard_depth` 다.
- 경로의 끝이 진입 함수이면 그 경로는 처음부터 본 것이다. 끝이 다른 곳(포인터로 불리는 함수, 다른 모듈에서 불리는 함수, 호출 지점이 없는 함수, 한도)이면 그 위의 조건은 보지 못한 것이다. 그런 경로가 있는 사건에는 `activity.caller_paths_not_followed` 에 `{끝난 까닭: 경로 수}` 를 적는다(수 `effects_with_caller_paths_not_followed`, `events_with_caller_paths_not_followed`).
- 호출한 쪽의 조건에는 행 대응을 하지 않는다. 키의 행과 호출한 쪽 조건의 행이 같다는 증명이 없으므로, 섞여 있으면 `some` 이다.

행 대응의 증명 규칙. 키의 대안과 조건의 값이 같은 테이블의 행에서 올 때, 대응을 가정하지 않는다.

1. 키 인자의 값과 구성 조건의 피연산자에, 메모리를 거치지 않고 닿는 경로 걸음에 같은 첨자 변수가 있어야 한다. 추출기의 지우기 규칙 때문에 그 이름은 호출 지점에서 한 값이다(조건 분기는 호출 지점을 지배한다).
2. 그 변수를 행 하나에 고정하고 키와 조건을 다시 평가한다. 행 수는 `n` 이나 읽은 배열의 길이에서 온다. 시도하는 행 조합은 `max_rows` 까지다(넘으면 대응하지 않고 센다).
3. 메모리에서 다시 읽은 값은 쓴 곳에서 평가한다. 읽는 쪽의 고정은 쓴 쪽 변수에 이름으로는 넘어가지 않는다. 쓴 쪽 `dst` 경로가 읽은 경로와 같은 꼴일 때만, 같은 자리의 변수에 같은 행을 준다(`Dst[v].x = Tbl[v].y` 를 행 r 에서 읽으면 v = r). 목적지가 다른 상수 행이면 그 쓰기는 뺀다.
4. 위치로 묶인 키(`CFE_MSG_Init` 이 묶고 `CFE_SB_TransmitMsg` 가 보낸다)는 묶는 호출의 위치 인자 경로로 같은 방식으로 넘긴다.
5. 키 대안 k 가 나오는 행들에서 행마다 상태를 구한다. 모두 `on` 이면 `on`, 모두 `off` 면 `off`, 아니면 `some`(또는 `undecided`).
6. 행을 고정해도 정해지지 않았던 조건의 값이나 판정이 하나도 달라지지 않으면 대응은 증명된 것이 아니다(`proven: false`, 까닭 "the guarded value is not tied to the row of the key"). `Local[i + 1] = Tbl[i].State` 를 `Local[k]` 로 읽는 경우다.
7. 증명하지 못하면 판정은 `some` 으로 남고 `correlation.reason` 에 까닭을 적는다. 까닭별 수는 효과 단위와 사건 단위로 따로 센다(`effects_not_correlated_by_reason`, `events_not_correlated_by_reason`).

가정. 판정과 상태는 다음을 가정한다. 증명하지 않는다.

1. 첨자 계산은 넘치지 않는다(행은 객체 안에 있다).
2. 위치는 facts 의 base 와 path 로 같다고 본다(3.4 절과 같은 가정).
3. 구성 값을 복사하는 함수는 검사보다 먼저 실행된다(초기화가 먼저다). 함수 사이의 실행 순서는 보지 않는다. 처음 0 을 뺀 판정과, 복사하는 함수의 상수를 원천으로 넣은 판정이 이 가정 위에 있다.
4. 복사를 지배하는 조건 가운데 호출 결과의 검사는 통과한다(초기화의 API 호출은 성공한다).
5. 호출은 돌아온다(`sure` 는 돌아오지 않는 호출을 보지 않는다).

사건의 `activity`:

```json
{"status": "on|off|some|undecided|ungated",
 "basis": "default table image SCH_LAB.Schedule",
 "guards": [ {"site": {"file": "...", "line": 125}, "op": "ne", "taken": true, "verdict": "holds",
              "lhs_values": [40], "rhs_values": [0], "basis": ["default table image SCH_LAB.Schedule"],
              "counts": {"initial_zero_sources_dropped": 2, "copy_guards_on_call_results_assumed": 7},
              "notes": ["처음 0 을 남긴 까닭(남겼을 때)"]} ],
 "other_writers": [ {"kind": "store", "site": {"file": "...", "line": 107}},
                    {"kind": "api_out", "by": "...", "call": "x#3", "scope": "maybe_enclosing", "weak": true} ],
 "run_time_guards": 4,
 "guards_not_evaluated": 1,
 "status_reason": "1 guard(s) of the call were not evaluated",
 "callers": {"status": "off", "own_status": "ungated", "call_sites": 1,
             "guards": [ {"caller": "F", "callee": "G", "call_site": {...}, "site": {...}, "verdict": "fails", ...} ]},
 "correlation": {"proven": true, "variables": ["SCH_LAB_AppMain:iv12:0:1"], "rows": [0], "rows_total": 1}}
```

- `ungated`: 구성 조건이 하나도 없다. `off`: 구성 조건 하나 이상이 `fails`. `on`: 구성 조건이 있고 모두 `holds`. 그 밖은 `undecided`(하나라도 `undecided`) 또는 `some`.
- 구성 조건이 `on` 이나 `some` 을 주어도 호출 경로 위에 평가하지 못한 조건(자기 함수의 `guards_not_evaluated`, 호출한 쪽의 `callers.guards_not_evaluated`)이 있으면 `undecided` 다(`status_reason`). 그 조건이 성립하지 않는 구성 조건일 수 있기 때문이다. `off` 는 그대로다. 구성 조건이 없으면 `ungated` 로 남고 `guards_not_evaluated` 에 수가 남는다.
- 그 밖의 필드: `callers_unknown`(호출 지점을 다 알지 못하는 까닭), `entry_function`(진입 함수 안의 호출), `caller_paths`(경로들이 서로 같지 않을 때 경로별 수), `caller_paths_not_followed`(진입 함수에서 끝나지 않는 경로). 뜻은 위 "호출한 쪽의 조건"에 있다.
- `callers` 가 있으면 `status` 는 자기 조건과 호출한 쪽을 합친 것이고, `callers.own_status` 가 자기 조건만의 상태다.
- `guards` 에는 구성 조건만 든다. 값은 `guard_values_shown` 개까지 적고 넘으면 `values_total` 에 수를 적는다. `other_writers` 는 `guard_writers_shown` 개까지다.
- 키 대안마다 나뉜 사건(`x#4/k0`)은 행 대응이 증명되면 대안마다 상태가 다를 수 있다.
- 모델 동작에서 만든 사건(`startup:…`)은 조건이 없어 `ungated` 다.

`on` 이 말하는 것과 말하지 않는 것.

- `on` 은 "기본 테이블 이미지의 값으로는, 찾아낸 구성 조건이 모두 성립한다"는 뜻이다.
- 관계의 `on` 은 "구성 조건을 가진 쪽의 조건이 성립한다"는 뜻이다. 구성 조건이 없는 쪽(`ungated`)은 아무것도 확인해 주지 않는다. 그쪽이 이 구성에서 실행된다는 말이 아니다. 한쪽만 `on` 인 관계와 양쪽이 `on` 인 관계는 보고서의 표에서 나누어 센다(아래 "표가 보여 주는 것").
- 실행 시점 조건에 대해서는 아무것도 말하지 않는다. `run_time_guards` 가 그 수다.
- 나중에 적재되는 테이블에 대해서는 말하지 않는다. `off` 도 마찬가지다.
- `on` 과 `off` 는 위 "가정"의 3–5 위에 있다. 초기화가 먼저 실행되고 그 API 호출이 성공한다는 것이다. 그 가정이 쓰인 조건에는 `counts` 가 붙는다.
- `off` 는 기본 구성에서의 말이다. `other_writers` 의 위치에서 실행 중에 바뀔 수 있다.
- `ungated` 는 "구성 조건을 찾지 못했다"는 뜻이지 "구성과 무관하다"는 뜻이 아니다. 찾지 못하는 꼴은 아래 "알려진 빈 곳"에 있다.

알려진 빈 곳(개발 대상에서 손으로 확인한 것. 수는 `records/` 의 측정에 적는다).

- 호출한 쪽의 조건은 호출 지점을 모두 아는 함수에서만 본다. 함수 포인터로 불리는 처리기 안의 호출은 그 처리기를 고르는 조건을 보지 못한다.
- 찾기 함수가 돌려준 포인터가 널인가로 갈리는 호출은 그 찾기가 테이블에서 무엇을 찾는지 보지 않는다. CS 의 체크섬 호출 8 개가 여기에 들고 모두 `ungated` 로 나온다. 둘로 갈린다. 앱 쪽 셋(`cs#46`–`cs#48`, `cs_compute.c:307`, `:311`, `:317`)은 기본 앱 테이블의 행이 모두 EMPTY 라서 주기 경로와 명령 경로가 다 닫혀 있다. 테이블 쪽 다섯(`cs#41`–`cs#45`, `cs_compute.c:143`, `:169`, `:191`, `:219`, `:222`)은 기본 테이블의 0 행이 DISABLED 상태의 `SAMPLE_APP.ExampleTable` 이다. 주기 경로는 ENABLED 인 행만 고르므로 닫혀 있고(`cs_utils.c:604`), 이름으로 다시 계산하라는 명령의 경로는 EMPTY 가 아닌 행이면 열려 있다(`cs_utils.c:435-436`, `cs_table_cmds.c:153`). 그래서 테이블 쪽은 "꺼짐" 하나로 말할 수 없고 경로마다 따로 판정해야 한다.
- 다른 모듈의 술어 함수(`CFE_SB_IsValidMsgId`)는 평가하지 않는다. 그 반환값을 검사하는 조건은 실행 시점 조건이다(TO_LAB, HK, DS 의 구독).
- 테이블 이름을 루프에서 만드는 경우(MD 의 `DWELL_TABLE%d`)는 어느 이미지인지 정하지 못해 `undecided` 다.
- 문자열 키를 읽을 때 추출기는 첫 바이트 하나를 읽는 것으로 보고 그 바이트를 겹치는 쓰기만 모은다. 그래서 길이 제한 복사(`CFE_SB_MessageStringGet`)나 `snprintf` 로 만든 버퍼를 뒤에서 첫 바이트가 아닌 곳에 덮는 쓰기(`buf[5] = 'X'`, 같은 버퍼의 `buf + 6` 에 하는 둘째 복사)는 facts 에 없고, 키는 앞 복사의 값 그대로 `must` 로 나온다. 같은 꼴의 fixture 네 개(첫 바이트에 `'\0'`, `snprintf` 뒤의 `buf[5]`, 복사 뒤의 `buf[5]`, 같은 버퍼의 `buf + 6` 에 하는 둘째 복사)에서 모두 앞 복사의 값이 `must` 로 나왔고 실제 키는 "", `OWNERXOne`, `OWNERXOne`, `OWNER.Two` 였다. 첫 바이트 쓰기는 facts 에 있으나 값 0 을 널 대안으로 보아 뺀다(`zero_alternatives_dropped`). 풀이 쪽만 고쳐서는 닫히지 않는다(쓰기가 facts 에 없다). 읽는 범위를 문자열 길이만큼 넓히려면 추출기가 읽을 길이를 알아야 한다. 개발 대상 출력에서 이 꼴이 키를 틀리게 한 곳은 찾지 않았고 확인한 것도 없다. 이 빈 곳은 이번 변경 전의 `snprintf` 에도 있다.
- 익명 LLVM 초기값의 구조가 다른 경우, 바깥 구조체 필드를 오프셋과 폭으로 대응할 수 있으면 컴파일러가 넣은 채움 멤버를 제외한다. 중첩 구조체의 배치나 디버그 정보가 없는 이미지는 이 방법으로 보정할 수 없다.
- 경로 나누기: 한 호출에 닿는 경로(주기 경로, 명령 경로)마다 따로 판정하지 않는다. CS 테이블 쪽 다섯(위)이 여기에 든다. 이번 차례에는 키만 찾고 켜짐·꺼짐은 나오는 대로 둔다.
- 받는 쪽이 고르는 콜백의 행 고정은 받는 쪽 포인터 자체에만 한다(3.12 절). 대상 포인터와 같은 행에서 읽은 다른 인자(`JobPtr->RunFunc(ElapsedTime, JobPtr->JobArg)`, `cfe_es_backgroundtask.c:164`)는 고정하지 않아 모든 행의 값이 대안이다(`CFE_ES_RunPerfLogDump` 의 `Arg` 가 표의 `JobArg` 셋과 널).
- 쓴 호출의 키(`key_at`)는 읽은 위치가 상수 경로이고 out 인자가 매개변수에 상수 거리를 더한 것일 때만이다. 변수 행(`Tbl[*]`)에서 읽은 핸들은 전과 같이 모든 행의 테이블이다(`cs#5`, `cs#9`, `cs#14`, `cs#15`).
- 멤버 범위 가정의 X 는 가장 안쪽 객체의 맨 위 멤버다. 더 안쪽 멤버(`CFE_MSG_PTR` 가 가리키는 `Msg`)로 잡으면 `CFE_MSG_Init` 의 `memset(MsgPtr, 0, Size)`(80 바이트)가 멤버 밖이 되어 위반이다.
- 피호출 함수의 요약은 상수 거리, 길이가 알려진 배열 안의 변수 첨자, 길이가 상수나 매개변수인 복사를 놓는다. 받은 바이트를 길이를 모르게 복사해 나가는 것(`CFE_SB_TransmitMsg` 가 머리말에서 읽은 길이로 하는 복사, `cfe_sb_api.c:1628`)은 그 위치를 적고(`lengths_not_known`), 모델의 `message_size.copies_by_size` 가 그 위치를 들고 호출 지점에서 메시지의 크기 칸이 보이면 [0, 메시지 크기) 의 복사로 본다(5 절). 받은 포인터를 자기 지역 객체에 저장해 두는 것은 그 객체가 함수 안에 머물면 다시 읽는 곳까지 따라간다(3.12 절). 그 밖(`CFE_TBL_Load` 가 등록된 크기로 하는 복사, 지역 객체의 주소가 그 객체 안에 담기는 `CFE_SB_TransmitMsg` 의 거래 상태)은 놓지 못한다. 기본 규칙(`not_applied`)에서는 놓지 못한 호출에 가정을 쓰지 않는다. 셋째 단계 끝에는 이것이 개발 대상의 CS 에서 `cs_table_processing.c:252` 가 묶이지 않는 까닭이었다. 마감 고침 뒤에는 그 앞에서 막힌다. `Tbl` 이 담긴 멤버가 되어 버린 색인에서도 `:252` 가 묶이지 않는다(5 절 사슬의 6). 지금 facts 의 버린 색인에는 `not_applied` 까닭이 없다.
- 요약이 따라가는 "받은 바이트에서 읽은 값"은 그 함수 안의 읽기다. 포인터와 포인터만큼 넓은 정수(이 대상에서 64 비트)는 넘기거나 저장하거나 돌려주면 요약이 완전하지 않다. 바이트(8 비트 정수와 그것으로 계산한 값)는 넘기면 `copies`, 더 좁은 정수와 부동소수는 넘기면 `narrow` 로 적고 호출 쪽이 정한다(5 절). 복사가 옮긴 값은 폭과 상관없이 바이트로 본다: 추출기의 패스(SROA)는 `memcpy` 나 구조체 복사를 복사한 바이트의 읽기로 바꾸는데, 그 읽기는 C 의 읽기가 아니므로(5 절 `c_type_rule_for_reads_not_placed`) 32 비트 반쪽을 `memcpy` 로 옮겨 넘기는 것도 `copies` 다. 포인터만큼 넓은 정수를 C 에서 더 좁게 자르면 주소를 나르지 않는다고 본다(PI 결정: 좁은 정수는 주소를 나르지 못한다). 그래서 주소를 정수로 읽어 C 의 변환으로 32 비트 두 반쪽으로 잘라 따로 넘기는 것은 보이지 않는다. C 의 변환과 패스가 만든 것은 나눈다: 추출기는 자기 패스 전에 clang 이 낸 형 변환과 산술에 표지(`resdep.c_op`, `cOp`)를 붙인다. 공용체의 다른 멤버나 다른 형으로 다시 읽은 지역 변수는 패스(SROA)가 저장한 정수의 형 변환·자리 옮김·자르기로 바꾸는데, 표지가 없는 이것들(그리고 C 의 `bitcast`)은 비트를 그대로 옮긴 것이다. 그 결과가 포인터만큼 넓으면 넓은 정수(`double` 포함), 벡터면 그 원소가 조각(포인터보다 좁으면 바이트), 더 좁으면 바이트(`copies`)로 본다(셋째 단계 둘째 검증에서 찾음: 공용체로 `double`, 32 비트 반쪽의 벡터, 바이트 배열로 다시 읽어 넘긴 것이 적용되었다). C 의 변환으로 포인터만큼 넓은 부동소수로 바꾼 값(`(double)w`)도 2^53 아래의 주소를 그대로 담으므로 넓은 정수로 본다(새 판단이라 보수적인 쪽을 고르고 질문으로 남김). 받은 포인터를 지역 구조체에 저장했다가 다시 읽는 것은 그 지역 객체가 함수 안에 머물 때만 따라가고, 그렇지 않으면 넘김(`stored as a value in a stack object that ...`)이다. 지역 객체가 공용체를 가지면, 그 객체를 받은 모듈 안의 함수가 더 좁은 값을 넘기는 것(`narrow`)도 머물지 않는 것이다(공용체의 다른 멤버로 읽으면 저장한 포인터의 바이트를 준다). 읽은 포인터가 X 안에 머무는지는 요약이 X 의 내용을 모르므로 보이지 않는다(5 절).
- 요약은 값의 흐름만 따라간다. 받은 바이트에서 읽은 값을 조건으로만 써서(비교, 분기) 다른 값을 만드는 것(비트마다 갈라 같은 값을 다시 짓는 것)은 보지 않는다.
- 찍기 함수(`print_functions`)는 서식 뒤의 가변 인자만 서식화한다고 본다. 서식은 상수 문자열이어야 하고, 그 인자를 찍는 변환이 정수 변환(`d i o u x X`), `c`, 폭·정밀도의 `*` 이어야 한다(`%s` 는 인자를 주소로 읽고 `%n` 은 그 주소에 쓴다). 인자와 변환의 짝은 순서로 정하므로, 서식의 변환이 모두 C 의 변환이고 가변 인자마다 그 변환이 받는 종류(정수, 포인터, `double`, `long double`)이며 변환 수만큼 인자가 있어야 한다. `long double` 은 대상의 `long double` 형만이다. 추출기는 개발 대상과 같은 x86 GNU/Linux 대상에서 clang 이 주는 x87 80 비트 형만 알고, 그 밖의 대상에서는 형을 모른다고 보아 `L` 변환이 어느 인자도 받지 않는다. `__float128` 같은 다른 부동소수 형은 `long double` 과 다른 길로 넘겨지므로(x86-64 에서 `long double` 은 스택으로 읽힌다) 뒤의 인자가 다른 변환에 간다(검증에서 찾음: `%Lf` 의 `__float128` 뒤 `%n` 이 받은 주소에 썼다). `-mlong-double-64`·`-mlong-double-128` 로 형을 바꾼 빌드는 알아보지 못한다. 개발 대상의 빌드에는 이 선택이 없다. 그렇지 않으면(`%m` 처럼 인자를 받지 않는 다른 글자, `%n` 자리의 `double`) 그 인자를 어느 변환이 받는지 알 수 없으므로 받지 않는다. 정수의 폭(길이 수식자)은 맞추어 보지 않는다. 위치 인자(`%1$d`)가 있는 서식은 읽지 않는다. 메모리로 넘기는 가변 인자(값으로 넘긴 구조체: IR 의 `byval`, `byref`, `inalloca`, `preallocated`. 버퍼를 `%s` 로 찍는 호출에도 같다)가 있으면 그 뒤의 인자를 어느 변환이 받는지 알 수 없으므로 받지 않는다(`an argument passed in memory`, 검증에서 찾음: 24 바이트 구조체 뒤의 `%ln` 이 찍은 주소에 썼다). `snprintf` 처럼 서식화한 글을 버퍼에 쓰는 함수(`format_functions`)는 찍기 함수가 아니다. 그 버퍼가 서식화하는 함수 자신의 지역 객체이고, 그 버퍼를 `%s` 로 찍거나 읽기만 하는 함수(`read_only_functions`, `strlen`)에 넘기는 데에만 쓰면 받아들이고 따로 센다(3.12 절). 버퍼가 매개변수로 들어온 것(호출한 함수의 지역 객체)은 받지 않는다. 버퍼를 서식 없는 메시지(찍기 함수의 서식 인자 자체)로 넘기는 것도 지금은 받지 않는다(PI 결정 G3 은 허용한다. 보수적인 쪽이고, 검증에서 찾음). `CFE_SB_MessageTxn_GetEventDetails` 가 그 꼴이다(`cfe_sb_priv.c:627`, `733`. 질문으로 남김). 개발 대상에서 받아들인 찍기 변환은 하나, 버퍼로 서식화해 받아들인 것은 0 이고, 받지 않은 것은 둘이 적혀 있다(버퍼가 그 함수의 지역 객체가 아님: `cfe_sb_priv.c:733`, `cfe_psp_exception.c:309`. `extract_run.json` 의 `print_only_conversions` 의 `formatted`, `refused`). 요약은 완전하지 않은 첫 까닭에서 멈추므로 한 함수가 받지 않은 변환을 여럿 가지면 처음 만난 것만 적힌다. `CFE_SB_MessageTxn_GetEventDetails` 는 `cfe_sb_priv.c:627` 에서도 같은 꼴로 바꾸지만 `:733` 만 적힌다. 그래서 `refused` 는 빌드 전체의 수가 아니라 요약이 만난 것의 수다.
- 포인터를 메모리에서 읽어 그 주소로 쓰는 것(`CFE_TBL_Register(TblHandlePtr[i], ...)`, `sc_app.c:381`)은 그 읽은 칸 아래에 색인되고, 그 주소가 가리키는 변수 아래에는 색인되지 않는다. 그래서 멤버 범위 가정으로 범위를 모르는 쓰기를 좁힐 때, 주소가 메모리에 담긴 멤버는 그 쓰기를 그대로 둔다(5 절). 간접 호출을 묶을 때도 이런 쓰기는 놓지 못한 쓰기로 센다(아래, `through_loaded_pointers`): 주소가 메모리에 담긴 객체(전역은 `keptMembers` 가 적은 맨 위 멤버, 지역 객체는 주소가 잡힌 것. 모듈에 객체를 모르는 포인터를 바이트 거리로 움직인 쓰기가 있거나 그렇게 움직인 포인터를 메모리에 저장하면 전역도 변수 전체, 3.12 절) 어디에나 닿을 수 있다고 보아, 그런 객체에서 대상 포인터를 읽는 호출은 묶지 않는다(셋째 단계 둘째 검증에서 찾음: 행의 주소를 정적 포인터에 담고 그것으로 셋째 처리기나 처리기 칸의 바이트를 쓴 것이 처음 두 처리기로 묶이고 고정되었다). 이 빈 곳 자체(읽은 칸의 값을 따라가 변수 아래에도 색인하기)는 닫지 않았다. 그래서 그 칸에 저장된 값이 모두 상수 주소여도 그 쓰기는 놓지 못한 것이다(질문으로 남김).
- 담긴 주소의 바이트를 포인터 아닌 값으로 읽는 것은 읽기의 주소를 놓을 수 있으면 그 자리로 좁힌다. 놓지 못한 읽기는 C 의 형 규칙(5 절의 가정 `c_type_rule_for_reads_not_placed`)으로 좁힌다: 16 비트 이상의 정수나 부동소수 읽기는 포인터로 선언된 칸(공용체 밖)에 담긴 주소를 읽지 않는다고 본다. 문자(8 비트)나 포인터 읽기, 그런 원소가 있는 구조체·벡터 읽기는 전과 같이 겹칠 수 있다고 보고, 포인터로 선언되지 않은 칸(정수로 저장한 칸, 바이트 배열에 복사한 칸), 공용체 안의 칸(변수의 디버그 형으로 본다), 자리를 모르는 칸(`holdWhole`)에 담긴 주소도 그렇다. 복사가 옮긴 바이트의 읽기(추출기의 패스가 `memcpy`·구조체 복사에서 만든 읽기, 구조체를 레지스터로 넘기는 읽기)는 C 의 읽기가 아니므로 규칙을 쓰지 않는다(`type_rule.copies`). 셋째 단계 끝에는 CS 의 `ResultsEntry->State`(`cs_compute.c:627`, 16 비트)가 버린 색인에서 이것으로 좁혀졌다. 마감 고침 뒤에는 규칙에 기댄 읽기가 0 이다(5 절). 객체 전체를 바이트 첨자로 걷는 읽기(`((uint8 *)&G)[k]`: Pass 4 는 G 가 시작하는 첫 바이트 배열 안에 놓는다)는 그 객체 안에서 놓지 못한 읽기로 본다: G 의 어느 칸이나 읽을 수 있다(C11 6.3.2.3p7). 그 걸음은 쓰기와 같이 모듈의 호출을 거슬러 찾는다(`byteStepObjects`, 루프가 앞으로 옮기는 바이트 포인터 포함). 포인터를 그렇게 읽는 것도 같다(셋째 단계 둘째 검증에서 찾음: 그런 8 비트 읽기로 처리기 주소의 바이트를 다른 모듈의 메모리에 옮긴 것이 묶였다). 형 규칙은 이 읽기에도 같이 쓴다(16 비트 읽기는 담긴 주소를 읽지 않는다고 본다). 읽기가 그 주소가 가리키는 멤버나 원소를 넘으면(`*(V4u64_t *)&G.Self` 의 32 바이트) 길을 걸음마다 견주는 것으로는 넘는 바이트가 맞춰지지 않으므로, 그 읽기와 담긴 칸을 객체 안의 바이트 범위(변수 첨자가 줄 수 있는 모든 자리)로 견준다. 주소는 놓인 것이므로 형 규칙은 쓰지 않는다. 상수 첨자가 그 배열 밖에 남은 주소의 읽기(3.12 절 `indexOutside`)도 이렇게 견준다. 이 규칙은 놓지 못한 읽기에만 쓴다. 읽기의 너비는 clang 이 낸 `load` 의 너비다. 다만 비트 필드의 저장 단위를 읽는 `load`(clang 은 비트 필드를 저장 단위째 읽고 잘라 낸다. 문자 형 비트 필드도 64 비트로 읽는다)는 너비와 상관없이 문자 읽기로 본다(PI 결정 Q-B 의 보수적인 쪽, CS 작업 마감 고침). 비트 필드인지는 그 읽기가 거친 포인터의 디버그 형으로 찾는다: 그 포인터를 읽은 변수나 멤버의 형(포인터면 가리키는 형), 거기서의 상수 걸음. 추출기의 패스가 변수를 값으로 바꾸기 전에 표시(`resdep.bit_field`)를 단다. 식 안의 형 변환만 거친 포인터(`((const S *)p)->b`)는 구조체가 디버그 형에 보이지 않아 찾지 못하고, 그런 읽기는 저장 단위의 너비로 센다. 피호출 함수의 요약에서도 그렇게 읽은 값은 바이트다(넘기면 `copies` 와 같이 본다). 개발 대상의 출력은 바뀌지 않았다(셋째 단계 셋째 검증이 규칙에 기댄 31 곳을 열어 본 결과 모두 16 비트 이상의 필드였다). 메모리에서 읽은 포인터를 거친 읽기는, 그 칸에 저장된 값이 모두 상수 주소여서 더 정밀한 분석이면 놓을 수 있는 것이라도 놓지 못한 읽기다. 그래서 같은 읽기를 직접 놓으면 겹친다고 보고 메모리에서 읽은 포인터로 하면 규칙으로 좁히는, 정밀도가 낮을수록 덜 보수적인 결과가 날 수 있다(검증에서 찾음: `Cur.P = &AppData.Tbl[0].Fn` 뒤 `*(unsigned long *)Cur.P` 는 묶이고, `*(unsigned long *)&AppData.Tbl[0].Fn` 은 묶이지 않는다. 질문으로 남김). 변수의 선언된 형과 맞지 않는 보기를 변수 첨자로 읽은 것도 놓지 못한 읽기라 같다(3.12 절 "맞지 않는 보기", CS 작업 마감 고침).
- 주소가 새는가의 판정은 함수 주소를 담을 수 있는 칸을 저장·초기값·상수 원본의 복사로만 좁힌다. 그 밖의 복사(내부 객체에서 내부 객체로)는 복사한 바이트 전체가 담는 칸이다. ES 의 CRC 함수(`cfe_es_api.c:1554`)는 대상을 풀지 못한 인자 수가 같은 간접 호출(ES 안)이 닿을 수 있다고 보아 묶이지 않는다.
- 두 주소의 차의 다른 쪽이 주소를 꺼냈고 묶이지 않은 함수의 매개변수이면, 그 쓰기에는 멤버 범위 가정을 쓰지 않는다(3.12 절). 기본 규칙에서 CS 의 `CS_GetTableId`(`tw - CS_AppData.Tbl`, `cs_app.h:165`)의 `tw` 는 갱신 처리기(묶이지 않은 `cs_table_processing.c:252` 의 대상)의 매개변수에서 오고, CF 의 `chan - CF_AppData.engine.channels`(`cf_utils.h:145`, `CF_CList_Remove_Ex`. `CF_ResetHistory` 가 부른다, `cf_utils.c:179`)의 `chan` 은 `CF_CList_Traverse` 에 넘긴 콜백 `CF_PurgeHistory` 의 인자에서 온다(`cf_cmd.c:760`-`764`, `:828`). 그래서 두 변수에 쓰는 다른 모듈 호출(`cs_init.c:45`, `cf_app.c:219` 등)은 전과 같이 범위를 모르는 쓰기로 남는다(`kept_unplaced_by_pointer_distance` 2). 규칙 `applied` 에서도 CS 의 `:252` 는 묶이지 않고, CS 에는 가정을 쓰지 않는다(`cs.json` 의 `indirect_sites_bound` 0, `kept_unplaced_by_pointer_distance` 1, `member_extent.calls` 에 CS 항목이 없음). 둘째 단계에서는 `applied` 로 묶이고 CS 에 가정을 썼다.
- 대상을 풀지 못한 간접 호출은 인자 수가 같은 함수에만 닿는다고 본다(인자 수가 다른 함수 포인터 변환으로 부르는 것은 보지 않는다).
- 놓지 못한 주소를 거친 쓰기(추출기가 이해하지 못한 포인터 산술: 포인터 형 멤버의 바이트를 변수 첨자로 고르는 `((uint8 *)&T[1].Fn)[k]` 따위, 정수에서 만든 포인터, 간접 호출의 결과, 깊이 한계에서 잘린 매개변수·반환을 거친 쓰기, 메모리에서 읽은 포인터를 거친 쓰기, 그런 주소를 받은 코드 없는 함수의 쓰기)와 객체 전체를 바이트 첨자로 걷는 쓰기(`((uint8 *)&G)[k]`: Pass 4 는 G 가 시작하는 첫 바이트 배열 안에 놓는다. 그 걸음이 모듈 함수가 돌려준 포인터나 호출한 쪽이 넘긴 인자 안에 있어도, 루프가 바이트 포인터를 앞으로 옮기는 것(`*q++`, `q += n`: 상수 걸음을 루프가 되풀이함)이어도 같다)와, 크기를 아는 쓰기가 그 주소가 가리키는 멤버나 원소를 넘는 것(`memset(&G.Count, c, 64)`: Pass 4 는 쓰기와 읽기의 길을 걸음마다 견주므로, 한쪽에 변수 첨자가 있으면 다른 멤버나 원소는 겹치지 않는다고 본다. 넘는 바이트는 그 칸의 읽기와 맞춰지지 않는다. `past_member`)와, 상수 첨자가 그 배열 밖에 남은 주소의 쓰기(3.12 절. `index_outside_array`)는 Pass 4 색인에서 그 쓰기가 닿을 수 있는 자리 아래에 없다. 배열의 주소와 첫 원소의 주소는 같은 값이므로 첫 원소에서 시작한 배열 전체의 복사는 넘는 것으로 보지 않는다. 길이를 모르는 복사·채움·문자열 쓰기(`memcpy(&G.Count, src, n)`)가 객체 전체가 아닌 곳에서 시작하면 넘을 수 있다고 보아 같이 센다(`length_not_known`. 전에는 그 멤버의 크기로 보았다. C 에서 목적지를 넘는 복사는 정의되지 않지만 목적지가 멤버인지 변수 전체인지는 정해져 있지 않으므로 새 판단이라 보수적인 쪽을 고르고 질문으로 남김). 그 메모리를 읽는 쪽은 이 쓰기를 보지 못한다. 이제 그런 쓰기가 닿을 수 있는 객체에서 대상 포인터를 읽는 간접 호출은 묶지 않는다(`unresolved_by_reason.writes_not_placed`, 3.12 절). Pass 4 색인은 바꾸지 않았다. 닿을 수 있는 객체는 쓰기의 주소가 나온 객체다. 모듈의 호출을 거슬러 따라간다(매개변수는 모듈 안 호출의 인자로, 모듈 함수의 결과는 그 반환값으로. 깊이 한계가 없다). 그 길에서 객체를 모르는 값(메모리에서 읽은 포인터, 정수에서 만든 포인터, 코드 없는 함수의 결과, 다른 모듈이 부를 수 있는 함수의 매개변수)을 만나면 주소가 메모리에 담기거나 정수로 바뀐 객체(전역은 `keptMembers` 의 그 멤버, 지역 객체는 주소가 잡힌 것)에도 닿는다고 본다. 그 값을 바이트 거리로 움직인 쓰기(`container_of` 꼴)는 그런 전역의 어느 멤버에나 닿는다고 본다(3.12 절 "바이트 거리로 움직인 담긴 주소", `moved_by_bytes`). 개발 대상에서 이런 쓰기는 1043 곳(ES 155, CF 136, CS 117, SC 103, TBL 103, LC 77, SB 62, EVS 55, DS 36, SBN 36, OSAL POSIX 21, HK 18, MM 18, PSP 18 + 8, OSAL 14, FM 12, MD 11, TIME 9, FS 8, HS 6, CI_LAB 5, LINUX_SYSMON 4, SAMPLE_APP 3, TO_LAB 3, SBN_UDP 2, SBN_F_REMAP 2, CONFIG 1. 그 가운데 메모리에서 읽은 포인터를 거친 것 961, 코드 없는 함수에 놓지 못한 주소를 준 것 254, 바이트 첨자로 객체를 걷는 것 6(MM 5, LC 1. 루프의 바이트 걸음 포함), 크기를 아는데 멤버를 넘는 것 0, 길이를 모르는 것 21(DS 4, ES 4, MM 4, FM 3, OSAL 3, MD 1, OSAL POSIX 1, SBN 1). 객체를 모르는 포인터를 바이트 거리로 움직인 것과 그런 포인터가 메모리에 저장된 모듈에서 객체를 모르는 포인터를 거친 것 809(3.12 절 "바이트 거리로 움직인 담긴 주소")). 전에는 간접 호출이 있는 모듈만 세어 774 곳이었다(검증에서 찾음. 간접 호출이 없는 모듈 13 개의 269 곳이 빠졌다). 이것으로 풀리지 않은 간접 호출은 19 곳(ES 11, OSAL 6, CS 1, SBN_UDP 1)이며 모두 전부터 다른 까닭으로 풀리지 않던 것이다(묶인 호출은 전과 같이 ES 의 `cfe_es_backgroundtask.c:164` 하나이고 상수 표에서 대상을 읽는다). 메모리에서 읽은 포인터를 거친 쓰기와 길이를 모르는 쓰기를 넣기 전에는 62 곳, 8 곳이었다. CS 의 것은 `cs_table_processing.c:252` 이고 쓰기는 `CFE_ES_CalculateCRC((void *)(FirstAddrThisCycle), ...)`(`cs_compute.c:796`, 정수에서 만든 포인터를 모델이 아무것도 말하지 않는 인자로 받는 함수. 색인은 그 함수가 그 인자로 쓸 수 있다고 본다)와, 행에서 읽은 포인터를 거친 쓰기(`*tw->GlobalState = ...` 따위)다.
- 원소 안에서 시작해 다음 원소로 넘어가는 복사(`memcpy(&T[i].B, &INIT[i], sizeof(T[i]))`)는 다음 원소의 앞 필드를 읽는 읽기(`T[2].A`)에 닿지 않는 것으로 맞춰진다(쓰기와 읽기의 필드를 한 원소 안에서만 견준다). 그런 읽기는 원래 값(초기값)만 보아 키가 비었다고 나올 수 있다. 개발 대상에서 이 꼴은 찾지 않았다. 고치는 시험에서 CS 의 사건 여덟에 `max_nodes` 한계가 새로 닿아 이번에는 넣지 않았다.
- 바이트 stride: 바이트 산술(`base + size * i`)로 얻은 행은 원소 크기 1 의 `[*]` 로 남는다. 칸의 일반화와 쓰기의 맞춤은 원소 크기만 보고 행의 형식(크기)은 검사하지 않는다.
- CS 의 테이블 공유는 찾지 못한다(PI 결정으로 마감). 건전한 기본 규칙에서 CS 의 공유 키(`cs#45`, `cs_compute.c:222`)는 풀리지 않고, SAMPLE_APP 의 `CFE_TBL_Register`(`sample_app.c:188`) → CS 의 `CFE_TBL_Share` 관계도 없다. 표시한 설정 `--member-extent-unsummarised applied` 에서도 나오지 않는다(셋째 단계 끝의 도구에서도 나오지 않았다). 갱신 처리기를 부르는 `cs_table_processing.c:252` 가 묶이지 않기 때문이고, 막는 것의 사슬과 정하지 않고 남은 것은 5 절 "CS 검출의 마감"에 있다.
- 키가 행에 달려 있지 않은 사건(서비스 하나의 상태에 대한 것)은 행 대응을 할 수 없어, 행마다 갈리는 조건 아래에서는 `some` 이다. "어느 한 행에서라도 성립하면 호출이 일어난다"로 바꾸어 `on` 이라 하지 않는다. 루프가 모든 행을 돈다는 증명이 없기 때문이다.

이름이 빈 행. 키의 값이 빈 문자열이나 0 인 대안은 자원을 가리키지 않으므로 사건을 만들지 않는다(`drop_zero_alternatives`). 그 행에 키를 지어내지 않고, 뺀 것을 다음과 같이 남긴다.

- 사건의 `resource.rows_without_key`: `{"count": n, "rows": ["default table image CF.config_table[0]", ...]}`. 키 값이 비어 있으나 행 전체가 0 은 아닌 행이다(전체가 0 인 행은 `zero_rows_skipped` 로 따로 센다). 같은 호출의 남은 사건 모두에 붙는다. `rows` 는 `guard_values_shown` 개까지다.
  - 행은 빠진 대안(빈 문자열, 0)을 읽은 행만이다. 키를 푸는 길에 읽은 다른 0 은 넣지 않는다.
  - 키에 풀지 못한 까닭이 따로 있으면(어느 테이블인지 정하지 못했다, 실행 시점 값이다) 이 필드를 붙이지 않는다. 그 행이 키의 행인지 도구가 모르기 때문이다. 대신 `resource.zero_values_read` 에 같은 꼴로 적는다. "읽은 값이 0 이거나 비어 있던 행"이라는 뜻뿐이고, 그 행이 자원을 가리키지 않는다는 말이 아니다.
- 대안이 모두 비어서 키가 없는 사건은 `why_unknown` 이 `empty key: every key alternative is the empty string or zero (dropped by drop_zero_alternatives): <n> distinct value(s) dropped, in <m> row(s)` 다. 까닭의 갈래는 `empty key` 이고 `unsupported pattern` 과 따로 센다. `n` 은 서로 다른 값의 수다(빈 문자열은 행이 몇이든 값 하나다). 키 값이 아예 없는 사건은 전과 같이 `unsupported pattern: no key value` 다.
- 행 대응을 한 사건의 `correlation.rows_without_key`: `{"rows": [...], "rows_total": n, "own_status": {"off": 1}}`. 키가 빈 행에서 그 호출의 조건이 어떻게 판정되는가다(호출한 쪽은 넣지 않는다). 수는 `correlation.effects_with_rows_without_key`.

관계의 `activity`(`relations.jsonl`, `same_actor.jsonl`, `unprovided.jsonl`):

```json
{"status": "off", "provider": "ungated", "consumer": "off", "decided_by": ["consumer"],
 "basis": "default table image HS.AppMon_Tbl", "other_writers": 3}

{"status": "undecided", "provider": "on", "consumer": "ungated", "decided_by": ["consumer"],
 "status_reason": "the consumer is ungated on the call path its status was taken from and 1 guard(s) on that path were not evaluated",
 "guards_not_evaluated": {"consumer": 1}, "basis": "...", "other_writers": 0}
```

- 한쪽이라도 `off` 면 `off`. 둘 다 `ungated` 면 `ungated`. `off`, `some`, `undecided` 가 없고 한쪽이라도 `on` 이면 `on`. 그 밖은 `undecided`(한쪽이라도) 또는 `some`.
- `on` 은 구성 조건을 가진 쪽이 성립한다는 뜻이다. 구성 조건이 없는 쪽은 아무것도 확인해 주지 않는다.
- 사건과 같은 규칙을 관계에도 쓴다. 위 규칙이 `on` 이나 `some` 을 주는데, `ungated` 인 쪽의 호출 경로에 평가하지 못한 조건이 있으면(그 사건의 `guards_not_evaluated` 와 `callers.guards_not_evaluated` 의 합) 관계는 `undecided` 다. `status_reason` 에 까닭을, `decided_by` 에 그쪽을 적는다. 평가하지 못한 조건의 수는 상태와 상관없이 쪽마다 `guards_not_evaluated` 에 남는다. `off` 와 `ungated` 는 바뀌지 않는다.
- 조건 없는 경로가 따로 있는 쪽과 호출 지점을 다 알지 못하는 쪽(`callers_unknown`)은 이 규칙에 걸리지 않는다. 사건에서와 같이 그 호출은 조건 없이 닿을 수 있거나, 보지 못한 것이기 때문이다.
- `status_reason` 은 그쪽 사건의 기록에서 만든다. 사건의 상태는 호출 경로 하나에서 온 것이고, 수는 그 경로의 것이다.
- `decided_by` 는 그 상태를 준 쪽이다. 제공 쪽이 없는 행(unknown, unprovided)은 사용 쪽만 본다.
- `off` 관계를 지우지 않고 level 도 바꾸지 않는다. 보고서가 상태 × level × 층의 수와 `off` 관계의 목록을 낸다.
- 수는 `run.json` 의 `activity`(조건의 갈래와 판정, 까닭별 수, 행 대응, guard_depth 에 잘린 조건의 수), `infer_run.json` 의 `activity`(`relations_undecided_by_unevaluated_guards_of_an_ungated_side`, `relations_whose_providers_are_all_off` 포함), `report.json` 에 남는다.

제공자의 상태와 필요성 검사. 필요성 검사(`other_providers`, `required_candidate` 의 판정)는 켜짐·꺼짐을 보지 않는다. 꺼진 제공자도 제공자로 센다. 기본 구성에서 꺼져 있어도 실행 중에 켜질 수 있고, 등급은 구성 하나에 대한 말이 아니기 때문이다. 제공자의 상태는 그 옆에 따로 적는다.

- 의존 관계의 `checks.providers_off`: `{"off": k, "of": n, "all": true|false}`. 그 상태를 만드는 제공 사건(행위자가 있는 것) `n` 개 가운데 `off` 가 `k` 개다. `checks.providers_without_actor` 는 행위자가 없는 제공 사건의 수다.
- `all` 은 "제공자가 모두 꺼졌다"는 뜻이다. 행위자가 없는 제공 사건이 하나라도 있으면 `all` 은 거짓이다. 그 사건은 도구가 행위자를 찾지 못한 코드이고, 꺼졌는지 알 수 없다.
- unknown 행의 `checks.candidate_providers_off`, `candidate_providers_without_actor` 도 같은 뜻이다.
- `unprovided.jsonl` 의 행은 `kind` 와 `reason` 을 가진다.

| `kind` | 뜻 |
|---|---|
| `no_provider` | 그 상태를 만드는 사건이 구성 안에 없다 |
| `providers_without_actor` | 만드는 사건은 있으나 도구가 그 사건들의 행위자를 찾지 못했다. 그 코드가 실행되지 않는다는 말이 아니다. 간접 호출로만 닿는 함수, 다른 모듈에서 불리는 함수(코어의 초기화 함수가 여기에 든다)도 행위자가 없다. 까닭은 행의 `provider_contexts`(사건, 함수, `context_reason`)에 있다. 그런 사건은 관계를 만들지 않는다 |
| `providers_off` | 제공자가 모두 행위자가 있고 모두 기본 구성에서 `off` 다. 관계는 그대로 있고 level 도 그대로다. 이 행은 표시일 뿐이다. 관계가 있는 곳은 `relations.jsonl` 이고, 제공자가 사용 쪽과 같은 행위자이면 `same_actor.jsonl` 이다(`providers_of_the_same_actor` 가 그 수다) |
| `providers_off_or_without_actor` | 행위자가 있는 제공자는 모두 `off` 이고, 행위자가 없는 제공 사건이 더 있다. "모두 꺼졌다"고 말하지 않는다 |

행마다 `providers`(제공 사건의 id), `providers_without_actor`, `providers_off`, `providers_of_the_same_actor` 의 수와 `provider_contexts` 를 적는다. 수는 `infer_run.json` 의 `counts.unprovided_by_kind` 다. 사용 쪽 사건에 행위자가 있는 행과 없는 행은 `counts.unprovided_by_consumer_actor` 에 나누어 센다. 행위자가 없는 사용 쪽도 도구가 귀속하지 못한 코드다. `relations_whose_providers_are_all_off` 는 `relations.jsonl` 의 관계만 센다.

수의 단위. `run.json` 의 `activity` 에 있는 수는 이름이 단위를 말한다.

| 이름 | 단위 |
|---|---|
| `guards`, `guards_by_kind`, `configuration_guards_by_verdict`, `*_guards_by_reason`, `undecided_by_reason` | 조건 하나를 API 호출마다 한 번(행을 고정하지 않은 판정) |
| `callers.guards_by_kind`, `callers.configuration_guards_by_verdict` | 조건 하나를 호출 지점마다 한 번 |
| `functions_*` | (모듈, 함수). `functions_that_are_entry_functions` 는 진입 함수, `functions_without_known_callers_by_reason` 은 호출 지점을 다 알지 못하는 함수다 |
| `effects_*` | 한 호출의 효과 하나를 행위자마다 한 번(`api`, `also[i]`) |
| `events_*`, `events_by_counted_rule`, `events_by_status`, `callers.events_changed` | 사건 |
| `unpinned_guard_reads.*` | 행을 고정하지 않고 조건을 평가할 때 본 원천의 수(호출과 행위자마다 한 번). 사건의 수가 아니다 |
| `correlation.calls_with_common_variable` | 호출. `effects_with_common_variable`, `effects_pinned`, `effects_with_rows_without_key`, `effects_not_correlated_by_reason` 은 효과, `events_not_correlated_by_reason` 은 사건, `rows_evaluated` 는 행 조합, `alternatives_*` 는 키 대안 |
| `callers.bound_hits.caller_guard_depth`, `callers.recursive_call_chains` | 걸음이 멈춘 (모듈, 함수, 행위자, 깊이) |
| `evaluator.*` (`row_pins_through_writers`, `weak_sources_dropped`, `guard_weak_sources_dropped`, …) | 조건을 평가하면서 한 일의 수다. 평가 횟수에 따라 달라진다(행을 고정해 다시 평가하면 늘어난다). 결과의 수가 아니고, 어떤 결과도 이 수에 기대지 않는다 |

표가 보여 주는 것(`report.json`, `report.md`, `run_dev.sh --records` 의 TSV). 상태의 수만으로는 그 수가 무엇에 기대고 있는지 보이지 않는다. 다음 표는 사건과 관계를 그대로 센 것이다.

| 표 | 내용 | TSV |
|---|---|---|
| 쪽별 상태 | 관계를 (제공 쪽 상태, 사용 쪽 상태, 관계 상태)로 센다. 제공 사건이 없는 행(unknown)의 제공 쪽은 `(no event)` 다. 한쪽만 `on` 인 관계가 보인다(`on_relations`: `both_sides_on`, `one_side_on_other_without_configuration_guards`) | `relations_side_status.tsv` |
| 정한 호출 | 조건이 걸린 사건과 관계를, 상태를 준 호출(호출 id, API, 파일:줄)과 그 판정을 준 조건의 위치로 묶어 센다. `off` 는 `fails` 인 조건, `on` 은 `holds` 인 조건이다. 양쪽이 같이 정한 관계는 두 호출을 한 행에 적는다. 몇 개의 호출이 수를 지배하는지 보인다(`by_deciding_module`) | `events_deciding_calls.tsv`, `relations_deciding_calls.tsv` |
| 조건 없는 사건 | `ungated` 사건을 "평가하지 못한 조건이 있다"(자기 호출 / 호출한 쪽의 모든 경로 / 일부 경로)와 "없다"로 나눈다. "없다"는 다시 셋이다: 모든 경로를 진입 함수까지 본 것, 본 부분에는 없으나 호출한 쪽을 다 보지 못한 것, 호출이 없는 모델 동작 | `events_ungated_unevaluated.tsv` |
| 기댄 규칙 | 조건이 걸린 사건을, 그 구성 조건이 기댄 규칙별로 센다: 복사된 값을 읽음(`copies_of_configuration_values_read`), 처음 0 을 뺌·남김, 호출 결과를 가정함, 복사하는 함수의 상수, 조건 때문에 뺀 복사, 쓰는 호출이 꺼짐, 순환이 끊긴 값으로 계산한 저장. `(no counted rule)` 은 어느 규칙에도 기대지 않은 사건이다(구성 객체를 정의된 자리에서 읽었거나 값을 내지 못했다). 한 사건이 여러 행에 들 수 있다 | `events_gated_rules.tsv` |
| 앱-앱 연결 | 앱-앱 의존 행을 (순서 없는 앱 쌍, 자원 유형, 키)로 묶는다. 한 연결은 상태와 방향마다 행이 하나씩이다(SB 경로는 `subscribed` 와 `published` 로 둘). 행 수, 연결 수, 순서 없는 앱 쌍의 수를 같이 낸다 | `dependencies_app_app_connections.tsv` |

### 3.11 둘째 대상에서 더한 것

사례 대상(C1 빌드)을 돌리면서 더한 계약이다. 모두 더해진 필드이거나 새 파일이다. 개발 대상의 사건과 관계는 이 필드를 빼면 전과 같다.

구성(Pass 4).

- 코어 서비스의 둘째 선언 꼴. 매개변수 `core_object_table` 이 있으면 그 전역의 배열 초기값을 행으로 읽는다. 기본값은 없음이고 대상이 정한다(`target.yaml` 의 `analysis_params`).
  - `{"global": 이름, "fields": {"ObjectType": i, "ObjectName": j, "FuncPtrUnion": k}, "core_task_types": [값...], "evidence": "파일:줄"}`.
  - `ObjectType` 이 `core_task_types` 에 든 행이 코어 서비스다. 0 으로 찬 원소는 빈 행이고 그 수만큼 행 번호가 나아간다.
  - 진입 함수는 `FuncPtrUnion` 필드 안의 함수다(공용체는 사실에 필드 하나짜리 구조체로 나온다).
  - 서비스의 모듈은 표가 든 모듈이 아니라 진입 함수를 정의한 모듈이다. 정의가 하나가 아니면 문제로 적고 그 행을 쓰지 않는다.
  - 이 규칙은 서비스마다 모듈이 따로일 때 맞는다. 한 모듈이 두 서비스의 진입 함수를 정의하면 먼저 나온 행이 그 모듈을 갖고, 뒤의 행은 문제(`module defines the entry functions of two core services`)로 적고 쓰지 않는다. 그 서비스의 호출에는 행위자가 붙지 않는다.
  - 매개변수가 표와 맞지 않으면 문제로 적는다. `ObjectType` 자리의 값이 정수가 아닌 행이 있으면 그 행 번호와 수를 적는다(필드 위치가 틀렸다). `core_task_types` 의 값을 가진 행이 하나도 없으면 그것도 적는다.
  - `contexts.json` 의 `configuration.core_object_table` 에 행 수와 `ObjectType` 별 행 수를 적는다.
- 분석하지 않은 모듈. 시작 스크립트의 항목이 가리키는 모듈이 `modules.json` 의 `not_analysed` 에 있으면 문제로 적지 않고 `unresolved.json` 의 `modules_not_analysed` 와 `contexts.json` 의 `configuration.not_analysed` 에 적는다. 그 모듈의 코드는 사건에 없다.
- 진입점이 없는 라이브러리. 라이브러리 항목의 진입점이 `startup_no_entry_symbol`(기본값 `NULL`)이면 초기화 함수가 없는 것이다. 기동 문맥의 뿌리를 만들지 않고 문제로 적지 않는다. 앱 항목에는 이 규칙을 쓰지 않는다. 근거는 `startup_no_entry_evidence` 다.

키가 온 자리(Pass 4, 사건의 `resource`).

- `key_rows`: `{"count": n, "rows": ["default table image CF.config_table[0]", ...]}`. 그 키 값을 읽은 테이블 이미지나 전역 초기값의 행이다. 핸들과 위치를 거친 키에도 따라간다. 계산해서 만든 키(`snprintf`, 산술)에는 없다. `rows` 는 `guard_values_shown` 개까지다.
- `source_images`: `[{"table": "CF.config_table", "module": "tables/cf_def_config", "object": "CF_config_table", "files": [...]}]`. 키나 키 없는 행이 온 테이블 이미지의 모듈과 그 소스 파일이다. 파일 이름은 bitcode 안의 이름이다(3.1 절).
- 전역 초기값의 소스 파일과 줄은 적지 못한다. 사실에 전역의 위치가 없다.

루프(Pass 4, 사건의 `loop`. `in_loop` 인 호출에만).

- `{"enclosing": [8, 1], "counters": [{"var": "F:iv8:0:1", "header": 8, "op": "lt", "taken": true, "bound": 25, "side": "lhs", "site": {...}}], "counters_of_other_loops": [...], "key_index_variables": ["F:iv1:0:1"]}`.
- `enclosing` 은 그 호출을 둘러싼 루프의 머리 블록 번호다(facts 의 `loops`, 안쪽이 먼저). 머리에서 계수기를 검사하지 않는 루프(`do … while`, `for (;;)`)도 여기에 든다.
- `counters` 는 그 호출의 조건 가운데, 둘러싼 루프의 계수기(`<함수>:iv<머리 블록>:<시작>:<걸음>`)를 검사하는 것이다. `bound` 는 견주는 값이 상수일 때 그 값이고, 상수가 아니면 `null` 이다.
- `counters_of_other_loops` 는 둘러싸지 않는 루프의 계수기를 검사하는 조건이다. 호출 앞에서 이미 끝난 루프의 나가는 쪽 조건이 호출을 지배하면 여기에 든다(`taken` 이 거짓). 호출이 되풀이되는가에 대해서는 아무것도 말하지 않는다.
- `key_index_variables` 는 키 인자의 경로에 메모리를 거치지 않고 닿는 첨자 변수다. 확장 표시(`:z`, `:s`)는 뗀다. 이름을 버퍼에 복사해 넘기거나 앞선 호출이 써 준 ID 를 넘기면 키는 메모리를 거치므로 비어 있다.
- `loops` 가 없는 facts 에서는 `enclosing` 이 없고, 검사된 계수기를 모두 `counters` 에 적는다. 어느 것이 둘러싼 루프의 것인지 그때는 모른다.

호출이 닿는 길(Pass 4, 사건의 `call_paths`. 호출이 있는 사건 모두).

- `{"paths": 2, "from_a_task_entry_without_a_loop": 1, "through_a_loop_of_a_caller": 1, "from_a_callback": 0, "not_followed": 0, "loops_not_listed": 0, "ends": {"task entry": 2}}`.
- 경로는 3.10 절 "호출한 쪽의 조건"과 같은 것이다: 호출이 든 함수에서 `caller_guard_depth` 까지 거슬러 오른 호출 지점의 사슬. 그 함수 자신의 루프는 여기에 넣지 않는다(`loop` 가 본다).

| 수 | 뜻 |
|---|---|
| `from_a_task_entry_without_a_loop` | task 의 진입 함수(주 task, 자식 task, 기동)에서 시작하고, 호출 지점이 하나도 호출한 함수의 루프 안에 있지 않은 경로. 이 경로에서는 task 가 한 번 시작할 때 그 호출이 한 번 실행된다 |
| `through_a_loop_of_a_caller` | 호출 지점 가운데 하나가 호출한 함수의 루프 안에 있는 경로 |
| `from_a_callback` | 플랫폼이 다시 부르는 진입 함수(콜백)에서 시작하고 루프가 없는 경로 |
| `not_followed` | 진입 함수에서 끝나지 않는 경로(포인터로 불리는 함수, 다른 모듈에서 불리는 함수, 호출 지점이 없는 함수, 한도, 재귀). 그 위는 보지 못했다 |
| `loops_not_listed` | 호출 지점에 `loops` 가 없는 경로(전에 쓴 facts, 그 모듈에 정의된 API 함수로 가는 호출) |

재시도 검사(Pass 5, `checks.consumer_on_failure`, `checks.consumer_loop`, `checks.consumer_call_paths`).

- `consumer_on_failure` 의 `retries` 는 "결과를 검사하는 호출이, 자기 함수의 루프에서 같은 키 식으로 되풀이된다"는 뜻이다. 둘러싼 루프 가운데 키의 첨자가 아닌 것이 있을 때다. 테이블의 행을 돌며 이름을 하나씩 한 번 조회하는 루프는 재시도가 아니다. 그런 호출은 `returns_error` 다. 둘러싼 루프의 목록이 없으면(전에 쓴 facts) 전과 같이 `retries` 다.
- 그 옆에 `checks.consumer_loop` 를 적는다: `{"reading": ..., "loops": n, "key_index_variables": [...], "loops_that_index_the_key": [{"header": b, "variables": [...]}], "loops_that_do_not_index_the_key": [{"header": b, "counters": [...]}]}`.

| `reading` | 뜻 |
|---|---|
| `every_loop_indexes_the_key` | 둘러싼 루프마다, 걸음이 0 이 아닌 그 루프의 계수기가 키 인자의 경로에 있다. 루프는 바퀴마다 다른 행을 가리킨다. 이 루프들은 한 행의 호출을 되풀이하지 않는다 |
| `a_loop_does_not_index_the_key` | 둘러싼 루프 가운데 키 인자의 경로에 계수기가 없는 것이 있다. 그 루프에서 호출이 되풀이된다. 바퀴마다 키가 같은지는 보이지 않는다. 메모리를 거쳐 읽는 키(복사한 이름, 앞선 호출이 쓴 ID)는 첨자 변수가 없어서 여기에 든다 |
| `loops_not_listed` | facts 에 둘러싼 루프의 목록이 없다. 검사된 계수기만 `counters_tested` 에 적는다 |

- `checks.consumer_call_paths` 는 사건의 `call_paths` 와 그 읽기다.

| `reading` | 뜻 |
|---|---|
| `once_from_a_task_entry` | `from_a_task_entry_without_a_loop` 가 1 이상이다. 그 경로에서는 실패한 호출을 호출한 쪽이 다시 실행하지 않는다 |
| `called_again` | 그런 경로가 없고, 루프를 지나는 경로나 콜백에서 시작하는 경로가 있다. 호출은 결과와 상관없이 다시 실행된다. 주기마다 한 번 시도하는 호출(타임아웃 0 의 대기)이 여기에 든다 |
| `callers_not_seen` | 그런 경로가 없고, 나머지 경로는 진입 함수까지 따라가지 못했거나 루프의 목록이 없다 |

- 등급은 두 검사를 쓴다. `required_candidate` 는 `consumer_on_failure` 가 `retries` 가 아니고 `consumer_call_paths` 가 `once_from_a_task_entry` 일 때만 올린다. 아니면 `not_required_because` 에 `consumer_retries`, `consumer_called_again`, `consumer_callers_not_seen` 을 적는다. 호출이 없는 모델 동작은 이 검사를 받지 않는다.
- `once_from_a_task_entry` 는 "그런 경로가 하나 있다"는 말이다. 같은 호출에 다른 경로(명령 처리기에서 오는 경로)가 있어도 후보다. 후보는 그 경로에 대한 조건부 제약이고, 다른 경로의 수는 `checks.consumer_call_paths` 에 같이 남는다.
- 이 검사가 보지 않는 것. 호출한 쪽 루프가 다른 키로 도는 루프인지는 보지 않는다(루프면 `called_again` 이다). 주소가 잡힌 진입 함수(자식 task 의 진입 함수, 콜백)는 "포인터로 불리는 함수"로 먼저 걸리므로 그 안의 호출은 `not_followed` 다. task 가 다시 시작되는 경우는 보지 않는다. 루프는 LoopInfo 의 자연 루프뿐이다. 모듈 밖에서 오는 호출과 포인터 호출 위는 보지 못한다(`not_followed`).
- 수는 `infer_run.json` 의 `counts.consumer_loop_readings` 다.

관계의 근거(Pass 5, `relations.jsonl`, `same_actor.jsonl`, `unprovided.jsonl` 의 `evidence`).

```json
{"provider": {"event": "bp#16/k0", "loc": {"file": "app_path/bp/fsw/src/bp_flow.c", "line": 132},
              "function": "initialize_throttling", "key_source": "initializer of BP_Throttles",
              "key_rows": {"count": 1, "rows": ["initializer of BP_Throttles[0]"]}},
 "consumer": {"event": "cf#5/k0", "loc": {"file": "app_path/cf/fsw/src/cf_cfdp.c", "line": 993},
              "function": "CF_CFDP_InitEngine", "key_source": "default table image CF.config_table",
              "key_rows": {"count": 1, "rows": ["default table image CF.config_table[0]"]},
              "source_images": [{"table": "CF.config_table", "module": "tables/cf_def_config",
                                 "object": "CF_config_table", "files": ["mission_defs/tx/tables/cf_def_config.c"]}],
              "configuration_guards": [{"at": "call", "site": {"file": "...", "line": 991}, "op": "ne", "taken": true,
                                        "verdict": "holds", "lhs_values": [66], "rhs_values": [0], "basis": [...]}]}}
```

- 관계 한 줄로 제공 쪽 호출 지점, 사용 쪽 호출 지점, 키가 온 행, 테이블 소스 파일, 상태를 준 조건과 그 값을 볼 수 있다. 사건 파일과 잇지 않아도 된다.
- `rows_without_key`: 같은 호출의 키 없는 행(있을 때). `guard_rows`: 행을 고정해 판정했을 때 그 행. `at` 은 `call`(자기 조건) 또는 `caller`(호출한 쪽의 조건)다.
- `other_guards`: 그 호출의 조건 가운데 구성 조건이 아닌 것(실행 시점 조건, 평가하지 못한 조건)이다. 위치, `op`, `taken`, 무엇을 검사하는가(`lhs`, `rhs` 한 줄씩. 호출 결과면 `result of <함수> (<호출 id>)`), 루프 계수기면 `loop_counter`. 8 개까지 적고 넘으면 `other_guards_total` 에 수를 적는다. 제공 쪽이 "자기 조회가 실패했을 때만 만든다"는 조건이 여기에 보인다.
- 전역 초기값에서 온 키의 소스 줄, 제공 쪽 조건(`provider_condition`: 모델이 적은 인자 조건)의 평가는 여기에 없다.
- 제공 쪽이 없는 행(unknown, unprovided)의 `provider` 는 `null` 이다.

키 없는 행의 흔적(Pass 5, `rows_without_key.jsonl`).

- 키 값이 비어 사건이 되지 못한 행을 호출(행위자, 효과)마다 한 줄로 적는다. 그 행에는 키를 지어내지 않고, 관계도 만들지 않는다.
- 사건의 `resource.rows_without_key` 가 있는 호출만이다(3.10 절 "이름이 빈 행"). 키에 풀지 못한 까닭이 따로 있는 호출은 여기에 없다(`zero_values_read`).
- `call`, `actor`, `api`, `op`, `loc`, `resource`(`key` 는 `null`), `rows`, `source_images`, `states_needed`, `states_provided`, `events`(그 호출의 사건), `keys_of_other_rows`, `relations`(그 호출의 다른 행이 만든 관계의 수), `own_status_on_rows`(그 행에서 호출 자신의 조건이 어떻게 판정되는가. 행 대응을 한 경우만), `event_without_key`(모든 행이 비어 키 없는 사건이 하나 있을 때 그 id 와 상태).
- 수는 `infer_run.json` 의 `counts.calls_with_rows_without_key`, `counts.rows_without_key` 다.

두 빌드의 비교(`resdep crossbuild A B`).

- 사건의 id 는 모듈 안의 호출 순서로 붙고, 줄 번호는 위에 줄이 더해지면 밀린다. 둘 다 체크아웃 사이에서 안정적이지 않다.
- 사건은 (행위자, 모듈, 파일, 함수, API, 그 함수에서 같은 API 호출 가운데 줄 순서로 몇 번째인가, 효과, 자원 유형, 키)로 맞춘다. 모델 동작은 id 로 맞춘다. 줄은 맞추는 데 쓰지 않고 양쪽 것을 같이 적는다.
- 관계는 (제공 사건의 열쇠, 사용 사건의 열쇠, 상태)로 맞춘다. 견주는 것은 등급, `match`, 층, `activity` 의 상태와 쪽, id 가 들지 않은 `checks` 항목, `consumer_loop` 와 `consumer_call_paths` 의 `reading` 이다.
- 사건에서 견주는 것은 `resolution`, `source`, `op`, `in_loop`, `activity.status`, `why_unknown`, 키 없는 행의 수, `tasks`, 둘러싼 루프의 수(`loop.depth`), 둘러싼 루프의 검사된 계수기(`loop.counters`: 시작, 걸음, `op`, `bound`. 함수 이름과 머리 블록 번호는 빌드마다 달라질 수 있어 뺀다)다.
- `cond`, `result.tests`, 조건 기록은 견주지 않는다. 그래서 맞추어진 사건이 "같다"는 것은 위 필드가 같다는 뜻이지 사건이 똑같다는 뜻이 아니다. 견준 필드의 목록은 출력의 `fields_compared` 에 있다.
- 맞춘 수(`matched`)는 같은 것(`same`)과 다른 것(`different`)의 합이다. 한쪽에만 있는 것, 열쇠가 겹친 것의 수도 낸다.

### 3.12 간접 호출, 포인터 칸, 행 복사 (CS 후속)

CS 의 이름 재공유(`cs_compute.c:222`)를 찾으려고 더한 계약이다. 모두 더해진 필드다. 없는 facts(전에 쓴 것)도 읽는다.

행 복사(추출기). 목적지에 변수 첨자가 있는 복사(`*tw = INIT[i]`, `G.T[i] = INIT[i]`)는 같은 배열의 어느 행을 읽든 그 읽기를 덮는다. 복사가 목적지 형식의 객체 하나이고(길이가 그 형식의 크기이고 한 원소 안에 든다) 원소 크기가 같고 원본이 목적지와 같은 형식이면, 읽기는 원본의 같은 필드를 본다(`copy_from` 이 그 필드의 값이다). 행은 원본의 모든 행이다. 다만 목적지의 변수 첨자와 원본의 변수 첨자가 같은 이름이고(한 루프 계수기, 또는 한 루프 머리에서 같은 시작과 같은 걸음으로 나아가는 두 계수기: `*tw = INIT[k]; ++tw`) 읽기가 상수 행 r 이면, 그 복사가 행 r 에 쓴 것은 원본의 행 r 뿐이므로 원본의 행 r 만 읽는다. 그 수는 `params.copy_rows_pinned`(출력에 적힌 것)다. 그러지 못하면 원본 객체 전체가 값이다. 읽기가 복사한 바이트의 처음에서 시작한다고 알 수 없으면(필드가 다르거나, 길이를 모르거나 여러 원소에 걸친 복사가 변수 첨자로 시작하면) 원본 안의 거리를 모르는 것이고, 그 값은 `{"k":"unknown","why":"copy of a whole object read inside it at a distance not known"}` 이다(전에는 원본 객체의 주소를 값으로 두어 첫 필드로 읽혔다). 그 수는 `params.copy_offset_lost` 다(출력에 적힌 것, `bound_hits` 와 같은 단위).

간접 호출의 매개변수(추출기, `calls[].bound`, `params.indirect_target_rule`, `params.indirect_calls`).

- 간접 호출의 대상 집합이 풀리면, 대상 함수의 매개변수를 그 호출의 인자로도 바꾼다. 풀렸다는 것은 포인터 값의 모든 대안이 함수 상수나 널이라는 뜻이다(메모리에서 읽은 포인터는 그 위치의 쓰기를 본다).
- 대상 함수마다 조건: 모듈에 정의되어 있고, 인자 수가 같고(가변 인자가 아니고), 주소가 다른 곳으로 새지 않고, 묶이지 않는 호출이 닿지 않는다. 조건을 채우지 못한 함수는 어느 호출에도 묶지 않고 전과 같이 `param` 대안을 가진다. 묶은 함수가 내부 연결이거나 빌드의 다른 모듈이 정의하지도 참조하지도 않으면(아래 "빌드의 닫힌 세계") `param` 대안이 없어지고, 그 밖의 외부 연결이면 남는다.
- 주소가 새지 않는다는 것: 함수의 주소와 그 주소를 실을 수 있는 값(그 주소를 담은 상수, 그 주소를 담은 객체에서 읽은 포인터 가운데 추출기가 읽은 값에 그 함수가 있거나 값을 모르는 것, 그 주소를 담은 칸에서 읽은 포인터 아닌 값(아래), 그 둘의 `phi`·`select`)은 불리거나 비교되거나(`icmp`), 다른 모듈이 보지 못하는 객체(지역 변수, 내부 연결 전역)에 담길 뿐이다. 담은 객체도 모듈 안에 머물러야 한다. 그 주소는 오프셋을 더하고, 읽고, 쓰고, 비교하고, 다른 그런 객체로 복사해 나가고(`memcpy` 의 원본), 모듈에 정의된 함수에 넘길 수 있다(그 매개변수를 같은 방법으로 따라간다. 링커가 다른 정의로 바꿀 수 있는 정의(weak, linkonce, available_externally, 끼워 넣을 수 있는 것)는 따라가지 않고 샌 것이다: `a pointer into a holding object is passed to a function whose definition can be replaced at link time`. 빌드의 다른 모듈도 정의하는 외부 함수도 어느 정의가 불리는지 보이지 않으므로 같다: `a pointer into a holding object is passed to a function that another module of the build defines too`(요약의 소비자가 하던 것을 주소가 새는가의 판정과 `keptMembers` 에도 한다). 간접 호출이면 대상이 따로 둔 것 없이 풀리고 모두 모듈에 정의된 것일 때 그 대상들의 매개변수). 그 밖은 샌 것이다: 다른 호출의 인자로 넘김, 반환, 정수로 바꿈, 메모리에 저장, 외부 연결 전역의 초기값, 다른 모듈이 보는 메모리(외부 연결 전역, 알 수 없는 포인터)로의 저장이나 복사. "다른 모듈이 보지 못하는 객체"의 외부 연결 전역은 빌드의 닫힌 세계(아래)로 가린다.
- 담은 객체와 그 멤버의 주소에 대한 규칙. 멤버 범위 가정과 함께 넣었다.
  - 다른 모듈의 함수(정의가 없는 함수)에 넘긴 주소는 멤버 범위 가정(5 절)으로 본다. 그 호출은 주소가 가리키는 멤버 X 에만 닿는다. X 가 함수 주소를 담을 수 있는 칸과 겹치지 않으면 새지 않은 것이다. 담는 칸은 그 주소를 쓴 저장의 위치와 크기, 담은 초기값 안의 오프셋, 상수 원본에서 복사한 목적지 안의 오프셋(행 복사면 행 안의 오프셋)이다. 상수 원본의 복사는 담은 객체 안을 가리키는 포인터도 옮긴다: 원본의 초기값에서 전역 변수의 주소인 칸이 복사한 바이트에 (일부라도) 들면, 그 주소가 담은 객체 안을 가리킬 때 목적지의 그 자리(행 복사면 그 주소가 든 행마다의 자리)에 담긴 것으로 본다(아래 "담은 객체의 주소를 내부 객체에 저장하거나"와 같다). 칸을 정하지 못하면 객체 전체가 담는 칸이다. 가정을 적용하지 않으면(5 절의 까닭) 전과 같이 샌 것이다.
  - 담은 객체의 주소를 내부 객체에 저장하거나 그 초기값에 두어도(초기값 전체가 그 주소인 것 포함) 샌 것이 아니다. 대신 그 내부 객체에서 그 주소를 다시 읽을 수 있는 읽기를 같은 방법으로 따라간다. 다시 읽을 수 있는 읽기는 읽은 값에 담은 객체의 주소가 있거나 값을 모르는 것이다. 저장한 주소가 함수 주소를 담을 수 있는 칸과 겹치지 않는 멤버를 가리킨다고 보이지 않으면, 그 주소를 둔 칸도 담는 칸이 된다. 주소가 메모리에 담긴 멤버(`keptMembers`, 놓지 못한 쓰기와 멤버 범위 가정이 쓴다)는 담긴 주소가 놓인 자리다. 다시 읽은 주소로 하는 쓰기가 그 멤버 밖에 닿지 않는다는 뜻은 아니다: 바이트 거리로 움직이면 변수 어디에나 닿을 수 있다(아래 "바이트 거리로 움직인 담긴 주소"). 담긴 멤버는 담긴 주소의 바이트 거리로 정한다(경로가 상수이면 그 거리가 든 최상위 멤버와 경로의 첫 걸음이 말하는 멤버. 변수 첨자가 있으면 첫 걸음의 멤버이고, 상수 첨자가 배열 밖이거나 바이트 거리 걸음이 있으면 객체 전체). 담긴 주소가 객체를 변수 바이트 첨자로 걷는 것이면(`(uint8 *)&G + i`, `byteStepObjects`) 객체 어디에나 담긴 것이다. 셋째 단계 셋째 검증에서 찾음: clang 18 은 초기값 안의 멤버 주소를 객체에서의 바이트 거리(`getelementptr (i8, @G, 64)`)로 쓰는데, 추출기가 그것을 G 가 시작하는 첫 바이트 배열의 원소로 놓아 멤버 0 으로 적었다(아래 상수 바이트 거리), 그리고 변수 바이트 첨자로 걷는 담긴 주소는 첫 바이트 배열의 멤버로 적었다.
  - 담긴 주소의 바이트를 포인터가 아닌 값으로 읽는 것(바이트씩 복사하는 루프 따위)도 그 주소를 나른다. 객체 전체를 바이트 첨자로 걷는 읽기는 그 객체의 어느 칸이나 읽는 것으로 본다(3.10 절. 포인터를 그렇게 읽는 것도 같다). 담긴 칸(저장한 칸, 초기값 안의 그 자리, 상수 원본에서 복사한 자리)과 겹칠 수 있는, 담은 객체나 담긴 칸이 있는 객체를 거친 포인터 아닌 읽기가 그렇다. 읽기의 주소를 놓지 못하면(메모리에서 읽은 포인터를 거친 읽기 따위) 겹칠 수 있다고 본다. 매개변수에서 온 주소는 그 함수의 호출 지점의 인자로 보고(값 계산과 같다), 주소를 꺼낸 함수의 매개변수는 모듈의 포인터로 부르는 호출 가운데 인자 수가 같은 것의 인자로도 본다(같은 거리 아래). 다른 모듈의 호출자는 보지 않는다: 담긴 칸이 있는 객체는 모듈 안에 머물러야 하고(위), 그 주소가 모듈 밖으로 가는 것은 따로 샘으로 판정한다. 나른 값은 형 변환·산술·phi·select 로 따라간다. 저장하면 그 자리에 그 주소가 담긴 것이고(다른 모듈이 보는 메모리면 샌 것: `the bytes of a pointer into a holding object may be read as an integer and stored into memory other modules see`), 포인터로 바꾸면 담은 객체 안의 포인터로 따라가며, 비교·분기에만 쓰면 아무것도 아니다. 그 밖의 쓰임(다른 호출의 인자, 반환, 첨자 따위)은 샌 것이다(`the bytes of a pointer into a holding object may be read as an integer and used otherwise`). 읽기의 주소를 놓지 못하면 C 의 형 규칙으로 좁힌다(5 절의 가정 `c_type_rule_for_reads_not_placed`): 그 읽기가 C 의 읽기이고 16 비트 이상의 정수나 부동소수이면(구조체·벡터면 원소가 모두 그런 것) 포인터로 선언된 칸(공용체 밖)에 담긴 주소를 읽지 않는다고 본다. 함수 주소를 담은 칸이 모두 그런 칸이거나, 담긴 포인터의 칸이 그런 칸일 때다(정수로 저장한 칸, 선언된 형이 포인터가 아닌 칸에 복사한 바이트, 자리를 모르는 칸은 아니다). 공용체가 길에 있는가는 변수(전역, 지역)의 디버그 형을 바이트 위치로 따라가 본다. IR 형은 공용체의 한 멤버만 보이고, 다른 멤버로 초기화한 전역은 이름 없는 형을 받기 때문이다(검증에서 찾음: 이름으로만 보아 그런 전역의 칸을 포인터 칸으로 보았다). 디버그 형이 없거나 따라가지 못하면 공용체로 본다. C 의 읽기는 추출기가 자기 패스(mem2reg, SROA)를 돌리기 전에 표시해 둔 읽기, 곧 -O0 의 clang 이 원천의 읽기로 낸 `load` 다. 패스가 `memcpy`·구조체 복사를 바꾸어 만든 읽기와, clang 이 구조체를 레지스터로 넘기려고 낸 읽기(`noundef` 없는 인자)는 바이트 복사이므로 규칙을 쓰지 않는다(검증에서 찾음: SROA 가 `memcpy(&w, p, 8)` 를 64 비트 읽기로 바꾸어 규칙이 그 복사를 덮었다). 이것에 기댄 읽기의 위치는 `params.type_rule` 에 적는다(쓰는 색인의 `sites`, 버린 색인의 `discarded_pass_sites`). 규칙이 덮을 형이지만 복사여서 쓰지 않은 읽기는 `copies`·`copy_sites`(버린 색인은 `discarded_pass_copies`·`discarded_pass_copy_sites`)다. 매개변수에서 온 주소가 깊이 한계에서 잘린 대안(`paramBase` 의 `cut`)이면 모듈 자신의 호출자이므로 놓지 못한 것이다(전에는 빠뜨려 겹치지 않는다고 보았다. 검증에서 찾음). 주소를 꺼내지 않은 함수의 잘리지 않은 매개변수 대안은 다른 모듈의 호출자이고, 다른 모듈은 담은 객체 안의 주소를 멤버 범위 가정으로 받은 멤버(담는 칸과 겹치지 않는다)의 주소로만 가진다. 그 주소를 이 모듈의 함수에 돌려 넘기는 일도 멤버 범위 가정이 덮으므로(코드가 빌드에 있으면 그 요약의 호출을 따라가 X 안에 머무는지 본다) 그 대안은 담는 칸을 읽지 않는다고 본다.
  - 함수 주소 자체의 바이트도 같다. 함수 주소를 담은 칸(그 주소를 쓴 저장의 자리, 초기값 안의 그 자리, 상수 원본에서 복사한 자리, 그 밖의 복사면 복사한 바이트 전체)과 겹칠 수 있는 포인터 아닌 읽기(정수, 바이트, 부동소수, 벡터)는 그 주소를 실은 값이다. 읽기를 놓는 방법은 바로 위와 같고, 놓지 못하면 겹칠 수 있다고 본다. 실은 값은 포인터로 읽은 값과 같이 따라간다. 담은 객체에 저장하면 그 자리가 담은 칸이 되고, 그 멤버를 다른 모듈에 넘기면 샌 것이다(`the member passed to another module may hold the address`). 저장의 주소를 놓지 못하면(포인터 형 멤버의 바이트를 변수 첨자로 고르는 것 따위, 상수 첨자가 배열 밖에 남은 것) 그 주소가 나온 객체 어디에나 담겼다고 본다(그 객체의 멤버를 넘기면 `a holding object that may hold the address anywhere is passed to another module`). 그런 객체에서 읽은 포인터도 그 주소를 실은 값이다: Pass 4 는 놓지 못한 칸을 그 읽기의 자리 아래에 색인하지 않으므로 읽은 값에 그 함수가 보이지 않는다(셋째 단계 셋째 검증에서 찾음. 전에는 값으로만 보아, 변수 바이트 첨자로 처리기를 저장한 객체에서 변수 행의 포인터를 읽어 다른 모듈의 메모리에 두고 같은 처리기를 다른 객체로 부르는 호출을 묶었다. HEAD 에도 있던 빈 곳). 이것은 함수 주소를 그대로 저장한 것에도 같다(전에는 놓지 못한 저장의 자리를 적지 않았다). 다른 모듈이 보는 메모리에 저장하거나, 다른 호출에 넘기거나, 정수로 줄이거나 산술에 쓰는 것(`trunc` 따위)은 샌 것이다. 읽은 값이 함수를 담는가를 값 계산으로 보지 않고 자리로 보는 까닭: 처리기의 매개변수를 거친 읽기의 값은 묶음에 달려 있어 값으로 보면 묶음이 같아지지 않는다(`z_load_v33`). 예전에는 포인터 아닌 읽기를 함수 주소의 운반자로 보지 않아, 바이트씩 복사한 함수 주소를 다른 모듈이 보는 메모리에 두어도 묶었다(검증에서 찾음. HEAD 에도 있던 빈 곳). 개발 대상에서는 바뀐 판정이 없다(facts, 기호 목록 모두 같다).
  - 반환한 주소: 다른 모듈이 부르지 않고 주소도 쓰이지 않는 함수가 돌려주면, 그 함수를 부르는 호출의 결과를 따라간다. 그렇지 않은 함수가 돌려주면 샌 것이다.
  - 두 주소의 차(`ptrtoint` 둘의 `sub`)는 다른 쪽도 담은 객체 안의 포인터일 때만 샌 것이 아니다(`CS_GetTableId` 의 `tw - CS_AppData.Tbl`, `cs_app.h:165`. `tw` 가 갱신 처리기의 매개변수에서 오므로 처리기가 묶일 때만 그렇게 보인다. 아래). 그때 차는 담은 객체 사이의 거리일 뿐이고, 두 객체의 주소는 모듈 밖으로 나가지 않는다. 다른 쪽이 그 밖의 포인터면 샌 것이다. 그 포인터를 가진 코드가 차를 더해 담은 객체의 주소를 다시 만들 수 있기 때문이다. 다른 쪽이 가질 수 있는 값은 모두 담은 객체 안의 주소로 보여야 한다. 다른 쪽을 거꾸로 따라가 담은 객체 자신, 그 이동과 형 변환, 들어오는 값이 모두 그런 phi·select, 인자가 모두 그런 매개변수만 만나야 한다. 담은 객체 안의 포인터와 다른 포인터를 고르는 phi·select, 메모리에서 읽은 포인터(담았다가 다시 읽은 것도), 호출이 돌려준 포인터, null 은 다른 쪽이 그 다른 포인터일 수 있으므로 샌 것이다. 매개변수의 인자는 그 함수의 호출들의 인자다. 호출이 모두 모듈 안에 보일 때만 따른다: 함수가 내부(지역, 또는 닫힌 세계)이고 주소를 꺼내지 않았거나, 묶였을 때(포인터로 그 함수에 닿을 수 있는 호출이 모두 묶였고 주소가 새지 않는다). 다른 모듈이 부를 수 있는 함수의 매개변수는 샌 것이다. 주소를 꺼냈고 아직 묶이지 않은 내부 함수의 매개변수는, 앞으로 따라간 길에 그 매개변수가 있으면 담은 객체 안의 포인터로 잠시 본다(그 함수를 묶은 다음 판단에서 그 호출의 인자로 다시 본다). 묶음이 정해진 마지막 색인이 이것에 기대면, 이렇게 보지 않고 묶음 없이 처음부터 다시 정한다(`indirect_calls.pointer_distance_decided_again` 이 1). 그래서 쓰이는 색인은 이것에 기대지 않는다. 버린 색인에서 멤버 범위 가정을 거절한 것과 주소가 샌 함수는 `params.member_extent.discarded_pass`(`address_escapes`: 함수 이름과 까닭, `not_applied`: 까닭별 수, `violations`, `not_summarised`: `member_extent` 의 항목과 같은 꼴)에 남긴다. 쓰는 색인의 판정은 다를 수 있다(쓰는 색인이 먼저 다른 까닭으로 샘을 정하면 그 호출은 판정하지 않는다). 따라간 값이 4096 개를 넘으면 샌 것이다(`params.limits` 의 `distance_side_values`). 이렇게 샌 함수의 수는 `indirect_calls.escapes_by_pointer_distance` 에 적는다.
  - 다른 모듈의 함수에 넘긴 포인터를 메모리에서 읽었으면 그 위치에 쓴 주소로 본다. 그 주소에서 산술로 얻은 포인터는 그 주소가 가리키는 멤버 안에 있다고 본다(멤버 범위 가정). 다른 모듈이 써 준 포인터(`api_out`, `passed_to`)는 담은 객체를 가리킬 수 없다고 본다. 그 객체의 주소가 모듈 밖으로 나갔다면 그것은 여기서 판정하는 샘이기 때문이다.
- 묶이지 않는 호출이 닿는다는 것: 대상을 풀지 못한 간접 호출 가운데 인자 수가 같은 것이 있음, 대상이 풀린 호출이 그 함수에 인자 수가 다르게 닿음, 대상이 풀렸으나 묶이지 않는 호출(아래 자기 인자 조건, 묶을 대상이 없음)이 그 함수에 닿음. 마지막 것은 다른 호출을 묶지 못하게 할 수 있어 바뀌지 않을 때까지 되풀이한다.
- 놓지 못한 쓰기(3.10 절 알려진 빈 곳): 쓰기의 주소의 어느 대안이 객체 안의 주소가 아니면(추출기가 읽지 못한 포인터 산술, 정수에서 만든 포인터, 간접 호출의 결과, 깊이 한계에서 잘린 매개변수·반환, 메모리에서 읽은 포인터. 널, 함수의 주소, 다른 모듈의 호출자를 뜻하는 매개변수 대안, 다른 모듈이 돌려준 포인터는 아니다) 그 쓰기는 Pass 4 가 그 객체 아래에서 보지 못한다. 메모리에서 읽은 포인터를 거친 쓰기는 읽은 칸 아래에 색인되므로 그 포인터가 가리키는 객체의 읽기가 보지 못한다(셋째 단계 둘째 검증에서 찾음. 전에는 놓은 것으로 보았다. 그런 쓰기의 수는 `through_loaded_pointers`). 문자 포인터를 변수 첨자로 움직인 쓰기도 그 시작이 바이트 배열의 원소가 아닌 객체(구조체, 포인터 칸 따위)를 가리키면 놓지 못한 것이다: C 에서 그런 포인터는 객체의 모든 바이트를 걸을 수 있는데(C11 6.3.2.3p7) Pass 4 는 객체가 시작하는 첫 바이트 배열 안에 놓는다(`((uint8 *)&G)[k]` 가 `G.Hdr[*]`. 검증에서 찾음, `byte_steps_over_objects`). 그 걸음은 쓰기의 주소에서 모듈의 호출을 거슬러 찾는다(`byteStepObjects`: 이동·형 변환·phi·select, 매개변수는 모듈 안 호출의 인자, 주소를 꺼낸 함수면 인자 수가 같은 간접 호출의 인자, 모듈 함수의 결과는 그 반환값. 바이트 걸음을 거쳐 자기에게 돌아오는 phi 는 루프가 앞으로 옮기는 포인터이고, 그 시작값에서 변수 첨자로 걷는 것으로 본다. 셋째 단계 둘째 검증에서 찾음: 전에는 쓰기의 주소 자신의 길만 보아 모듈 함수가 돌려준 `(uint8 *)&G + k` 나 호출한 쪽이 걸어서 넘긴 인자, `*q++` 를 놓친 것으로 보지 않았다). 크기를 아는 쓰기가 그 주소가 가리키는 멤버나 원소를 넘으면(`pastMember`: 객체의 형을 따라 가장 안쪽 멤버(다음 멤버까지, 채움 포함)나 원소를 찾음. 변수 첨자는 마지막 원소로 견줌) 그 객체에 놓지 못한 쓰기다(`past_member`). 길이를 모르는 복사·채움·문자열 쓰기가 객체 전체가 아닌 곳에서 시작해도 그렇다(`length_not_known`). 쓰기는 색인의 쓰기 모두다: `store`, `memset`·`memcpy` 의 목적지, 쓰는 C 라이브러리 함수의 목적지, 모델 API 의 `out` 인자, 코드가 모듈에 없는 함수나 묶이지 않은 간접 호출이 쓸 수 있는 포인터 인자(색인과 같이 고정 인자 가운데 모델이 말하지 않은 것. 그런 쓰기의 수는 `by_calls`). 그 쓰기가 닿을 수 있는 객체는 주소를 모듈의 호출을 거슬러 따라가 찾는다(`pointerObjects`: 이동·형 변환·phi·select, 매개변수는 모듈 안 호출의 인자와 주소를 꺼낸 함수면 인자 수가 같은 간접 호출의 인자, 모듈 함수의 결과는 그 반환값. 값마다 한 번만 보므로 깊이 한계가 없다. 깊이 한계에서 잘린 매개변수도 이렇게 모듈 자신의 호출자로 따라간다). 그 길에서 메모리에서 읽은 포인터, 정수에서 만든 포인터, 코드 없는 함수나 간접 호출의 결과, 다른 모듈이 부를 수 있는 함수의 매개변수를 만나면 주소가 메모리에 담기거나 정수로 바뀐 객체(전역은 `keptMembers` 가 그 멤버를 적은 것, 지역 객체는 주소가 잡힌 것)에도 닿는다고 본다. 메모리에서 읽은 포인터를 거친 쓰기도 그렇다. 그런 포인터를 바이트 거리로 움직인 쓰기가 모듈에 있거나 그렇게 움직인 포인터를 메모리에 저장하면, 주소가 담긴 전역은 담긴 멤버만이 아니라 어느 멤버에서나 닿는다고 본다(아래 "바이트 거리로 움직인 담긴 주소"). 그런 객체에서 대상 포인터를 읽는 간접 호출은 풀리지 않은 것으로 본다(`unresolved_by_reason.writes_not_placed`). 수는 `indirect_calls.unplaced_writes`(`writes`, 객체마다의 수 `objects`, 객체를 모르는 길을 만난 것 `through_pointers_not_known`, `by_calls`, `byte_steps_over_objects`, 메모리에서 읽은 포인터를 거친 것 `through_loaded_pointers`, 멤버를 넘는 것 `past_member`, 길이를 모르는 것 `length_not_known`, 상수 첨자가 배열 밖에 남은 것 `index_outside_array`, 객체를 모르는 포인터를 바이트 거리로 움직인 것 `moved_by_bytes`, 그런 포인터를 저장한 곳 `moved_pointers_stored`)다. 간접 호출이 없는 모듈도 센다. Pass 4 색인은 바꾸지 않았다(검증에서 찾음: 전에는 `getUnderlyingObjects` 로 객체를 찾아 매개변수를 거친 쓰기를 객체 없는 쓰기로 두었고, 함수에 준 놓지 못한 주소를 넣지 않았다).
- 상수 바이트 거리(셋째 단계 셋째 검증에서 찾음. HEAD 에도 있던 빈 곳). 객체의 시작에서 상수 바이트 거리(`((uint8 *)&G)[72]`, 그리고 clang 18 이 초기값 안의 멤버 주소로 쓰는 `getelementptr (i8, @G, 64)`)는 그 바이트가 든 멤버에 놓는다. 전에는 G 가 바이트 배열로 시작하면(메시지가 첫 멤버인 앱 전역) 그 배열의 원소 72 로 놓아 배열 밖의 자리가 되었고, 길을 걸음마다 견주는 것이 그 바이트를 다른 멤버의 칸과 맞추지 못했다(처리기 칸의 바이트를 쓰거나 다른 모듈의 메모리로 옮겨도 묶였다). 배열의 원소를 고르는 상수 걸음이 그 배열 밖으로 나가는 것(`AppData.Bytes - 8`, `AppData.Bytes[-8]`, 배열 끝 다음의 `&T[N]`)도 객체에서의 바이트 거리로 놓는다. C 에서 배열 밖의 첨자는 정의되지 않지만 문자 포인터는 객체의 모든 바이트를 걸을 수 있고(C11 6.3.2.3p7), 거리가 상수이면 그 바이트가 정해지므로 가정 없이 놓는다. 이것은 주소 계산을 바로잡은 것이고 Pass 4 색인의 규칙은 그대로다. 경로에 변수 첨자가 있거나 그 바이트가 객체 밖이어서 다시 놓지 못하면 그 첨자는 배열 밖에 남는다(`indexOutside`). 자리를 견주는 판정은 그런 주소를 놓지 못한 것으로 본다: 그 쓰기는 놓지 못한 쓰기(`index_outside_array`)이고, 주소가 새는가를 볼 때 그 읽기는 객체 안의 바이트 범위로 견주며, 그 자리에 담긴 칸은 자리를 모르는 칸(`holdWhole`)이고, 그 자리에서 대상을 읽는 간접 호출은 묶지 않으며(`unresolved_by_reason.target_read_outside_array`), 멤버 범위 가정은 쓰지 않는다(`address with a constant index outside its array`). 개발 대상에서 바뀐 것은 CS 의 `TABLE_INITIALIZERS`(`cs_init.c:107`) 안의 `CS_AppData` 멤버 주소 열두 개(바이트 거리 816, 848, 880, 1136, 1392, 2400 의 멤버 11–16 여섯, 그리고 바이트 거리 19–22, 48, 52 의 `HkPacket` payload 필드 여섯)와 그 값을 실은 자리(`CFE_TBL_Load` 의 원본 인자 `cs_table_processing.c:827`, `:832`, 행 복사의 값, 조건)의 경로다. 전에는 `CS_AppData` 의 첫 바이트 배열 원소(`[0,0,0,0,0,0].[816]` 따위)로 적혔다. 다른 모듈의 facts 는 새 수(0)밖에 바뀌지 않았다. `keptMembers(CS_AppData)` 는 멤버 0 에서 멤버 0, 11–16 이 되었다(CS 작업 마감 고침 뒤에는 `Tbl`(멤버 10)이 더해져 0, 10–16 이다. 아래 "담긴 주소가 배열 끝 다음일 때"). 사건·관계·같은 행위자·제공되지 않은 것은 바뀌지 않았고, 배열 밖에 남은 첨자의 쓰기와 대상 읽기는 0 곳이다.
- 맞지 않는 보기(CS 작업 마감 고침. 셋째 단계 셋째 검증에서 찾음, 2b 에도 있던 빈 곳). 칸을 그 선언된 형과 다른 구조체로 보는 것(`((Over *)&G.Tbl[0].Fn)->f1`, `Count` 위에 놓은 `{pad[8]; 행}` 보기의 원소 1, 그 보기를 바이트 거리에 놓은 것)은 보기의 걸음을 그 칸 아래에 붙여 왔다. 바이트 거리는 맞지만 걸음마다 견주면 다른 칸 안에 놓여, 행 1 의 처리기를 그렇게 쓰거나 다른 모듈의 메모리로 읽어도 묶였다. 이제 전역·지역 변수 안의 주소는 길이 변수의 선언된 형을 걸음마다 따르는가를 본다(필드 걸음은 그 구조체의 멤버 번호와 그 오프셋, 원소 걸음은 그 배열의 원소 크기. 공용체 안에서는 그 안에 드는 어느 보기든 받는다. 스칼라 안의 바이트 거리 걸음에서 끝난다). 따르지 않으면, 길이 상수이고 그 거리가 변수 안이면 변수에서의 바이트 거리로 다시 놓는다(배열 밖 상수 첨자와 같다). 그렇지 않으면(변수 첨자가 있음, 변수 밖) 놓지 못한 주소다: 추출기가 읽지 못한 포인터 산술과 같이 그 쓰기는 놓지 못한 쓰기이고, 그 읽기는 놓지 못한 읽기이며, 그 자리에서 대상을 읽는 호출은 묶지 않는다. 놓지 못한 읽기에는 C 의 형 규칙(5 절의 가정 `c_type_rule_for_reads_not_placed`)을 쓰므로, 놓지 못하게 된 보기의 16 비트 이상의 정수 읽기는 포인터 칸에 담긴 주소를 읽지 않는다고 본다. 그래서 전에는 행에 잘못 놓여 겹친다고 보아 묶지 않던 호출이 이제 묶일 수 있다(검증에서 찾음: 표 위에 놓은 정수 여덟의 보기를 변수 첨자로 읽어 다른 모듈의 메모리에 두는 `Stash = (*(uintptr (*)[8])&AppData.Tbl)[Row]` 는 고치기 전에 묶이지 않았고 이제 묶인다. `type_rule.reads` 1). 같은 읽기를 상수 첨자로 하면 바이트 거리로 처리기 칸에 놓여 규칙을 쓰지 않으므로 묶이지 않는다. 이것은 규칙을 놓지 못한 읽기에만 쓰는 데서 오는 정밀도 질문(5 절의 가정, 정하지 않고 남김)의 한 경우이고, 규칙의 글대로 둔다. 포인터에서 시작한 주소는 맞출 선언된 형이 없어 보지 않는다. 수는 `params.views_not_reconciled`(`placed_by_distance`, `not_placed`. GEP 의 수)이고 `extract_run.json` 의 `rule_counts` 에 모듈을 더해 남는다. 개발 대상에서는 둘 다 0 이다(변수 안의 보기 가운데 선언된 형과 다른 것은 공용체 안의 것뿐이다). 그래서 형 규칙에 기댄 읽기도 늘지 않았다.
- 담긴 주소가 배열 끝 다음일 때(CS 작업 마감 고침. 셋째 단계 셋째 검증에서 찾음). 배열 끝 다음의 주소(`&G.Tbl[2]`, `G.Tbl + 2`)는 바이트 거리로 다음 멤버의 시작에 놓인다(위). 그 주소를 메모리에 담았다가 다시 읽어 한 원소 뒤로 걸어 쓰면(`Saved[-1].Fn = HandC`) 표에 닿는데, `keptMembers` 는 다음 멤버만 담긴 멤버로 적어 그 쓰기가 표에 닿을 수 있다고 보지 않았다(묶였다. 초기값에 담은 것은 전부터, 저장으로 담은 것은 셋째 고침부터). 이제 담긴 주소의 상수 거리가 어느 멤버의 시작이면 거기서 끝나는 멤버도 담긴 멤버로 센다. 거리만 보므로 `&G.m` 으로 만든 주소도 앞 멤버를 같이 센다(다시 놓은 뒤에는 어떻게 만든 주소인지 남지 않는다. 보수적인 쪽이다). 담긴 주소를 다시 읽어 바이트 거리로 움직이면 앞 멤버만이 아니라 변수 어디에나 닿을 수 있다(아래 "바이트 거리로 움직인 담긴 주소"). 개발 대상에서 바뀐 것: `CS_AppData` 의 `Tbl`(`TABLE_INITIALIZERS` 의 `&CS_AppData.OSCodeSeg` 가 그 끝 다음, `cs_init.c:119`), SB 전역의 `PipeTbl`·`BackgroundFile`, SC 전역(`SC_OperData`)의 `CmdPipe`·`AppendTblAddr`·`RtsTblAddr` 가 담긴 멤버가 되었다. 그래서 SB 의 `OS_MutSemCreate`(`cfe_sb_init.c:52`)와 SC 의 `CFE_SB_CreatePipe`(`sc_app.c:193`)가 멤버 범위 가정으로 좁힌 쓰기가 그 멤버에는 범위를 모르는 쓰기로 남고(`kept_members`), SB 의 `OS_QueueGet`·`OS_QueueDelete`(`sb#23`, `sb#24`, `cfe_sb_api.c:428`, `:436`)의 풀지 못한 까닭에 `OS_MutSemCreate`(`sb#1`) 의 핸들이 큐가 아니라는 것이 더해졌다. 관계는 바뀌지 않았다. CS 는 버린 색인에서도 `:252` 를 묶지 않게 되었다(5 절). 이 규칙은 메모리에 담긴 주소에만 쓴다. 배열 끝 다음의 주소를 코드가 빌드에 없는 다른 모듈의 함수에 바로 넘기면 멤버 범위 가정은 전과 같이 다음 멤버(바이트 거리로 놓은 자리)에 적용한다. 그 함수가 한 원소 뒤로 걸어 표에 쓰는 것은 덮지 않는다(검증에서 찾음, 고치기 전에도 같았다. 5 절 열린 한계).
- 메모리에서 읽은 포인터를 거친 포인터 읽기(CS 작업 마감 고침. 셋째 단계 셋째 검증에서 찾음, 2b 에도 있던 빈 곳). 담은 객체를 가리키는 담긴 포인터를 다시 읽어 그것으로 포인터를 읽으면(`Saved = &AppData.Tbl[1]; Stash = (uintptr)Saved->Fn`), Pass 4 는 그 읽기를 포인터를 읽은 칸 아래에 색인하므로 그 값이 담은 객체의 처리기 주소를 보이지 않는다. 전에는 그 값만 보아 주소를 나르지 않는다고 했다(같은 읽기를 8 비트로 하면 날랐다). 이제 주소가 새는가의 판정에서 놓지 못한 자리의 포인터 읽기(메모리에서 읽은 포인터를 거친 것, 읽지 못한 포인터 산술, 깊이 한계에서 잘린 매개변수)는 그 주소를 나르는 값이다. C 의 형 규칙 가정의 글(포인터 읽기는 담긴 주소를 읽을 수 있다, 5 절)과 같아졌다. 개발 대상의 출력은 바뀌지 않았다(묶인 ES 호출 `cfe_es_backgroundtask.c:164` 은 상수 표를 지역 포인터로 읽는다).
- 바이트 거리로 움직인 담긴 주소(점검 답 H1. 감사에서 찾음). 전에는 다시 읽은 포인터로 한 쓰기가 그 주소가 든 맨 위 멤버(`keptMembers`)에만 닿는다고 보았다. 그러나 문자 포인터는 그것이 가리키는 객체의 모든 바이트를 걸을 수 있고(C11 6.3.2.3p7), 그 객체는 멤버를 담은 변수 전체일 수 있다. `container_of` 가 그 꼴이다: `(T *)((char *)p - offsetof(T, m))`, 그리고 같은 계산을 정수로 하는 것(`(T *)((uintptr)p - k)`). CF 의 `container_of` 는 뒤의 꼴이다(`cf_clist.h:69`, 쓰는 곳 `cf_cmd.c:763` 따위). 감사의 시험에서는 `&AppData.Wide` 를 정적 변수에 담았다가 다시 읽어 구조체의 시작으로 돌아가 `Tbl[1].Fn` 에 셋째 처리기를 썼는데, 처음 두 처리기로 묶고 고정했다.
  - 이제 쓰기의 주소를 거슬러 따라간다(`byteMoved`: 이동, 형 변환, phi, select, 매개변수는 모듈 안 호출의 인자와 주소를 꺼낸 함수면 인자 수가 같은 간접 호출의 인자, 모듈 함수의 결과는 그 반환값, 정수에서 만든 포인터는 그 정수의 계산). 객체를 모르는 포인터(메모리에서 읽은 포인터나 정수, 정수에서 만든 포인터, 코드 없는 함수나 간접 호출의 결과, 다른 모듈이 부를 수 있는 함수의 매개변수)를 바이트 거리(상수든 아니든, 0 은 빼고)로 움직인 것이 그 길에 있으면, 그 쓰기는 주소가 메모리에 담긴 전역의 어느 멤버에나 닿는다고 본다. 바이트 거리는 1 바이트 원소의 걸음(`(char *)p + k`)과 포인터의 정수에 하는 산술이다. 모듈의 변수 주소를 정수로 바꾸어 거리를 더하고 다시 포인터로 만든 것도 같다.
  - 움직인 포인터를 메모리에 담았다가 다시 읽어 쓰는 것(검증에서 찾음). `StashA = (App_t *)((uint8 *)KeptW - offsetof(App_t, Wide)); StashA->Tbl[1].Fn = HandC;` 가 처음 두 처리기로 묶이고 고정되었다. 쓰기의 주소 자신의 길에는 걸음이 없기 때문이다. 이제 모듈이 그런 움직인 포인터나 그 정수를 메모리에 저장하면, 객체를 모르는 포인터를 거친 쓰기(`through_pointers_not_known`)는 모두 그 포인터로 하는 쓰기일 수 있다고 보고 `moved_by_bytes` 에 넣는다.
    - 저장은 `store`·원자 교환의 값과 통째로 저장한 집합체의 원소다. 그 값을 `byteMoved` 와 같이 거슬러 따라간다(`movedStores`).
    - 정수에서 거슬러 갈 때, 포인터를 정수로 바꾼 것을 만나면 그 포인터를 위와 같이 따라간다. 메모리에서 읽은 정수, 매개변수, 호출의 결과는 포인터만큼 넓으면 객체를 모르는 포인터의 정수로 본다. 포인터보다 좁은 정수는 주소를 나르지 않는다고 본다(5 절 "확인받지 않은 해석"과 같은 읽기). 그래서 32 비트 계수기의 `++` 는 세지 않는다. 포인터만큼 넓은 정수는 크기나 시간이어도 센다(보수적인 쪽).
    - 정수 관문을 뺐다(lead 결정, 둘째 검증에서 찾음). 전에는 모듈이 포인터를 정수로 바꾸어(`ptrtoint`) 어딘가에 저장할 때만 그런 정수를 셌다. 메모리가 포인터의 정수를 담는 것은 그때뿐이라고 보았으나 틀렸다. 포인터의 바이트는 모듈의 변환 없이도 정수 칸에 든다. 공용체의 멤버, 정수 칸으로의 `memcpy`, 정적 초기값 안의 변환, 다른 모듈의 코드가 그렇다. 실제 예는 MD 다(`md_utils.c:214-217`). `OS_SymbolLookup` 이 기호 주소를 쓰고, `*ResolvedAddr += SymAddr->Offset` 이 그것을 움직여 다시 저장한다. 관문이 있을 때는 MD 가 포인터를 정수로 바꾸어 저장하지 않아 이 저장을 세지 않았다.
    - 저장과 쓰기의 순서는 보지 않는다.
    - 저장한 곳의 수와 위치는 `unplaced_writes.moved_pointers_stored`, `moved_pointer_store_sites` 다. 쓰기의 주소 자신이 움직인 것의 위치는 `moved_write_sites` 다.
    - fixture: `zc_v146.c`(움직인 포인터를 정적 변수에 담음), `zc_v147.c`(그 정수를 담음), `zc_v148.c`(멤버 주소의 정수를 담았다가 정수로 다시 읽어 움직이고 다시 담음. 같은 곳의 32 비트 계수기는 세지 않음). 셋 모두 묶지 않는다. 고치기 전의 도구는 146 을 묶었다(147, 148 은 다른 까닭으로 묶지 않았다). 관문을 뺀 것은 `zc_v149.c`(포인터를 공용체에 담고 정수 멤버로 읽음), `zc_v150.c`(포인터를 `memcpy` 로 정수 칸에 복사), `zc_v151.c`(정적 초기값 안의 멤버 주소의 정수)로 본다. 셋 모두 묶지 않고, 움직인 정수의 저장을 센다. 관문이 있던 도구는 149, 150 을 처음 두 처리기로 묶고 고정했고, 셋의 저장을 세지 않았다(151 은 다른 까닭으로 묶지 않았다).
  - 그런 쓰기가 모듈에 하나라도 있으면, 주소가 담긴 전역에서 대상을 읽는 간접 호출은 묶지 않고(`writes_not_placed`), 그 전역의 메시지 크기 칸도 보이지 않는다(G2, 5 절). 멤버 범위 가정은 범위를 모르는 쓰기를 담긴 멤버만이 아니라 멤버를 뺀 변수 전체에 남긴다(5 절 "쓰기의 범위와 메모리에 담긴 주소"). 수는 `indirect_calls.unplaced_writes.moved_by_bytes` 다(놓지 못한 쓰기 가운데 그런 것).
  - PI 의 답은 메모리에서 읽은 포인터를 말한다. 객체를 모르는 다른 포인터(정수에서 만든 포인터, 다른 모듈에서 온 포인터)도 같은 까닭으로 넣었다. 보수적인 쪽이다. lead 가 이 범위를 그대로 두기로 정했다(5 절).
  - 놓지 못한 쓰기는 이제 간접 호출이 없는 모듈에서도 센다. 전에는 묶음을 정하지 않는 모듈에서 세지 않아 0 으로 적혔다. 멤버 범위 가정이 이 수를 쓰므로 고쳤다(LC 는 간접 호출이 없지만 움직인 쓰기가 있다: `lc_watch.c:883`).
  - 개발 대상에서(아래 수는 규칙을 넣은 뒤의 것이다. 관계가 바뀌지 않는다는 것은 넣기 전에 먼저 재어 확인했다):
    - 쓰기의 주소 자신이 움직인 곳은 137 곳이다(CF 55, CS 50, SC 13, MM 5, OSAL POSIX 3, TBL 3, HK 1, LC 1, LINUX_SYSMON 1, OSAL 1, PSP 1, SBN 1, SBN_F_REMAP 1, TIME 1).
    - 움직인 포인터나 그 정수를 저장한 곳은 132 곳이다(CF 30, ES 30, OSAL POSIX 27, TIME 15, CS 8, OSAL 3, SB 3, SBN 3, PSP 2 + 1, FM 2, SC 2, FS 1, LINUX_SYSMON 1, MD 1, MM 1, MSG 1, TBL 1). SB 의 하나는 `*BufDscPtr = (CFE_SB_BufferD_t *)BufDscAddr`(`cfe_sb_priv.c:510`)로, 메시지 주소에서 버퍼 기술자로 돌아가는 `container_of` 꼴이다. 많은 것은 포인터만큼 넓은 크기나 시간의 계산이다(`cfe_es_cds.c:102`, `cfe_time_utils.c:257` 따위).
    - `moved_by_bytes` 는 131 에서 809 다(ES 151, CF 136, CS 117, SC 103, TBL 103, SB 62, SBN 35, OSAL POSIX 20, PSP 18, OSAL 11, MD 10, MM 10, FM 9, TIME 9, FS 8, LINUX_SYSMON 4, HK 1, LC 1, SBN_F_REMAP 1).
    - 정수 관문을 빼기 전에는 저장 97 곳, `moved_by_bytes` 685 였다. 관문을 빼서 저장 35 곳이 더해졌다. 모두 메모리, 매개변수, 호출의 결과에서 온 포인터만큼 넓은 정수를 움직여 저장한 것이다. 주소인 것은 MD 의 `md_utils.c:217` 이고, 나머지는 크기, 오프셋, 바이트 수, 시간 같은 값이다(`cfe_sb_buf.c:132`, `sc_state.c:132` 따위). 그래서 MD, FM, FS, SC, TIME, LINUX_SYSMON 의 `moved_by_bytes` 가 늘었다. 쓰기의 주소 자신이 움직인 곳(137)은 같다.
    - 관계, 같은 행위자, 제공되지 않은 것은 같다. 묶음은 바뀌지 않았다. 사건은 멤버 범위 가정의 넓힌 쓰기로만 바뀌었다(5 절). 관문을 뺀 것은 사건도 바꾸지 않았다. facts 에서는 이 수와 저장한 곳의 목록만 바뀌었다.
  - C1 의 두 빌드에서도 관계, 같은 행위자, 제공되지 않은 것은 같다. `moved_by_bytes` 는 218 에서 658, 저장한 곳은 216 곳이다(두 빌드가 같다. 정수 관문을 빼기 전에는 646, 190 곳이었다. 관문을 뺀 것은 사건도 바꾸지 않았다). SB 의 저장은 둘이다. 하나는 같은 `container_of` 꼴이고(`cfe_sb_api.c:2072`), 다른 하나는 크기다(`cfe_sb_buf.c:133`). 사건은 SB 의 3 개(`sb#20`, `sb#21`, `sb#21+also0`)의 조건만 바뀌었고, 이 셋은 첫 단계(`26684b2`)의 것과 같아졌다(CS 작업 마감에서 담긴 멤버로 좁혔던 쓰기가 다시 넓어짐).
- 호출이 포인터를 담은 객체를 자기 인자로 넘기면(`passed_to (indirect)`), 대상이 모두 묶일 때만 받는다.
- 묶은 호출의 쓰기: 대상이 모두 묶이고 따로 둔 대안이 없으면 그 호출은 직접 호출처럼 대상 함수 안의 쓰기로만 보인다. 그렇지 않으면(묶지 못한 대상이 있거나 규칙 `module` 이 대안을 따로 두었으면) 포인터로 부르는 호출의 쓰기(`passed_to (indirect)`, 포인터 인자를 쓸 수 있음)도 남는다.
- 색인은 직접 호출만으로 한 번 만들고, 그 색인에서 읽은 대상으로 묶어 다시 만든다. 읽은 묶음이 만든 묶음과 같아질 때까지(4 번까지) 되풀이하고, 같아지지 않으면 묶지 않는다(`not_settled`).
- 규칙(`--indirect-target-rule`, `params.indirect_target_rule`). `exact`(기본값, PI 결정): 위 그대로. `module`: 다른 모듈이 부를 수 있는 함수의 매개변수를 거친 대안(이 모듈에 호출 지점이 있는 외부 연결 함수의 `param` 대안)과 범위를 모르는 쓰기(`maybe_enclosing`)를 따로 두고 센다(`alternatives_set_aside`, 묶은 호출의 것만). 범위를 모르는 쓰기는 포인터가 든 객체의 주소를 다른 호출에 넘긴 것이므로, 그 객체에 담긴 함수는 주소가 샌 것이 되어 묶이지 않는다. 그래서 `module` 로 묶이는 것은 매개변수 대안만 따로 둔 호출이다. 개발 대상에서 두 규칙의 사건·관계·같은 행위자 출력은 바이트까지 같다. facts 는 `params.indirect_target_rule` 말고 resourceid 의 수만 다르다(`address_escapes` 0→1, `no_target_can_be_bound` 0→1). ES 와 OSAL 의 facts 는 같다. ES 는 두 규칙 모두 `cfe_es_backgroundtask.c:164` 하나를 묶는다. ES 의 CRC 호출(`cfe_es_api.c:1554`)은 두 규칙 모두 묶이지 않는다: 대상을 풀지 못한 인자 수가 같은 간접 호출이 ES 에 있어 그 호출이 대상에 닿을 수 있다(`reached_by_a_call_not_bound` 2). `module` 이 그 호출도 묶은 것은 둘째 단계의 일이다. 멤버 범위 가정의 기본 규칙에서 CS 의 `cs_table_processing.c:252` 는 두 규칙 모두 묶이지 않는다(5 절).
- 수: `sites`, `indirect_sites_bound`, `indirect_targets_unresolved`, `unresolved_by_reason`(`value_not_a_function`, `callers_in_other_modules`, `writers_of_unknown_extent`, `own_argument_written_and_not_every_target_bound`, `no_target_can_be_bound`, `writes_not_placed`, `target_read_outside_array`; 호출 하나가 여럿에 들 수 있다), `alternatives_set_aside`, `arity_mismatch`, `address_escapes`, `reached_by_a_call_not_bound`, `targets_not_defined`(이 넷은 (호출, 대상) 쌍), `functions_whose_address_escapes`(쓰는 색인에서 주소가 샌 함수의 이름과 처음 만난 까닭. 대상이 풀리지 않은 호출의 대상은 `address_escapes` 에 들지 않으므로 따로 적는다. `extract_run.json` 의 `rule_counts` 에는 그 수), `closed_world_alternatives`(닫힌 세계로 빈 것이 된 대상 대안), `receiver_selected`, `receiver_pinned`, `receiver_without_variable_row`, `receiver_not_pinned`(이 셋은 (호출, 대상) 쌍), `receiver_not_pinned_by_reason`, `index_passes`, `not_settled`. `escapes_by_pointer_distance` 는 쓰는 색인의 판정만 센다(전에는 앞선 판정과 버린 색인의 것도 남았다). 묶음이 같아지지 않으면(`not_settled`) 묶은 수와 행 고정의 수는 0 이고, 그 호출들은 풀리지 않은 것으로 센다.
- 판정의 한계값은 `params.limits` 에 값(`values`)과 닿은 횟수(`hits`)로 적는다(8 절). 한계에 닿으면 판정은 "보이지 않음" 쪽으로 간다: 함수 주소가 든 상수를 다 읽지 못하면 객체 전체가 담는 칸이고, 다른 모듈에 넘긴 포인터의 값을 다 따라가지 못하면 샌 것이다.

받는 쪽이 고르는 콜백의 행 고정(추출기, `calls[].pinned`, `calls[].not_pinned`).

- 묶은 간접 호출의 대상 포인터를 인자 하나가 가리키는 객체의 필드에서 읽으면(`p->fn(p, ...)`, 그 인자를 "받는 쪽"이라 한다) 대상 F 는 받는 쪽이 F 를 담은 행을 가리킬 때만 불린다. 그래서 F 의 그 매개변수를 호출의 인자 대신 그 행들의 주소로 묶는다(`pinned`: `{"fn", "arg", "at": [AV,...]}`). 행이 둘 이상이면 그 행들이 모두 대안이다(`may`).
- 행을 보이는 방법. 받는 쪽 값의 대안마다, 변수 첨자인 마지막 걸음(`[*]`)의 행 r(원소 수를 알아야 한다, 4096 까지)에서 대상 필드의 칸이 F 를 담을 수 있는가를 그 칸의 쓰기로 본다. 상수 전역은 초기값, 그 밖은 초기값과 모듈의 쓰기다. F 를 쓸 수 있는 쓰기는 F 를 값으로 가진 저장(상수 행에 정확히 쓴 것만 받는다)과 복사다. 복사는 행 하나 길이의 행 복사이고, 원본 행이 목적지 행과 같다고 보여야 한다(상수 행, 또는 목적지와 같은 이름의 변수 첨자. 위 "행 복사"). 칸의 행은 칸의 바이트 위치에서 구한다(대상 필드가 행의 첫 필드이면 행 0 의 칸의 경로가 행 위에서 끝나, 전에는 "a copy over the callee field that is not a copy of whole rows" 로 고정하지 못했다). 원본 칸은 같은 방법으로 본다(4 단계까지). F 의 주소는 모듈 밖으로 새지 않으므로(묶을 조건) API 의 out 인자나 다른 모듈의 함수가 쓴 것은 F 일 수 없다.
- 받는 쪽 값에 상수 행이나 객체 하나인 대안은 그대로 둔다. 다른 모듈의 호출자를 뜻하는 매개변수 대안은, 그 함수를 빌드의 다른 모듈이 정의하지도 참조하지도 않으면 빈 것이고, 아니면 행을 보일 수 없다.
- 행을 보이지 못하면 F 는 전과 같이 묶되 행을 고정하지 않고, 까닭을 `not_pinned`(`{"fn", "why"}`)와 `receiver_not_pinned_by_reason` 에 남긴다. 까닭: `receiver from a caller in another module`, `receiver not in an object of the module`, `receiver is not an address`, `receiver in rows of nested arrays`, `receiver below a variable row`, `receiver row count not known`, `callee field not in the receiver's object`, `a store of the function at a row that is not known`, `a copy of unknown length over the callee field`, `a copy over the callee field that is not a copy of whole rows`, `a copy whose source row is not shown to be the destination row`, `a copy from a source that is not known`, `a copy into rows of nested arrays`, `a copy from rows of nested arrays`, `initializer not read at the callee field`, `callee field not in an object of the module`, `row copies nested too deep`.
- 받는 쪽은 대상 포인터를 읽은 주소에서 상수 거리를 뗀 값과 같은 값인 인자다. 따로 계산한 같은 주소(`T[i].Fn(&T[i])`: 같은 배열, 같은 형, 같은 첨자 값이나 같은 상수의 주소 계산)도 같다고 본다. 대상 포인터를 읽은 객체 안을 가리키는 인자가 있는데 받는 쪽이라고 보이지 않으면(`T[i].Fn(&T[j])`), 대상을 묶되 고정하지 않고 `argument in the callee's object not shown to be the receiver` 로 센다(`receiver_selected` 에 넣는다).
- 고정은 묶음의 일부다. 색인을 다시 만들 때 함께 같아져야 한다(`not_settled`).

쓴 호출의 키(추출기, `api_out` SRC 의 `key_at`, `params.api_out_key_at`).

- 상수 경로의 위치 A 를 읽을 때 그 위치를 out 인자로 쓴 API 호출이 있고, 그 out 인자가 호출한 함수의 매개변수 p 에 상수 거리 d 를 더한 것이면, A 를 쓴 그 호출에서는 p 가 A − d 였다. 그 호출의 키 인자를 p 를 A − d 로 묶어 다시 읽고, 호출 자신의 인자와 다르면 `key_at` 으로 붙인다. 한 함수가 표의 모든 행을 맡는 경우(`CFE_TBL_Register(&tw->DefHandle, tw->DefTableName, ...)`)에 고정된 행이나 상수 행에서 읽은 핸들·테이블 주소가 그 행의 테이블만 가리키게 된다. 그 수는 출력에 적힌 것이다.
- Pass 4 는 `key_at` 이 있으면 그 호출의 키를 `key_at` 의 인자로 다시 푼다(핸들의 생산자, 테이블 주소의 내용). 수는 `run.json` 의 `stats.api_out_key_at_used`.

빌드의 닫힌 세계(추출기, `params.closed_world`, `--build-symbols`).

- `run_target.py` 는 추출 전에 모든 모듈의 외부 정의와 참조(선언)를 `resdep-extract --list-symbols` 로 적고 하나로 모은다(`build_symbols.json`, 실행 디렉터리). 모듈 목록은 `modules.json` 의 모듈 전부다(테이블 모듈 포함). 각 모듈의 추출은 그 파일을 받는다.
- 외부 연결 전역이나 함수를 빌드의 다른 모듈이 정의하지도 참조하지도 않으면 내부 연결로 본다. 해소기가 매개변수에 쓰는 닫힌 세계(다른 모듈의 호출 지점이 없으면 그 대안은 빈 것)와 같다. 쓰는 곳: 주소가 새는가(담은 객체), 간접 호출 대상의 매개변수 대안(빈 것), 받는 쪽 값의 매개변수 대안(빈 것), 묶은 함수의 `param` 대안. 그 밖의 값 계산(`open`)은 전과 같다.
- 함수의 매개변수 대안을 빈 것으로 보려면 그 함수의 주소가 쓰이지 않아야 한다. 주소가 쓰인 함수는 그 주소가 간 곳(다른 모듈 포함)에서 포인터로 불릴 수 있다(`y_closed_taken.c`). 묶은 함수는 따로다: 묶을 때 그 주소가 새지 않고 닿는 간접 호출이 모두 묶였음을 이미 보였다.
- 이름으로 찾는 것. 빌드의 어느 모듈이든 상수 데이터의 문자열(C 식별자 꼴의 조각)로 그 이름을 적었거나, bitcode 밖의 빌드 파일이 그 이름을 적었으면(시작 스크립트의 진입 기호, `build_symbols.json` 의 `names_outside_bitcode`) 내부로 보지 않는다. 그런 이름은 `named_by_strings` 에 적는다. 컴파일러가 함수 안에 두는 그 함수 자신의 이름 문자열(`__func__`)도 다른 문자열과 같이 센다(점검 답 H5. 전에는 사건 메시지에 쓰인다고 보아 뺐으나 문자열마다 확인한 것이 아니었다). 조각의 길이는 보지 않는다(C 는 식별자 길이의 상한을 정하지 않는다. 점검 답 H6. 전에는 256 자보다 길면 버렸다). 한 전역의 초기값에서 보는 상수는 65536 개까지다(한계 `string_constants_per_initializer`). 그 한계에 닿은 모듈의 문자열은 빌드의 어느 이름이든 적을 수 있으므로, 빌드의 모든 외부 정의를 이름으로 찾을 수 있는 것으로 둔다(어느 모듈에서도 내부로 보지 않음). 닿은 모듈은 facts 의 `closed_world.strings_cut_in` 에, 닿은 초기값의 수는 기호 목록의 `strings_cut` 과 `limits.hits` 에 적는다. 개발 대상과 C1 에서는 닿지 않는다. `__func__` 를 세면서 개발 대상의 `named_by_strings` 가 늘었다(ES 0→55, OSAL 0→51, SB 0→26, TBL 0→15, OSAL_POSIX_IMPL 0→8, EVS 0→4, FS 0→4, HS 1→3, CF 1→2, SCH_LAB 1→2, TIME 0→2, OSAL_GENERIC_LINUX_IMPL 0→1, PSP 0→1. 내부로 본 정의는 모두 1794→1623). 그래서 ES 의 facts 에서 닫힌 세계로 빈 것이 된 대안이 30→9, `callers_in_other_modules` 가 1→10, `guard_depth` 에 닿은 수가 55→75 가 되었다(묶은 호출은 그대로 하나). 출력에서 바뀐 것은 `es#4`, `es#5`(`cfe_es_perf.c:359`, `:373`)의 `cond` 뿐이고 관계는 같다. C1 의 두 빌드에서도 같다: `named_by_strings` 가 늘고(ES 0→61, OSAL 0→44, SB 0→18, TBL 0→15, BPLIB 0→13, OSAL_POSIX_IMPL 0→6, BP 1→3, EVS 0→2, FS 0→2, SCH_LAB 1→2, OSAL_GENERIC_LINUX_IMPL 0→1, TIME 0→1, UNSOCK_INTF 0→1), ES 의 수가 같은 만큼 바뀌며(30→9, 1→10, `guard_depth` 49→69), 바뀐 출력은 `es#4`, `es#5`(이 빌드의 `cfe_es_perf.c:343`, `:357`)의 `cond` 뿐이다. 개발 대상에서는 SBN 이 설정 표의 문자열로 찾는 `SBN_UDP_Ops`, `SBN_F_Remap`(`sbn_conf_tbl.c:25,31`, `sbn_app.c:1065,1082` 의 `OS_SymbolLookup`)과 시작 스크립트의 진입 기호가 여기에 든다.
- 모듈 목록을 모르면(파일을 주지 않음, 그 모듈이 목록에 없음) 전과 같고, `known: false` 와 까닭을 적는다. 알면 `build_modules`, `external_definitions`, `treated_as_internal`, `decided_by_it`(닫힌 세계로 내부로 본 것이 판정에 쓰인 이름)을 적는다. `extract_run.json` 의 `closed_world` 와 `run.json` 의 `closed_world` 는 모든 모듈의 합이다.
- 그래도 보이지 않는 것: 실행 중에 명령이 준 이름으로 찾는 것. MM 과 MD 는 지상 명령의 기호 이름을 `OS_SymbolLookup` 으로 찾아 그 주소를 읽고 쓴다(`mm_utils.c:525`, `md_utils.c:214`). 그런 이름은 빌드 안에 없으므로 어느 외부 연결 전역이든 그렇게 쓰일 수 있다(예: `CS_AppData`). 닫힌 세계는 이 경로를 보지 않는다. 해소기의 닫힌 세계도 같다. 이것은 분석의 가정으로 `run.json` 의 `assumptions` 에 적는다(5 절).
- 같은 파일에는 외부 함수마다 매개변수가 가리키는 C 형의 이름과 크기(정의의 디버그 정보, 포인터가 아닌 매개변수는 `null`), 가변 인자 함수의 목록(`varargs`), 포인터 매개변수로 함수가 닿는 바이트의 요약(`reach`)을 적는다. 멤버 범위 가정(5 절)이 쓴다. 요약은 다음과 같다.
  - 받은 주소에서의 거리 범위를 따라간다. 상수 첨자와 필드는 거리를 더하고, 길이를 아는 배열 안의 변수 첨자는 그 배열 안의 범위를 더한다(C 에서 첨자는 그 배열 안에 머문다). 읽기·쓰기는 그 범위에 형의 크기를 더한 바이트에 닿는다. 길이가 상수인 `memset`/`memcpy` 도 같고, 길이가 매개변수이면 호출의 인자로 본다(`hi_args`). 모듈 안의 함수에 넘기면 그 함수의 요약을 더하고, 다른 모듈의 함수에 넘기면 그 호출을 적는다(`calls`: 함수, 인자, 거리 범위, 상수 인자). 받은 바이트를 복사의 원본으로 쓰면(`memcpy`·`memmove`·`strncpy`) `copies` 에 적는다(복사한 바이트에 포인터가 있으면 뒤에 누가 읽어 따라갈지 요약이 보지 못한다. 문제가 되는지는 호출 쪽에서 멤버가 포인터를 담을 수 있는가로 정한다, 5 절). `memchr` 같은 C 라이브러리 함수가 돌려준 포인터는 받은 범위 안에 있다고 보고, 문자열 길이만큼이면 그 포인터로 하는 접근은 놓지 못한다. `memcpy`·`memmove`·`memset`·`strncpy` 가 돌려준 포인터는 첫 인자이므로 그 거리 범위로 따라간다. 이 C 라이브러리 함수 15 개는 모델이 아니라 추출기의 코드(`symbols.cpp`)에 있다. 목적지·원본·길이 인자의 번호(`kLibSizes`): `memcpy`(C11 7.24.2.1), `memmove`(C11 7.24.2.2), `strncpy`(C11 7.24.2.4), `memcmp`(C11 7.24.4.1), `strncmp`(C11 7.24.4.4), `memset`(C11 7.24.6.1), `strnlen`(POSIX.1-2008), `bzero`(옛 BSD 함수. glibc 가 주고, POSIX.1-2008 에서 빠졌다). 첫 인자 안의 포인터나 널을 돌려주는 것(`kLibInto`): `memchr`(C11 7.24.5.1), `strchr`(C11 7.24.5.2), `strpbrk`(C11 7.24.5.4), `strrchr`(C11 7.24.5.5), `strstr`(C11 7.24.5.7), `memrchr`·`strchrnul`(glibc 의 GNU 확장). 인자 번호는 이 절들과 맞는다(감사에서 확인). 비교는 접근이 아니다. 두 주소의 차는 다른 쪽도 같은 매개변수에서만 나온 포인터일 때만 접근이 아니다(그때 차는 받은 주소와 상관없는 거리다). 다른 쪽을 거꾸로 따라가 매개변수 자신, 그 이동과 형 변환, 들어오는 값이 모두 그런 phi·select 만 만나야 한다. 매개변수와 다른 포인터를 고르는 phi·select, 읽기, 호출이 돌려준 값을 만나면 다른 쪽이 그 밖의 포인터일 수 있다. 다른 쪽이 그 밖의 포인터면 그 포인터와 차로 받은 주소를 다시 만들 수 있으므로 놓지 못한 것이다.
  - 받은 바이트에서 읽은 포인터(포인터를 읽은 것, 읽은 구조체·벡터의 포인터 원소, 읽은 정수를 그 함수 안에서 포인터로 바꾼 것)도 따라간다. 그 포인터가 무엇을 가리키는지는 받은 바이트에 무엇이 있느냐에 달렸고 요약은 그것을 모른다. 그래서 그 포인터의 쓰임 가운데 메모리에 닿지 않는 것(비교, 오프셋·형 변환·phi·select 를 거친 같은 쓰임, 아래의 찍기만 하는 정수 변환, 모듈 안의 함수에 넘겼는데 그 함수의 요약이 그 매개변수로 아무것도 하지 않음(간직하지도 돌려주지도 않음). 그 함수가 찍기만 하면 그 변환의 위치도 `printed` 에 옮긴다)만 받는다. 그 밖의 쓰임은 요약을 완전하지 않게 한다: 그 포인터로 읽기·쓰기·복사(`a pointer read from what it received is followed`), 저장·반환·다른 호출에 넘김(`... is handed on`), 부름(`... is called`), 찍기 밖의 정수 변환(`... is converted to an integer`).
  - 받은 바이트에서 읽은 포인터 아닌 값은 종류대로 따라간다(PI 결정 G4). 포인터만큼 넓은 정수(이 대상에서 64 비트)는 주소를 정수로 담은 것일 수 있으므로 읽은 포인터와 같다: 형 변환·산술(결과도 그만큼 넓을 때)·phi·select 로 따라가고, 비교·분기·찍기 함수의 정수 변환으로만 쓰이면 메모리에 닿지 않으며, 포인터로 바꾸면 포인터로 따라가고, 그 밖으로 넘기면(값으로 저장, 다른 호출의 인자, 반환, 구조체·벡터에 넣음, 첨자) 요약이 완전하지 않다(`an integer as wide as a pointer read from what it received is handed on`). 더 좁게 자르면 주소를 나르지 않는다고 본다. 바이트(8 비트 정수와 그것으로 계산한 값)는 C 의 형 규칙에서 어느 객체의 바이트든 읽을 수 있으므로 포인터의 바이트일 수 있다. C 의 읽기가 아닌 읽기(추출기의 패스가 `memcpy`·구조체 복사에서 만든 읽기, 5 절)는 포인터보다 좁으면 폭과 상관없이 바이트다(검증에서 찾음: 두 32 비트 반쪽의 `memcpy` 가 `narrow` 였다). 넘기면 `copies` 에 `hands on a value read from what it received` 로 적고 호출 쪽에서 X 가 포인터를 담을 수 있는가로 정한다(5 절). 더 좁은 정수(16·32 비트)와 부동소수는 형 규칙에서 포인터의 바이트를 읽지 못하고 공용체를 거칠 때만 읽는다: 넘기면 `narrow`(`hands on a value narrower than a pointer read from what it received`)로 적고 호출 쪽에서 X 가 공용체 안에 포인터를 담을 수 있는가로 정한다. 구조체·벡터 값은 원소를 따라가고, 통째로 넘기면 형에 든 것으로 정한다(포인터: `a pointer ... is handed on`, 넓은 정수: 완전하지 않음, 바이트: `copies`, 그 밖: `narrow`). 비교·분기·찍기 함수의 정수 변환으로만 쓰인 읽기는 `printed_reads`(`파일:줄 함수`, 줄은 읽은 곳)에 적는다. 그 값은 받은 바이트가 주소를 담을 때만 주소이므로 빌드 전체의 찍기만 하는 변환의 수에는 넣지 않고, 호출 쪽에서 X 가 포인터를 담을 수 있으면 그 호출이 기댄 찍기만 하는 변환으로 센다(5 절).
  - 받은 포인터를 값으로 저장한 곳(G2). 그 함수 자신의 지역 객체(상수 거리)이면 그 칸이 받은 포인터를 담는다고 적고, 그 함수의 매개변수 k 가 가리키는 곳(상수 거리 d)이면 `stored_into` 에 `[k, d]` 로 적어 호출한 쪽이 그 인자로 다시 본다(모듈 안의 호출. 다른 모듈의 소비자에게는 전과 같이 넘김 `stored as a value`). 상수 거리로 돌려주면 `returns_at` 에 적고 호출한 쪽이 그 호출의 결과를 받은 포인터로 따라간다(다른 모듈의 소비자에게는 넘김 `returned`). 지역 객체는 함수 안에 머물 때만 따라간다: 그 주소가 그 함수의 읽기·쓰기, 비교, 모듈 안의 함수(그 매개변수의 요약이 완전하고, 넘김·`stored_into`·`copies`·다른 모듈 호출·길이를 모르는 복사가 없음. `returns_at` 은 돌려받은 값을 그 객체로 따라감)에만 쓰여야 한다. 받은 포인터를 담은 칸을 포인터로 정확히 읽으면 받은 포인터로 따라가고, 일부를 읽거나 자리를 모르게 읽으면 머물지 않는 것이다. 객체가 공용체를 가지면(디버그 형, 없으면 IR 형에 공용체나 이름 없는 구조체) 그 객체를 받은 함수가 더 좁은 값을 넘기는 것(`narrow`)도 머물지 않는 것이다: 공용체의 다른 멤버로 읽은 반쪽이 받은 포인터의 바이트다(C11 6.5.2.3. 검증에서 찾음, `... which hands on a value narrower than a pointer read from what it received, and the object may hold it in a union`). 머물지 않으면 전과 같이 넘김이고 `handoff` 가 까닭을 적는다(`stored as a value in a stack object that is passed to CFE_SB_TransmitTxn_Init, which stores it` 따위). 따라간 칸의 수는 `kept_in_locals` 다. 그런 객체를 받은 모듈 안의 함수가 그 칸을 다시 읽으면, 그 함수의 요약이 완전하다는 것은 다시 읽은 포인터를 비교하거나 찍기만 한다는 뜻이다(찍은 위치는 `printed` 에 옮긴다).
  - 받은 바이트를 원본으로 하는 길이를 모르는 복사는 위치와 거리 범위를 `lengths_not_known`(`[파일:줄, lo, hi]`)에 적는다. 그 밖에 놓지 못한 것이 없으면 `complete_but_lengths: true` 이고 `complete` 는 `false`(`a copy or fill of a length not known`)다. 호출 쪽에서 모델이 그 위치를 들면 메시지 크기로 정한다(5 절).
  - 서식 함수(`format_functions`, `snprintf`, G3)의 서식 뒤 가변 인자로 정수 변환으로만 쓰이는 주소의 정수 변환도, 목적지가 그 호출이 든 함수 자신의 지역 객체이고 그 객체의 주소가 서식 함수의 목적지, 그냥 쓰기, 찍기 함수의 `%s` 가변 인자, 읽기만 하는 함수(`read_only_functions`, `strlen`)의 인자로만 쓰이면 메모리에 닿지 않는 것으로 본다. 위치는 `formatted`(`파일:줄 snprintf`)에 적고 찍기만 하는 변환과 따로 센다. 목적지가 그 함수의 지역 객체가 아니면(매개변수, 전역) `a buffer that is not a stack object of the function`, 다른 쓰임이 있으면 `a buffer that is read otherwise`·`a buffer that is given to <함수>` 로 받지 않는다(`print_refused`).
  - 따라간 모듈 안의 함수 가운데 외부 연결인 것은 `follows` 에 적는다. 소비자는 그 이름을 빌드의 다른 모듈도 정의하면(`defined by more than one module`) 요약을 쓰지 않는다. 링커가 다른 정의로 바꿀 수 있는 정의(weak, linkonce, available_externally, 끼워 넣을 수 있는 것)는 요약이 따라가지 않는다(`<함수>: a definition that can be replaced at link time`). 직접 피호출 함수에 하던 것을 안쪽 함수에도 한다(검증에서 찾음).
  - 찍기만 하는 정수 변환. 주소(받은 포인터나 거기서 읽은 포인터)를 정수로 바꾼 값과 그 값에서 형 변환·phi·select 로만 얻은 값이 모두 모델의 찍기 함수(`print_functions`, 3.6 절)를 직접 부르는 호출의 서식 인자 뒤의 가변 인자로만 쓰이고, 그 호출의 서식이 상수 문자열이며 그 인자를 찍는 변환이 정수 변환(`d i o u x X`), `c`, 폭·정밀도의 `*` 이고, 서식의 변환이 모두 C 의 변환이며 가변 인자마다 그 변환이 받는 종류(정수: `d i o u x X c` 와 `*`, 포인터: `s p n`, `double`: `f F e E g G a A`, `long double`: 그것에 `L`)이고 변환 수만큼 인자가 있으면(그래야 그 인자를 그 변환이 받는다), 그 변환은 메모리에 닿지 않는 것으로 보고 요약은 그대로다. 변환의 위치와 찍기 함수를 `printed` 에 적는다(`파일:줄 함수`). 찍기 함수는 모델의 이름과 같은 외부 함수다. 모듈 자신의 같은 이름 내부 함수는 찍기 함수가 아니다. 그 값이나 거기서 얻은 값을 한 번이라도 저장, 비교, 산술, 반환, 다른 함수(찍기 함수가 아닌 것, 서식 앞의 인자, 포인터로 부르는 호출), select 의 조건에 쓰면 전과 같이 `converted to an integer` 다. 찍기 함수가 받지만 변환이 `%s`·`%n` 따위이거나, 서식을 읽지 못하거나(상수가 아님, 위치 인자, 그 인자의 변환이 없음, C 의 변환이 아닌 글자: `%m` 은 인자를 받지 않으므로 그 뒤의 짝이 어긋난다, `a format that is not read`), 서식이 인자와 맞지 않으면(종류가 다른 인자, 인자보다 많은 변환: `a format that does not match its arguments`) `converted to an integer printed with <까닭>` 이고 그 위치와 까닭을 `print_refused` 에 적는다(`extract_run.json` 의 `print_only_conversions.refused` 가 그 합이다. 요약은 완전하지 않은 첫 까닭에서 멈추므로, 한 함수의 둘째 이후 변환은 적히지 않을 수 있다. 3.10 절). 찍기 함수 목록은 추출기에 적지 않고 모델에서 받는다(`resdep-extract --list-symbols --apis apis.json`). 목록을 받지 않으면 받아들이는 변환이 없다.
  - 요약이 놓지 못한 쓰임이 있으면 `complete: false` 와 처음 만난 까닭(`why`)을 적는다: 거리를 모르는 이동, 루프에서 자라는 거리, 길이를 모르는 복사, 정수로 바꿈(찍기만 하는 것은 빼고), 다른 포인터와의 차(`its distance from another pointer is taken`), 조건으로 쓰임, 포인터로 부름, 재귀, 받은 바이트에서 읽은 포인터의 쓰임(위), 한계값. 포인터를 그대로 넘기는 쓰임(값으로 저장, 반환, 포인터로 부르는 호출에 넘김, 가변 인자로 넘김)은 `handoff` 에 따로 적는다. 요약의 한계값(따라간 값 4096 개, 범위가 넓어진 횟수 2, 적은 호출 128 개)에 닿아도 놓지 못한 것이다. 읽은 값을 따라가는 것과 찍기만 하는 정수 변환을 보는 것도 따라간 값 4096 개에서 멈추고 `summary limit reached` 다. 읽은 구조체·벡터 값의 형에 포인터가 있는가는 형을 32 단계까지 내려가 보고, 넘으면 `summary limit reached` 다. 한계값과 닿은 횟수는 기호 목록의 모듈마다 `limits` 에 있다(`values` 와 `hits` 가 같은 이름을 가진다: `reach_values`, `reach_widen`, `reach_calls`, `pointer_type_depth`, `string_constants_per_initializer`, `typedef_depth`. 요약의 한계는 그 한계로 바로 멈춘 요약의 수를 센다). 한계로 멈춘 요약은 `limit` 에 그 한계의 이름을 적는다. 피호출 함수의 요약이 한계로 멈춰 완전하지 않게 된 요약도 그 이름을 물려받는다. `reach_widen` 으로 멈춘 요약의 `lo`·`hi` 는 한계값에 달린 부분 값이므로 `lo_hi_partial: true` 를 붙인다(점검 답 H7, 감사 A12. 값은 그대로 두고 표시만 한다. 멤버 범위 판정은 전과 같이 그 값을 쓴다). 그런 요약의 범위를 받아들인 요약(피호출 함수의 요약을 더한 것)도 붙인다(검증에서 찾음: 전에는 바로 멈춘 것에만 붙어 물려받은 것 8 개에 없었다). 완전하지 않은 요약은 어느 까닭이든 처음 만난 놓지 못한 쓰임에서 멈추므로 `lo`·`hi` 는 그때까지 본 것이다. `lo_hi_partial` 은 그 가운데 한계값에 달린 것을 적는다. `extract_run.json` 의 `reach_limits` 는 그 합이고, `summaries_at_a_limit` 은 `limit` 나 `lo_hi_partial` 이 있는 요약의 수다.
- Pass 4 의 실행 문맥은 이 묶음을 따라가지 않는다(4 절, 매개변수 `follow_resolved_indirect_calls`).

포인터 칸(추출기 SRC 의 `cell`, `params.deref_cells_generalised`).

- 포인터를 메모리에서 읽어 들어간 위치의 쓰기는 그 포인터를 읽은 칸이 같은 것끼리 모은다. 칸의 경로가 같은 뿌리에서 같은 걸음이고, 다른 자리마다 한쪽이 변수 첨자이고 다른 쪽이 상수 첨자이며 원소 크기가 같으면, 다른 칸의 쓰기도 모으고 `"cell":"may"` 를 붙인다. 두 상수 첨자가 다르면 다른 칸이다.
- `cell: "may"` 인 쓰기는 반드시 쓴 것이 아니다. `scope` 가 없어도 Pass 4 는 그 값을 `may` 대안으로만 쓴다(길이 제한 문자열 복사에도). 행 대응의 `dst` 는 붙지 않는다.
- 수는 출력에 적힌 그런 쓰기의 수다(`bound_hits` 와 같은 단위).

Pass 4 에 더한 것: `cell: "may"` 쓰기의 값은 `may`(`cell_may_writers`). 포인터 `phi` 안의 널 대안으로는 읽지 않는다(`null_pointer_alternatives_dropped`). 주소에서의 적재(`resource.other_load_paths`)는 5 절이다.

### 3.13 기동 순서 (모델 확장 단계 1)

관계마다 "사용 쪽이 제공 쪽보다 먼저 돌 수 있는가"를 적는다. 규칙은 모델에 적는다. 순서 자체(코어 객체 표의 순서, 시작 스크립트의 순서)는 빌드 설정이라 도구가 빌드에서 읽는다. 모델에는 값을 적지 않는다.

모델의 규칙(`model/cfs-v7.0.1/es.yaml`, 머리 주석에 필드 설명).

- `es_main_start.sequence`: 기동 문맥(`CFE_ES_Main`)이 하는 일의 차례다. 코어 객체 표의 행마다 `es_core_start`, 단계 3, 시작 스크립트의 줄마다 `es_startup_entry` 또는 `es_startup_lib_entry`, 단계 4, 단계 5. 근거 `cfe_es_start.c:183-234`, `cfe_es_apps.c:222-326`.
- `order_from`: 되풀이되는 일의 차례를 어디서 읽는가. `core object table` 또는 `startup script` 둘뿐이다.
- `start_order`: 한 일이 끝나야 다음 일이 시작되는가.
  - `es_core_start`: `early_init: first`(모든 행의 EarlyInit 이 표 순서로 먼저 돈다), `next_after: {resource: es_app, state: running}`(띄운 코어 앱이 RUNNING 이 되어야 다음 행을 띄운다. 시간 안에 안 되면 ES 가 시스템을 멈춘다). 근거 `cfe_es_start.c:751-773`, `775-847`, `860-918`.
  - `es_startup_entry`: `next_after: created`. task 를 만들고 바로 다음 줄로 간다. 기다리지 않는다. 근거 `cfe_es_apps.c:313`, `427`, `876-902`.
  - `es_startup_lib_entry`: `next_after: returned`. 초기화 함수가 끝나야 다음 줄을 읽는다. 근거 `cfe_es_apps.c:313`, `1010-1020`.
- `es_main_start.key: {from_steps: key}`: 단계마다 사건 하나를 낸다(`step:<키>:es_main_start`, 키 3, 4, 5). 대기 API(`CFE_ES_WaitForSystemState`, `CFE_ES_WaitForStartupSync`)의 전제 `reached` 는 이미 모델에 있었다. 제공하는 사건이 없었을 뿐이다. 이제 모든 대기 호출이 같은 규칙으로 그 단계와 이어진다(사례 E05).
- `performed_in`: 서비스 task 에서 도는 비 API 동작을 실제로 하는 함수다. `runs_in: service task` 인 동작 13 개 모두에 적었다. 사건이 있는 것은 넷이다(`sb_task_init`: `CFE_SB_AppInit`, `tbl_task_init`: `CFE_TBL_TaskInit`, `sb_cmd_enable_sub_reporting`, `sb_cmd_disable_sub_reporting`).
- `initial_state.holds_from: {op, step}`: 처음 상태가 그 단계부터 성립한다. `es_app`(코어 앱 다섯의 기록)과 `es_system_state`(3)에 적었다. 둘 다 단계 3(CORE_READY)이다. `cds` 의 처음 상태는 TBL 의 EarlyInit 에서 생기고, 모든 task 의 코드는 그 뒤에 돈다. 그래서 적지 않았다.
- `post_if[].if_arg`: 조건이 인자의 값일 때의 기계가 읽는 꼴이다. `CFE_ES_WaitForSystemState` 는 코어 앱이면 인자 0 이 3 이상일 때, 다른 앱이면 5 일 때 부른 앱을 RUNNING 으로 올린다. 6 이상이면 STOPPED 이다. 근거 `cfe_es_api.c:545-563`.
- `check_model.py` 와 `resdep model check` 가 이 필드들의 꼴, 이름, 단계 키, `performed_in` 함수의 정의가 인용한 줄에 있는지를 본다.

빌드에서 읽는 것(Pass 4, `contexts.json` 의 `configuration.core_order`).

- v7.0.1(개발 대상): 매개변수 `core_start_function`(기본값 `CFE_ES_CreateObjects`)의 함수에서, 행의 `EarlyInit` 칸을 부르는 간접 호출을 찾는다. 그 호출이 읽는 표를 상수 전역을 따라 찾는다(`GLOBAL_CONFIGDATA` 의 `CoreObjectTable` 칸 → `CFE_CORE_MODULE_OBJTAB`). 표의 초기값을 배열 순서대로 널 행까지 읽는다. 행마다 `Name`, `EarlyInit`, `TaskMain` 을 읽는다(`core_entry_fields`). 이름으로 표를 찾지 않는다.
- 그 함수가 빌드에 없으면 읽지 않고 그렇게 적는다. 함수가 둘이거나, 표가 하나가 아니거나, 상수가 아니거나, 널 행이 없거나, 행이 코어 기록이 아니면 문제로 적고 읽지 않는다.
- 서비스를 표 하나의 행으로 선언하는 cFE(C1): `core_object_table` 의 행 번호 순서다. 함수 호출 행(초기화)은 일로 읽지 않는다.
  - 매개변수 `core_object_table.function_call_types`(C1 은 `[4]`, `CFE_ES_FUNCTION_CALL`)가 있으면, 행의 `FuncPtrUnion` 칸을 부르는 간접 호출을 찾는다. ES 는 `ObjectType` 으로 갈라 그 종류의 행에서만 그 칸을 부른다(C1 `cfe_es_start.c:718`, `831-839`). facts 에는 이 갈림이 없어 근거를 매개변수의 `evidence` 에 적는다.
  - 그런 호출이 꼭 하나면 `core_order.sites` 에 적고, 부르는 함수를 그 종류의 행의 함수로 적는다(`function_call_targets`). facts 는 그 호출의 대상에 칸의 모든 함수(코어 task 의 진입 함수 포함)를 적는다. 칸이 공용체라서다. 매개변수가 없거나 호출이 하나가 아니면 적지 않는다(`function_call_sites` 에 까닭).
- 시작 스크립트의 줄은 전처럼 읽는다.

위치(Pass 4, 사건의 `start_position`).

- 기동 문맥은 일을 하나씩 한다. 일 i 의 시각은 2i+1, 그 뒤의 틈은 2i+2 다. 위치는 구간 `[from, to]` 이다. `to` 가 `null` 이면 끝이 없다. `contexts.json` 의 `start_order.actions` 에 일의 목록이 있다.
- 일 자체의 사건(`es_core_start`, 시작 스크립트 줄, 단계): `[2i+1, 2i+1]`. 플랫폼 기동(4.1 절의 순서를 읽었을 때)이 일 0 이다.
- 일이 띄운 task 는 그 일 안에서 시작한다(시각 2i+1). 틈(2i+2)이 아니다. ES 는 task 를 만든 뒤에야 앱 기록을 끝낸다(`AppRecordSetUsed`, `cfe_es_apps.c:848-869`, `cfe_es_start.c:800-818`). 새 task 는 자기 task 기록만 보고 기다린다(`cfe_es_apps.c:575-582`). 그래서 그 일의 효과는 그 task 의 코드보다 먼저라고 하지 않는다. 앞 일의 효과는 먼저다.
- 코어 앱의 주 task: 진입 함수에서 자기 앱의 `next_after` 상태(RUNNING)를 만드는 첫 호출을 찾는다(모델의 `post`, `post_if` 와 `if_arg`). 그 호출보다 앞의 호출 지점에서 닿는 코드는 `[2c+1, 2c+1]` 이다. 다음 일 전에 끝난다. 뒤의 지점에서 닿는 코드는 `[2c+1, null]` 이다. 양쪽에서 닿으면 합친다.
- 나누는 호출 자신: 그 상태를 만드는 효과만 앞쪽 `[2c+1, 2c+1]` 이다. 나머지 효과는 양쪽 `[2c+1, null]` 이다. `CFE_ES_WaitForSystemState` 는 RUNNING 을 먼저 올리고 그 뒤에 단계를 기다린다(`cfe_es_api.c:528-576`, `584-607`). 기다림은 다음 일 뒤에도 이어질 수 있다. 수는 `split_call_events_on_both_sides`.
- 그래프가 따라가지 않는 간접 호출은 주소가 잡힌 어느 함수든 부를 수 있다. 그래서 주소가 잡힌 함수에서 닿는 코드는, 그런 간접 호출이 가장 일찍 돌 수 있는 때부터 끝 없이 놓는다(아래 "위치를 넓히는 규칙"). 같은 task 의 뒤쪽만이 아니라 모든 task 와 행위자 없는 코드의 간접 호출을 본다.
- 그 호출이 없거나, 조건이나 루프 안에 있거나, 인자가 상수가 아니거나, 앞에서 닿는 코드에 RUNNING 을 만들 수 있는 호출이 있으면 나누지 않는다. task 전체가 `[2c+1, null]` 이고 `split_missed` 에 센다.
  - "앞에서 닿는 코드"는 그래프가 닿는 코드만이 아니다. 그래프가 따라가지 않는 모듈로 가는 직접 호출이 닿는 코드도 본다. 그 코드는 같은 task 에서 돈다.
  - 그 앞쪽 코드가 만든 같은 앱의 자식 task 와 콜백의 코드도 본다(그것들이 만드는 task 도). 대기는 부른 task 의 앱을 RUNNING 으로 올린다(`cfe_es_api.c:463-471`, `533-573`). 그래서 자식 task 의 호출도 다음 행을 띄우게 할 수 있다. 세 빌드 모두 이 규칙으로 놓친 것은 0 이다.
- 앱의 주 task: `[2a+1, null]`(a 는 그 줄의 일). 앱 모듈의 코드인데 어느 task 도 닿지 않은 것도 같다. 모듈이 그 줄에서 적재되기 때문이다.
- 라이브러리 초기화: 그 줄의 일 `[2a+1, 2a+1]`.
- 자식 task 와 콜백: 만든 호출이 있는 곳의 `from` 부터, 끝이 없다. 만든 함수에는 아래 세 규칙을 똑같이 쓴다(수 `created_also_from_code_without_actor`, `created_also_across_modules`, `created_also_by_unfollowed_indirect_calls`).
- 비 API 동작: `performed_in` 함수가 그 행위자의 task 에서 놓인 곳. 없으면 모른다.
- 행위자를 모르는 코드: 모른다(`why_unknown`).

위치를 넓히는 규칙(검증 2 회차에서 찾음: 전에는 각 규칙을 그것을 찾게 한 경우에만 썼다).

- 행위자 없는 코드: 사건의 함수를 어느 task 도 닿지 않는 코드도 직접 호출로 부르면(호출한 쪽을 거슬러 모두 본다), 그 사건은 그 코드의 가장 이른 때부터 끝 없이 돌 수 있다. 앱 모듈의 코드면 그 줄의 일, 플랫폼의 시작 코드면 첫 일(플랫폼 기동), 그 밖이면 기동 차례의 첫 일이다. 모든 사건(API 사건, `performed_in` 의 함수)에 쓴다. 수는 `events_also_reached_from_code_without_actor`.
  - 플랫폼의 시작 코드: 구성이 읽은 PSP 의 시작 함수(`platform_start_order.function` 과 그 `module`)와, 그것을 직접 호출로 부르는 행위자 없는 코드(BSP 의 `main`, `bsp_start.c:237`)다. 직접 호출은 이름으로 부르므로 빌드가 잇는 정의를 부른다. 그래서 같은 이름의 다른 정의(OSAL BSP 의 기본 시작 함수)를 부르는 것으로 facts 가 적은 호출도 센다. 수는 `platform_start_functions`(세 빌드 모두 3). 전에는 모듈 역할이 `platform` 인 모듈만 보았는데, 구성은 그런 역할을 주지 않아 이 하한이 쓰이지 않았다(검증 3 회차).
- 다른 task 가 부르는 코드: 그래프가 따라가지 않는 모듈(`follow_module_roles` 밖)로 가는 직접 호출은 부른 task 에서 피호출 함수를 돌린다. 그래서 사건의 함수에 이르는 직접 호출의 사슬에 그런 호출이 있고 그 호출한 쪽에 task 가 닿으면, 그 사건은 그 task 들의 가장 이른 시작부터 끝 없이 돌 수 있다. 예: 앱이 `CFE_EVS_SendEvent`(모델 API 가 아님)를 부르면 EVS 의 그 구현 코드는 앱의 task 에서 돈다. 수는 `events_also_called_across_modules`.
  - 행위자 없는 코드에는 다른 모듈에서 불리는 코어 API 의 구현도 든다(그 호출은 따라가지 않는다). 예: `EVS_GetCurrentContext` 를 `CFE_EVS_SendTimedEvent` 도 부른다. 그래서 EVS 초기화의 그 사건은 끝이 없어진다. 보수적인 쪽이다.
- 따라가지 않는 간접 호출: 사건의 함수가 주소가 잡힌 함수에서 닿으면, 그런 호출이 가장 일찍 돌 수 있는 때부터 끝 없이 돌 수 있다. 그때는 그런 호출이 있는 함수에 닿는 task 의 시작(자식 task 와 콜백은 만든 task 의 시작)과 행위자 없는 코드의 위 하한 가운데 가장 이른 것이다(`earliest_unfollowed_indirect_call`). 수는 `events_opened_by_unfollowed_indirect_calls`, 목록은 `contexts.json` 의 `start_order.opened_by_unfollowed_indirect_calls`.
  - 빼는 간접 호출: 대상을 빌드에서 읽은 호출. 코어 시작 함수가 행의 `EarlyInit` 칸을 부르는 호출(`configuration.core_order.sites`), 표 하나로 선언하는 cFE 에서 함수 호출 행의 칸을 부르는 호출(같은 `sites`, 위), PSP 가 모듈의 `Init` 칸을 부르는 호출(플랫폼 진입의 `dispatch_site`, `cfe_psp_module.c:94-104`), PSP 의 시작 함수가 cFE 의 주 함수를 부르는 호출(`platform_start_order.main_call`, `cfe_psp_start.c:449`)이다. 읽은 함수만 부른다. 수는 `read_dispatch_sites`.
  - 빼는 진입 함수: 주소가 잡힌 곳이 모두 도구가 그 뿌리의 시작으로 읽은 곳인 뿌리의 진입 함수. 그곳은 task 를 띄우거나 콜백을 등록하는 API 의 함수 인자(모델 `fn_args`), 그 코어 서비스의 행(`TaskMain`), 플랫폼 모듈의 API 구조체(`Init`)다. 그런 주소로 부르는 것은 그 뿌리의 시작뿐이다(`cfe_es_apps.c:588-601`, `613-639`: `CFE_ES_TaskEntryPoint` 가 task 기록에 둔 진입 함수를 부른다. `cfe_psp_module.c:94-104`). 그 시작은 이미 놓였다(일, 또는 만든 호출부터 끝 없이). 주소가 다른 전역의 초기값이나 다른 호출의 인자에도 있으면 빼지 않는다. 수는 `address_taken_entries_excluded`(뿌리의 종류별).
  - 간접 호출의 풀린 대상(`target`)에 진입 함수의 이름이 있으면, 그 호출이 시작 자리일 때만 다른 곳에서 잡힌 주소를 읽은 것으로 본다. 시작 자리는 둘이다.
    - 위의 빼는 간접 호출. 그 호출은 읽은 함수만 부른다. 대상에 든 다른 이름은 부르지 않는다. C1 의 `cfe_es_start.c:839` 가 그렇다. 대상에 코어 task 다섯의 진입 함수가 들지만 그 호출은 함수 호출 행의 함수만 부른다(수 `address_taken_entries_excluded_named_but_not_called`).
    - 매개변수 `task_entry_functions` 의 함수(`CFE_ES_TaskEntryPoint`, `OS_TaskEntryPoint`) 안의 간접 호출. 그 호출은 그 task 를 만들 때 준 진입 함수를 task 기록에서 꺼내 부른다(`cfe_es_apps.c:573-601`, `613-641`, `osapi-task.c:78-90`, `124-134`). 개발 대상의 `cfe_es_apps.c:639` 가 `CFE_ES_BackgroundTask` 를 읽는 것이 그렇다. 그런 읽기가 있는 뺀 진입 함수의 수는 `address_taken_entries_excluded_with_target_reads`, 그 함수들의 간접 호출 수는 `start_sites_in_task_entry_functions` 다.
    - 그 밖의 호출의 풀린 대상에 진입 함수가 있으면 그 호출은 다른 코드가 그 함수를 부르는 것이다. 그 진입 함수는 빼지 않는다(수 `entries_named_by_other_indirect_calls`, 세 빌드 모두 0). 전에는 풀린 대상을 어디서나 읽기로 보았다. C1 의 결과는 `cfe_es_start.c:839` 의 갈림에 기대고 있었으나 도구가 그것을 보지 않았다(검증 3 회차).
  - 코드가 함수 주소를 호출 인자 아닌 곳에 저장하는 것은 facts 에 없다(가정).
  - 남은 빈 곳(1단계 검증 셋째 회차. 시험 예제에서만 드러나고 세 빌드의 값은 바뀌지 않는다): 자식 task 를 만드는 둘째 호출을 보지 않음, RUNNING 을 만드는 호출 앞의 따라가지 않는 간접 호출을 보지 않음, 주소가 잡힌 코드가 따라가지 않는 모듈로 부른 함수를 첫 단계(3)부터로 봄, 따라가지 않는 다른 모듈에서 오는 직접 호출을 위치에 넣지 않음. 이 빈 곳에서는 `always_after` 가 너무 이르게 나올 수 있다(`records/start-order-20261207/README.md`).
  - 앱 모듈의 코드는 그 모듈이 그 줄에서 적재된 뒤에만 불릴 수 있다. 그래서 그 줄의 일보다 이르지 않다.
  - `follow_resolved_indirect_calls` 가 참일 때(대조 실행 `variant_indirect`)도, 풀린 대상에 함수 이름(과 널) 말고 다른 것이 있거나 그래프가 들어가지 않는 모듈의 함수가 있으면 그 호출은 따라가지 않는 호출이다. 그래프가 그 대상을 버리기 때문이다(검증 3 회차. 전에는 대상이 풀리기만 하면 따라간다고 보았다).
  - 가장 이른 때는 그것을 쓰는 사건이 없어도 `run.json` 에 센다.

검사(Pass 5, `checks.consumer_may_run_before_provider`, `checks.start_order`).

| 값 | 뜻 |
|---|---|
| `always_after` | 제공 쪽의 `to` < 사용 쪽의 `from`. 기동 순서가 제공을 먼저 끝낸다 |
| `always_before` | 사용 쪽의 `to` < 제공 쪽의 `from`. 그 호출 때는 매번 전제가 서지 않았다 |
| `may_run_before` | 둘 다 아니다 |
| `unknown` | 한쪽의 위치를 모른다 |

- 등급: `always_after` 는 `not_required_because` 에 `ordered_by_start_up` 을 더하고 필수 후보에서 뺀다. `provider_starts_consumer` 와 같은 뜻이고 그것을 넓힌 것이다. 옛 두 필드(`provider_starts_consumer`, `provider_runs_before_consumer`)는 그대로 둔다. 나머지 값은 등급을 바꾸지 않는다.
- 처음 상태: 그 형에 `holds_from` 이 있고 사용 쪽이 그 단계 전에 끝나면(`before`) `initial_state_satisfies` 는 거짓이다. 뒤(`after`)면 전과 같다. 양쪽에 걸치거나(`partly`) 모르면 전 값을 그대로 둔다. `checks.initial_state_from` 에 적는다. 제공자가 없는 사용 쪽(`unprovided.jsonl`)도 같은 규칙이다.
- 수는 `infer_run.json` 의 `counts.start_order`, Pass 4 의 수는 `run.json` 의 `start_order.counts` 다.
- 계획(`docs/model_extension_plan.md` 단계 1)과 다른 점: 계획은 `always_before` 를 두지 않았고, R2 에서 ES, EVS 의 `CreatePipe` 가 `may_run_before` 라고 보았다. 소스에서 ES 와 EVS 의 초기화는 SB 의 초기화보다 앞 행에서 끝나므로 도구는 그 초기화 쪽을 `always_before` 로 적는다. 반복 쪽은 `may_run_before` 다.

가정(`contexts.json` 의 `start_order.assumed`).

1. 진입 함수 안에서, RUNNING 을 만드는 호출보다 소스에서 뒤에 있는 호출은 뒤에 돈다. 앞에 있는 것은 앞에 돈다. 그 호출에 조건과 루프가 없을 때만이다. facts 에 제어 흐름 순서가 없다. 4.1 절 가정 2 와 같다.
2. 코어 앱이 RUNNING 이 되지 않으면 ES 가 시스템을 멈춘다. 계속 도는 실행에서는 순서가 선다.
3. 앞 호출 지점에서 닿는 코드는 앞, 뒤에서 닿는 코드는 뒤에 놓는다. 둘 다면 양쪽이다.
4. 일이 띄운 task 는 그 일 안에서 시작한다. 그 일의 효과와 그 task 의 코드 사이에는 순서를 두지 않는다.
5. 나누는 호출에서 상태를 만드는 효과만 다음 일 전이다. 같은 호출의 다른 효과(뒤따르는 기다림)는 양쪽이다.
6. 그래프는 간접 호출을 따라가지 않는다(`follow_resolved_indirect_calls`). 주소가 잡힌 함수에서 닿는 코드는 가장 이른 따라가지 않는 간접 호출부터 끝 없이 돌 수 있다. 시작을 읽은 뿌리의 진입 함수는 뺀다. 앱 모듈의 코드는 모듈이 적재된 뒤에 돈다.
7. 행위자 없는 코드(기동 문맥 자신의 코드, 플랫폼의 시작 코드, 닿지 않은 코드)가 직접 호출로 닿는 코드는 그 코드의 가장 이른 때부터 끝 없이 돌 수 있다.
8. 그래프가 따라가지 않는 모듈로 가는 직접 호출은 피호출 함수를 부른 task 에서 돌린다. 그 코드는 부른 task 들의 가장 이른 시작부터 끝 없이 돌 수 있다.

시간 제한이 있는 대기(매개변수 `waits_counted_for_start_order`).

- 코어 앱은 RUNNING 을 만든 뒤 CORE_READY 를 기다린다. 제한은 30 초이고 결과를 보지 않는다. 앱의 OPERATIONAL 대기도 시간이 지나면 끝나고, ES 는 1 초 뒤 그냥 넘어간다(`cfe_es_start.c:210-228`).
- 기본값 `none`: 대기를 순서로 보지 않는다. 대기 뒤의 코드는 그 task 가 시작한 뒤라는 것만 안다.
- `core`: 코어 앱의 대기 뒤 코드를 그 단계(3) 뒤에 놓는다. `all`: 앱의 진입 함수에 있는 대기도 같이 센다. 둘 다 "대기는 상태에 닿아서 끝난다"는 가정이다. PI 의 결정을 기다린다.
- `core` 도 순서의 사실이 아니라 시간의 가정이다. 코어 task 의 CORE_READY 대기(`es_task.c:134`, `evs_task.c:229`, `sb_task.c:93`, `tbl_task.c:74`, `time_task.c:88`)와 ES 가 다음 행을 기다리는 대기(`cfe_es_start.c:835`)는 같은 30 초를 쓰지만 시작하는 때가 다르다. 앞 행의 task 의 대기는 뒤 행이 아직 초기화 중일 때 끝날 수 있다. C1 에서는 ES 의 대기가 `* 1000` 이라 그 차이가 더 크다(`targets/c1-bpxfer-pre-1df262a-tx/model_applicability.md`).

하지 않은 것.

- EarlyInit 과 `CFE_ES_Main` 자신의 코드에는 행위자가 없다. 간접 호출로만 닿기 때문이다(4 절). 일의 목록에는 있으나(개발 대상 7 행) 그 코드의 사건은 관계를 만들지 않는다. 행위자를 붙이는 것은 문맥 규칙(4.1 절)의 변경이라 이 단계에 넣지 않았다.
- 대기 호출이 막는다(`blocks`)는 것은 등급에 쓰지 않는다.
- `ordered_by_start_up` 은 상태가 그 사이에 없어질 수 있는가(`state_can_be_removed`)를 보지 않는다. 다른 순서 까닭(`provider_starts_consumer` 등)과 같다. 그 값은 같은 행의 `checks.state_can_be_removed` 에 있다.
- `runs_in` 이 서비스 task 가 아닌 비 API 동작(`sb_cleanup_app`, `tbl_cleanup_app`)에는 `performed_in` 을 적지 않았다. 세 빌드 모두 사건이 0 이다.
- ES 의 단계 5 가 모든 앱의 RUNNING 을 전제한다는 앞 고리(E05 의 앞 절반)는 없다. 단계 5 는 제공 쪽으로만 나온다. 3.14 절(단계 2)에서 더했다.

개발 대상과 C1 의 두 빌드에서 쓰인 횟수(개발 대상 / C1 pre / C1 post).

| 규칙 | 수 |
|---|---|
| 읽은 코어 행(EarlyInit 있는 행, TaskMain 있는 행) | 10(7, 5) / 5(읽지 않음, 5) / 5(읽지 않음, 5) |
| 시작 스크립트의 줄 | 17 / 7 / 7 |
| 단계 사건 | 3 / 3 / 3 |
| RUNNING 호출로 나눈 코어 task(놓친 것) | 5(0) / 5(0) / 5(0) |
| 위치가 있는 사건(모르는 사건) | 1576(133) / 601(116) / 601(116) |
| task 가 닿지 않은 앱 코드의 규칙 | 19 / 10 / 10 |
| `performed_in` 으로 놓은 사건 | 4 / 4 / 4 |
| 관계의 값 `always_after` / `always_before` / `may_run_before` / `unknown` | 583 / 16 / 236 / 0, 175 / 8 / 90 / 0, 175 / 8 / 90 / 0 |
| `ordered_by_start_up` (그것만이 까닭인 관계) | 583(0) / 175(0) / 175(0) |
| `holds_from` 으로 `initial_state_satisfies` 가 거짓이 된 관계 | 3 / 3 / 3 |
| 나누는 호출에서 양쪽에 놓인 사건(기다림) | 5 / 5 / 5 |
| 행위자 없는 코드도 닿아 넓힌 사건(`events_also_reached_from_code_without_actor`) | 52 / 77 / 77 |
| 따라가지 않는 간접 호출이 닿을 수 있어 넓힌 사건(`events_opened_by_unfollowed_indirect_calls`) | 33 / 50 / 50 |
| 다른 task 가 따라가지 않는 직접 호출로도 불러 넓힌 사건(`events_also_called_across_modules`) | 21 / 18 / 18 |
| 플랫폼의 시작 코드(`platform_start_functions`) | 3 / 3 / 3 |
| 가장 이른 따라가지 않는 간접 호출의 때 | 1 / 1 / 1 |
| 빌드에서 대상을 읽어 뺀 간접 호출 | 3 / 3 / 3 |
| 시작을 읽어 뺀 진입 함수(main, startup, child, callback. 시작 자리의 풀린 대상에 든 것) | 5, 8, 12, 19(1) / 5, 5, 6, 3(6) / 5, 5, 6, 3(6) |
| 그중 읽은 호출의 대상에 이름만 있고 불리지 않는 것(`..._named_but_not_called`) | 0 / 5 / 5 |
| `task_entry_functions` 안의 간접 호출 | 2 / 2 / 2 |
| 다른 간접 호출의 풀린 대상에 있어 빼지 않은 진입 함수 | 0 / 0 / 0 |
| 행위자 없는 코드도 만드는 자식 task 의 사건 | 2 / 2 / 2 |
| 따라가지 않는 간접 호출로도 만들어지는 자식 task 의 사건 | 2 / 2 / 2 |
| 다른 task 의 따라가지 않는 직접 호출로도 만들어지는 자식 task 의 사건 | 0 / 0 / 0 |
| 행위자 없는 사용 쪽인데 제공 쪽이 있는 것(`consumers_without_actor_provided`) | 33 / 23 / 23 |
| 시간 제한 대기를 센 것(기본값 `none`) | 0 / 0 / 0 |

- `ordered_by_start_up` 만으로 등급이 바뀐 관계는 세 빌드 모두 없다. 다른 까닭(`unmet_pre_tolerated` 등)이 이미 있었다.
- `holds_from` 의 3 은 코어 앱이 초기화에서 자기 ID 를 묻는 관계다(제공 쪽 `es_core_start`, `provider_starts_consumer` 로 이미 필수 후보가 아님). 그 값은 `may_run_before` 다. 일이 띄운 task 는 그 일 안에서 시작하기 때문이다. 넷째였던 `evs#16`(C1 `evs#14`, `EVS_GetCurrentContext`)은 `CFE_EVS_SendTimedEvent` 도 부르므로 이제 끝이 없고(`partly`), `initial_state_satisfies` 는 참 그대로다.
- 넓히는 두 규칙(검증 2 회차)으로 값(`always_after` 등)이 바뀐 관계는 세 빌드 모두 없다. 바뀐 것은 사건 위치(개발 대상 53, C1 78)와 `initial_state_from` 의 값 넷(개발 대상: 위 `evs#16` 이 `before`→`partly`, `startup:9/10/13` → `fs#1@DS/FM/MM` 이 `after`→`partly`. `CFE_FS_WriteHeader` 를 TBL 의 닿지 않은 `CFE_TBL_WriteHeaders` 도 부른다)이다. C1 은 `evs#14` 하나다.
- 단계 3 → 코어 앱 대기 4 관계(개발 대상 `evs#6`, `sb#4`, `tbl#16`, `time#10`, 같은 앱 `es#43`)는 `may_run_before` 다. 대기가 단계 3 뒤까지 이어질 수 있기 때문이다. 사용 쪽이 양쪽(`partly`)이라 `initial_state_satisfies` 는 처음 상태의 값(참) 그대로다.
- 행위자 없는 코드도 만드는 자식 task 는 `CFE_ES:child:CFE_ES_TaskEntryPoint` 하나다(`es#65`, `es#66`). `CFE_ES_StartAppTask` 를 `CFE_ES_CreateObjects` 도 부른다. 관계는 바뀌지 않았다(제공 쪽에 행위자가 없다).
- 실제 코드로 확인되지 않은 것(`fixture` 로만 시험함): 라이브러리 초기화 코드의 위치(세 빌드 모두 그 코드에 모델 API 사건이 없다. C1 의 라이브러리는 초기화 함수가 없다), 표가 상수가 아님, 매개변수 `None`, RUNNING 호출에 조건이 있음(놓침), 알 수 없는 대기 매개변수 값, 자식 task 안의 따라가지 않는 간접 호출(가장 이른 때는 세 빌드 모두 플랫폼의 시작 코드가 주는 첫 일, 1), 나누는 호출 앞에서 만든 자식 task·콜백이나 따라가지 않는 직접 호출로 닿는 코드가 RUNNING 을 만들 수 있어 놓침(세 빌드 모두 0), 다른 task 의 따라가지 않는 직접 호출로 만들어지는 자식 task(0), 다른 간접 호출의 풀린 대상에 있어 빼지 않은 진입 함수(0). EarlyInit 의 일(개발 대상 7)은 목록에 들어가나 그 자리에 놓인 사건은 0 이다.
- 검증 3 회차에서 고친 규칙(플랫폼의 시작 코드, 다른 task 의 따라가지 않는 직접 호출, 풀린 대상의 시작 자리, C1 의 함수 호출 행)으로 값이나 등급이 바뀐 관계는 세 빌드 모두 없다. 바뀐 것은 사건 위치다(개발 대상 39, C1 45 씩).
  - 플랫폼의 시작 코드: 끝이 없던 사건 25(C1 34)의 `from` 이 3 에서 1 이 된다(`es#23`, `es#36`, `es#65/66`, `evs#28/29`, `fs#1/3/4/5/6@*`, `sb#31-34`, `time#32`). 가장 이른 따라가지 않는 간접 호출도 3 에서 1 이 된다.
  - 다른 task 의 직접 호출: 21 사건(C1 18)에 그 부분이 더해진다. 모두 이미 끝이 없던 코어 API 구현의 코드다(`EVS_GetCurrentContext`, `EVS_GenerateEventTelemetry`, `EVS_AddLog`, `CFE_ES_PerfLogAdd`, `*_LockSharedData` 등. 앱이 `CFE_EVS_SendEvent` 따위를 직접 부른다). 7 개는 위의 25 개와 겹친다.
  - C1 에서 `function_call_types` 를 빼고 돌리면(대조) `cfe_es_start.c:839` 의 대상에 이름이 있는 코어 task 다섯이 빠지지 않는다. C1 pre 에서 관계 173 개가 `always_after` → `may_run_before`, 8 개가 `always_before` → `may_run_before` 가 된다. 등급은 바뀌지 않는다. 그래서 이 결과는 매개변수가 적은 갈림(`cfe_es_start.c:718`, `831-839`)에 기댄다.
  - `variant_indirect`(`follow_resolved_indirect_calls: true`)에서는 이제 따라가지 않는 간접 호출이 보인다(가장 이른 때 1, 넓힌 사건 개발 대상 59, C1 127). 관계 6 개(TBL 의 `CFE_TBL_SendNotificationMsg` 와 하우스키핑 명령 처리기. 처리기는 명령 표에 주소가 있다)가 `always_after` → `may_run_before` 다(세 빌드 모두).
- `core` 로 바꾸면 개발 대상에서 관계 17 개의 값이 바뀐다(12 개가 `always_after`, 5 개가 `always_before`). C1 의 두 빌드에서는 11 개다(4, 7). 등급은 바뀌지 않는다. 이것은 위의 시간 가정 위에서의 수다(검증 2 회차 전에는 22 개, 16 개였다. 넓히는 두 규칙으로 끝이 없어진 사용 쪽은 대기를 세어도 순서가 서지 않는다).

대조 실험(`targets/cfs-v7.0.1-native_std-cpu1/variants.yaml` 의 `V_CORE_ORDER`)은 빌드가 만든 `cfe_static_module_list.c` 에서 CFE_EVS 와 CFE_SB 의 행을 바꾼다. 소스로 본 기대: SB 의 task 가 EVS 의 task 보다 먼저 서고, ES 의 task 는 여전히 SB 보다 먼저다.

- 개발 대상과 견주면 값이 바뀐 관계는 12 개이고 모두 사용 쪽이 CFE_EVS 인 `sb_service` 관계다. EVS 초기화의 `app_id_set`·`evs_registered` 6 개가 `always_before` → `always_after`, EVS 의 반복 쪽 코드 4 개(`evs#7+also1`, `evs#13+also0`)가 `may_run_before` → `always_after`, EVS 초기화의 구독과 `sub_reporting` 2 개가 `always_before` → `may_run_before` 다. 새 `always_after` 10 개에 `ordered_by_start_up` 이 붙는다.
- 검증 2 회차 전에는 16 개였다. `EVS_GenerateEventTelemetry`(`evs#19+also0`, `evs#21+also0`, 상태 둘씩 4 개)는 EVS 의 API 구현(다른 모듈에서 불리는 코드, 행위자 없음)도 부르므로 이제 끝이 없어 `may_run_before` 그대로다.
- ES 초기화의 관계는 `always_before` 그대로다. 사건(시작 위치의 수만 다름), 관계의 집합, 키, 등급, `same_actor.jsonl` 의 값, `unprovided.jsonl` 은 같다. `resdep crossbuild` 로도 관계 12 개만 다르다.

`unresolved.json` 의 `non_api_ops_skipped` 는 13 에서 12 가 되었다(`es_main_start` 가 사건이 됨).

### 3.14 대신 보내는 메시지, 명령 코드, 단계 5 의 전제 (모델 확장 단계 2)

세 가지를 더했다. 단계 5 의 전제(사례 E05 의 앞 고리), API 가 호출 안에서 보내는 메시지, 메시지 키의 명령 코드다. 모델에는 규칙과 근거만 적는다. 메시지 ID 의 값, 앱의 이름, 명령을 보내는 앱은 적지 않는다. 도구가 빌드에서 읽는다.

#### 단계 5 의 전제

- 모델(`es.yaml`): `es_main_start` 의 단계 5 에 `pre` 를 적었다. 자원 `es_app`, op `use`, 상태 `running`, 키 `{created_before_step: true}`.
- 근거: ES 는 단계 5 전에 쓰이는 앱 기록이 모두 RUNNING 이상이 될 때까지 기다린다(`cfe_es_start.c:218-234`, `869-913`). 코어 앱도 센다. 시간이 지나면 시스템 기록만 남기고 OPERATIONAL 로 간다. 그래서 `on_unmet_pre.running.tolerated: true` 다.
- 키 `{created_before_step: true}`: 차례(`sequence`)에서 그 단계 앞의 일이 만드는 그 자원 모두다. 도구가 빌드의 코어 객체 표와 시작 스크립트에서 읽는다. 일의 동작 가운데 그 자원에 `post` 가 있는 효과의 키 꼴(`Name` 칸, 시작 스크립트의 칸)을 쓴다. 라이브러리 줄(`es_startup_lib_entry`)은 `es_lib` 를 만들므로 들지 않는다. 모듈이 빌드에 없는 줄은 빼고 센다(`entries_left_out`).
- 사건: 기록마다 하나(`step:5:es_main_start+pre:<이름>`). 행위자는 CFE_ES, task 는 기동 문맥, 위치는 단계 5 와 같다. 수는 `run.json` 의 `start_order.step_pre`.
- 관계: 앱의 RUNNING 을 만드는 호출(`CFE_ES_RunLoop`, `CFE_ES_WaitForStartupSync` 와 `CFE_ES_WaitForSystemState` 의 `+also0`) → 이 사건. 이것이 앞 고리다. 뒤 고리(`step:5:es_main_start` → 앱의 대기)는 3.13 절에서 나온다. 같은 단계의 두 사건이라 사슬은 이름(`step:5:es_main_start`)으로 이어진다. 관계 행으로 잇지는 않는다.
- 검사: `check_model.py`, `resdep model check` 가 `pre` 의 자원과 상태, op, 키, 상태마다 `tolerated` 와 근거, 그리고 단계 앞에 그 자원을 만드는 동작이 있는지 본다.
- 단계 4(LATE_INIT 대기, `cfe_es_start.c:203-213`)는 넣지 않았다. 모델의 `es_app` 에 LATE_INIT 상태가 없다.

#### API 가 호출 안에서 보내는 메시지

넣을 것의 기준은 소스에서 정했다. cFE 의 fsw 소스에서 `CFE_SB_TransmitMsg` 를 부르는 곳은 23 곳이다(`CFE_SB_TransmitBuffer` 는 0). `cfe_sb_api.c` 의 함수 정의 둘(`:1554`, `:1587`)과 주석 하나(`:1618`)는 세지 않았다. 앱이 부르는 공개 API 의 코드가 그 함수에 닿는가로 갈랐다.

| 보내는 함수 | 닿는 API | 처리 |
|---|---|---|
| `CFE_SB_SendSubscriptionReport`(`cfe_sb_task.c:652-681`, 구독 보고) | `CFE_SB_Subscribe`, `CFE_SB_SubscribeEx`(`cfe_sb_api.c:1192-1195`) | 모델에 넣음. 조건: 범위 global, 보고가 켜짐(`sub_reporting`) |
| 같은 함수 | `CFE_SB_SubscribeLocal` | 닿지만 보내지 않음(범위 local, `cfe_sb_api.c:911-914`). `transmits_not_made` |
| 같은 함수 | `CFE_SB_Unsubscribe`, `UnsubscribeLocal`, `UnsubscribeWithAppId` | 닿지 않음. 보고를 보내지 않는다. 그 함수를 부르는 곳은 `CFE_SB_SubscribeFull` 안의 한 곳뿐이다(`cfe_sb_api.c:1194`). 구독 해제는 `CFE_SB_UnsubscribeFull`(`:1269`)로 간다 |
| `EVS_GenerateEventTelemetry`(`cfe_evs_utils.c:437-514`, 이벤트 메시지) | `CFE_EVS_SendEvent` 등 셋과 이벤트를 보내는 모든 서비스 API | 넣지 않음(아래). `evs.yaml` 의 `transmits_not_modelled` |
| `CFE_TIME_ToneSendMET`, `ToneSendGPS`, `ToneSendTime`(`cfe_time_tone.c`) | `CFE_TIME_ExternalMET`, `ExternalGPS`, `ExternalTime` | 외부 시각원을 고른 구성에서만 컴파일된다. 세 빌드에 없다. `time.yaml` 의 `transmits_not_modelled` |
| 나머지(HK, 통계, 이전 구독, TIME 의 톤과 1 Hz, TBL 의 알림) | 없음 | 서비스 task 의 명령·주기 처리에서만 보낸다 |

- TBL 의 알림 메시지(`CFE_TBL_SendNotificationMsg`, `cfe_tbl_internal.c:748-775`)는 TBL task 가 validate, activate, dump 명령을 처리할 때 보낸다. validate 는 `cfe_tbl_task_cmds.c:595`(`CFE_TBL_ValidateCmd`, `:553` 부터), activate 는 `:643`(`CFE_TBL_ActivateCmd`, `:618` 부터), dump 는 `cfe_tbl_dump.c:313` 이다. dump 의 그 함수는 `cfe_tbl_task_cmds.c:529` 에서만 불린다. load 는 보내지 않는다. API 호출 안이 아니다. ID 와 코드는 앱(SC, SBN)이 `CFE_TBL_NotifyByMessage` 로 고른 값이다. 이 단계에 넣지 않았다.
- TIME 의 두 API 는 호출 안에서 보내지 않고 TIME task 를 깨운다. `CFE_TIME_ExternalTone`(`cfe_time_api.c:600-606`)은 톤 세마포어를 주고(`cfe_time_tone.c:1033`) 톤 task 가 보낸다(`:1091`, 가짜 톤이면 `:1099` 도). `CFE_TIME_Local1HzISR`(`cfe_time_tone.c:1238-1246`)은 1 Hz 세마포어를 주고(`:1245`) 1 Hz task 가 보낸다(`:1290`). 호출 안의 송신이 아니라서 덮음 기록에 들지 않는다. 세 빌드의 앱은 이 둘을 부르지 않는다. 단계 3(TIME)으로 미룬다. `time.yaml` 끝의 주석에도 적었다.
- 모델 필드.
  - `side_effects[].sent_in: {function, evidence}`: 그 메시지를 실제로 보내는 서비스 함수. `requires: {resource, key, states}`: 그 송신이 서는 서비스 상태.
  - `transmits_not_made[]`(API): 코드가 닿지만 이 API 로는 보내지 않는 함수. `transmits_not_modelled.<함수>`(파일): 보내지만 일부러 넣지 않은 함수와 까닭.
- 사건(Pass 4, `transmits.py`, `resolve.py`): 모델 API 호출마다, 그 API 의 `sent_in` 송신마다 send 사건 하나(`<호출 id>+tx<i>`). 행위자, task, 위치, 조건은 그 호출의 것이다. 결과(`result`)는 적지 않는다. 호출의 결과가 송신의 결과가 아니기 때문이다.
  - 메시지 ID: `sent_in` 함수 안 송신 호출의 키다. 그 함수가 `CFE_MSG_Init` 에 준 상수다. 모델에 값을 적지 않는다.
  - API 의 코드가 직접 호출로 `sent_in` 함수에 닿지 않거나 그 함수에 송신 호출이 없으면 사건을 내지 않고 `side_effect_transmits.problems` 에 적는다.
  - 효과: 송신 API 의 효과(전제 `subscribed`, 결과 `published`)다. `requires` 가 있으면 `published` 는 조건부(`post_if`, 조건은 `when`)다. 보고가 켜졌다는 전제는 이미 구독 API 의 `also` 효과(`sb_service`/`sub_reporting`)에 있다.
  - 범위(`scoped_by`): 구독 호출이 이름한 파이프는 이 사건을 좁히지 않는다. 보고는 파이프를 이름하지 않는다.
  - 두 행위자의 대신 보낸 메시지끼리의 association 은 적지 않고 센다(`infer_run.json` 의 `side_effect_associations_dropped`). 메시지 ID 가 서비스의 것이라 그런 쌍은 그 API 를 부른 모든 쌍이다. 하나뿐인 자원의 association 을 적지 않는 것과 같은 까닭이고, 같은 매개변수 `singleton_associations` 를 따른다.
  - 켜질 수 없는 상태에 달린 송신(Pass 5, `infer.py` 의 `drop_never_enabled_transmits`). `requires` 의 상태가 송신 앞에서 한 번도 서지 않으면 그 송신은 일어나지 않는다. 조건은 둘이다. 모델의 처음 상태가 그 상태를 주지 않는다. 그 상태를 주는 사건이 모두 송신 호출이 끝난 뒤에 시작한다(3.13 절의 `always_before`, 송신이 사용 쪽). 같은 task 의 제공 사건도 송신 뒤로 본다. 송신이 그 task 의 기동을 끝내는 호출 앞의 부분에만 있고, 제공 사건이 그 호출부터의 부분에만 있을 때다(`order.task_order`). 두 구간은 같은 시각에 시작하지만 한 task 는 소스 순서대로 돈다(3.13 절 가정 1). 이 규칙은 송신의 행위자가 코어 앱일 때만 쓴다. 코어 앱은 다시 시작하거나 다시 올리거나 지우지 못한다(`cfe_es_apps.c:81-86`). 그래서 앞 부분이 한 번만 돈다. 앱은 다시 시작하면 앞 부분이 다시 돌 수 있다. 그런 송신 사건은 관계도 제공 없는 행도 만들지 않는다. `infer_run.json` 의 `side_transmits_never_enabled` 에 사건, 상태, 제공 사건, 가른 규칙(`ordered_by`: `start_up_order`, `task_order`), 위치를 적는다. `task_order` 로 가른 수는 `side_transmits_never_enabled_by_task_order` 다. 사건은 `events.jsonl` 에 그대로 남는다. 제공 사건의 키를 모르거나 위치를 모르면 송신을 남긴다. 제공 사건이 하나도 없어도 남기고 센다(`side_transmits_requires_without_provider`). 모델이 이 빌드에서 상태를 세우는 길을 다 적지 않았을 수 있기 때문이다.
  - 근거: 보고는 `CFE_SB_EarlyInit` 에서 꺼진다(`cfe_sb_init.c:59-60`). 켜는 것은 SB task 의 명령 처리뿐이다(`cfe_sb_task.c:294-298`, 명령 루프 `:102-110`). ES 와 EVS 는 SB task 가 서기 전에 초기화에서 구독한다(`cfe_es_task.c:377`, `387`, `cfe_evs_task.c:297`, `304`. 코어 앱은 하나씩 RUNNING 이 된 뒤 다음이 뜬다, `cfe_es_start.c:835`). SB 자신은 명령 루프 앞의 `CFE_SB_AppInit` 에서 구독한다(`cfe_sb_task.c:190-206`).
  - 걸린 것: 개발 대상 7. 기동 순서로 4(ES 의 `es#50+tx0`, `es#51+tx0`, EVS 의 `evs#11+tx0`, `evs#12+tx0`), task 안의 순서로 3(SB 의 `sb#11+tx0`–`sb#13+tx0`). C1 의 빌드마다 5. 기동 순서로 2(EVS 의 `evs#9+tx0`, `evs#10+tx0`. C1 의 코어 표는 EVS 가 SB 앞이고 ES 는 뒤다), task 안의 순서로 3(SB 의 `sb#11+tx0`–`sb#13+tx0`). 1단계 출력의 `model:sb_cmd_enable_sub_reporting` → `es#50+also2` 등이 `always_before` 인 것과 같은 사건들이다.
  - 걸리지 않는 코어의 보고(열린 한계). 개발 대상의 TBL 2, TIME 3 사건(`tbl#20+tx0`, `tbl#21+tx0`, `time#18+tx0`, `time#22+tx0`, `time#23+tx0`), C1 의 ES 2, TBL 2, TIME 3 사건(`es#48+tx0`, `es#49+tx0`, `tbl#19+tx0`, `tbl#20+tx0`, `time#16+tx0`, `time#20+tx0`, `time#21+tx0`)이다. 실제로는 이것들도 보낼 수 없다. 보고를 켜는 명령은 앱(개발 대상은 `sbn#55`)이나 지상(CI_LAB 의 수신 송신)에서 오고 앱은 단계 3 뒤에 뜬다. 이 구독들은 SB 의 명령 루프가 선 뒤, 앱이 뜨기 전에 끝난다.
    - 도구가 가르지 못하는 까닭: 명령이 일으키는 동작의 위치를 그 명령을 보낼 수 있는 송신의 위치로 늦추지 않는다. 늦추어도 TBL 의 알림 송신(`tbl#12`, 키와 위치를 모름)이 어떤 ID 와 코드도 보낼 수 있어 막힌다. 그래서 세 빌드에서 그 규칙은 한 번도 가르지 못한다. 넣지 않았다.
    - 개발 대상에서 이 5 사건의 관계 30 행이 남는다(resource_dependency `always_after` 10, `always_before` 10, association 10). 대신 보낸 보고의 `always_after`, `always_before` 행은 모두 이것이다. `always_after` 행의 `ordered_by_start_up` 은 순서만 본 것이다. 그때 보고가 켜져 있다는 뜻이 아니다.
  - C1 에서 남은 보고는 앱의 것도 실제로 보낼 수 있다. C1 에 보고를 켜는 앱의 송신은 없다. 그러나 CI_LAB 이 지상에서 받은 메시지를 그대로 보낸다(`ci_lab#9`, `ci_lab_app.c:348`, 키를 모름). 그래서 보고는 켜질 수 있다. C1 에 2062 의 구독자가 없어 남은 보고 19 개(앱의 12, 코어의 7)는 제공 없는 행(`subscribed`)이 된다. 보통 송신과 같은 규칙이다.
- 덮음 기록(`run.json` 의 `side_effect_transmits.coverage`): 모델을 빌드와 기계로 견준다.
  - 서비스 모듈(역할 core, core library) 밖에서 직접 부르는 서비스 함수마다, 그 코드가 닿는 송신 함수를 가른다. `modelled`(`sent_in`), `not_made`, `not_modelled`, 어디에도 없으면 `not_accounted`(모델의 빈 곳).
  - 송신 함수는 메시지를 보내는 모델 API(모델의 `messages` 가 이름한 API 의 자원 유형에 op send)를 부르는 함수다. OSAL 의 세마포어 주기와 큐 넣기는 메시지가 아니다.
  - 닿음: 직접 호출, 대상이 함수 이름뿐인 간접 호출, 직접 호출에 넘긴 함수 인자(콜백. 새 task 나 타이머에서 도는 API 의 인자는 뺀다)를 따른다. 송신 API 의 코드에는 들어가지 않는다. 대상에 매개변수가 섞인 간접 호출은 그 이름들을 따르지 않는다. 그 값은 부르는 곳의 함수 인자로 이미 따랐다.
  - 대상에 메모리에서 읽은 포인터가 있는 간접 호출은 목록으로 낸다(`unresolved_indirect_calls_in_reach`, 종류 `other`). 손으로 보았다. 개발 대상과 C1 에서 둘뿐이다. ES 메모리 풀의 `Retrieve`, `Commit` 칸(`cfe_es_generic_pool.c:277-278` 이 `CFE_ES_GenPoolInitialize` 의 인자를 담는다. 인자는 `CFE_ES_MemPoolDirectRetrieve`, `CFE_ES_MemPoolDirectCommit`, `CFE_ES_CDS_PoolRetrieve`, `CFE_ES_CDS_PoolCommit` 이다)과 TBL 의 검증 함수(앱이 `CFE_TBL_Register` 에 준 앱의 함수, `cfe_tbl_api.c:663`)다. 앞의 넷은 송신 함수에 닿지 않는다(`address_taken_functions_reaching_transmits` 에 없다). 뒤의 것은 앱의 코드이고 그 송신은 앱 모듈의 사건이다.
  - 아무 API 도 닿지 않는 송신 함수는 `transmitting_functions_not_reached_from_outside` 에 낸다.
  - 세 빌드 모두 `not_accounted` 는 0 이다.
- EVS 를 넣지 않은 까닭과 잰 것.
  - 넣으면 이벤트를 보내는 API 의 호출마다 송신 사건이 생긴다. 서비스 모듈 밖의 그런 호출은 개발 대상 1392, C1 의 두 빌드 각 269 다(`calls_from_outside_reaching_not_modelled`).
  - 메시지 ID 는 긴 꼴과 짧은 꼴 둘이다. 개발 대상에서 그 두 ID 의 사건이 있는 행위자는 HS(10), CFE_EVS(4), DS(3), TO_LAB(3)이다. 호출마다 이 사건들과 관계가 약 20 행(구독, 수신, 구독 해제, 묶음) 생긴다. 어림하면 약 27,000 행이다. 지금 관계 수(2129)의 열 배가 넘는다.
  - 이벤트 송신의 전제(`CFE_EVS_Register`)와 필터가 모델에 없다. 그것 없이 넣으면 관계만 늘고 등급을 가리지 못한다. 그래서 단계 3(EVS)으로 미룬다.

#### 명령 코드

- 모델(`sb.yaml` 의 `command_code`).
  - `set_by: CFE_MSG_SetFcnCode`(메시지 인자 0, 코드 인자 1. `cfe_msg_sechdr_fc.c:70-97`), `cleared_by: CFE_MSG_Init`(코드를 0 으로 둔다. `cfe_msg_init.c:35-66`), `read_by: CFE_MSG_GetFcnCode`(`cfe_msg_sechdr_fc.c:34-62`).
  - `trigger`: 명령이 일으키는 동작은 그 메시지가 보내졌음(`sb_route`/`published`)을 전제한다. 없으면 동작이 돌지 않을 뿐이다(`tolerated: true`).
  - 비 API 동작의 `trigger_message: {msgid, command_code}`: 매크로 이름이다. 값은 적지 않는다. SB 의 보고 켜기·끄기, ES 의 앱 시작, TBL 의 명령 다섯에 있다.
- 추출기: `apis.json` 의 `recorded_calls`(모델의 `set_by`)에 든 함수의 호출을 인자 값, 조건, 루프와 함께 `calls[]` 에 적는다. API 가 아니라서 사건과 쓰기는 생기지 않는다. 깊이 한계가 그 인자와 조건을 자른 횟수는 `params.recorded_call_cuts` 에 따로 센다(8 절. 개발 대상 `guard_depth` 2, C1 0).
- 송신 사건의 코드(`resource.command_code`: `values`, `resolution`, `rule`, `writers`). 메시지 위치를 쓰는 `set_by`, `cleared_by` 호출에서 읽는다.
  - `last_write_before_the_send`: 메시지가 송신 함수의 지역 객체이고 쓰기와 송신이 모두 그 함수의 루프 밖일 때. 송신 앞의 쓰기 가운데 모든 경로에서 도는 마지막 것(조건이 송신의 조건에 드는 것)과 그 뒤의 쓰기다. 소스 순서를 실행 순서로 본다(3.13 절 가정 1). 하나뿐이면 `must` 다. 송신 뒤의 쓰기는 빼고 센다(`writes_after_the_send_left_out`). 송신이 지역 메시지 여럿 중 하나를 보낼 수 있으면 위치마다 마지막 쓰기를 구해 코드를 합치고 `may` 로 둔다. 어느 위치에든 모든 경로에서 도는 쓰기가 없으면 `unknown` 이다(2026-12-10 고침. 전에는 위치를 가리지 않고 마지막 쓰기 하나를 골라 다른 위치의 코드를 버렸다. 세 빌드의 출력은 그대로다).
  - `every_write_of_the_message`: 그 밖. 그 위치를 쓰는 모든 쓰기의 값이다(`may`).
  - 행 결합: 표의 행이 메시지 ID 와 코드를 같은 변수로 함께 줄 때, 행마다 ID 와 코드를 짝짓는다(`row_joins`). 행이 `max_rows` 를 넘거나 수를 모르면 하지 않고 센다(`row_joins_not_made`). 어떤 행의 코드가 풀리지 않으면(까닭이 있거나 정수가 아니면) 그 행이 주는 ID 의 송신 코드를 `unknown` 으로 둔다. 그 송신은 어떤 코드든 될 수 있어 코드로 쌍을 빼지 않는다(`row_join_ids_with_unresolved_code`. 2026-12-10 고침. 세 빌드 모두 0). 코드가 0 인 행은 값 없이 건너뛴 행이라 여기에 들지 않는다. 0 은 바인드의 지우는 쓰기가 준다.
  - 쓰기가 없거나 값이 상수가 아니면 `unknown` 이다. 어느 코드도 될 수 있다. 지금처럼 ID 만으로 맞춘다.
- 명령이 일으키는 동작의 사건(`commands.py`, `resolve.py`): `trigger_message` 가 있는 동작마다, ID 마다 하나(`model:<동작>+trigger/kN`). op `receive`, 행위자는 그 서비스다.
  - 코드: `performed_in` 함수의 직접 호출에 걸린 조건 가운데, `read_by` 가 쓴 값과 상수를 같다고 견주는 것의 상수(SB `cfe_sb_dispatch.c:78-121`, ES `cfe_es_dispatch.c:108-113`).
  - ID: 그 함수에 닿는 그 서비스의 task 가 받는 메시지 ID 모두다(`may`). 디스패치는 ID 를 실행 중에 정적 변수에 둔 값과 견준다(`cfe_sb_dispatch.c:202-247`, `cfe_es_dispatch.c:272-301`). facts 에 그 값이 없다. 그래서 그 task 가 받는 ID 를 모두 대안으로 둔다. 실제로는 하나다(아래 "하지 않은 것").
  - 읽지 못한 동작은 사건을 내지 않고 `command_codes.triggers` 에 까닭을 적는다. TBL 의 명령 다섯은 처리 함수를 표에서 꺼내 간접 호출로 부른다(`cfe_tbl_dispatch.c:90-121`). 직접 호출이 없다. 세 빌드에서 TBL 의 명령 ID 를 보내는 앱은 없다. `es_cmd_delete_cds` 는 ES 와 TBL 두 서비스의 명령이라 `trigger_message` 를 적지 않았다.
- 짝 맞춤(Pass 5): 두 사건이 모두 코드를 알고 공통 코드가 없으면 같은 ID 의 다른 메시지다. 관계도 association 도 만들지 않고 센다(`command_code_excluded_pairs`). 한쪽이라도 모르면 ID 만으로 맞춘다. 양쪽에 코드가 있는 관계에는 `checks.command_code`(`same`, `may`, `code_not_known`)가 붙는다.
- 경로 관계에 바뀐 것: 받는 쪽(`receive`, 구독)은 코드를 갖지 않는다. 받는 앱은 그 ID 의 모든 코드를 받기 때문이다. 그래서 앱 송신 → 앱 수신의 관계는 세 빌드 모두 하나도 바뀌지 않았다. 코드는 송신과 trigger 사건 사이, 그리고 송신끼리에서만 쓰인다. 개발 대상에서 뺀 쌍 10 개: 송신-trigger 6(SCH_LAB 의 HK 요청(6152, 6155, 코드 0)이 ES 의 앱 시작과 SB 의 보고 켜기·끄기를 일으키지 않는다 3, SBN 의 보고 켜기 명령(코드 9)이 끄기를, 이전 구독 요청(코드 11)이 켜기·끄기를 일으키지 않는다 3), 같은 행위자의 trigger 끼리 3, SBN 의 두 송신 1.

#### 쓰인 횟수(개발 대상 / C1 수정 전 / C1 수정 뒤)

| 규칙 | 수 |
|---|---|
| 단계 5 의 전제 사건(빼고 센 줄, 키 꼴이 없는 일) | 20(0, 0) / 10(0, 0) / 10(0, 0) |
| 그 사건의 관계: resource_dependency(`always_after`, `may_run_before`), association, same_actor | 24(4, 20), 78, 1 / 9(4, 5), 23, 1 / 같음 |
| 대신 보낸 메시지 사건(그런 호출. 메시지 ID 는 모두 2062) | 56(56) / 24(24) / 24(24) |
| 켜질 수 없는 상태에 달려 관계에서 뺀 송신(그중 task 안의 순서로 가른 것, 제공 사건이 없어 남긴 것) | 7(3, 0) / 5(3, 0) / 5(3, 0) |
| 그 밖의 송신 사건의 관계: resource_dependency(`always_after`, `always_before`, `may_run_before`), association, same_actor | 186(10, 10, 166), 93, 9 / 0 / 0 |
| 그 사건의 제공 없는 행(`subscribed`, `no_provider`) | 0 / 19 / 19 |
| 대신 보낸 메시지끼리 적지 않은 association | 1112 / 153 / 153 |
| 덮음: 서비스 모듈 밖에서 부르는 함수, 송신 함수와의 짝 `modelled`, `not_made`, `not_modelled`, `not_accounted` | 106: 2, 1, 18, 0 / 52: 2, 1, 11, 0 / 같음 |
| 덮음: 대상이 다 풀리지 않은 간접 호출(그중 손으로 본 `other`) | 15(9) / 12(12) / 12(12) |
| 송신 사건의 코드 `must`, `may`, `unknown` | 70, 61, 7 / 27, 36, 2 / 같음 |
| 그 규칙 `last_write_before_the_send`, `every_write_of_the_message`(나머지는 쓰기 없음) | 70, 62 / 27, 36 / 같음 |
| 행 결합(하지 못한 것) | 1(0) / 1(0) / 1(0) |
| 송신 뒤라서 뺀 쓰기 | 1 / 0 / 0 |
| trigger 사건(읽은 동작 셋, 읽지 못한 동작 다섯) | 8 / 8 / 8 |
| trigger 사건의 관계 resource_dependency, association, 제공 없는 행 | 1, 5, 7 / 0, 3, 8 / 같음 |
| 코드가 달라 뺀 쌍(`command_code_excluded_pairs`) | 10 / 6 / 6 |
| `checks.command_code` 가 붙은 관계 | 1 / 0 / 0 |

- 세 빌드 모두 0 번인 규칙(시험 예제에서만 돈다. 실제 코드로 확인되지 않음): 덮음의 `not_accounted`, `reached_only_through_resolved_indirect_calls`, 사건을 내지 못한 대신 보낸 메시지(`side_effects_not_reached`, `side_effects_without_transmit_call`), 송신 호출이 둘 이상인 `sent_in` 의 코드 합치기(`several_transmit_calls`), 모든 경로에서 도는 쓰기가 없어 `unknown` 이 된 송신, `row_joins_not_made`, 단계 전제의 `entries_left_out` 과 `actions_without_key`.
- 기존 사건 82 / 41 / 41 개에 `resource.command_code` 가 붙었다. 다른 필드는 바뀌지 않았다.
- 기존 관계에서 바뀐 것은 개발 대상의 2 행뿐이다. 키를 모르는 SBN 의 수신 둘(`sbn#17+also0`, `sbn#43+also0`, 상태 `published`, level unknown)의 후보 제공자에 대신 보낸 메시지 48 개가 더해졌다(`candidate_providers` 64 → 112, 그중 꺼짐 0 → 1). 켜질 수 없는 송신 7 개는 후보에 들지 않는다. 등급과 키가 바뀐 관계는 세 빌드 모두 0 이다.
- 제공 없는 행에서 빠진 것: 개발 대상의 2 행(`ds#31+also0/k11`, `sbn#57+also0/k1`. 2062 의 수신). 전에는 제공자 `sb#17`(SB 안의 송신)에 행위자가 없었다(`providers_without_actor`). 이제 대신 보낸 메시지가 제공한다.

#### 하지 않은 것

- EVS 의 이벤트 메시지(단계 3).
- TBL task 가 앱 대신 보내는 알림 메시지.
- 단계 4 의 전제.
- trigger 의 메시지 ID 를 디스패치에서 하나로 읽기. 지금은 task 가 받는 ID 를 모두 대안으로 둔다(`may`). 실제 명령 ID 는 셋이다(SB 6158 둘, ES 6150 하나). 나머지 다섯(SB 의 6147, 6155 에 켜기·끄기 넷, ES 의 6152 하나)은 디스패치가 그 코드로 받지 않는 ID 다. 6147 의 처리 함수 `CFE_SB_ProcessGroundCmd` 에는 코드 9, 10 이 없다. 6155, 6152 는 HK 요청이다.
  - 그 다섯이 만드는 것(세 빌드 모두 같다): 제공 없는 행 5 와 SCH_LAB 의 HK 요청 묶음(`sch_lab#13/k0`, `/k3`)과의 association 3.
  - 실제 ID 의 trigger 가 만드는 것: 개발 대상은 제공 없는 행 2(6150 의 앱 시작, 6158 의 끄기), association 2(`sbn#54` 의 묶음과 6158 의 켜기·끄기), resource_dependency 1(`sbn#55` → 켜기, E02). C1 은 제공 없는 행 3(6150, 6158 둘)이다.
  - 이 넓힘은 결과를 바꾼다. lead 가 넓은 쪽으로 두기로 했고 열린 한계로 적는다(기록 `records/side-effects-20261207/README.md`).
- SB 의 "이전 구독 보내기" 명령(6158, 코드 11, `cfe_sb_dispatch.c:86-91`). SBN 이 보낸다(`sbn#56`, `sbn_subs.c:54-55`). SB task 는 `CFE_SB_SendPrevSubsCmd`(`cfe_sb_task.c:1169-1190`)에서 2061 을 보낸다(`:1137`, `:1188`). SBN 은 2061 을 로컬 구독으로 받는다(`sbn_app.c:1473`). E02 의 구독 맞춤의 뒤 절반이다. 호출 안의 송신이 아니라서 이 단계의 기준 밖이다. 지금 `sbn#56` 은 어느 것과도 이어지지 않는다. `sb.yaml` 의 주석에 적었다.
- `es_cmd_delete_cds` 의 trigger. 두 서비스의 명령을 모두 읽을 수 있다(ES 코드 21 `cfe_es_dispatch.c:234`, `default_cfe_es_fcncode_values.h:59`. TBL 코드 8 `cfe_tbl_dispatch.c:112-116`, `default_cfe_tbl_fcncode_values.h:47`). 그러나 동작의 행위자가 둘이고 `trigger_message` 는 한 서비스 task 의 메시지 하나를 적는다. TBL 쪽은 처리 함수를 표로 불러 코드도 읽지 못한다. 세 빌드에서 이 명령을 보내는 앱은 없어 출력은 바뀌지 않는다. `es.yaml` 의 주석에 적었다.
- TIME task 를 깨워 보내게 하는 두 API(위 "API 가 호출 안에서 보내는 메시지", 단계 3).
- `must` 코드 규칙은 `set_by`, `cleared_by` 호출만 쓰기로 본다. `CFE_MSG_Init` 뒤에 `memcpy` 나 구조체 복사로 메시지를 덮으면 그 쓰기를 보지 못한다. 그러면 틀린 `must` 가 나오고, 틀린 `must` 는 쌍을 숨길 수 있다. 개발 대상과 C1 에서 `must` 인 송신은 모두 `CFE_MSG_Init` 과 `CFE_MSG_SetFcnCode` 만 쓴다(검토자가 확인). 시험 예제에도 그런 경우는 없다.
- trigger 사건과 그 동작의 사건, 대신 보낸 메시지와 같은 호출의 `also` 사건은 같은 이름이나 같은 호출로 이어진다. 관계 행으로 잇지는 않는다.
- 보고가 켜지는지는 Pass 5 에서 위치로만 가른다(위 "켜질 수 없는 상태에 달린 송신"). 걸리지 않은 코어의 보고 5 개(개발 대상)와 7 개(C1 의 빌드마다)가 남는다. C1 에는 보고를 받는 앱이 없다. 그래서 C1 의 남은 보고 19 개는 모두 제공 없는 행(`subscribed`, `no_provider`)이 된다. 보통의 송신에 구독자가 없을 때와 같은 규칙이다.

## 4. 실행 문맥

- 주 task 의 진입 함수: Startup Script 의 진입 기호, 코어 서비스 표의 `TaskMain`(표 하나로 선언하는 cFE 에서는 `FuncPtrUnion` 안의 함수. 3.11 절).
- 자식 task: `CFE_ES_CreateChildTask`, `OS_TaskCreate` 에 넘긴 함수 포인터.
- 콜백: 타이머, 시간 동기 콜백, 테이블 검증 함수처럼 API 에 넘긴 함수 포인터. 어느 task 에서 불리는지는 모델에 적는다.
- 함수마다 "어느 진입 함수에서 닿는가"를 직접 호출 그래프로 구한다. 간접 호출로만 닿는 함수는 `tasks: []` 와 까닭을 남긴다.
- 라이브러리 함수 안의 API 호출은 그 함수를 부른 앱의 task 로 귀속한다(Pass 4 에서 모듈 사이 호출을 이어서).

### 4.1 임시 규칙

사례에 모델을 적용해 보다가 드러난 빈 곳이다(`docs/case_applicability.md`). 첫 측정 뒤에 다시 본다.

- 기동 문맥(코어를 띄우고 시작 스크립트의 앱을 적재하는 문맥)은 ES 의 문맥으로 둔다(`CFE_ES:startup`).
  - 그 문맥 안의 차례와, 코어 앱과 앱이 그 차례의 어디서 시작하는가는 3.13 절이다. 플랫폼 기동은 그 차례의 첫 일이다(아래 순서를 읽었을 때).
- 앱이 넘긴 콜백 함수가 그 앱의 모듈에 정의되어 있으면 그 앱의 문맥으로 둔다(`APP:callback:<함수>`). 플랫폼이 스스로 거는 처리기는 따로 된 행위자 `platform`으로 둔다. 플랫폼 진입점은 PSP 의 기본 모듈 목록에서 읽는다.
  - 매개변수 `psp_base_modules` 가 읽는 방법을 준다. 대상이 `analysis_params` 로 줄 수 있고 기본값은 cFS PSP 다. `{"global": 목록 전역, "startup_function", "init_function", "dispatch_function", "module_kind", "row_fields": {"Name": i, "Api": j}, "api_fields": {"ModuleType": i, "Init": j}, "evidence": "파일:줄"}`. 기본값은 `CFE_PSP_BASE_MODULE_LIST`, `OS_Application_Startup`, `CFE_PSP_ModuleInit`, `CFE_PSP_ModuleInitList`, 모듈 종류 `psp`, 행 필드 Name 0·Api 1, API 필드 ModuleType 0·Init 2 이고 근거는 `cfe_psp_start.c:391`, `cfe_psp_module.c:94-104,125` 다. `None` 이면 읽지 않는다.
  - 읽는 조건. 시작 함수·초기화 함수·분배 함수가 그 종류의 모듈에 하나씩 정의되어 있다. 시작 함수에서 초기화 함수로, 초기화 함수에서 분배 함수로 직접 호출이 있다. 분배 함수의 간접 호출이 목록 행의 `Api` 가 가리키는 구조체의 `Init` 칸을 읽는다. 목록과 각 행의 API 전역은 상수다. 이름이 널인 행(0 으로 채운 행)이 목록의 끝이고, 모듈 종류가 0 인 행과 `Init` 이 0 인 행은 분배 함수처럼 건너뛴다.
  - 간접 호출의 대상이 여러 대안(`phi`)이면 대안마다 본다. 기본 목록은 위의 읽기다. 다른 목록(`GLOBAL_CONFIGDATA.PspModuleList`)은 상수 전역을 따라가 읽고, 첫 행의 이름이 널이면(비어 있으면) 통과하고, 이름이 문자열이거나 첫 행을 읽을 수 없어 비어 있는지 알 수 없으면 문제로 적는다. 그 목록의 모듈은 진입점으로 두지 않는다. 분배 함수의 인자를 읽는 대안은 분배 함수를 부르는 직접 호출의 수가 나머지 대안의 수와 같을 때만 받고, 다르면 문제로 적는다. 읽을 수 없는 대안도 문제로 적는다. 개발 대상은 대안 셋(기본 목록, 비어 있는 확장 목록, 인자)에 직접 호출 둘이다.
  - 읽지 못한 경우는 모두 `contexts.json` 의 `configuration.problems` 에 `platform start-up:` 으로 시작하는 문제로 남는다(시작 함수가 없음, 목록이나 API 전역이 상수가 아님, 목록에 끝이 없음, 행의 꼴이 다름, 이름이 문자열도 널도 아니라 어디서 끝나는지 모르는 행. 이 행에서 읽기를 멈추고 앞의 행만 쓴다). 매개변수가 객체가 아니거나 필드 위치가 0 이상의 정수가 아니면 `parameter psp_base_modules is incomplete` 로 적는다. 문제 없이 진입점이 없으면 목록이 비어 있는 것이다.
  - facts 의 `constant` 는 LLVM 의 상수 표시다. 객체의 C 형이 `const` 이고(`typedef const struct` 를 거친 것도 포함) 초기값이 상수이면 켜진다. 그런 객체는 읽기 전용 영역에 있어 쓰는 쪽이 없다. 표시가 없는 전역은 다른 모듈이 쓸 수 있어 facts 가 모든 쓰기를 싣는지 알 수 없으므로, 이 규칙은 `constant` 를 요구한다. `linux_sysmon_DevApi` 는 소스에 `const` 가 보이지 않지만 형 `CFE_PSP_IODriver_API_t` 가 `typedef const struct` 라서(`iodriver_impl.h:48`) 켜진다.
  - 순서. 시작 함수에서 모듈 초기화 호출(`cfe_psp_start.c:391`) 뒤에 간접 호출이 하나 있고, 그 대상이 상수 전역을 따라 읽혀 시작 행위자(`CFE_ES`)의 코어 서비스 모듈이 정의한 함수(`CFE_ES_Main`, 같은 파일 449 줄)이면 `contexts.json` 의 `configuration.platform_start_order` 에 두 호출의 위치를 남긴다. 가정은 셋이고 같은 곳의 `assumed` 에 글로 남긴다.
    1. 두 호출은 조건 없이, 반복문 밖에서 실행된다. facts 는 호출의 조건(`guards`)과 반복문(`loops`)을 같은 모듈에 정의된 함수의 직접 호출에만 적는다(3.10 절). 모듈 초기화 호출은 피호출 함수가 다른 모듈에 있을 때, 주 함수 호출은 간접 호출이라서 두 호출에는 그 기록이 없고 도구가 검사하지 못한다. 개발 대상은 소스로 확인했다(위 두 줄). 시작 함수의 모듈이 초기화 함수를 정의하면 그 호출에는 기록이 있으므로 조건이나 반복문이 있을 때 순서를 읽지 않는다.
    2. 한 함수의 두 호출 가운데 소스에서 뒤에 있는 것이 나중에 실행된다(facts 에 제어 흐름 순서는 없고, 두 호출 사이에 뒤로 가는 점프가 없다고 본다).
    3. 구성의 모든 앱과 코어 서비스는 이 주 함수가 실행하는 코드가 띄운다(개발 대상은 앱 15 개와 코어 서비스 5 개이고 `actors_started_after` 에 센다).
    읽지 못하면 `platform start order not established` 문제로 적고 아래 표시를 켜지 않는다.
  - 순서를 읽었으면 플랫폼 행위자의 사건 가운데 모든 task 가 플랫폼의 시작 task(`platform:startup:...`)인 것에 `runs_before_actors: true` 를 적는다. 플랫폼이 띄운 자식 task 나 콜백에서 도는 사건은 `false` 다. Pass 5 는 이 표시가 있는 제공 사건과 다른, 플랫폼이 아닌 행위자의 사용 사건 사이의 관계에 `checks.provider_runs_before_consumer: true` 를 적는다.
- 모든 앱에 똑같은 꼴로 생기는 관계는 관계의 수와 함께 꼴의 수를 따로 센다.
- 관계를 켜고 끄는 조건이 구성 값(테이블 이미지의 필드)이면, 그 값으로 조건을 평가해 "이 구성에서 켜져 있는가"를 관계에 붙인다. 평가하지 못하면 조건을 그대로 남긴다. 계약은 3.10 절이다.

## 5. 식별 해소 (Pass 4)

- 테이블 이름: `CFE_TBL_Register` 의 이름은 호출한 앱의 이름을 붙여 `APP.Name` 으로 만든다. 앱 이름은 Startup Script 에서 온다.
- 테이블에 담긴 값: 앱이 테이블 주소에서 읽은 필드는, 그 테이블의 기본 이미지(`CFE_TBL_FileDef` 의 테이블 이름이 같은 것)의 초기값으로 푼다. 이렇게 푼 값은 `source` 에 "기본 테이블 이미지"라고 적고 `resolution` 을 `may` 로 둔다. 실행 중에 다른 테이블이 적재될 수 있기 때문이다.
- 가정(모든 앱에 같이 쓴다): 테이블의 내용은 기본 이미지다. 그 파일의 적재는 성공하고, 테이블은 뒤에 다시 적재되지 않는다고 본다(다른 파일, 주소, 명령으로). 이 가정은 전부터 모든 앱에 쓰였고 이제 `run.json` 의 `assumptions`(`table_contents_are_the_default_image`)와 `report.md` 의 "Assumptions" 에 적는다.
- 가정(멤버 범위, 모든 모듈에 같이 쓴다): 다른 모듈의 함수(cFE·OSAL API 포함)가 변수의 멤버 X 의 주소를 받으면 그 호출은 X 에만 닿는다고 본다. 변수 전체에 닿는다고 보지 않는다. 쓰는 곳은 둘이다. 그 호출이 그 주소로 하는 쓰기의 범위(추출기가 범위를 모르는 쓰기로 적던 것: 변수의 시작 주소를 받은 호출)와, 함수 주소가 모듈 밖으로 새는가의 판정(3.12 절)이다. 같은 모듈의 함수는 전과 같이 그 코드로 본다. 이 가정은 `run.json` 의 `assumptions`(`member_extent_of_calls_to_other_modules`)와 `report.md` 의 "Assumptions" 에 적는다. 수와 근거는 `run.json` 의 `member_extent` 에 둔다: `unsummarised_rule`, `applied`, `applied_callee_in_build`, `applied_over_unsummarised`, `violated`, `not_applied` 의 까닭별 수, 그리고 목록 `calls`(적용), `violations`(위반), `not_summarised`(요약이 모자라 적용하지 않음, `detail` 에 처음 만난 까닭). 목록의 항목은 모듈, 위치, 피호출 함수, 인자, 쓰는 곳(`writes`/`escape`), 받은 주소(`address`), 멤버(`member`, `member_fields`, `member_offset`, `member_bytes`)다. 피호출 함수가 받은 주소를 찍기만 하는 정수로 바꾸고 적용에 그것이 쓰였으면 항목에 `print_only`(위치와 찍기 함수)를 붙이고 `applied_with_print_only_conversions` 로 센다. `run.json` 의 `member_extent.print_only_conversions` 는 적용에 쓰인 그런 변환의 수와 위치이고, `extract_run.json` 의 `print_only_conversions` 는 빌드의 요약 전체가 받아들인 변환의 수와 위치다. 셈의 단위는 (호출, 인자, 쓰는 곳, 주소 대안)이다. 한 호출이 여러 주소를 받을 수 있으면(`CFE_TBL_Load` 의 기본 정의 표 넷) 주소마다 따로 센다. 추출기는 모듈마다 `params.member_extent` 에 같은 것을 적는다.
  - X 를 정하는 법. 객체는 변수와 그 배열의 원소다. 주소를 담은 가장 안쪽 객체의 맨 위 멤버가 X 다(`&tw->DefHandle` 은 행의 `DefHandle`, `&G.Pkt.Hdr` 은 `G.Pkt`). 상수 주소는 바이트 오프셋에서 다시 길을 찾고 끝의 거리 0 걸음을 뗀다. 주소가 원소의 시작이면 그 배열을 담은 멤버가 X 다. 주소가 변수의 시작이면(첫 멤버의 주소가 변수의 주소로 접힌다) 피호출 함수의 매개변수가 가리키는 C 형(빌드의 디버그 정보)이 변수의 오프셋 0 에 놓인 어떤 형(첫 멤버, 그 첫 멤버, 배열이면 원소, 공용체면 모든 멤버를 따라 내려간 것)과 같아야 하고, 그러면 X 는 변수의 첫 멤버다(`member_fields: [0]`). 같다는 것은 디버그 정보의 이름으로 본다: 두 형의 이름(typedef 이름, 구조체·공용체·열거형의 태그, 기본 형의 이름. `member.cpp` 의 `offsetZeroChain`, `symbols.cpp` 의 `diNames`)이 하나라도 같으면 같은 형이다. 형 자체가 같은지는 보지 않는다. 그 형이 변수 자신의 형이면 변수 전체를 넘긴 것이다.
  - 피호출 함수의 코드가 빌드에 있으면(다른 모듈이 정의한 외부 함수) 그 요약(3.12 절 "빌드의 닫힌 세계")으로 본다. 요약이 X 밖의 바이트에 닿는 것을 보이면 위반이다(`the callee reaches outside the member`, `violated`). 함수가 받은 주소를 다른 모듈의 함수에 넘기면 그 함수의 요약을 따라간다(8 단계까지). 그렇게 따라간 함수의 코드가 빌드에 없으면(요약이 모형으로 두지 않은 C 라이브러리 함수 `strcpy`·`sprintf` 같은 것, 어느 모듈도 정의하지 않은 함수) 보인 것이 없으므로 요약이 모자란 것으로 본다(`<함수>: no code in the build`). 가정은 멤버의 주소를 받은 첫 호출에만 쓰고, 그 함수가 다시 넘긴 곳에는 쓰지 않는다.
  - 요약이 완전하지 않으면(놓지 못한 쓰임, 넘김, 호출의 인자로 정해지지 않는 길이, 두 모듈이 정의한 함수, 너무 깊은 호출, 코드가 빌드에 없는 함수에 다시 넘김) 규칙 `--member-extent-unsummarised`(`params.member_extent.unsummarised_rule`)가 정한다. `not_applied`(기본값): 적용하지 않는다(`the callee's code is not summarised completely`, 넘김만 있으면 `the callee hands the address on`). `handoff_applied`: 넘김만 있는 함수에는 적용한다(넘겨받은 코드도 다른 모듈의 코드로서 그 주소를 받은 것이므로). `applied`: 보인 위반만 막는다(요약 전에 쓰던 판정과 같다). 기본값이 아닌 규칙으로 적용한 것은 `applied_over_unsummarised` 로 세고 항목에 `applied_over` 를 붙인다. 기본값이 아닌 규칙은 위반을 놓칠 수 있다(`z_reach_v1.c`–`v10.c` 가운데 여덟은 `applied` 에서 묶인다).
  - X 에서 읽은 포인터. 가정은 피호출 함수가 받은 주소로 하는 일에만 쓴다. X 가 포인터를 담고 피호출 함수가 그 포인터를 읽어 그것으로 하는 일은 가정이 덮지 않는다(X 가 같은 객체의 다른 멤버를 가리키는 포인터를 담으면, 그 포인터로 그 멤버에 닿을 수 있다). 포인터를 정수로 읽어도 같다(포인터의 바이트를 정수 하나나 바이트 여럿으로 읽어 넘기면, 받은 쪽이 그것을 다시 포인터로 바꿀 수 있다). 그래서:
    - 코드가 빌드에 있는 함수는 요약이 받은 바이트에서 읽은 포인터를 따라간다(3.12 절). 그 포인터로 메모리에 닿거나 넘기면 요약이 완전하지 않아 기본 규칙에서 적용하지 않는다(`the callee's code is not summarised completely`, `detail` 은 `<함수>: a pointer read from what it received is followed` 따위). 읽은 포인터가 X 안에 머문다고 보이면 따라가도 되지만, 요약은 X 에 무엇이 들었는지 모르므로 지금은 그렇게 보이는 경우가 없다.
    - 받은 바이트를 복사해 나가거나 거기서 읽은 포인터 아닌 값을 넘기는 함수(요약의 `copies`)는 X 가 포인터를 담을 수 있으면 요약이 모자란 것으로 본다(`<함수>: copies the bytes it received, and <까닭>`, `<함수>: hands on a value read from what it received, and <까닭>`). X 가 포인터를 담을 수 없으면(C 형에 포인터가 없고, 담은 객체 안을 가리키는 포인터를 모듈이 X 에 두지 않음. 둔다는 것은 저장, 상수 원본에서의 복사, 담긴 주소의 바이트를 정수로 읽어 저장함(3.12 절), X 의 객체의 초기값이다) 넘긴 값은 그 객체의 주소일 수 없으므로 적용한다. 더 좁은 정수나 부동소수를 넘기는 함수(요약의 `narrow`)는 X 가 공용체 안에 포인터를 담을 수 있을 때만 요약이 모자란 것으로 본다(`<함수>: hands on a value narrower than a pointer read from what it received, and the member may hold a pointer in a union`. C 의 형 규칙에서 그런 값은 공용체를 거칠 때만 포인터의 바이트를 읽는다). 포인터만큼 넓은 정수를 넘기는 함수는 요약이 완전하지 않으므로(3.12 절) X 와 상관없이 적용하지 않는다. 그 정수를 공용체로 다른 형으로 다시 읽은 것(패스가 만든 형 변환·자리 옮김·자르기)은 C 의 변환이 아니므로 비트를 나른다: 포인터만큼 넓으면(`double`) 넓은 정수, 더 좁은 조각은 바이트(`copies`)다. C 의 변환으로 바꾼 포인터만큼 넓은 부동소수도 넓은 정수로 본다(3.10 절. PI 결정 G4. 개발 대상에서 이것으로 완전하지 않게 된 요약은 34 개이고 쓴 적용 12 개와 출력은 바뀌지 않았다. 이 단계 전에는 받은 바이트에서 읽은 값을 넘기는 요약이 모두 `copies` 였고(812 개), 이제 2044 개 가운데 `copies` 만 가진 것 268, `narrow` 만 410, 둘 다 81 이다. C 의 읽기가 아닌 읽기(복사가 옮긴 바이트, 레지스터로 넘긴 구조체)는 폭과 상관없이 `copies` 다(3.12 절). 그래서 값으로 넘긴 작은 구조체(`CFE_SB_MsgId_t` 따위)를 넘기는 요약 26 개는 `narrow` 가 아니라 `copies` 를 가진다: 그 읽기에서는 구조체의 원소 형이 보이지 않는다. 이것도 적용과 출력을 바꾸지 않았다). 모듈이 그 객체 안의 주소를 정수로 바꾸면 주소가 새는가의 판정은 그것을 샌 것으로 보고(3.12 절), 쓰기의 범위는 메모리에 담긴 주소로 본다(아래 "쓰기의 범위").
    - 코드가 빌드에 없는 함수는 X 가 포인터를 담을 수 있으면 적용하지 않는다(`the member may hold pointers and the callee's code is not in the build`, `detail` 에 까닭). 규칙 `applied` 에서만 적용하고 `applied_over` 로 센다.
    - 코드가 빌드에 없는 함수는 받은 주소를 간직해 두었다가 그 모듈이 나중에 쓸 수 있다. 가정은 그 쓰임도 X 에만 닿는다고 본다(PI 결정 G5, 가정의 글에 적음). 코드가 빌드에 있는 함수는 주소를 넘기거나 저장하면 요약이 완전하지 않아 기본 규칙에서 적용하지 않으므로, 이 점에서 둘이 다르다. 모델이 그 함수가 인자로 닿는 바이트를 크기 인자로 주면(`extent_arg`: `CFE_MSG_Init` 의 0 번 인자는 [0, 2 번 인자), `OS_QueuePut`·`OS_QueueGet` 의 1 번 인자는 [0, 2 번 인자). 근거는 `memset`·`mq_timedsend`·`mq_receive` 줄) 호출의 크기가 주소에서 X 의 끝까지보다 크면 가정을 쓰지 않는다(`the size the callee touches is larger than the member`). 크기는 부호 없는 값으로 견준다(`size_t`. 검증에서 찾음: `(unsigned long)-1` 이 음수로 읽혀 지나갔다). 주소가 X 안의 변수 첨자이면 그 첨자의 마지막 원소에서 X 의 끝까지로, 주소의 자리를 모르면(산술로 얻은 포인터) 1 바이트로 견준다(검증에서 찾음: 전에는 그런 주소에 X 전체를 썼다). 크기가 호출에서 상수가 아니면 호출이 X 안에 머무는지 보이지 않으므로 가정을 쓰지 않는다(`the size the callee touches is not known at the call`. 새 판단이라 질문으로 남기고 보수적인 쪽을 골랐다. 전에는 쓰고 셌다). 개발 대상에서 코드가 빌드에 없는 함수에 적용한 것은 0 개이고, 크기 때문에 쓰지 않은 것도 0 이다.
    - X 가 포인터를 담을 수 있다는 것: 변수의 디버그 형을 X 의 경로를 따라 내려간 X 의 C 형 어딘가에 포인터가 있다(구조체 멤버는 바이트 위치로, 배열은 차원마다). 디버그 형을 따라가지 못하면 IR 형에 포인터나 공용체(IR 형은 공용체의 멤버 하나만 보인다)가 있으면 담을 수 있다고 본다(`the member's type may hold a pointer`). 주소가 새는가의 판정에서는 담은 객체 안을 가리키는 포인터를 X 안에 저장한 것도 그렇다(`a pointer into the object is kept in the member`).
    - 받은 바이트에서 정수로 읽어 찍기만 한 값(요약의 `printed_reads`, 3.12 절)은 X 가 포인터를 담을 수 있으면 주소를 정수로 찍은 것일 수 있으므로, 적용한 항목의 `print_only` 에 넣고 `applied_with_print_only_conversions` 로 센다. 담을 수 없으면 주소가 아니므로 세지 않는다.
    - fixture: `z_load_v1.c`–`v46.c`, `zc_v1.c`–`zc_v87.c`, `zc_v90.c`–`zc_v93.c`(`zc_held.c`. `zc_v11.c`, `zc_v52.c` 는 없다), `zc_v100.c`–`zc_v134.c`(`zc_close.c` 와 `zc_bits_callee.c`. 있는 것은 100–107, 110–115, 120–124, 130–134), `zc_union_v1.c`–`v3.c`, `zc_sb2.c`(7 절). `v1`, `v2` 는 멤버가 같은 객체의 다른 멤버를 가리키는 포인터를 담고 다른 모듈의 피호출 함수가 그 포인터를 읽어 처리기 표로 가는 꼴이다(검증에서 나온 꼴).
  - 메시지 크기로 정하는 복사(PI 결정 G2). 요약이 받은 바이트를 길이를 모르게 복사해 나가는 것만 빼면 완전하고(`complete_but_lengths`), 직접 피호출 함수가 모델의 `message_size.copies_by_size` 에 있으며(그 메시지 인자가 이 인자), 그 복사의 위치가 모두 그 항목의 `sites` 에 있고, 메시지의 크기 칸이 보이면, 그 복사를 [0, 메시지 크기) 의 읽기로 보고 X 안에 드는지 본다(넘으면 `the callee reaches outside the member`). 크기 칸이 보인다는 것(`messageSizeShown`): 메시지가 모듈의 객체 안의 상수 자리이고, 그 객체를 다른 모듈이 보지 않으며(닫힌 세계), 그 멤버 안의 주소가 메모리에 담기지 않고(담기면 그 주소를 거친 쓰기를 놓지 못한다), 놓지 못한 쓰기가 닿지 않고, 크기 칸(머리말 바이트 4–5, 값 + 7 이 크기)을 쓰는 것이 모델의 `set_by`(`CFE_MSG_Init`) 가운데 바로 그 메시지에 상수 크기(7 이상 65535 + 7 이하)로 부른 것과 전역의 초기값뿐이어야 한다. 복사하는 호출 자신의 쓰기는 모델이 읽기만 한다고 할 때(`reads_only`: 원형이 `const` 포인터이고, 소스를 읽어 쓰지 않는다고 확인한 것. `CFE_SB_TransmitMsg` 는 `cfe_sb_api.c:1587-1646` 에서 메시지를 읽기만 하고, `CFE_SB_TransmitTxn_Init` 이 간직한 포인터(`cfe_sb_priv.c:536-548`, `969-971`)는 널과 견주고 정수로 찍을 뿐이다(`:975`, `:627`, `:733`)) 빼고, 그 밖의 쓰는 이(저장, `memset`, 다른 모듈의 함수에 넘김: 시각을 찍는 함수 따위)가 있으면 보이지 않는다. 크기는 그 값들의 가장 큰 것이다. 쓰는 색인이 다 만들어진 뒤(주소가 새는가의 판정)에만 본다. 쓰기의 범위(`writes`)에서는 보지 않아 전과 같이 요약이 모자란 것이다. 보이지 않으면 `<함수>: a copy or fill of a length not known (the message size is not shown: <까닭>)` 이다. 적용한 항목에 `message_size` 와 `message_size_set_by` 를 붙이고 `applied_with_message_size` 로 센다. 모델에서 이 근거가 있는 송신 함수는 `CFE_SB_TransmitMsg` 하나다(`CFE_SB_TransmitBuffer` 는 메시지를 복사하지 않는다).
  - 버퍼로 서식화한 정수 변환(PI 결정 G3). 피호출 함수가 받은 주소를 정수로 바꿔 `snprintf` 로 자기 지역 버퍼에 쓰고 그 버퍼를 찍기만 하면(3.12 절) 그 변환은 메모리에 닿지 않는다. 적용한 항목에 `format_only` 를 붙이고 `applied_with_formatted_conversions` 로 따로 센다(`run.json` 의 `member_extent.formatted_conversions`).
  - 적용하지 않는 그 밖의 경우(까닭은 `not_applied`): 변수를 통째로 넘김(`the whole variable is passed`), 변수의 시작인데 피호출 함수가 빌드에 없거나 매개변수 형을 모름(`void *`), 형이 멤버의 형이 아님, 바이트 거리로만 아는 주소, 원소의 시작인데 그 배열이 변수 자신임.
  - 쓰기의 범위와 메모리에 담긴 주소. 변수 안의 주소가 메모리에 담기면(값으로 저장, 다른 전역의 초기값, 정수로 바꿈, 포인터로 부르는 호출, 다른 모듈이 부를 수 있는 함수의 반환. 모듈 안의 함수는 매개변수와 반환을 따라간다) 그 주소를 다시 읽어 하는 쓰기는 읽은 칸 아래에 색인되고 변수 아래에는 없다. 그래서 범위를 좁힌 호출은 그런 주소가 든 맨 위 멤버(`kept_members`)에 대해서는 전과 같이 범위를 모르는 쓰기로 남는다(`maybe_enclosing`). 다시 읽은 주소를 바이트 거리로 움직이면 변수 어디에나 닿을 수 있다(3.12 절 "바이트 거리로 움직인 담긴 주소"). 그래서 모듈에 그런 쓰기가 있으면(`moved_by_bytes`, 움직인 포인터를 메모리에 저장한 것 포함) 범위를 모르는 쓰기를 담긴 멤버만이 아니라 멤버 X 를 뺀 변수 전체에 남긴다(항목의 `kept_rest_moved_by_bytes`, 수는 `applied_kept_rest_moved_by_bytes`. 점검 답 H1 을 이 규칙에도 씀. 검증에서 찾음: 전에는 담긴 멤버에만 남겼다). 담긴 멤버가 없는 변수는 다시 읽은 주소가 닿지 않으므로 그대로다. fixture `z_member_kept_moved.c`(시험 `test_member_extent_kept_addresses`): 고치기 전에는 `AppData.Other` 의 읽기에 그 호출이 쓰는 이로 없었다. 개발 대상에서 넓힌 것은 셋이다: LC 의 `CFE_SB_CreatePipe`(`lc_app.c:284`), SB 의 `OS_MutSemCreate`(`cfe_sb_init.c:52`), SC 의 `CFE_SB_CreatePipe`(`sc_app.c:193`). 사건 53 개(LC 38, SC 12, SB 3)의 조건과 `resource.counts` 가 바뀌었다. 그 테이블 핸들이나 계수의 읽기에 그 호출이 범위를 모르는 쓰는 이로 더해졌고, 풀이에서는 약한 원천으로 빠진다(`weak_sources_dropped`). 키·풀이·관계는 같다. C1 의 두 빌드에서는 SB 의 것 하나이고 사건 3 개(`sb#20`, `sb#21`, `sb#21+also0`)의 조건만 바뀌었다. 관계가 바뀌지 않으므로 PI 의 H1 기준에 따라 넣었다. 전 보고가 적은 진단 수(사건 50 개: LC 38, SC 12)는 이 규칙을 잰 것이 아니었다. 그 진단 빌드는 LC 의 호출을 통째로 거절했다(검증에서 찾음). 담긴 주소를 맨 위 멤버에 놓지 못하면(변수의 시작, 거리를 모름) 쓰기에는 가정을 쓰지 않는다(`addresses into the variable are kept in memory`). 두 주소의 차는 다른 쪽도 그 변수 안의 포인터일 때만 담는 것이 아니다(다른 쪽이 가질 수 있는 값이 모두 그 변수 안의 주소로 보여야 한다. 따라가는 법은 3.12 절의 샘 판정과 같다. 다른 포인터도 고르는 phi·select, 그런 인자를 받는 매개변수는 아니다). 다른 쪽이 그 밖의 포인터면 그 포인터로 변수의 주소를 다시 만들 수 있으므로 놓지 못한 것으로 본다(그런 변수의 수는 `member_extent.kept_unplaced_by_pointer_distance`).
  - 개발 대상(기본 규칙)에서 가정을 쓴 것은 12 개다(모두 쓰는 곳 `writes`, 피호출 함수의 코드가 빌드에 있음. 받은 바이트에서 읽은 바이트를 넘겨 `copies` 를, 더 좁은 값을 넘겨 `narrow` 를 가진 요약이 많지만 이 12 개의 멤버는 포인터를 담지 않아 그대로다. 받은 바이트에서 정수로 읽어 찍기만 한 위치 `printed_reads` 도 같은 까닭으로 세지 않는다. 버퍼로 서식화한 변환 `applied_with_formatted_conversions`, 메시지 크기로 정한 복사 `applied_with_message_size` 는 모두 0 이다): HK, MM 의 HK 패킷에 대한 `CFE_MSG_Init`·`CFE_SB_TimeStampMsg` 넷, SB·FS 의 `OS_MutSemCreate` 둘, PSP 의 `OS_TimeBaseCreate`, DS·HS·LC·SC·TO_LAB 의 `CFE_SB_CreatePipe` 다섯(`ds_app.c:209`, `hs_app.c:372`, `lc_app.c:284`, `sc_app.c:193`, `to_lab_app.c:215`. 파이프 ID 칸이 앱 전역의 첫 멤버라 주소가 변수의 시작이고, 매개변수 형 `CFE_SB_PipeId_t` 가 그 멤버의 형이다). `CFE_SB_CreatePipe` 는 받은 주소를 사건 메시지에 정수로 찍기만 한다(`cfe_sb_api.c:231` 의 `CFE_EVS_SendEventWithAppID` 의 가변 인자, `(unsigned long)PipeIdPtr`). 빌드의 요약 전체가 받아들인 찍기만 하는 변환은 이것 하나다. 요약이 모자라 쓰지 않은 것은 `CFE_ES_GetAppName`(길이 `BufferLength - 1` 의 복사, `cfe_evs_task.c:1366`) 하나다. CS 와 CF 의 전역에 쓰는 호출은 담긴 주소를 놓지 못해 쓰지 않는다(`addresses into the variable are kept in memory` 넷, 아래 "알려진 빈 곳"의 두 주소의 차).
  - CS 의 `cs_table_processing.c:252` 는 기본 규칙에서 묶이지 않는다. CS 는 묶음을 다시 정한다(`pointer_distance_decided_again` 1). 출력에 남은 것은 둘이다.
    - 쓰는 색인(facts `cs.json` 의 `indirect_calls`): 까닭은 `writers_of_unknown_extent` 1 과 `writes_not_placed` 1 이다. 뒤의 것은 이 단계의 고침(코드 없는 함수에 준 놓지 못한 주소도 놓지 못한 쓰기로 셈)으로 생겼다: `CFE_ES_CalculateCRC((void *)(FirstAddrThisCycle), ...)`(`cs_compute.c:796`)가 정수에서 만든 포인터를 받고, 모델은 그 인자에 대해 말하지 않으므로 색인은 그 함수가 그 인자로 쓸 수 있다고 본다. `CS_AppData` 안의 주소가 메모리에 담기므로 그 쓰기가 처리기 칸에 닿을 수 있다(질문으로 남김: 그 인자를 모델에 읽기만 하는 인자로 적을지). 둘째 고침부터는 메모리에서 읽은 포인터를 거친 쓰기(CS 에서 117 곳, 행에서 읽은 `*tw->GlobalState = ...` 따위)도 같은 까닭이 된다(3.10 절. 그 칸에 저장된 값이 모두 상수 주소여도 놓지 못한다. 질문으로 남김). 처리기의 매개변수 `tw` 를 표의 행으로 보지 않으므로 `tw - CS_AppData.Tbl`(`cs_app.h:165`)의 다른 쪽을 놓지 못하고(`kept_unplaced_by_pointer_distance` 1, `addresses into the variable are kept in memory`), 그래서 `CFE_MSG_Init`(`cs_init.c:45`)과 `CFE_SB_TimeStampMsg`(`cs_cmds.c:51`)의 쓰기가 범위를 모르는 쓰기로 처리기 칸(`Tbl[*].UpdateHandler`)에 남는다. 그 호출이 풀리지 않으므로 처리기의 주소도 그 호출의 자기 인자(`tw`)로 샌 것이 된다(`functions_whose_address_escapes` 의 세 갱신 처리기).
    - 버린 색인(`member_extent.discarded_pass`): CS 작업 마감 고침 뒤에는 버린 색인에서도 `:252` 가 묶이지 않는다. `TABLE_INITIALIZERS` 에 담긴 `&CS_AppData.OSCodeSeg`(`cs_init.c:119`)가 표 `Tbl` 의 끝 다음이어서 `Tbl` 도 담긴 멤버가 되고(3.12 절), 메모리에서 읽은 포인터를 거친 CS 의 쓰기가 표에 닿을 수 있기 때문이다(`writes_not_placed`). 세 갱신 처리기는 그 호출로 샌다(`a pointer into a holding object is passed to a call through a pointer whose targets are not resolved`). 아래는 그 앞, 셋째 단계 끝의 코드에서의 모습이고 막는 것의 사슬이다(다음 것은 앞의 것을 진단 빌드로 건너뛰어야 보인다). C 의 형 규칙(G1)으로 놓지 못한 16 비트 이상의 읽기 31 곳(`params.type_rule.discarded_pass_sites`, `cs_compute.c:627` 의 `ResultsEntry->State` 포함)이 표의 행에 담긴 주소를 읽지 않는 것이 되어, 세 갱신 처리기는 다시 `CFE_SB_TransmitMsg(CFE_MSG_PTR(CS_AppData.HkPacket.TelemetryHeader), true)`(`cs_cmds.c:52`)로 샌다(`a pointer into a holding object is passed to another module without the member extent`). 그 호출의 까닭은 `CFE_SB_TransmitMsg: a copy or fill of a length not known (the message size is not shown: addresses into the message's member are kept in memory (writes through them are not placed))` 이다. 크기 칸(G2)을 보이지 못하는 까닭은 셋이다(진단 빌드로 하나씩 건너뛰어 확인). (가) `HkPacket` 안의 주소가 메모리에 담긴다: 상수 `TABLE_INITIALIZERS` 의 행이 `BaselineValue`(그리고 `GlobalState`)로 `HkPacket.Payload` 의 칸을 가리키고(`cs_init.c:107-162`), 그 주소를 거친 쓰기(`*tw->GlobalState = ...`)는 놓지 못한다. (나) `CS_AppMain` 의 `memset(&CS_AppData, 0, sizeof(CS_AppData))`(`cs_app.c:168`)가 크기 칸을 쓴다(모델의 `set_by` 가 아닌 쓰는 이). (다) `CFE_SB_TimeStampMsg`(`cs_cmds.c:51`)가 그 메시지를 받는다. 요약이 읽기와 쓰기를 나누지 않으므로 크기 칸을 쓰지 않는다고 보이지 않는다. 또 그 요약 자체도 메시지 크기 말고 넘김이 있다(G2 의 지역 객체 조건): `CFE_SB_TransmitTxn_Init(&TxnBuf, MsgPtr)` 가 `TxnPtr->PipeSet = TxnPtr->DestSet` 로 지역 객체의 주소를 그 객체 안에 담는다(`cfe_sb_priv.c:536-548`, `969-971`. `handoff`: `stored as a value in a stack object that is passed to CFE_SB_TransmitTxn_Init, which stores it`). 그 객체를 받는 `CFE_SB_TransmitTxn_Execute` 는 그 안에서 읽은 `PipeSet` 을 따라가고 `CFE_SB_MessageTxn_ProcessPipes` 는 그것을 포인터로 부르는 함수에 넘긴다. 저장한 주소를 찍는 `CFE_SB_MessageTxn_GetEventDetails`(`cfe_sb_priv.c:627`, `733`)는 `snprintf` 의 목적지가 매개변수 `EvtMsg`(호출한 `CFE_SB_MessageTxn_ReportSingleEvent` 의 지역 `Message`. `:769` 에서 선언하고 `:779` 에서 넘기며 `:786` 에서 `%s` 로 찍음)라서 G3 을 엄격히 읽으면 받지 않는다(`a buffer that is not a stack object of the function`).
    - `CFE_SB_TransmitMsg` 다음에 막는 것(이 단계 시작의 코드에 G1 근사와 두 호출의 적용을 진단 빌드로 넣어 확인. 저장소 밖): `CFE_TBL_Load(tw->DefHandle, CFE_TBL_SRC_ADDRESS, tw->DefaultDefinitionPtr)`(`cs_table_processing.c:832`)가 버린 색인에서 `CFE_TBL_Load: a length that is not known`(등록한 크기로 복사)으로 거절되고, 그것도 적용하면 묶은 색인에서 `PreviousState = *tw->GlobalState`(`cs_table_processing.c:509`, 8 비트 읽기)가 행에서 읽은 포인터를 거쳐 놓지 못하므로 문자 읽기로서 담긴 주소를 읽을 수 있다고 보여(형 규칙은 문자 읽기를 좁히지 않는다) 묶음이 같아지지 않는다(`not_settled`). 그 읽기까지 건너뛰면 `:252` 가 묶인다. 그래서 CS 의 이름 재공유 키(`cs#45`)는 풀리지 않는다.
  - CS 검출의 마감(PI 결정). CS 검출은 여기서 닫는다. 건전한 기본 규칙에서 CS 의 공유 키(`cs#45`, `cs_compute.c:222`)는 풀리지 않고(`resolution: unknown`), SAMPLE_APP 의 `CFE_TBL_Register`(`sample_app.c:188`) → CS 의 `CFE_TBL_Share` 관계는 없다. 표시한 설정 `--member-extent-unsummarised applied` 에서도 찾지 못한다. 셋째 단계 끝의 도구에서도 그 설정은 찾지 못했고(CS 의 묶음이 같아지지 않음, `not_settled`: 아래 5), 마감 고침 뒤에도 같다(`:252` 가 묶이지 않음: 아래 6. 마감 고침이 그렇게 만든 것은 아니다). CS 에 닿으려고 규칙을 더하지 않는다. 결과는 위의 막는 것의 사슬이다. 줄이면 다음과 같다.
    1. `CFE_SB_TransmitMsg(CFE_MSG_PTR(CS_AppData.HkPacket.TelemetryHeader), true)`(`cs_cmds.c:52`)의 메시지 크기 칸을 보이지 못한다(G2). 크기 칸을 `memset(&CS_AppData, 0, sizeof(CS_AppData))`(`cs_app.c:168`)도 쓴다. 바로 앞의 `CFE_SB_TimeStampMsg`(`cs_cmds.c:51`)는 크기 칸을 쓰지 않는다. 그 함수는 `CFE_MSG_SetMsgTime` 만 부르고(`cfe_sb_util.c:120-123`), 그 함수는 2차 머리말의 시각만 쓴다(`cfe_msg_sechdr_time.c:60-65`). 한계는 도구 쪽이다. 요약이 읽기와 쓰기를 나누지 않아, 그 함수가 크기 칸을 쓰지 않는다는 것을 보이지 못한다. `TABLE_INITIALIZERS` 의 행이 `HkPacket` payload 칸의 주소를 담는다(`cs_init.c:107-162`). 그 주소를 거친 쓰기(`*tw->GlobalState = ...`)는 놓이지 않는다.
    2. `CFE_SB_TransmitMsg` 의 요약이 받은 주소를 넘긴다: `CFE_SB_TransmitTxn_Init` 이 지역 객체의 주소를 그 객체 안에 담는다(`cfe_sb_priv.c:536-548`, `969-971`).
    3. `CFE_SB_MessageTxn_GetEventDetails` 가 그 주소를 매개변수 버퍼 `EvtMsg` 에 서식화한다(`cfe_sb_priv.c:733`). G3 은 서식 함수를 부르는 함수 자신의 지역 버퍼만 받는다.
    4. `CFE_TBL_Load(tw->DefHandle, CFE_TBL_SRC_ADDRESS, tw->DefaultDefinitionPtr)`(`cs_table_processing.c:832`)의 복사 길이를 모른다.
    5. 묶은 색인에서 `PreviousState = *tw->GlobalState`(`cs_table_processing.c:509`)는 행에서 읽은 포인터를 거친 8 비트 읽기라 담긴 처리기 주소를 읽을 수 있다(묶음이 같아지지 않음).
    6. 마감 고침 뒤에는 그 앞에서 `&CS_AppData.OSCodeSeg`(`cs_init.c:119`)가 `Tbl` 의 끝 다음으로 세어져 버린 색인에서도 `:252` 가 묶이지 않는다. 이것은 상수 거리만 보는 규칙(3.12 절)에서 나온다: 다시 놓은 뒤에는 어떻게 만든 주소인지 남지 않아 앞 멤버 `Tbl` 도 센다. (담긴 주소를 다시 읽어 문자 포인터로 바이트 거리만큼 움직이면 다른 멤버에도 닿을 수 있다. 3.12 절 "바이트 거리로 움직인 담긴 주소". CS 에는 객체를 모르는 포인터를 바이트 거리로 움직인 쓰기가 50 곳 있다.)
  - 마감으로 정하지 않고 남은 것(열린 한계). 셋째 단계 셋째 고침 보고의 질문이다. 지금 도구가 하는 대로 적는다.
    - 상수 바이트 거리의 주소 계산(셋째 고침, `((uint8 *)&G)[72]` 를 그 바이트가 든 멤버에 놓음)은 구현한 대로 둔다(Q-A). CS 의 facts 경로 열두 곳이 이것으로 바뀌었다(3.12 절).
    - G3 의 버퍼는 서식 함수를 부르는 함수 자신의 지역 객체만이다. 모듈 안에서 호출한 쪽의 지역 객체를 매개변수로 넘겨받은 버퍼(`cfe_sb_priv.c:769` 의 `Message`. `:779` 에서 넘기고 `:786` 에서 찍는다)는 받지 않는다.
    - 상수 `memset` 은 메시지 크기 칸의 쓰는 이로 받지 않는다. 요약은 쓰기의 범위를 적지 않아 `CFE_SB_TimeStampMsg` 가 크기 칸을 쓰지 않는다는 것을 보이지 못한다.
    - 저장된 값이 모두 상수 주소인 칸(CS 표의 행 포인터)에서 읽은 포인터를 거친 쓰기와 읽기도 놓지 못한 것으로 본다. 그 값을 먼저 풀고 G1 과 놓지 못한 쓰기를 나머지에만 쓰는 일은 하지 않는다.
    - `CFE_SB_TransmitMsg` 의 트랜잭션이 `MsgPtr` 을 사건 글에만 쓴다는 것을 모델에 적지 않았다(`cfe_sb_priv.c:545-547`).
    - `CFE_TBL_Load` 의 복사 길이를 그 핸들로 등록한 크기로 보지 않는다.
    - `CFE_ES_CalculateCRC` 의 데이터 인자를 모델에 읽기만 하는 인자로 적지 않았다(그래서 `cs_compute.c:796` 의 쓰기가 놓지 못한 쓰기로 남는다).
    - 모델의 크기 인자(G5)를 호출에서 모르면 멤버 범위 가정을 쓰지 않는다.
    - 확인받지 않은 해석: 부동소수는 좁은 값으로 본다. C 의 변환으로 포인터보다 좁게 자른 정수는 주소를 나르지 않는다고 본다. 공용체나 패스가 만든 조각은 나른다고 본다.
    - 포인터만큼 넓은 정수를 C 의 변환으로 `double` 로 바꾼 값은 주소를 나른다고 본다.
    - 멤버 안에서 시작한 길이를 모르는 복사·채움은 멤버를 넘을 수 있다고 본다(`length_not_known`).
    - 서식 함수로 채운 버퍼를 찍기 함수의 서식 자리에 그대로 넘기는 것(서식 없는 글로 찍음)은 받지 않는다. 그 버퍼에 `%` 가 쓰일 수 없을 때 받을지는 정하지 않았다.
    - 마감 고침의 "끝 다음 멤버"는 상수 거리만 본다. 어떻게 만든 주소인지(`&G.Tbl[N]` 인지 `&G.m` 인지)는 보지 않으므로 담긴 멤버 시작의 주소마다 앞 멤버도 센다(3.12 절).
    - 비트 필드는 그 읽기가 거친 포인터의 디버그 형으로만 찾는다. 식 안의 형 변환만 거친 비트 필드 읽기는 저장 단위의 너비로 센다(3.10 절).
    - 놓지 못하게 된 보기(변수의 선언된 형과 맞지 않는 보기를 변수 첨자로 읽은 것)에도 C 의 형 규칙을 쓴다. 고치기 전에 행에 잘못 놓여 겹친다고 보던 16 비트 이상의 정수 읽기가 이제 처리기 주소를 읽지 않는다고 보여 묶일 수 있다. 같은 읽기를 상수 첨자로 하면 놓여서 규칙을 쓰지 않는다. 규칙을 놓지 못한 읽기에만 쓰는 데서 오는 정밀도 질문(아래 가정)의 한 경우이고, 규칙의 글대로 둔다(PI 결정, 점검 답 H2. 3.12 절 "맞지 않는 보기"). 개발 대상과 C1 의 두 빌드에서는 그런 보기가 없다(`views_not_reconciled` 0).
    - 배열 끝 다음의 주소(`&G.Tbl[2]`)를 코드가 빌드에 없는 다른 모듈의 함수에 바로 넘기면 멤버 범위 가정은 다음 멤버에 적용한다(열린 한계로 둔다. PI 결정, 점검 답 H3). 그 함수가 한 원소 뒤로 걸어 표에 쓰는 것은 덮지 않고, 표를 거치는 호출이 묶일 수 있다(검증에서 찾음. 고치기 전에도 같았다. 코드가 빌드에 있는 함수면 요약이 멤버 밖에 닿는 것을 보여 적용하지 않는다). 마감 고침의 끝 다음 규칙은 메모리에 담긴 주소에만 쓴다. 넘긴 주소에도 쓰면 첫 멤버가 아닌 멤버의 주소를 넘기는 호출마다 앞 멤버가 더해지고, 어떻게 만든 주소인지(`&A[N]`)를 남기려면 주소를 다시 놓기 전에 적어 두어야 한다. 개발 대상의 기본 규칙에서 가정을 적용한 12 곳과 C1 의 5 곳은 모두 변수의 시작(멤버 0)을 넘기므로 이것에 닿지 않는다.
    - 바이트 거리로 움직인 담긴 주소(3.12 절, 점검 답 H1)는 객체를 모르는 포인터 모두에 쓴다. PI 의 답은 메모리에서 읽은 포인터만 말했다. 정수에서 만든 포인터나 다른 모듈에서 온 포인터도 같은 까닭으로 넣었다(보수적인 쪽). lead 가 이 범위를 그대로 두기로 정했다. 처음 재었을 때(움직인 포인터의 저장과 멤버 범위 가정에 쓰기 전) 개발 대상과 C1 에서 출력은 어느 쪽이든 같았다. 지금 규칙에서 좁힌 쪽은 재지 않았다.
    - 메모리, 매개변수, 호출의 결과에서 온 포인터만큼 넓은 정수는 모두 포인터의 정수일 수 있다고 본다(3.12 절). 모듈이 포인터를 정수로 바꾸어 저장할 때만 그렇게 보던 관문은 건전하지 않아 뺐다(lead 결정). 비용은 수뿐이다. `moved_by_bytes` 는 개발 대상 685 → 809, C1 의 빌드마다 646 → 658 이다. 사건, 관계, 같은 행위자, 제공되지 않은 것은 바이트까지 같다.
    - 움직인 포인터의 저장(3.12 절)에서 보지 못하는 것: 다른 모듈의 코드가 움직여 메모리에 둔 포인터(추출은 모듈마다 따로다), 포인터보다 좁은 정수로 자른 뒤 다시 넓힌 것.
    - 표 꼴의 한계(점검 답 H7, 감사의 합성 사례 25 개에서 찾음). 놓치는 것이 아니라 묶지 못하거나 덜 정밀한 것이다. 지금 동작을 fixture 로 고정했다(`zs_shape.c`, `zs_table.c`, 시험 `ShapeLimitTests`, 7 절).
      - 행의 이름이 행 안의 배열(`char Name[24]`)이고 처리기가 `W->Name` 을 다른 모듈의 함수에 넘기면 묶지 않는다. 처리기 자신의 매개변수가 묶음이 정해지기 전에는 놓이지 않아, 처리기 주소가 샌 것이 된다(`a pointer passed to another module is not placed`). `strncpy` 로 넘겨도 같다. CS 는 이름이 `const char *` 라서(`cs_table_processing.h:48-49`) 이 조건을 피한다.
      - 행 고정은 같은 첨자로 행을 통째로 복사하는 것과 포인터·카운터가 나란히 걷는 것에서만 된다. 행 포인터만 앞으로 옮기는 루프(`*W = INIT[W - Tbl]`), 다른 형의 원본에서 필드마다 하는 복사, 행 대신 행 번호를 넘기는 처리기는 묶지만 고정하지 않는다. 그래서 처리기마다 모든 행의 이름을 `may` 로 받는다.
      - 표를 채우는 모듈과 표를 거쳐 부르는 모듈이 다르면 묶지 않는다(`value_not_a_function`). 추출이 모듈마다 따로이기 때문이다.
      - 행의 포인터 멤버 주소(`&W->Addr`)를 받는 API 의 코드가 빌드에 없으면 묶지 않는다(멤버 범위 가정을 쓰지 않음: `the member may hold pointers and the callee's code is not in the build`). 시작 항목이 없는 모듈의 처리기는 행위자가 없다(`follow_resolved_indirect_calls` 가 `true` 일 때만 생긴다, 4 절). 이 둘은 fixture 로 고정하지 않았다(감사의 합성 사례로만 확인).
      - `strncpy` 로 옮긴 이름에는 키 `'0'`(`may`)이 붙는다. 정적 행의 0 초기값을 쓰기의 순서와 상관없이 읽은 것이다. CS 작업 전부터 있던 것이다.
      - CS 의 fixture(`r_*`–`z_*`, `zc_*`)는 모두 CS 의 래퍼 꼴(`const char *` 이름, 행을 받는 처리기)이다. 위의 꼴은 `zs_*` 만 본다.
- 가정(C 의 형 규칙, 모든 모듈에 같이 쓴다, PI 결정 G1): 객체에 저장된 값은 호환되는 형이나 문자형의 lvalue 로만 읽는다(C11 6.5p7). 그래서 포인터로 선언된 칸(공용체 밖)의 바이트는 포인터나 문자(8 비트) 형의 읽기만 주소로 읽는다. 함수 주소가 새는가의 판정(3.12 절)에서 놓지 못한 읽기가 C 의 읽기이고 16 비트 이상의 정수나 부동소수이면(구조체·벡터면 원소가 모두 그런 것) 그런 칸에 담긴 주소를 읽지 않는다고 본다. 비트 필드의 저장 단위를 읽는 것(디버그 형으로 찾은 것)은 너비와 상관없이 문자 읽기로 본다(PI 결정 Q-B 의 보수적인 쪽, 3.10 절). 메모리에서 읽은 포인터를 거친 포인터 읽기도 담긴 주소를 읽을 수 있다(3.12 절, CS 작업 마감 고침). 객체 전체를 바이트 첨자로 걷는 읽기도 그 객체 안에서 놓지 못한 읽기다(3.10 절). 바이트 복사(`memcpy`, `memmove`, `strncpy`, 8 비트 읽기·쓰기의 루프, 구조체 복사)는 그대로 주소를 나른다. C 의 읽기는 -O0 의 clang 이 원천의 읽기로 낸 `load` 이고, 추출기는 자기 패스를 돌리기 전에 그것을 표시한다(`resdep.c_read`). 패스(SROA)가 `memcpy`·구조체 복사를 바꾸어 만든 읽기와 구조체를 레지스터로 넘기는 읽기(`noundef` 없는 인자)는 복사로 보아 규칙을 쓰지 않는다(`type_rule.copies`). 뒤의 것을 빼는 것은 C 의 규칙이 아니라 clang 이 x86-64 ABI 에 맞추어 호출을 낮추는 방식(작은 구조체를 레지스터로 넘김)을 따른 것이다. 공용체는 변수의 디버그 형으로 찾는다. 이 규칙은 분석이 놓지 못한 읽기에만 쓰므로, 더 정밀한 분석이면 놓을 수 있는 읽기(값이 모두 상수 주소인 칸에서 읽은 포인터를 거친 읽기, 변수의 선언된 형과 맞지 않는 보기를 변수 첨자로 읽은 것. 3.12 절)에도 쓰인다. 그 읽기를 놓으면 담는 칸 위의 읽기로 보아 규칙을 쓰지 않는다(정밀도가 낮을수록 덜 보수적일 수 있다. 질문으로 남김). 근거는 C 표준이다(C11 6.5p7. 빌드는 `-std=c99` 이고 C99 6.5p7 도 같은 규칙이다). 컴파일러가 이 규칙에 기대는지는 근거로 삼지 않는다. 이 가정은 `run.json` 의 `assumptions`(`c_type_rule_for_reads_not_placed`)와 `report.md` 의 "Assumptions" 에 적는다. 기댄 읽기의 수와 위치는 `run.json` 의 `type_rule`(쓰는 색인 `reads`·`sites`, 버린 색인 `discarded_pass_reads`·`discarded_pass_sites`, 복사여서 쓰지 않은 것 `copies`·`copy_sites`·`discarded_pass_copies`·`discarded_pass_copy_sites`)과 `extract_run.json` 의 `type_rule` 에 있다. 개발 대상에서 쓰는 색인이 기댄 읽기는 0 이고, 버린 색인(CS)이 기댄 읽기는 셋째 단계 끝에 31 곳이었다(모두 16 비트 이상의 필드 읽기. 복사는 0). CS 작업 마감 고침 뒤에는 버린 색인의 판정이 그 읽기에 닿기 전에 끝나(`:252` 가 묶이지 않음, 위) 둘 다 0 이다. 출력은 바뀌지 않았다.
- 가정(빌드의 닫힌 세계는 실행 중에 이름으로 찾는 것을 보지 못한다, 모든 모듈에 같이 쓴다): 빌드의 다른 모듈이 정의하지도 참조하지도 않고 빌드의 문자열과 시작 스크립트도 이름을 적지 않은 외부 기호는 그 모듈 안의 것으로 본다(3.12 절). 빌드 밖의 자료에서 온 이름으로 실행 중에 찾는 것(지상 명령이 준 기호 이름을 `OS_SymbolLookup` 으로 찾아 그 주소를 읽고 쓰는 것. MM 의 `mm_utils.c:525`, MD 의 `md_utils.c:214`)은 보지 못한다. 그렇게 하면 어느 외부 전역이나 함수에도 닿을 수 있다(예: `CS_AppData`). 분석은 그런 일이 없다고 본다. 해소기가 매개변수에 쓰는 닫힌 세계도 같은 가정이다. 이 가정은 `run.json` 의 `assumptions`(`closed_world_does_not_see_names_looked_up_at_run_time`)와 `report.md` 의 "Assumptions" 에 적고, 그것이 정한 것의 수와 이름은 `run.json` 의 `closed_world`(`treated_as_internal`, `decided_by_it`)에 있다.
- 주소에서의 적재: 키를 읽은 테이블을 같은 모듈의 적재 호출이 주소에서도 적재하면(모델에서 `what` 이 매개변수 `load_source_type_whats` 인 인자가 그 인자의 `values.address` 값을 가짐. `CFE_TBL_Load` 의 `CFE_TBL_SRC_ADDRESS`), 사건의 `resource.other_load_paths` 에 그 호출을 적는다(`call`, `api`, `loc`, `source: "address"`, `table`). 관계의 `evidence` 에도 옮긴다. 근거일 뿐 키 대안으로 더하지 않는다. 개발 대상에서 이런 적재는 CS 의 `cs_table_processing.c:832` 하나다(메모리의 기본 정의 표에서 적재). 그런 사건의 수는 `run.json` 의 `stats.events_with_other_load_paths`.
- 기본 이미지가 없는 테이블: 그 주소에서 읽은 값은 풀지 못한 것으로 남고 까닭은 `no default table image named <이름>` 이다. 테이블의 내용은 기본 이미지뿐이다(PI 결정). 프로그램이 그 주소로 쓴 것(`store`, `copy_from`, `fmt`, `bounded_string`)을 테이블의 내용으로 보지 않는다(점검 답 H4. 첫 단계(`26684b2`)에서 들어온 그 조항과 수 `tables_without_default_image_filled_by_program` 을 뺐다. 개발 대상과 C1 에서 0 번 쓰였으므로 출력은 바뀌지 않았다). 읽은 위치 자신의 쓰기는 전과 같이 그 위치의 값이다(그래서 키가 나와도 테이블의 까닭이 `unresolved_parts` 에 남는다).
- 메시지 ID: IR 에 접힌 정수 값으로 맞춘다.
- 핸들·ID: `api_out` 으로 그 값을 써 준 API 호출의 자원을 물려받는다.
- 풀지 못한 키는 `resolution: unknown` 과 까닭을 남긴다. 버리지 않는다. 대안이 모두 빈 문자열이나 0 이라 빠진 키는 풀지 못한 것이 아니라 비어 있는 것이므로 까닭을 `empty key` 로 따로 적는다(3.10 절 "이름이 빈 행").
- 연결로 닿는 키: 수신은 파이프로 받는다. 그 파이프에 구독된 메시지 ID 들(모델 `links.subscription`)이 수신의 키 대안이 된다.
- 약한 쓰기: 추출기가 `maybe_enclosing` 으로 적은 쓰기는, 같은 위치를 API 의 out 인자가 정확히 쓴 것이 있으면 뺀다(매개변수 `weak_sources`, 뺀 수를 센다).
- 한 호출 지점이 돌려준 버퍼(예: `CFE_SB_AllocateMessageBuffer`)는 그 지점을 위치로 삼아 `CFE_MSG_Init` 의 묶음과 잇는다.
- 이름 주소의 경로가 테이블 행에서 끝나면 첫 멤버로 내려간다(3.9 의 0 오프셋 규칙).

## 6. 기준선

| 기준선 | 방법 |
|---|---|
| Call Graph | 모듈 사이의 직접 호출과 전역 참조 |
| API 문자열 검색 | 소스에서 같은 API 종류의 호출을 찾아 문자열·매크로 이름이 같은 것끼리 잇기 |
| SB 그래프 | 소스의 구독·송신 호출에 적힌 메시지 ID 매크로로 만든 발행–구독 그래프 |

기준선은 도구의 출력을 쓰지 않고 만든다. 비교는 관계 단위(제공 지점, 자원 키, 사용 지점)로 한다.

## 7. 시험

- `tool/tests/extract/fixtures/` 의 작은 C 파일을 그 자리에서 IR 로 만들어 기대 출력(`tool/tests/extract/expected/`)과 맞춘다. 보고서의 예(테이블 등록·공유, 함수 경계를 넘는 큐 이름, 별칭·ID 흐름·성공 경로 분기)를 그대로 fixture 로 둔다.
- 두 fixture 는 추출기의 facts 를 Pass 4–5 까지 넣어 본다: 조회를 둘러싼 루프(`m_loops_lookup.c`, `LoopReadingTests`)와 복사한 값의 카운트다운(`n_countdown.c`, `CountdownTests`). 손으로 만든 facts 만으로는 추출기가 실제로 내는 꼴(끝난 루프의 조건, 다른 위치를 거친 순환)을 놓치기 때문이다.
- 받는 쪽이 고르는 콜백의 행 고정, 닫힌 세계, 멤버 범위 가정, 쓴 호출의 키는 다음으로 본다. `v_receiver_pin.c`(행 복사로 처리기와 이름을 받은 표: 처리기마다 자기 행, 두 행이 같은 처리기면 두 행), `w_receiver_refuse.c`(포인터와 계수기의 시작이 다름, 실행 시점 두 값으로 고른 행, 알 수 없는 행에 처리기를 저장: 묶되 고정하지 않고 까닭을 셈), `x_receiver_outside.c`(다른 모듈이 부를 수 있는 분배 함수: 두 규칙 모두 묶지 않음), `y_closed_*.c`(모듈 둘의 빌드: 다른 모듈이 참조하지 않으면 묶고 고정, 분배 함수나 표를 참조하면 전과 같음, 목록에 없는 모듈은 모름), `z_member_*.c`(첫 멤버로 접힌 머리말과 다른 멤버를 다른 모듈에 넘김: 적용, 변수 전체를 넘김: 적용하지 않음, 멤버에서 변수로 되돌아가는 함수: 위반), `v_receiver_key.c`(고정된 행의 핸들을 쓴 등록의 키가 그 행의 이름이고 Pass 4 가 그 행의 테이블만 냄). `run.json` 의 합은 `tool/tests/resdep/test_table_contents.py` 가 본다.
- 검토에서 나온 꼴: `y_closed_taken.c`·`y_closed_taken_static.c` 와 `y_closed_keeper.c`(주소가 다른 모듈로 간 분배 함수: 묶지 않음, 같아지지 않은 묶음의 수), `y_closed_named.c`(분배 함수의 이름을 문자열로 적은 모듈, 그리고 `names_outside_bitcode`: 내부로 보지 않음), `v_receiver_same_row.c`(`T[i].Fn(&T[i])`: 고정), `w_receiver_unshown.c`(`T[i].Fn(&T[j])`: 고정하지 않고 셈), `z_reach_v1.c`–`v10.c`, `v12.c`(카운터의 주소에서 표로 되돌아가는 열한 꼴: 저장, 정수, 실행 시점 거리, 함수 포인터, 바이트 루프, 셋째 모듈, 멤버 밖 첨자, `strncpy` 가 돌려준 포인터, 다른 포인터와의 차로 다시 만든 주소, 코드가 빌드에 없는 함수에 넘김, 매개변수와 다른 포인터를 고르는 select 와의 차. 기본 규칙에서 적용하지 않거나 위반, 묶지 않음. `applied` 에서는 보인 접근인 셋째 모듈 꼴과 `strncpy` 꼴만 막음. `v11.c` 는 매개변수에서 나온 두 포인터의 차로, 적용하고 묶음), `z_member_kept.c`(주소가 지역 배열에 담긴 멤버는 범위를 모르는 쓰기를 그대로 둠, 호출의 주소 둘을 따로 셈. `z_member_kept_distance.c` 는 다른 전역과의 차를 담은 변수, `z_member_kept_mixed.c` 는 그 변수의 멤버와 다른 전역을 고르는 select 와의 차, `z_member_kept_param.c` 는 한 호출에서 그 변수의 멤버를, 다른 호출에서 다른 전역을 받는 매개변수와의 차, `z_member_kept_handler.c` 는 주소가 다른 모듈로 간 함수의 매개변수와의 차(묶음을 다시 정함): 모두 그 변수에는 가정을 쓰지 않음), `z_member_refine1.c`–`10.c`(정적 칸에 담긴 카운터 주소를 다시 읽어 넘김: 묶음, 처리기 표의 주소를 담아 넘김: 샘, 다른 모듈이 부르는 함수가 돌려준 주소: 샘, 다른 모듈이 보는 전역과 표의 차를 그 모듈에 넘김(`z_member_rebuild.c`): 샘, 표 안의 두 포인터의 차를 넘김: 묶음, 표의 시작과 그 전역을 고르는 select 와의 차, 그 select 를 정적 칸에 담았다가 다시 읽은 것과의 차, 한 호출에서 표의 시작을, 다른 호출에서 그 전역을 받는 매개변수와의 차: 샘. 처리기가 자기 행과 표의 시작의 차를 넘김: 묶인 호출의 인자로 따라가 묶음. 처리기 하나의 주소가 다른 모듈로도 감: 묶지 않고 묶음을 다시 정함, 쓰는 색인에서 주소가 샌 함수와 까닭을 적음. `z_member_refine11.c` 는 9 에 요약이 완전하지 않은 다른 모듈 함수(`TouchSome`)에 카운터를 넘김을 더한 것: 처리기를 행으로 본 색인에서 그 호출로 샘, 묶음을 다시 정한 쓰는 색인에서는 거리로 먼저 샘, 그 거절은 `member_extent.discarded_pass` 에만 남음), `z_load_v1.c`–`v46.c`(멤버 `Self` 가 같은 객체의 카운터 주소를 담음. 적용하지 않음, 묶지 않음: 그 포인터를 읽어 표로 가는 피호출 함수에 `Self` 를 넘김(v1), 다른 정적 객체의 멤버에 담아 그 멤버를 넘김(v2), 코드가 빌드에 없는 함수에 `Self` 를 넘김(v4), `Self` 의 바이트를 `memcpy` 로 복사해 따라감(v6), `Self` 의 값을 정수로 읽어 둠(v8), 모듈이 `Bytes` 에 둔 포인터의 바이트를 정수로 읽어 둠(v10), 읽은 포인터로 처리기를 읽음(v11), 읽은 정수를 다시 포인터로 바꿈(v12), 읽은 포인터를 자기 모듈의 쓰는 함수에 넘김(v13), 돌려줌(v15), `strncpy` 로 복사해 나감(v16), 코드가 빌드에 없는 함수에 포인터가 있는 구조체 `Box`(v17)나 포인터를 둔 `Bytes`(v18)를 넘김, 벡터(v19)나 구조체 값(v20)의 원소로 읽은 포인터로 씀, 포인터가 든 구조체 값을 통째로 둠(v21)(`z_load_ir.ll`, C 빌드가 내지 않는 IR), 카운터 주소를 담은 상수 포인터(v22)나 상수 표의 행(v23)에서 `Bytes` 로 복사하고 피호출 함수가 그 바이트를 정수로 읽어 둠, 모르는 행에서 복사하고 코드가 빌드에 없는 함수에 넘김(v24), 그 주소를 담은 지역 변수(v28), 상수 포인터(v29), 정적 객체의 포인터 멤버(v31)의 바이트를 루프로 `Bytes` 에 복사함, 모듈이 그 지역 변수의 바이트를 다른 모듈에 넘김(v32: 샘), 다른 모듈이 정의한 전역에 바이트로 복사함(v35: 샘), 처리기가 자기 행보다 8 바이트 앞(`Self`)의 바이트를 찍음(v34: 샘. 처리기의 매개변수는 표로 부르는 호출의 인자, 곧 표의 행으로 놓음). 대조(적용, 묶고 고정): 읽은 포인터를 비교만 함(v3), 코드가 빌드에 없는 함수에 포인터 없는 카운터를 넘김(v5), 읽은 포인터를 정수로 찍기만 함(v7), 카운터의 값을 읽어 둠(v9), 읽은 포인터를 찍기만 하는 자기 모듈 함수에 넘김(v14: 그 위치가 `print_only` 에 남음), 상수 표에서 포인터가 없는 행을 복사함(v25), `Self` 의 바이트를 정수로 읽어 찍기만 함(v26: `Self` 가 포인터를 담을 수 있으므로 그 읽기가 `print_only` 에 남음), 카운터의 값을 찍기만 함(v27: 남지 않음), 정적 객체의 포인터가 아닌 멤버의 바이트를 루프로 복사함(v30), 처리기가 자기 행의 바이트를 찍음(v33). 처리기 주소 자체를 포인터 아닌 값으로 읽어 나름(묶지 않음): 표 칸의 바이트를 루프로(v36), 정수 하나로(v37), 상수 표에서(v38), 정수 지역 변수로 `memcpy` 해서(v39), `double` 로(v43) `Bytes` 에 옮기고 피호출 함수가 정수로 읽어 둠(적용은 하나 멤버가 주소를 담을 수 있어 샘), 아래 절반을 카운터에 둠(v40), 지역 버퍼에 옮겨 다른 모듈에 넘김(v41), 정수로 읽어 다른 모듈이 정의한 `Stash` 에 저장함(v42: 멤버를 넘기지 않음), 아래 절반을 놓지 못하는 첨자로 카운터에 바이트씩 옮김(v46: 담은 객체 어디에나 있을 수 있음). 대조(적용, 묶고 고정): 이름 포인터의 바이트(v44)나 카운터(v45)를 `Bytes` 에 옮김. 첫 고치기 전의 추출기는 v8, v10, v19 를 묶고 v14 의 위치를 적지 않았다. 둘째 고치기 전의 추출기는 v22–v24, v28, v29, v31, v32, v34, v35 를 묶고 v26 의 위치를 적지 않았다. 셋째 고치기 전의 추출기는 v36–v43, v46 을 묶었다), `z_print_v1.c`–`v19.c`(받은 주소를 정수로 바꾸는 피호출 함수. `CFE_EVS_SendEvent` 의 가변 인자로만 찍음(v1), 형 변환 뒤 찍음(v2), 폭 인자 뒤 정수 변환으로 찍음(v10), 찍기만 하는 자기 모듈 함수에 넘김(v12), 앞의 `double` 을 `%f` 가 받음(v17), 앞의 `long double` 을 `%Lf` 가 받음(v19): 요약이 완전하고 위치를 적음, 적용, 묶음. 찍고 비교도 함(v3), 서식 앞 인자로 넘김(v4), `snprintf` 로 버퍼에 씀(v5), 산술 뒤 찍음(v6), 피호출 함수의 모듈이 같은 이름의 자기 함수를 가짐(v11, `z_print_shadow.c`): `converted to an integer`. `%n`(v7), `%s`(v8), 상수가 아닌 서식(v9), 위치 인자(v13), 그 인자를 찍는 변환이 없음(v14), 앞에 `%m`(v15), 앞의 `%n` 자리에 `double`(v16), 앞의 `%Lf` 자리에 `__float128`(v18): `converted to an integer printed with <까닭>`, `print_refused` 에 위치. 모두 적용하지 않음, 묶지 않음. 첫 고치기 전의 추출기는 v7–v9, v11, v13, v14 를, 둘째 고치기 전의 추출기는 v15, v16 을, 셋째 고치기 전의 추출기는 v18 을 묶었다. 찍기 함수 목록을 주지 않으면 v1 도 `converted to an integer`). 이 fixture 의 찍기 함수 목록은 `apis_fixture.json` 의 `print_functions` 다. `z_member_deep.c` 는 형 깊이 32 보다 깊게 겹친 형의 멤버를 코드가 빌드에 없는 함수에 넘김: 포인터를 담을 수 있다고 보고 `params.limits` 의 `hits.pointer_type_depth` 에 셈, 적용하지 않음, 묶지 않음. `RunTargetTests` 는 `run_target.py` 가 기호 목록 단계에 `--apis` 를 넘기는지와 `print_only_conversions`·`reach_limits` 의 합을 본다. 모델 쪽은 `tool/tests/resdep/test_model.py` 의 `PrintFunctionsTest`(`model apis` 가 `print_functions` 를 내보냄, `format` 검사, `check_model.py` 가 그 함수 이름의 원형에 붙은 `OS_PRINTF` 를 봄)다.
- CS 후속 셋째 단계(PI 결정 G1–G6)의 규칙은 `zc_*.c` 로 본다. 모듈 `zcb`(`zc_base.c`, `zc_v1.c`–`zc_v58.c`. `zc_v11.c`, `zc_v52.c` 는 없다)와 `zc_callee.c`, `zc_strong.c`, `zc_sb.c` 의 빌드다(시험 `test_nested_callee_replaceable`, `test_parameter_cut_not_placed`, `test_print_argument_in_memory`, `test_pointer_wide_integers`, `test_writes_not_placed`, `test_model_extent_size`, `test_type_rule_reads_not_placed`, `test_message_size`, `test_print_into_buffer`, `test_row_pin_callee_field_first`(`zc_fnfirst.c`)). 안쪽 피호출 함수가 weak 이거나 두 모듈이 정의함(v1–v3, 대조 v4), 깊이 한계로 잘린 매개변수를 거친 바이트 읽기(v5), 메모리로 넘긴 구조체 뒤의 찍기(v6, 대조 v7), 포인터만큼 넓은 정수·좁은 정수·공용체의 좁은 정수를 넘김(v8–v10), 놓지 못한 쓰기(v12, v13, v15. 대조 v14, v16), 모델의 크기 인자(v17–v19), 놓지 못한 16 비트·8 비트 읽기(v20–v23), 메시지 크기(v24–v29), 버퍼로 서식화(v30–v34). 각 시험은 이 단계 전의 추출기에서 실패한다. `apis_fixture.json` 에 `CFE_MSG_Init` 의 `extent_arg`, `message_size`(복사 위치 `fixtures/zc_sb.c:33`), `format_functions`, `read_only_functions` 를 더했다. `z_load_callee.c` 의 `StashBytes` 는 바이트를 하나씩 읽어 두도록 바꾸었다(G4 로 64 비트 정수 읽기는 늘 요약이 완전하지 않게 되므로, 그 시험들이 보던 "멤버가 포인터를 담는가"를 계속 보려고). 모델 쪽은 `tool/tests/resdep/test_model.py` 의 `SizesAndFormatsTest` 다(메시지 머리말의 크기 칸 자리, `size_offset`, `field_max` 를 인용한 머리 파일과 원천 줄에서 읽어 견주는 것 포함).
- 셋째 단계의 검토·검증에서 찾은 것의 고침은 `zc_v35.c`–`zc_v58.c`, `zc_union_v1.c`–`v3.c`(모듈 `zcu`), `zc_sb2.c` 로 본다(시험 `test_copies_are_not_reads`, `test_writes_not_placed_found`, `test_escape_through_code_not_shown`, `test_message_size_not_shown`, `test_type_rule_union`, 그리고 `test_model_extent_size` 에 v19, v46, v47). 놓지 못한 읽기가 `memcpy` 로 정수에 옮긴 것(v35), 구조체 복사(v36), 레지스터로 넘긴 문자 구조체(v37)이면 규칙을 쓰지 않음(묶지 않음, `type_rule.copies`). 피호출 함수가 `Self` 의 반쪽을 `memcpy`(v38)나 구조체 복사(v39)로 옮겨 넘김, 공용체인 지역 객체에 주소를 두고 반쪽을 넘김(v40): 적용하지 않음. 매개변수를 거친 놓지 못한 첨자의 쓰기(v41), 깊이 한계보다 긴 호출 사슬을 거친 상수 자리의 쓰기(v42), 객체 전체를 바이트 첨자로 걷는 쓰기(v43), 행의 주소를 담아 둔 채 정수에서 만든 포인터를 다른 모듈 함수에 줌(v44, 대조 v45: 담아 두지 않음, 묶음): 묶지 않음. 크기를 부호 없는 값으로 견줌(v46), 변수 첨자 주소의 마지막 원소에서 견줌(v47), 크기를 모름(v19): 적용하지 않음. 행을 weak 인 모듈 함수(v48)나 다른 모듈도 정의하는 함수(v49)에 넘김: 샘(대조 v50: 정적 함수). 깊이 한계보다 긴 외부 함수 사슬로 행을 코드 없는 함수에 넘김(v51): 넘긴 포인터를 놓지 못해 샘. 메시지 크기를 보이지 못함: 메시지 안의 주소를 담아 둠(v53), 다른 자리의 `CFE_MSG_Init`(v54), 머리말보다 작은 크기(v55), 초기값의 크기 칸 263(v56, 멤버 밖), 지역 객체의 주소를 그 함수가 저장(v57), 지역 객체를 바이트를 복사해 나가는 함수에 줌(v58), 모델의 `sites` 에 없는 복사(`zc_sb2.c`). 공용체 안의 처리기 칸(`zc_union_v1`: 다른 멤버로 초기화해 IR 형에 이름이 없음, v2: 이름 있는 공용체)에서는 형 규칙을 쓰지 않음(대조 v3). 새 시험 가운데 `test_message_size_not_shown` 은 이미 있던 조건을 덮는 것(돌연변이 시험에서 살아남은 조건)이라 고치기 전의 추출기에서도 통과하고, 나머지는 고치기 전의 추출기에서 실패한다. `test_writes_not_placed` 의 v12–v16 기대값은 그대로다.
- 셋째 단계의 둘째 검증에서 찾은 것의 고침은 `zc_v59.c`–`zc_v79.c` 로 본다(시험 `test_writes_through_loaded_pointers`, `test_byte_steps_through_calls`, `test_byte_step_reads`, `test_writes_past_the_member`, `test_pieces_of_pointer_wide_integers`. 모두 고치기 전의 추출기에서 실패한다). 행의 주소를 정적 포인터에 담고 그것으로 처리기 칸의 바이트를 씀(v59), 셋째 처리기를 씀(v60): 묶지 않음(대조 v61: 다른 객체를 가리키는 담긴 포인터로 씀, `AppData` 의 주소는 담지 않음: 묶음). 객체 전체를 걷는 바이트 첨자를 모듈 함수가 돌려줌(v62), 호출한 쪽이 걸어서 매개변수로 넘김(v63), 루프가 바이트 포인터를 앞으로 옮김(v73): 묶지 않음. 객체 전체를 바이트 첨자로 걷는 8 비트 읽기를 다른 모듈의 메모리에 둠(v64, 루프의 바이트 포인터로 v74), 포인터를 그렇게 읽음(v65), `Self` 에서 멤버를 넘어 0 행의 처리기까지 32 바이트를 읽음(v77): 샘, 묶지 않음(대조 v66: 상수 자리의 바이트, v67: 16 비트 읽기는 형 규칙으로 묶고 그 읽기를 적음). `Count` 에서 64 바이트를 채워 표까지 씀(v75), `Count` 에 길이를 모르는 복사(v78): 묶지 않음(대조 v76: 첫 행으로 표 전체를 복사함, 묶음. v79: 다른 객체의 멤버에 길이를 모르는 복사, 묶고 셈). 피호출 함수가 `Self` 를 포인터만큼 넓은 정수로 읽어 공용체로 `double`(v68), 32 비트 반쪽의 벡터(v69), 바이트 배열(v70)로 다시 읽어 넘김: 적용하지 않음. C 의 자리 옮김·자르기로 만든 반쪽(v71): 적용, 묶음. C 의 변환으로 만든 `double`(v72): 적용하지 않음. `z_member_refine2.c` 의 기대값을 바꾸었다: 정적 칸에서 다시 읽은 표의 주소를 다른 모듈 함수에 주는 것이 이제 메모리에서 읽은 포인터를 거친 놓지 못한 쓰기라서 그 호출은 `writes_not_placed` 로 풀리지 않고, 그래서 대상의 샘(`address_escapes`)은 세지 않는다(묶지 않는 것은 같다).
- 셋째 단계의 셋째 검증에서 찾은 것의 고침은 `zc_v80.c`–`zc_v87.c` 와 `zc_held.c`(`zc_v90.c`–`zc_v93.c`, 모듈 `zcb`) 로 본다(시험 `test_constant_byte_distances_past_the_first_array`, `test_index_outside_its_array`, `test_pointer_read_where_held_not_placed`. 모두 고치기 전의 추출기에서 실패한다). `AppData` 의 시작에서 첫 바이트 배열(`Pkt.Hdr`)을 넘는 상수 바이트 거리로 행 1 처리기 칸의 바이트를 씀(v80), 다른 모듈의 메모리로 읽음(v81): 묶지 않음. 같은 거리로 셋째 처리기를 저장(v82): 셋 모두 묶고 셋째는 행 1 에 고정. 다음 멤버 배열의 음수 상수 첨자(v83): 묶지 않음. 정적 포인터의 초기값에 둔 행 1 의 주소로 `Name` 을 씀(v84: 담긴 멤버가 표, 묶지 않음. facts 에는 그 주소가 `[{field 4}, {index 1}]`). 변수 바이트 첨자로 `AppData` 를 걷는 주소를 담고 그것으로 씀(v85): 묶지 않음. 변수 행 뒤 한 원소 보기의 배열 밖 상수 첨자로 씀(v86: `index_outside_array`, 묶지 않음), 대상을 읽음(v87: `target_read_outside_array`). `zc_held.c`: 놓지 못한 칸에 `HandC` 의 주소를 담고(v90: 변수 바이트 첨자, v91: 배열 밖 상수 첨자) 표에서 변수 행의 포인터를 읽어 다른 모듈의 메모리에 두면 다른 객체로 부르는 호출을 묶지 않음. 대조: 놓인 칸(v92: 묶지 않음), 다시 읽지 않음(v93: 묶음).
- CS 작업 마감 고침은 `zc_close.c`(`zc_v100.c`–`zc_v134.c`, 모듈 `zcb`)와 `zc_bits_callee.c`(모듈 `zcbits`)로 본다(시험 `test_views_not_reconciled`, `test_view_read_not_placed_relies_on_type_rule`, `test_kept_address_one_past_the_end`, `test_pointer_read_through_loaded_pointer`, `test_bit_field_reads_are_character_reads`. 모두 고치기 전의 추출기에서 실패한다). 행 1 의 처리기를 `Count` 위에 놓은 `{pad[8]; 행}` 보기의 원소 1 로 씀(v100), 그 보기를 `AppData` 에서의 바이트 거리에 놓고 씀(v101), 행 0 의 처리기 칸 위에 놓은 포인터 셋의 보기로 씀(v102): 직접 쓴 것(v105)과 같이 셋 모두 묶고 셋째는 행 1 에 고정. 그 보기로 읽어 다른 모듈의 메모리에 둠(v103): 묶지 않음. 변수 행의 처리기 칸 위의 보기(v104): 놓지 못함(`views_not_reconciled.not_placed`), 묶지 않음. 표 위에 놓은 정수 여덟의 보기를 변수 첨자로 읽어 다른 모듈의 메모리에 둠(v106): 놓지 못한 64 비트 정수 읽기라 C 의 형 규칙으로 좁혀져 묶음(규칙에 기댄 읽기 1. 고치기 전에는 행에 놓여 묶지 않았다). 같은 읽기를 상수 첨자로 함(v107): 바이트 거리로 행 0 의 처리기 칸에 놓여 규칙을 쓰지 않고, 묶지 않음. 표의 끝 다음 주소를 초기값(v110), 저장(v111), 포인터 산술(v112), 지역 변수를 거쳐(v113) 담고 한 행 뒤로 걸어 씀: 묶지 않음(대조: `Raw` 의 끝 다음을 담고 `Count` 를 씀 v114, 끝 다음을 담지 않고 씀 v115: 묶음). 담긴 행 주소로 처리기를 읽어 다른 모듈의 메모리에 둠(v120–v123): 묶지 않음(대조: 모듈 안에만 둠 v124: 묶음). 놓지 못한 자리의 비트 필드 읽기(v130: 64 비트 단위의 8 비트 문자 필드, v131: 16 비트 필드): 묶지 않음(대조: 16 비트 정수 읽기 v132: 묶음, 규칙에 기댄 읽기 1). 다른 모듈의 함수가 `Self` 에서 문자 형 비트 필드를 읽어 둠(v133): 적용하지 않음, 묶지 않음(대조: 16 비트 정수 v134: 적용, 묶음). 담긴 주소가 멤버의 시작이면 앞 멤버도 담긴 멤버라 `test_member_extent_kept_addresses` 의 `kept_members` 는 `[1, 2]` 다.
- 점검 답(H1–H7)의 고침은 다음으로 본다. 바이트 거리로 움직인 담긴 주소: `zc_v140.c`–`zc_v151.c`(`zc_close.c`, 시험 `test_kept_address_moved_by_bytes`). 문자 포인터로 구조체의 시작으로 돌아감(140), `Count` 에서 앞으로 걸음(141), 정수로 하는 `container_of`(142), 변수 주소의 정수를 변수 거리만큼 움직임(145), 움직인 포인터를 정적 변수에 담았다가 다시 읽음(146), 그 정수를 담음(147), 멤버 주소의 정수를 담았다가 정수로 읽어 움직이고 다시 담음(148), 공용체의 정수 멤버로 읽음(149), `memcpy` 로 정수 칸에 복사함(150), 정적 초기값 안의 정수(151): 묶지 않음. 대조: 담긴 멤버 안에만 씀(143): 묶음. 담기지 않은 주소에서 돌아감(144): 셋 모두 묶고 셋째는 행 1 에 고정. 멤버 범위 가정의 넓힌 쓰기: `z_member_kept_moved.c`(시험 `test_member_extent_kept_addresses`). 이미지 없는 테이블: `test_table_contents.py` 의 셋(프로그램이 쓴 위치도 테이블의 까닭이 남음, 문자열 복사만 있어도 같음, 가정의 글과 수에 그 조항이 없음). 문자열 훑기: `y_closed_func.c`(`__func__`), `y_closed_long.c`(300 자 이름), `y_closed_cut.c`(상수 100000 개의 초기값: 한계에 닿아 빌드의 모든 정의가 이름으로 찾을 수 있는 것이 됨)(시험 `test_closed_world_names_in_function_name_strings`, `test_closed_world_names_of_any_length`, `test_closed_world_string_scan_cut`). 한계의 기록: `z_limits.c`(루프에서 자라는 거리: `reach_widen` 으로 멈춘 요약과 `lo_hi_partial`, 그 요약의 범위를 받아들인 `WalkFrom` 의 `lo_hi_partial`. typedef 35 단계: `typedef_depth`. 코드 안의 숫자였던 한계 일곱의 이름과 값. 시험 `test_limits_are_recorded_with_hits`, `test_member_extent_print_only_conversion` 의 한계 목록, `test_sums_over_the_summaries`). 이 시험들은 고치기 전의 도구에서 실패한다. 표 꼴의 한계: `zs_shape.c`(`zs_v1.c`–`zs_v5.c`)와 `zs_table.c`·`zs_v6.c`(시험 `ShapeLimitTests`, 5 절 열린 한계). 지금 동작을 고정하는 시험이라 고치기 전의 도구에서도 통과한다.
- 실제 코드에서 확인되지 않은 규칙(점검 답 H7). 아래 규칙은 CS 작업에서 더한 것이다. 처음 두 항목의 규칙은 개발 대상(77 모듈)과 C1 의 두 빌드(35 모듈)에서 CS 에서만 돌았거나 한 번도 돌지 않았다. fixture 로만 시험했다. 실제 코드로 확인된 것으로 읽지 않는다. 셋째 항목(H1)은 실제 코드에서 돌았고 사건을 바꾸었다. 넷째 항목은 비교를 위해 적는다.
  - CS 에서만 돈 것(개발 대상. C1 에서는 0): 행 복사의 행 고정 `copy_rows_pinned` 51, 쓴 호출의 키 `api_out_key_at` 40(`cs#40` 의 키 넷은 그대로다), `cell: "may"` 쓰기 123(facts `cs.json` 에만 있고, 사건에 `cell_may_writers` 수가 붙은 것은 없다).
  - 세 빌드 모두 0 번인 것: 받는 쪽 행 고정(`receiver_selected`, `receiver_pinned`, `receiver_not_pinned`), `alternatives_set_aside`, `escapes_by_pointer_distance`, `not_settled`, `deref_cells_generalised`, `views_not_reconciled`, G1(`type_rule.reads`, `discarded_pass_reads`), G2(`applied_with_message_size`), G3(`applied_with_formatted_conversions`. 빌드 전체에서 받은 것 0, 받지 않은 것 2), G5(크기 때문에 가정을 쓰지 않은 것), 다른 적재 경로(`events_with_other_load_paths`). 기본 이미지가 없는 테이블의 조항(뺌, 5 절)도 0 번이었다.
  - 돌았으나 관계를 바꾸지 않은 것: 바이트 거리로 움직인 담긴 주소(점검 답 H1). `moved_by_bytes` 는 개발 대상 809, C1 의 두 빌드 각각 658 이다(저장 규칙 포함, 정수 관문 없음). 묶음은 바뀌지 않았다. 멤버 범위 가정의 넓힌 쓰기로 개발 대상의 사건 53 개는 조건과 수가, C1 의 사건 3 개는 조건만 바뀌었다(5 절).
  - CS 밖에서 쓰인 것(비교용): 멤버 범위 가정(D3)과 찍기만 하는 변환(E1)은 개발 대상에서 12 호출(10 모듈), C1 에서 5 호출(5 모듈)에 쓰였고 모두 변수의 시작(멤버 0)이다. 쓰였다는 것이 맞다는 증거는 아니다. 묶음(P1)은 두 대상 모두 ES 의 것 하나다(개발 대상 `cfe_es_backgroundtask.c:164`, C1 `:134`). 행 복사의 필드 거리(첫 단계)는 C1 에서 BP↔CF 의 `sb_route` 관계 18 개를 더 냈다(키 2090, 6186. 감사가 `bp_flowtable.c:58-59`, `cf_def_config.c:36-37` 로 확인).
- 3.12 절의 규칙은 fixture 다섯으로 본다: 행 복사의 필드 거리(`q_copy_row_offset.c`: 다른 형식, 두 행 복사, 형식 없는 원본은 값을 모름), 간접 호출의 매개변수(`r_indirect_bind.c`: 묶는 것과 묶지 않는 것 — 다른 모듈이 쓰는 포인터, 주소가 샘, 인자 수, 대상을 모르는 호출), 담은 객체를 거쳐 새는 주소와 자기 인자, 묶은 호출의 쓰기(`u_indirect_escape.c`), 규칙 `exact` 와 `module` 의 차이(`s_indirect_module.c`), 포인터 칸(`t_deref_cell.c`: `[*]` 대 `[4]` 는 가능한 쓰기, `[3]` 대 `[4]` 는 아님, 가능한 쓰기에는 `dst` 가 없음). Pass 4 쪽은 `tool/tests/resdep/test_table_contents.py` 다.
- Pass 4–5 의 시험은 `tool/tests/resdep/` 에 있다. 손으로 만든 facts 를 쓴다. `test_scripts.py` 는 스크립트의 두 부분을 본다: `build_bitcode.py` 의 cpu 별 테이블 규칙, `dev_summary.py` 가 기록에 쓰는 경로.
- 3.14 절의 규칙은 `tool/tests/resdep/test_step_pre.py`(단계의 전제), `test_side_transmit.py`(대신 보내는 메시지, 덮음 기록, 켜질 수 없는 상태에 달린 송신 `NeverEnabledTest`, 같은 task 안의 순서 `TaskOrderTest`), `test_command_code.py`(송신의 코드, trigger 사건, 코드가 다른 쌍과 다른 코드의 송신은 제공자가 아님), `test_scripts.py` 의 `Stage2Counts`(기록의 수)와 추출기의 `test_recorded_calls_list_arguments_guards_and_loops`(fixture `zf_fcncode.c`), `test_depth_cuts_outside_api_calls_are_counted`(fixture `zg_fcncode_chain.c`)로 본다. 셋은 바뀌지 않음을 보는 대조 시험이고, 나머지는 모두 단계 2 전의 도구에서 실패한다. 예외: `test_a_send_of_another_code_is_not_a_provider` 는 이미 있던 규칙(`scope_ok` 의 코드 검사)을 지키는 시험이다. 그 검사를 지운 도구에서 실패한다.
- 대상 구성 전체를 한 번 돌리는 smoke 시험을 둔다.
- facts 의 형식 검사(`FactsDirTests`)는 `RESDEP_FACTS_DIR` 가 있을 때만 돈다. `run_dev.sh` 는 추출 단계 뒤에 방금 쓴 facts 로 이 검사를 돌린다. 묶음마다 실행한 수와 건너뛴 수를 `tests.tsv` 에 적는다. 건너뛴 시험은 실행한 수에 넣지 않는다.

## 8. 기록하는 매개변수

분석의 한계값(값 추적 깊이, 호출 문맥 깊이, `phi` 대안의 수)은 실행 기록에 값과 함께, 그 한계에 닿아 `unknown` 이 된 횟수를 남긴다.

빌드의 닫힌 세계(`params.closed_world`, `extract_run.json` 의 `closed_world`: 목록을 만든 시간, 파일의 sha256, 내부로 본 수, 판정에 쓰인 이름, 문자열로 이름이 적혀 내부로 보지 않은 이름)와 멤버 범위 가정(`params.member_extent`, `run.json` 의 `member_extent`, 규칙 `--member-extent-unsummarised` 는 `extract_run.json` 의 `params.member_extent_unsummarised`)은 3.12 절과 5 절이다. 찍기만 하는 정수 변환은 `extract_run.json` 의 `print_only_conversions`(빌드의 요약이 받아들인 수와 위치, 서식 때문에 받지 않은 것 `refused`)와 `run.json` 의 `member_extent.print_only_conversions`·`applied_with_print_only_conversions`(적용에 쓰인 것)에 남는다. 찍기 함수 목록은 모델의 것이고 `apis.json` 의 `print_functions` 로 남는다. 추출기의 한계값은 모두 facts 의 `params.limits` 에 값(`values`)과 닿은 횟수(`hits`)로 있다. 두 표는 같은 이름을 가진다(점검 답 H7. 전에는 다섯에만 닿은 횟수가 있었다): `callee_value_depth` 32, `constant_depth_for_function_address` 16, `function_address_places_per_constant` 256, `escape_pointer_values` 256, `receiver_rows` 4096, `row_copy_depth` 4, `member_call_depth` 8, `kept_address_values` 4096, `distance_side_values` 4096, `pointer_type_depth` 32, `index_passes` 4, `function_mention_depth` 32, `holder_mention_depth` 32, `same_address_depth` 8, `offset_zero_depth` 16, `member_path_rounds` 8, `typedef_depth` 32, `first_member_view_depth` 32, `byte_array_search_depth` 32, `first_member_chars_depth` 32, `string_type_depth` 64, `initializer_pointer_depth` 16, `plain_base_reads` 8, `store_gap_blocks` 16. 분석 깊이의 한계(`max_depth`, `guard_depth`, `max_alts`, `max_nodes`)는 전과 같이 `params` 와 `bound_hits` 에 있다(`zero_run` 은 0 이 이어진 원소를 한 마디로 적는 표기이고 값을 자르지 않는다).
- 뒤의 일곱(`index_passes` 부터)은 전에 코드 안의 숫자였고 기록되지 않았다(묶음을 정하는 되풀이, 함수 주소와 담은 객체를 값에서 찾는 깊이, 두 포인터가 같은 계산인지 보는 깊이, 오프셋 0 의 형의 단계, 주소가 든 멤버를 찾을 때 벗어나는 배열의 수, typedef·한정어를 따라가는 단계).
- `row_copy_depth`, `receiver_rows`, `member_call_depth` 는 전에 까닭의 글에만 남았고, `callee_value_depth` 는 `value_not_a_function` 에 섞여 세어졌다. 이제 따로 센다. `fn_offsets` 하나로 세던 두 한계(`constant_depth_for_function_address`, `function_address_places_per_constant`)도 나누어 센다. 상수 안에 함수 주소가 있는가를 보는 깊이(16)에 닿은 것도 이제 센다(전에는 말없이 "있다"로 보았다).
- `distance_side_values` 는 자기 상수를 가진다(전에는 `kept_address_values` 의 상수를 같이 썼다).
- 마지막 일곱도 코드 안의 숫자였다(검증에서 찾음. 점검 답의 아홉 목록에 없던 것). 형을 따라 내려가는 걸음이다: GEP 가 보는 형까지 첫 멤버로 내려감(`first_member_view_depth`. 닿으면 보기를 맞추지 못한 것으로 보고 GEP 의 보기를 쓴다), 걸음의 크기를 원소로 가진 배열을 오프셋 0 에서 찾음(`byte_array_search_depth`. 닿으면 바이트 거리로 놓는다), 문자열 읽기에서 문자 배열까지 첫 멤버로 내려감(`first_member_chars_depth`. 닿으면 문자열로 보지 않는다), 초기값의 문자열 자리를 찾음(`string_type_depth`. 닿으면 값을 모른다), 초기값에 포인터가 있는가(`initializer_pointer_depth`. 집합체는 이 판정과 상관없이 facts 에 적는다), 쓰기의 칸을 같은 칸으로 볼 때 포인터를 다시 읽은 단계(`plain_base_reads`. 닿으면 쓰기의 자리 `dst` 를 적지 않는다), 저장이 늘 도는가를 볼 때 두 지배자 사이의 블록 수(`store_gap_blocks`. 닿으면 늘 돈다고 보지 않는다). 모두 "보이지 않음" 쪽이다.
- 닿은 횟수는 한계가 판정을 자른 횟수다. 뒤의 색인에서 같은 판정을 다시 하면 다시 센다. `extract_run.json` 의 `limits` 가 모든 모듈의 합이다. 개발 대상에서는 `store_gap_blocks` 3(HS 2, OSAL POSIX 1)만 0 이 아니다. C1 의 두 빌드에서는 `store_gap_blocks` 4(BPLib 1, OSAL POSIX 1, TBL 2)만 0 이 아니다. 그 밖은 모두 0 이다.
- 한계에 닿으면 판정은 "보이지 않음" 쪽으로 간다(묶지 않음, 고정하지 않음, 가정을 쓰지 않음, 통째로 담김). 감사가 새 한계 21 개를 두 배와 절반으로 바꾸어 보았을 때 facts 와 출력이 같았다.
- 형에 포인터가 있는가를 보려고 형을 따라 내려가는 깊이가 `pointer_type_depth` 다(멤버 X 의 형). 넘으면 포인터를 담을 수 있다고 보고(가정을 쓰지 않는 쪽) 센다.

기호 목록(요약과 문자열 훑기)의 한계값(`reach_values` 4096, `reach_widen` 2, `reach_calls` 128, 요약에서 읽은 구조체 값의 형 깊이 `pointer_type_depth` 32, `string_constants_per_initializer` 65536, `typedef_depth` 32)은 기호 목록의 모듈마다 `limits` 에 값과 닿은 횟수로 있다. `extract_run.json` 의 `reach_limits` 가 그 합과 한계에 닿은 요약의 수(`summaries_at_a_limit`)다. 한계로 멈춘 요약은 `limit` 에 그 이름을 적고, `reach_widen` 으로 멈춘 것과 그 범위를 받아들인 것은 `lo_hi_partial` 을 붙인다(3.12 절). 문자열 훑기의 이름 길이 한계(256 자)는 없앴고, 상수 수의 한계에 닿으면 모든 정의를 이름으로 찾을 수 있는 것으로 둔다(3.12 절, 점검 답 H6).
- `reach_calls` 는 64 에서 128 로 올렸다. 64 에서는 개발 대상의 요약 2 개(EVS `CFE_EVS_ProcessCommandPacket` 의 호출 77, `CFE_EVS_ProcessGroundCommand` 76)와 C1 의 두 빌드의 요약 각각 3 개(ES `CFE_ES_TaskPipe` 89 를 더함)가 잘렸다. 128 에서는 모두 완전하다. 128 은 두 대상에서 잘리는 요약이 없는 가장 작은 2 의 거듭제곱이다. 올려도 facts, 사건, 관계는 바뀌지 않는다(감사의 128 실행과 이 단계의 실행. 바뀌는 것은 `build_symbols.json` 의 그 요약뿐이다).
- 한계에 닿은 요약은 개발 대상에서 22 개이고 모두 `reach_widen` 이다(바로 멈춘 것 14, 피호출 함수에서 물려받은 것 8. `hits.reach_widen` 15 는 기호 목록에 적지 않는 내부 함수의 요약을 더한 수다). C1 의 두 빌드에서는 각각 23 개다(바로 멈춘 것 12, 물려받은 것 11, `hits.reach_widen` 13). 전에는 `why` 가 `summary limit reached` 인 것만 세어 이것들이 빠졌다(개발 대상 2 개). 형 깊이와 상수 수, typedef 단계에 닿은 것은 없다. 행 고정과 쓴 호출의 키의 수(`indirect_calls.receiver_*`, `copy_rows_pinned`, `api_out_key_at`)와 두 주소의 차로 정한 판정의 수(`indirect_calls.escapes_by_pointer_distance`, `indirect_calls.pointer_distance_decided_again`, `member_extent.kept_unplaced_by_pointer_distance`)도 facts 의 `params` 에 있다. C 의 형 규칙에 기댄 읽기는 facts 의 `params.type_rule`, `extract_run.json` 과 `run.json` 의 `type_rule` 이다. 놓지 못한 쓰기는 facts 의 `params.indirect_calls.unplaced_writes` 와 `extract_run.json` 의 `unplaced_writes` 다. 버퍼로 서식화한 변환은 `extract_run.json` 의 `print_only_conversions.formatted` 와 `run.json` 의 `member_extent.formatted_conversions` 이다. 이 단계는 새 한계값을 더하지 않았다(지역 객체와 버퍼의 쓰임을 따라가는 것은 요약의 `reach_values` 4096 에서 멈춘다). 형 규칙이 읽기의 형과 칸의 형을 내려가 보는 것은 `pointer_type_depth` 32 에서 멈추고 닿은 횟수를 `hits.pointer_type_depth` 에 센다(전에는 읽기의 형에 세지 않는 4096 원소의 끝이 있었다). 놓지 못한 쓰기가 닿을 객체를 거슬러 찾는 것(`pointerObjects`)과 바이트 첨자의 시작을 찾는 것(`byteStepObjects`)은 값마다 한 번만 보거나 피연산자만 거슬러 오르므로 한계가 없다. 모델의 `extent_arg` 는 다른 인자의 번호여야 하고, 아니면 추출기가 모델을 받지 않는다(전에는 64 이상을 말없이 버렸다). `type_rule` 에 `copies`·`copy_sites`(버린 색인은 `discarded_pass_` 를 붙인 것)를, `unplaced_writes` 에 `by_calls`·`byte_steps_over_objects` 를, 둘째 고침에서 `through_loaded_pointers`·`past_member`·`length_not_known` 을 더했다. 둘째 고침도 새 한계값을 더하지 않았다(바이트 첨자를 호출을 거슬러 찾는 것은 값마다 한 번만 본다). `member_extent.applied_with_extent_size_not_known` 과 항목의 `extent_size_not_known` 은 없앴다(크기를 모르면 적용하지 않는다).

추출기의 간접 호출 규칙(`indirect_target_rule`)은 facts 의 `params` 와 `extract_run.json` 의 `params` 에 남고, 그 규칙과 행 복사·포인터 칸의 수는 `extract_run.json` 의 `rule_counts` 에 모듈을 더해 남는다(3.12 절). `run_dev.sh --indirect-target-rule` 로 바꾼다. 분석이 기대는 가정(테이블 내용은 기본 이미지, 멤버 범위, 빌드의 닫힌 세계가 실행 중에 이름으로 찾는 것을 보지 못함)은 `run.json` 의 `assumptions` 에 남는다(5 절).

기동 순서의 매개변수(3.13 절)는 `core_start_function`(코어 객체 표를 도는 함수와 근거. `None` 이면 순서를 읽지 않는다), `core_entry_fields` 의 `EarlyInit`, `waits_counted_for_start_order`(`none`, `core`, `all`)다. 값은 `run.json` 의 `params`, 쓰인 수는 `run.json` 의 `start_order.counts`(나눈 task, 놓친 것과 그 까닭, 센 대기, 위치가 있는 사건)와 `infer_run.json` 의 `counts.start_order` 다.

3.14 절에는 새 매개변수가 없다. 행 결합은 `max_rows` 를 쓰고 하지 못한 수를 `run.json` 의 `command_codes.row_joins_not_made` 에 센다(세 빌드 모두 0). 대신 보낸 메시지끼리의 association 은 `singleton_associations` 를 따르고 `infer_run.json` 의 `side_effect_associations_dropped` 에 센다.

대상이 정하는 매개변수(`core_object_table`, `psp_base_modules`, 근거 줄을 바꾸는 `startup_no_entry_evidence`)는 그 대상의 `target.yaml` `analysis_params` 에 근거 줄과 함께 적고, 실행할 때 `--param` 으로 넘긴다. 값은 `run.json` 의 `params` 에 남는다.

조건 평가의 매개변수도 같다: `guard_initial_zero`(처음 0 을 판정에서 빼는 규칙. 기본값 `drop_when_copy_proven`), `caller_guard_depth`(호출한 쪽을 몇 단계 보는가), `max_rows`(행 조합의 수), `guard_values_shown`, `guard_writers_shown`. 값은 `run.json` 의 `params`, 횟수는 `run.json` 의 `activity` 에 있다(`unpinned_guard_reads` 의 `initial_zero_sources_dropped`, `initial_zero_sources_kept`, `guard_weak_sources_dropped`, 그리고 `bound_hits`, `callers.bound_hits`). 단위는 3.10 절 "수의 단위"에 있다. 추출기의 `guard_depth` 가 조건의 피연산자를 자른 횟수는 `activity.guards_cut_by_guard_depth` 다. `stores` 절과 `calls` 의 `guards` 안에서 잘린 것은 추출기의 `bound_hits` 에 넣지 않는다(그 수는 API 인자와 호출의 guard 에 대한 것으로 둔다). 그 자른 횟수는 따로 센다(2단계 검토에서 더함). facts 의 `params.call_guard_cuts`(모듈 함수 호출의 guard), `params.store_guard_cuts`(`stores` 절의 guard), `params.recorded_call_cuts`(3.14 절의 기록 호출의 인자와 guard)이고, 합은 `extract_run.json` 의 같은 이름과 기록의 `bounds.tsv` 에 있다. 개발 대상의 `guard_depth` 는 차례로 6399, 4489, 2 다(`records/side-effects-20261207/`).
