# 개발 대상 구성의 첫 통합 실행 (2026-12-02)

cFS 번들 v7.0.1, `native_std`, `cpu1`(앱 15, 라이브러리 1)의 모듈별 bitcode 77 개로 추출기, 식별 해소, 추론, 보고, 기준선 비교를 처음 끝까지 돌린 기록이다. 정답 자료가 아직 없으므로 아래의 대조는 모두 "개발 대조"다(`CHARTER.md` 7 절 5).

## 다시 만들기

```sh
tool/scripts/run_dev.sh --records records/dev-run-20261202
```

- 입력: `$W/targets/cfs-v7.0.1-native_std-cpu1`(modules.json, bc/), `model/cfs-v7.0.1`, `targets/cfs-v7.0.1-native_std-cpu1/cfe_es_startup.scr`. `$W` 는 저장소 밖의 작업 디렉터리(`RESDEP_WORK`)다.
- 출력: `$W/run/dev/`(저장소 밖). `apis.json`, `facts/`, `pipeline/`(사건, 관계, 보고), `variant_indirect/`(변형 실행), `baselines/`, `compare.json`.
- 차례: 추출기 빌드, 세 시험 묶음, 모델 검사 둘(`resdep model check`, `check_model.py`), `resdep model apis`, 모듈 77 개 추출(`run_target.py`), `resolve`, `infer`, `report`, 변형 실행, 기준선, 비교, sha256.
- 시험: 추출기 16(fixture 11, 도구 4, 대상 facts 77 개의 형식 1), resdep 68, 기준선 23. 모두 통과. 같은 입력의 facts 는 병렬과 직렬에서 바이트까지 같다. 같은 스크립트를 다시 돌리면 사건과 관계 파일이 바이트까지 같다.
- 걸린 시간: 전체 17 초 안팎. 단계별은 `times.tsv`(추출 0.6 초, resolve 0.7 초, infer 0.9 초, 기준선 7.1 초).
- 출력의 sha256: `sha256.tsv`. `run.json`, `extract_run.json` 처럼 시간이 든 파일은 돌릴 때마다 해시가 바뀐다.

## 매개변수

`params.json` 에 다 있다. 한계값과 닿은 수(`bounds.tsv`):

| 단계 | 한계 | 값 | 닿은 수 |
|---|---|---:|---:|
| 추출기 | max_depth | 8 | 91 (API 인자 11) |
| 추출기 | guard_depth | 2 | 173 (API 인자 0) |
| 추출기 | max_alts | 16 | 27 (API 인자 1) |
| 추출기 | max_nodes | 400 | 5 (API 인자 1) |
| Pass 4 | max_depth | 12 | 0 |
| Pass 4 | max_alts | 64 | 0 |
| Pass 4 | weak_sources | drop_when_exact_api_out | 뺀 쓰기 364 |

## 결과 (`counts.json`)

- 추출: 모듈 77/77, 실패 0, 0.5 초. API 인자 1644 개.
- 사건 1692: must 1035, may 469, unknown 188. 행위자 없는 사건 135(코어 서비스 코드 68, 간접 호출로만 닿음 46, 어디서도 안 불림 22, 직접 호출로 안 닿음 18). 자원 유형·연산·층별은 `events_*.tsv`.
- 풀지 못한 키 188, 첫 까닭: 지원하지 않는 꼴 99, 실행 중 값 38, 문맥 없음 26, 호출자를 모르는 매개변수 21, 외부 입력 4, 한계 0. 자세한 것은 `unresolved.tsv`.
- 관계 1727: association 781, resource_dependency 820, required_candidate 0, unknown 126. 층·유형·연산·일치별은 `relations_*.tsv`.
  - resource_dependency 820 = app-app 84, core-app 653, core-core 83. 상태별은 `dependencies_type_state_layer.tsv`, 앱 쌍은 `dependencies_app_app_pairs.tsv`(56 쌍).
  - 이 가운데 591 은 서비스 하나의 상태(`CFE_SB` 409, `CFE_TBL` 182)에 대한 것이다. SB·TBL 의 API 를 부르는 모든 곳이 그 서비스 task 가 자기 앱 ID 를 정하고 EVS 에 등록했다는 상태에 기댄다(R2 의 꼴). 모든 호출 지점에 똑같이 생기는 관계라 따로 읽어야 한다.
  - 이름이나 메시지 ID 로 이어지는 자원의 resource_dependency 는 229 다: sb_route 154(구독 -> 송신 78, 송신 -> 수신 76), es_app 70, osal_task 5.
  - required_candidate 가 0 인 까닭(겹침 있음): 전제 불충족을 모델이 허용 669, 사용 쪽이 루프에서 재시도 219, 처음 상태가 만족 65, 사용 쪽이 그 반환 코드를 따로 검사 32, 다른 제공자 29, 제공 동작이 사용 쪽을 띄움 15.
- 같은 행위자 안의 쌍(결과 아님): association 3351, resource_dependency 427, required_candidate 528.
- 쓰지 않고 센 것: 서비스 하나의 상태에서 전제·결과로 이어지지 않는 쌍 31711(서비스를 함께 부른다는 것뿐이다), 구독이 다른 파이프의 것이라 뺀 쌍 110.
- 구성 안에 제공자가 없는 사용 36: 수신 24 개는 지상 명령의 메시지 ID 다(CI_LAB 이 받은 것을 그대로 보내므로 외부 입력). 나머지는 시스템 상태 6, 구독 4, 앱 등록 1, 큐 1.
- 변형 실행(`follow_resolved_indirect_calls=true`, design.md 4 와 다름): 사건 1697, 행위자 없음 118, 관계 34216, resource_dependency 950, unknown 125.

## 통합에서 고친 것

처음 끝까지 돈 실행(고치기 전): 사건 1492, 관계 32779(resource_dependency 682, required_candidate 5, unknown 191), 풀지 못한 키 227.

| 고친 곳 | 내용 | 드러난 사례 |
|---|---|---|
| 추출기 | 루프에서 원소 단위로 나아가는 포인터가 처음 원소만 가리키던 것을 `[*]` 로 | SCH_LAB 일정 23 행 중 1 행만 나옴 |
| Pass 4 | 수신의 키를 파이프의 구독으로 푼다(모델 `through_link`) | 수신에 메시지 ID 가 없어 발행->수신 관계가 없었음 |
| Pass 4 | `maybe_enclosing` 약한 쓰기를 빼는 매개변수 | TO_LAB 명령 파이프가 두 파이프로 풀림 |
| Pass 4 | 한 호출 지점이 돌려준 버퍼를 위치로 | CF_EOT_TLM_MID 송신 키 없음 |
| Pass 4 | 이름이 행의 첫 멤버일 때 첫 멤버로 내려감 | HS 의 task 이름 조회 |
| Pass 5 | 두 검사(`consumer_tests_unmet_codes`, `provider_starts_consumer`) | 앱 스스로의 등록을 전제로 한 조회 5 개, 빈 수신을 다루는 SBN 1 개가 필수 후보로 나옴 |
| 모델 | `es_core_start` 키를 `{core_entry_field: Name}` 로(뜻과 근거는 그대로) | 코어 주 task 생성이 사건이 되지 않음 |

## lead 의 확인에서 고친 것

통합 실행의 관계를 lead 가 코드와 대조하다가 둘을 고쳤다. 두 번 모두 같은 스크립트로 다시 돌렸다.

| 고친 곳 | 내용 | 영향 |
|---|---|---|
| 모델, Pass 5 | 구독은 파이프 하나의 수신 대상이다. 다른 앱의 구독은 이 앱 파이프의 수신과 구독 해제를 충족하지 않는다. 송신은 파이프를 가리키지 않으므로 어느 구독이든 충족한다. 모델의 `sb_route` 에 `scoped_by` 로 적고(근거 `cfe_sb_api.c:1025`, `:1049-1058`, `:1288-1300`, `:1328`, `cfe_sb_priv.c:1170-1179`), Pass 5 가 양쪽 호출의 파이프가 다르면 짝짓지 않는다 | 거짓 resource_dependency 110 이 빠졌다(앱-앱 108, 코어-앱 2). 앱-앱 SB 의존성 192 가 84 로 줄었다. 고치기 전의 DS↔TO_LAB, HK↔DS 같은 대칭 쌍이 그 흔적이었다 |
| Pass 5 | 서비스 하나의 상태(모델의 키가 상수인 유형)에서 전제·결과로 이어지지 않는 쌍은 모든 호출자 쌍이므로 association 으로 쓰지 않고 센다(옵션 `singleton_associations`) | association 32382 가 781 로 줄었다. 사례 적용 가능성에서 E04 를 뺀 것과 같은 까닭이다 |

시험: `tool/tests/resdep/test_scope.py` 5 개.

## 기준선 비교 (`baselines.tsv`, `compare.tsv`)

- Call Graph: 모듈 사이 간선 219, 앱-앱 간선 0. 도구의 앱-앱 sb_route 관계 466 개(association 382, resource_dependency 84) 중 Call Graph 로 보이는 것 0.
- API 문자열 검색: 관계 2(time base `cFS-Master`: soft_timebase -> sch_lab, -> time). 도구는 둘 다 못 찾는다(생성 쪽 행위자 없음). 도구의 es_app 326, osal_task 10, osal_mutex 3 은 기준선에 없다.
- SB 그래프(호출): 모듈을 넘는 관계 7 중 도구와 겹침 5. 기준선만 2: SB 의 ONESUB_TLM -> SBN(구독 보고는 구독 API 구현 안에서 보내져 도구가 사건으로 만들지 않음), TIME 의 ONEHZ_CMD -> SCH_LAB(`#if` 가지). 도구만 451(그중 기준선 API 쌍 꼴 64). 모듈 쌍은 도구 61, 기준선 3, 겹침 3.
- SB 그래프(테이블 표기): 모듈 쌍 50 중 도구와 겹침 48, 기준선만 2(hs->es, hs->tbl), 도구만 13.

## 손 확인 (`handchecks.tsv`)

| 사례 | 판정 |
|---|---|
| CS 의 `CFE_TBL_Share`(이름은 CS.DefTablesTbl 0 행 `SAMPLE_APP.ExampleTable`) | 빠짐. unknown 관계의 후보 28 개에만 sample_app 등록이 있다. 이름이 실행 중에 `CFE_SB_MessageStringGet` 으로 결과 테이블에 옮겨지는 길을 잇지 못한다 |
| TO_LAB 구독 37 개와 발행자(`handcheck_to_lab.tsv`) | 맞음 34, 일부 맞음 1(EVS 긴 이벤트), 빠짐 2(TBL HK 두 개: 간접 호출로만 닿는 처리기) |
| SCH_LAB 일정 테이블의 메시지 ID 와 구독자(`handcheck_sch_lab.tsv`) | 맞음 23/23 |
| HK 요청 사슬(SCH_LAB -> 코어 서비스 SEND_HK) | 맞음 5/5 |
| CS 의 `CFE_ES_GetAppIDByName`(CS.DefAppTbl) | 관계 없음은 맞음. 기본 이미지의 이름이 모두 비었다. 도구의 까닭은 그보다 앞의 복사에서 멈춘 것이다 |
| 한 앱이 만들고 다른 앱이 이름으로 찾는 OS 객체 | time base `cFS-Master`(PSP 가 만듦, SCH_LAB·TIME 이 찾음) 빠짐. HS 가 찾는 코어 주 task 5 개 맞음. CF 의 semaphore 는 이름이 비어 관계 없음이 맞음 |

## 남은 빈 곳

- 행위자 없는 사건 135: 코어 서비스 코드 안으로 따라가지 않음, 간접 호출, PSP 의 `platform` 행위자 없음(design.md 4.1 규칙 2).
- EVS 와 TIME 은 모델에 없다. 이벤트 메시지는 EVS 의 task 로만 잡힌다.
- 실행 중 복사(`CFE_SB_MessageStringGet`), 바이트 산술로 만든 행 포인터, 간접 호출로 넘어온 테이블 묶음은 잇지 못한다(CS).
- 구성 값으로 조건을 평가하지 않는다(design.md 4.1 규칙 4). 예: CS 테이블 행의 `State`, SCH_LAB 의 `PacketRate`.
- 서비스 하나의 상태에 대한 resource_dependency 591 을 호출 지점마다 세는 것이 맞는지 정하지 않았다. 꼴(제공 동작, 상태, 사용 쪽 행위자)로 묶어 세는 것을 검토한다.
