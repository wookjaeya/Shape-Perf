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

### 3.10 구성 값으로 본 켜짐·꺼짐 `activity`

사건의 `cond` 는 그대로 둔다. Pass 4 가 그 조건들을 구성 값으로 평가한 결과를 사건의 `activity` 에 붙이고, Pass 5 가 관계에 옮긴다. 4.1 절의 넷째 규칙을 구현한 것이다.

추출기가 덧붙이는 것(모두 더해진 필드다. 없어도 Pass 4 는 돈다):

- 변수 첨자 걸음에 그 첨자인 SSA 값의 이름: `{"index":"*","var":"<함수>:<이름>","n":<원소 수>}`. 이름은 명령이면 `%<번호>`, 매개변수면 `arg<k>` 이고 확장(`zext`, `sext`)을 거쳤으면 `:z`, `:s` 가 붙는다. 루프 머리 블록 `b` 에서 상수 `c` 로 시작해 한 바퀴에 상수 `s` 씩 나아가는 계수기는 정수든 포인터든 `iv<b>:<c>:<s>` 다. 같은 머리의 두 계수기가 `c` 와 `s` 가 같으면 매 바퀴 같은 행을 가리키므로 이름이 같다(`++ConfigEntry; ++LocalStateEntry;`). `n` 은 배열 길이를 알 때만 적는다.
- 쓰기 `SRC` 에 `dst`, `in`: 읽은 위치를 꼭 맞게 쓴 `store` 의 목적지 경로(첨자 변수 포함)와 그 저장이 든 함수.
- guard 의 피연산자 안에 든 쓰기(`store`, `copy_from`, `fmt`, `passed_to`)에 `sid`, `in`: 그 쓰기의 번호와 그 쓰기가 든 함수. 번호는 `stores` 절의 기록을 가리킨다.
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

- 호출 지점을 모두 아는 경우만이다. 주소가 잡힌 함수, 진입 함수, 다른 모듈에서 불리는 함수, 호출 지점이 없는 함수는 보지 않는다(까닭별 수 `callers.effects_without_known_callers_by_reason`).
- 판정의 단위는 호출 경로다. 경로는 API 호출이 든 함수에서 한도까지 거슬러 오른 호출 지점의 사슬 하나이고, 그 위의 조건(자기 함수의 것과 각 호출 지점의 것)은 모두 통과해야 한다. 경로의 상태는 `off` > `undecided` > `some` > `on` > `ungated` 순으로 합친다.
- 평가하지 못한 조건은 그것이 놓인 경로 전체에 센다. 자기 함수에 있든 호출한 쪽에 있든 같다. 구성 조건이 모두 `holds` 인 경로에 평가하지 못한 조건이 하나라도 있으면 그 경로는 `on` 이 아니라 `undecided` 다(`status_reason`, 호출한 쪽에서 온 수는 `callers.guards_not_evaluated`).
- 경로가 여럿이면 함수는 그 가운데 어느 것으로든 불리므로 가장 너그러운 경로를 쓴다(`ungated` > `on` > `some` > `undecided` > `off`). 조건도 없고 평가하지 못한 조건도 없는 경로가 하나라도 있으면 호출한 쪽은 아무 말도 하지 않는다.
- 위로 `caller_guard_depth` 단계까지 본다(닿은 수를 센다).
- 호출한 쪽의 조건에는 행 대응을 하지 않는다. 키의 행과 호출한 쪽 조건의 행이 같다는 증명이 없으므로, 섞여 있으면 `some` 이다.

행 대응의 증명 규칙. 키의 대안과 조건의 값이 같은 테이블의 행에서 올 때, 대응을 가정하지 않는다.

1. 키 인자의 값과 구성 조건의 피연산자에, 메모리를 거치지 않고 닿는 경로 걸음에 같은 첨자 변수가 있어야 한다. 추출기의 지우기 규칙 때문에 그 이름은 호출 지점에서 한 값이다(조건 분기는 호출 지점을 지배한다).
2. 그 변수를 행 하나에 고정하고 키와 조건을 다시 평가한다. 행 수는 `n` 이나 읽은 배열의 길이에서 온다. 시도하는 행 조합은 `max_rows` 까지다(넘으면 대응하지 않고 센다).
3. 메모리에서 다시 읽은 값은 쓴 곳에서 평가한다. 읽는 쪽의 고정은 쓴 쪽 변수에 이름으로는 넘어가지 않는다. 쓴 쪽 `dst` 경로가 읽은 경로와 같은 꼴일 때만, 같은 자리의 변수에 같은 행을 준다(`Dst[v].x = Tbl[v].y` 를 행 r 에서 읽으면 v = r). 목적지가 다른 상수 행이면 그 쓰기는 뺀다.
4. 위치로 묶인 키(`CFE_MSG_Init` 이 묶고 `CFE_SB_TransmitMsg` 가 보낸다)는 묶는 호출의 위치 인자 경로로 같은 방식으로 넘긴다.
5. 키 대안 k 가 나오는 행들에서 행마다 상태를 구한다. 모두 `on` 이면 `on`, 모두 `off` 면 `off`, 아니면 `some`(또는 `undecided`).
6. 행을 고정해도 정해지지 않았던 조건의 값이나 판정이 하나도 달라지지 않으면 대응은 증명된 것이 아니다(`proven: false`, 까닭 "the guarded value is not tied to the row of the key"). `Local[i + 1] = Tbl[i].State` 를 `Local[k]` 로 읽는 경우다.
7. 증명하지 못하면 판정은 `some` 으로 남고 `correlation.reason` 에 까닭을 적는다.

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
- 구성 조건이 모두 `holds` 여도 호출 경로 위에 평가하지 못한 조건(자기 함수의 `guards_not_evaluated`, 호출한 쪽의 `callers.guards_not_evaluated`)이 있으면 `on` 이 아니라 `undecided` 다(`status_reason`). 그 조건이 성립하지 않는 구성 조건일 수 있기 때문이다. `off` 는 그대로다. 구성 조건이 없으면 `ungated` 로 남고 `guards_not_evaluated` 에 수가 남는다.
- `callers` 가 있으면 `status` 는 자기 조건과 호출한 쪽을 합친 것이고, `callers.own_status` 가 자기 조건만의 상태다.
- `guards` 에는 구성 조건만 든다. 값은 `guard_values_shown` 개까지 적고 넘으면 `values_total` 에 수를 적는다. `other_writers` 는 `guard_writers_shown` 개까지다.
- 키 대안마다 나뉜 사건(`x#4/k0`)은 행 대응이 증명되면 대안마다 상태가 다를 수 있다.
- 모델 동작에서 만든 사건(`startup:…`)은 조건이 없어 `ungated` 다.

`on` 이 말하는 것과 말하지 않는 것.

- `on` 은 "기본 테이블 이미지의 값으로는, 찾아낸 구성 조건이 모두 성립한다"는 뜻이다.
- 실행 시점 조건에 대해서는 아무것도 말하지 않는다. `run_time_guards` 가 그 수다.
- 나중에 적재되는 테이블에 대해서는 말하지 않는다. `off` 도 마찬가지다.
- `on` 과 `off` 는 위 "가정"의 3–5 위에 있다. 초기화가 먼저 실행되고 그 API 호출이 성공한다는 것이다. 그 가정이 쓰인 조건에는 `counts` 가 붙는다.
- `off` 는 기본 구성에서의 말이다. `other_writers` 의 위치에서 실행 중에 바뀔 수 있다.
- `ungated` 는 "구성 조건을 찾지 못했다"는 뜻이지 "구성과 무관하다"는 뜻이 아니다. 찾지 못하는 꼴은 아래 "알려진 빈 곳"에 있다.

알려진 빈 곳(개발 대상에서 손으로 확인한 것. 수는 `records/` 의 측정에 적는다).

- 호출한 쪽의 조건은 호출 지점을 모두 아는 함수에서만 본다. 함수 포인터로 불리는 처리기 안의 호출은 그 처리기를 고르는 조건을 보지 못한다.
- 찾기 함수가 돌려준 포인터가 널인가로 갈리는 호출은 그 찾기가 테이블에서 무엇을 찾는지 보지 않는다. CS 의 앱·테이블 체크섬 호출이 여기에 든다(기본 테이블이 비어 있어 실제로는 꺼져 있으나 `ungated` 다).
- 다른 모듈의 술어 함수(`CFE_SB_IsValidMsgId`)는 평가하지 않는다. 그 반환값을 검사하는 조건은 실행 시점 조건이다(TO_LAB, HK, DS 의 구독).
- 테이블 이름을 루프에서 만드는 경우(MD 의 `DWELL_TABLE%d`)는 어느 이미지인지 정하지 못해 `undecided` 다.
- 테이블 이미지의 초기값 배치가 선언된 구조체와 다르면(채움 멤버가 끼어든 익명 구조체. SBN 의 구성 테이블) 필드 위치가 맞지 않아 값을 읽지 못하고 `undecided` 다.
- 키가 행에 달려 있지 않은 사건(서비스 하나의 상태에 대한 것)은 행 대응을 할 수 없어, 행마다 갈리는 조건 아래에서는 `some` 이다. "어느 한 행에서라도 성립하면 호출이 일어난다"로 바꾸어 `on` 이라 하지 않는다. 루프가 모든 행을 돈다는 증명이 없기 때문이다.

관계의 `activity`(`relations.jsonl`, `same_actor.jsonl`, `unprovided.jsonl`):

```json
{"status": "off", "provider": "ungated", "consumer": "off", "decided_by": ["consumer"],
 "basis": "default table image HS.AppMon_Tbl", "other_writers": 3}
```

- 한쪽이라도 `off` 면 `off`. 둘 다 `ungated` 면 `ungated`. `off`, `some`, `undecided` 가 없고 한쪽이라도 `on` 이면 `on`. 그 밖은 `undecided`(한쪽이라도) 또는 `some`.
- `decided_by` 는 그 상태를 준 쪽이다. 제공 쪽이 없는 행(unknown, unprovided)은 사용 쪽만 본다.
- `off` 관계를 지우지 않고 level 도 바꾸지 않는다. 보고서가 상태 × level × 층의 수와 `off` 관계의 목록을 낸다.
- 수는 `run.json` 의 `activity`(조건의 갈래와 판정, 까닭별 수, 행 대응, guard_depth 에 잘린 조건의 수), `infer_run.json` 의 `activity`, `report.json` 에 남는다.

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
- 관계를 켜고 끄는 조건이 구성 값(테이블 이미지의 필드)이면, 그 값으로 조건을 평가해 "이 구성에서 켜져 있는가"를 관계에 붙인다. 평가하지 못하면 조건을 그대로 남긴다. 계약은 3.10 절이다.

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

조건 평가의 매개변수도 같다: `guard_initial_zero`(처음 0 을 판정에서 빼는 규칙. 기본값 `drop_when_copy_proven`), `caller_guard_depth`(호출한 쪽을 몇 단계 보는가), `max_rows`(행 조합의 수), `guard_values_shown`, `guard_writers_shown`. 값은 `run.json` 의 `params`, 횟수는 `run.json` 의 `activity` 에 있다(`initial_zero_sources_dropped`, `initial_zero_sources_kept`, `guard_weak_sources_dropped`, `bound_hits`, `callers.bound_hits`). 추출기의 `guard_depth` 가 조건의 피연산자를 자른 횟수는 `activity.guards_cut_by_guard_depth` 다. `stores` 절과 `calls` 의 `guards` 안에서 잘린 것은 추출기의 `bound_hits` 에 넣지 않는다(그 수는 API 인자와 호출의 guard 에 대한 것으로 둔다).
