---
name: recoder-round-loop
description: 바이트 일치 복원 라운드의 표준 순서 — 기준선 확인, 대상 고르기, 탐색·진단·이식, 반영, 다시 기준선. 라운드를 시작하거나 다음 할 일을 정할 때 읽는다.
---
# 복원 라운드 순서

0. **환경 확인(처음 한 번)** — `recoder env detect <원본>` 으로 컴파일러·옵션·링크 조건을 뽑고, 설정을 만든 뒤 `recoder env verify <대상>` 으로 툴체인이 원본과 같은 `.comment`·producer·속성을 내는지 본다. 컴파일러가 다르면 그 뒤의 모든 탐색이 헛돈다.
1. **기준선** — `recoder status` 로 마지막 기록을 본다. 라운드 처음과 끝에는 `recoder status --all` (모든 보고 단위를 사본에서 빌드). 경고(종료 코드 2)가 나오면 먼저 그 원인을 본다. 이미 원본과 같아진 단위(`done`)의 SHA 일치는 항상 유지돼야 한다.
2. **대상·함수 고르기** — `recoder todo <대상>` (diff 줄 수 작은 것부터), `recoder fn <대상> <함수>` 로 시도 이력·관련 지식·검토 문서 줄 확인. 소스가 바뀐 뒤에는 `recoder scan <대상>`.
3. **싼 것부터 자동으로**
   - `recoder crossport <원천>` — 다른 판에서 이미 맞춘 형태가 있으면 그대로 옮겨 본다(가장 싸다).
   - `recoder run <대상> <함수>` — 알려진 패턴 변형 전부.
   - `recoder probe <대상> <함수>` — 블록 배치·분기 방향이 다르면 분기 확률 진단.
   - `recoder lint <대상> <함수>` — 바이트가 안 맞는 함수의 의미 차이 후보(문자열·상수·호출이 원본과 다른지)부터 없앤다.
     `argument source`·`return value source`·`return value undefined`(B)는 **값의 출처**가 다르다는 뜻이다: 원본은 상수 0 인데 복원은 변수를 넘김,
     원본은 호출 결과를 돌려주는데 복원은 버퍼 시작을 돌려줌, 원본은 그 경로에서 값 없이 돌아감(`return;`·끝 낙하). 항목에 적힌 호출(형식 문자열)·
     레지스터로 원본 디스어셈블리의 그 자리를 확인하고 소스를 원본 쪽으로 고친다 — 바이트 차이의 원인인 경우가 많다. 읽는 법: `docs/ko/commands.md`.
4. **반영** — `recoder-apply-workflow` 대로 `recoder apply` / `recoder apply-patch` 로만. [apply-only]
5. **기록** — 손으로 한 시도는 `recoder log <대상> <함수> <이름> --result worse --note …`, 알게 된 것은 `recoder note`. 근거 있는 가설을 정해진 횟수(예: 10회) 시도해도 안 풀리면 검토 문서(`review_doc`)에 `[<tag>:<대상>:<함수>]` 꼬리표로 대상·증상·시도한 가설·재현 방법을 적고 다음으로 넘어간다. [ten-failures]
6. **마무리** — `recoder status --all` 로 나빠진 것이 없는지, `recoder audit` 로 의미가 멀어진 반영이 없는지 확인. 보고 전에 자신이 띄운 백그라운드 명령을 모두 끝낸다. [background-cleanup]

판정 용어: match(바이트 일치) · align(정렬·패딩만 다름 — 고칠 것 없음) · diff · renum(클론 번호만 다름) · foreign(약한 심볼의 다른 CU 사본) · illusory(CU 일치만 늘고 건드린 함수는 안 맞음 — 후보에서 뺀다).
