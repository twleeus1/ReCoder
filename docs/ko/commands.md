# 명령 목록

`recoder <명령> …` — 프로젝트 설정(`recoder.toml`)을 현재 폴더에서 위로 올라가며 찾는다(`RECODER_CONFIG` 로 지정 가능).
`cmp`·`lint`(파일 두 개를 직접 주는 꼴)·`contracts`·`scrub-list`·`scrub-check`·`env detect`·`env dockerfile` 은 설정 없이도 돈다.
옵션·입출력 계약(읽는 것·쓰는 것·`--json` 의 result 키·종료 코드)의 전체 표는 argparse 정의에서 자동 생성되는 [../commands.md](../commands.md)(영어)에 있다.
명령 출력은 영어다.

| 명령 | 하는 일 |
|---|---|
| `init` | 상태 DB 를 만들고 패턴 지식을 등록 |
| `env detect <ELF…>` | 원본의 빌드 환경 파악: 컴파일러·배포판 판, 옵션, 경로, 아키텍처, 링크 조건, 빌드 시각, 꼬리 데이터, 정적 라이브러리 판 — 항목마다 확신과 근거 |
| `env dockerfile <ELF>` | detect 결과로 Ubuntu 공식 아카이브 기반 크로스 툴체인 Dockerfile 초안 |
| `env verify <대상…>` | 설정한 툴체인으로 짧은 CU 하나를 컴파일해 `.comment`·producer·속성을 원본과 대조(다르면 종료 코드 4) |
| `scan <대상…>` | 현재 소스로 CU 를 하나씩 컴파일 → functions 표 |
| `todo <대상>` / `fn <대상> <함수>` | 불일치 목록 / 함수의 상태·시도·관련 지식 |
| `run <대상> [함수…]` | 패턴 변형 탐색(병렬 컴파일·채점) |
| `show` / `apply <대상> <함수> <변형>` | 변형 diff 보기 / 검사 문을 거쳐 반영 |
| `apply-patch <대상> <patch\|파일\|폴더> [함수]` | 손으로 고친 것을 같은 문으로 반영(`--dry-run` 은 판정만, `--strict` 는 엄격 방식: `--force` 없음·착시·호출 추가 거부) |
| `rescore`, `verify` | 변형 하나를 다시 채점 / 현재 소스 전체 빌드(사본) |
| `pat`, `log`, `note` | 패턴 지식 조회·추가 / 시도 기록 / 함수 메모·상태 |
| `status [--all]` | 모든 보고 단위 빌드·SHA·등급 기록, 나빠지면 경고(종료 코드 2). 인자 없으면 마지막 기록 |
| `cmp <대상\|원본 ELF> <.o>` / `cmp <단위> [함수…]` | 함수 비교기 fcmp(뒤 꼴은 단위의 빌드 사본 `.o` 전부) |
| `lint <대상\|all> [함수…]` | 의미 대조(동작 차이 후보): 문자열·상수·호출·경로 사실 + **호출 인자·반환값의 출처**(아래 "lint 출력 읽는 법") |
| `audit`, `prov` | 반영 이력 재검사 / 출처 표시(confirmed·bytes-only·unverified) |
| `probe <대상> <함수>` | 분기 확률 진단 + 자연형 후보 |
| `crossport [원천…]` | 한 대상에서 맞춘 변경을 같은 묶음의 다른 대상에 시험(코드 단계 + 줄 표만 다른 함수에 다른 판의 줄 배치를 시험하는 줄 표 단계) |
| `export`, `import` | 상태 스냅샷 |
| `scrub-list`, `scrub-check` | 금지어 목록 만들기 / 공개 전 점검(금지어가 있으면 종료 코드 3) |
| `contracts`, `selftest` | 명령·계약 문서 생성 / 자체 테스트(공개 fixture·예제 프로젝트·MCP 포함) |
| `pat search <낱말…>` | 패턴 지식 찾기(프로젝트 없이도 됨) |
| `mcp` | MCP 서버(stdio): status · fcmp · lint · search_patterns · env_detect · probe · submit_patch |

공통 옵션: `--json`(JSON 문서 하나: `schema, command, argv, target, ok, exit, result, evidence, limitations, versions`), `--no-evidence`.

## lint 출력 읽는 법
함수마다 `[가장 높은 등급] 이름  fcmp 등급  원본/재빌드 크기` 한 줄, 그 아래 범주마다 `등급 범주  original only: … | rebuilt only: …`.
A 확실 · B 가능성 높음 · C 참고. 반영 경로의 의미 검사와 audit 는 A·B 항목만 센다. 범주 전체와 규칙은 [manual.md](manual.md) 5절.

값 출처 범주(lint v7 — 호출이 받는 인자 워드와 반환 레지스터의 값을 복사·스필·합류를 거슬러 따라가 "무엇이 만든 값인가"를 견준다):

| 보고 꼴 | 뜻 |
|---|---|
| `B argument source  original only: f(arg0='fmt %d') arg1=0 \| rebuilt only: f(arg0='fmt %d') arg1=[+0x4]` | 그 형식 문자열로 부르는 `f` 호출의 둘째 워드가 원본은 0, 재빌드는 멤버 적재값. 괄호 없이 `f arg1=…` 이면 그 대상의 모든 호출을 합쳐 본 것 |
| `B return value source  original only: r0=find() \| rebuilt only: r0=argument r0` | 반환값의 출처가 다름(r0, 두 워드 값이면 r1 도, hard-float 실수 반환이면 d0) |
| `B return value undefined  original only: d0 after log()` | 원본은 그 경로에서 값을 정하지 않고 돌아감(값 없는 `return;`·함수 끝 낙하). `r0 left over (computed)` 는 임시값이 남은 것 |
| `C float constant as integer  original only: 0.0` | 한쪽은 실수 상수로, 다른 쪽은 정수 워드로 가진 같은 값(0.0 은 항상) — 코드 꼴 차 |

출처 표기: `0`·`'글'`·`이름+8`(상수·문자열·전역 주소) · `f()`(호출 결과, `high word` 는 r1) · `argument r1`(진입 인자, `+24` 는 오프셋) ·
`[이름+4]`·`[+0x10]`·`[stack]`·`[?]`(전역·멤버·스택·따라가지 못한 포인터에서 적재) · `computed`(계산값) · `&local` · `not set`.
비교 분기로 값이 정해진 경로에서는 그 상수로 읽는다(`bl f ; subs r3, r0, #0 ; bne …` 뒤의 r3 는 `0`).
