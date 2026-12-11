# CS 공유 테이블 의존성 소스 대조

cFS v7.0.1 `native_std` CPU1 개발 구성에서 분석이 찾아야 할 관계 한 건을 소스로 확인했다. `CS.DefTablesTbl[0]`에서 가져온 테이블 이름은 `SAMPLE_APP.ExampleTable`이고, 필요한 상태는 `registered`다. 아래 경로와 줄 번호는 cFS 번들 `088b2fa828db9ff7e00733f1908e0eeb59f66ce3`, CS `8510c5c0bd3e3b777086ad4b48aee3e79875553a`, SAMPLE_APP `2f93d1a4159a02b18d67ee83342c9e96b90e23e4`, cFE `c5fb2b4d540bd55eb6c3707da7dd13eee679d4dd`를 기준으로 한다.

| 제공 지점 | 자원 키 | 사용 지점 | 상태 |
|---|---|---|---|
| SAMPLE_APP `CFE_TBL_Register`, `apps/sample_app/fsw/src/sample_app.c:188` | table / `SAMPLE_APP.ExampleTable` | CS `CFE_TBL_Share`, `apps/cs/fsw/src/cs_compute.c:222` | `registered` |

## 소스에서 확인한 경로

1. CPU1 시작 스크립트 6행과 16행은 `SAMPLE_APP`과 `CS`를 각각 기동한다. SAMPLE_APP은 등록할 때 `"ExampleTable"`을 넘긴다. cFE 테이블 등록 경로가 호출 앱 이름을 받아 전체 이름을 만들고 레지스트리의 소유자를 지정한다. 근거는 `cfe/modules/tbl/fsw/src/cfe_tbl_registry.c:86-87`, `cfe_tbl_internal.c:203`, `cfe_tbl_api.c:109-113,145-149`다.
2. CPU1 빌드의 컴파일 DB가 가리키는 `sample_defs/tables/cs_tablestbl.c:37`의 0번 행은 `DISABLED`와 `SAMPLE_APP.ExampleTable`을 함께 담는다. 89행은 이 배열을 `CS.DefTablesTbl` 이미지로 지정한다. 소스 트리에는 이름이 같은 앱 기본 소스도 있으므로 컴파일 DB로 실제 선택을 확인했다.
3. `apps/cs/fsw/src/cs_init.c:146-156,200-208`에서 Tables용 래퍼에 정의·결과 테이블의 행 크기와 업데이트 콜백을 설정한다. `cs_table_processing.c:786-794,819-851`에서 테이블 주소를 얻고, 248–252행에서 콜백을 호출한다. `cs_utils.c:88-127`의 공통 도우미 두 개는 각 래퍼의 시작 주소에 행 크기와 행 번호의 곱을 더한다. 콜백은 **같은 행 번호**로 두 테이블의 엔트리를 찾고(`cs_table_processing.c:640-644`), 정의 행의 상태와 이름을 결과 행에 옮긴다(655행, 688–696행). `CS_StateValid`는 `DISABLED`도 받아들인다(`cs_utils.h:569-572`). 이름 복사에 쓰는 `CFE_SB_MessageStringGet`은 소스 최대 길이와 목적지 최대 길이에서 NUL 한 글자를 뺀 한도를 지킨다(`cfe/modules/sb/fsw/src/cfe_sb_util.c:131-178`).
4. **배경 주기**는 전역 체크섬 상태와 개별 행의 `ENABLED`를 확인한다(`apps/cs/fsw/src/cs_utils.c:597-612,927-948`). 기본 이미지의 0번 행은 이 경로에서 건너뛴다. **이름으로 재계산하는 명령**은 현재 작업 상태를 확인한 뒤, 이름이 같고 `EMPTY`가 아닌 행을 골라 자식 task에 넘긴다(`cs_dispatch.c:367-371`, `cs_table_cmds.c:139-169`, `cs_utils.c:421-446`). 자식 task는 엔트리 상태를 일시적으로 `DISABLED`로 두고 `CS_ComputeTables`를 호출한다(`cs_compute.c:695-740`). 명령 인자는 행을 고르는 데 쓰이며, 체크섬 코드가 넘기는 이름은 선택한 **결과 행**의 값이다.
5. `CS_ComputeTables`는 그 이름을 `CS_RefreshTableData`로 넘긴다(`apps/cs/fsw/src/cs_compute.c:404-417`). 초기 주소가 없으면 이름으로 크기 정보를 얻고(`CFE_TBL_GetInfo`, 185–201행), 정보 조회에 성공했으며 버퍼 주소가 없을 때 `CFE_TBL_Share`에 이른다(212–222행, 270–278행). `Share`는 전체 이름을 레지스트리에서 찾은 뒤 접근 기술자를 연결한다(`cfe/modules/tbl/fsw/src/cfe_tbl_api.c:184-208`, `cfe_tbl_transaction.c:104-124`, `cfe_tbl_registry.c:228-247`). 테이블 주소를 읽으려면 그 뒤에 적재 상태도 필요하다.

## 비교에 쓸 사례

아래는 소스에서 도출한 기대 결과다. 수정된 이미지를 만들어 cFS에서 명령을 보낸 실험은 수행 전이다.

| 구성과 경로 | 기대 관찰 |
|---|---|
| 기본 이미지, 배경 주기 | 0번 행은 `DISABLED`이므로 배경 체크섬이 이 이름을 사용하지 않는다. |
| 기본 이미지, 같은 이름으로 재계산 명령 | 초기화와 태스크 호출 조건이 성립하면 0번 행을 선택한다. 크기 조회 성공 후 공유가 필요한 경로에서 위의 등록→공유 관계를 확인할 수 있다. |
| 0번 행을 `EMPTY`와 빈 이름으로 바꾼 유효한 이미지, 같은 이름으로 재계산 명령 | 결과 행을 찾지 못해 재계산 자식 task를 시작하지 않는다. |
| 0번 행의 이름을 등록하는 앱이 없는 이름으로 바꾼 유효한 이미지, 새 이름으로 재계산 명령 | CS의 행 이름 비교는 성공할 수 있으나 cFE의 크기 조회가 실패해 공유 호출 앞에서 중단된다. 기존 `SAMPLE_APP`의 등록을 이 이름의 제공자로 연결할 근거가 없다. |

## 확인한 빌드와 비교 방법

기준 분석의 `events.jsonl`에서 `sample_app#8`의 이름은 `SAMPLE_APP.ExampleTable`이고, `cs#45`의 이름은 미해결이다. `relations.jsonl`에서 두 사건을 직접 잇는 행은 0개다. 사건 ID는 기준 실행의 로컬 값이므로 다른 실행은 같은 API·앱·파일·줄로 찾는다. `table` 효과만 비교하면 같은 API 호출의 서비스·CDS 효과가 섞이지 않는다.

```sh
# cFS 번들 루트에서 실행. RESDEP_OUTPUT은 tool/scripts/run_dev.sh 결과의 pipeline 디렉터리다.
python3 -c 'import json; d=json.load(open("build-native_std/native/default_cpu1/compile_commands.json")); print(*(e["file"] for e in d if e["file"].endswith("/cs_tablestbl.c")), sep="\n")'
strings build-native_std/exe/cpu1/cf/cs_tablestbl.tbl | rg 'CS\.DefTablesTbl|SAMPLE_APP\.ExampleTable'
jq -c 'select(.resource.type=="table" and ((.actor=="SAMPLE_APP" and .api=="CFE_TBL_Register" and .loc.line==188) or (.actor=="CS" and .api=="CFE_TBL_Share" and .loc.line==222))) | {id, actor, api, loc, key:.resource.key, resolution:.resource.resolution}' "$RESDEP_OUTPUT/events.jsonl"
jq -c 'select(.resource.type=="table" and .provider_actor=="SAMPLE_APP" and .consumer_actor=="CS" and .provider_api=="CFE_TBL_Register" and .consumer_api=="CFE_TBL_Share" and .resource.key=="SAMPLE_APP.ExampleTable") | {provider,consumer,resource,state,level,match}' "$RESDEP_OUTPUT/relations.jsonl"
```

설치된 CPU1의 `coverage-cs-cs_table_processing-testrunner`, `coverage-cs-cs_table_cmds-testrunner`, `coverage-cs-cs_compute-testrunner`, `coverage-cs-cs_utils-testrunner`를 각각 실행했다. 테스트 105개와 단언문 931개가 모두 통과했다. 이 단위 테스트는 주변 API를 스텁으로 대체한다. 실제 등록과 공유가 이어지는지를 실행으로 확인하려면 CPU1이 운영 상태에 들어간 뒤 로컬 테스트 구성에서 이름 재계산 명령을 보내고, 호출 지점 또는 레지스트리 접근 기술자를 관찰해야 한다.
