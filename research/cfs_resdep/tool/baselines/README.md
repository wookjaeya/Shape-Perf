# 비교 기준선

`CHARTER.md` 4 절의 "추가 발견 관계"를 재는 데 쓰는 기준선 세 개와 비교 스크립트다. 기준선은 도구의 추출기, facts, pipeline 출력을 쓰지 않는다. 읽는 것은 다음뿐이다.

- `modules.json`(모듈 이름, 종류, 소스 목록, 번들 위치, 빌드 디렉터리)
- 빌드의 `compile_commands.json`(include 경로, 테이블 이미지의 소유 앱)
- 번들 소스 트리의 글
- Startup Script
- 모듈별 bitcode 에 대한 `llvm-nm-18` 출력(Call Graph 만)

## 실행

```sh
W=../work/resdep          # 저장소 밖 작업 디렉터리 (기본값: $RESDEP_WORK 또는 <저장소>/../work/resdep)
tool/baselines/run_baselines.py \
    --target-dir $W/targets/cfs-v7.0.1-native_std-cpu1 \
    --startup    targets/cfs-v7.0.1-native_std-cpu1/cfe_es_startup.scr \
    --out        $W/run/dev/baselines

tool/baselines/compare.py --relations <도구 출력>/relations.jsonl --baselines $W/run/dev/baselines
```

- 기준선 하나만 돌릴 때는 `callgraph.py`, `apistring.py`, `sbgraph.py` 를 같은 인자로 부른다.
- `compare.py` 는 `relations.jsonl` 이 없어도 돈다. 그때는 기준선 표만 낸다. `events.jsonl` 은 기본으로 `relations.jsonl` 옆에서 찾는다.
- 시험: `python3 -m unittest discover -s tool/tests/baselines -v`. 합성 소스 트리를 작업 디렉터리에 만들어 쓰고 지운다.

## 출력 형식

세 기준선 모두 관계 하나를 JSON 한 줄로 쓴다.

```json
{"baseline": "sbgraph",
 "provider": {"module": "evs", "file": "cfe/modules/evs/fsw/src/cfe_evs_utils.c", "line": 453, "line_end": 455,
              "api": "CFE_MSG_Init", "role": "publisher"},
 "consumer": {"module": "hs", "file": "apps/hs/fsw/src/hs_app.c", "line": 90, "line_end": 93,
              "api": "CFE_SB_SubscribeEx", "role": "subscriber"},
 "resource": {"type": "sb_route", "key": "CFE_EVS_LONG_EVENT_MSG_MID"},
 "note": "publisher CFE_MSG_Init; subscriber CFE_SB_SubscribeEx"}
```

- 파일 이름은 번들 뿌리에서의 상대 경로다(bitcode 안의 이름과 같다).
- `line` 은 API 이름이 있는 줄, `line_end` 는 그 호출의 닫는 괄호가 있는 줄이다. 비교의 줄 허용 범위에 쓴다.
- `api`, `role`(`publisher`, `subscriber`), `table`(테이블 이미지 모듈)은 덧붙인 필드다.
- 자원 유형 이름은 API 모델(`model/cfs-v7.0.1/`)의 것을 쓴다. Call Graph 는 `function`, `data` 다.

| 파일 | 내용 |
|---|---|
| `callgraph.jsonl`, `callgraph_summary.json` | 기호 단위 관계, 모듈 간 간선, 앱–앱 간선, 정의 모듈이 없는 기호, 정의 모듈이 여럿인 기호 |
| `apistring.jsonl`, `apistring_sites.jsonl`, `apistring_summary.json` | 관계, 찾은 호출 지점 전부와 이름 해소 결과, 유형별 수와 미해결 까닭 |
| `sbgraph.jsonl`, `sbgraph_tables.jsonl`, `sbgraph_sites.jsonl`, `sbgraph_summary.json` | 호출끼리의 쌍, 테이블 변형의 쌍, 지점, 요약 |
| `baselines_run.json` | 입력 해시, 도구 버전, 수, 실행 시간 |

## Call Graph (`callgraph.py`)

- 모듈마다 `llvm-nm-18` 로 정의한 전역 기호와 정의하지 않은 기호를 얻는다. 정의하지 않은 기호를 그것을 정의한 모듈로 잇는다.
- 기호 문자: `T` `W` 는 함수, `D` `B` `R` `C` `V` `G` `S` 는 데이터, 소문자(지역 기호)는 링크에 쓰이지 않으므로 뺀다. `U` `w` `v` 는 정의하지 않은 기호다.
- 관계의 provider 는 정의한 모듈, consumer 는 참조한 모듈이다. 파일과 줄은 없다(`null`).
- 정의 모듈이 여럿이면 모두에 잇고 `note` 와 요약에 적는다. 어느 것이 링크되는지는 정하지 않는다.
- 정의 모듈이 없는 기호(C 라이브러리 등)는 수와 예만 요약에 남긴다.

## API 문자열 검색 (`apistring.py`)

모듈의 C 파일과, 그 파일이 같은 컴포넌트 디렉터리에서 include 하는 헤더에서 아래 API 의 호출 지점을 글로 찾는다.

- 컴포넌트 디렉터리: 번들에서 따로 관리되는 저장소(앱, 라이브러리, cFE, OSAL, PSP) 하나의 뿌리. 소스 파일 위로 올라가며 처음 만나는 `.git` 이 있는 디렉터리이고, 없으면 처음 만나는 `CMakeLists.txt` 가 있는 디렉터리다. 빌드 트리의 생성 소스는 자기 디렉터리.
- include 는 컴파일러처럼 찾는다(포함한 파일의 디렉터리, 그다음 `-iquote` `-I` `-isystem`). 빌드 트리의 생성 헤더는 컴포넌트 헤더로 넘겨 주기만 하므로 따라가되 목록에는 넣지 않는다. 다른 컴포넌트의 헤더는 따라가지 않는다.
- 주석 안, 전처리 지시문(매크로 본문) 안, 선언과 정의는 호출로 세지 않는다. `#if` 는 풀지 않는다.

| 자원 유형 | 제공 쪽 | 사용 쪽 |
|---|---|---|
| `table` | `CFE_TBL_Register`(인자 1) | `CFE_TBL_Share`(1), `CFE_TBL_GetInfo`(1) |
| `cds` | `CFE_ES_RegisterCDS`(2) | `CFE_ES_GetCDSBlockIDByName`(1) |
| `osal_queue` | `OS_QueueCreate`(1) | `OS_QueueGetIdByName`(1) |
| `osal_binsem` | `OS_BinSemCreate`(1) | `OS_BinSemGetIdByName`(1) |
| `osal_countsem` | `OS_CountSemCreate`(1) | `OS_CountSemGetIdByName`(1) |
| `osal_mutex` | `OS_MutSemCreate`(1) | `OS_MutSemGetIdByName`(1) |
| `osal_task` | `OS_TaskCreate`(1), `CFE_ES_CreateChildTask`(1) | `OS_TaskGetIdByName`(1), `CFE_ES_GetTaskIDByName`(1) |
| `osal_timebase` | `OS_TimeBaseCreate`(1) | `OS_TimeBaseGetIdByName`(1) |
| `osal_timer` | `OS_TimerCreate`(1), `OS_TimerAdd`(1) | `OS_TimerGetIdByName`(1) |
| `sb_pipe` | `CFE_SB_CreatePipe`(2) | `CFE_SB_GetPipeIdByName`(1) |
| `es_app` | Startup Script 의 `CFE_APP` 줄, 코어 모듈의 `CFE_*_ModuleEntry` 초기값(`.TaskMain` 이 있는 것) | `CFE_ES_GetAppIDByName`(1) |
| `es_lib` | Startup Script 의 `CFE_LIB` 줄 | `CFE_ES_GetLibIDByName`(1) |

`osal_timebase`, `osal_timer` 는 큐, 세마포어, 뮤텍스, task 와 같은 "만들기 / 이름으로 ID 찾기" 꼴이고 API 모델에도 있어 함께 찾는다.

이름 인자를 푸는 규칙:

- 문자열 상수면 그 값(붙어 있는 상수는 잇는다).
- 매크로 이름이면 그 C 파일과 위 헤더들에서 `#define` 을 한 번 찾는다. 값이 문자열 상수일 때만 푼다. 값이 다른 매크로나 식이면 따라가지 않는다. 전처리는 하지 않는다.
- 같은 이름을 가진 제공 쪽과 사용 쪽을 잇는다. `table` 과 `cds` 는 제공 쪽 이름을 문서에 적힌 `APP.Name` 꼴로도 맞춘다. `APP` 은 그 모듈의 Startup Script 앱 이름(코어 모듈은 `ModuleEntry` 의 이름)이다.

미해결 까닭(`apistring_summary.json` 의 `unresolved`):

| 까닭 | 뜻 |
|---|---|
| `expression` | 멤버, 첨자, 호출, 형 변환, 연산이 든 인자 |
| `variable_or_parameter` | 컴포넌트에 `#define` 이 없는 식별자(변수, 매개변수) |
| `macro_not_in_component` | 대문자 식별자인데 컴포넌트 헤더에 정의가 없다 |
| `macro_not_string_literal` | 매크로 값이 문자열 상수가 아니다 |
| `macro_conflicting_values` | 값이 다른 정의가 여럿이다 |
| `missing_argument` | 인자 수가 모자란다 |

## SB 그래프 (`sbgraph.py`)

- 구독: `CFE_SB_Subscribe`, `CFE_SB_SubscribeEx`, `CFE_SB_SubscribeLocal`(인자 0). 발행: `CFE_MSG_Init`, `CFE_MSG_SetMsgId`(인자 1). 찾는 파일은 API 문자열 검색과 같다.
- 키는 인자에 적힌 메시지 ID 매크로 이름이다: 대문자 식별자이고, 뒤에 괄호가 오지 않고, 멤버 이름이 아닌 것(`CFE_SB_ValueToMsgId(CS_CMD_MID)` 의 `CS_CMD_MID`). 값은 계산하지 않고 이름이 같으면 잇는다.
- 관계의 provider 는 발행 지점, consumer 는 구독 지점이다(메시지가 흐르는 방향).
- 미해결 까닭: `expression`(멤버, 첨자), `no_macro_name`(변수, 매개변수), `numeric_literal`, `several_macro_names`, `missing_argument`.
- 테이블 변형(`sbgraph_tables`, 따로 표시): 호출에서 본 매크로 이름을 `tables/` 아래 테이블 소스(`kind: table` 모듈)에서 찾는다. 언급은 그 테이블 이미지를 가진 앱(컴파일 대상 `tblobj_<cpu>_<앱>.tbl…` 에서 얻는다)의 것으로 둔다. 글만으로는 테이블이 그 ID 를 보내는지 받는지 알 수 없으므로, 구독 호출과는 테이블 쪽을 발행자로, 발행 호출과는 테이블 쪽을 구독자로 잇는다. 요약에 두 방향의 수를 따로 적는다.

## 비교 (`compare.py`)

- 단위: 자원 유형 하나 안에서 (제공 지점, 자원 키, 사용 지점). 같은 단위가 여러 번 나오면 하나로 센다.
- 지점이 같다는 기준: 파일 이름이 같고(앞의 `./` 는 뺀다. Startup Script 는 `startup script` 와 `*.scr` 를 같은 파일로 본다), 도구의 줄이 기준선 지점의 문장 안에 있다. 문장은 `line` 부터 `line_end` 까지이고, `--line-slack N` 으로 양쪽에 N 줄씩 넓힌다(기본 0).
- 지점 비교에서는 방향을 보지 않는다. SB 그래프는 발행→구독, 도구는 상태의 순서(구독→송신)로 적기 때문이다. 모듈 쌍은 아래처럼 방향을 맞춘다.
- 키: SB 그래프는 매크로 이름, 도구는 값이라 SB 그래프와는 키를 비교하지 않는다. 두 지점이 메시지 ID 를 정한다. SB 그래프는 (발행 모듈, 구독 모듈) 쌍으로도 비교한다. 테이블 변형은 지점이 테이블 소스의 줄이어서 모듈 쌍으로만 비교한다.
- 모듈 쌍의 발행자(2026-12-10 고침): 도구 관계의 `state` 로 정한다. `published` 면 제공 쪽, `subscribed` 면 사용 쪽이 발행한다. `state` 가 없는 관계(association, unknown)는 쌍을 만들지 않고 `tool_relations_not_decided` 로 센다. 모듈이 없는 모델 사건(trigger, 기동 단계)은 행위자의 모듈로 둔다.
  - API 안에서 서비스가 보내는 메시지(구독 안의 보고 등)는 두 귀속으로 낸다. `service`(기본): 보내는 코드가 있는 서비스 모듈. 기준선과 같은 단위다. `caller`: 그 API 를 부른 모듈. 호출자 추적으로 드러난 관계다. 기준선은 "어느 앱의 호출이 서비스 안의 송신을 일으키는가"를 표현하지 못한다.
  - 전의 규칙(`--sb-direction api_name`)은 두 API 이름 중 구독 API 가 아닌 쪽을 발행자로 보았다. API 안의 보고는 거꾸로 적고, 일반 송신 → 수신처럼 두 쪽 모두 구독 API 가 아니거나 모두 구독 API 인 관계는 버렸다. 기록을 다시 내기 위해 남긴다.
  - `run_dev.sh` 는 세 형태를 낸다: `compare.json`(의존성 등급, `state`), `compare_level_only.json`(의존성 등급, 전 규칙), `compare_earlier.json`(모든 등급, 전 규칙. 2026-12-10 전의 기록과 같다).
- SB 그래프의 두 파일: `sbgraph` 는 호출끼리의 쌍, `sbgraph_tables` 는 테이블 언급이 낀 쌍만 담는다(`pair_tables`). SB 그래프 전체는 둘의 합이며 `compare.py` 가 `sbgraph_all` 로 모듈 쌍을 비교한다(2026-12-10 더함). `sbgraph_tables` 하나와의 비교는 호출끼리의 쌍(개발 빌드 3 쌍)을 도구 단독으로 잘못 센다.
- 의존성 등급만 비교하면 SB 그래프의 지점 표(`sb_route`)는 맞는 것이 없다(`in_api` 0). 기준선의 발행 지점은 `CFE_MSG_Init` 이고 도구의 의존성은 송신 호출에서 시작하기 때문이다. SB 는 모듈 쌍이 공통 단위다.
- 기본으로 빼는 것: 도구의 `same-app` 층 관계, 기준선에서 제공과 사용이 같은 모듈인 관계(`--same-module` 로 넣는다). 제공 사건이 없는 도구 관계(`unknown`)는 짝을 지을 수 없어 따로 센다.
- `--level` 로 도구 관계의 수준을 고른다(여러 번 쓸 수 있다).

| 열 | 뜻 |
|---|---|
| `tool` | 도구 단위 수 |
| `in_api` | 그중 두 사건의 API 가 기준선이 찾는 제공 쪽 API 와 사용 쪽 API 인 것(기준선이 찾을 수 있었던 것) |
| `base` | 기준선 단위 수 |
| `both_t`, `both_b` | 맞은 단위 수(도구 쪽에서 센 것, 기준선 쪽에서 센 것) |
| `only_t`, `only_t_api` | 도구에만 있는 단위, 그중 `in_api` 인 것 |
| `only_b` | 기준선에만 있는 단위 |

- Call Graph 는 모듈로 비교한다. 도구 관계의 두 모듈 사이에 어느 방향이든 직접 간선이 있으면 "보인다"로 센다.
- `--json` 으로 결과 전체(어긋난 예 포함)를 쓴다.
