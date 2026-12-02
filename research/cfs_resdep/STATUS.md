# 진행 현황

마지막 고침: 2026-12-02

## 한 것

| 단계 | 상태 | 근거 |
|---|---|---|
| 공간과 연구 정의 | 됨 | `CHARTER.md`, `docs/design.md` |
| 개발 대상 구성 고정 | 됨 | `targets/cfs-v7.0.1-native_std-cpu1/target.yaml` |
| 모듈별 bitcode | 됨 | 번역 단위 303 개를 clang 18 로 다시 컴파일, 실패 0. 모듈 77 개(앱 17, 코어 9, 라이브러리 1, OSAL 4, PSP 10, 생성 소스 3, 테이블 이미지 33). 해시는 `targets/.../modules.sha256` |
| 다시 만들기 확인 | 됨 | `fetch_target.sh` 로 새로 받아 빌드한 트리에서 만든 bitcode 가 77 모듈 중 76 개에서 바이트까지 같다. 다른 하나(`core-cpu1`)는 빌드 날짜와 빌드 사용자가 든 생성 소스다 |
| 용어 | 됨 | 찾는 관계의 이름은 Resource Dependency(Implicit Resource Dependency). `CHARTER.md` 0.1 절 |

## 하는 중

| 단계 | 내용 |
|---|---|
| 사례 적용 가능성 | 손으로 적용한 결과를 `docs/case_applicability.md` 에 적었다(21 행 중 의존성을 낼 수 있는 것 13, 결함까지 닿는 것 7, 보고서의 모델만으로 되는 것 1). 독립된 반박 검토를 거치는 중이다 |
| 01 API 의미 모델 | 테이블, Software Bus, 이름 객체, ES 등록표부터 |
| 02–04 도구 | 추출기, 식별 해소와 추론, 기준선, fixture 시험 |

## 다음

- 05 개발 대상 구성에서 첫 측정: 자원 유형별 사건과 관계의 수, 풀지 못한 키의 비율과 까닭, 기준선과의 차이.

## PI 확인이 필요한 것

1. 정답을 만들 판독자와 독립 평가 구성(`eval/README.md`).

정리된 것: 같은 앱 안의 task 사이 관계는 고전적인 경쟁 조건이라 대상에서 뺀다(`CHARTER.md` 7 절 2).
