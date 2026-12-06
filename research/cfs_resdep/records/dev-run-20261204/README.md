# 개발 대상 실행 기록 2026-12-04 — 후속 개발과 검토 반영 뒤

`tool/scripts/run_dev.sh --records records/dev-run-20261204` 가 쓴 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/final`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 같은 코드로 다른 출력 디렉터리에 한 번 더 돌려 사건·관계 파일이 바이트까지 같은 것을 확인했다(달라지는 것은 출력 경로와 시간이 든 파일뿐이다).

앞 기록(`../dev-run-20261203b/`)과 견준다. 앞 기록의 출력은 `ba3e936` 의 추출기를 새로 빌드해 같은 입력으로 다시 돌린 사건·관계 파일과 바이트까지 같다. 앞 기록의 추출기가 낡았다는 의심이 있어 확인했고, 달라진 것은 facts 한 개(`psp-pc-linux-shared`, 조건 피연산자 둘)뿐이며 사건과 관계는 하나도 바뀌지 않는다. 그래서 아래 "전" 수는 그대로 쓴다.

## 그대로인 것

- 풀지 못한 키 188.
- 앱-앱 의존 84 행(연결 42, 앱 쌍 28)과 그 상태(켜짐 34, 조건 없음 50).
- 관계의 association 781, unknown 126. 꺼진 관계 276, 일부 행만 2.
- 구성 조건 없음 사건 1548 과 그 가운데 평가하지 못한 조건이 있는 것의 나눔(`events_ungated_unevaluated.tsv`).
- 기준선의 수(`baselines.tsv`).

## 달라진 것

- **사건 1692 → 1706, 관계 1727 → 1733.** 사건 14 개는 SBN 의 이름 후보가 늘어난 것이다. 관계 6 개는 플랫폼의 것이다. 앞의 사건 둘은 행위자가 없는 라이브러리 사건이었으나 플랫폼 사건이 되었다(층 `platform` 2).
- **SBN 설정 테이블을 읽는다.** SBN 의 판단 못 함 8 사건이 꺼짐 19, 켜짐 3 으로 갈렸다(같은 호출의 이름 후보를 포함한 수). 켜짐 관계 5 개(`sbn_app.c:805` 의 배경 수신 호출)가 더해졌고 판단 못 함 관계는 7 → 2(MD)다.
- **플랫폼 관계 6 개.** 기본 PSP 모듈 목록에서 읽은 초기화 함수가 `cFS-Master` 시간 기준과 `DriverMutex-01` 을 만든다. 시간 기준 4 행(SCH_LAB, CFE_TIME)은 `must`, 뮤텍스 2 행(HS)은 `may` 이고 모두 `resource_dependency` 다. 층은 `other` 6 이다. 시간 기준 2 행은 제공이 앱이 뜨기 전이라는 검사(`provider_runs_before_consumer`, `docs/design.md` 4.1 절)로 `required_candidate` 에서 내려왔다. 이 검사는 시작 함수의 두 호출(모듈 초기화, 주 함수)이 조건 없이 실행된다는 가정에 기대며, facts 에는 그 기록이 없어 도구가 검사하지 못한다(소스로 확인, 가정 셋은 `contexts.json` 의 `platform_start_order.assumed`). 이 검사의 까닭이 `not_required_because` 에 6 번 나온다. 기준선과의 비교(`compare.tsv`)에서 `osal_timebase` 의 두 조회 관계를 두 도구가 같이 찾는다.
- **길이 제한 문자열 복사.** `CFE_SB_MessageStringGet` 의 복사를 값 해소가 읽는다(`buffer_transforms`, 모델 `sb.yaml` 의 sha256 이 다르다). 풀지 못한 키의 수는 그대로이고 까닭의 글귀가 바뀐다(`unresolved.tsv` 의 `cs#14` 8·8 이 없어지고 메시지 수신 내용 11·1 이 생긴다). 쓰기가 facts 에 없는 경우는 보지 못한다(`docs/design.md` 3.4 절, 3.10 절 "알려진 빈 곳").
- **0 으로 채운 테이블.** 기본 이미지에서 전부 0 인 CS 앱 테이블의 객체가 facts 에 나온다(`unresolved.tsv` 에서 "object CS_AppTable ... not in the facts" 8 이 없어졌다).
- 추출기의 `max_depth` 한계(8)에 닿는 수가 91 → 101 이다(`bounds.tsv`). 까닭은 확인하지 않았다.
- 같은 행위자 안의 부산물 행(`same_actor.jsonl`)은 955 → 962 이다. 늘어난 7 은 모두 SBN 의 `resource_dependency`(21 → 28)이고 `required_candidate` 215 는 그대로다.
- **unprovided 86 → 90.** `no_provider` 36 은 그대로, `providers_without_actor` 50 → 44, 새 갈래 `providers_off` 10(제공자가 모두 행위자가 있고 꺼진 것).
- 등급 검사의 까닭: `provider_runs_before_consumer` 6(새 것), `consumer_callers_not_seen` 135 → 139. 같은 행위자 안의 부산물 행의 등급은 그대로다.
- 구성 조건별 판정: 켜짐 82 → 85, 꺼짐 50 → 69, 판단 못 함 10 → 2 (사건). 켜짐 258 → 263, 판단 못 함 7 → 2, 조건 없음 1184 → 1190 (관계). 설정 조건의 판정은 holds 7, fails 24, some 6, undecided 10 이다(`guards.tsv`).
- 변형 실행(`variant_indirect`): 사건 1697 → 1711, 관계 1791 → 1797.
- 시험: 실행 222 → 252, 건너뜀 1(`tests.tsv`: 추출기 28, resdep 200, 기준선 23, facts 형식 1). 채점기 시험 19 개는 `eval/` 에서 따로 돌린다.
- 매개변수에 `psp_base_modules` 가 더해졌다(`params.json`).

## 읽을 때 알아야 할 것

- **켜짐 263 개 관계는 모두 한쪽만 확인된 것이다.** 188 개는 제공 쪽이 켜짐이고 사용 쪽에 구성 조건이 없다. 75 개는 그 반대다(제공 쪽이 구성 조건 없음 72, 제공 사건이 없음 3). 양쪽이 다 켜짐인 관계는 0 이다. 앞 기록의 258 에서 5 가 늘어난 것은 SBN 의 호출 하나가 켜짐이 된 것이다.
- 켜짐은 호출 여섯에서 온다. DS 의 구독·해지 둘(`ds_table.c:883`, `:915`)이 관계 165 개, SCH_LAB 이 88 개, HS 가 5 개, SBN 의 `sbn_app.c:805` 가 5 개다.
- 구성 조건이 있는 사건 158 개 가운데 67 개는 수를 센 가정 규칙 하나 이상에 기댄다(`events_gated_rules.tsv`).
- 호출한 쪽을 다 알지 못하는 것: 함수 85, 효과 257, 사건 332(진입 함수 안의 것 포함). 사건은 앞 기록보다 7 늘었다(SBN 의 새 사건이 함수 포인터로 불리는 처리기 안에 있다).
- **행위자가 없는 사건이 133 개 남는다.** 플랫폼이 덮는 것은 `CFE_PSP_BASE_MODULE_LIST` 8 행의 `Init` 뿐이다(`actor_kind` 가 `platform` 인 사건 2).
- 플랫폼 → HS 의 뮤텍스 2 행은 이 빌드에서 일어나지 않는다(`DeviceMutex` 를 채우는 모듈이 없다). 도구는 이를 판정하지 못해 `may` 와 평가하지 못한 조건 1 개로 남긴다(`records/cs-followup-20261204/README.md`).
- 초기값의 채움 필드는 선두 구조체만 보정한다. `HS_MsgActs_Tbl` 에는 `undef` 필드가 16 개 남는다(`STATUS.md` 다음 8).
- 손 확인은 이 실행에 대해 새로 하지 않았다. 앞 실행과 같은 부분은 기계로 견준 것이다.

## 못 한 것

- CS: 테이블 쪽 호출 다섯은 경로마다 따로 판정해야 하고, 앱 쪽 셋은 꺼짐인데 구성 조건 없음으로 나온다(`docs/design.md` 3.10 절 "알려진 빈 곳"). 등록 → 공유 관계 한 건은 아직 못 찾는다(`records/cs-followup-20261204/`).
- `CFE_SB_IsValidMsgId` 로 거르는 조건 14 개(`guards.tsv` 에 `return value of CFE_SB_IsValidMsgId` 14).
- MD 의 판단 못 함 2 사건.
- 제공 쪽이 꺼진 것을 등급과 `other_providers` 에는 쓰지 않는다. `checks.providers_off` 로 옆에 적기만 한다.
