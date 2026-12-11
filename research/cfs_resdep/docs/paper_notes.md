# 1차 논문 구조에 반영할 것

1차 논문 "Compiler-Based Analysis of Implicit Resource Dependencies between Applications and Core Services in NASA's core Flight System" 의 구성에 넣을 결정과 자료를 모은다. 구성안 자체는 PI 가 쓴다. 이 문서는 그 구성안의 절에 무엇을 어떤 수와 근거로 넣는지를 적는다. 날짜는 결정한 날이다.

용어는 `docs/terminology.md` 를 따른다(2026-12-10). 괄호 안 `코드` 는 도구의 내부 이름이다. 논문 본문에는 쓰지 않는다.

## 3절 정의

### 용어 (2026-12-10)

- 정의 문장은 `docs/terminology.md` 2 절에 있다. 이 차례로 정의한다.
  1. 연산을 실행 task 의 주인인 앱 또는 코어 서비스에 귀속하는 규칙(attribution to the calling context)
  2. 자원 종류, 자원 인스턴스, 식별자
  3. 자원 상태와 API 모델(상태 전제, 상태 결과)
  4. resource dependency: provider, consumer, "implicit" 의 뜻
  5. 기동 선행(start-up precedence, ≺)과 순서 비보장(unordered)
  6. 구성 *c* 와 feasible / infeasible under *c*
  7. 필요한 의존(necessary)과 순서에 민감한 의존(order-sensitive)
- 제목의 "resource dependency" 는 선행 문헌에 정의가 없는 복합어이고, "implicit" 는 문헌마다 뜻이 다르다. 그래서 정의 절의 첫 문장으로 정의한다(`docs/terminology.md` 7 절).

### 의존과 race 를 구분한다 (2026-12-10)

- 자원 의존은 순서 위반(order violation, Lu et al. 2008)의 필요조건에 가깝지만 충분조건이 아니다. 이 논문이 식별하는 것은 의존이다.
- 의존에 붙는 세 판정(기동 순서, 구성상 실행 가능성, 필요성과 순서 민감도)이 모두 맞을 때만 순서 위반 후보(candidate order violation)다. 네 조건의 자세한 내용은 `docs/limitations.md` 7 절이다.
  1. 자원 의존이다.
  2. 순서 비보장이다(unordered). 어느 쪽의 선행도 서지 않는다(`may_run_before`).
  3. 두 연산이 그 구성에서 실행 가능하다(feasible under *c*).
  4. 필요하고 순서에 민감하다(necessary and order-sensitive). 대체가 없고, 상태가 없을 때 부르면 소비자의 실패로 이어진다(`required_candidate`).
- 정의 절에서 이 관계를 한 문단으로 밝힌다. 그래야 결과의 "자원 의존 1,046"이 "race 1,046 개"로 읽히지 않는다.

## 6절 결과

순서대로 둔다.

1. **발견한 자원 의존의 종류**
   - 자원 종류별 발견(finding) 수와 기준선의 적용 범위: `records/reading-20261210/types.tsv`.
   - 대표 사례: 같은 기록의 "SB 밖의 의존" 표.
2. **기준선 대비**
   - 비교 단위는 앱·서비스 쌍이다. API 안의 송신은 서비스 모듈에 귀속한다(attribution to the service module, PI 결정).
   - 소프트웨어 버스 그래프 전체와 견준 결과: 도구만 찾은 쌍 4(모두 확인), 기준선만 찾은 쌍 8(도구 누락 5, 기준선 오류 3).
   - 호출 문맥에 귀속하면(attribution to the calling context) MID 2062 관계 27 쌍(앱 25, 코어 서비스 2)이 드러난다. 따로 보고한다.
     - 표현: "기준선은 TO_LAB 의 구독 호출이 SB 내부의 MID 2062 송신을 일으킨다는 관계를 표현하지 못한다".
     - 이 송신은 부수 효과 송신(side-effect transmission)이다.
   - 근거: `records/reading-20261210/README.md`.
3. **C1 구성 변형(RQ3)**
   - 설계: 기준 구성 V0 과 변형 V1–V4b. 변형마다 한 요인만 바꾸었다(one factor at a time).
   - 주 결과는 같은 빌드(수정 전)에서 구성만 바꾼 채널별 표다.

     | 구성 | 채널 | 바꾼 요인 | 조회 연산(소비자) | 해소된 식별자 | 결과 |
     |---|---|---|---|---|---|
     | V0 | 0, 1 | (기준) | feasible | `BP0_tsem`, `BP1_tsem` | 필요·순서 민감, 기동 선행 없음 |
     | V1 | 0 | 채널 0 의 이름을 비움 | infeasible(그 행) | (빈 이름) | 소비자 연산이 없음 |
     | V1 | 1 | | feasible | `BP1_tsem` | 필요·순서 민감, 기동 선행 없음 |
     | V2 | 0, 1 | 두 채널의 이름을 비움 | infeasible | (빈 이름) | 소비자 연산이 없음 |
     | V3 | 0 | 채널 0 을 아무도 만들지 않는 이름으로 | feasible | `RESDEP_CTRL_NOPROV` | 충족되지 않는 요구: 빌드에 제공자 없음 |
     | V3 | 1 | | feasible | `BP1_tsem` | 필요·순서 민감, 기동 선행 없음 |
     | V4a | 0, 1 | 제공 앱(BP)을 시작 스크립트에서 뺌 | feasible | `BP0_tsem`, `BP1_tsem` | 충족되지 않는 요구: 제공 연산이 귀속되지 않은 코드에만 있음 |
     | V4b | 0, 1 | 제공 모듈(bp)을 빌드에서 뺌 | feasible | `BP0_tsem`, `BP1_tsem` | 충족되지 않는 요구: 빌드에 제공자 없음 |

     "필요·순서 민감, 기동 선행 없음"은 도구의 `required_candidate` 다.
   - 핵심 대조는 V1 과 V3 의 채널 0 이다. 둘 다 연결이 사라지지만 분석이 내는 까닭이 다르다. V1 은 소비자 연산이 그 구성에서 실행 불가능하고, V3 은 요구를 충족하는 제공자가 없다.
   - 보조 결과: 수정 전·후 빌드(pre-fix, post-fix). 같은 의존이 필요하고 순서에 민감한 것에서 필요하지만 순서에 둔감한 것(order-tolerant)으로 바뀐다. CF 가 조회를 재시도하게 되었기 때문이다.
   - 함께 적을 것: V3 채널 1 은 분석이 의존으로 낸다. 그러나 수정 전 코드에서는 채널 0 실패 뒤에 실행되지 않는다. 분석은 앞 행의 실패 뒤에 그 호출에 닿는가를 보지 않는다.
   - 근거: `records/c1-variants-20261210/README.md`.
4. **분석 결과의 정확도와 한계 사례**
   - 층화 무작위 표본(stratified random sample) 99 발견을 소스를 읽어 수동 분류했다(manual classification by source inspection).
     - 확인 89, 반박 10, 미정 0. 층 가중 정밀도 추정은 0.946 이다.
     - 반박 10 의 원인은 넷이다.
   - ES 앱 기록(application record) 층의 낮은 정밀도(1/6)를 밝힌다.
5. **자원 의존에서 순서 위반 후보로**: 네 조건으로 거른 결과를 한 표로 보인다.

   | 대상 | 자원 의존 | 네 조건을 모두 만족(순서 위반 후보) |
   |---|---|---|
   | 개발 빌드 | 1,046 | 0 |
   | C1 수정 전(V0) | 282 | 2(`BP0_tsem`, `BP1_tsem`, 보고된 race CF#184) |
   | C1 수정 뒤(V0) | 282 | 0 |

   - 개발 빌드의 내역:
     - 기동 선행(*p* ≺ *q*) 597.
     - 역선행(*q* ≺ *p*) 26.
     - 기동 구간으로는 순서 비보장 423.
       - 그 구성에서 infeasible 5.
       - 갈래는 겹친다. 아래는 위에서 아래로 먼저 맞는 갈래에 센 값이다(합 423).
       - task 생성 규칙으로 선행이 선다: 모두 15(제공 연산이 소비자의 주 task 를 만든다). 그중 7 은 아래 갈래에도 들어 그쪽에 세었고, 여기에는 8 만 센다.
       - 필요하지 않거나 순서에 둔감한 것 410: 허용 연산, 대체 제공자, 처음 자원 상태(필요하지 않음), 재호출, 재시도, 결과 처리(순서에 둔감).
   - 수를 다시 내는 법과 C1 의 내역: `records/filter-20261211/README.md`(`eval/dependency_filter.py`).
   - 주장의 범위: 이 선별(filter)이 실제 사례 하나(C1)를 남기고 개발 빌드에서는 아무것도 남기지 않았다는 관찰까지다. 검출기로 평가한 것이 아니므로 정밀도·재현율을 붙이지 않는다.
6. **과거 릴리스에서의 적용 결과(마지막 소절)**
   - 대상: cFE 6.4.1, OSAL 4.1.1, 32 비트 pc-linux, CPU1.
   - C3, C5, E11 의 역할은 `records/old-version-20261210/README.md` 의 "논문에서의 쓰임"에 있다.
   - 자원 의존 180 은 규모를 말하는 한 문장으로만 쓴다.

## 7절 논의

- 의존과 race:
  - 결과 6절 5항의 선별은 2차 연구(검출)의 출발점이다.
  - 자원 의존으로 나타나지 않는 race 도 함께 적는다.
    - 한 서비스 안의 원자성 위반(atomicity violation)(C5).
    - 범위 밖인 같은 앱 안의 task 사이 race.
- 귀속되지 않은 연산(unattributed operation)의 두 경우:
  - C5 는 호출 문맥(호출한 앱)을 잃었다.
  - E11 은 비동기 실행 문맥(신호 처리기)을 잃었다.
  - 다음 분석에서 모듈 사이 호출 문맥과 비동기 실행 문맥을 보강할 까닭이다.
- 한계 절(threats to validity)은 `docs/limitations.md` 를 따른다.
  - 신호 처리기와 콜백
  - 모델에 넣지 않은 송신
  - 코어 API 안의 호출 문맥
  - 간접 호출과 테이블에 담긴 값
  - 평가
  - 과거 릴리스
  - 자원 의존과 순서 위반

## 쓰지 않는 수

- 기존 기준선 비교의 39 모듈 쌍: 비교기의 방향·등급·기준선 파일 결함을 고치기 전의 값이다.
- 6.4.1 의 "새로 확인한 의존성 180 개": 하나씩 판독하지 않았다.
- 개발 빌드의 자원 의존 1,046 을 race 의 수로: 6절 5항의 선별을 거치지 않은 수다.
