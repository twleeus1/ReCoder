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
| `lint <대상\|all> [함수…]` | 의미 대조(동작 차이 후보) |
| `audit`, `prov` | 반영 이력 재검사 / 출처 표시(confirmed·bytes-only·unverified) |
| `probe <대상> <함수>` | 분기 확률 진단 + 자연형 후보 |
| `crossport [원천…]` | 한 대상에서 맞춘 변경을 같은 묶음의 다른 대상에 시험 |
| `export`, `import` | 상태 스냅샷 |
| `scrub-list`, `scrub-check` | 금지어 목록 만들기 / 공개 전 점검(금지어가 있으면 종료 코드 3) |
| `contracts`, `selftest` | 명령·계약 문서 생성 / 자체 테스트(공개 fixture·예제 프로젝트·MCP 포함) |
| `pat search <낱말…>` | 패턴 지식 찾기(프로젝트 없이도 됨) |
| `mcp` | MCP 서버(stdio): status · fcmp · lint · search_patterns · env_detect · probe · submit_patch |

공통 옵션: `--json`(JSON 문서 하나: `schema, command, argv, target, ok, exit, result, evidence, limitations, versions`), `--no-evidence`.
