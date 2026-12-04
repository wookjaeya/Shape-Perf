# CS 공유 테이블 개발 검증

cFS v7.0.1 `native_std` CPU1에서 공유 테이블 의존성을 소스로 대조하고 기준 커밋 `ba3e936`과 이번 수정의 분석 출력을 비교했다. cFS 번들 커밋은 `088b2fa828db9ff7e00733f1908e0eeb59f66ce3`이다. Clang/LLVM 18.1.8로 번역 단위 303개와 분석 모듈 77개를 만들었다. 두 실행은 같은 bitcode와 시작 스크립트를 썼다.

## 이번에 확인한 것

| 검증 항목 | 결과 |
|---|---|
| CS가 읽는 기본 이미지와 제공 지점 | `CS.DefTablesTbl[0]`에는 `SAMPLE_APP.ExampleTable`이 있다. SAMPLE_APP의 등록은 `sample_app.c:188`이다. |
| 이름의 전달과 사용 경로 | 정의 행의 이름은 `CFE_SB_MessageStringGet`을 거쳐 결과 행으로 들어가고, CS가 `cs_compute.c:222`에서 그 이름으로 테이블을 공유한다. 기본값 `DISABLED`은 배경 체크섬을 막는다. 이름으로 재계산하는 명령은 해당 행을 선택할 수 있다. [소스 대조](source-witness.md) |
| 제한 길이의 문자열 복사 | LLVM으로 컴파일한 fixture에서 복사한 이름으로 다른 앱의 테이블 등록 지점을 연결했다. 잘린 이름은 원래 이름의 등록과 연결하지 않았다. 빈 소스 범위의 기본값, 종료 문자만 들어가는 버퍼, 배열 첨자 근거도 대조했다. |
| 0으로 채운 테이블 이미지 | 기본 번들의 `tables/cs_apptbl`에서 추출되던 `CFE_TBL_FileDef`에 더해, 그 필드가 가리키는 `CS_AppTable` 초기값이 추출된다. 해당 객체가 빠졌다는 미해결 사유가 없어졌다. |
| 빌드에서 실제 CS 공유 의존성 | 기준 실행과 이번 실행 모두 `CFE_TBL_Share`의 테이블 키는 미해결이다. 소스에서 확인한 등록 → 공유 관계 한 건을 `annotations.jsonl`로 채점하면 양쪽 모두 미검출 1건이다. |

## 남은 연결

CS의 `CS_GetDefEntryAddr`와 `CS_GetResEntryAddr`는 행의 구조체 타입을 아는 GEP 대신 `base + entry_size * index`로 주소를 계산한다. 정의·결과 테이블의 시작 주소와 크기는 초기화 코드가 채운 래퍼에 있고, 갱신 콜백은 그 래퍼를 인자로 받는다. 현재 facts의 공유 호출은 `CS_AppData.Tbl[4].ResAddr`과 구조체 필드를 포함하지만, 복사 호출의 목적지와 동일한 저장 위치를 닫지 못한다. 제한 길이 복사 facts가 DS·ES·EVS에 기록되는 것과 달리, CS 공유 호출의 이름을 읽는 facts에는 그 복사 쓰기가 없다.

다음 실험은 테이블 래퍼마다 `DefAddr`, `ResAddr`, 행 크기, 콜백을 확인하고, **결과 테이블의 베이스와 행 크기가 같은 경우에만** 바이트 오프셋과 타입이 있는 행 접근을 대응시킨다. 행 번호가 같은 정의→결과 복사 경로를 확인한 뒤 실제 사례를 다시 채점한다. 일치하는 이름의 등록, 같은 타입이지만 다른 결과 테이블, 다른 행, 빈 이름을 대조할 수 있다.

## 같은 번들에서 확인한 두 가지

- **플랫폼의 타임베이스.** 컴파일된 `CFE_PSP_BASE_MODULE_LIST`의 API 초기값에서 등록된 `Init`을 찾아 `platform`의 부팅 진입점으로 삼았다. `cFS-Master` 생성이 SCH_LAB와 CFE_TIME의 조회 및 핸들을 이용한 타이머 사용에 필요한 상태를 제공한다는 4행이 추가됐다. API 문자열 검색에서만 나오던 두 조회 관계가 두 도구에서 모두 나온다. 플랫폼의 뮤텍스 생성과 HS의 두 동작도 후보로 나왔는데 두 행의 일치 등급은 `may`다. 플랫폼 확장 목록은 평가 범위 밖이다. [추가 관계](platform-relations.tsv)
- **SBN의 설정 테이블.** SBN 이미지의 LLVM 구조체는 8필드이고, 소스에서 선언한 구조체는 6필드다. 소스 디버그 정보의 비트 위치와 폭을 확인해 LLVM이 삽입한 `undef` 필드 두 개를 제외했다. 이제 실제 이미지의 채워진 세 peer 행에서 `TaskFlags = SBN_TASK_POLL`(0)을 읽는다. 기본 분석에서 SBN의 미결정 8행은 `off` 19행과 `on` 3행으로 바뀐다. 19행에는 같은 호출에서 생긴 이름 후보가 포함된다. 출력 수는 호출 지점 수와 다르다. 배경 수신 호출의 `on`은 분석한 플래그 조건에 관한 판정이다. [전후 집계](summary.tsv)

확정 실행의 추출기·해소기·추론기·기준선 시험은 226개 실행, 1개 건너뜀이다. 건너뛴 facts 형식 검사는 실제로 추출한 77개 모듈에 따로 실행했고 전체 시험 수에 포함했다. 채점기 시험 3개가 별도로 통과했다. 수정 후 두 번 생성한 사건과 관계 파일은 바이트 단위로 일치한다.

## 재현

[연구 README](../../README.md)의 빌드 절차로 고정 번들의 bitcode를 만든 뒤, 기준 checkout과 이번 checkout 각각에서 `tool/scripts/run_dev.sh`를 같은 `RESDEP_TARGET`과 별도 `RESDEP_OUT`으로 실행한다. `source-witness.md`의 소스·결과 확인 명령과 아래 채점 명령을 사용한다.

```sh
python3 eval/score_relations.py records/cs-followup-20261204/annotations.jsonl "$RESDEP_OUT/pipeline"
python3 -m unittest discover -s eval -p 'test_*.py'
```

이 한 건은 개발 중인 CS 사례이므로 독립 구성의 정밀도·재현율에 포함하지 않는다. 소스 대조와 스텁이 있는 단위 테스트의 범위는 [소스 대조](source-witness.md)에 기록했다.
