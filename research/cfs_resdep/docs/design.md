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
- 간접 호출의 매개변수 묶음(`calls[].bound`), 포인터 칸의 일반화(SRC 의 `cell`), 행 복사의 필드 거리, 그 수(`params`)는 3.12 절이다.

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
- 사건(3.7): `call`, `actor`, `actor_kind`, `function`, `context_reason`, `effect`(`api` 또는 `also[i]`), `when`, `result`, `non_api_op`. id 는 `<call>`, 키 대안마다 `/k<j>`, 라이브러리 코드를 부른 행위자마다 `@<ACTOR>`, `also` 효과마다 `+also<i>`, 모델 동작은 `startup:<줄>:<op>`, `core:<이름>:<op>`, `model:<op>`. `resource` 에 `reasons`, `unresolved_parts`, `counts`.
- 관계(3.8): `provider_actor`, `consumer_actor`, `provider_op`, `consumer_op`, `removals`, `candidate_providers`(unknown 행). `checks` 에 `other_provider_actors`, `unmet_pre_tolerated`, `consumer_tests_unmet_codes`, `provider_starts_consumer`, `provider_runs_before_consumer`, `removed_by_non_api_ops`, `not_required_because`. 층 `other`(구성에 없는 행위자), unknown 행은 층 `null`.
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
- 받는 쪽이 고르는 콜백의 행 고정: 행마다 처리기를 담은 표에서 그 행을 인자로 넘겨 부르면(`tw->UpdateHandler(tw)`) 추출기는 묶은 처리기를 모든 행에 묶는다(3.12 절). 처리기는 자기 행이 아닌 행의 포인터 칸(`Tbl[*]`)으로 쓰고 읽는다. 개발 대상에서는 지금 묶이는 호출이 없어 이 빈 곳이 출력에 나오지 않는다. 묶였던 시험 실행(주소가 새는 것을 덜 본 규칙)에서는 CS 의 앱 조회 셋(`cs#46`–`cs#48`)이 `SAMPLE_APP.ExampleT` 라는 없는 이름을 `may` 로 얻었다(앱 처리기 `cs_table_processing.c:753` 이 테이블 정의 이미지의 이름을 길이 20 으로 읽은 것으로 보였다).
- 주소가 새는가는 모듈 하나 안에서 본다. 외부 연결 전역에 들어가거나, 담은 객체의 주소(첫 멤버의 주소 포함)가 정의 없는 함수에 넘어가면 샌 것으로 본다. 그 전역이나 함수를 빌드의 다른 모듈이 쓰지 않아도, 넘긴 주소가 함수 포인터가 든 멤버와 다른 멤버를 가리켜도 같다. CS 의 처리기 셋은 `cs_init.c:202` 의 행 복사로 외부 연결 전역 `CS_AppData` 에 들어가고, `CFE_MSG_Init(&CS_AppData.HkPacket, ...)`(첫 멤버, `cs_init.c:45`)과 같은 호출이 그 전역의 주소를 넘기므로 묶이지 않는다(`cs_table_processing.c:252`). ES 의 CRC 함수(`cfe_es_api.c:1554`)는 그 표를 가리키는 포인터를 외부 연결 함수 `CFE_ES_ComputeCRC_GetParams` 가 돌려주어 묶이지 않는다.
- 대상을 풀지 못한 간접 호출은 인자 수가 같은 함수에만 닿는다고 본다(인자 수가 다른 함수 포인터 변환으로 부르는 것은 보지 않는다).
- 원소 안에서 시작해 다음 원소로 넘어가는 복사(`memcpy(&T[i].B, &INIT[i], sizeof(T[i]))`)는 다음 원소의 앞 필드를 읽는 읽기(`T[2].A`)에 닿지 않는 것으로 맞춰진다(쓰기와 읽기의 필드를 한 원소 안에서만 견준다). 그런 읽기는 원래 값(초기값)만 보아 키가 비었다고 나올 수 있다. 개발 대상에서 이 꼴은 찾지 않았다. 고치는 시험에서 CS 의 사건 여덟에 `max_nodes` 한계가 새로 닿아 이번에는 넣지 않았다.
- 바이트 stride: 바이트 산술(`base + size * i`)로 얻은 행은 원소 크기 1 의 `[*]` 로 남는다. 칸의 일반화와 쓰기의 맞춤은 원소 크기만 보고 행의 형식(크기)은 검사하지 않는다.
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

행 복사(추출기). 목적지에 변수 첨자가 있는 복사(`*tw = INIT[i]`, `G.T[i] = INIT[i]`)는 같은 배열의 어느 행을 읽든 그 읽기를 덮는다. 복사가 목적지 형식의 객체 하나이고(길이가 그 형식의 크기이고 한 원소 안에 든다) 원소 크기가 같고 원본이 목적지와 같은 형식이면, 읽기는 원본의 같은 필드를 본다(`copy_from` 이 그 필드의 값이다). 행은 고정하지 않는다(원본의 모든 행). 그러지 못하면 원본 객체 전체가 값이다. 읽기가 복사한 바이트의 처음에서 시작한다고 알 수 없으면(필드가 다르거나, 길이를 모르거나 여러 원소에 걸친 복사가 변수 첨자로 시작하면) 원본 안의 거리를 모르는 것이고, 그 값은 `{"k":"unknown","why":"copy of a whole object read inside it at a distance not known"}` 이다(전에는 원본 객체의 주소를 값으로 두어 첫 필드로 읽혔다). 그 수는 `params.copy_offset_lost` 다(출력에 적힌 것, `bound_hits` 와 같은 단위).

간접 호출의 매개변수(추출기, `calls[].bound`, `params.indirect_target_rule`, `params.indirect_calls`).

- 간접 호출의 대상 집합이 풀리면, 대상 함수의 매개변수를 그 호출의 인자로도 바꾼다. 풀렸다는 것은 포인터 값의 모든 대안이 함수 상수나 널이라는 뜻이다(메모리에서 읽은 포인터는 그 위치의 쓰기를 본다).
- 대상 함수마다 조건: 모듈에 정의되어 있고, 인자 수가 같고(가변 인자가 아니고), 주소가 다른 곳으로 새지 않고, 묶이지 않는 호출이 닿지 않는다. 조건을 채우지 못한 함수는 어느 호출에도 묶지 않고 전과 같이 `param` 대안을 가진다. 묶은 함수가 내부 연결이면 `param` 대안이 없어지고, 외부 연결이면 남는다.
- 주소가 새지 않는다는 것: 함수의 주소와 그 주소를 실을 수 있는 값(그 주소를 담은 상수, 그 주소를 담은 객체에서 읽은 값 가운데 추출기가 읽은 값에 그 함수가 있거나 값을 모르는 것, 그 둘의 `phi`·`select`)은 불리거나 비교되거나(`icmp`), 다른 모듈이 보지 못하는 객체(지역 변수, 내부 연결 전역)에 담길 뿐이다. 담은 객체도 모듈 안에 머물러야 한다. 그 주소는 오프셋을 더하고, 읽고, 쓰고, 비교하고, 다른 그런 객체로 복사해 나가고(`memcpy` 의 원본), 모듈에 정의된 함수에 넘길 수 있다(그 매개변수를 같은 방법으로 따라간다. 간접 호출이면 대상이 따로 둔 것 없이 풀리고 모두 모듈에 정의된 것일 때 그 대상들의 매개변수). 그 밖은 샌 것이다: 다른 호출의 인자로 넘김, 반환, 정수로 바꿈, 메모리에 저장(담은 객체의 주소를 저장하는 것도), 외부 연결 전역의 초기값, 다른 모듈이 보는 메모리(외부 연결 전역, 알 수 없는 포인터)로의 저장이나 복사.
- 묶이지 않는 호출이 닿는다는 것: 대상을 풀지 못한 간접 호출 가운데 인자 수가 같은 것이 있음, 대상이 풀린 호출이 그 함수에 인자 수가 다르게 닿음, 대상이 풀렸으나 묶이지 않는 호출(아래 자기 인자 조건, 묶을 대상이 없음)이 그 함수에 닿음. 마지막 것은 다른 호출을 묶지 못하게 할 수 있어 바뀌지 않을 때까지 되풀이한다.
- 호출이 포인터를 담은 객체를 자기 인자로 넘기면(`passed_to (indirect)`), 대상이 모두 묶일 때만 받는다.
- 묶은 호출의 쓰기: 대상이 모두 묶이고 따로 둔 대안이 없으면 그 호출은 직접 호출처럼 대상 함수 안의 쓰기로만 보인다. 그렇지 않으면(묶지 못한 대상이 있거나 규칙 `module` 이 대안을 따로 두었으면) 포인터로 부르는 호출의 쓰기(`passed_to (indirect)`, 포인터 인자를 쓸 수 있음)도 남는다.
- 색인은 직접 호출만으로 한 번 만들고, 그 색인에서 읽은 대상으로 묶어 다시 만든다. 읽은 묶음이 만든 묶음과 같아질 때까지(4 번까지) 되풀이하고, 같아지지 않으면 묶지 않는다(`not_settled`).
- 규칙(`--indirect-target-rule`, `params.indirect_target_rule`). `exact`(기본값): 위 그대로. `module`: 다른 모듈이 부를 수 있는 함수의 매개변수를 거친 대안(이 모듈에 호출 지점이 있는 외부 연결 함수의 `param` 대안)과 범위를 모르는 쓰기(`maybe_enclosing`)를 따로 두고 센다(`alternatives_set_aside`, 묶은 호출의 것만). 범위를 모르는 쓰기는 포인터가 든 객체의 주소를 다른 호출에 넘긴 것이므로, 그 객체에 담긴 함수는 주소가 샌 것이 되어 묶이지 않는다. 그래서 `module` 로 묶이는 것은 매개변수 대안만 따로 둔 호출이다. 개발 대상에서는 두 규칙 모두 묶이는 호출이 없다(`cs_table_processing.c:252`, `cfe_es_api.c:1554` 는 주소가 샘. "알려진 빈 곳"). 어느 것을 기본으로 할지는 정하지 않았다.
- 수: `sites`, `indirect_sites_bound`, `indirect_targets_unresolved`, `unresolved_by_reason`(`value_not_a_function`, `callers_in_other_modules`, `writers_of_unknown_extent`, `own_argument_written_and_not_every_target_bound`, `no_target_can_be_bound`; 호출 하나가 여럿에 들 수 있다), `alternatives_set_aside`, `arity_mismatch`, `address_escapes`, `reached_by_a_call_not_bound`, `targets_not_defined`(이 넷은 (호출, 대상) 쌍), `index_passes`, `not_settled`.
- Pass 4 의 실행 문맥은 이 묶음을 따라가지 않는다(4 절, 매개변수 `follow_resolved_indirect_calls`).

포인터 칸(추출기 SRC 의 `cell`, `params.deref_cells_generalised`).

- 포인터를 메모리에서 읽어 들어간 위치의 쓰기는 그 포인터를 읽은 칸이 같은 것끼리 모은다. 칸의 경로가 같은 뿌리에서 같은 걸음이고, 다른 자리마다 한쪽이 변수 첨자이고 다른 쪽이 상수 첨자이며 원소 크기가 같으면, 다른 칸의 쓰기도 모으고 `"cell":"may"` 를 붙인다. 두 상수 첨자가 다르면 다른 칸이다.
- `cell: "may"` 인 쓰기는 반드시 쓴 것이 아니다. `scope` 가 없어도 Pass 4 는 그 값을 `may` 대안으로만 쓴다(길이 제한 문자열 복사에도). 행 대응의 `dst` 는 붙지 않는다.
- 수는 출력에 적힌 그런 쓰기의 수다(`bound_hits` 와 같은 단위).

Pass 4 에 더한 것: `cell: "may"` 쓰기의 값은 `may`(`cell_may_writers`). 포인터 `phi` 안의 널 대안으로는 읽지 않는다(`null_pointer_alternatives_dropped`). 이미지가 없는 테이블의 내용과 주소에서의 적재(`resource.other_load_paths`)는 5 절.

## 4. 실행 문맥

- 주 task 의 진입 함수: Startup Script 의 진입 기호, 코어 서비스 표의 `TaskMain`(표 하나로 선언하는 cFE 에서는 `FuncPtrUnion` 안의 함수. 3.11 절).
- 자식 task: `CFE_ES_CreateChildTask`, `OS_TaskCreate` 에 넘긴 함수 포인터.
- 콜백: 타이머, 시간 동기 콜백, 테이블 검증 함수처럼 API 에 넘긴 함수 포인터. 어느 task 에서 불리는지는 모델에 적는다.
- 함수마다 "어느 진입 함수에서 닿는가"를 직접 호출 그래프로 구한다. 간접 호출로만 닿는 함수는 `tasks: []` 와 까닭을 남긴다.
- 라이브러리 함수 안의 API 호출은 그 함수를 부른 앱의 task 로 귀속한다(Pass 4 에서 모듈 사이 호출을 이어서).

### 4.1 임시 규칙

사례에 모델을 적용해 보다가 드러난 빈 곳이다(`docs/case_applicability.md`). 첫 측정 뒤에 다시 본다.

- 기동 문맥(코어를 띄우고 시작 스크립트의 앱을 적재하는 문맥)은 ES 의 문맥으로 둔다(`CFE_ES:startup`).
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
- 주소에서의 적재: 키를 읽은 테이블을 같은 모듈의 적재 호출이 주소에서도 적재하면(모델에서 `what` 이 매개변수 `load_source_type_whats` 인 인자가 그 인자의 `values.address` 값을 가짐. `CFE_TBL_Load` 의 `CFE_TBL_SRC_ADDRESS`), 사건의 `resource.other_load_paths` 에 그 호출을 적는다(`call`, `api`, `loc`, `source: "address"`, `table`). 관계의 `evidence` 에도 옮긴다. 근거일 뿐 키 대안으로 더하지 않는다. 개발 대상에서 이런 적재는 CS 의 `cs_table_processing.c:832` 하나다(메모리의 기본 정의 표에서 적재). 그런 사건의 수는 `run.json` 의 `stats.events_with_other_load_paths`.
- 기본 이미지가 없는 테이블: 프로그램이 그 주소로 내용을 쓰면(읽은 위치에 `store`, `copy_from`, `fmt`, `bounded_string` 쓰기가 있으면) 그 쓰기가 내용이다. 이미지가 없다는 것은 까닭으로 남기지 않고 센다(`table_without_default_image_filled_by_program`, `stats.tables_without_default_image_filled_by_program`). 쓰기가 없으면 전과 같이 `no default table image named <이름>` 이다.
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
- 3.12 절의 규칙은 fixture 다섯으로 본다: 행 복사의 필드 거리(`q_copy_row_offset.c`: 다른 형식, 두 행 복사, 형식 없는 원본은 값을 모름), 간접 호출의 매개변수(`r_indirect_bind.c`: 묶는 것과 묶지 않는 것 — 다른 모듈이 쓰는 포인터, 주소가 샘, 인자 수, 대상을 모르는 호출), 담은 객체를 거쳐 새는 주소와 자기 인자, 묶은 호출의 쓰기(`u_indirect_escape.c`), 규칙 `exact` 와 `module` 의 차이(`s_indirect_module.c`), 포인터 칸(`t_deref_cell.c`: `[*]` 대 `[4]` 는 가능한 쓰기, `[3]` 대 `[4]` 는 아님, 가능한 쓰기에는 `dst` 가 없음). Pass 4 쪽은 `tool/tests/resdep/test_table_contents.py` 다.
- Pass 4–5 의 시험은 `tool/tests/resdep/` 에 있다. 손으로 만든 facts 를 쓴다. `test_scripts.py` 는 스크립트의 두 부분을 본다: `build_bitcode.py` 의 cpu 별 테이블 규칙, `dev_summary.py` 가 기록에 쓰는 경로.
- 대상 구성 전체를 한 번 돌리는 smoke 시험을 둔다.
- facts 의 형식 검사(`FactsDirTests`)는 `RESDEP_FACTS_DIR` 가 있을 때만 돈다. `run_dev.sh` 는 추출 단계 뒤에 방금 쓴 facts 로 이 검사를 돌린다. 묶음마다 실행한 수와 건너뛴 수를 `tests.tsv` 에 적는다. 건너뛴 시험은 실행한 수에 넣지 않는다.

## 8. 기록하는 매개변수

분석의 한계값(값 추적 깊이, 호출 문맥 깊이, `phi` 대안의 수)은 실행 기록에 값과 함께, 그 한계에 닿아 `unknown` 이 된 횟수를 남긴다.

추출기의 간접 호출 규칙(`indirect_target_rule`)은 facts 의 `params` 와 `extract_run.json` 의 `params` 에 남고, 그 규칙과 행 복사·포인터 칸의 수는 `extract_run.json` 의 `rule_counts` 에 모듈을 더해 남는다(3.12 절). `run_dev.sh --indirect-target-rule` 로 바꾼다. 분석이 기대는 가정(테이블 내용은 기본 이미지)은 `run.json` 의 `assumptions` 에 남는다(5 절).

대상이 정하는 매개변수(`core_object_table`, `psp_base_modules`, 근거 줄을 바꾸는 `startup_no_entry_evidence`)는 그 대상의 `target.yaml` `analysis_params` 에 근거 줄과 함께 적고, 실행할 때 `--param` 으로 넘긴다. 값은 `run.json` 의 `params` 에 남는다.

조건 평가의 매개변수도 같다: `guard_initial_zero`(처음 0 을 판정에서 빼는 규칙. 기본값 `drop_when_copy_proven`), `caller_guard_depth`(호출한 쪽을 몇 단계 보는가), `max_rows`(행 조합의 수), `guard_values_shown`, `guard_writers_shown`. 값은 `run.json` 의 `params`, 횟수는 `run.json` 의 `activity` 에 있다(`unpinned_guard_reads` 의 `initial_zero_sources_dropped`, `initial_zero_sources_kept`, `guard_weak_sources_dropped`, 그리고 `bound_hits`, `callers.bound_hits`). 단위는 3.10 절 "수의 단위"에 있다. 추출기의 `guard_depth` 가 조건의 피연산자를 자른 횟수는 `activity.guards_cut_by_guard_depth` 다. `stores` 절과 `calls` 의 `guards` 안에서 잘린 것은 추출기의 `bound_hits` 에 넣지 않는다(그 수는 API 인자와 호출의 guard 에 대한 것으로 둔다).
