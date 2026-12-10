# 논문 용어 조사의 원자료 (2026-12-10)

`docs/terminology.md` 의 근거다. PI 요청: "적절한 용어를 선행 연구들 기반으로 전수조사해서, 표준적인 용어로 표현해".

## 무엇을 했나

- 도구의 내부 이름을 모두 모았다(출력 필드와 값, 모델의 필드, 연구 문서의 작업 말). 개발 빌드 출력에서 값마다 수를 셌다.
- 네 갈래로 나누어 조사 에이전트 넷이 선행 문헌을 찾았다. 갈래마다 개념별로 후보 용어, 문헌, 정의, 맞는 정도, 확인 상태를 적고 권하는 용어와 한 문장 정의를 냈다.

| 파일 | 갈래 | 다룬 개념 |
|---|---|---|
| `survey_ordering.md` | 순서와 동시성 | A 두 연산의 순서 판정, B task 생성으로 서는 순서, C 시간 제한 대기 |
| `survey_dependency.md` | 의존의 종류와 아키텍처 복원 | A 호출 없는 의존, B 강도와 순서, C 양 끝의 이름, D 의존 없는 같은 자원 접근, E 제공자 없는 요구, F 아키텍처 복원, G 호출자 귀속, H "implicit" |
| `survey_specification.md` | 명세와 프로그램 분석 | A API 모델, B 허용 연산, C must 와 may, D 정의–사용, E 식별자 해소, F 핸들과 바인딩, G 경로의 조건, H 프레임워크가 하는 동작, I 피호출 함수의 효과를 호출자에 귀속 |
| `survey_configuration_evaluation.md` | 구성과 평가 방법 | A 구성 판정의 다섯 값, B 구성 자료의 이름, C 구성 변형 실험, D 소스를 읽어 분류, E 표본과 구간 추정 |

## 확인 상태의 뜻

- 각 파일의 VERIFIED 는 그 에이전트가 원문을 열어 해당 문장을 읽었다는 기록이다. UNVERIFIED 는 원문을 열지 못한 것이다.
- lead 가 원문을 다시 열어 확인한 것(`docs/terminology.md` 8 절의 L):
  - Abate et al. 2009 Def. 2.1, Ex. 2.2
  - Lu et al. 2008 의 order violation 정의
  - Herlihy & Wing 1990 2.2 절
  - Meyer 1992 의 tolerant / demanding
  - Runeson & Höst 2009 의 case study 정의와 타당도 네 갈래
  - Laadan et al. 2011 초록과 2 절
  - Liu et al. 2021 의 origin 정의
  - cFE 와 OSAL 문서(번들의 `docs/src`, 자원 ID 헤더)
- 위 확인에서 에이전트의 기록과 어긋난 것은 없었다.

## 한계

- 체계적 문헌고찰이 아니다. 웹 검색과 원문 열기로 찾았다.
- 학술 검색 도구(Scholar Gateway)는 모든 호출에서 접근이 거부되었다.
- 웹 검색 할당량이 조사 도중에 다 떨어졌다. 그 뒤로는 이미 찾은 주소만 열었다.
- ACM Digital Library 와 몇몇 출판사는 자동 접근을 막았다. 저자 사본이나 기관 사본으로 읽었다.
- 네 에이전트는 사용량 한도로 일을 마치기 전에 멈췄다. 파일은 멈추기 전에 쓴 것이다.
  - `survey_ordering.md` 는 A–C 만 있다. race 의 종류와 연산의 이름은 lead 가 따로 확인했다(Lu et al. 2008, Laadan et al. 2011, Herlihy & Wing 1990, Liu et al. 2021).
  - `survey_configuration_evaluation.md` 는 A–E 만 있다. 타당도 위협의 말은 lead 가 Runeson & Höst 2009 로 확인했다.
- 파일 안의 인용은 25 낱말 이하다. 정식 인용 전에 원문과 대조한다(`CHARTER.md` 6 절).
- 파일에 적힌 링크 일부는 강의 페이지나 논문 모음 사이트의 사본이다. 논문에는 DOI 로 인용하고 정식 사본으로 확인한다(`docs/terminology.md` 10.3 절).
