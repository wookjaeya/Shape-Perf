# resdep (Pass 4–5, 보고)

추출기가 모듈마다 쓴 `facts` 를 임무 설정과 API 의미 모델로 묶어 자원 사건을 만들고(Pass 4), 사건 사이의 자원 의존성을 판정한다(Pass 5). 파일 형식은 `docs/design.md` 3 절을 따른다. 표준 라이브러리와 PyYAML 만 쓴다.

## 실행

`tool/` 에서 실행한다(다른 곳에서는 `PYTHONPATH=<저장소>/research/cfs_resdep/tool`).

```sh
python3 -m resdep model check ../model/cfs-v7.0.1          # 구조 검사와 요약, 오류가 있으면 종료 코드 1
python3 -m resdep model apis  ../model/cfs-v7.0.1 -o $W/apis.json   # 추출기의 API 목록(3.2 절)

python3 -m resdep resolve --model ../model/cfs-v7.0.1 --facts $W/facts \
    --modules $W/targets/cfs-v7.0.1-native_std-cpu1/modules.json \
    --startup ../targets/cfs-v7.0.1-native_std-cpu1/cfe_es_startup.scr -o $W/out
python3 -m resdep infer --model ../model/cfs-v7.0.1 --events $W/out/events.jsonl -o $W/out
python3 -m resdep report $W/out
```

`resolve` 와 `infer` 는 같은 출력 디렉터리를 쓴다. `report` 는 그 디렉터리를 읽는다. 출력은 저장소 밖(`$W`)에 둔다.

## 출력

| 파일 | 내용 |
|---|---|
| `events.jsonl` | 사건(3.7 절). API 호출과 키 대안마다 한 줄. 사건마다 `activity`(3.10 절) |
| `unresolved.json` | 풀지 못한 키와 까닭, 모델에 없는 API, 구성 문제 |
| `contexts.json` | 앱·코어 서비스·라이브러리 표, 실행 문맥의 뿌리, 모듈별 도달 함수 수 |
| `run.json` | 입력 경로와 sha256, 매개변수, 가정(`assumptions`. 아래 "테이블 내용", "멤버 범위", "C 의 형 규칙", "닫힌 세계"), 멤버 범위 가정을 적용한 호출과 수(`member_extent`. 적용에 쓰인 찍기만 하는 정수 변환의 수와 위치 `print_only_conversions`, 묶음을 다시 정할 때 버린 색인에서 거절한 것 `discarded_pass` 포함), 빌드의 닫힌 세계(`closed_world`, 추출기 기록의 합), 한계에 닿은 횟수(추출기 것과 Pass 4 것), `activity`(조건의 갈래·판정·까닭별 수, 행 대응의 수) |
| `relations.jsonl` | 관계(3.8 절). 행위자가 다른 쌍만. 관계마다 `activity` |
| `same_actor.jsonl` | 같은 행위자 안의 쌍. 결과가 아니라 범위를 보이는 부산물 |
| `unprovided.jsonl` | 관계로 채워지지 않는 사용 사건. 행의 `kind`: `no_provider`(만드는 사건이 없음), `providers_without_actor`(만드는 사건은 있으나 도구가 그 행위자를 찾지 못함. 실행되지 않는다는 말이 아니다), `providers_off`(제공자가 모두 행위자가 있고 기본 구성에서 꺼짐), `providers_off_or_without_actor`(행위자가 있는 제공자는 모두 꺼졌고 행위자 없는 제공 사건이 더 있음) |
| `infer_run.json` | Pass 5 의 개수, 관계의 상태 × level × 층, `unprovided_by_kind` |
| `report.md`, `report.json` | 자원 유형·동작·층·수준·해소별 표, 미해결 까닭, 한계 도달 횟수, 켜짐·꺼짐 상태별 표와 `off` 관계 목록, 상태가 무엇에 기대는지 보이는 표(아래 "보고서의 표") |

## Pass 4 규칙

- 앱: Startup Script 의 `CFE_APP`/`CFE_LIB` 항목. 읽는 법은 `CFE_ES_StartApplications` 와 같다(공백 무시, `,` 로 나누고 `;` 로 끝, `!` 에서 파일 끝, 필드 8 개 미만은 버림). 파일 이름을 `modules.json` 의 모듈에 잇는다.
- 코어 서비스: 이름이 `CFE_<X>_ModuleEntry` 인 전역의 초기값에서 `Name` 과 `TaskMain` 을 읽는다. `TaskMain` 이 없는 모듈(FS, MSG 등)은 라이브러리처럼 부른 쪽의 문맥에서 돈다.
- 그 밖의 모듈(OSAL, PSP, 생성 소스, 시작 스크립트에 없는 앱 모듈)은 지원 코드다. 실행 문맥에서 불렸을 때만 그 문맥의 사건을 낸다.
- 실행 문맥: 앱의 진입 함수(`APP:main`), 코어의 `TaskMain`(`CFE_X:main`), 모델이 `runs_in: new task` 로 적은 함수 인자(`APP:child:<함수>`), 그 밖의 함수 인자(`APP:callback:<함수>`), 라이브러리 초기화 함수(`CFE_ES:startup`, 모델의 시작 스크립트 동작의 행위자). 직접 호출로 닿는 함수를 구하고, 라이브러리·지원 코드로 가는 호출은 부른 문맥 그대로 따라간다. 모델에 있는 API 안으로는 들어가지 않는다.
- 간접 호출로만 닿는 함수의 사건은 `tasks: []` 와 `context_reason` 을 남긴다. 앱 모듈의 코드는 그래도 그 앱의 사건이다. 코어 모듈에서 서비스 문맥으로 닿지 않는 코드(앱이 부르는 API 구현)와 아무도 부르지 않는 라이브러리 코드는 행위자를 모른다(`actor: null`).
- 키: 상수는 그대로. `phi` 는 대안마다 사건 하나(`may`). 모델의 `normalize` 로 키를 만든다(`{app}` 은 호출한 문맥의 앱 이름). 핸들(`via: handle`)은 `api_out` 을 따라 그 값을 쓴 호출의 키를 물려받는다. 위치(`via: location`)는 같은 위치에 묶은 `binds` 호출(`CFE_MSG_Init` 등)의 키다. 첫 멤버의 주소는 그것을 품은 구조체의 주소와 같게 본다.
- 테이블 내용: 모델에서 `what` 이 `table_address` 인 out 인자가 만든 포인터로 읽은 값은, 그 호출의 핸들이 가리키는 테이블 이름과 `CFE_TBL_FileDef` 의 `TableName` 이 같은 기본 이미지에서 `ObjectName` 의 초기값을 읽어 푼다. `[*]` 는 모든 행이고, 값이 모두 0 인 행은 건너뛰고 센다. `resolution` 은 `may`, `source` 는 `default table image <이름>`.
  - 가정: 테이블의 내용은 기본 이미지다. 그 파일의 적재는 성공하고, 뒤에 다시 적재되지 않는다고 본다(다른 파일, 주소, 명령). 모든 앱에 같이 쓰는 가정이고 `run.json` 의 `assumptions` 에 적는다(`docs/design.md` 5 절).
  - 기본 이미지가 없는 테이블에서 읽은 값은 풀지 못한 것으로 남고 까닭은 `no default table image named <이름>` 이다. 프로그램이 그 주소로 쓴 것을 테이블의 내용으로 보지 않는다(테이블의 내용은 기본 이미지뿐이다. 전에 있던 그 조항과 수 `table_without_default_image_filled_by_program` 은 뺐다, `docs/design.md` 5 절). 읽은 위치 자신의 쓰기는 그 위치의 값이다.
  - 키를 읽은 테이블을 같은 모듈의 적재 호출이 주소에서도 적재하면(모델에서 `what` 이 `load_source_type_whats` 인 인자의 값이 그 인자의 `values.address`) 사건의 `resource.other_load_paths` 에 그 호출(`call`, `api`, `loc`, `source: address`, `table`)을 적는다. 근거일 뿐 키 대안이 아니다. 그런 사건의 수는 `run.json` 의 `stats.events_with_other_load_paths`.
- 멤버 범위: 다른 모듈의 함수가 변수의 멤버 주소를 받으면 그 멤버에만 닿는다고 본다(추출기가 적용한다, `docs/design.md` 5 절). 피호출 함수의 코드를 다 요약하지 못하면 기본 규칙에서는 쓰지 않는다(`member_extent.unsummarised_rule`). 모든 앱에 같이 쓰는 가정이고 `run.json` 의 `assumptions`(`member_extent_of_calls_to_other_modules`)에 적는다. 적용한 호출 목록과 까닭별 수는 모듈마다 facts 의 `params.member_extent` 에 있고 `run.json` 의 `member_extent` 가 그 합이다. 가정은 피호출 함수가 멤버에서 읽은 것(포인터, 정수로 읽은 주소)으로 하는 일은 덮지 않는다. 피호출 함수가 받은 주소를 모델의 찍기 함수로 정수 변환만 해 찍는 것은 메모리에 닿지 않는 것으로 보고, 그것이 쓰인 적용은 `applied_with_print_only_conversions` 와 `print_only_conversions`(위치)로 센다. 묶음을 다시 정한 모듈은 버린 색인에서 거절한 것을 `member_extent.discarded_pass` 에 모듈과 함께 모은다.
- C 의 형 규칙(`c_type_rule_for_reads_not_placed`): 함수 주소가 새는가의 판정에서 놓지 못한 16 비트 이상의 정수·부동소수 읽기는 포인터로 선언된 칸에 담긴 주소를 읽지 않는다고 본다(C11 6.5p7, design.md 5). 비트 필드의 저장 단위를 읽는 것(디버그 형으로 찾은 것)은 너비와 상관없이 문자 읽기로 본다. 기댄 읽기의 수와 위치는 `run.json` 의 `type_rule` 이다(쓰는 색인과 버린 색인). 복사가 옮긴 바이트의 읽기는 규칙을 쓰지 않고 `copies`·`copy_sites` 로 따로 센다. 멤버 범위의 `member_extent` 에는 `applied_with_message_size`, `applied_with_formatted_conversions`, `formatted_conversions` 를 더했다. 모델의 크기 인자를 호출에서 모르면 가정을 쓰지 않는다(`not_applied` 의 `the size the callee touches is not known at the call`).
- 닫힌 세계: 빌드의 다른 모듈이 정의·참조하지 않고 빌드의 문자열도 이름을 적지 않은 외부 기호는 그 모듈 안의 것으로 본다. 실행 중에 빌드 밖의 자료(지상 명령)에서 온 이름으로 찾는 것은 보지 못한다. 분석은 그런 일이 없다고 보고, 이것을 `run.json` 의 `assumptions`(`closed_world_does_not_see_names_looked_up_at_run_time`)에 적는다(`docs/design.md` 5 절).
- 쓴 호출의 키: `api_out` 쓰기에 `key_at` 이 있으면(추출기, `docs/design.md` 3.12 절) 그 호출의 키(핸들의 생산자, 테이블 주소가 가리키는 테이블)를 `key_at` 의 인자로 다시 푼다. 쓰인 수는 `run.json` 의 `stats.api_out_key_at_used`.
- 추출기가 `cell: "may"` 로 적은 쓰기(포인터를 읽은 칸이 읽기의 칸일 수 있는 쓰기)의 값은 `may` 대안이다. 길이 제한 문자열 복사(`bounded_string`)에도 쓴다. 수는 `cell_may_writers`.
- 포인터의 `phi` 안에서 널(정수 0) 대안은 아무것도 가리키지 않으므로 그 대안으로는 읽지 않고 센다(`null_pointer_alternatives_dropped`).
- `snprintf` 류는 풀린 인자를 형식에 넣는다. `strcat` 류와 상수가 아닌 형식은 풀지 않는다.
- 다른 모듈에서 부르는 함수의 매개변수는 호출 지점의 인자 값(`calls[].args`)이 facts 에 있을 때만 푼다. 구성 안에 다른 호출자가 없으면 그 대안은 비어 있다고 본다.
- 0 과 빈 문자열은 자원 키가 아니므로 대안에서 빼고 센다(`drop_zero_alternatives`). 핸들 자리의 초기값과 0 저장(`memset`)도 핸들이 아니므로 센다.
- 키 값이 빈 행은 사건을 만들지 않고 키도 지어내지 않는다. 남은 사건의 `resource.rows_without_key` 에 그 행의 수와 위치를 적는다. 대안이 모두 비어 있으면 그 사건의 까닭은 `empty key` 다(`unsupported pattern` 이 아니다). 키에 풀지 못한 까닭이 따로 있으면 그 행을 키 없는 행이라 부르지 않고 `resource.zero_values_read` 에 적는다.
- 같은 테이블 이름의 이미지가 여럿이면, 그 테이블에 적재하는 호출(모델의 `what: source` 인자)의 상수 파일 이름과 `TgtFilename` 이 같은 이미지만 쓴다. 고르지 못하면 모두 쓰고 센다.
- 집합체 초기값에서 크기가 있는 읽기(`bits`)는 첫 멤버를 읽는다. 멤버가 하나인 구조체(`CFE_SB_MsgId_t` 등)는 그 멤버의 값이다.
- 함수에 넘긴 버퍼나 포인터(`passed_to`)는 그 함수가 쓸 수 있으므로 `run-time value` 의 부분으로 남긴다.
- 풀지 못한 키는 버리지 않는다. 까닭의 갈래: `parameter with unknown callers`, `external input`, `run-time value`, `unsupported pattern`, `bound hit`, `no execution context`, `empty key`.
- 모델의 `also` 는 같은 호출의 사건으로 따로 낸다(`id` 에 `+also<i>`). 모델의 `non_api_ops` 가운데 키가 시작 스크립트의 필드이거나 상수인 것도 사건으로 낸다(`startup:<줄>:<이름>`, `model:<이름>`).

## 조건 평가 (`guards.py`, 3.10 절)

키를 모두 푼 뒤에 돈다. 세는 것도 따로 해서 키 해소의 결과와 수는 조건 평가가 있든 없든 같다.

- 호출의 `guards` 를 하나씩 본다. 두 피연산자가 값의 집합으로 평가되고 구성에서 온 값(기본 테이블 이미지, 전역의 0 이 아닌 초기값)이 있으면 구성 조건이다. 그 밖은 실행 시점 조건이라 손대지 않고 까닭별로 센다(`run.json` 의 `activity.run_time_guards_by_reason`).
- 판정은 `holds`, `fails`, `some`, `undecided`. 폭(`bits`), 부호(`unsigned`), 확장(`lext`, `rext`), 자르기(`trunc`), `switch` 를 facts 에서 읽는다. 기록이 없어서 답이 갈릴 수 있으면 `undecided` 다.
- 갈래는 읽기가 성공했는가가 아니라 무엇을 읽는가로 정한다. 테이블 이미지에 닿았으나 값을 내지 못한 읽기는 구성 조건의 `undecided` 다.
- 구성 값을 복사해 둔 위치는 복사된 값으로 판정한다. 복사를 지배하는 조건(facts 의 `stores`)이 읽는 행에서 성립하지 않으면 그 복사는 원천이 아니다. 처음 0 은 복사가 그 행에 대해 실행된다고 증명될 때만 뺀다(`guard_initial_zero`, 증명 규칙은 3.10 절). 복사하는 함수 안의 상수 저장은 가능한 값에 넣는다.
- 검사하는 함수 안에서 그 위치를 쓰거나, 어디서든 자기 값으로 계산해 쓰면(`x--`) 판정은 `undecided` 다. 추출기가 순환을 끊은 값(`unknown: cyclic value`)으로 계산한 저장도 같다. facts 가 그 순환이 어느 읽기인지 적지 않으므로 자기 참조라고 부르지 않고 `writes_computed_from_a_cyclic_value` 로 센다. 다른 함수의 쓰기는 `other_writers` 에 적는다. 범위를 정하지 못한 쓰기는 `weak: true` 다.
- 쓰는 것이 처음 0 과 `off` 인 API 호출의 out 인자뿐인 위치는 0 으로 읽는다.
- 호출한 쪽의 조건: 함수의 호출 지점이 모두 모듈 안의 직접 호출이면 그 지점의 `guards` 도 평가해 `activity.callers` 에 적고 상태에 합친다(`caller_guard_depth` 단계까지).
- 구성 조건이 `on` 이나 `some` 을 주어도 호출 경로에 평가하지 못한 조건이 있으면 `undecided` 다. `off` 와 `ungated` 는 그대로다.
- 호출 지점을 다 알지 못하는 사건에는 `callers_unknown`, 조건 없는 경로 옆에 다른 경로가 있던 사건에는 `caller_paths`, 진입 함수에서 끝나지 않는 경로가 있는 사건에는 `caller_paths_not_followed` 가 붙는다.
- 수의 단위는 이름에 있다: `functions_*` 는 (모듈, 함수), `effects_*` 는 호출의 효과(행위자마다), `events_*` 는 사건, `unpinned_guard_reads` 는 행을 고정하지 않은 평가에서 본 원천이다(3.10 절 "수의 단위").
- 행 대응: 키와 조건이 같은 첨자 변수(`{"index":"*","var":...}`)를 쓸 때만 그 변수를 행에 고정해 대안마다 판정한다. 쓰기의 `dst` 와 묶는 호출의 위치 인자로만 고정을 넘긴다. 행을 고정해도 조건의 값이 달라지지 않으면 증명된 것이 아니다. 증명하지 못하면 `some` 과 까닭(`correlation.reason`)이 남는다.
- 사건의 상태: `ungated`(구성 조건 없음), `off`(하나 이상 `fails`), `on`(모두 `holds`), `some`, `undecided`.
- `on` 은 실행 시점 조건과 나중에 적재되는 테이블에 대해 아무것도 말하지 않는다. 초기화가 검사보다 먼저 실행되고 그 API 호출이 성공한다고 가정한다(3.10 절 "가정").

## Pass 5 규칙

- 같은 자원 유형과 키의 사건끼리 짝짓는다. 키가 풀린 사건만 쓴다.
- 행위자(그 동작을 실행하는 task 의 소유자)가 다른 짝:
  - 한쪽의 `post`(또는 `post_if`)가 다른 쪽의 `pre` 를 만들면 `resource_dependency`.
  - 그중 모델의 처음 상태(`initial_state`)가 전제를 만족하지 않고, 그 키의 다른 제공 행위자가 없고, 모델이 전제 불충족을 `tolerated` 로 적지 않았고, 사용 쪽이 재시도하지 않으면(반복문 안에서 자기 결과를 검사) `required_candidate`. 판단 근거는 `checks` 에, 낮춘 까닭은 `checks.not_required_because` 에 남긴다. 자원 유형에 `initial_state` 가 없으면 판단하지 않는다(`initial_state_not_in_model`).
  - 사용 쪽이 결과를 그 상태가 없을 때의 반환 코드와 비교하거나(`consumer_tests_unmet_code`), 제공 동작이 사용 쪽 행위자의 주 task 를 띄우는 동작이면(`provider_starts_consumer`) 후보로 올리지 않는다.
  - 제공 사건이 플랫폼이 시작 task 에서만 하는 동작이고(Pass 4 가 `runs_before_actors: true` 를 적은 것) 사용 쪽이 플랫폼이 아닌 행위자이면(`provider_runs_before_consumer`) 사용 쪽이 그때 아직 없어 순서가 구조로 정해져 있으므로 후보로 올리지 않고 `resource_dependency` 로 둔다. `not_required_because` 에 그 이름이 남는다. 순서를 읽는 방법과 가정은 `docs/design.md` 4.1 절이다.
  - 연결이 없으면 `association`.
- 수신의 메시지 ID 는 파이프에 구독된 ID 들이다(모델의 `links.subscription`, 출처 `link ...`).
- `maybe_enclosing` 쓰기는 같은 위치를 API 가 정확히 쓴 것이 있으면 뺀다(매개변수 `weak_sources`). 한 호출 지점이 돌려준 버퍼는 그 지점을 위치로 삼는다.
- 키를 풀지 못한 사용 사건은 `unknown` 관계로 낸다(`why_unknown`, 같은 유형의 후보 제공자 수).
- 같은 행위자 안의 짝은 `same_actor.jsonl` 에만 쓰고 보고서에서 센다.
- 상태를 없애는 사건(`removes`)은 그 상태에 기대는 관계의 `removals` 에 붙인다.
- `match` 는 두 사건이 모두 `must` 이면 `must`, 아니면 `may`. 층은 `app-app`, `core-app`, `core-core`(같은 행위자는 `same-app`).
- 관계의 `activity`: 한쪽 사건이 `off` 면 `off`, 둘 다 `ungated` 면 `ungated`, `off`·`some`·`undecided` 가 없고 한쪽이 `on` 이면 `on`, 그 밖은 `undecided` 또는 `some`. 상태를 준 쪽을 `decided_by` 에 적는다. `off` 관계를 지우지 않고 level 도 바꾸지 않는다.
- 관계의 `on` 은 구성 조건을 가진 쪽이 성립한다는 뜻이다. 구성 조건이 없는 쪽은 아무것도 확인해 주지 않는다. 그쪽의 호출 경로에 평가하지 못한 조건이 있으면 `on`·`some` 대신 `undecided` 이고, 까닭(`status_reason`)과 쪽(`decided_by`, `guards_not_evaluated`)을 적는다.
- 필요성 검사(`other_providers`, `required_candidate`)는 켜짐·꺼짐을 보지 않는다. 제공자의 상태는 `checks.providers_off`(`off`, `of`, `all`)와 `checks.providers_without_actor` 에 따로 적는다. 행위자 없는 제공 사건이 있으면 `all` 은 거짓이다.
- `unprovided.jsonl` 은 세 갈래다(`kind`): 만드는 사건이 없음, 만드는 사건이 모두 행위자가 없음, 제공자가 모두 꺼짐. 마지막은 표시일 뿐이고 관계는 그대로 있다.

## 보고서의 표

`report.json` 과 `report.md` 에 있고, `tool/scripts/run_dev.sh --records` 가 TSV 로도 쓴다(3.10 절 "표가 보여 주는 것").

| 표 | `report.json` | TSV |
|---|---|---|
| 관계의 쪽별 상태 | `relations.activity.by_side_status`, `on_relations` | `relations_side_status.tsv` |
| 상태를 정한 호출 | `activity.events_by_deciding_call`, `relations.activity.by_deciding_call`, `by_deciding_module` | `events_deciding_calls.tsv`, `relations_deciding_calls.tsv` |
| 조건 없는 사건과 평가하지 못한 조건 | `activity.ungated_events`, `ungated_events_by_unevaluated_guards` | `events_ungated_unevaluated.tsv` |
| 조건이 걸린 사건이 기댄 규칙 | `activity.gated_events_by_counted_rule` | `events_gated_rules.tsv` |
| 앱-앱 의존 행의 연결 | `relations.app_app_dependencies` | `dependencies_app_app_connections.tsv` |

## 둘째 대상에서 더한 것 (3.11 절)

- `config.py`: 코어 서비스를 표 하나의 행으로 선언하는 cFE 를 읽는다(매개변수 `core_object_table`). `modules.json` 의 `not_analysed` 에 든 모듈은 문제로 적지 않고 따로 적는다. 진입점이 `NULL` 인 라이브러리는 기동 문맥의 뿌리를 만들지 않는다.
- `values.py`, `resolve.py`: 사건의 `resource.key_rows`(키를 읽은 행), `resource.source_images`(테이블 이미지의 모듈과 소스 파일), `loop`(호출을 둘러싼 루프, 그 계수기를 검사하는 조건, 키의 첨자 변수), `call_paths`(호출이 든 함수가 어떻게 불리는가).
- `infer.py`: 관계의 `evidence`(양쪽 호출 지점, 키가 온 행, 테이블 소스, 상태를 준 조건과 값), 구성 조건이 아닌 조건(`other_guards`), `checks.consumer_loop`(둘러싼 루프가 키의 첨자인가), `checks.consumer_call_paths`(호출이 task 진입 함수에서 루프 없이 닿는가), 새 출력 `rows_without_key.jsonl`(키가 비어 사건이 되지 못한 행).
- 등급: `consumer_on_failure` 의 `retries` 는 자기 함수의 루프가 같은 키 식으로 호출을 되풀이할 때만이다. 행을 돌며 한 번씩 조회하는 루프는 `returns_error` 다. `required_candidate` 는 `consumer_call_paths` 가 `once_from_a_task_entry` 일 때만 올린다(`docs/design.md` 3.11).
- `crossbuild.py`: `python3 -m resdep crossbuild A B [-o 파일]`. 두 빌드의 출력을 id 나 줄이 아니라 자리와 키로 맞추어 견준다.

## 기동 순서 (3.13 절)

- `config.py`: 코어 객체 표의 순서를 빌드에서 읽는다(`core_table_order`). v7.0.1 은 `core_start_function` 의 간접 호출이 읽는 상수 표, 표 하나로 선언하는 cFE 는 `core_object_table` 의 행 번호. `contexts.json` 의 `configuration.core_order`.
- `order.py`: 기동 문맥의 일의 목록(모델의 `sequence` 와 `start_order`, 빌드의 표와 시작 스크립트)과 사건마다의 `start_position`. 코어 앱의 주 task 는 RUNNING 을 만드는 첫 호출에서 앞뒤로 나눈다. 그 호출의 효과 중 RUNNING 을 만드는 것만 앞쪽이고, 뒤따르는 기다림은 양쪽이다. 일이 띄운 task 는 그 일 안에서 시작한다(그 일의 효과와 순서가 없다). 행위자 없는 코드도 부르는 코드, 그래프가 따라가지 않는 모듈로 가는 직접 호출로 다른 task 도 부르는 코드, 따라가지 않는 간접 호출이 닿을 수 있는 코드(주소가 잡힌 함수에서 닿는 것. 시작을 읽은 뿌리의 진입 함수는 뺀다)는 그 가장 이른 때부터 끝 없이 놓는다(design.md 3.13 "위치를 넓히는 규칙"). RUNNING 을 만드는 호출보다 앞에서 닿는 코드(따라가지 않는 직접 호출로 닿는 것과 그 앞에서 만든 같은 앱의 자식 task·콜백 포함)에 RUNNING 을 만들 수 있는 호출이 있으면 나누지 않는다. `contexts.json` 의 `start_order`, `run.json` 의 `start_order`.
- `resolve.py`: `es_main_start` 의 단계마다 사건(`step:<키>:es_main_start`). 모든 사건에 `start_position`.
- `infer.py`: `checks.consumer_may_run_before_provider`(`always_after`, `always_before`, `may_run_before`, `unknown`), `checks.start_order`(두 위치와 까닭), `checks.initial_state_from`. `always_after` 는 `not_required_because` 에 `ordered_by_start_up` 을 더한다. `infer_run.json` 의 `counts.start_order`. 행위자가 없는 사용 쪽인데 행위자 있는 제공 쪽이 있는 것(관계도 `unprovided` 행도 되지 않음)은 `infer_run.json` 의 `consumers_without_actor_provided` 에 적는다.
- `crossbuild.py`: `consumer_may_run_before_provider` 도 견준다.

## 대신 보내는 메시지, 명령 코드, 단계의 전제 (3.14 절)

- `resolve.py`: 단계에 `pre` 가 있으면, 단계 앞의 일(코어 객체 표의 행, 시작 스크립트의 줄)이 만드는 그 자원마다 사건 하나(`step:<키>:es_main_start+pre:<키>`, `run.json` 의 `start_order.step_pre`). 모델 API 호출마다 그 API 의 `sent_in` 송신마다 send 사건 하나(`<호출 id>+tx<i>`). 행위자, task, 위치는 호출의 것이다. `trigger_message` 가 있는 비 API 동작마다 그 동작을 일으키는 메시지의 사건(`model:<동작>+trigger/kN`, op receive).
- `transmits.py`: 대신 보내는 메시지의 ID 를 `sent_in` 함수 안 송신 호출의 키에서 읽는다. 덮음 기록(`run.json` 의 `side_effect_transmits.coverage`)은 서비스 모듈 밖에서 부르는 함수마다 그 코드가 닿는 송신 함수를 모델의 셋(`modelled`, `not_made`, `not_modelled`) 가운데 하나로 가른다. 어디에도 들지 않으면 `not_accounted` 다. 직접 호출, 대상이 함수 이름뿐인 간접 호출, 직접 호출에 넘긴 함수 인자(다른 문맥에서 도는 API 의 것은 빼고)를 따른다. 송신 API 의 코드에는 들어가지 않는다.
- `commands.py`: send 사건의 `resource.command_code`(`values`, `resolution`, `rule`, `writers`)와 trigger 사건의 코드와 ID. 수는 `run.json` 의 `command_codes`.
- `infer.py`: 두 사건이 모두 코드를 알고 공통 코드가 없으면 관계도 association 도 만들지 않는다(`infer_run.json` 의 `command_code_excluded_pairs`). 양쪽에 코드가 있으면 `checks.command_code`. 대신 보낸 메시지의 쪽이 있으면 `provider_transmit`, `consumer_transmit`. 두 행위자의 대신 보낸 메시지끼리의 association 은 적지 않고 센다(`side_effect_associations_dropped`, `singleton_associations` 를 따른다). 대신 보낸 메시지의 `requires` 상태가 송신 앞에서 서지 않으면(처음 상태가 아니고, 그 상태를 주는 사건이 모두 송신 뒤에 시작) 그 송신은 관계도 제공 없는 행도 만들지 않는다. 코어 앱의 송신이면, 같은 task 에서 송신이 기동을 끝내는 호출 앞의 부분에만 있고 제공 사건이 그 호출부터의 부분에만 있을 때도 송신 뒤로 본다(`order.task_order`). `infer_run.json` 의 `side_transmits_never_enabled`(목록, 상태마다 `ordered_by`, 수), `side_transmits_never_enabled_by_task_order`, `side_transmits_requires_without_provider` 에 남는다.

## 매개변수

`resolve --param 이름=값` 으로 바꾼다. 쓴 값은 `run.json` 에 남고, 한계에 닿은 횟수는 `run.json` 과 보고서에 나온다. 기본값은 `params.py` 에 있다.

| 이름 | 뜻 |
|---|---|
| `max_alts` | 키 하나의 대안 수 한계 |
| `max_depth` | 매개변수·핸들·위치를 따라가는 깊이 한계 |
| `follow_module_roles` | 문맥이 따라 들어가는 모듈의 역할 |
| `follow_resolved_indirect_calls` | 추출기가 대상을 푼 간접 호출을 따라갈지(기본: 따라가지 않음) |
| `content_out_whats` | 자원 내용의 주소를 쓰는 out 인자의 `what` |
| `load_source_type_whats` | 적재가 내용을 어디서 가져오는지 말하는 인자의 `what`. 모델의 `values.address` 가 주소에서 적재하는 값이다(`other_load_paths`) |
| `core_entry_fields`, `table_filedef_fields` | 구조체 필드의 위치(근거: `core_entry_evidence`, `table_filedef_evidence`). 코어 기록은 `Name`, `EarlyInit`, `TaskMain` |
| `drop_zero_alternatives` | 0 과 빈 문자열 대안을 뺄지 |
| `weak_sources` | `maybe_enclosing` 쓰기를 뺄지(키와 조건에 같이 쓴다) |
| `guard_initial_zero` | 구성 값을 복사해 둔 위치의 처음 0 을 판정에서 빼는 규칙: `drop_when_copy_proven`(기본값. 복사가 증명될 때만), `keep`, `drop_when_config_source`(증명 없이 뺀다. 첫 판의 규칙) |
| `caller_guard_depth` | 호출한 쪽의 조건을 몇 단계 위까지 보는가 |
| `max_rows` | 행 대응에서 시도하는 행 조합 수의 한계. 명령 코드의 행 결합(3.14 절)도 이 값을 넘으면 하지 않고 `command_codes.row_joins_not_made` 에 센다 |
| `guard_values_shown`, `guard_writers_shown` | 사건에 적는 값과 쓰기의 수(전체 수는 따로 적는다) |
| `core_object_table` | 코어 서비스를 표 하나로 선언하는 cFE 의 표(전역 이름, 필드 위치, 코어 앱인 `ObjectType` 값, 근거). 기본값은 없음. 대상의 `target.yaml` `analysis_params` 가 준다. 선택 필드 `function_call_types`: ES 가 칸의 함수를 직접 부르는 행의 `ObjectType` 값. 있으면 그 호출을 대상을 읽은 간접 호출로 본다(design.md 3.13) |
| `psp_base_modules` | 플랫폼의 시작 함수가 부르는 PSP 기본 모듈 목록을 읽는 방법(목록 전역, 시작·초기화·분배 함수, 모듈 종류, 행과 API 구조체의 필드 위치, 근거). 기본값은 cFS PSP 의 것이고 `None` 이면 읽지 않는다. 같은 설명으로 시작 함수가 주 함수를 부르는 순서도 읽는다(가정 셋은 `contexts.json` 의 `platform_start_order.assumed`). 읽지 못한 것은 `configuration.problems` 에 `platform start-up:` 으로 남는다 |
| `core_start_function` | 코어 객체 표를 도는 함수와 근거(기본값 `CFE_ES_CreateObjects`). 그 함수가 행의 `EarlyInit` 칸을 부르는 간접 호출로 표를 찾는다. `None` 이면 순서를 읽지 않는다 |
| `task_entry_functions` | 안의 간접 호출이 task 의 시작인 함수와 근거(기본값 `CFE_ES_TaskEntryPoint`, `OS_TaskEntryPoint`). 그 호출은 task 기록에 둔 진입 함수를 부른다. 다른 간접 호출의 풀린 대상에 진입 함수가 있으면 그 진입 함수를 주소가 잡힌 코드에서 빼지 않는다(design.md 3.13) |
| `waits_counted_for_start_order` | 시간 제한이 있는 대기를 순서로 볼지: `none`(기본값), `core`(코어 앱의 대기 뒤 코드를 그 단계 뒤에 놓음), `all`(앱도) |
| `startup_no_entry_symbol` | 라이브러리 항목에서 "초기화 함수 없음"을 뜻하는 진입점 글(기본값 `NULL`, 근거 `startup_no_entry_evidence`) |

## 시험

```sh
cd tool/tests/resdep && python3 -m unittest discover -s . -p 'test_*.py'
```

작은 모델과 facts 를 시험 안에서 손으로 만든다(`fixture.py`).
