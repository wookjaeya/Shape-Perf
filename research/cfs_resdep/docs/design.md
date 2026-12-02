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
| 코어 서비스 표 | 코어 모듈 bitcode 의 `CFE_*_ModuleEntry` 초기값 | Pass 4: 코어 앱 이름, 주 task 진입 함수 |
| 테이블 이미지 | `bc/tables/*.bc` 의 전역 초기값과 `CFE_TBL_FileDef` | Pass 4: 테이블에 담긴 이름·메시지 ID |

## 3. 계약

### 3.1 `modules.json`

`build_bitcode.py` 가 쓴다. 모듈마다 `name`, `kind`(`app`, `lib`, `core`, `osal`, `psp`, `generated`, `table`), `sources`, `bitcode`, `sha256`.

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
     "in_loop": false}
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
- `globals` 에는 추상 값이 가리킨 전역과, 상수 초기값이 문자열·정수·함수 포인터를 담은 전역을 적는다.
- `param_flows` 는 함수의 매개변수가 API 의 `key` 인자로 흘러가는 경우다. 호출하는 쪽에서 실제 값을 풀 때 쓴다.

### 3.4 추상 값 `AV`

```
{"k":"int","v":2176,"bits":32}
{"k":"str","v":"SAMPLE_APP.ExampleTable"}
{"k":"fn","v":"CS_RecomputeAppChildTask"}
{"k":"global","name":"CS_AppData","path":[...],"init":AV|null,"constant":false}
{"k":"param","func":"F","index":1}
{"k":"ret","callee":"G","site":{...}}
{"k":"out","call":"cs#7","arg":0}
{"k":"fmt","fmt":"%s.%s","args":[AV,AV]}
{"k":"field","base":AV,"path":[...]}
{"k":"phi","alts":[AV,...]}
{"k":"unknown","why":"indirect call"}
```

- `out`: 다른 API 호출이 out 포인터로 써 준 값(핸들, ID). 같은 저장 위치를 거쳐 이어진다.
- `fmt`: `snprintf` 류로 버퍼에 만든 문자열.
- `field`: 포인터 값에서 필드를 읽은 값(예: 테이블 주소에서 읽은 이름).
- `phi`: 여러 값 가운데 하나.
- `unknown` 에는 까닭을 적는다. 추적 한계에 닿은 것도 까닭으로 적는다.

### 3.5 `GUARD`

호출 지점을 지배하는 조건 분기다.

```json
{"lhs": AV, "op": "eq|ne|lt|le|gt|ge", "rhs": AV, "taken": true, "site": {...}}
```

`lhs` 가 앞선 API 호출의 결과이면 `{"k":"ret","callee":"CFE_TBL_Register",...}` 꼴이 되어 "그 호출이 성공한 경로"를 나타낸다.

### 3.6 API 의미 모델 `model/*.yaml`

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
- 핸들이나 ID 로 자원을 가리키는 API 는 `role: key, via: handle` 로 적는다. 그 값은 `out` 추상 값을 따라 이름으로 되돌린다.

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
 "level": "association|semantic|required_candidate|unknown",
 "state": "registered",
 "layer": "app-app|core-app|core-core|same-app",
 "checks": {"other_providers": 0, "initial_state_satisfies": false,
            "consumer_on_failure": "returns_error|retries|ignores|unknown",
            "state_can_be_removed": true},
 "why_unknown": null}
```

- `association`: 같은 자원에 닿는다.
- `semantic`: 제공 쪽 `post` 가 사용 쪽 `pre` 의 상태를 만든다.
- `required_candidate`: `semantic` 이고, 초기 상태가 전제를 만족하지 않고, 다른 제공자가 없고, 사용 쪽이 실패를 견디지 않는다. `checks` 에 판단 근거를 남긴다.
- `same-app` 층은 후보 조건(`a_i != a_j`)의 밖이다. 따로 세어 보고만 한다.

## 4. 실행 문맥

- 주 task 의 진입 함수: Startup Script 의 진입 기호, 코어 서비스 표의 `TaskMain`.
- 자식 task: `CFE_ES_CreateChildTask`, `OS_TaskCreate` 에 넘긴 함수 포인터.
- 콜백: 타이머, 시간 동기 콜백, 테이블 검증 함수처럼 API 에 넘긴 함수 포인터. 어느 task 에서 불리는지는 모델에 적는다.
- 함수마다 "어느 진입 함수에서 닿는가"를 직접 호출 그래프로 구한다. 간접 호출로만 닿는 함수는 `tasks: []` 와 까닭을 남긴다.
- 라이브러리 함수 안의 API 호출은 그 함수를 부른 앱의 task 로 귀속한다(Pass 4 에서 모듈 사이 호출을 이어서).

## 5. 식별 해소 (Pass 4)

- 테이블 이름: `CFE_TBL_Register` 의 이름은 호출한 앱의 이름을 붙여 `APP.Name` 으로 만든다. 앱 이름은 Startup Script 에서 온다.
- 테이블에 담긴 값: 앱이 테이블 주소에서 읽은 필드는, 그 테이블의 기본 이미지(`CFE_TBL_FileDef` 의 테이블 이름이 같은 것)의 초기값으로 푼다. 이렇게 푼 값은 `source` 에 "기본 테이블 이미지"라고 적고 `resolution` 을 `may` 로 둔다. 실행 중에 다른 테이블이 적재될 수 있기 때문이다.
- 메시지 ID: IR 에 접힌 정수 값으로 맞춘다.
- 핸들·ID: `out` 추상 값을 만든 API 호출의 자원을 물려받는다.
- 풀지 못한 키는 `resolution: unknown` 과 까닭을 남긴다. 버리지 않는다.

## 6. 기준선

| 기준선 | 방법 |
|---|---|
| Call Graph | 모듈 사이의 직접 호출과 전역 참조 |
| API 문자열 검색 | 소스에서 같은 API 종류의 호출을 찾아 문자열·매크로 이름이 같은 것끼리 잇기 |
| SB 그래프 | 소스의 구독·송신 호출에 적힌 메시지 ID 매크로로 만든 발행–구독 그래프 |

기준선은 도구의 출력을 쓰지 않고 만든다. 비교는 관계 단위(제공 지점, 자원 키, 사용 지점)로 한다.

## 7. 시험

- `tool/tests/fixtures/` 의 작은 C 파일을 그 자리에서 IR 로 만들어 기대 출력과 맞춘다. 보고서의 예(테이블 등록·공유, 함수 경계를 넘는 큐 이름, 별칭·ID 흐름·성공 경로 분기)를 그대로 fixture 로 둔다.
- 대상 구성 전체를 한 번 돌리는 smoke 시험을 둔다.

## 8. 기록하는 매개변수

분석의 한계값(값 추적 깊이, 호출 문맥 깊이, `phi` 대안의 수)은 실행 기록에 값과 함께, 그 한계에 닿아 `unknown` 이 된 횟수를 남긴다.
