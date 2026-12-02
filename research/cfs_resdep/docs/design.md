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
```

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
- `required_candidate`: `resource_dependency` 이고, 초기 상태가 전제를 만족하지 않고, 다른 제공자가 없고, 사용 쪽이 실패를 견디지 않는다. `checks` 에 판단 근거를 남긴다.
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
- 사건(3.7): `call`, `actor`, `actor_kind`, `function`, `context_reason`, `effect`(`api` 또는 `also[i]`), `when`, `result`, `non_api_op`. id 는 `<call>`, 키 대안마다 `/k<j>`, 라이브러리 코드를 부른 행위자마다 `@<ACTOR>`, `also` 효과마다 `+also<i>`, 모델 동작은 `startup:<줄>:<op>`, `core:<이름>:<op>`, `model:<op>`. `resource` 에 `reasons`, `unresolved_parts`, `counts`.
- 관계(3.8): `provider_actor`, `consumer_actor`, `provider_op`, `consumer_op`, `removals`, `candidate_providers`(unknown 행). `checks` 에 `other_provider_actors`, `unmet_pre_tolerated`, `consumer_tests_unmet_codes`, `provider_starts_consumer`, `removed_by_non_api_ops`, `not_required_because`. 층 `other`(구성에 없는 행위자), unknown 행은 층 `null`.
- 필수 후보의 두 검사: 사용 쪽이 결과를 그 상태가 없을 때의 반환 코드와 비교하면(`consumer_tests_unmet_codes`) 그 결과를 따로 다루는 것이라 후보로 올리지 않는다. 제공 동작이 사용 쪽 행위자의 주 task 를 띄우는 동작이면(`provider_starts_consumer`: 모델의 `fn.runs_in: new task` 이고 키가 그 행위자) 순서가 구조로 정해져 있어 후보로 올리지 않는다.
- 출력 파일: `unresolved.json`, `contexts.json`, `run.json`(매개변수, 입력 sha256, 한계에 닿은 수), `same_actor.jsonl`, `unprovided.jsonl`, `infer_run.json`, `report.md`, `report.json`.

## 4. 실행 문맥

- 주 task 의 진입 함수: Startup Script 의 진입 기호, 코어 서비스 표의 `TaskMain`.
- 자식 task: `CFE_ES_CreateChildTask`, `OS_TaskCreate` 에 넘긴 함수 포인터.
- 콜백: 타이머, 시간 동기 콜백, 테이블 검증 함수처럼 API 에 넘긴 함수 포인터. 어느 task 에서 불리는지는 모델에 적는다.
- 함수마다 "어느 진입 함수에서 닿는가"를 직접 호출 그래프로 구한다. 간접 호출로만 닿는 함수는 `tasks: []` 와 까닭을 남긴다.
- 라이브러리 함수 안의 API 호출은 그 함수를 부른 앱의 task 로 귀속한다(Pass 4 에서 모듈 사이 호출을 이어서).

### 4.1 임시 규칙

사례에 모델을 적용해 보다가 드러난 빈 곳이다(`docs/case_applicability.md`). 첫 측정 뒤에 다시 본다.

- 기동 문맥(코어를 띄우고 시작 스크립트의 앱을 적재하는 문맥)은 ES 의 문맥으로 둔다(`CFE_ES:startup`).
- 앱이 넘긴 콜백 함수가 그 앱의 모듈에 정의되어 있으면 그 앱의 문맥으로 둔다(`APP:callback:<함수>`). 플랫폼이 스스로 거는 처리기는 따로 된 행위자 `platform` 으로 둔다.
- 모든 앱에 똑같은 꼴로 생기는 관계는 관계의 수와 함께 꼴의 수를 따로 센다.
- 관계를 켜고 끄는 조건이 구성 값(테이블 이미지의 필드)이면, 그 값으로 조건을 평가해 "이 구성에서 켜져 있는가"를 관계에 붙인다. 평가하지 못하면 조건을 그대로 남긴다.

## 5. 식별 해소 (Pass 4)

- 테이블 이름: `CFE_TBL_Register` 의 이름은 호출한 앱의 이름을 붙여 `APP.Name` 으로 만든다. 앱 이름은 Startup Script 에서 온다.
- 테이블에 담긴 값: 앱이 테이블 주소에서 읽은 필드는, 그 테이블의 기본 이미지(`CFE_TBL_FileDef` 의 테이블 이름이 같은 것)의 초기값으로 푼다. 이렇게 푼 값은 `source` 에 "기본 테이블 이미지"라고 적고 `resolution` 을 `may` 로 둔다. 실행 중에 다른 테이블이 적재될 수 있기 때문이다.
- 메시지 ID: IR 에 접힌 정수 값으로 맞춘다.
- 핸들·ID: `api_out` 으로 그 값을 써 준 API 호출의 자원을 물려받는다.
- 풀지 못한 키는 `resolution: unknown` 과 까닭을 남긴다. 버리지 않는다.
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

- `tool/tests/fixtures/` 의 작은 C 파일을 그 자리에서 IR 로 만들어 기대 출력과 맞춘다. 보고서의 예(테이블 등록·공유, 함수 경계를 넘는 큐 이름, 별칭·ID 흐름·성공 경로 분기)를 그대로 fixture 로 둔다.
- 대상 구성 전체를 한 번 돌리는 smoke 시험을 둔다.

## 8. 기록하는 매개변수

분석의 한계값(값 추적 깊이, 호출 문맥 깊이, `phi` 대안의 수)은 실행 기록에 값과 함께, 그 한계에 닿아 `unknown` 이 된 횟수를 남긴다.
