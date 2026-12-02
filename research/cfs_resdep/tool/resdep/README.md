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
| `events.jsonl` | 사건(3.7 절). API 호출과 키 대안마다 한 줄 |
| `unresolved.json` | 풀지 못한 키와 까닭, 모델에 없는 API, 구성 문제 |
| `contexts.json` | 앱·코어 서비스·라이브러리 표, 실행 문맥의 뿌리, 모듈별 도달 함수 수 |
| `run.json` | 입력 경로와 sha256, 매개변수, 한계에 닿은 횟수(추출기 것과 Pass 4 것) |
| `relations.jsonl` | 관계(3.8 절). 행위자가 다른 쌍만 |
| `same_actor.jsonl` | 같은 행위자 안의 쌍. 결과가 아니라 범위를 보이는 부산물 |
| `unprovided.jsonl` | 구성 안에 제공자가 없는 사용 사건 |
| `infer_run.json` | Pass 5 의 개수 |
| `report.md`, `report.json` | 자원 유형·동작·층·수준·해소별 표, 미해결 까닭, 한계 도달 횟수 |

## Pass 4 규칙

- 앱: Startup Script 의 `CFE_APP`/`CFE_LIB` 항목. 읽는 법은 `CFE_ES_StartApplications` 와 같다(공백 무시, `,` 로 나누고 `;` 로 끝, `!` 에서 파일 끝, 필드 8 개 미만은 버림). 파일 이름을 `modules.json` 의 모듈에 잇는다.
- 코어 서비스: 이름이 `CFE_<X>_ModuleEntry` 인 전역의 초기값에서 `Name` 과 `TaskMain` 을 읽는다. `TaskMain` 이 없는 모듈(FS, MSG 등)은 라이브러리처럼 부른 쪽의 문맥에서 돈다.
- 그 밖의 모듈(OSAL, PSP, 생성 소스, 시작 스크립트에 없는 앱 모듈)은 지원 코드다. 실행 문맥에서 불렸을 때만 그 문맥의 사건을 낸다.
- 실행 문맥: 앱의 진입 함수(`APP:main`), 코어의 `TaskMain`(`CFE_X:main`), 모델이 `runs_in: new task` 로 적은 함수 인자(`APP:child:<함수>`), 그 밖의 함수 인자(`APP:callback:<함수>`), 라이브러리 초기화 함수(`CFE_ES:startup`, 모델의 시작 스크립트 동작의 행위자). 직접 호출로 닿는 함수를 구하고, 라이브러리·지원 코드로 가는 호출은 부른 문맥 그대로 따라간다. 모델에 있는 API 안으로는 들어가지 않는다.
- 간접 호출로만 닿는 함수의 사건은 `tasks: []` 와 `context_reason` 을 남긴다. 앱 모듈의 코드는 그래도 그 앱의 사건이다. 코어 모듈에서 서비스 문맥으로 닿지 않는 코드(앱이 부르는 API 구현)와 아무도 부르지 않는 라이브러리 코드는 행위자를 모른다(`actor: null`).
- 키: 상수는 그대로. `phi` 는 대안마다 사건 하나(`may`). 모델의 `normalize` 로 키를 만든다(`{app}` 은 호출한 문맥의 앱 이름). 핸들(`via: handle`)은 `api_out` 을 따라 그 값을 쓴 호출의 키를 물려받는다. 위치(`via: location`)는 같은 위치에 묶은 `binds` 호출(`CFE_MSG_Init` 등)의 키다. 첫 멤버의 주소는 그것을 품은 구조체의 주소와 같게 본다.
- 테이블 내용: 모델에서 `what` 이 `table_address` 인 out 인자가 만든 포인터로 읽은 값은, 그 호출의 핸들이 가리키는 테이블 이름과 `CFE_TBL_FileDef` 의 `TableName` 이 같은 기본 이미지에서 `ObjectName` 의 초기값을 읽어 푼다. `[*]` 는 모든 행이고, 값이 모두 0 인 행은 건너뛰고 센다. `resolution` 은 `may`, `source` 는 `default table image <이름>`.
- `snprintf` 류는 풀린 인자를 형식에 넣는다. `strcat` 류와 상수가 아닌 형식은 풀지 않는다.
- 다른 모듈에서 부르는 함수의 매개변수는 호출 지점의 인자 값(`calls[].args`)이 facts 에 있을 때만 푼다. 구성 안에 다른 호출자가 없으면 그 대안은 비어 있다고 본다.
- 0 과 빈 문자열은 자원 키가 아니므로 대안에서 빼고 센다(`drop_zero_alternatives`). 핸들 자리의 초기값과 0 저장(`memset`)도 핸들이 아니므로 센다.
- 같은 테이블 이름의 이미지가 여럿이면, 그 테이블에 적재하는 호출(모델의 `what: source` 인자)의 상수 파일 이름과 `TgtFilename` 이 같은 이미지만 쓴다. 고르지 못하면 모두 쓰고 센다.
- 집합체 초기값에서 크기가 있는 읽기(`bits`)는 첫 멤버를 읽는다. 멤버가 하나인 구조체(`CFE_SB_MsgId_t` 등)는 그 멤버의 값이다.
- 함수에 넘긴 버퍼나 포인터(`passed_to`)는 그 함수가 쓸 수 있으므로 `run-time value` 의 부분으로 남긴다.
- 풀지 못한 키는 버리지 않는다. 까닭의 갈래: `parameter with unknown callers`, `external input`, `run-time value`, `unsupported pattern`, `bound hit`, `no execution context`.
- 모델의 `also` 는 같은 호출의 사건으로 따로 낸다(`id` 에 `+also<i>`). 모델의 `non_api_ops` 가운데 키가 시작 스크립트의 필드이거나 상수인 것도 사건으로 낸다(`startup:<줄>:<이름>`, `model:<이름>`).

## Pass 5 규칙

- 같은 자원 유형과 키의 사건끼리 짝짓는다. 키가 풀린 사건만 쓴다.
- 행위자(그 동작을 실행하는 task 의 소유자)가 다른 짝:
  - 한쪽의 `post`(또는 `post_if`)가 다른 쪽의 `pre` 를 만들면 `resource_dependency`.
  - 그중 모델의 처음 상태(`initial_state`)가 전제를 만족하지 않고, 그 키의 다른 제공 행위자가 없고, 모델이 전제 불충족을 `tolerated` 로 적지 않았고, 사용 쪽이 재시도하지 않으면(반복문 안에서 자기 결과를 검사) `required_candidate`. 판단 근거는 `checks` 에, 낮춘 까닭은 `checks.not_required_because` 에 남긴다. 자원 유형에 `initial_state` 가 없으면 판단하지 않는다(`initial_state_not_in_model`).
  - 사용 쪽이 결과를 그 상태가 없을 때의 반환 코드와 비교하거나(`consumer_tests_unmet_code`), 제공 동작이 사용 쪽 행위자의 주 task 를 띄우는 동작이면(`provider_starts_consumer`) 후보로 올리지 않는다.
  - 연결이 없으면 `association`.
- 수신의 메시지 ID 는 파이프에 구독된 ID 들이다(모델의 `links.subscription`, 출처 `link ...`).
- `maybe_enclosing` 쓰기는 같은 위치를 API 가 정확히 쓴 것이 있으면 뺀다(매개변수 `weak_sources`). 한 호출 지점이 돌려준 버퍼는 그 지점을 위치로 삼는다.
- 키를 풀지 못한 사용 사건은 `unknown` 관계로 낸다(`why_unknown`, 같은 유형의 후보 제공자 수).
- 같은 행위자 안의 짝은 `same_actor.jsonl` 에만 쓰고 보고서에서 센다.
- 상태를 없애는 사건(`removes`)은 그 상태에 기대는 관계의 `removals` 에 붙인다.
- `match` 는 두 사건이 모두 `must` 이면 `must`, 아니면 `may`. 층은 `app-app`, `core-app`, `core-core`(같은 행위자는 `same-app`).

## 매개변수

`resolve --param 이름=값` 으로 바꾼다. 쓴 값은 `run.json` 에 남고, 한계에 닿은 횟수는 `run.json` 과 보고서에 나온다. 기본값은 `params.py` 에 있다.

| 이름 | 뜻 |
|---|---|
| `max_alts` | 키 하나의 대안 수 한계 |
| `max_depth` | 매개변수·핸들·위치를 따라가는 깊이 한계 |
| `follow_module_roles` | 문맥이 따라 들어가는 모듈의 역할 |
| `follow_resolved_indirect_calls` | 추출기가 대상을 푼 간접 호출을 따라갈지(기본: 따라가지 않음) |
| `content_out_whats` | 자원 내용의 주소를 쓰는 out 인자의 `what` |
| `core_entry_fields`, `table_filedef_fields` | 구조체 필드의 위치(근거: `core_entry_evidence`, `table_filedef_evidence`) |
| `drop_zero_alternatives` | 0 과 빈 문자열 대안을 뺄지 |

## 시험

```sh
cd tool/tests/resdep && python3 -m unittest discover -s . -p 'test_*.py'
```

작은 모델과 facts 를 시험 안에서 손으로 만든다(`fixture.py`).
