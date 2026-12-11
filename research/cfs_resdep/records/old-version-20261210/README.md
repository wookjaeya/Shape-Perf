# 옛 버전 사례: cFE 6.4.1 (2026-12-10)

PI 가 2026-12-10 에 다시 열었다("시간도 남는데 구버전 오류도 돌려보자"). 2026-12-08 에는 하지 않기로 했던 모델 확장 단계 4 다. 대상은 `targets/cfe-6.4.1-pc-linux-cpu1`(cFE 6.4.1 OSS 릴리스, OSAL 4.1.1, pc-linux PSP, cpu1, 32 비트)이다.

## 어떻게 했나

- 도구의 규칙은 바꾸지 않았다. 바꾼 것은 버전마다 다른 셋이다.
  - API 모델: `model/cfe-6.4.1/`.
  - 대상 설명의 매개변수: 코어 기동표, task 진입 함수 없음, PSP 기본 모듈 목록 없음.
  - 6.4.1 의 make 빌드에서 bitcode 를 만드는 스크립트: `tool/scripts/build_bitcode_make.py`.
- 모델은 v7.0.1 모델을 한 규칙으로 옮겼다. 규칙은 다음과 같다.
  - 같은 자원 유형과 상태를 둔다.
  - API 는 같은 이름, 없으면 같은 일을 하는 6.4.1 이름으로 옮기고, 그것도 없으면 뺀다.
  - 모든 필드를 6.4.1 구현에서 다시 읽고, 근거 줄은 6.4.1 의 것을 단다.
- 옮긴 판독자 넷(es, sb, tbl, osal·evs·time·libc)은 사례 문서와 사례의 줄을 보지 않았다.
- 통합에서 lead 가 정한 것:
  - 모든 파일에 `meta.bundle` 을 둔다.
  - 다섯 찍기 함수를 모두 둔다. 6.4.1 에는 `OS_PRINTF` 가 없어 검사기가 가변 인자 원형을 받는다.
  - `sb.yaml` 의 `message_size` 를 뺀다. v7.0.1 항목이 기대는 크기 위치 매크로와 크기 거절이 6.4.1 에 없다.
  - 검사기가 형 변환이 앞에 붙은 TBL 상태 코드를 읽게 한다.
- 두 검사(`check_model.py`, `resdep model check`)는 오류 0 이다. 옮긴 수와 빠진 것, 버전 차이는 각 모델 파일의 머리 주석에 있다.
  - es: API 15/20. 시스템 상태가 없고 기동 동기점 하나뿐이다.
  - sb: API 15. 이름이 바뀐 것 6(`CFE_SB_SendMsg`, `RcvMsg`, `InitMsg` 등), 뺀 것 1, 더한 것 2.
  - tbl: API 15/15.
  - osal: API 30/34. 시간 기준이 없다.
- 실행은 한 번이다. 추출기와 Pass 4·5 를 돌렸다. 대상 설명의 근거 줄을 고친 뒤 Pass 4·5 를 다시 돌려 출력이 같음을 확인했다.

## 결과

| 사례 | 기대(`docs/case_tool_status.md`) | 6.4.1 의 출력 | 판정 |
|---|---|---|---|
| C3 | SB 와 EVS 가 자기 ID 를 정하는 초기화 → TIME 주 task 의 `CFE_SB_CreatePipe`(`cfe_time_task.c:308`) 안의 이벤트 | `model:sb_task_init` → `time#8+also1`(`cfe_time_task.c:308`, `CFE_TIME:main`). `sb_service`, 상태 `app_id_set`, `evs_registered`. resource_dependency, core-core, `may_run_before`, not_required_because `unmet_pre_tolerated`, `consumer_callers_not_seen` | 일부 찾음. SB 쪽은 나온다. EVS 가 자기 ID 를 정한 상태는 두 버전 모델 모두에 없다 |
| C5 | ES 의 앱 생성(`cfe_es_apps.c:649`) → 새 앱 task 의 `CFE_ES_GetAppID`(`cfe_es_api.c:861`) | 코어 앱의 같은 꼴만 나온다. `core:CFE_*:es_core_start` → 그 코어 task 의 `CFE_ES_GetAppID` 7 행(`es_app`/`registered`, resource_dependency). 시작 스크립트 앱(SAMPLE_APP 등)은 `GetAppID` 를 직접 부르지 않고 API 안에서 부른다(`CFE_SB_CreatePipe` 안 `cfe_sb_api.c:224` 등). 그 호출은 부른 앱의 task 로 잡히지 않는다(행위자 없음, "callers in other modules are not followed") | 비슷한 꼴만. 앱 쪽은 못 찾음. ES 안의 창(task 가 기록이 다 차기 전에 돈다)은 v7.0.1 처럼 보이지 않는다 |
| E11 | TIME 과 ES 의 초기화가 둔 값 → 플랫폼 타이머 신호 처리기가 부르는 TIME 의 1 Hz 함수(`cfe_time_tone.c:1168`, `:1271`) | `time#29`(`OS_BinSemGive`, `cfe_time_tone.c:1271`, 키 `TIME_1HZ_SEM` must)는 나오나 행위자가 없다. PSP 가 `sigaction(SIGALRM)` 으로 거는 `CFE_PSP_TimerHandler`(`cfe_psp_start.c:281-282`, `:436-441`)가 `CFE_TIME_Local1HzISR` 를 부른다. 신호 처리기는 도구의 실행 문맥이 아니다. 같은 세마포어의 TIME 안 관계(생성 → task 의 Take)는 same_actor 에만 있다 | 못 찾음. 원인은 신호 처리기를 문맥으로 보지 않는 것(모델 확장 단계 3 의 "콜백·신호 처리기", 하지 않음) |

`case_rows.tsv` 에 사례별 행이, `case_events.tsv` 에 핵심 사건이 있다.

## 수

`counts.json`. 사건 579(행위자 없음 142), 관계 341(resource_dependency 180, association 90, unknown 71), same_actor 133, unprovided 107.

층별 resource_dependency 는 core-core 79, core-app 97, app-app 4 다. 6.4.1 의 기본 빌드는 앱이 다섯뿐이다(sample_app, sample_lib, ci_lab, to_lab, sch_lab).

## 6.4.1 에서 드러난 것(도구는 그대로)

- 코어 API 안의 호출은 부른 앱으로 잡히지 않는다. v7.0.1 에서도 같은 한계다(`docs/case_tool_status.md` 의 (라)). 6.4.1 은 앱이 `GetAppID` 같은 조회를 API 안에서만 하므로 이 한계가 더 크게 드러난다.
- ES 의 기동은 코어 task 를 띄우고 기다리지 않는다(`next_after: created`). 그래서 core-core 관계의 순서는 `may_run_before` 로 나온다.
- 명령 코드: 6.4.1 의 `CFE_SB_GetCmdCode` 는 코드를 인자에 쓰지 않고 반환한다. 모델의 `read_by` 가 가리킬 인자가 없어 trigger 사건의 코드를 읽지 못한다. 코드를 모르면 어떤 코드로도 볼 수 있으므로 쌍을 빼지 않는다.

## 논문에서의 쓰임(PI, 2026-12-10)

용어는 `docs/terminology.md` 를 따른다. 괄호 안 `코드` 는 도구의 내부 이름이다.

- 자리: 결과 장의 마지막 소절 「과거 릴리스에서의 적용 결과」.
  - 질문: 다른 버전에도 같은 추론 규칙을 적용할 수 있는가, 알려진 사례(known cases)의 어디까지 자동으로 연결되는가.
  - RQ3(C1, 같은 빌드에서 구성을 바꾼 변형)와는 다른 질문이다.
- 대상 표기: cFE 6.4.1, OSAL 4.1.1, 32 비트 pc-linux, CPU1.
- 구분해서 쓴다.
  - 재사용한 것: 의존을 판정하는 공통 추론 규칙.
  - 버전마다 다시 확인한 것: 그 규칙에 들어가는 API 모델(자원 상태의 전제와 결과), 기동 매개변수, 빌드에서 bitcode 를 얻는 절차.
- 실험 설계에는 한 문단을 쓴다. C3·C5·E11 이 보고된 당시 구현에서 출력을 원 사례와 대조하려고 6.4.1 을 골랐다. 알려진 사례를 대상으로 했다는 것과 공통 규칙을 유지했다는 것을 함께 밝힌다.
- 사례의 역할(비율로 요약하지 않는다):
  - C3: 본문 대표 사례(representative case).
    - 한 연산(TIME 의 `CFE_SB_CreatePipe`)이 필요로 하는 코어 서비스의 자원 상태를 보인다.
    - 연결한 부분(SB 의 초기화 상태)과 남은 부분(EVS 자신의 ID 초기화 상태, 모델에 없음)을 한 그림에 표시한다.
    - 그림에 넣을 사실 1: 두 연산은 순서 비보장(unordered, `may_run_before`)이다. 6.4.1 의 ES 는 코어 task 를 띄우고 기다리지 않는다.
    - 그림에 넣을 사실 2: 소비 연산은 허용 연산(tolerant operation, `unmet_pre_tolerated`)이다. SB 초기화 전에는 SB 의 앱 ID 가 정적 초기값 0 이라 이벤트가 앱 0 의 것으로 나간다(`model/cfe-6.4.1/sb.yaml` 머리 주석). 그래서 정의상 필요하지 않은 의존이다(허용 연산).
    - 함께 적을 것: 허용된 결과(앱 0 의 이벤트) 자체가 원 사례의 결함이었다. 필요성 판정이 실패의 내용을 보지 않는다는 한계(`docs/limitations.md` 7 절)의 예다.
  - C5: 연산의 호출 지점과, 그 연산이 귀속되는 앱·서비스(호출 문맥)를 나눠야 하는 까닭을 보인다. 코어 task 의 7 행은 비슷한 코어 서비스 사이 의존일 뿐이다. 원 사례의 앱 쪽 의존이나 ES 안의 순서 결함을 찾은 수로 세지 않는다.
  - E11: 식별자(`TIME_1HZ_SEM`)와 연산(`OS_BinSemGive`)을 알아도 실행 문맥(플랫폼의 타이머 신호 처리기)을 표현하지 못하면 의존의 제공자 쪽이 서지 않는 경우다. "실행 문맥 모델의 한계"의 구체적인 뜻이다.
- 수: 자원 의존 180(코어 서비스–코어 서비스 79, 코어 서비스–앱 97, 앱–앱 4)은 실험 규모를 말하는 한 문장으로만 쓴다. 하나씩 판독하지 않았으므로 "새로 확인한 의존성 180 개"로 쓰지 않는다.
- 논의: C5 와 E11 을 함께 해석한다.
  - C5 는 호출한 앱(호출 문맥)을, E11 은 호출을 일으킨 신호 처리기(비동기 실행 문맥)를 잃었다.
  - 둘 다 API 호출은 코드에 있다. 그러나 그 연산이 어느 앱·서비스에 귀속되는지 정하지 못해 의존이 완성되지 않았다(귀속되지 않은 연산).
  - 다음 버전의 분석에서 모듈 사이 호출 문맥과 비동기 실행 문맥을 보강할 까닭이다(`docs/limitations.md` 1, 3 절).
- 주장의 범위: 단일 옛 릴리스 빌드의 사례 대조다. 버전 전반의 정확도나 결함 검출 성능으로 넓히지 않는다.

## 재현

```sh
python3 tool/scripts/build_bitcode_make.py --target-yaml targets/cfe-6.4.1-pc-linux-cpu1/target.yaml \
    --cfs <6.4.1 release tree> --compile-db <compile database of the make build> \
    --out $RESDEP_WORK/targets/cfe-6.4.1-pc-linux-cpu1
(cd tool && python3 -m resdep model apis ../model/cfe-6.4.1 -o $OUT/apis.json)
python3 tool/tests/extract/run_target.py --extract $RESDEP_WORK/build/extract/resdep-extract \
    --target $RESDEP_WORK/targets/cfe-6.4.1-pc-linux-cpu1 --apis $OUT/apis.json --out $OUT/facts \
    --startup targets/cfe-6.4.1-pc-linux-cpu1/cfe_es_startup.scr -- --indirect-target-rule exact \
    --member-extent-unsummarised not_applied
(cd tool && python3 -m resdep resolve --model ../model/cfe-6.4.1 --facts $OUT/facts \
    --modules $RESDEP_WORK/targets/cfe-6.4.1-pc-linux-cpu1/modules.json \
    --startup ../targets/cfe-6.4.1-pc-linux-cpu1/cfe_es_startup.scr -o $OUT/pipeline \
    --param <each analysis_params entry of the target description as NAME=JSON>)
(cd tool && python3 -m resdep infer --model ../model/cfe-6.4.1 --events $OUT/pipeline/events.jsonl -o $OUT/pipeline)
```

`sha256.tsv` 는 출력의 해시이고, `modules.sha256` 은 모듈 bitcode 의 해시다.
