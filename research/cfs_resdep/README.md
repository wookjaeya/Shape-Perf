# cFS 자원 의존성 분석 (1차 연구)

NASA core Flight System(cFS)에서 애플리케이션들이 공통 서비스와 자원을 거쳐 맺는 의존성을, 컴파일러 분석(Clang/LLVM IR)과 공통 API 의미 모델로 식별하는 연구의 작업 공간이다. 2026-12-02 에 PI 가 1차 연구로 정했다.

- 연구의 정의: [`CHARTER.md`](CHARTER.md)
- 지금 어디까지 왔는가: [`STATUS.md`](STATUS.md)
- 설계와 파일 형식: [`docs/design.md`](docs/design.md)

## 구성

| 위치 | 내용 |
|---|---|
| `CHARTER.md` | 연구 질문, 모델, 평가, 단계, 운영 규칙 |
| `STATUS.md` | 진행 현황과 PI 확인이 필요한 것 |
| `docs/` | 설계, 사례 적용 가능성, 노출 기록 |
| `model/` | 공통 API 의미 모델(대상 cFE/OSAL 버전별) |
| `tool/scripts/` | 대상 구성을 받아 빌드하고 모듈별 bitcode 를 만드는 스크립트 |
| `tool/extract/` | LLVM 추출기(Pass 1–3) |
| `tool/resdep/` | 식별 해소와 의존성 추론(Pass 4–5), 보고 |
| `tool/baselines/` | 비교 기준선(Call Graph, API 문자열 검색, SB 그래프) |
| `tool/tests/` | fixture 시험 |
| `targets/` | 분석 대상 구성의 고정값(커밋, 빌드 절차, Startup Script, 모듈 해시) |
| `eval/` | 평가 절차와 정답 자료 |
| `records/` | 실행 기록(작은 글 파일과 해시) |

## 다시 만들기

저장소 밖의 작업 디렉터리(`$W`)에 만든다. 저장소에는 bitcode 나 빌드 산출물을 넣지 않는다.

```sh
# 1. 대상 구성을 받아 빌드한다 (cFS 번들 v7.0.1, README 의 native_std 절차)
tool/scripts/fetch_target.sh $W/src

# 2. 모듈별 bitcode 를 만든다
tool/scripts/build_bitcode.py \
    --cfs-dir   $W/src/cFS \
    --build-dir $W/src/cFS/build-native_std/native/default_cpu1 \
    --out       $W/targets/cfs-v7.0.1-native_std-cpu1
```

필요한 도구: `git`, `make`, `cmake`, `gcc`(번들 빌드), `clang-18`, `llvm-link-18`, `python3`.

## 이 공간 밖의 것

- `research/cfs_procrace/`: 순서 위반 판정을 다룬 이전 작업. 이 연구에서는 고치지 않고, 사례 기록과 측정 환경을 읽기 전용 자료로 쓴다.
