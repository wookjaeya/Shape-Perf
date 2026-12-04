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
               [--max-depth 8] [--max-alts 16] [--guard-depth 2] [--max-nodes 400] [--zero-run 4] \
               [--indirect-target-rule exact|module]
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

`--indirect-target-rule` 은 간접 호출의 대상을 "풀렸다"고 보는 규칙이다(아래 "간접 호출의 매개변수"). 기본값 `exact`. 값은 `params.indirect_target_rule` 에 남는다.

한계에 닿은 값에는 `"cut":"<이름>"` 이 붙는다. `params.bound_hits` 는 이름별 표시의 수다(API 인자, 결과 검사, guard, 간접 호출 대상에 적힌 것. 전역 초기값 안의 것은 세지 않는다). `params.api_args_cut` 은 표시를 하나라도 담은 API 인자의 수, `params.api_args` 는 API 인자 전체의 수다.

## API 목록 입력(3.2 절)에 덧붙인 것

- 인자에 `via` 를 받는다(모델의 `via`). `"via":"location"` 인 key 포인터는 주소 자체가 키다(메시지 버퍼). 이때는 가리키는 바이트에 쓴 것을 모으지 않는다.
- 그 밖의 key 포인터는 이름이나 경로로 보고, 가리키는 문자 배열에 쓴 것을 `from` 으로 모은다. 상수 문자열이면 `str` 로 접는다.
- API 항목의 다른 키(`proto`, `header` 같은 것)는 읽지 않는다. 객체가 아닌 항목은 건너뛴다.

## facts 에 덧붙인 것(3.3–3.5 절)

- 맨 위에 `tool`(이름, 판, LLVM 판, 입력 sha256)과 `params`(한계값, `passes`, 횟수). 횟수에 더한 것: `copy_offset_lost`(아래 "복사"), `deref_cells_generalised`(아래 "포인터 칸"), `indirect_target_rule` 과 `indirect_calls`(아래 "간접 호출의 매개변수"). 셋 다 출력에 적힌 횟수다(`bound_hits` 처럼 API 인자, 결과 검사, 간접 호출 대상에 적힌 것. guard 와 `stores` 절 안의 것은 세지 않는다). 이 필드가 없는 facts(전에 쓴 것)도 읽는다.
- `calls[]`: 매개변수를 묶은 간접 호출에 `bound`(묶은 대상 함수의 이름. 이름 순).
- `functions[]`: 소스 이름이 다르면 `src_name`.
- `calls[]`: 간접 호출에 `target`(호출한 포인터의 값). LLVM 내장 함수(`llvm.*`)는 적지 않는다.
- `api_calls[].args[]`: `role`.
- `result`: `returned`(결과를 그대로 반환한다). `tests[]` 에 `site`, 결과가 `phi` 나 메모리(지역 변수에 저장했다가 다시 읽기)를 거쳐 검사되면 `phi: true`, 부호 없는 비교면 `unsigned: true`.
- 결과를 담은 지역 변수의 주소가 다른 함수로 넘겨지면 mem2reg 가 그 변수를 SSA 로 바꾸지 못한다. 이때 `guards` 의 `lhs` 는 `ret` 이 아니라 그 변수의 `load` 이고, `from` 에 그 `ret` 과 `passed_to` 가 함께 든다.
- `guards[]`: 부호 없는 비교면 `unsigned: true`. switch 는 `op: eq`, `rhs` 는 case 값들의 `phi`, 기본 경로로 가면 `taken: false`. 조건이 비교가 아니면 `lhs != 0` 으로 적는다.
- `guards[]` 에 더한 것(`docs/design.md` 3.10 절): `bits`(비교하는 폭. 포인터는 포인터 폭), `lext`/`rext`(피연산자가 `zext` 면 `"z"`, `sext` 면 `"s"`), `switch: true`, `lvar`/`rvar`(정수 비교의 피연산자를 첨자 변수로 볼 때의 이름. 그 값이 실제로 첨자로 쓰였는지는 말하지 않는다).
- `calls[]`: 그 모듈에 정의된 함수를 직접 부르는 호출에 `guards`(API 가 아닌 것만. 조건이 없으면 필드도 없다).
- `stores[]`: guard 피연산자 안에 쓰기로 나온 명령마다 `sid`, `in`, `site`, `guards`(그 명령을 지배하는 분기), `sure`. `sure: true` 는 둘러싼 루프가 모두 머리로만 나가고, 함수 입구에서 그 명령까지 지배 사슬의 이웃한 블록이 뒤지배 또는 지배하는 분기 쪽으로 이어진다는 뜻이다. 이어지지 않는 구간의 분기는 `gap: true` 로 `guards` 에 더한다(구간은 블록 16 개까지, 같은 루프 안에서만. 넘으면 `sure: false`). 이 절 안의 값에는 `sid` 를 더 적지 않고, 한계에 닿은 횟수도 `bound_hits` 에 넣지 않는다.
- `globals[]`: `linkage`, `size`(바이트).
- `param_flows[]`: `role`. SSA 의존으로 찾은 것과, API 인자 값에 남은 `param`(쓴 값, 포맷 인자 안까지)에서 찾은 것을 합친다.

AV:

- `int`: 최상위 비트가 1 이면 부호 있는 값 `s` 도 적는다. 널 포인터는 포인터 폭의 `int` 0 이다.
- `str`: 전역의 문자 배열 초기값이면 배열 크기 `len`.
- `load`: 정수를 읽으면 그 폭 `bits`.
- `ret`: 그 호출이 API 호출이면 `api_call`.
- `binop`: 부호 없는 비교면 `unsigned: true`. 비교도 `binop` 이다(`op` 는 `eq|ne|lt|le|gt|ge`). guard 와 결과 검사의 피연산자 안에서는 연산이 이루어지는 폭 `bits` 도 적는다(비교는 피연산자의 폭).
- guard 와 결과 검사의 피연산자 안에서, 상수가 아닌 값을 자르는 `trunc` 는 그 값에 `"trunc": <비트>` 로 남긴다. 늘리는 형 변환은 값에 남기지 않는다(맨 바깥 것만 `lext`/`rext`).
- 전역 초기값을 적는 종류 세 개: `{"k":"struct","fields":[...]}`, `{"k":"array","len":N,"elems":[...]}`, `{"k":"zeros","n":N,"bytes":B}`. `elems` 안의 `zeros` 는 원소 N 개를 대신한다. 모두 0 인 구조체 필드 하나는 `{"k":"zeros","n":1,...}` 이다. 문자 배열은 NUL 뒤가 모두 0 이면 `str`, 아니면 바이트 배열이다.

LOC:

- path 끝에서 거리가 0 인 걸음(`{"field":0}`, `{"index":0}`)은 적지 않는다. IR 이 `&G.첫필드` 를 `@G` 로 접어 두 주소를 가를 수 없기 때문이다. 그래서 `&G.Msg` 의 `Msg` 가 첫 필드이면 path 는 `[]` 다.
- 형식으로 내려갈 수 없는 바이트 거리는 `{"offset":n}` 이다.
- 변수 첨자 걸음은 그 첨자인 SSA 값의 이름을 가진다: `{"index":"*","var":"<함수>:<이름>","n":<원소 수>}`. 이름은 `%<명령 번호>`, `arg<k>`(뒤에 거친 확장 `:z`, `:s`), 또는 루프 계수기 `iv<머리 블록 번호>:<시작>:<걸음>` 이다. 계수기 이름은 정수 계수기(`i = phi(c, i + s)`)와 원소 단위로 나아가는 포인터(`p = phi(&A[c], p + s)`)에 같이 쓴다. `phi` 의 들어오는 값이 둘이고 걸음이 상수일 때만이다. `n` 은 배열 길이를 알 때만 적는다.
- 이름을 붙이지 않는 경우: 이미 변수 첨자인 걸음에 또 변수를 더할 때, 0 이 아닌 상수 원소에서 시작한 정수 첨자, 상수 전역을 변수 첨자로 읽어 원소들의 `phi` 로 접은 값.
- 이름을 지우는 경우(3.10 절): `phi` 를 지나는 값에서 그 `phi` 의 블록을 엄격히 지배하지 않는 블록의 변수, 매개변수를 인자로 바꿀 때와 반환값을 접을 때 호출한 함수의 것이 아닌 변수, 변수만 다른 두 대안을 합칠 때. 대안을 가르는 기준에는 변수를 넣지 않으므로 값의 구조와 한계에 닿는 횟수는 변수가 없을 때와 같다.
- 지역 변수 이름은 디버그 정보에서 온다. 같은 이름이 또 있으면 `#2`, SROA 가 나눈 조각이면 `@<바이트>` 를 붙인다. 이름이 없으면 `tmpN`.

SRC:

- `fn`: 쓴 라이브러리 함수(`snprintf`, `strncpy`, `memcpy`, `memset` ...).
- `scope`: 쓰기가 읽은 위치와 꼭 맞지 않을 때. `enclosing` 은 더 큰 쓰기, `maybe_enclosing` 은 크기를 모르는 쓰기(첫 필드의 주소가 전역의 주소로 접힌 경우), `part` 는 일부만 쓰기.
- `{"passed_to":"F","arg":i,"site":...}`: 그 위치의 주소가 정의되지 않은 함수나 간접 호출(`"(indirect)"`), 또는 API 목록이 말하지 않는 API 인자로 넘겨졌다. 거기서 쓰였을 수 있다.
- strcpy 류는 `{"fmt":"%s","args":[원본]}` 로, memset 은 `store` 로 적는다. 포맷 문자열이 상수가 아니면 `fmt: null`.
- `copy_from` 은 읽은 위치에 해당하는 원본 위치의 값이다(상수 거리와 변수 첨자 모두). 복사: 목적지에 변수 첨자가 있는 복사(`*tw = INIT[i]`, `G.T[i] = INIT[i]`)는 같은 배열의 어느 행을 읽든(상수 첨자든 변수 첨자든) 그 읽기를 덮는다. 복사가 목적지 형식의 객체 하나이고(길이가 그 형식의 크기이고 한 원소 안에 든다) 원소 크기가 같고, 원본이 목적지와 같은 형식으로 보일 때 원본의 같은 필드를 읽는다(행은 고정하지 않는다: 원본의 모든 행). 그러지 못하면 원본 객체 전체(`addr`)가 값이다. 다만 읽기가 복사한 바이트의 처음에서 시작한다고 알 수 없으면(필드가 다르거나, 변수 첨자로 시작한 복사의 길이를 모르거나 여러 원소에 걸치면) 원본 안의 거리를 모르는 것이고, 값은 `{"k":"unknown","why":"copy of a whole object read inside it at a distance not known"}` 이다. 그 수는 `params.copy_offset_lost`.
- `"cell":"may"`(포인터 칸): 포인터를 메모리에서 읽어 들어간 위치의 쓰기는 그 포인터를 읽은 칸(`*(칸)`)이 같은 것끼리 모은다. 칸의 경로가 한 자리에서 변수 첨자 대 상수 첨자로만 다르면(원소 크기가 같고 나머지가 같다) 다른 칸의 쓰기도 모으고 `cell: "may"` 를 붙인다. 그 쓰기는 가능한 쓰기일 뿐이다(`scope` 가 없어도 반드시 쓴 것이 아니다). 두 상수 첨자가 다르면(`[3]` 과 `[4]`) 다른 칸이다. 첨자 변수가 붙은 `dst` 는 적지 않는다. 출력에 적힌 수는 `params.deref_cells_generalised`.
- 호출의 `guards` 와 `calls` 의 `guards` 안에 든 쓰기에는 `sid`(번호)와 `in`(그 쓰기가 든 함수)을 적는다. 번호는 `stores` 절의 기록을 가리킨다.
- `store` 가 읽은 위치를 꼭 맞게 쓰고 목적지 경로에 첨자 변수가 있으면 `dst`(목적지 경로)와 `in`(그 저장이 든 함수)을 적는다. base 가 전역, 지역, 또는 그런 곳에서 상수 걸음으로 읽은 포인터일 때만이다. 같은 저장이 여러 포인터 대안으로 닿고 변수가 다르면 적지 않는다.

## 값 추적 규칙

- 정수 상수, 상수 문자열(GEP 를 거쳐 상수 전역의 NUL 앞까지), 함수 상수.
- 주소는 GEP 의 원본 원소 형식으로 path 를 만든다. `i8` GEP 는 DataLayout 의 바이트 거리로 필드와 첨자를 되찾는다. 상수가 아닌 첨자는 `"*"`.
- 읽기는 `load` 와 그 위치에 쓴 것들이다. 전역은 모듈 전체에서, 지역은 그 함수(와 그 주소를 받은 정의된 함수) 안에서 모은다. API 의 out 인자로 넘긴 주소는 `api_out`.
- 포인터를 읽어서 다시 들어간 위치는 `base` 가 AV 인 LOC 다(3.4 절의 두 전형).
- 상수 전역을 변수 첨자로 읽으면 원소들의 `phi` 다.
- `phi`/`select` 는 대안, 형 변환과 정수 자르기·늘리기는 그대로 통과, 두 쪽이 상수인 산술은 접는다.
- 매개변수: 모든 호출자가 모듈 안에 있으면(내부 연결이고 주소를 넘기지 않음) 호출 지점의 실제 인자로 바꾼다. 밖에서 부를 수 있으면 `param` 도 대안으로 남는다.
- 간접 호출의 매개변수: 아래 조건을 모두 채우면 포인터로 부르는 함수의 매개변수를 그 간접 호출의 인자로도 바꾼다(호출 지점에 더한다).
  - 대상: 간접 호출의 포인터 값의 대안이 모두 함수 상수나 널이다. 메모리에서 읽은 포인터는 그 위치의 쓰기(`init`, `store`, `copy_from`)의 값을 본다. 다른 모듈이 쓰는 전역(이 모듈에서 선언만 한 것), API 의 out 인자, 정의 없는 함수에 넘긴 주소(`passed_to`), 일부만 쓰기(`part`), 그 밖의 값이 있으면 풀리지 않은 것이다. 그 호출 자신이 포인터를 담은 객체를 인자로 넘긴 쓰기(`passed_to (indirect)`)는 대상이 모두 묶일 때만 받는다(그때 그 호출의 쓰기는 대상 함수 안의 쓰기로 보인다).
  - 규칙 `exact`(기본값): 위 그대로. 규칙 `module`: 다른 모듈이 부를 수 있는 함수의 매개변수를 거친 대안(그 함수의 `param` 대안. 이 모듈에 호출 지점이 있는 외부 연결 함수)과 범위를 모르는 쓰기(`maybe_enclosing`)는 따로 두고 센다(`alternatives_set_aside`).
  - 대상 함수: 이 모듈에 정의되어 있고, 인자 수가 같고(가변 인자가 아니고), 주소가 다른 곳으로 새지 않고, 묶이지 않는 호출이 닿지 않는다. 그렇지 않은 함수는 어느 호출에도 묶지 않는다.
  - 새지 않는 것: 함수의 주소와 그 주소를 실을 수 있는 값(그 주소를 담은 상수, 그 주소를 담은 객체에서 읽은 값 가운데 읽은 값에 그 함수가 있거나 값을 모르는 것, `phi`·`select`)은 불리거나 비교되거나(`icmp`), 지역 변수나 내부 연결 전역에 담길 뿐이다. 담은 객체의 주소는 오프셋, 읽기, 쓰기, 비교, 그런 다른 객체로의 복사(`memcpy` 원본), 모듈에 정의된 함수로의 전달(그 매개변수를 따라간다. 간접 호출은 대상이 따로 둔 것 없이 풀리고 모두 정의된 것일 때 그 대상들의 매개변수)에만 쓰인다. 그 밖은 샌 것이다: 다른 호출의 인자, 반환, 정수 변환, 메모리에 저장(담은 객체의 주소도), 외부 연결 전역의 초기값, 외부 연결 전역이나 알 수 없는 포인터로의 저장·복사. 모듈 하나 안에서 본다(빌드의 다른 모듈이 그 전역을 쓰는지는 보지 않는다).
  - 묶이지 않는 호출이 닿는 것: 대상을 풀지 못한 간접 호출 가운데 인자 수가 같은 것, 인자 수가 다르게 닿는 풀린 호출, 풀렸으나 묶이지 않는 호출(자기 인자 조건, 묶을 대상 없음). 마지막 것은 바뀌지 않을 때까지 되풀이한다.
  - 묶은 호출의 쓰기: 대상이 모두 묶이고 따로 둔 대안이 없을 때만 그 호출은 대상 함수 안의 쓰기로만 보인다. 그렇지 않으면 포인터로 부르는 호출의 쓰기(`passed_to (indirect)`)도 남는다.
  - 묶은 함수가 내부 연결이면 `param` 대안이 없어진다(호출자를 다 안다). 외부 연결이면 남는다.
  - 색인을 두 번 이상 만든다. 첫 판은 직접 호출만으로 만들고, 그 색인에서 대상을 읽어 묶고 다시 만든다. 읽은 묶음이 만든 묶음과 같을 때까지(4 번까지) 되풀이하고, 같아지지 않으면 하나도 묶지 않는다(`not_settled`).
  - 수(`params.indirect_calls`): `sites`(간접 호출 수), `indirect_sites_bound`, `indirect_targets_unresolved` 와 그 까닭별 수(`unresolved_by_reason`: `value_not_a_function`, `callers_in_other_modules`, `writers_of_unknown_extent`, `own_argument_written_and_not_every_target_bound`, `no_target_can_be_bound`. 한 호출이 여럿에 들 수 있다), `alternatives_set_aside`(묶은 호출의 것), `arity_mismatch`, `address_escapes`, `reached_by_a_call_not_bound`, `targets_not_defined`((호출, 대상) 쌍), `index_passes`, `not_settled`.
- 정의된 함수의 반환값은 실제 인자를 넣고 반환식을 평가해 접는다. 못 접으면 `ret`.
- 결과 검사는 결과가 지역 변수에 담겼다가 검사되어도 찾는다. `guards` 는 지배 트리로 찾은, 호출 지점을 지배하는 조건 분기다. `in_loop` 은 LoopInfo. `loops` 는 호출을 둘러싼 루프의 머리 블록 번호(안쪽이 먼저)이고, 계수기 이름 `iv<b>` 의 `b` 와 같은 수다. `api_calls` 와, 그 모듈에 정의된 함수(API 가 아닌 것)로 가는 `calls` 의 직접 호출에 적는다.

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

- 간접 호출의 대상은 위 조건에서만 매개변수에 묶는다. 묶어도 반환값은 접지 않는다(`unknown: indirect call`). 행은 고정하지 않는다: 행마다 다른 처리기를 담은 표(`tw->UpdateHandler(tw)`)에서는 묶은 처리기가 모든 행의 인자로 묶인다(받는 쪽이 고르는 콜백의 행 고정은 하지 않는다).
- 원소 안에서 시작해 다음 원소로 넘어가는 복사는 다음 원소의 앞 필드를 읽는 읽기에 맞춰지지 않는다(필드는 한 원소 안에서만 견준다).
- 포인터 칸의 일반화(`cell: "may"`)는 원소 크기만 맞춘다. 바이트 산술(`base + size * i`)로 얻은 행은 원소 크기 1 의 `[*]` 로 남으므로, 다른 형식의 행끼리도 같은 칸으로 볼 수 있다(바이트 stride 는 검사하지 않는다).
- 정의되지 않은 함수에 넘긴 주소는 `passed_to` 로만 적는다.
- guard 는 호출이 든 함수 안의 지배 분기만이다. 호출한 쪽 함수의 조건, 찾기 함수가 돌려준 포인터가 널인가 같은 간접 조건은 그 호출의 guard 가 아니다.
- 루프를 도는 값은 대안을 펼치지 않는다(`loop-carried value`). 다만 루프에서 원소 단위로 나아가는 포인터(`p = phi(처음, p + k)`)는 처음 위치의 `{index:"*"}` 로 적는다(fixture j).
- IR 만으로는 `&G` 와 `&G.첫필드` 를 가를 수 없다. key 포인터의 형식은 API 목록의 `via` 로 정한다.
