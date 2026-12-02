# 진행 현황

마지막 고침: 2026-12-02

## 한 것

| 단계 | 상태 | 근거 |
|---|---|---|
| 공간과 연구 정의 | 됨 | `CHARTER.md`, `docs/design.md` |
| 용어 | 됨 | 찾는 관계의 이름은 Resource Dependency(Implicit Resource Dependency). `CHARTER.md` 0.1 절 |
| 개발 대상 구성 고정 | 됨 | `targets/cfs-v7.0.1-native_std-cpu1/target.yaml` |
| 모듈별 bitcode | 됨 | 번역 단위 303 개를 clang 18 로 다시 컴파일, 실패 0. 모듈 77 개. 새로 받아 빌드한 트리에서도 76 개가 바이트까지 같다(다른 하나는 빌드 날짜가 든 생성 소스) |
| 사례 적용 가능성 | 됨 | `docs/case_applicability.md`. 21 행 중 의존성을 낼 수 있는 것 11, 결함까지 닿는 것 6, 보고서의 범위만으로 되는 것 1 |
| 01 API 의미 모델 v0 | 됨 | `model/cfs-v7.0.1/`: 테이블, SB, OSAL 이름 객체, ES. API 83, 자원 유형 16, 근거 줄 약 1050. 근거 줄 안에 이름 붙인 코드가 실제로 있는지 기계로 검사한다 |
| 02–04 도구 v0 | 됨 | 추출기(C++, LLVM 18), 식별 해소와 추론(Python), 기준선 셋. 시험 107 개(추출기 16, resdep 68, 기준선 23) 통과 |
| 05 개발 대상 첫 측정 | 됨 | `records/dev-run-20261202/`. 17 초 |

## 첫 측정 (개발 대조)

- 사건 1692, 풀지 못한 키 188(11%).
- 관계 1727: association 781, resource_dependency 820, required_candidate 0, unknown 126.
- resource_dependency 820 가운데 591 은 서비스 하나의 상태(SB, TBL 의 앱 ID 와 EVS 등록)에 대한 것이고, 이름·메시지 ID 로 이어지는 자원의 것은 229 다.
- 앱-앱 SB 관계 466 개는 Call Graph 에 하나도 보이지 않는다. 테이블 값을 읽는 SB 그래프 기준선은 도구의 모듈 쌍 61 개 가운데 48 개를 같이 찾는다.
- 손 확인: SCH_LAB 일정 23/23, HK 요청 사슬 5/5, TO_LAB 구독 37 개 중 34. 보고서의 대표 사례인 CS 의 테이블 공유는 아직 못 푼다.

## 다음

1. 구성 값으로 조건을 평가한다(테이블의 DISABLED 행, 빈 이름, NOACT). 사례 적용 가능성에서 가장 크게 드러난 빈 곳이다.
2. CS 의 테이블 공유를 푼다: 실행 중 문자열 복사(`CFE_SB_MessageStringGet`)를 모델에, 바이트 산술 행 포인터와 간접 호출을 추출기에.
3. PSP 와 플랫폼이 만드는 자원의 행위자(design.md 4.1 규칙 2). API 문자열 기준선만 찾은 time base 관계가 여기서 나온다.
4. 서비스 하나의 상태에 대한 관계를 꼴로 묶어 센다.
5. C1 빌드와 cFE 6.4.x 에서 bitcode 를 만들어 C1, C3, C5 를 돌린다.

## PI 확인이 필요한 것

1. 정답을 만들 판독자와 독립 평가 구성(`eval/README.md`).

정리된 것: 같은 앱 안의 task 사이 관계는 고전적인 경쟁 조건이라 대상에서 뺀다(`CHARTER.md` 7 절 2).
