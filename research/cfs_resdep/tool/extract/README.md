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
               [--indirect-target-rule exact|module] [--build-symbols build_symbols.json]
               [--member-extent-unsummarised not_applied|handoff_applied|applied]
resdep-extract --list-symbols --module cs --in $W/targets/<구성>/bc/cs.bc --out <symbols.json> [--apis apis.json]
```

- `--list-symbols` 는 facts 대신 그 모듈의 외부 정의(`defines`)와 참조(`references`), 외부 함수마다 매개변수가 가리키는 C 형(`params`: 이름과 크기, 디버그 정보), 가변 인자 함수(`varargs`), 포인터 매개변수로 닿는 바이트의 요약(`reach`: 거리 범위, 완전한가 `complete`/`why`, 넘김 `handoff`, 받은 바이트가 요약 밖으로 나감 `copies`, 찍기만 하는 정수 변환의 위치 `printed`, 서식 때문에 받지 않은 찍기 `print_refused`, 받은 바이트에서 정수로 읽어 찍기만 한 위치 `printed_reads`), 요약과 문자열 훑기의 한계값과 닿은 횟수(`limits`: 같은 이름의 `values` 와 `hits`), 상수 데이터에 C 식별자 꼴로 적힌 문자열(`strings`. `__func__` 같은 컴파일러의 함수 이름 문자열도, 길이와 상관없이 센다), 문자열 훑기가 한계에 닿은 초기값의 수(`strings_cut`)를 쓴다. 한계로 멈춘 요약은 `limit` 에 그 한계의 이름을 적고, `reach_widen` 으로 멈춘 것과 그런 피호출 함수의 범위를 받아들인 것은 `lo`·`hi` 가 부분 값이라 `lo_hi_partial` 을 붙인다. 요약은 받은 바이트에서 읽은 포인터도 따라가고, 그 포인터로 메모리에 닿거나 넘기면 완전하지 않다. 받은 바이트에서 읽은 포인터 아닌 값(정수 따위)을 저장·인자·반환·첨자로 넘기면 `copies`(`hands on a value read from what it received`)에 적는다. `--apis` 를 주면 그 목록의 `print_functions`(모델의 찍기 함수)를 읽어, 주소를 정수로 바꾼 값이 그 함수의 서식 뒤 가변 인자로만 쓰이고 상수 서식이 그 인자를 정수 변환(`%d`·`%x` 따위, `%c`, 폭·정밀도의 `*`)으로 찍고, 서식의 변환이 모두 C 의 변환이며 가변 인자마다 그 변환이 받는 종류(정수, 포인터, `double`, `long double`. `long double` 은 대상의 형만이다: x86 GNU/Linux 대상의 x87 80 비트 형. 그 밖의 대상에서는 `L` 변환이 어느 인자도 받지 않는다)인 변환을 메모리에 닿지 않는 것으로 본다(`docs/design.md` 3.12 절, 5 절). `%s`·`%n` 이나 읽지 못한 서식(`%m` 같은 C 의 변환이 아닌 글자 포함), 인자와 맞지 않는 서식이면 `converted to an integer printed with <까닭>` 이고 `print_refused` 에 남는다. 모듈 자신의 같은 이름 함수(내부 연결)는 찍기 함수가 아니다. 목록을 주지 않으면 그런 변환도 `converted to an integer` 다. `run_target.py` 가 모든 모듈의 것을 `build_symbols.json` 하나로 모아 `--build-symbols` 로 준다(빌드의 닫힌 세계와 멤버 범위 가정, `docs/design.md` 3.12 절과 5 절). 주지 않으면 두 가지 모두 모르는 것으로 둔다(`params.closed_world.known: false`).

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
- `recorded_calls`: `{함수: {"args": [번호...]}}`. 이 함수의 호출을 `calls[]` 에 그 인자의 값(`args`), 조건(`guards`), 루프(`loops`)와 함께 적는다. API 가 아니다. 사건, 쓰기, 횟수는 만들지 않는다. 모델의 `command_code.set_by`(`CFE_MSG_SetFcnCode`)에서 온다(design.md 3.14).

## facts 에 덧붙인 것(3.3–3.5 절)

- 맨 위에 `tool`(이름, 판, LLVM 판, 입력 sha256)과 `params`(한계값, `passes`, 횟수). 횟수에 더한 것: `copy_offset_lost`(아래 "복사"), `copy_rows_pinned`(행이 같이 나아가는 복사에서 읽은 행만 읽은 것), `api_out_key_at`(쓴 호출의 키를 붙인 `api_out`), `deref_cells_generalised`(아래 "포인터 칸"), `views_not_reconciled`(변수의 선언된 형과 맞지 않는 보기의 GEP 수: 바이트 거리로 다시 놓은 것 `placed_by_distance`, 놓지 못한 것 `not_placed`. design.md 3.12), `indirect_target_rule` 과 `indirect_calls`(아래 "간접 호출의 매개변수"). 기록에 더한 것: `closed_world`(빌드의 닫힌 세계, 문자열로 이름이 적혀 내부로 보지 않은 `named_by_strings`), `member_extent`(멤버 범위 가정을 적용한 호출과 수, 주소 대안마다. `kept_unplaced_by_pointer_distance` 는 다른 포인터와의 차가 있어 담긴 주소를 놓지 못한 변수 수), `limits`(판정의 한계값과 닿은 횟수). 셋 다 출력에 적힌 횟수다(`bound_hits` 처럼 API 인자, 결과 검사, 간접 호출 대상에 적힌 것. guard 와 `stores` 절 안의 것은 세지 않는다). 이 필드가 없는 facts(전에 쓴 것)도 읽는다.
- `calls[]`: 매개변수를 묶은 간접 호출에 `bound`(묶은 대상 함수의 이름. 이름 순). 받는 쪽이 고르는 콜백이면 `pinned`(`fn`, `arg`, `at`: 받는 쪽 인자를 고정한 행의 주소)와 `not_pinned`(`fn`, `why`).
- `api_out` 쓰기에 `key_at`(그 위치를 쓴 호출의 키 인자, 호출 자신의 인자와 다를 때만).
- `functions[]`: 소스 이름이 다르면 `src_name`.
- `calls[]`: 간접 호출에 `target`(호출한 포인터의 값). LLVM 내장 함수(`llvm.*`)는 적지 않는다.
- `calls[]`: `recorded_calls` 의 함수 호출에 `args`(`[{index, value}]`. 값은 API 인자처럼 푼다), `guards`(그 조건이 읽는 쓰기는 `stores` 에 적지 않는다), `loops`. 이 목록이 없으면 facts 는 그 세 필드만 빼고 같다(시험 `test_recorded_calls_list_arguments_guards_and_loops`).
- `params.recorded_call_cuts`, `params.call_guard_cuts`, `params.store_guard_cuts`: 깊이 한계(`max_depth`, `guard_depth`, `max_alts`, `max_nodes`)가 기록 호출의 인자와 조건, 모듈 함수 호출의 조건, `stores` 의 조건을 자른 횟수. `bound_hits` 에는 넣지 않는다(그 수는 API 인자, API 호출의 조건, 전역 값의 것이다). `run_target.py` 가 `extract_run.json` 에 합을 적는다(시험 `test_depth_cuts_outside_api_calls_are_counted`).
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
  - 새지 않는 것: 함수의 주소와 그 주소를 실을 수 있는 값(그 주소를 담은 상수, 그 주소를 담은 객체에서 읽은 포인터 가운데 읽은 값에 그 함수가 있거나 값을 모르는 것, 그 주소를 담은 칸과 겹칠 수 있는 포인터 아닌 읽기(정수, 바이트, 부동소수, 벡터. 읽기를 놓지 못하면 겹칠 수 있다고 봄), `phi`·`select`)은 불리거나 비교되거나(`icmp`), 지역 변수나 내부 연결 전역에 담길 뿐이다. 담은 객체의 주소는 오프셋, 읽기, 쓰기, 비교, 그런 다른 객체로의 복사(`memcpy` 원본), 모듈에 정의된 함수로의 전달(그 매개변수를 따라간다. 간접 호출은 대상이 따로 둔 것 없이 풀리고 모두 정의된 것일 때 그 대상들의 매개변수)에만 쓰인다. 그 밖은 샌 것이다: 다른 호출의 인자, 반환, 정수 변환, 메모리에 저장(담은 객체의 주소도), 외부 연결 전역의 초기값, 외부 연결 전역이나 알 수 없는 포인터로의 저장·복사. 모듈 하나 안에서 본다(빌드의 다른 모듈이 그 전역을 쓰는지는 보지 않는다).
  - 묶이지 않는 호출이 닿는 것: 대상을 풀지 못한 간접 호출 가운데 인자 수가 같은 것, 인자 수가 다르게 닿는 풀린 호출, 풀렸으나 묶이지 않는 호출(자기 인자 조건, 묶을 대상 없음). 마지막 것은 바뀌지 않을 때까지 되풀이한다.
  - 묶은 호출의 쓰기: 대상이 모두 묶이고 따로 둔 대안이 없을 때만 그 호출은 대상 함수 안의 쓰기로만 보인다. 그렇지 않으면 포인터로 부르는 호출의 쓰기(`passed_to (indirect)`)도 남는다.
  - 묶은 함수가 내부 연결이거나 빌드의 다른 모듈이 정의·참조하지 않으면 `param` 대안이 없어진다(호출자를 다 안다). 그 밖의 외부 연결이면 남는다.
  - 빌드의 닫힌 세계(`--build-symbols`): 다른 모듈이 정의·참조하지 않고 문자열로도 이름을 적지 않은 외부 전역·함수는 내부 연결로 본다. 주소가 새는가(담은 객체), 대상과 받는 쪽 값의 매개변수 대안(빈 것, 그 함수의 주소가 쓰이지 않을 때만), 묶은 함수의 `param` 대안에 쓴다.
  - 다른 모듈의 함수에 넘긴 담은 객체의 주소는 멤버 범위 가정으로 본다(그 멤버가 함수 주소를 담을 칸과 겹치지 않으면 새지 않음). 담은 객체의 주소를 내부 객체에 저장·초기값에 두면 다시 읽는 것을 따라가고, 다른 모듈이 부르지 않는 함수의 반환은 그 호출로 따라가고, 두 주소의 차는 다른 쪽이 가질 수 있는 값이 모두 담은 객체 안의 주소일 때만 샌 것이 아니다(다른 포인터도 고르는 phi·select, 메모리에서 읽은 포인터, 그런 인자를 받는 매개변수는 아님. `docs/design.md` 3.12 절).
  - 받는 쪽이 고르는 콜백(`p->fn(p)`, 따로 계산한 같은 주소 `T[i].fn(&T[i])` 포함): 대상마다 받는 쪽 인자를 대상 필드가 그 대상을 담을 수 있는 행으로 고정한다. 행을 보이지 못하거나 같은 객체 안의 인자가 받는 쪽이라고 보이지 않으면 고정하지 않고 까닭을 센다(`receiver_*`).
  - 쓴 호출의 키: 상수 위치를 읽을 때 그 위치를 쓴 API 호출의 out 인자가 매개변수 p 에 상수 거리 d 를 더한 것이면, p 를 그 위치 − d 로 묶어 키 인자를 다시 읽는다(`key_at`).
  - 멤버 범위 가정(5 절): 다른 모듈의 함수가 전역 변수의 시작 주소로 쓰는 쓰기는, 매개변수 형이 그 변수의 오프셋 0 에 놓인 형(첫 멤버나 그 안쪽)이면 첫 멤버 크기만큼만 쓴 것으로 본다(전에는 범위를 모르는 `maybe_enclosing`). 주소가 메모리에 담긴 멤버는 범위를 모르는 쓰기를 그대로 둔다. 피호출 함수의 요약이 완전하지 않으면 `--member-extent-unsummarised` 가 정한다(기본값 `not_applied`: 적용하지 않음). 가정은 피호출 함수가 멤버에서 읽은 것으로 하는 일을 덮지 않는다. 코드가 빌드에 없는 함수는 멤버가 포인터를 담을 수 있으면(멤버의 C 형, 또는 담은 객체 안을 가리키는 포인터를 그 멤버에 저장함) 적용하지 않는다(`the member may hold pointers and the callee's code is not in the build`). 받은 바이트를 복사해 나가거나 거기서 읽은 값을 넘기는 함수(요약의 `copies`)는 같은 경우에 `the callee's code is not summarised completely` 로 적용하지 않는다(`detail` 은 `<함수>: copies the bytes it received, and <까닭>` 이나 `<함수>: hands on a value read from what it received, and <까닭>`). 적용에 찍기만 하는 정수 변환이 쓰였으면 항목의 `print_only` 와 `applied_with_print_only_conversions` 에 남는다. 묶음을 처음부터 다시 정했으면(`indirect_calls.pointer_distance_decided_again`) 버린 색인에서 거절한 것과 주소가 샌 함수를 `params.member_extent.discarded_pass` 에 남긴다. 쓰는 색인에서 주소가 샌 함수는 `indirect_calls.functions_whose_address_escapes` 다.
  - CS 후속 셋째 단계(design.md 3.12, 5, PI 결정 G1–G6). 요약(`--list-symbols`)에 더한 것: `follows`(따라간 모듈 안의 외부 함수. 다른 모듈도 정의하면 소비자가 요약을 쓰지 않음. weak·linkonce 같은 바꿀 수 있는 정의는 따라가지 않음), `narrow`(받은 바이트에서 읽은 16·32 비트 정수나 부동소수를 넘김. 포인터만큼 넓은 정수를 넘기면 `an integer as wide as a pointer read from what it received is handed on` 으로 완전하지 않음), `stored_into`·`returns_at`·`kept_in_locals`(받은 포인터를 매개변수가 가리키는 곳이나 자기 지역 객체에 저장, 상수 거리로 돌려줌. 지역 객체가 함수 안에 머물면 다시 읽는 곳까지 따라감), `lengths_not_known`·`complete_but_lengths`(길이를 모르는 복사의 위치), `formatted`(`snprintf` 로 자기 지역 버퍼에 쓰고 찍기만 한 정수 변환). facts 에 더한 것: `params.type_rule`(C 의 형 규칙에 기댄 놓지 못한 읽기), `params.indirect_calls.unplaced_writes` 와 `unresolved_by_reason.writes_not_placed`(놓지 못한 쓰기가 닿는 객체에서 대상을 읽는 호출은 묶지 않음), `member_extent` 의 `applied_with_message_size`, `applied_with_formatted_conversions` 와 항목의 `message_size`·`message_size_set_by`, `format_only`. 고친 것: 깊이 한계에서 잘린 매개변수 대안을 놓지 못한 것으로 봄, 메모리로 넘긴 가변 인자 뒤의 찍기를 받지 않음, `escapes_by_pointer_distance` 를 쓰는 색인의 판정만 셈, 대상 필드가 행의 첫 필드일 때 행을 바이트 위치에서 구함.
  - 셋째 단계의 검토에서 고친 것(design.md 3.10, 3.12, 5). 추출기는 자기 패스(mem2reg, SROA)를 돌리기 전에 clang 이 낸 읽기에 표시(`resdep.c_read`)를 단다(구조체를 레지스터로 넘기는 `noundef` 없는 인자의 읽기는 빼고). 패스가 `memcpy`·구조체 복사에서 만든 읽기는 표시가 없어 바이트 복사로 본다: C 의 형 규칙을 쓰지 않고(`params.type_rule.copies`·`copy_sites`, 버린 색인은 `discarded_pass_copies`·`discarded_pass_copy_sites`), 요약은 그 값을 넘기면 `copies` 다. 형 규칙의 공용체는 변수의 디버그 형으로 찾는다. 받은 포인터를 둔 지역 객체가 공용체를 가지면 그 객체를 받은 함수의 `narrow` 도 넘김이다. 놓지 못한 쓰기는 색인의 쓰기 전부(코드 없는 함수에 준 포인터 인자 포함, `by_calls`)에서 찾고, 문자 포인터로 객체 전체를 걷는 쓰기(`byte_steps_over_objects`)를 더하며, 닿는 객체는 모듈의 호출을 거슬러 찾는다(깊이 한계 없음). 주소가 새는가의 판정과 `keptMembers` 는 다른 모듈도 정의하는 함수를 따라가지 않는다. 모델의 크기 인자는 부호 없이, 주소가 둘 수 있는 마지막 자리에서 견주고, 크기를 모르면 멤버 범위 가정을 쓰지 않는다(`member_extent.applied_with_extent_size_not_known` 은 없앰). `extent_arg` 가 다른 인자의 번호가 아니면 모델을 받지 않는다.
  - 셋째 단계의 둘째 검증에서 고친 것(design.md 3.10, 3.12, 5). 메모리에서 읽은 포인터를 거친 쓰기는 놓지 못한 쓰기다(읽은 칸 아래에 색인되므로): 주소가 메모리에 담긴 객체 어디에나 닿는다고 보고 `unplaced_writes.through_loaded_pointers` 로 센다. 객체 전체를 걷는 바이트 첨자는 모듈 함수의 반환값, 호출한 쪽의 인자, 루프가 앞으로 옮기는 바이트 포인터까지 거슬러 찾고, 주소가 새는가의 판정에서 그런 읽기는 그 객체의 어느 칸이나 읽는다고 본다(포인터 읽기도). 크기를 아는 쓰기가 그 주소의 멤버나 원소를 넘으면 놓지 못한 쓰기다(`past_member`). 길이를 모르는 복사·채움·문자열 쓰기가 객체 전체가 아닌 곳에서 시작해도 그렇다(`length_not_known`). 그런 읽기는 담긴 칸과 바이트 범위로 견준다. 패스 전에 clang 이 낸 형 변환과 산술에도 표시(`resdep.c_op`)를 단다. 요약은 포인터만큼 넓은 정수에서 표시 없는 연산(패스가 공용체를 바꾼 형 변환·자리 옮김·자르기)과 `bitcast` 로 만든 값을 그 비트를 나르는 것으로 본다(포인터만큼 넓으면 넓은 정수, 더 좁은 조각은 바이트). C 의 변환으로 만든 포인터만큼 넓은 부동소수도 넓은 정수로 본다.
  - 셋째 단계의 셋째 검증에서 고친 것(design.md 3.10, 3.12). 객체의 시작에서 상수 바이트 거리(`((uint8 *)&G)[72]`, 초기값 안의 멤버 주소 `getelementptr (i8, @G, 64)`)와 배열 밖으로 나가는 상수 첨자(`G.Bytes - 8`, `G.Bytes[-8]`, `&T[N]`)는 그 바이트가 든 멤버에 놓는다(전에는 G 가 시작하는 첫 바이트 배열의 원소로 놓아 배열 밖의 자리가 되었다). 다시 놓지 못하고 배열 밖에 남은 첨자(`indexOutside`)는 판정에서 놓지 못한 것으로 본다: 쓰기는 `unplaced_writes.index_outside_array`, 대상 읽기는 `unresolved_by_reason.target_read_outside_array`, 담긴 칸은 자리를 모르는 칸, 멤버 범위 가정은 쓰지 않음. 주소가 메모리에 담긴 멤버(`keptMembers`)는 바이트 거리로 정하고, 변수 바이트 첨자로 객체를 걷는 담긴 주소는 객체 전체다. 자리를 모르는 칸에 함수 주소를 담은 객체에서 읽은 포인터는 그 주소를 실은 값으로 본다.
  - CS 작업 마감 고침(design.md 3.10, 3.12, 5). 전역·지역 변수 안의 주소가 변수의 선언된 형을 걸음마다 따르지 않으면(칸 위에 다른 구조체를 놓은 보기) 길이 상수일 때 바이트 거리로 다시 놓고, 그렇지 않으면 놓지 못한 주소다(`views_not_reconciled`. 그 읽기는 놓지 못한 읽기라 C 의 형 규칙으로 좁혀진다). 담긴 주소의 상수 거리가 멤버의 시작이면 거기서 끝나는 멤버도 담긴 멤버로 센다(배열 끝 다음의 주소). 주소가 새는가의 판정에서 놓지 못한 자리의 포인터 읽기(메모리에서 읽은 포인터를 거친 것)는 그 주소를 나른다. 패스 전에 비트 필드의 저장 단위를 읽는 `load` 에 표시(`resdep.bit_field`, 그 읽기가 거친 포인터의 디버그 형으로 찾음)를 달고, C 의 형 규칙과 요약은 그것을 문자 읽기로 본다.
  - 점검 답(design.md 3.12, 5, 8). 객체를 모르는 포인터(메모리에서 읽은 포인터 따위)를 바이트 거리로 움직인 쓰기(`container_of` 꼴)가 모듈에 있으면, 주소가 메모리에 담긴 전역은 담긴 멤버만이 아니라 어느 멤버에서나 그 쓰기가 닿는다고 본다(`unplaced_writes.moved_by_bytes`). 문자열 훑기는 `__func__` 문자열과 긴 이름도 세고, 한 초기값의 상수 수 한계(65536)에 닿으면 빌드의 모든 정의를 이름으로 찾을 수 있는 것으로 둔다(`closed_world.strings_cut_in`). 모든 한계는 `params.limits` 에 값과 닿은 횟수로 있다(design.md 8 절). 요약의 `reach_calls` 는 128 이다.
  - 점검 답의 검증에서 고친 것(design.md 3.12, 5, 8). 움직인 포인터나 그 정수를 메모리에 저장하면 객체를 모르는 포인터를 거친 쓰기를 모두 움직인 것으로 센다(`unplaced_writes.moved_pointers_stored`, `moved_pointer_store_sites`, 쓰기의 주소 자신이 움직인 곳 `moved_write_sites`). 포인터만큼 넓은 정수만 본다. 메모리, 매개변수, 호출의 결과에서 온 포인터만큼 넓은 정수는 모두 포인터의 정수일 수 있다고 본다(공용체, `memcpy`, 초기값, 다른 모듈의 코드로 정수 칸에 든 포인터. 모듈이 포인터를 정수로 바꾸어 저장할 때만 그렇게 보던 관문은 건전하지 않아 뺐다). 그런 쓰기가 모듈에 있으면 멤버 범위 가정은 범위를 모르는 쓰기를 담긴 멤버만이 아니라 멤버를 뺀 변수 전체에 남긴다(항목의 `kept_rest_moved_by_bytes`, `member_extent.applied_kept_rest_moved_by_bytes`). 놓지 못한 쓰기는 간접 호출이 없는 모듈에서도 센다. `lo_hi_partial` 은 `reach_widen` 으로 멈춘 요약의 범위를 받아들인 요약에도 붙는다. 코드 안의 숫자였던 한계 일곱(`first_member_view_depth`, `byte_array_search_depth`, `first_member_chars_depth`, `string_type_depth`, `initializer_pointer_depth`, `plain_base_reads`, `store_gap_blocks`)도 `params.limits` 에 있다.
  - 색인을 두 번 이상 만든다. 첫 판은 직접 호출만으로 만들고, 그 색인에서 대상을 읽어 묶고 다시 만든다. 읽은 묶음이 만든 묶음과 같을 때까지(4 번까지) 되풀이하고, 같아지지 않으면 하나도 묶지 않는다(`not_settled`).
  - 수(`params.indirect_calls`): `sites`(간접 호출 수), `indirect_sites_bound`, `indirect_targets_unresolved` 와 그 까닭별 수(`unresolved_by_reason`: `value_not_a_function`, `callers_in_other_modules`, `writers_of_unknown_extent`, `own_argument_written_and_not_every_target_bound`, `no_target_can_be_bound`, `writes_not_placed`, `target_read_outside_array`. 한 호출이 여럿에 들 수 있다), `alternatives_set_aside`(묶은 호출의 것), `arity_mismatch`, `address_escapes`, `escapes_by_pointer_distance`(주소가 담은 객체 밖의 포인터와의 차로 샌 함수 수), `pointer_distance_decided_again`(묶이지 않은 함수의 매개변수를 담은 객체 안의 포인터로 잠시 본 것에 마지막 색인이 기대어, 그렇게 보지 않고 묶음을 다시 정했으면 1), `reached_by_a_call_not_bound`, `targets_not_defined`((호출, 대상) 쌍), `closed_world_alternatives`, `receiver_selected`, `receiver_pinned`, `receiver_without_variable_row`, `receiver_not_pinned`, `receiver_not_pinned_by_reason`, `index_passes`, `not_settled`.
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

`run_target.py` 는 모듈 전체를 돌리고 `extract_run.json`(시간, 한계에 닿은 횟수, API 종류별 호출 수, key 값의 종류, 빌드의 닫힌 세계, C 의 형 규칙에 기댄 읽기 `type_rule`, 놓지 못한 쓰기 `unplaced_writes`, 찍기만 하는 정수 변환 `print_only_conversions`(버퍼로 서식화한 것 `formatted` 는 따로)의 수와 위치와 서식 때문에 받지 않은 것 `refused`, 추출기의 한계값과 닿은 횟수의 합 `limits`, 기호 목록의 한계값과 닿은 횟수 `reach_limits`)을 쓴다. 기호 목록을 만들 때도 `--apis` 를 넘긴다(찍기 함수). `tool/tests/extract/apis_provisional.json` 은 헤더의 원형에서 기계적으로 만든 임시 API 목록이다(`make_apis_provisional.py`). 모델(`model/`)에서 만든 목록이 생기면 그것을 쓴다.

## 알려진 한계

- 간접 호출의 대상은 위 조건에서만 매개변수에 묶는다. 묶어도 반환값은 접지 않는다(`unknown: indirect call`). 행 고정은 받는 쪽 인자에만 한다. 같은 행에서 읽은 다른 인자(`JobPtr->RunFunc(t, JobPtr->JobArg)`)는 모든 행의 값이다.
- 멤버 범위 가정이 함수 코드의 요약으로 놓는 접근은 상수 거리, 길이를 아는 배열 안의 첨자, 길이가 상수나 매개변수인 복사뿐이다. 실행 시점 길이의 복사, 찍기 밖의 포인터 값의 정수 변환, 받은 바이트에서 읽은 포인터로 하는 접근이 있으면 요약이 완전하지 않아 기본 규칙에서 가정을 쓰지 않는다. 읽은 정수를 다른 함수에 넘기거나 저장해 두었다가 거기서 포인터로 바꾸는 것은 보지 않는다.
- 원소 안에서 시작해 다음 원소로 넘어가는 복사는 다음 원소의 앞 필드를 읽는 읽기에 맞춰지지 않는다(필드는 한 원소 안에서만 견준다).
- 포인터 칸의 일반화(`cell: "may"`)는 원소 크기만 맞춘다. 바이트 산술(`base + size * i`)로 얻은 행은 원소 크기 1 의 `[*]` 로 남으므로, 다른 형식의 행끼리도 같은 칸으로 볼 수 있다(바이트 stride 는 검사하지 않는다).
- 정의되지 않은 함수에 넘긴 주소는 `passed_to` 로만 적는다.
- guard 는 호출이 든 함수 안의 지배 분기만이다. 호출한 쪽 함수의 조건, 찾기 함수가 돌려준 포인터가 널인가 같은 간접 조건은 그 호출의 guard 가 아니다.
- 루프를 도는 값은 대안을 펼치지 않는다(`loop-carried value`). 다만 루프에서 원소 단위로 나아가는 포인터(`p = phi(처음, p + k)`)는 처음 위치의 `{index:"*"}` 로 적는다(fixture j).
- IR 만으로는 `&G` 와 `&G.첫필드` 를 가를 수 없다. key 포인터의 형식은 API 목록의 `via` 로 정한다.
