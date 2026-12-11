# C1 대상: BP 와 CF 가 든 임무 빌드, 수정 전, cpu tx

사례 C1(`docs/case_applicability.md`)을 도구로 돌려 보기 위한 둘째 분석 대상이다.
앱 BP 가 계수 세마포어 `BP0_tsem`, `BP1_tsem` 을 만들고, 앱 CF 가 자기 구성 테이블에 적힌 이름으로 그것을 찾는다.
사례와 두 앱의 코드는 이미 읽었다. 그래서 이 대상은 개발 자료다.

## 파일

| 파일 | 내용 |
|---|---|
| `target.yaml` | 구성 요소의 저장소와 커밋, 빌드 절차, 임무 구성 디렉터리의 출처, bitcode 를 만드는 데 쓰는 서술, 결과의 수 |
| `cfe_es_startup.scr` | 빌드가 설치한 시작 스크립트의 사본 |
| `modules.sha256` | 모듈별 bitcode 의 sha256 |
| `variants.yaml` | 통제 변형의 정의 |
| `variants.sha256` | 변형마다 바뀐 입력과 출력의 sha256 |
| `model_applicability.md` | v7.0.1 용 모델이 이 빌드의 소스에 맞는지 본 결과 |

수정 뒤 빌드는 `targets/c1-bpxfer-post-1df262a-tx/` 에 있다. CF 의 커밋만 다르다.

## 어느 빌드가 주 대상인가

스크립트로 만들 수 있는 빌드는 넷이다: CF 수정 전·후 × 번들 커밋 둘. 이미지는 빌드마다 cpu 둘(tx, rx)이다.

| 선택 | 까닭 |
|---|---|
| CF 수정 전 (`281a941`) | 결함이 있는 쪽이다. 조회가 한 번 실패하면 CF 의 초기화가 실패한다(`cf_cfdp.c:991-1001`). 수정(`833fdbb`)은 그 조회에 재시도를 넣었다 |
| 번들 `1df262a` | 그 시기의 번들 커밋 둘 가운데 앞의 것이다. BP 의 워크플로는 번들의 main 을 따랐고, 어느 커밋으로 돌았는지는 기록이 없다 |
| cpu tx | 두 cpu 는 같은 앱과 같은 시작 스크립트를 쓴다. CF 테이블의 세마포어 이름도 같다 |

다른 빌드의 쓰임:

| 빌드 | 쓰임 |
|---|---|
| 수정 뒤, `1df262a`, tx | 같은 관계에 재시도가 붙었을 때의 출력을 본다. 수정 전과 짝으로 쓴다 |
| 번들 `1b0b338` | 번들 커밋의 선택이 결과를 바꾸는지 본다. bitcode 는 config, core-tx, es, evs, osal, sb, tbl, time 이 다르고 bp, bplib, cf, 테이블 넷은 같다 |
| cpu rx | 받는 쪽 이미지다. core-rx, bp_flowtable, cf_def_config(27 행의 값 하나)가 다르다 |

## 다시 만드는 절차

`$RESDEP_WORK` 는 저장소 밖의 작업 디렉터리다. 명령은 `research/cfs_resdep/` 에서 친다. 시간은 이 기계에서 잰 값이다.

1. 소스를 받고 gcc 로 빌드한다. 25 초(네트워크 포함).

   ```sh
   tool/scripts/fetch_target_c1.sh $RESDEP_WORK/src-c1 pre 1df262a
   ```

   - 결과는 `$RESDEP_WORK/src-c1/c1-pre-1df262a/` 아래의 `bundle/`, `app_path/`, `ws/bpxfer_defs/`, `ws/build/`, `ws/exe/` 다.
   - 절차는 BP 저장소의 워크플로를 따른다. 다른 점은 스크립트 머리에 적었다.
   - TinyCBOR 가 호스트의 `/usr/local` 에 있어야 한다. 없으면 스크립트가 멈추고 방법을 알려 준다.

2. 모듈별 bitcode 를 만든다. 3–4 초.

   ```sh
   T=$RESDEP_WORK/src-c1/c1-pre-1df262a
   tool/scripts/build_bitcode.py \
       --cfs-dir $T/bundle --build-dir $T/ws/build/native/default \
       --target-yaml targets/c1-bpxfer-pre-1df262a-tx/target.yaml \
       --root app_path=$T/app_path --root mission_defs=$T/ws/bpxfer_defs --root build=$T/ws/build \
       --out $RESDEP_WORK/targets/c1-bpxfer-pre-1df262a-tx \
       --sha256-list $RESDEP_WORK/targets/c1-bpxfer-pre-1df262a-tx/modules.sha256
   ```

   - compile database 285 항목 가운데 185 개를 컴파일한다. 실패 0. 비행 코드가 아닌 것 89, 다른 cpu 의 것 11 은 뺀다.
   - 모듈 35 개: app 6, core 9, generated 3, osal 4, psp 9, table 4.
   - `tinycbor` 는 미리 빌드된 것이라 compile database 에 없다. `modules.json` 의 `not_analysed` 에 적힌다.
   - `modules.sha256` 은 이 디렉터리의 것과 같아야 한다. `core-tx` 한 줄만은 다르다. 빌드 날짜, 사용자, 호스트가 든 생성 소스 때문이다.

3. 통제 변형을 만든다. 1.5 초.

   ```sh
   tool/scripts/make_variants.py \
       --target-yaml targets/c1-bpxfer-pre-1df262a-tx/target.yaml \
       --base $RESDEP_WORK/targets/c1-bpxfer-pre-1df262a-tx \
       --out $RESDEP_WORK/variants/c1-bpxfer-pre-1df262a-tx \
       --check targets/c1-bpxfer-pre-1df262a-tx/variants.sha256
   ```

   - 변형마다 완결된 대상 디렉터리가 생긴다: `modules.json`, `bc/`, `cfe_es_startup.scr`, `variant.json`.
   - 사실까지 만들려면 `--facts <기본 대상의 사실> --extract <resdep-extract> --apis <apis.json>` 을 더한다. 바뀐 모듈만 다시 추출하고 나머지는 복사한다. 2.7 초.

4. 모델과 소스를 대조한다. 0.9 초.

   ```sh
   tool/scripts/model_applicability.py \
       --target-yaml targets/c1-bpxfer-pre-1df262a-tx/target.yaml \
       --ref <v7.0.1 번들 뿌리> --other $RESDEP_WORK/src-c1/c1-pre-1df262a/bundle \
       --json $RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/model_applicability.json \
       --diff-dir $RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/model_applicability_diffs
   ```

5. 사실을 뽑고 변형마다 Pass 4–5 를 돌린다. 수정 뒤 빌드도 같이 돈다.

   ```sh
   # 기본 대상의 사실: 145 초(모듈 bplib 하나가 145 초). 수정 뒤 빌드도 같은 방법이다
   python3 -m resdep model apis model/cfs-v7.0.1 -o $RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/apis.json   # tool/ 에서
   tool/tests/extract/run_target.py --extract $RESDEP_WORK/build/extract/resdep-extract \
       --target $RESDEP_WORK/targets/c1-bpxfer-pre-1df262a-tx \
       --apis $RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/apis.json --out $RESDEP_WORK/run/c1-bpxfer-pre-1df262a-tx/facts
   # 3 번을 --facts, --extract, --apis 와 함께 두 대상에 돌린 뒤: 12 개 실행, 21 초
   tool/scripts/run_c1.py --out $RESDEP_WORK/run/c1 --records records/c1-run-20261203
   ```

   - `run_c1.py` 는 `target.yaml` 의 `analysis_params` 를 `--param` 으로 넘긴다. 이 cFE 는 코어 서비스를 표 하나(`CFE_ES_ObjectTable`)로 선언하므로 그 표의 꼴을 여기서 준다(`docs/design.md` 3.11 절).
   - `focus` 는 기록에 보일 행을 고르는 것이다. 분석의 입력이 아니다.
   - 결과는 `records/c1-run-20261203/` 에 있다.

## 통제 변형

**변형은 실험 통제다.** V0 만 빌드된 그대로의 임무 구성이다. 나머지는 고정한 빌드에 서술된 변경 하나를 준 것이고, 입력을 바꾸었을 때 출력이 따라 바뀌는지 보려고 만든다. 어느 변형도 BP 워크플로의 구성이 아니다. 변형에서 나온 출력은 임무에 대한 사실이 아니다.

| 변형 | 바꾼 것 |
|---|---|
| V0 | 없음 |
| V1 | CF 테이블에서 채널 0 의 세마포어 이름을 비운다(40 행). 채널 1 은 `BP1_tsem` 그대로다 |
| V2 | 두 채널의 이름을 다 비운다(40 행, 54 행) |
| V3 | 채널 0 의 이름을 통제 문자열 `RESDEP_CTRL_NOPROV` 로 바꾼다. 이 문자열은 임무의 이름이 아니다. 어느 모듈도 만들지 않는 이름을 뜻하는 표지다 |
| V4a | 시작 스크립트에서 BP 의 항목을 뺀다. 모듈 `bp` 는 모듈 집합에 남는다 |
| V4b | 모듈 `bp` 를 모듈 집합에서 뺀다. 시작 스크립트는 그대로다 |

- V4a 와 V4b 는 다른 것을 본다. V4a 에서는 만드는 코드가 분석되지만 그것을 실행하는 행위자가 없다. V4b 에서는 만드는 코드가 아예 없다.
- 변경은 `variants.yaml` 의 자료다. 바뀐 제3자 소스의 사본은 저장소에 두지 않는다. 스크립트가 작업 디렉터리에서 만든다.
- 스크립트가 확인하는 것:
  - 고정한 소스의 sha256 과 바꿀 행의 글이 서술과 같은지.
  - 고정한 소스를 변형과 같은 경로로 컴파일하면 기본 모듈과 IR 이 같은지(파일 이름만 다르다).
  - 통제 문자열이 기본 대상의 어느 모듈의 문자열 상수에도 없는지. 실행 중에 만들어지는 이름은 이 확인이 보지 못한다.
  - 바뀐 bitcode 안에 이 기계의 경로가 없는지.
- 바뀐 테이블의 bitcode 안에서 소스의 이름은 `variant/<변형>/mission_defs/tx/tables/cf_def_config.c` 다. 사실에 나오는 위치가 통제에서 온 것임을 알 수 있다.

## 한계

- `tinycbor` 는 분석하지 않는다. BP 와 CF 의 세마포어 호출은 이 라이브러리를 거치지 않는다.
- `core-tx` 의 bitcode 는 빌드할 때마다 달라진다.
- 번들 커밋 둘 가운데 실제 워크플로가 쓴 것은 알 수 없다. 둘 다 만들 수 있게 해 두었다.
- gcc 는 워크플로의 것보다 새 버전이다. OSAL 에서 경고 하나가 오류로 바뀌지 않도록 `CFLAGS=-Wno-error=restrict` 를 준다. bitcode 는 clang 으로 다시 컴파일하므로 이 옵션의 영향을 받지 않는다.
- 변형은 테이블 한 장, 시작 스크립트, 모듈 집합만 바꾼다. BP 쪽의 이름(`bp_semcfg.c:43-49`)을 바꾸는 변형은 없다.
- 모델은 v7.0.1 의 것이다. 이 빌드에 맞는 범위는 `model_applicability.md` 에 적었다. 대조하지 않은 모델 항목(SB 등)에 기댄 수는 기록에서 "대조 안 함"으로 표시한다.
- 코어 서비스는 `analysis_params.core_object_table` 을 주어야 찾아진다. 주지 않으면 0 개다.
