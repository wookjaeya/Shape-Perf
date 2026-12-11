# C1 구성 대조, 최신 도구로 다시 실행 (2026-12-10)

RQ3 의 자료다. 같은 코드에서 임무 구성만 바꾸었을 때, 채널마다 자원 의존성이 어떻게, 왜 달라지는지 분석기가 설명하는지 본다(PI, 2026-12-10). 수정 전·후 비교는 보조 결과다. 그 비교에서 바뀌는 것은 CF 의 조회 재시도 코드이고, 구성값의 효과는 아니다.

`tool/scripts/run_c1.py --records` 가 쓴 요약이다. 전체 출력은 저장소 밖에 있다.

이 기록의 이름(`required_candidate`, `no_provider` 등)은 도구의 출력 그대로다. 논문 표기는 `docs/terminology.md` 를 따르고, 논문용 표는 `docs/paper_notes.md` 6절 3항에 있다.

## 무엇을 다시 했나

- 범위: 수정 전·후 2 빌드 × 6 구성(V0, V1, V2, V3, V4a, V4b) = 12 조합.
  - 빌드: `c1-bpxfer-pre-1df262a-tx`, `c1-bpxfer-post-1df262a-tx`.
  - 구성: 변형 정의는 `targets/c1-bpxfer-pre-1df262a-tx/variants.yaml` 그대로다. V0 만 기본 빌드이고 나머지는 실험 통제다.
- 분석 입력을 다시 만들었다. 2026-12-03 의 변형 facts 는 2단계 전 추출기의 것이었다. 최신 추출기로 기본 빌드의 facts 를 다시 뽑고, 변형마다 facts 를 다시 만들었다(`make_variants.py --facts`).
  - 변형의 bitcode·시작 스크립트·소스 해시 목록은 두 빌드 모두 `targets/<빌드>/variants.sha256` 과 같다.
  - V0 의 facts 31 파일은 기본 빌드를 새로 돌린 facts 와 바이트 단위로 같다.
- 현재 도구(Pass 4·5)로 다시 돌렸다. 매개변수는 대상 설명의 `analysis_params` 그대로다(`params.json`).

```sh
tool/scripts/make_variants.py --target-yaml targets/<빌드>/target.yaml --base $RESDEP_WORK/targets/<빌드> \
    --out <variants>/<빌드> --root app_path=... --root build=... --root mission_defs=... \
    --facts <최신 기본 facts> --extract <resdep-extract> --apis <그 apis.json> \
    --sha256-list <list> --check targets/<빌드>/variants.sha256
RESDEP_WORK=<variants 를 둔 작업 디렉터리> tool/scripts/run_c1.py --out <out> --records records/c1-variants-20261210
```

## RQ3 의 주 결과: 같은 빌드(수정 전)에서 구성만 바꾼 채널별 결과

`variants.tsv`. CF 의 조회는 `cf_cfdp.c:993`, 그 조건은 `:991`(`sem_name[0] != 0`, 이름의 첫 바이트), BP 의 생성은 `bp_flow.c:132` 다. 행은 CF 테이블의 채널이다.

| 구성 | 채널 | 바꾼 것 | 조회 조건 | 해석된 이름 | 제공자 / 연결되지 않은 까닭 | 생성→조회 관계 |
|---|---|---|---|---|---|---|
| V0 | 0 | (기본) | 성립 | `BP0_tsem` | BP `bp_flow.c:132` | 있음, required_candidate |
| V0 | 1 | (기본) | 성립 | `BP1_tsem` | BP | 있음, required_candidate |
| **V1** | **0** | 채널 0 의 이름을 비움 | **불성립(그 행의 조건, off)** | (빈 이름) | **조회 사건이 생기지 않음**(키 없는 행 기록 `focus_rows_without_key.tsv`) | 없음 |
| V1 | 1 | | 성립 | `BP1_tsem` | BP | 있음, required_candidate |
| V2 | 0, 1 | 두 채널의 이름을 비움 | 불성립(`:991` fails) | (빈 이름) | 조회 사건이 생기지 않음 | 없음 |
| **V3** | **0** | 채널 0 을 아무도 만들지 않는 이름으로 | **성립** | `RESDEP_CTRL_NOPROV` | **`no_provider`(그 이름을 만드는 동작이 빌드에 없음)** | 없음 |
| V3 | 1 | | 성립 | `BP1_tsem` | BP | 있음, required_candidate |
| V4a | 0, 1 | BP 를 시작 스크립트에서 뺌(모듈은 남김) | 성립 | `BP0_tsem`, `BP1_tsem` | `providers_without_actor`(생성 코드는 있으나 띄우는 주체가 없음) | 없음 |
| V4b | 0, 1 | BP 모듈을 빌드에서 뺌 | 성립 | `BP0_tsem`, `BP1_tsem` | `no_provider` | 없음 |

- 핵심 대조는 V1 과 V3 의 채널 0 이다. 두 경우 모두 채널 0 의 BP→CF 연결이 사라진다. 그러나 분석기가 내는 까닭은 다르다.
  - V1: 구성값 때문에 조회 조건이 거짓이다. 조회가 일어나지 않으므로 사용 쪽이 없다.
  - V3: 조회 조건은 참이고 이름도 해석된다. 그 이름의 세마포어를 만드는 제공자가 없다.
- V4a 와 V4b 는 제공 쪽을 없애는 두 방법이다. 띄우지 않는 것(코드는 있으나 행위자 없음)과 빌드에서 빼는 것(코드 없음)을 다른 까닭으로 낸다.
- V3 의 채널 1: 도구는 `on` 과 생성→조회 관계를 낸다. 그러나 수정 전 코드는 채널 0 의 조회가 실패하면 채널 루프를 나가므로(`cf_cfdp.c:995-1000`) 채널 1 의 조회는 실행되지 않는다. 도구는 앞 행의 실패 뒤에 그 호출에 닿는가를 보지 않는다. 논문에서 이 행을 쓸 때 함께 적는다.

## 보조 결과: 수정 전·후

수정 뒤 빌드(CF `833fdbb`, 조회 재시도 추가)의 표는 등급과 실패 처리만 다르다.

| | 수정 전 | 수정 뒤 |
|---|---|---|
| 생성→조회 관계의 등급 | required_candidate | resource_dependency |
| 사용 쪽의 실패 처리 | `returns_error`(채널 루프를 나가고 엔진 초기화가 실패) | `retries` |
| 필수가 아닌 까닭 | 없음 | `consumer_retries`, `consumer_tests_unmet_code` |
| 조회 조건, 이름, 제공자, 연결되지 않은 까닭 | 같음 | 같음 |

- 같은 이름과 제공자가 연결되는 구성에서, CF 가 첫 실패 뒤 다시 조회할 수 있게 되면 의존성은 남고 등급만 "필수 후보"에서 "의존"으로 내려간다.
- `crossbuild.tsv`, `crossbuild_focus.tsv` 가 두 빌드를 지점과 키로 맞춘 비교다.

## 2026-12-03 기록과의 비교

`records/c1-run-20261203/variants.tsv` 와 견주었다(사건 id 와 호출 경로 칸은 빼고). 24 행의 채널별 결과는 모든 칸이 같다.

전체 수는 그 사이에 더한 규칙만큼 늘었다(V0 의 관계 504 행 등, `counts.json`). 1·2단계는 기동 순서, API 안의 송신, 단계 5 의 전제다. 채널별 결론은 바뀌지 않았다.

## 파일

`variants.tsv`(채널별 표), `focus_*.tsv`(BP–CF 세마포어의 사건·관계·같은 행위자·제공 없는 행·키 없는 행), `crossbuild*.tsv`(수정 전·후), `counts.json`, `params.json`, `sha256.tsv`, `times.tsv`.
