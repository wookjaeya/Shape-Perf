# CS 테이블 공유 키 검출 1단계 기록 2026-12-04

`tool/scripts/run_dev.sh --records records/cs-detect-20261204` 가 쓴 요약이다. 전체 출력은 저장소 밖(`$RESDEP_WORK/run/final`)에 있고 같은 명령으로 다시 만든다. 출력 파일의 sha256 은 `sha256.tsv` 에 있다. 같은 코드로 다른 출력 디렉터리에 한 번 더 돌려 facts·사건·관계 파일이 바이트까지 같은 것을 확인했다(달라지는 것은 기준선 요약 셋의 `elapsed_s` 뿐이다). 간접 호출 규칙을 `module` 로 바꾼 실행도 사건·관계가 바이트까지 같다.

앞 기록(`../dev-run-20261204/`)과 견준다.

## 목표와 결과

목표는 CS 의 공유 호출(`cs_compute.c:222`, `cs#45`)의 키에 SAMPLE_APP 의 테이블 이름이 나오고, SAMPLE_APP 의 등록(`sample_app.c:188`)과 잇는 관계가 생기는 것이었다(근거 사슬은 `../cs-followup-20261204/source-witness.md`).

- **이루지 못했다.** `cs#45` 는 `unknown` 이고 관계가 없다. 채점기(`eval/score_relations.py`, `../cs-followup-20261204/annotations.jsonl`)는 거짓 음성 1, 사건 없는 주석 1 이다.
- 막는 것은 갱신 콜백을 부르는 간접 호출 `cs_table_processing.c:252`(`tw->UpdateHandler(tw)`)이 묶이지 않는 것이다. 처리기의 주소가 담긴 정적 초기값 표가 `cs_init.c:202` 에서 외부 연결 전역 `CS_AppData.Tbl` 로 통째 복사되고, `CFE_MSG_Init` 이 같은 전역 안의 `HkPacket` 주소를 받는다(`cs_init.c:45`). 도구는 이것을 "주소가 모듈 밖으로 샐 수 있다"로 보고 묶지 않는다.
- 이룬 것: `cs#4`·`cs#5`·`cs#10`·`cs#12`·`cs#14` 의 키가 정의 테이블 이름(`CS.Def*Tbl`)에서 결과 테이블 이름(`CS.Res*Tbl`)으로 바뀌었다. `cs_init.c:202` 의 행 복사에서 필드 거리를 잃던 결함을 고친 결과이고, `cs_table_processing.c:786` 이 `tw->ResTableName` 을 등록하는 것과 맞는다.

검토 중간에 주소가 새는 것을 덜 보던 판정으로는 `module` 규칙에서 위 목표가 모두 이루어졌으나, 그 판정은 건전하지 않아 고쳤다(`docs/design.md` 3.12 절). 그때 앱 조회 셋(`cs#46`–`cs#48`)이 없는 이름 `SAMPLE_APP.ExampleT` 를 `may` 로 얻은 것도 확인했다(`docs/design.md` "알려진 빈 곳"의 행 고정).

## 그대로인 것

- 사건 1706, 관계 1733(association 781, resource_dependency 826, unknown 126, required_candidate 0). 관계는 더해지거나 빠진 것이 없다.
- 풀지 못한 키 188, unprovided 90.
- 구성 조건 판정(켜짐 85, 꺼짐 69, 일부 2, 판단 못 함 2, 조건 없음 1548).

## 달라진 것

- **사건 151 개가 바뀌었다.** 키가 바뀐 것은 CS 다섯(위)뿐이다.
  - CS 74: 위 다섯의 키. `cs#6`–`cs#9`·`cs#11`·`cs#13`·`cs#15`·`cs#40` 은 키가 같고 출처가 `initializer` 에서 `constant` 로 바뀌며 `key_rows` 를 잃는다(`events.by_source` 의 `initializer` 16 → 0, `constant` 606 → 622). `cs#16`·`cs#24`·`cs#44`·`cs#49`·`cs#52` 는 조건만, `cs#41`–`cs#48` 은 까닭만 바뀐다.
  - DS 33(`ds_cmds.c:1310` 의 MsgId 구조체 복사), TO_LAB 37(`ActiveSubs[N] = Stream`), SC 3(`sc_loads.c:691` 의 복사): 조건이나 풀지 못한 부분의 까닭만 바뀐다.
  - TBL 2: 포인터 `phi` 의 NULL 대안을 버린다. 까닭만 바뀐다.
  - OSAL 1(`osal#3`, `osapi-time.c:466`), SBN 1(`sbn#61`, `sbn_subs.c:687`): 까닭만 바뀐다. 추출기 깊이 한계(`max_depth`)에 닿는 수가 101 → 125 인 것은 이 두 호출이다. OSAL 의 `OS_TimeBaseDelete` 인자가 토큰 복사(`osapi-idmap.c:1232`)를 따라 12 → 76, SBN 의 `CFE_SB_UnsubscribeLocal` 인자가 자기 자리 이동 복사(`sbn_subs.c:294`)를 순환 값으로 받아 64 → 36 이다. ES 는 시작 매개변수 복사가 정확해져 25 → 13 이다.
- 관계 11 개는 `why_unknown` 글귀만 바뀐다.
- 같은 행위자 안의 부산물 행 962 → 854. 행 단위로 견주면 `CS.Def*` 를 담은 행 224 가 빠지고 116 이 생겼다(`CS.Def*` 80, `CS.Res*` 36).
- `unresolved.tsv`: 결과 테이블 넷이 "no default table image named CS.Res*Tbl" 로 8 개씩 나온다. 결과 테이블은 기본 이미지가 없고, 프로그램이 채우는 쓰기(`tw->ResAddr` 를 거침)를 facts 에서 찾지 못해 "프로그램 쓰기를 내용으로" 규칙이 적용되지 않는다(`run.json` 의 `stats.tables_without_default_image_filled_by_program` 0).
- 간접 호출(`extract_run.json` 의 `rule_counts`): 93 곳, 묶음 0. 묶지 못한 까닭은 값이 함수가 아님 61, 다른 모듈의 호출자 30, 범위를 모르는 쓰기 10, 묶을 수 있는 대상이 없음 6(한 곳에 여럿일 수 있음). 주소가 샘 18, 묶지 않은 호출이 닿음 2, 정의가 없는 대상 4. 행 복사에서 필드 거리를 잃은 것 2(SC).
- 가정 기록: `run.json` 의 `assumptions` 와 보고서의 "Assumptions" 절에 "테이블 내용은 기본 이미지"를 적는다. 다른 적재 경로(`CFE_TBL_Load` 의 주소 적재) 증거가 붙은 사건은 0 이다(키를 이미지에서 읽는 CS 사건이 없으므로).
- 모델 `tbl.yaml` 에 `CFE_TBL_Load` 의 적재 출처 값(`file` 0, `address` 1, `cfe_tbl_api_typedefs.h:84-98`)이 더해졌다. 매개변수에 `indirect_target_rule`(`exact`)과 `load_source_type_whats` 가 더해졌다(`params.json`).
- 시험: 실행 252 → 267, 건너뜀 1(추출기 34, resdep 209, 기준선 23, facts 형식 1).

## 다음 단계로 정한 것

주소가 새는지의 판정을 넓힌다. 빌드 전체에서 다른 모듈이 참조하지 않는 외부 심볼은 내부로 보고(해소기가 매개변수에 이미 쓰는 닫힌 세계와 같다), 멤버의 주소를 넘긴 호출은 그 멤버에만 닿는다고 가정한다(가정으로 기록). 이 가정을 켜기 전에 받는 쪽이 고르는 콜백의 행 고정을 먼저 구현한다.
