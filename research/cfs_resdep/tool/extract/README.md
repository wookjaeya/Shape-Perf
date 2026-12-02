# resdep-extract (Pass 1–3)

모듈 하나의 bitcode 를 읽어 `facts/<module>.json` 을 쓴다. 형식은 `docs/design.md` 3.2–3.5 절을 따른다. 이 글에는 그 절에 없는 것, 곧 덧붙인 키와 정한 해석만 적는다.

## 만들기

```sh
cmake -S tool/extract -B $W/build/extract -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build $W/build/extract
```

LLVM 18(`llvm-18-dev`)과 C++17 컴파일러가 필요하다. 산출물은 저장소 밖(`$W`)에 둔다.

## 실행

```sh
resdep-extract --module cs --apis apis.json --in $W/targets/<구성>/bc/cs.bc \
               --out $W/run/<실행>/facts/cs.json \
               [--max-depth 8] [--max-alts 16] [--guard-depth 2] [--max-nodes 400] [--zero-run 4]
```

- 분석 전에 모든 함수에 `mem2reg`, `sroa` 를 돌린다(새 pass manager). 목록은 `params.passes` 에 남는다.
- 모듈 이름에 `/` 가 있으면(`tables/<이름>`) 출력 디렉터리를 만든다.
- 같은 입력이면 같은 바이트를 쓴다. 호출 번호(`<module>#<n>`)는 모듈의 함수 순서, 그 안의 명령 순서로 매긴다.

## 한계값

| 이름 | 기본값 | 뜻 |
|---|---|---|
| `max_depth` | 8 | API 인자의 값을 따라가는 걸음 수. 매개변수에서 호출 지점으로, 정의된 함수의 반환값으로, 위치에 쓴 값으로 한 걸음씩 |
| `guard_depth` | 2 | 결과 검사(`result.tests`)와 `guards` 의 피연산자에 쓰는 같은 한계 |
| `max_alts` | 16 | `phi` 대안의 수, 한 위치의 `from` 수, 변수 첨자로 고르는 초기값 원소의 수 |
| `max_nodes` | 400 | 값 하나의 노드 수 |
| `zero_run` | 4 | 전역 초기값에서 0 인 원소가 이만큼 이어지면 `zeros` 하나로 적는다. 표기 규칙이고 분석 한계가 아니다 |

한계에 닿은 값에는 `"cut":"<이름>"` 이 붙는다. `params.bound_hits` 는 이름별 표시의 수다(API 인자, 결과 검사, guard, 간접 호출 대상에 적힌 것. 전역 초기값 안의 것은 세지 않는다). `params.api_args_cut` 은 표시를 하나라도 담은 API 인자의 수, `params.api_args` 는 API 인자 전체의 수다.

## API 목록 입력(3.2 절)에 덧붙인 것

- 인자에 `via` 를 받는다(모델의 `via`). `"via":"location"` 인 key 포인터는 주소 자체가 키다(메시지 버퍼). 이때는 가리키는 바이트에 쓴 것을 모으지 않는다.
- 그 밖의 key 포인터는 이름이나 경로로 보고, 가리키는 문자 배열에 쓴 것을 `from` 으로 모은다. 상수 문자열이면 `str` 로 접는다.
- API 항목의 다른 키(`proto`, `header` 같은 것)는 읽지 않는다. 객체가 아닌 항목은 건너뛴다.

## facts 에 덧붙인 것(3.3–3.5 절)

- 맨 위에 `tool`(이름, 판, LLVM 판, 입력 sha256)과 `params`(한계값, `passes`, 횟수).
- `functions[]`: 소스 이름이 다르면 `src_name`.
- `calls[]`: 간접 호출에 `target`(호출한 포인터의 값). LLVM 내장 함수(`llvm.*`)는 적지 않는다.
- `api_calls[].args[]`: `role`.
- `result`: `returned`(결과를 그대로 반환한다). `tests[]` 에 `site`, 결과가 `phi` 나 메모리(지역 변수에 저장했다가 다시 읽기)를 거쳐 검사되면 `phi: true`, 부호 없는 비교면 `unsigned: true`.
- 결과를 담은 지역 변수의 주소가 다른 함수로 넘겨지면 mem2reg 가 그 변수를 SSA 로 바꾸지 못한다. 이때 `guards` 의 `lhs` 는 `ret` 이 아니라 그 변수의 `load` 이고, `from` 에 그 `ret` 과 `passed_to` 가 함께 든다.
- `guards[]`: 부호 없는 비교면 `unsigned: true`. switch 는 `op: eq`, `rhs` 는 case 값들의 `phi`, 기본 경로로 가면 `taken: false`. 조건이 비교가 아니면 `lhs != 0` 으로 적는다.
- `globals[]`: `linkage`, `size`(바이트).
- `param_flows[]`: `role`. SSA 의존으로 찾은 것과, API 인자 값에 남은 `param`(쓴 값, 포맷 인자 안까지)에서 찾은 것을 합친다.

AV:

- `int`: 최상위 비트가 1 이면 부호 있는 값 `s` 도 적는다. 널 포인터는 포인터 폭의 `int` 0 이다.
- `str`: 전역의 문자 배열 초기값이면 배열 크기 `len`.
- `load`: 정수를 읽으면 그 폭 `bits`.
- `ret`: 그 호출이 API 호출이면 `api_call`.
- `binop`: 부호 없는 비교면 `unsigned: true`. 비교도 `binop` 이다(`op` 는 `eq|ne|lt|le|gt|ge`).
- 전역 초기값을 적는 종류 세 개: `{"k":"struct","fields":[...]}`, `{"k":"array","len":N,"elems":[...]}`, `{"k":"zeros","n":N,"bytes":B}`. `elems` 안의 `zeros` 는 원소 N 개를 대신한다. 모두 0 인 구조체 필드 하나는 `{"k":"zeros","n":1,...}` 이다. 문자 배열은 NUL 뒤가 모두 0 이면 `str`, 아니면 바이트 배열이다.

LOC:

- path 끝에서 거리가 0 인 걸음(`{"field":0}`, `{"index":0}`)은 적지 않는다. IR 이 `&G.첫필드` 를 `@G` 로 접어 두 주소를 가를 수 없기 때문이다. 그래서 `&G.Msg` 의 `Msg` 가 첫 필드이면 path 는 `[]` 다.
- 형식으로 내려갈 수 없는 바이트 거리는 `{"offset":n}` 이다.
- 지역 변수 이름은 디버그 정보에서 온다. 같은 이름이 또 있으면 `#2`, SROA 가 나눈 조각이면 `@<바이트>` 를 붙인다. 이름이 없으면 `tmpN`.

SRC:

- `fn`: 쓴 라이브러리 함수(`snprintf`, `strncpy`, `memcpy`, `memset` ...).
- `scope`: 쓰기가 읽은 위치와 꼭 맞지 않을 때. `enclosing` 은 더 큰 쓰기, `maybe_enclosing` 은 크기를 모르는 쓰기(첫 필드의 주소가 전역의 주소로 접힌 경우), `part` 는 일부만 쓰기.
- `{"passed_to":"F","arg":i,"site":...}`: 그 위치의 주소가 정의되지 않은 함수나 간접 호출(`"(indirect)"`), 또는 API 목록이 말하지 않는 API 인자로 넘겨졌다. 거기서 쓰였을 수 있다.
- strcpy 류는 `{"fmt":"%s","args":[원본]}` 로, memset 은 `store` 로 적는다. 포맷 문자열이 상수가 아니면 `fmt: null`.
- `copy_from` 은 읽은 위치에 해당하는 원본 위치의 값이다(상수 거리와 변수 첨자 모두).

## 값 추적 규칙

- 정수 상수, 상수 문자열(GEP 를 거쳐 상수 전역의 NUL 앞까지), 함수 상수.
- 주소는 GEP 의 원본 원소 형식으로 path 를 만든다. `i8` GEP 는 DataLayout 의 바이트 거리로 필드와 첨자를 되찾는다. 상수가 아닌 첨자는 `"*"`.
- 읽기는 `load` 와 그 위치에 쓴 것들이다. 전역은 모듈 전체에서, 지역은 그 함수(와 그 주소를 받은 정의된 함수) 안에서 모은다. API 의 out 인자로 넘긴 주소는 `api_out`.
- 포인터를 읽어서 다시 들어간 위치는 `base` 가 AV 인 LOC 다(3.4 절의 두 전형).
- 상수 전역을 변수 첨자로 읽으면 원소들의 `phi` 다.
- `phi`/`select` 는 대안, 형 변환과 정수 자르기·늘리기는 그대로 통과, 두 쪽이 상수인 산술은 접는다.
- 매개변수: 모든 호출자가 모듈 안에 있으면(내부 연결이고 주소를 넘기지 않음) 호출 지점의 실제 인자로 바꾼다. 밖에서 부를 수 있으면 `param` 도 대안으로 남는다.
- 정의된 함수의 반환값은 실제 인자를 넣고 반환식을 평가해 접는다. 못 접으면 `ret`.
- 결과 검사는 결과가 지역 변수에 담겼다가 검사되어도 찾는다. `guards` 는 지배 트리로 찾은, 호출 지점을 지배하는 조건 분기다. `in_loop` 은 LoopInfo.

## unknown 의 까닭

`loop-carried value`(루프를 도는 값), `cyclic value`(자기 자신에 기대는 값), `undef`, `indirect call`, `pointer from <명령>`(주소를 따라갈 수 없는 포인터 계산), `load through a non-address`, `value of <명령>`, 한계에 닿은 것(`cut` 과 함께).

## 시험

```sh
tool/tests/extract/run_tests.sh                    # 추출기를 만들고 fixture 시험
RESDEP_FACTS_DIR=$W/run/<실행>/facts tool/tests/extract/run_tests.sh FactsDirTests
tool/tests/extract/run_target.py --extract $W/build/extract/resdep-extract \
    --target $W/targets/<구성> --apis <apis.json> --out $W/run/<실행>/facts
```

`run_target.py` 는 모듈 전체를 돌리고 `extract_run.json`(시간, 한계에 닿은 횟수, API 종류별 호출 수, key 값의 종류)을 쓴다. `tool/tests/extract/apis_provisional.json` 은 헤더의 원형에서 기계적으로 만든 임시 API 목록이다(`make_apis_provisional.py`). 모델(`model/`)에서 만든 목록이 생기면 그것을 쓴다.

## 알려진 한계

- 간접 호출의 대상은 풀지 않는다(`target` 에 값만 적는다).
- 정의되지 않은 함수에 넘긴 주소는 `passed_to` 로만 적는다.
- 루프를 도는 값은 대안을 펼치지 않는다(`loop-carried value`). 다만 루프에서 원소 단위로 나아가는 포인터(`p = phi(처음, p + k)`)는 처음 위치의 `{index:"*"}` 로 적는다(fixture j).
- IR 만으로는 `&G` 와 `&G.첫필드` 를 가를 수 없다. key 포인터의 형식은 API 목록의 `via` 로 정한다.
