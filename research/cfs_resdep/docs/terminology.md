# 논문 용어

도구의 내부 이름을 논문에서 쓸 학술 용어로 옮긴다. 요청(PI, 2026-12-10): "적절한 용어를 선행 연구들 기반으로 전수조사해서, 표준적인 용어로 표현해. 구현 자체를 바꿀 필욘 없지만, 논문을 쓸 때 이런 용어는 다 학술적이고 포멀한 용어로 치환해놔".

- 도구의 코드, 출력 파일, 기록(`records/`)의 이름은 그대로 둔다.
- 논문과 논문용 문서는 이 문서의 용어를 쓴다. 논문용 문서는 `docs/paper_notes.md`, `docs/limitations.md`, 기록 안의 "논문에서의 쓰임" 절이다. 내부 이름은 추적에 필요한 곳에만 괄호 안에 `코드` 로 둔다.
- 근거 문헌과 확인 상태는 8 절, 조사의 범위와 원자료는 9 절이다.

## 1. 원칙

1. 내부 이름(`may_run_before`, `required_candidate` 등)은 논문 본문에 쓰지 않는다. 재현 부록에서만 쓴다.
2. 빌려 온 용어는 논문 3 절(정의)에서 한 번 정의한다. 원래 뜻과 다른 점(정적 분석의 판정이고, 적어 둔 가정 아래의 결론이라는 것)을 함께 적는다.
3. PI 가 정한 말은 그대로 두고 한정어만 더한다.
   - 제목의 "Implicit Resource Dependencies": 그대로 둔다. 정의 절에서 "resource dependency" 와 "implicit" 를 정의한다(2.4 절).
   - 구성 판정의 다섯 값(feasible 등, `CHARTER.md` 0.1 절): 그대로 둔다. 다만 늘 "under configuration *c*" 를 붙인다(2.6 절).
4. 쓰지 않는 말은 6 절이다.

## 2. 정의 (논문 3 절 후보)

정의는 논문에 옮길 영어 문장이다. 괄호 안은 이 공간에서 쓰던 이름이다.

### 2.1 앱과 코어 서비스, 실행 문맥, 귀속

| 용어 | 정의 | 내부 이름 | 근거 |
|---|---|---|---|
| application, core service (앱, 코어 서비스) | The owners of tasks to which operations are attributed: a cFE application started by the startup script, or a cFE core service (ES, EVS, SB, TBL, TIME), which cFE itself calls a core application. Platform start-up code (PSP) is treated as one further owner. We write "application" for both where the distinction does not matter. | 행위자, `actor`, `actor_kind`(`app`, `core`, `platform`) | cFE glossary: Application, Core Application(Service) |
| execution context (실행 문맥) | A task (main task or child task) or a callback, identified by its entry function. | 실행 문맥, `tasks`(`APP:main`, `APP:child:<함수>`, `APP:callback:<함수>`, `CFE_X:main`, `CFE_ES:startup`) | cFE glossary: Task, Main Task, Child Task. 비슷한 개념: Liu et al. 2021 의 origin(진입점이 같은 코드 경로의 집합) |
| attribution to the calling context (호출 문맥 귀속) | An operation is attributed to the application or core service that owns the execution context executing it, not to the module that contains its code. An application's call to a core-service API is therefore an operation of the application. | "같은 행위자의 기준"(CHARTER 7.2) | Horwitz, Reps, Binkley 1990(calling context); Banga, Druschel, Mogul 1999(일을 시킨 프로세스에 자원을 귀속); cFE Application Developer's Guide("within the context of the Application") |
| intra-application pair (같은 앱·서비스 안의 쌍) | A pair of operations attributed to the same application or core service. Out of scope; counted only. | `same_actor.jsonl` | CHARTER 7.2 |
| unattributed operation (귀속되지 않은 연산) | An operation that no execution context of a started application or core service reaches under the analysis rules. | `actor: null`, `context_reason` | 이 연구의 정의 |

### 2.2 자원, 식별자, 핸들

| 용어 | 정의 | 내부 이름 | 근거 |
|---|---|---|---|
| resource kind (자원 종류) | A class of resources specified in the API model, such as message route, table or counting semaphore (3.9 절). | 자원 유형, `resource.type` | Ouadjaout & Miné 2020(resource class, resource instance) |
| resource instance (자원 인스턴스) | One resource of a kind, designated by an identifier. | 자원 | 같음 |
| identifier (식별자) | The name or message ID that designates a resource instance, qualified by its naming context where the API qualifies it (a table name by the owning application). | 키, `resource.key`, 모델의 `normalize`(`{app}.{name}`) | ISO/IEC/IEEE 24765:2017 3.1861(identifier: "unambiguous name, in a given naming context"); Saltzer 1978(naming context, binding) |
| handle (핸들) | A value returned by a creating or look-up operation that designates one resource instance; cFE calls it a resource ID and OSAL an object ID. | `via: handle` | POSIX.1 XSH 2.5.1(handle); cFE `cfe_core_resourceid_basevalues.h`("CFE-managed resources") |
| binding (바인딩) | Associating an identifier with a resource instance or a message buffer. | 연산 `bind`, `via: location` | Saltzer 1978 |

### 2.3 연산, 자원 상태, API 모델

| 용어 | 정의 | 내부 이름 | 근거 |
|---|---|---|---|
| operation (자원 연산) | A static resource operation: an API call site, or a framework operation of the framework model, applied to one resource instance (one alternative of its identifier), together with its application, execution context, operation kind, execution condition and source location. Its run-time occurrences are operation executions. | 사건, `events.jsonl` 의 한 줄, CHARTER 3.1 의 e = (a, t, r, o, c, l) | Lamport 1986(operation execution); Herlihy & Wing 1990(operation 의 invocation 과 response) |
| operation kind (연산 종류) | One of create, register, query, use, update, remove, send, receive, bind, control, acquire (3.8 절). | `op` | API 모델 |
| resource state (자원 상태) | A state of a resource instance that determines which operations on it succeed. | 상태, `state`(3.10 절) | 관련 개념: Strom & Yemini 1986 의 typestate. 이 분석은 프로그램 지점마다 상태를 흐름으로 추적하지 않으므로 typestate 라고 부르지 않는다 |
| state precondition / postcondition (상태 전제 / 결과) | The resource states an operation requires, and those it establishes (possibly conditionally) or removes; together the operation's API contract. | `pre`, `post`, `post_if`, `removes` | Hoare 1969, Meyer 1992(precondition, postcondition, contract); ACSL(requires, ensures) |
| initial state (처음 상태) | The resource states that hold before any application establishes them, possibly from a given start-up step on. | `initial_state`, `holds_from` | Fink et al. 2008(타입 상태 오토마타의 init) |
| tolerant operation (허용 연산) | An operation whose contract does not require state *s*: called when *s* does not hold, it returns with a specified outcome. | `on_unmet_pre` 의 `tolerated: true`, `unmet_pre_tolerated` | Meyer 1992(tolerant 대 demanding); Meredith & Lakos 2011(wide contract) |
| API model (API 모델) | A hand-written specification of the state preconditions and postconditions of the cFE and OSAL APIs. | 공통 API 의미 모델, `model/` | Timperley et al. 2022(handwritten models); Ouadjaout & Miné 2020(library model) |
| framework model, framework operation (프레임워크 모델, 프레임워크 연산) | Operations that the framework performs itself (core start-up, startup-script entries, start-up steps, command handling by a service task), specified in the model instead of being read from call sites. | `non_api_ops`, `model:<동작>`, `startup:<줄>:<이름>`, `step:<키>` | Blackshear et al. 2015(framework modeling); Tkachuk et al. 2003(environment model); Johnson & Foote 1988(inversion of control) |

### 2.4 자원 의존, 의존 없는 공동 접근

정의(논문에 그대로 쓴다):

> Application *C* has a **resource dependency** on application *P* through resource instance *r* and state *s* if *P* ≠ *C*, an operation *p* of *P* has *s* in its state postcondition, and an operation *q* of *C* has *s* in its state precondition. (Applications include core services.) *P* is the **provider** and *C* the **consumer**.

- 이것은 변수의 정의–사용 쌍(definition–use pair)을 자원 상태로 옮긴 것이다. 정의–사용 쌍과 달리 그 사이에 상태를 없애는 연산이 없다는 조건(definition-clear path)은 두지 않는다. 상태를 없애는 연산은 의존에 함께 적고, 의존을 빼는 데 쓰지 않는다(`removals`, `state_can_be_removed`).
- **implicit** 의 정의: 연산은 호출 문맥에 귀속되므로, 앱이 코어 서비스 API 를 부르는 것은 앱의 연산이다. 앱은 서비스의 task 를 부르지 않는다. 그래서 자원 의존은 *P* 와 *C* 사이의 어떤 호출로도 드러나지 않고, 코어 서비스나 OSAL 이 가진 자원 인스턴스의 타입 상태로 이어진다. 이 뜻의 "implicit dependency" 는 Fu & Cai 2021 에 선례가 있다(참조나 호출로 드러나지 않는, 분리된 컴포넌트 사이의 의존). 같은 구조를 Yu & Rajlich 2001 은 hidden dependency(제3 컴포넌트의 자료 흐름으로 생기는, 독립해 보이는 두 컴포넌트의 관계)라고 부른다.
- 호출 없이도 의존이라고 부를 수 있다는 근거: Parnas 의 uses 관계("A program A may use B even though it never invokes it").
- "resource dependency" 라는 복합어 자체를 정의한 선행 문헌은 찾지 못했다. 다른 뜻으로 쓰는 곳이 있다(Terraform 의 자원 사이 의존, 교착 이론의 자원 그래프). 그래서 정의 절에서 위 문장으로 정의한다.

| 용어 | 정의 | 내부 이름 | 근거 |
|---|---|---|---|
| resource dependency (자원 의존) | 위 정의. | 등급 `resource_dependency` 와 `required_candidate`(합해 개발 빌드 1,046) | 위 문단 |
| provider / consumer (제공자 / 소비자) | 위 정의. | 제공 쪽 / 사용 쪽, `provider` / `consumer` | OASIS SOA-RM(service provider, service consumer); Avizienis et al. 2004(provider, user); Linux device links(supplier, consumer) |
| co-access without dependency (의존 없는 공동 접근) | Two applications co-access *r* without dependency if both access *r* but no operation of either establishes a state that an operation of the other requires. | 등급 `association`(개발 빌드 957) | 표준 용어 없음. 이 연구가 정의한다. 가까운 개념: Yourdon & Constantine 1978 의 common-environment coupling(모듈 설계 품질의 등급이라 쓰지 않음) |
| unresolved access (식별자를 풀지 못한 접근) | A consumer operation whose identifier is unresolved (⊤), so that its providers are undetermined; the providers of the same kind are counted as candidates. | 등급 `unknown`(개발 빌드 126), `why_unknown`, `candidate_providers` | 2.10 절 |

### 2.5 기동 순서

정의:

> The **start-up sequence** is the sequence of actions that ES performs one at a time during start-up: the rows of the core object table, the start-up steps and the startup-script entries, read from the build. Each operation is placed in a **start-up interval** of this sequence. Operation *p* **precedes** operation *q* in start-up, written *p* ≺ *q*, if in every execution in which both execute, every execution of *p* completes before any execution of *q* begins; the analysis establishes *p* ≺ *q* when the interval of *p* ends before that of *q* begins, or by the thread-start rule or initialization-phase precedence below. A pair is **unordered** if neither *p* ≺ *q* nor *q* ≺ *p* is established.

- "unordered" 는 순서를 증명하지 못했다는 말이다. 소비자가 실제로 먼저 돌 수 있다고 주장하지 않는다.
- 간격과 가정은 `docs/design.md` 3.13 절(가정 1–8)이다. 논문에서는 가정을 함께 적는다.
- 기준 관계: 연산 실행의 "완료가 시작보다 앞섬"은 Lamport 1986 의 precedes(→)와 Herlihy & Wing 1990 의 실시간 선행 관계다. "모든 실행에서"는 Netzer & Miller 1990 의 must-have-happened-before 다. 정적 분석에서 이 뜻으로 쓰는 말은 static happens-before 다(Hu & Neamtiu 2018, Liu et al. 2021).
- 논문에서 ≺ 를 "start-up precedence" 또는 "must-happen-before" 로 부른다. 맨 "happens-before" 는 쓰지 않는다(6 절).

| 용어 | 정의 | 내부 이름(개발 빌드의 의존 수) | 근거 |
|---|---|---|---|
| start-up precedence *p* ≺ *q* by intervals (기동 구간에 의한 선행) | 위 정의. | `always_after`(597) | Netzer & Miller 1990; Lamport 1986; Herlihy & Wing 1990; Hu & Neamtiu 2018 |
| reverse precedence *q* ≺ *p* (역선행) | The consumer's operation always completes before the provider's begins; the requirement is never met at that operation. | `always_before`(26) | 같음 |
| unordered by start-up intervals (기동 구간으로는 순서 비보장) | 위 정의. 이 가운데 15 는 task 생성 규칙으로 선행이 선다(그 규칙을 더하면 순서 비보장은 408 이다). | `may_run_before`(423) | Netzer & Miller 1992 Def. 4.1(실행 순서가 보장되지 않음); Hu & Neamtiu 2018("not ordered by happens-before") |
| undetermined order (순서 미정) | The start-up interval of one operation is unknown. | 순서 `unknown`(0) | Sagiv, Reps, Wilhelm 2002(3 값 논리의 unknown) |
| start-up interval (기동 구간) | The interval of positions in the start-up sequence within which the executions of an operation can occur. | `start_position`(`from`, `to`) | 이 연구의 정의 |
| thread-start rule (task 생성 규칙) | If *p* creates the main task of *C*, then *p* ≺ *q* for every operation *q* of *C*. | `provider_starts_consumer`(15) | JLS §17.4.4–17.4.5; Flanagan & Freund 2009(fork 규칙); Laadan et al. 2011(inherently happens-before) |
| initialization-phase precedence (초기화 단계 선행) | *p* is platform start-up code that completes before any task of the consumer exists. | `provider_runs_before_consumer`(6) | Tulsyan, Pai, D'Souza 2020; Miné 2012(초기화 단계 뒤에 task 가 돈다) |
| timed wait (시간 제한 대기) | A wait that returns when its condition holds or when a time bound expires. A timed wait whose timeout lets the waiter proceed establishes no precedence. | 매개변수 `waits_counted_for_start_order: none` | POSIX `pthread_cond_timedwait` rationale; Xiong et al. 2010(time-out 출구가 있는 sync loop); Luo et al. 2014 |

### 2.6 구성상 실행 가능성

PI 의 다섯 값을 그대로 쓴다(`CHARTER.md` 0.1 절). 정의는 다음과 같다.

> A **configuration** *c* is the mapping from the startup-script entries and from the fields, row by row, of the default table images loaded at start-up to their values; it is assumed not to change during the analysed execution. The **execution condition** of an operation is the conjunction of the branch outcomes on its analysed call path; its configuration-dependent part is the operation's **configuration constraint** κ(*o*). Operation *o* is **feasible under** *c* if *c* satisfies κ(*o*), **infeasible under** *c* if *c* violates it, **unconstrained** if κ(*o*) involves no configuration value, **undetermined** if it does but the analysis cannot decide it, and **row-dependent** if the verdict differs between the rows of a table that *o* reads.

| 값 | 논문 표기 | 뜻 | 근거 |
|---|---|---|---|
| `on` | feasible under *c* | 구성이 그 연산을 막지 않는다. 실행된다는 뜻이 아니다. 실행 시점 조건은 남는다 | Lillack, Kästner, Bodden 2014(configuration constraint, "may be executed") |
| `off` | infeasible under *c* | 그 구성에서는 일어나지 않는다. NASA 의 말로는 그 구성에서 "deactivated" 인 코드다 | Holley & Rosen 1981 의 "paths feasible under a given set of assertions"(Bodík et al. 1997 의 설명); NPR 7150.2D §4.5.9(deactivated code); ECSS-Q-ST-80C |
| `ungated` | unconstrained | 경로에서 구성 조건을 찾지 못했다 | Lillack et al. 2014(구성 결정이 없는 제약) |
| `undecided` | undetermined | 구성 조건을 계산하지 못했다 | Lillack et al. 2014(`O?`); SV-COMP 의 UNKNOWN |
| `some` | row-dependent | 테이블 행마다 결과가 다르다 | 표준 용어 없음. 이 연구가 정의한다 |

- 맨 "infeasible" 은 쓰지 않는다. 표준 정의(Bodík et al. 1997; Ding et al. 2012)는 "어떤 입력으로도 가지 않는 경로"다. 테이블 값도 입력이므로 그 뜻으로는 실행 가능하다.
- 관계의 값(한쪽이 infeasible 이면 infeasible 등)은 `tool/resdep/README.md` 의 Pass 5 규칙이다.
- 실행 조건(execution condition)은 Robschink & Snelting 2002 의 말이다. 조건 하나를 가리킬 때는 guard(Dijkstra 1975)라고 해도 된다. 바탕 관계는 control dependence(Ferrante, Ottenstein, Warren 1987)다. 구성에 기대는 분기는 Ghavamnia et al. 2022 의 "configuration-dependent conditional branch" 다.
- 구성 값이 적재 뒤에 바뀌지 않는다는 것은 Lillack et al. 2014 와 같은 가정이다. cFS 의 테이블은 명령으로 다시 올릴 수 있으므로 위협(threat)으로 적는다(Sayagh et al. 2020 의 load-time 대 execution-time 구성).

### 2.7 필요성과 순서 민감도

정의:

> A resource dependency of *C* on *P* through (*r*, *s*) is **necessary** if *C* cannot do without *P*'s operation: *s* does not hold in the initial state, no other application provides *s*, and *C*'s operation is not tolerant of the absence of *s*. A necessary dependency is **order-sensitive** if calling *C*'s operation before *s* holds propagates to a failure of *C*: *C* does not handle the operation's unmet-state outcome, and the operation is neither retried in its own function nor re-invoked by a loop of its callers; otherwise it is **order-tolerant**. The analysis reports a dependency as order-sensitive only when it also establishes that the operation is invoked once per start of its task.

- 두 축을 나눈 까닭: 재시도하는 소비자도 제공자는 결국 있어야 한다. 의존이 약해진 것이 아니라 순서에 둔감할 뿐이다.
- 근거: 대안이 있으면 필요한 의존이 아니다(Abate et al. 2009 의 strong dependency, Def. 2.1, Ex. 2.2: 선택적 의존은 사라진다). 허용 연산(Meyer 1992). 순서 민감은 Lu et al. 2008 의 order intention(A 가 B 보다 먼저여야 한다)과 같은 것이다.
- `required_candidate` = 필요하고 순서에 민감하며 기동 선행(*p* ≺ *q*)이 없는 것. 논문 표기: "necessary, order-sensitive dependency without start-up precedence".
- 등급 `resource_dependency` = 필요하지 않거나, 순서에 둔감하거나, 기동 선행이 있는 의존.
- 개발 빌드의 의존 1,046: 필요하지 않음 951, 필요하지만 순서에 둔감 81, 필요하고 순서에 민감하지만 기동 선행이 있음 14.

| 까닭(`not_required_because`) | 논문 표기 | 갈래 | 개발 빌드의 의존 수 | 근거 |
|---|---|---|---|---|
| `unmet_pre_tolerated` | tolerant operation | 필요하지 않음 | 791 | Meyer 1992 |
| `ordered_by_start_up` | start-up precedence (*p* ≺ *q*) | 순서 | 597 | 2.5 절 |
| `consumer_called_again` | re-invoked by its callers | 순서에 둔감 | 375 | POSIX `EAGAIN`("later calls to the same routine may complete normally") |
| `consumer_retries` | retry | 순서에 둔감 | 240 | 같음 |
| `other_providers` | alternative providers | 필요하지 않음 | 215 | Abate et al. 2009 |
| `consumer_callers_not_seen` | calling context not established (순서 민감도를 정하지 않음) | 분석 한계 | 159 | 이 연구의 정의. 순서에 민감할 수 있다 |
| `consumer_tests_unmet_code` | handles the unmet-state outcome | 순서에 둔감 | 126 | Jana et al. 2016(error specification); Strom & Yemini 1986(exceptional outcome) |
| `initial_state_satisfies` | satisfied by the initial state | 필요하지 않음 | 70 | 2.3 절 |
| `provider_starts_consumer` | thread-start rule | 순서 | 15 | 2.5 절 |
| `provider_runs_before_consumer` | initialization-phase precedence | 순서 | 6 | 2.5 절 |
| `initial_state_not_in_model` | initial state not specified (필요성을 정하지 않음) | 분석 한계 | 0 | |

한 의존에 까닭이 여럿 붙을 수 있다. 그래서 수의 합은 1,046 보다 크다.

| 소비자의 실패 처리(`consumer_on_failure`) | 논문 표기 | 개발 빌드의 의존 수 | 근거 |
|---|---|---|---|
| `returns_error` | error checked or propagated | 414 | Jana et al. 2016(error path) |
| `ignores` | unchecked return value | 268 | CWE-252 |
| `retries` | retry | 240 | POSIX `EAGAIN` |
| `unknown` | unknown | 124 | |

### 2.8 충족되지 않는 요구

> A requirement of consumer *C* for (*r*, *s*) is **unsatisfied** in configuration *c* if no operation attributed to an application of *c* provides (*r*, *s*).

| 갈래(`unprovided.jsonl` 의 `kind`) | 논문 표기 | 개발 빌드 | 근거 |
|---|---|---|---|
| `no_provider` | unsatisfied requirement: no provider in the build | 37 | OSGi Declarative Services §112.3(unsatisfied reference); Abate et al. 2009(dependencies satisfied); 메시지 경로에서는 Timperley et al. 2022 의 dangling subscriber |
| `providers_without_actor` | providers only in unattributed code | 42 | 2.1 절 |
| `providers_off` | all providers infeasible under *c* | 10 | 2.6 절 |
| `providers_off_or_without_actor` | providers infeasible under *c* or unattributed | 0 | |

### 2.9 자원 의존에서 순서 위반 후보로

> A resource dependency of *C* on *P* is a **candidate order violation** if (1) it is a resource dependency, (2) the pair of operations is unordered, (3) both operations are feasible under *c*, and (4) the dependency is necessary and order-sensitive.

- 조건 (2) 의 "unordered" 는 기동 구간, task 생성 규칙, 초기화 단계 선행 어느 것으로도 선행이 서지 않는다는 뜻이다. 도구에서는 기동 구간의 판정이 `may_run_before` 이고 등급이 `required_candidate` 인 것이다(`required_candidate` 는 task 생성 규칙과 초기화 단계 선행을 이미 뺀다).
- 순서 위반(order violation): "A should always be executed before B, but the order is not enforced during execution"(Lu et al. 2008). 파일 같은 공유 커널 객체를 두고 여러 프로세스가 다투는 같은 꼴을 Laadan et al. 2011 은 process race 의 "execution order violation" 이라고 부른다.
- 대상은 메모리 위치가 아니라 프레임워크와 OSAL 의 자원이다. 그래서 data race 가 아니라 general race 의 한 갈래다(Netzer & Miller 1992 의 구분).
- "candidate" 인 까닭: 분석은 명시적인 순서 장치(기동 순서)만 보고 판정한다. Netzer & Miller 1992 의 apparent race(실행 흔적에서 명시적 동기화만 보고 판정한 race)와 비슷한 성격이다. 그 정의는 실행 흔적 위의 것이므로 용어로 쓰지는 않는다. 실행에서 거꾸로 된 순서가 실제로 일어나는지는 보이지 않는다.
- 조건 (4) 는 그 race 가 해가 되는가(harmful)를 코드에서 읽은 것이다. RacePro(Laadan et al. 2011)는 실패로 이어지는 race 를 harmful 이라고 부른다.
- 이 선별을 race 검출기로 평가하지 않았다. 정밀도와 재현율을 붙이지 않는다(`docs/limitations.md` 7 절).

### 2.10 식별자 해소

| 용어 | 정의 | 내부 이름 | 근거 |
|---|---|---|---|
| identifier resolution (식별자 해소) | Computing, for each identifier-valued argument of an operation, a finite set of constants or ⊤. | Pass 4 "Identity Resolution", `resolve` | Octeau et al. 2015(multi-valued composite constant propagation); Wegman & Zadeck 1991(constant propagation) |
| must-resolved / may-resolved / unresolved (⊤) | The set has one element / several elements (an over-approximation) / no finite set was inferred. | `resolution`: `must`(1,114) / `may`(491) / `unknown`(188) | Møller & Schwartzbach, *Static Program Analysis* §5.8(must, may); Timperley et al. 2022(⊤) |
| must-match / may-match | Two operations designate the same instance on every execution / on some execution. | `match`: `must`(의존 701) / `may`(345) | Fink et al. 2008(must alias, may alias); Emami, Ghiya, Hendren 1994(definitely, possibly points-to) |
| causes of ⊤ | unsupported code pattern, run-time value, no execution context, parameter with unresolved callers, empty identifier, external input, analysis bound reached | `why_unknown` 의 갈래 | 이 연구의 분류 |
| row-correlated evaluation (행 대응 평가) | Evaluating the identifier and the configuration constraint for the same table row when both are read through the same index. | 행 대응, `correlation` | 비슷한 개념: Octeau et al. 2015 의 field correlation |

"must" 는 분석한 빌드와 적어 둔 가정 아래에서다. 분석이 일부 기능을 일부러 다루지 않는 것(간접 호출, 신호 처리기)은 soundiness(Livshits et al. 2015)로 밝힌다.

### 2.11 부수 효과 송신, 유발 명령

| 용어 | 정의 | 내부 이름(개발 빌드의 연산 수) | 근거 |
|---|---|---|---|
| side-effect transmission (부수 효과 송신) | A message that a core service transmits during an API call made by an application; it is an operation of the calling application. | 대신 보내는 메시지, `+tx<i>`, `side_effects[].sent_in`(56) | C11 5.1.2.3(side effect); Reps, Horwitz, Sagiv 1995(summary); Horwitz, Reps, Binkley 1990(calling context) |
| additional transition of a call (같은 호출의 추가 전이) | A state transition of the same call on another resource instance (creating a pipe also creates an OSAL queue). | `also`, `+also<i>`(645) | Strom & Yemini 1986(연산마다 피연산자별 상태 전이) |
| triggering command (유발 명령) | The command message whose receipt makes a service task perform a framework operation. | `trigger_message`, `+trigger/k<N>`(8) | Garlan & Notkin 1991(implicit invocation) |
| start-up step precondition (기동 단계의 전제) | A resource state that a start-up step requires of the resources created before it. | `steps[].pre`(20) | 2.3 절 |
| command code match (명령 코드 일치) | Two operations on a message route are paired only if their command (function) codes can be equal. | `checks.command_code`, `command_code_excluded_pairs` | cFE: function code |

## 3. 전수 대응표

2 절에 없는 출력 이름이다. 수는 개발 빌드(cFS v7.0.1 `native_std` cpu1, `records/reading-20261210` 의 실행)의 것이다.

### 3.1 관계의 등급 (`level`, 관계 2,129)

| 내부 이름 | 수 | 논문 표기 |
|---|---|---|
| `association` | 957 | co-access without dependency |
| `resource_dependency` | 1,046 | resource dependency (not necessary, order-tolerant, or ordered by start-up) |
| `required_candidate` | 0 | necessary, order-sensitive dependency without start-up precedence |
| `unknown` | 126 | unresolved access |

### 3.2 층 (`layer`)

| 내부 이름 | 개발 빌드의 의존 수 | 논문 표기 |
|---|---|---|
| `app-app` | 250 | application–application |
| `core-app` | 699 | core service–application |
| `core-core` | 91 | core service–core service |
| `other` | 6 | involving the platform |
| `same-app` | (같은 앱·서비스) | intra-application |

연산의 `layer`(`user-app`, `core-service`, `library`, `platform`)는 그 코드가 든 모듈의 역할이다(`resolve.py` 의 `LAYER_OF_ROLE`). 논문에서는 "module role" 로 부르고, 연산이 귀속되는 앱·서비스와 섞지 않는다.

### 3.3 관계의 구성상 실행 가능성 (`activity.status`, 의존 1,046)

`ungated` 864, `on` 112, `off` 66, `undecided` 2, `some` 2. 표기는 2.6 절. 값을 정한 쪽(`decided_by`)은 "deciding side", 평가하지 못한 조건(`guards_not_evaluated`)은 "unevaluated conditions on the path" 다.

### 3.4 관계의 검사 필드 (`checks`)

| 내부 이름 | 논문 표기 |
|---|---|
| `initial_state_satisfies` | the initial state satisfies the requirement |
| `initial_state_from` | the start-up step from which the initial state holds |
| `other_providers`, `other_provider_actors` | alternative providers |
| `providers_off` | providers infeasible under *c* |
| `providers_without_actor` | unattributed providers |
| `unmet_pre_tolerated` | tolerant operation |
| `consumer_on_failure` | the consumer's handling of a failed operation |
| `consumer_tests_unmet_codes` | unmet-state codes the consumer checks |
| `consumer_loop` | loop around the consumer's call (retry, or one look-up per table row) |
| `consumer_call_paths` (`once_from_a_task_entry`, `called_again`, `callers_not_seen`) | invocation pattern: once per task start / re-invoked by a caller loop / calling context not established |
| `consumer_may_run_before_provider` | start-up order verdict (2.5 절) |
| `start_order` | start-up intervals of the two operations |
| `state_can_be_removed`, `removed_by_non_api_ops`, `removals` | operations that remove the state |
| `command_code` | command code match |
| `candidate_providers*`(`unknown` 관계) | candidate providers of the same kind |
| `evidence` | evidence: call sites, table rows, table sources, deciding conditions |

### 3.5 연산의 출처 (`effect`, 연산 1,793)

| 내부 이름 | 수 | 논문 표기 |
|---|---|---|
| `api` | 1,064 | API call |
| `also[i]` | 645 | additional transition of a call |
| `side_effects[i]` | 56 | side-effect transmission |
| `steps[k].pre` | 20 | start-up step precondition |
| `trigger_message` | 8 | triggering command |

`startup:<줄>`, `step:<키>`, `model:<동작>` 의 연산은 프레임워크 연산이다(2.3 절).

### 3.6 실행 문맥이 없는 까닭 (`context_reason`, 연산 152)

| 내부 글 | 수(그중 귀속되지 않은 연산) | 논문 표기 |
|---|---|---|
| core service code not reached from the service's entries (callers in other modules are not followed) | 68(68) | API-internal code: cross-module calling context not followed |
| reached only through indirect calls | 44(43) | reachable only through indirect calls, which are not followed |
| not called from any execution context | 22(22) | unreachable from any execution context |
| not reached from any entry by direct calls | 18(0) | not reachable by direct calls from any entry |

- 귀속되지 않은 연산(`actor` 가 없음)은 133 이고 모두 위의 까닭이 붙어 있다.
- 앱 모듈의 코드는 실행 문맥에 닿지 않아도 그 앱에 귀속한다(19). 모듈이 그 앱의 것이기 때문이다.

### 3.7 ⊤ 의 까닭 (`why_unknown`, `unknown` 관계 126)

| 내부 이름 | 수 | 논문 표기 |
|---|---|---|
| `unsupported pattern` | 44 | unsupported code pattern |
| `run-time value` | 41 | run-time value |
| `no execution context` | 19 | no execution context |
| `parameter with unknown callers` | 16 | parameter with unresolved callers |
| `empty key` | 3 | empty identifier |
| `external input` | 2 | external input |
| `bound hit` | 1 | analysis bound reached |

### 3.8 연산 종류 (`op`, 연산 1,793)

| 내부 이름 | 수 | 뜻 | 예 |
|---|---|---|---|
| `use` | 556 | 상태를 전제하고 바꾸지 않는다 | `CFE_ES_WaitForSystemState` |
| `register` | 201 | 서비스 등록부에 등록한다(구독 포함) | `CFE_SB_Subscribe`, `CFE_TBL_Register` |
| `receive` | 158 | 받는다, 가져간다 | `CFE_SB_ReceiveBuffer`, `OS_BinSemTake` |
| `remove` | 156 | 지운다, 등록을 푼다 | `OS_QueueDelete`, `CFE_ES_ExitApp` |
| `query` | 145 | 조회한다. 이름으로 찾기(name resolution)를 포함한다 | `CFE_ES_GetAppIDByName`, `CFE_ES_GetAppInfo` |
| `send` | 144 | 보낸다, 준다 | `CFE_SB_TransmitMsg`, `OS_CountSemGive` |
| `create` | 140 | 이름을 붙여 만든다 | `OS_CountSemCreate`, `CFE_ES_CreateChildTask` |
| `update` | 131 | 있는 인스턴스의 상태를 바꾼다 | `CFE_TBL_Load`, `CFE_ES_CopyToCDS` |
| `bind` | 78 | 메시지 ID 를 버퍼에 묶는다 | `CFE_MSG_Init` |
| `control` | 55 | 제어한다 | `CFE_ES_RestartApp`, `OS_TimerSet` |
| `acquire` | 29 | 잡는다, 공유를 얻는다 | `OS_MutSemTake`, `CFE_TBL_Share` |

논문에서는 영어 동사를 그대로 operation kind 로 쓰고, 표 하나로 정의한다.

### 3.9 자원 종류 (`resource.type`, 연산 수)

이름은 cFE 와 OSAL 문서의 것을 따른다.

| 내부 이름 | 수 | 논문 표기 |
|---|---|---|
| `sb_route` | 578 | message route (per message ID) |
| `table` | 252 | table |
| `sb_service` | 250 | Software Bus service state |
| `es_app` | 179 | application record |
| `sb_pipe` | 131 | pipe |
| `tbl_service` | 99 | Table Services service state |
| `osal_mutex` | 74 | mutex |
| `osal_task` | 70 | task (OSAL object) |
| `cds` | 64 | Critical Data Store block |
| `osal_queue` | 37 | queue |
| `es_system_state` | 14 | system state |
| `osal_binsem` | 12 | binary semaphore |
| `osal_timebase` | 11 | time base |
| `osal_countsem` | 10 | counting semaphore |
| `es_lib` | 6 | library record |
| `osal_timer` | 6 | timer |

### 3.10 자원 상태 (`state`)

| 내부 이름 | 자원 종류 | 논문 표기 |
|---|---|---|
| `registered` | `es_app`, `es_lib`, `cds`, `table` | registered |
| `running` | `es_app` | running |
| `reached` | `es_system_state` | reached (system state level) |
| `written` | `cds` | written |
| `created` | OSAL 객체, `sb_pipe` | created |
| `queued`, `given`, `locked`, `armed` | 큐, 세마포어, 뮤텍스, 타이머 | queued, given, locked, armed |
| `subscribed`, `published` | `sb_route` | subscribed, published |
| `app_id_set`, `evs_registered` | `sb_service`, `tbl_service` | service application ID set, registered with Event Services |
| `sub_reporting` | `sb_service` | subscription reporting enabled |
| `owned`, `loaded`, `locked`, `load_in_progress` | `table` | owned, loaded, locked, load in progress |

## 4. 평가와 실험의 말

| 이 공간의 말 | 논문 표기 | 정의, 쓰는 법 | 근거 |
|---|---|---|---|
| 판독 단위 | finding | A reported dependency, deduplicated by provider call site, resource kind, identifier and consumer call site. | `eval/reading_sheet.py` |
| 판독 | manual classification by source inspection | Inspectors read the source and the configuration and decide whether the reported dependency holds. | Mordahl et al. 2019 §3.5; Lenarduzzi et al. 2023("inspectors") |
| 판독자 | inspector | 연구 팀 쪽 사람이고 도구의 주석을 볼 수 있었다는 것을 밝힌다 | Mordahl et al. 2019 의 밝힌 문장; Runeson & Höst 2009 의 reliability |
| 의존 / 의존 아님 / 미결 | confirmed (true positive) / refuted (false positive) / undetermined | 미정이 있으면 모두 거짓으로 센 값과 모두 참으로 센 값을 함께 낸다 | NIST SP 500-326(SATE V, Unknown); Jakobsen et al. 2017(best–worst case) |
| 층별 무작위 표본 | stratified random sampling | 층(stratum)은 층(layer) × 출처로 16 개. 층마다 6 발견, 10 이하인 층은 전부(disproportionate allocation) | Cochran 1977 §5.1; Baltes & Ralph 2022("whole frame") |
| 모집단 가중 정밀도 | stratified (weighted) estimate of precision | p̂ = Σ (N_h / N) p̂_h | Cochran 1977 §5.3 |
| 신뢰 구간 | Wilson score interval | 층마다 낸다 | Wilson 1927; Brown, Cai, DasGupta 2001; Newcombe 1998 |
| 재현율 | recall (not estimated) | 도구가 낸 것만 읽었으므로 내지 않는다 | |
| 기준선 | baseline analyses: call graph, API-name search, Software Bus graph | | CHARTER 4 |
| 도구만 / 기준선만 / 공통 | tool-only / baseline-only / common application pairs | | |
| 서비스 귀속 / 호출자 귀속 | attribution to the service module / attribution to the calling context | 비교표는 서비스 모듈 귀속(PI 결정) | 2.1 절 |
| C1 구성 대조 | configuration variants, one factor at a time | V0 은 기준 구성(baseline configuration), V1–V4b 는 한 요인만 바꾼 변형 | Saltelli et al.(arXiv:1711.11359, one-factor-at-a-time) |
| 수정 전·후 | pre-fix and post-fix builds | CF 의 조회 재시도 수정(`833fdbb`) | |
| 옛 버전 | historical release (cFE 6.4.1, OSAL 4.1.1, 32-bit pc-linux, CPU1) | | `records/old-version-20261210` |
| 사례 | known cases (previously reported races); C3 은 representative case | | |
| 거름 | filter (네 조건으로 거른 것) | 검출기라고 부르지 않는다 | 2.9 절 |

- "case study" 는 Runeson & Höst 2009 의 정의(현재의 현상을 그 맥락에서 조사하는 경험적 방법)에 맞을 때만 쓴다. 옛 릴리스에서 보고된 세 사례를 출력과 대조한 것은 "known cases" 로 부른다.
- C1 변형을 metamorphic testing 이라고 부르지 않는다. 그 말은 변형 전에 출력 사이의 관계를 정해 두어야 한다(Segura et al. 2016). 이 연구는 변형마다 바꾼 것만 미리 적었다(`targets/c1-bpxfer-pre-1df262a-tx/variants.yaml`, 2026-12-03).

## 5. 한계 절의 말

| 이 공간의 말 | 논문 표기 | 근거 |
|---|---|---|
| 한계 | threats to validity: construct validity, internal validity, external validity, reliability | Runeson & Höst 2009 §5.2.3 |
| 일부러 다루지 않는 기능(간접 호출, 신호 처리기, 코어 API 안의 호출 문맥) | soundiness: the analysis deliberately under-approximates a listed set of features | Livshits et al. 2015 |
| 닫힌 세계 가정 | closed-world assumption | Reiter 1978(원문 미확인) |
| 테이블 내용은 기본 이미지 | load-time configuration assumption | Lillack et al. 2014; Sayagh et al. 2020 |

## 6. 쓰지 않는 말

| 말 | 까닭 | 대신 |
|---|---|---|
| may-happen-in-parallel (MHP) | 동시에 돌 수 있다는 뜻이고, 거짓 쌍을 포함하는 may 분석의 결과다. 순서 비보장과 다르다(Naumovich, Avrunin, Clarke 1999; Netzer & Miller 1990 의 ordered-with) | unordered |
| may-happen-before | 쓰인 곳(Fu, Lee, Jung 2018)에서 건전하지 않은 휴리스틱의 뜻이다 | unordered |
| 한정어 없는 happens-before | 언어 메모리 모델에서는 보이는 것(visibility)의 관계다(JLS §17.4.5) | start-up precedence, ≺ |
| association | 자료 흐름 시험에서 정의–사용 쌍 자체를 뜻한다(Frankl & Weyuker 1988; Rapps & Weyuker 1982) | co-access without dependency |
| common coupling | 모듈 설계 품질의 등급이고 나쁘다는 함의가 있다(Yourdon & Constantine 1978) | co-access without dependency |
| typestate | 프로그램 지점마다 상태를 흐름으로 추적하는 검사를 기대하게 한다(Strom & Yemini 1986) | resource state, state precondition / postcondition |
| component(정의 없이) | 흔히 코드 단위(모듈)로 읽힌다. 우리는 실행하는 task 의 주인에 귀속한다 | application, core service |
| apparent race | 실행 흔적 위의 정의다(Netzer & Miller 1992) | candidate order violation |
| 맨 infeasible, dead code, unreachable | 모든 입력에 대한 말이고, dead code 와 unreachable 은 결함을 함축한다(Bodík et al. 1997; DO-178B; ECSS-Q-ST-80C) | infeasible under *c* |
| PI 가 금한 말(`CHARTER.md` 0 절) | PI 결정(2026-12-02) | resource dependency |
| data race | 메모리 위치의 경쟁이다 | general race, order violation |
| hard / soft dependency | 동료 심사를 거친 정의가 없고, ISO 의 같은 말은 일정 관리 용어다 | necessary / order-sensitive |
| critical dependency | 안전 필수(safety-critical)와 섞인다 | necessary |
| strong / weak dependency | 필요성과 순서 민감도를 섞는다. 재시도하는 소비자는 약하게 의존하는 것이 아니다 | necessary / order-sensitive |
| dangling reference | 없어진 객체를 가리키는 참조라는 뜻이다 | unsatisfied requirement |
| conflicting accesses | 쓰기가 하나 있어야 한다. 두 구독자에는 맞지 않는다(Savage et al. 1997) | co-access without dependency |
| ground truth | 완전한 정답을 뜻한다(NIST SP 500-326). 표본의 판정은 그것이 아니다 | inspection labels |
| mutation, ablation, sensitivity analysis, controlled experiment | 각각 결함 주입, 도구 부품 빼기, 출력 불확실성의 배분, 무작위 배정 실험이다 | configuration variants, one factor at a time |
| detector, detection | 네 조건의 거름은 검출기로 평가하지 않았다 | filter, candidate |

## 7. 남은 위험

- 제목의 "resource dependency": 선행 정의가 없는 복합어다. 정의 절의 첫 문장으로 정의하고 2.4 절의 근거를 붙인다. 제목을 바꾸자는 제안은 하지 않는다(PI 결정).
- "implicit": 다른 뜻(자동으로 더해진 의존, 도구가 추론한 의존, 함께 바뀐 이력)으로도 쓰인다(systemd, Terraform, Mo et al. 2021). 2.4 절의 정의를 쓴다.
- "feasible" 을 맨 말로 쓰면 경로 실행 가능성과 섞인다. 늘 "under *c*" 를 붙인다.
- "necessary" 의 근거로 Abate et al. 2009 의 strong dependency 를 들 때, 원래는 설치 가능성의 말이라는 것을 함께 적는다.

## 8. 근거 문헌과 확인 상태

확인 상태: **L** = lead 가 원문을 열어 해당 문장을 확인. **S** = 조사 원자료(9 절)에서 원문을 열어 확인했다고 적은 것. **S(초록)** = 초록만 확인. **미확인** = 원문을 열지 못했다. S 와 미확인은 정식 인용 전에 원문과 대조한다(`CHARTER.md` 6 절).

| 문헌 | 쓰는 곳 | 상태 |
|---|---|---|
| Abate, Di Cosmo, Boender, Zacchiroli, "Strong dependencies between software components", ESEM 2009, doi:10.1109/ESEM.2009.5316017 | 2.7, 2.8 | L(Def. 2.1, Ex. 2.2) |
| Avizienis, Laprie, Randell, Landwehr, "Basic concepts and taxonomy of dependable and secure computing", IEEE TDSC 1(1), 2004, doi:10.1109/TDSC.2004.2 | 2.4, 2.7 | S |
| Baltes, Ralph, "Sampling in software engineering research", EMSE 27(4), 2022, doi:10.1007/s10664-021-10072-8 | 4 | S |
| Banga, Druschel, Mogul, "Resource containers", OSDI 1999 | 2.1 | S |
| Blackshear, Gendreau, Chang, "Droidel", SOAP 2015 | 2.3 | S |
| Bodík, Gupta, Soffa, "Refining data flow information using infeasible paths", ESEC/FSE 1997, doi:10.1007/3-540-63531-9_25 | 2.6, 6 | S |
| ACSL: ANSI/ISO C Specification Language, version 1.24 | 2.3 | S |
| Brown, Cai, DasGupta, "Interval estimation for a binomial proportion", Statistical Science 16(2), 2001, doi:10.1214/ss/1009213286 | 4 | S(초록) |
| cFE 문서: glossary, ES/SB/TBL 사용자 안내(cFS v7.0.1 번들의 `cfe/docs/src`), `cfe_core_resourceid_basevalues.h` | 2.1–2.3, 3.9 | L |
| cFE Application Developer's Guide | 2.1 | S |
| Cochran, *Sampling Techniques*, 3rd ed., Wiley, 1977 | 4 | S(5 장 첫 쪽) |
| CWE-252 Unchecked Return Value | 2.7 | S |
| Dijkstra, "Guarded commands, nondeterminacy and formal derivation of programs", CACM 18(8), 1975 | 2.6 | S |
| Emami, Ghiya, Hendren, "Context-sensitive interprocedural points-to analysis in the presence of function pointers", PLDI 1994 | 2.10 | S |
| Ding, Tan, Liu, "A survey of infeasible path detection", ENASE 2012, doi:10.5220/0003986400430052 | 2.6 | S(출판사 쪽) |
| DO-178B 용어(dead code, deactivated code), ISO/IEC JTC 1/SC 22/WG 23 N 0290 에 옮긴 것 | 6 | S |
| Eugster, Felber, Guerraoui, Kermarrec, "The many faces of publish/subscribe", ACM CSUR 35(2), 2003, doi:10.1145/857076.857078 | 2.4 | S |
| Ferrante, Ottenstein, Warren, "The program dependence graph and its use in optimization", ACM TOPLAS 9(3), 1987 | 2.6 | S |
| Fink, Yahav, Dor, Ramalingam, Geay, "Effective typestate verification in the presence of aliasing", ACM TOSEM 17(2), 2008 | 2.3, 2.10 | S |
| Flanagan, Freund, "FastTrack", PLDI 2009, doi:10.1145/1542476.1542490 | 2.5 | S |
| Frankl, Weyuker, "An applicable family of data flow testing criteria", IEEE TSE 14(10), 1988 | 6 | S(OCR) |
| Fu, Cai, "FlowDist", USENIX Security 2021 | 2.4 | S |
| Fu, Lee, Jung, "nAdroid", CGO 2018, doi:10.1145/3168829 | 6 | S |
| Garlan, Notkin, "Formalizing design spaces: implicit invocation mechanisms", VDM 1991, doi:10.1007/3-540-54834-3_5 | 2.11 | S(초록) |
| Ghavamnia, Palit, Polychronakis, "C2C", ACM CCS 2022, doi:10.1145/3548606.3559366 | 2.6 | S |
| Hoare, "An axiomatic basis for computer programming", CACM 12(10), 1969 | 2.3 | S |
| Holley, Rosen, "Qualified data flow problems", IEEE TSE SE-7(1), 1981, doi:10.1109/TSE.1981.234509 | 2.6 | 미확인(Bodík et al. 1997 의 설명만) |
| Herlihy, Wing, "Linearizability", ACM TOPLAS 12(3), 1990, doi:10.1145/78969.78972 | 2.3, 2.5 | L(2.2 절) |
| Horwitz, Reps, Binkley, "Interprocedural slicing using dependence graphs", ACM TOPLAS 12(1), 1990, doi:10.1145/77606.77608 | 2.1, 2.11 | S |
| Hu, Neamtiu, "Static detection of event-based races in Android apps", ASPLOS 2018, doi:10.1145/3173162.3173173 | 2.5 | S |
| ISO/IEC/IEEE 24765:2017 (3.654, 3.1088, 3.1861) | 2.2, 2.4 | S |
| Jakobsen, Gluud, Wetterslev, Winkel, BMC Med. Res. Methodol. 17:162, 2017, doi:10.1186/s12874-017-0442-1 | 4 | S |
| Jana, Kang, Roth, Ray, "Automatically detecting error handling bugs using error specifications", USENIX Security 2016 | 2.7 | S |
| ISO/IEC 9899:2011(C11) 5.1.2.3, 위원회 초안 N1570 으로 읽음 | 2.11 | S |
| Java Language Specification, Java SE 21, §17.4.4–17.4.5 | 2.5, 6 | S |
| Johnson, Foote, "Designing reusable classes", JOOP 1(2), 1988 | 2.3 | S |
| Laadan, Viennot, Tsai, Blinn, Yang, Nieh, "Pervasive detection of process races in deployed systems", SOSP 2011, doi:10.1145/2043556.2043589 | 2.5, 2.9 | L(초록, 2 절) |
| Lamport, "On interprocess communication. Part I", Distributed Computing 1(2), 1986, doi:10.1007/BF01786227 | 2.3, 2.5 | S(저자 보고서판) |
| Lenarduzzi, Pecorelli, Saarimäki, Lujan, Palomba, "A critical comparison on six static analysis tools", JSS 198, 2023, doi:10.1016/j.jss.2022.111575 | 4 | S |
| Linux kernel documentation, "Device links" | 2.4 | S |
| Lillack, Kästner, Bodden, "Tracking load-time configuration options", ASE 2014, doi:10.1145/2642937.2643001 (IEEE TSE 44(12), 2018) | 2.6, 5 | S, `docs/related_work.md` |
| Liu, Liu, Li, Tsai, Da Silva, Huang, "When threads meet events", PLDI 2021, doi:10.1145/3453483.3454073 | 2.1, 2.5 | L(origin 의 정의) |
| Livshits et al., "In defense of soundiness", CACM 58(2), 2015 | 2.10, 5 | S |
| Lu, Park, Seo, Zhou, "Learning from mistakes", ASPLOS 2008, doi:10.1145/1346281.1346323 | 2.9 | L(order violation 의 정의) |
| Luo, Hariri, Eloussi, Marinov, "An empirical analysis of flaky tests", FSE 2014, doi:10.1145/2635868.2635920 | 2.5 | S |
| Meredith, Lakos, "Conservative use of noexcept in the Library", WG21 N3279, 2011 | 2.3 | S |
| Meyer, "Applying 'Design by Contract'", IEEE Computer 25(10), 1992 | 2.3, 2.7 | L |
| Miné, "Static analysis of run-time errors in embedded real-time parallel C programs", LMCS 8(1:26), 2012 | 2.5 | S |
| Mo, Cai, Kazman, Xiao, Feng, "Architecture anti-patterns", IEEE TSE 47(5), 2021, doi:10.1109/TSE.2019.2910856 | 7 | S |
| Møller, Schwartzbach, *Static Program Analysis* (온라인 교재) §5.8 | 2.10 | S |
| Mordahl, Oh, Koc, Wei, Gazzillo, ESEC/FSE 2019, doi:10.1145/3338906.3338967 | 4 | S |
| Naumovich, Avrunin, Clarke, "An efficient algorithm for computing MHP information for concurrent Java programs", ESEC/FSE 1999, doi:10.1007/3-540-48166-4_21 | 6 | S(기술 보고서판, OCR) |
| NASA NPR 7150.2D §4.5.9; ECSS-Q-ST-80C Rev.1 clause 3.2 | 2.6 | S |
| Netzer, Miller, "On the complexity of event ordering for shared-memory parallel program executions", UW–Madison TR 908, 1990 | 2.5, 6 | S |
| Netzer, Miller, "What are race conditions?", ACM LOPLAS 1(1), 1992, doi:10.1145/130616.130623 | 2.5, 2.9 | S |
| Newcombe, Statistics in Medicine 17(8), 1998 | 4 | S(초록) |
| NIST SP 500-326 (SATE V), 2018, doi:10.6028/NIST.SP.500-326 | 4, 6 | S |
| OASIS Reference Model for SOA 1.0, 2006 | 2.4 | S |
| Octeau, Luchaup, Dering, Jha, McDaniel, "Composite constant propagation" (IC3), ICSE 2015 | 2.10 | S |
| OSGi Compendium R7 §112.3 | 2.8 | S |
| Ouadjaout, Miné, "A library modeling language for the static analysis of C programs", SAS 2020 | 2.2, 2.3 | S |
| Parnas, "Designing software for ease of extension and contraction", ICSE 1978 / IEEE TSE SE-5(2), 1979 | 2.4 | S(ICSE 판) |
| POSIX.1 (IEEE Std 1003.1), XSH 2.3, 2.5.1; `pthread_cond_timedwait` | 2.2, 2.5, 2.7 | S |
| Reisner, Song, Ma, Foster, Porter, ICSE 2010, doi:10.1145/1806799.1806864 | 2.6 | S(기술 보고서판) |
| Rapps, Weyuker, "Data flow analysis techniques for test data selection", ICSE 1982 | 6 | S(초록) |
| Reiter, "On closed world data bases", 1978 | 5 | 미확인 |
| Reps, Horwitz, Sagiv, "Precise interprocedural dataflow analysis via graph reachability", POPL 1995, doi:10.1145/199448.199462 | 2.11 | S |
| Robschink, Snelting, "Efficient path conditions in dependence graphs", ICSE 2002 | 2.6 | S |
| Runeson, Höst, "Guidelines for conducting and reporting case study research in software engineering", EMSE 14(2), 2009, doi:10.1007/s10664-008-9102-8 | 4, 5 | L(5.2.3 절, 정의) |
| Sagiv, Reps, Wilhelm, "Parametric shape analysis via 3-valued logic", ACM TOPLAS 24(3), 2002 | 2.5 | S(OCR) |
| Savage, Burrows, Nelson, Sobalvarro, Anderson, "Eraser", ACM TOCS 15(4), 1997, doi:10.1145/265924.265927 | 6 | S |
| Saltelli et al., "Why so many published sensitivity analyses are false", arXiv:1711.11359 | 4 | S |
| Saltzer, "Naming and binding of objects", 1978 | 2.2 | S |
| Sayagh, Kerzazi, Adams, Petrillo, IEEE TSE 46(6), 2020, doi:10.1109/TSE.2018.2867847 | 2.6, 5 | S |
| SV-COMP 2024 rules(verification verdict UNKNOWN) | 2.6 | S |
| systemd.unit(5); Terraform 문서("implicit dependencies") | 7 | S |
| Segura, Fraser, Sanchez, Ruiz-Cortés, "A survey on metamorphic testing", IEEE TSE 42(9), 2016 | 4 | S |
| Strom, Yemini, "Typestate", IEEE TSE SE-12(1), 1986, doi:10.1109/TSE.1986.6312929 | 2.3(관련 개념), 2.7 | S(OCR) |
| Timperley, Dürschmid, Schmerl, Garlan, Le Goues, "ROSDiscover", ICSA 2022, doi:10.1109/ICSA53651.2022.00019 | 2.3, 2.8, 2.10 | S |
| Tkachuk, Dwyer, Pasareanu, "Automated environment generation for software model checking", ASE 2003 | 2.3 | S |
| Tulsyan, Pai, D'Souza, "Static race detection for RTOS applications", arXiv:2010.02642 | 2.5 | S |
| Wegman, Zadeck, "Constant propagation with conditional branches", ACM TOPLAS 13(2), 1991 | 2.10 | S |
| Wilson, J. Am. Stat. Assoc. 22(158), 1927, doi:10.1080/01621459.1927.10502953 | 4 | S(첫 쪽) |
| Xiong, Park, Zhang, Zhou, Ma, "Ad hoc synchronization considered harmful", OSDI 2010 | 2.5 | S |
| Yang et al., "AID", ASE 2021, doi:10.1109/ASE51524.2021.9678534 | 2.7 | S |
| Yourdon, Constantine, *Structured Design*, 2nd ed., 1978, §6.2 | 2.4 | S |
| Yu, Rajlich, "Hidden dependencies in program comprehension and change propagation", IWPC 2001, doi:10.1109/WPC.2001.921739 | 2.4 | S(초록) |

## 9. 조사의 범위와 한계

- 2026-12-10 에 네 갈래로 찾았다: 순서와 동시성, 의존의 종류와 아키텍처 복원, 명세와 프로그램 분석, 구성과 평가 방법. 갈래마다 내부 이름 전부에 대해 후보 용어, 문헌, 정의, 맞는 정도, 확인 상태를 적었다. 원자료는 `records/terminology-20261210/` 이다.
- 체계적 문헌고찰이 아니다. 웹 검색과 원문 열기로 찾았다. 학술 검색 도구(Scholar Gateway)는 접근이 거부되었고, 웹 검색 할당량이 조사 도중에 다 떨어졌다. ACM Digital Library 는 자동 접근을 막아 저자 사본으로 읽었다. 그래서 미확인 항목이 남는다(8 절).
- 조사 원자료는 조사 에이전트가 쓴 것이다. lead 가 8 절의 L 항목을 원문에서 다시 확인했다. 나머지 S 항목은 원자료의 기록을 따른다.

## 10. 우리 연구에 적절한가 (2026-12-11)

빌린 용어가 도구가 실제로 판정하는 것과 맞는지 하나씩 보았다.

### 10.1 그대로 써도 되는 것

| 용어 | 까닭 |
|---|---|
| resource dependency, provider / consumer | 정의를 이 연구가 세우고, 근거 개념(전제와 결과, 호출 없는 의존)만 빌린다 |
| implicit | 2.4 절의 정의(두 앱·서비스 사이의 어떤 호출로도 드러나지 않음)와 Fu & Cai 2021 의 뜻이 같다 |
| start-up precedence ≺, unordered, thread-start rule, initialization-phase precedence | 판정이 "제공 쪽 구간의 끝 < 소비 쪽 구간의 시작"이라서 완료-시작 선행 관계와 꼭 맞다. 다만 "모든 실행에서"는 `design.md` 3.13 의 가정 아래에서다 |
| timed wait | 도구가 순서로 세지 않는 바로 그 대기다 |
| feasible / infeasible / unconstrained / undetermined / row-dependent under *c* | PI 의 말에 한정어를 붙인 것이다. 구성 제약(Lillack et al.)과 뜻이 같다 |
| unsatisfied requirement, unattributed operation, execution context, calling context | 도구의 판정과 1:1 로 맞는다 |
| must / may resolution, must-match / may-match, identifier resolution | 값 집합의 크기로 정하는 도구의 규칙과 같다 |
| side-effect transmission, framework operation | API 안에서 일어나는 송신, 프레임워크가 스스로 하는 동작을 그대로 가리킨다 |
| candidate order violation | 네 조건이 "A 가 B 보다 먼저여야 하는데 보장되지 않음"(Lu et al.)과 같은 꼴이다. 컴포넌트 사이, 자원 위의 것이라는 점만 밝힌다(RacePro 와 같은 확장) |
| 평가의 말(finding, manual classification, stratified random sampling, Wilson interval, one factor at a time) | 실제로 한 절차와 같다 |

### 10.2 바꾼 것 (PI 승인, 2026-12-11)

아래 다섯을 이 문서와 논문용 문서에 반영했다.

1. **strong / weak 이 두 가지를 섞는다.** 지금 "약한 의존"에는 성격이 다른 두 갈래가 들어 있다.
   - 필요하지 않다: 처음 상태가 이미 만족함, 대체 제공자가 있음, 허용 연산. 제공자가 없어도 소비자가 된다.
   - 필요하지만 순서에 둔감하다: 재시도, 호출자의 재호출, 상태 없음 결과를 처리함. 제공자는 결국 있어야 한다. 늦게 와도 견딜 뿐이다.
   - 재시도하는 소비자를 "약하게 의존한다"고 부르면 틀린 말이 된다. 의존은 그대로이고 순서만 상관없기 때문이다.
   - 개발 빌드의 의존 1,046 가운데 951 은 필요하지 않은 것이다. 81 은 필요하지만 순서에 둔감한 것이다. 14 는 둘 다 아니고 기동 선행으로만 강한 의존 후보에서 빠졌다.
   - 권하는 말:
     - necessary / not necessary: 대체가 없다. Abate et al. 의 strong dependency 와 같은 뜻이다.
     - order-sensitive / order-tolerant: 상태가 없을 때 호출하면 실패로 이어지는가.
   - 네 조건의 4 번은 "necessary and order-sensitive" 가 된다. 도구의 판정과 수는 바뀌지 않는다.
2. **typestate 는 기대를 넘게 만든다.** typestate 를 쓰면 독자는 프로그램 지점마다 객체의 상태를 흐름에 따라 추적하는 검사를 기대한다. 이 도구는 그렇게 하지 않는다. API 마다 전제와 결과를 적고 짝을 지을 뿐이다.
   - 권하는 말: "resource state" 와 "state precondition / postcondition"(API contract). typestate 는 관련 개념으로 한 번 인용한다.
3. **common coupling 은 맞지 않는다.** 모듈 설계 품질의 등급이고 나쁘다는 함의가 있다. 우리 것은 실행 중 컴포넌트가 같은 자원 인스턴스에 접근하되 의존은 없는 짝이다.
   - 표준 용어가 없다(조사 결과). 권하는 말: "co-access without dependency". 정의 절에서 정의한다.
4. **component 는 모듈로 읽힌다.** 소프트웨어 공학에서 component 는 흔히 코드 단위다. 우리는 코드가 든 모듈이 아니라 실행하는 task 의 주인으로 귀속한다.
   - 권하는 말: 첫 정의에서 "run-time component (an application or core service as the owner of tasks)" 로 못박는다.
   - 또는 cFE 의 말 그대로 "application"(core application 포함)을 쓴다. 제목이 "Applications and Core Services" 이므로 후자가 더 자연스럽다.
5. **apparent race 는 실행 흔적 위의 정의다**(Netzer & Miller 1992). 우리는 정적 판정이다. "analogous to apparent races" 로만 쓰고 용어로 채택하지 않는다.

### 10.3 남는 주의

- must-happen-before 는 원래 실행 흔적 위의 관계다. 논문에서는 주 용어를 "start-up precedence" 로 하고, must-happen-before 는 대응 개념으로만 든다.
- tolerant operation 은 실패하지 않는다는 뜻이지 해가 없다는 뜻이 아니다. C3 에서는 허용된 결과(앱 0 의 이벤트) 자체가 결함이었다. 이 점을 한계에 적어 두었다(`docs/limitations.md` 7 절).
