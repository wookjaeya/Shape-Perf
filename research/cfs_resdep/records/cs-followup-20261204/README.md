# CS 공유 테이블 개발 검증

cFS v7.0.1 `native_std` CPU1에서 공유 테이블 의존성을 소스로 대조하고 기준 커밋 `ba3e936`과 이번 수정의 분석 출력을 비교했다. cFS 번들 커밋은 `088b2fa828db9ff7e00733f1908e0eeb59f66ce3`이다. clang 18.1.3(`modules.json`의 `clang` 필드)으로 번역 단위 303개와 분석 모듈 77개를 만들었다. 두 실행은 같은 bitcode와 시작 스크립트를 썼다. 기준 출력은 `ba3e936`의 추출기를 새로 빌드해 같은 입력으로 다시 만든 사건·관계 파일과 바이트까지 같다(기준 실행의 추출기가 낡았을 수 있다는 의심을 확인한 것이다. 이때 facts 한 개, `psp-pc-linux-shared`의 조건 피연산자 두 곳(`cfe_psp_exceptionstorage.c:105`)이 달랐으나 사건과 관계는 하나도 바뀌지 않았다).

## 이번에 확인한 것

| 검증 항목 | 결과 |
|---|---|
| CS가 읽는 기본 이미지와 제공 지점 | `CS.DefTablesTbl[0]`에는 `SAMPLE_APP.ExampleTable`이 있다. SAMPLE_APP의 등록은 `sample_app.c:188`이다. |
| 이름의 전달과 사용 경로 | 정의 행의 이름은 `CFE_SB_MessageStringGet`을 거쳐 결과 행으로 들어가고, CS가 `cs_compute.c:222`에서 그 이름으로 테이블을 공유한다. 기본값 `DISABLED`은 배경 체크섬을 막는다. 이름으로 재계산하는 명령은 해당 행을 선택할 수 있다. [소스 대조](source-witness.md) |
| 제한 길이의 문자열 복사 | 복사하는 쪽(소비 모듈)만 fixture C 소스에서 clang → 추출기 → 해소기 → 추론기를 거쳤다. 등록하는 쪽(제공 모듈)은 손으로 쓴 facts다. 이 복사한 이름으로 다른 앱의 테이블 등록 지점을 연결했다. 잘린 이름은 원래 이름의 등록과 연결하지 않았다. 빈 소스 범위의 기본값, 종료 문자만 들어가는 버퍼, 배열 첨자 근거도 대조했다. |
| 0으로 채운 테이블 이미지 | 기본 번들의 `tables/cs_apptbl`에서 추출되던 `CFE_TBL_FileDef`에 더해, 그 필드가 가리키는 `CS_AppTable` 초기값이 추출된다. 해당 객체가 빠졌다는 미해결 사유가 없어졌다. |
| 빌드에서 실제 CS 공유 의존성 | 기준 실행과 이번 실행 모두 `CFE_TBL_Share`의 테이블 키는 미해결이다. 소스에서 확인한 등록 → 공유 관계 한 건을 `annotations.jsonl`로 채점하면 양쪽 모두 미검출 1건이다. 채점기는 이 주석을 `annotations_without_event`에도 올린다. 제공 쪽은 같은 행위자·파일·줄·키의 사건이 있고(`sample_app#8`), 사용 쪽은 같은 줄의 사건만 있다(`cs#45`, 키가 미해결). |

## 남은 연결

CS의 `CS_GetDefEntryAddr`와 `CS_GetResEntryAddr`는 행의 구조체 타입을 아는 GEP 대신 `base + entry_size * index`로 주소를 계산한다. 정의·결과 테이블의 시작 주소와 크기는 초기화 코드가 채운 래퍼에 있고, 갱신 콜백은 그 래퍼를 인자로 받는다. 현재 facts의 공유 호출은 `CS_AppData.Tbl[4].ResAddr`과 구조체 필드를 포함하지만, 복사 호출의 목적지와 동일한 저장 위치를 닫지 못한다. 제한 길이 복사 facts가 DS·ES·EVS에 기록되는 것과 달리, CS 공유 호출의 이름을 읽는 facts에는 그 복사 쓰기가 없다.

다음 실험은 테이블 래퍼마다 `DefAddr`, `ResAddr`, 행 크기, 콜백을 확인하고, **결과 테이블의 베이스와 행 크기가 같은 경우에만** 바이트 오프셋과 타입이 있는 행 접근을 대응시킨다. 행 번호가 같은 정의→결과 복사 경로를 확인한 뒤 실제 사례를 다시 채점한다. 일치하는 이름의 등록, 같은 타입이지만 다른 결과 테이블, 다른 행, 빈 이름을 대조할 수 있다.

## 같은 번들에서 확인한 두 가지

- **플랫폼의 타임베이스.** 컴파일된 `CFE_PSP_BASE_MODULE_LIST`의 API 초기값에서 등록된 `Init`을 찾아 `platform`의 부팅 진입점으로 삼았다. `cFS-Master` 생성이 SCH_LAB와 CFE_TIME의 조회 및 핸들을 이용한 타이머 사용에 필요한 상태를 제공한다는 4행이 추가됐다. API 문자열 검색에서만 나오던 두 조회 관계가 두 도구에서 모두 나온다. `OS_Application_Startup`은 모듈 초기화를 부른 뒤 주 함수(`CFE_ES_Main`)를 부르고 모든 앱이 그 함수의 코드로 뜨므로, 이 4행의 제공은 사용하는 앱이 뜨기 전에 일어난다(`provider_runs_before_consumer`, `docs/design.md` 4.1 절). 두 호출(모듈 초기화 호출과 주 함수 호출)이 조건 없이 실행된다는 것은 facts 에 기록이 없어 가정이다(소스로 확인했다, `docs/design.md` 4.1 절). 그래서 SCH_LAB 쪽 2행은 `required_candidate`가 아니라 `resource_dependency`이고 `required_candidate`는 0행이다. 플랫폼의 뮤텍스 생성과 HS의 두 동작도 후보로 나왔는데 두 행의 일치 등급은 `may`다. 소스를 읽으면 이 빌드에서 이 두 행은 일어나지 않는다. `OS_MutSemTake`·`OS_MutSemGive`(`iodriver.c:117`, `:122`)는 `API->DeviceMutex != NULL`(`:105`)일 때만 뮤텍스 id 를 얻어 실행되는데, 빌드의 장치 드라이버 모듈 `linux_sysmon` 은 `DeviceMutex` 를 채우지 않고(`linux_sysmon.c:100`, 초기값 `{DevCmd, 0}`) 다른 모듈도 쓰지 않는다. 도구는 이를 판정하지 못하고, 특별 처리도 하지 않았다. 이유는 둘이다. 첫째, `MutexId` 는 두 갈래(`DeviceMutex` 가 널이면 정의되지 않은 id, 아니면 표의 칸)의 `phi` 로 합쳐지는데 `phi` 의 대안에는 갈래의 조건이 실리지 않아, `OS_ObjectIdDefined(MutexId)` 는 "0 또는 표의 칸"으로만 읽힌다(`:115`, `:120`). 둘째, 조건을 실어도 `API` 는 실행 중에 정해지는 모듈 번호로 `CFE_PSP_Module_GetAPIEntry` 가 out 인자로 돌려주는 포인터라 어느 모듈의 초기값을 읽을지 정해지지 않는다. 그래서 두 행은 `may`와 평가하지 못한 조건 1개(`guards_not_evaluated`)로 남는다. 이 두 행의 키는 `DriverMutex-01` 하나인데 `iodriver.c:32-35` 는 `-01`부터 `-07`까지 만든다. 플랫폼 확장 목록은 평가 범위 밖이다. [추가 관계](platform-relations.tsv)
- **SBN의 설정 테이블.** SBN 이미지의 LLVM 구조체는 8필드이고, 소스에서 선언한 구조체는 6필드다. 소스 디버그 정보의 비트 위치와 폭을 확인해 LLVM이 삽입한 `undef` 필드 두 개를 제외했다. 이제 실제 이미지의 채워진 세 peer 행에서 `TaskFlags = SBN_TASK_POLL`(0)을 읽는다. 기본 분석에서 SBN의 미결정 8행은 `off` 19행과 `on` 3행으로 바뀐다. 19행에는 같은 호출에서 생긴 이름 후보가 포함된다. 출력 수는 호출 지점 수와 다르다. 배경 수신 호출의 `on`은 분석한 플래그 조건에 관한 판정이다. [전후 집계](summary.tsv)

확정 실행의 추출기·해소기·추론기·기준선 시험은 252개 실행, 1개 건너뜀이다(추출기 28, resdep 200, 기준선 23, facts 형식 검사 1). 건너뛴 facts 형식 검사는 실제로 추출한 77개 모듈에 따로 실행했고 전체 시험 수에 포함했다. 채점기 시험 19개가 별도로 통과했다. 수정 후 두 번 생성한 사건과 관계 파일은 바이트 단위로 일치한다.

## 재현

[연구 README](../../README.md)의 빌드 절차로 고정 번들의 bitcode를 만든 뒤, 기준 checkout과 이번 checkout 각각에서 `tool/scripts/run_dev.sh`를 같은 `RESDEP_TARGET`과 별도 `RESDEP_OUT`으로 실행한다. `source-witness.md`의 소스·결과 확인 명령과 아래 채점 명령을 사용한다.

```sh
python3 eval/score_relations.py records/cs-followup-20261204/annotations.jsonl "$RESDEP_OUT/pipeline"
python3 -m unittest discover -s eval -p 'test_*.py'
```

이 한 건은 개발 중인 CS 사례이므로 독립 구성의 정밀도·재현율에 포함하지 않는다. 소스 대조와 스텁이 있는 단위 테스트의 범위는 [소스 대조](source-witness.md)에 기록했다.
