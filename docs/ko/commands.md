# 명령 목록

`recoder <명령> …` — 프로젝트 설정(`recoder.toml`)을 현재 폴더에서 위로 올라가며 찾는다(`RECODER_CONFIG` 로 지정 가능).
`cmp`·`lint`·`exec`(파일 두 개를 직접 주는 꼴)·`contracts`·`scrub-list`·`scrub-check`·`env detect`·`env dockerfile` 은 설정 없이도 돈다.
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
| `apply-patch <대상> <patch\|파일\|폴더> [함수]` | 손으로 고친 것을 같은 문으로 반영(`--dry-run` 은 판정만, `--strict` 는 엄격 방식: `--force` 없음·착시·호출 추가 거부). 전후 전체 빌드에서 모든 함수의 줄 행을 견줘 고친 함수는 요약, **건드리지 않은 함수의 행이 바뀌면 경고**, 줄 고정 자리까지 살아 있는 `#line` 은 빌드의 줄 행으로 판정해 원본과 어긋나거나 판정할 수 없을 때 경고(원본과 같으면 `note:` — 의도한 번호 바꿈), **디버그 스코프(인라인 호출 줄·렉시컬 블록)가 원본에서 멀어진 함수도 경고**(모두 거부 아님 — 설명서 "반영 문"). 수정본 파일은 원래 소스 파일 이름이어야 하고, 다른 이름이면 `--as <소스 파일>` — 아니면 `name-mismatch`(가장 비슷한 파일을 알려 줌) **순서·이름 줄**: 링크본 함수 배출 순서 줄(`function order of the linked file: A -> B`)은 변화가 없어도 늘 나온다(`0 -> 0, in the order of the original`) — 링커가 만든 stub(`__f_from_thumb`·veneer)은 함수와 따로 세고(소스로 못 옮김) 관문에 안 건다. 번호 심볼 이름(`CSWTCH.N`·정적 지역·클론)이 원본과 다르면 `numbered symbol names … A -> B` 줄. `--exec` 이 세계 수를 못 채우면 `f 412 of 500 worlds: the time limit of 60 s …` — 함수당 시간 상한이 유일한 원인이며 `--exec-time S`(0 = 없음)로 바꾼다. |
| `rescore`, `verify` | 변형 하나를 다시 채점 / 현재 소스 전체 빌드(사본) |
| `pat`, `log`, `note` | 패턴 지식 조회·추가 / 시도 기록(`log <대상> <함수> <이름> --result … --note …` — 이름 없이 `--result`·`--note` 만 주면 기록하지 않고 오류) / 함수 메모·상태 |
| `status [--all]` | 모든 보고 단위 빌드·SHA·등급 기록, 나빠지면 경고(종료 코드 2). 인자 없으면 마지막 기록. `calls F/N`·`blk/d/x` 칸은 디버그 정보의 **인라인 호출 자리(호출 줄 `DW_AT_call_line`·순서·겹침)** / 렉시컬 블록·선언 줄·범위가 원본과 다른 함수 수(아래 "디버그 스코프 읽는 법") — 늘면 경고, `-v` 가 함수와 세부를 적는다 `-v` 의 링크본 줄에는 **`line N over K CU(s), R row(s) differ (CU: 함수 행수 …)`**(코드는 일치하고 줄 표가 행 단위로 다른 함수 — apply-patch 의 `line` 과 같은 수), **`names:`**(번호 심볼 이름이 원본과 다른 것 — `CSWTCH.25 -> CSWTCH.30`; `num` 은 번호 간격·함수 순서만 세어 이름은 못 본다), order 뒤 **`N stub(s) of the linker out of place`**(interworking stub·veneer: 함수 수에서 빼고 따로 — 소스로 못 고침)가 붙는다. 함수 순서로 세는 대상(`numgap = "order"`)의 num 은 심볼 표 하나(`.symtab`)만 읽고, 여러 CU 에 같은 이름으로 있는 정적 함수는 그 .o 의 FILE 심볼 아래 사본으로 잡는다. |
| `cmp <대상\|원본 ELF> <파일.o>` / `cmp <단위> [--cu <CU>] [함수…]` | 함수 비교기 fcmp(뒤 꼴은 단위의 빌드 사본 `.o` 전부, `--cu` 로 CU 하나만). 단위는 이름·라벨·원본 파일 이름(`app.lib`)으로, 한 단위에만 있는 CU 이름(`cmp codec`)은 그 단위와 CU 로 읽고, 함수는 심볼 또는 소스 이름(`f`, `Class::method`)으로 준다 — 아래 "cmp 이름 꼴". `-d` 는 함수마다 `dN btN [poolN]`: 다른 명령 수 · **분기 대상이 다른 곳 수** · (명령이 같을 때) 풀 칸이 다른 리터럴 적재 수 — `d0` 이라도 `bt` 가 0 이 아니면 블록 순서가 다른 것이지 정렬이 아니다(아래 "cmp -d 읽는 법"). 등급 뒤 `<calls N (line) …>` 은 디버그 스코프 차이(일치 함수에도 붙고 `-q` 가 남긴다), **`--calls`** 가 원본 줄 ↔ 재빌드 줄과 피호출 함수를 적는다 — 바이트가 같은 함수는 호출 자리를 **시작 오프셋으로 짝지어** 그 호출의 원본 줄을 바로 낸다(`call line <callee> +0x<오프셋> original L \| rebuilt L`). **`--cases`** 는 점프 표(switch)를 읽어 case 값 → 몸통(시작 오프셋·줄·내용)과 **case 몸통의 소스 순서**(원본 | 재빌드)를 낸다 — call_line 열이 맞아 보여도 순서가 뒤집혀 있을 수 있다(아래 "점프 표 읽는 법"). **`--sites`** 는 세부를 자르지 않고 양쪽 호출 자리·블록 전체를 표로 낸다(아래 "디버그 스코프 읽는 법") |
| `why <단위> [함수…]` / `why <원본 ELF> <파일.o> [함수…]` | **차이 분류**: 원본과 재빌드 함수를 명령으로 읽어 레지스터 이름·sp 오프셋·블록 자리를 차례로 빼고 견줘, 차이가 어떤 종류인지와 몫을 낸다 — `align`(정렬만) · `pool`(상수 풀 순서) · `regs`(레지스터 배정) · `slots`(스택 칸) · `layout`(블록 배치·분기 반전) · `order`(블록 안 순서) · `ifconv`(조건부 실행이 한쪽에만 — 어느 쪽·어느 분기·어느 줄) · `tail`(꼬리 공유·호출 수) · `sign`(부호 민감 명령) · `data`(정적 데이터 배치: 같은 객체를 다른 앵커 오프셋으로) · `const`(상수·심볼) · `struct`(어느 것으로도 설명되지 않는 명령 — 처음 갈라지는 오프셋과 줄). 함수 없이 부르면(또는 `--all`) 단위의 다른 함수 전부를 종류별 표로, 크기 합과 링크 여유까지. 종류마다 해법 힌트가 붙는다(프로젝트의 번호 붙은 해법은 `[knowledge] why` 파일). 아래 "why 읽는 법" `<파일.o>` 꼴(또는 함수를 이름으로 준 단위 꼴)은 끝에 **`debug scopes that differ from the original`** — 그 .o 에서 스코프 트리(인라인 호출 자리의 호출 줄·순서, 블록, 선언 줄, 범위)가 원본과 다른 함수를 코드 일치 여부와 무관하게 상세 줄과 함께 낸다(결과 `scopes[]`). |
| `dies <단위> [<링크본\|.o>] [--cu <CU>]` / `early <visibility 덤프> [--einline <덤프>]` | **`.debug_info` 항목 차례**: 컴파일 단위 바로 아래 항목 — 함수·변수·형, 그리고 인라인된 함수마다의 **추상 인스턴스**(컴파일러가 그 함수를 *처음 인라인할 때* 적는다) — 의 차례를 원본과 견줘, 자리가 다른 항목(가장 적게 옮기면 되는 것)과 한쪽에만 있는 항목을 이름으로 낸다. 함수·줄 표·스코프·크기가 다 같아도 이 차례가 다르면 링크본 SHA 가 다르다 — `status` 의 `dies` 칸·`-v` 의 `dies:` 줄(늘면 경고), `apply`/`apply-patch` 의 관문 `dies-regressed`(`--force` 로만 넘김), `variants` 의 `dies A→B`·`order A→B`·판정 `dies-only`. **항목의 속성**도 견준다(`attrs`: 짝지은 항목의 `DW_AT_inline`·형·선언 줄 — 코드에서 나오는 속성 제외; `status` 의 `dies N (attrs M)`, 같은 관문, `variants` 의 `attrs A→B`). `early` 는 그 차례를 정하는 early pass 처리 차례(GCC 4.9 `ipa_reverse_postorder`)를 `-fdump-ipa-visibility` 덤프의 심볼 표로 모의한다: `--einline` 으로 실제 차례와 대조(다르면 종료 6), `--first`(함수마다 처음 인라인된 피호출자), `--tree`·`--callers`, 컴파일 없는 가정 `--addr F`·`--drop 피호출:호출`·`--always F` (아래 "디버그 항목 차례 읽는 법") **`--origins [이름]`**: 추상 인스턴스마다 그것을 `DW_AT_abstract_origin` 으로 가리키는 것 — 그 호출이 인라인된 함수와 호출 줄(`<- 함수 at 파일:줄`), 함수 자신의 코드(`@f (its own code)`) — 을 원본·재빌드 나란히 낸다. `f#2 가 재빌드에만` 일 때 **어느 호출자가 어느 선언(선언 줄·매개변수)을 가리키는지**가 보인다. 이름 없이 주면 자리가 다르거나 한쪽에만 있는 추상 인스턴스 전부. |
| `isolate <대상> <함수> [--grid]` / `isolate <대상> --all` | **함수 격리 진단**: 사본에서 그 함수가 필요로 하지 않는 함수 몸통을 줄 번호를 지키며 빼고 컴파일해, **그 함수가 전체 CU 빌드와 같은 바이트인지 먼저 확인**한다(다르면 다음 수준 `closure → data → unit`, 사유를 적음). 제 `__builtin_expect` 를 없앤 채로도 같은 바이트면 적중률이 **표시한 분기만** 움직인다(`neutral`), 아니면 표기 없는 사본을 적중률마다 컴파일해 흔들리는 적중률을 뺀다(`control`). `--grid` 는 분기마다 확률 격자를 그 함수만 원본과 견줘 "어느 분기가 몇 %면 일치/가장 가까운가"를 낸다 — 성긴 격자로 먼저 훑고 움직이는 분기만 전체 목록, **표시한 함수가 어느 확률에서도 기준이 안 되면 `marker changes the code`**(확률로 읽지 않음; 자연 확률 대조·레이블 표시), `--pairs`(두 분기 조합, `--branch` 로 이름 붙이면 무조건 짝), `--inlined`(인라인된 피호출의 분기), `--full`(전체 격자), 진행 줄은 stderr. 여러 함수·`--all` 은 함수마다 한 줄(격리 수준·표시 분기 방식). 아래 "isolate 쓰는 법" |
| `variants <대상> [<명세>] [--types 함수…]` | **손으로 쓴 변형 일괄 시험 + 형 바꾸기 일괄(`--types`)**: 명세 파일(이름 → 소스 글 치환 목록)의 변형, 또는 함수의 정수형 선언을 하나씩 폭이 같은 다른 형으로 바꾼 변형(`int`↔`long`↔`unsigned int`↔`unsigned long`: 반환형+원형·매개변수·지역·for·캐스트)을 사본에서 컴파일해 변형마다 지켜보는 함수의 등급·`d`·`bt`·줄 행 거리(`apply-patch` 줄 행 검사와 같은 잣대: 줄·판별자·문장 여부의 다중집합), 디버그 스코프 거리(`scopes N`), 함께 바뀐 함수, 코드와 줄 행이 모두 같은 변형을 표 하나로(코드·줄 행은 같고 인라인 호출 줄·블록만 다른 변형은 `scopes-only`). `--keep` 은 변형의 소스·`.o`·덤프·컴파일러 출력과 현재 소스의 `.o`(`_base/`)를 남긴다. `--with X` 로 BASE 에 넣은 변형을 `--only` 에도 적으면 `(BASE)` 줄이 그 답이다(아래 "variants 쓰는 법") `= <변형>` 묶음은 코드·줄 행·스코프·dies 에 더해 **num·함수 순서·번호 심볼 이름**까지 같을 때만 묶는다 — 그것만 다른 변형은 `[the code and the rows of <변형> - another num, order … or numbered symbol names]` 로 알리고, 번호 심볼 이름이 원본과 다른 수는 `names A→B (buf.12 -> buf.13)`(기준선 줄은 `names N`)로 낸다(번호가 통째로 밀리면 간격만 세는 `num` 은 그대로다). `scopes N` 이 있는 감시 함수는 `--rows` 없이도 상세 첫 두 줄(`call line <피호출> original 파일:줄 | rebuilt 파일:줄` 등)을 아래에 낸다. `--exec-time S`: `--exec` 의 함수당 시간 상한(초, 0 = 없음) — 상한에 걸리면 줄에 `f W of N worlds: the time limit …`. |
| `lint <대상\|all> [함수…]` | 의미 대조(동작 차이 후보): 문자열·상수·호출·경로 사실 + **호출 인자·반환값의 출처**(아래 "lint 출력 읽는 법"). 대상이 먼저다 — 첫 인자가 대상도 파일도 아니면(`lint v11 app`) 어느 인자가 틀렸는지와 사용법을 내고 종료 1. 소스 점검 `source: … #line … still in force at the pin` 은 빌드 사본의 줄 행이 원본과 어긋나거나 판정할 수 없을 때만 나온다(원본과 같은 의도한 번호 바꿈은 `-v`·JSON `source_ok[]`) |
| `exec <단위> [함수…]` / `exec <원본 ELF> <재빌드 ELF\|.o> [함수…]` | **실행 대조**: 원본 함수와 재빌드 함수를 에뮬레이터에서 같은 세계(입력·전역·바깥 호출 반환)로 돌려 동작을 견준다(아래 "exec 출력 읽는 법"). 차이가 있으면 종료 코드 5. 설정에 등록된 구동기(`[[exec.func]]`)는 파일 꼴에도 쓰이고(원본으로 단위를 찾음, `--target`), `--hook [이름=]파일` 은 맡은 함수에만 덧씌운다(`--no-registered`: 등록 구동기 없이) 세계 수를 못 채우고 끝나면 머리줄이 `worlds 412 of 500 (time limit 60 s)` — 실행을 일찍 끝내는 상한은 함수당 시간(`--time S`, `[exec] time`; 0 = 없음)뿐이다. 값이 1 인 절대 심볼(`SHN_ABS`)은 주소가 아니므로 이름을 주지 않는다: 널에 가까운 포인터로 가는 간접 호출은 링크본·`.o` 어느 쪽에서도 같은 fault 로 끝난다. |
| `audit`, `prov` | 반영 이력 재검사 / 출처 표시(confirmed·bytes-only·unverified) |
| `probe <대상> <함수>` | 분기 확률 진단 + 자연형 후보. 지금 소스의 예측은 결합 방식까지 보인다(`first match: loop exit 9% (not used: call 71%)`), 함수가 제 `__builtin_expect`(헤더 인라인)를 실어 표기 없이도 적중률에 흔들리면 그 칸은 괄호로 보이고 판정에서 뺀다. `--quick` 은 양 끝에서 안 움직이는 분기를 거르고, **`--bisect`** 는 움직이는 분기를 격자 전체 대신 이분으로 훑는다(같은 함수가 나오는 두 적중률 사이는 컴파일하지 않고 `~` 로 표시 — 대부분의 분기가 움직이는 함수에서 `--quick --bisect`) |
| `crossport [원천…]` | 한 대상에서 맞춘 변경을 같은 묶음의 다른 대상에 시험(코드 단계 + 줄 표만 다른 함수에 다른 판의 줄 배치를 시험하는 줄 표 단계). 후보가 없던 (함수, 원천) 쌍은 사유와 함께 `skipped[]` 에 — 원천에서도 불일치라 거른 쌍(`source-differs`)은 `not tried …` 줄에 이름으로 나온다(`--any-state` 로 시험). `#line "경로"` 는 대상 판의 경로로 쓴다(판 경로만 다른 지시문은 변경이 아님). 옮긴 호출이 대상에 없는 정의(원천의 오버로드)를 필요로 해 컴파일이 실패하면 원인을 `cause: … needs-definition` 으로 적고 그 정의를 넣어 한 번 더 시도한다(`+def(이름)`) **의존 정의 단계(`dependencies`, `--no-deps` 로 끔)**: 쌍의 함수가 쓰는 매크로·typedef·원형 가운데 원천 판이 다르게 적은 것(헤더 차이 — 함수 글 hunk 로는 안 실림)을 쌍과 함께 알리고(`unported[].deps`, same-text 쌍은 `skipped[].deps`), 그중 매크로·typedef 정의는 원천의 것으로 바꾼 후보를 따로 시험한다: `…+dep(이름)` = 함수의 가장 큰 변경 + 정의, `dep(이름)` = 정의만(함수 글이 같은 same-text 쌍도). 정의는 헤더의 그 줄에 한 줄로 적어 줄 수가 안 변한다. 다른 함수도 쓰는 정의이므로 `--apply` 는 이런 후보를 반영하지 않는다(손으로 `apply-patch` — 전체 빌드가 검사). |
| `export`, `import` | 상태 스냅샷 |
| `scrub-list`, `scrub-check` | 금지어 목록 만들기 / 공개 전 점검(금지어가 있으면 종료 코드 3) |
| `contracts`, `selftest` | 명령·계약 문서 생성 / 자체 테스트(공개 fixture·예제 프로젝트·MCP 포함) |
| `containers [rm\|run -- 명령…]` | recoder 명령 아래에서 뜨는 Docker 컨테이너는 모두 `<접두어><세션>_<pid>[_<n>]` 이름을 갖는다(접두어 = 환경 변수 `RECODER_CONTAINER_PREFIX`, 기본 `recoder_`). 목록 / 죽은 실행이 남긴 것 지우기 / 아무 명령이나 이름 붙이기를 켠 채 실행(아래 "컨테이너 이름") |
| `wait [--pid PID]… [낱말…] [--any]` | 프로세스(pid) 또는 인자에 낱말이 모두 든 다른 recoder 명령이 끝날 때까지 기다림(`--timeout` 초 뒤 종료 코드 3 — 같은 wait 를 다시 부른다; 인자 없으면 도는 recoder 명령 목록). 전경 명령을 오래 두지 않는 호출자(에이전트 하네스: 180초 뒤·메시지 도착 시 백그라운드로 옮김)에서는 한 번을 `--timeout 150` 이하로, 한 명령 줄에 wait 하나만 — 설정 `[wait] limit = 150`(또는 `RECODER_WAIT_LIMIT`)이면 `--timeout` 과 무관하게 그 초에서 종료 코드 3 으로 끝난다. recoder 명령은 프로세스 자신의 인자 벡터로 찾는다 — `pgrep -f` 루프는 기다리는 셸 자신을 찾아 끝나지 않는다 낱말·`--any` 는 다른 세션(다른 `RECODER_CONTAINER_PREFIX`)의 명령도 잡는다 — `--mine`(설정 `[wait] mine`)이 이 세션 것만, `--all` 이 전부 |
| `pat search <낱말…>` | 패턴 지식 찾기(프로젝트 없이도 됨) |
| `mcp` | MCP 서버(stdio): status · fcmp · lint · search_patterns · env_detect · probe · submit_patch |

| `help [명령]` | 짧은 도움말: 명령마다 한 줄, 또는 명령 하나의 사용법과 옵션마다 한 줄(`--help` 는 그대로 전체 글) |

공통 옵션: `--json`(JSON 문서 하나: `schema, command, argv, target, ok, exit, result, evidence, limitations, versions`), `--no-evidence`, `--brief`(또는 환경 변수 `RECODER_BRIEF=1`: `Evidence:`·`Limitations:` 줄과 표 아래 범례를 뺀 짧은 출력).

## 링크 관문·섹션 차이·빌드 스크립트 — 75단계 뒤 고친 것

**링크 관문(`apply-patch`·`apply`·`variants` 의 `link parts`)** 은 편집을 합계가 아니라 **편집이 바꾼 부분**에 묶는다. 부분은 함수별 코드·되감기 항목(`.ARM.extab`)·줄 프로그램(`.debug_line`)·**구간 목록(`.debug_ranges`)·프레임 항목(`.debug_frame`)**, 그리고 섹션별 나머지다.

| 부분 | 규칙 |
|---|---|
| 함수의 제 몫(코드·되감기 항목·줄 프로그램·구간 목록·프레임 항목), 함수 몫이 없는 섹션 전체, `.debug_ranges`·`.debug_frame` 의 나머지 | 원본에서 더 멀어지면 거부(합계와 무관) |
| 따라오는 것(섹션 안 채움, `.ARM.exidx` 색인, 줄 프로그램 헤더, 세 파일 중 하나에 없는 함수의 몫, 적재 섹션 사이 정렬) | 섹션(수치)이 멀어지고 이 묶음이 멀어지면 거부 — 편집이 바꾼 함수 제 몫이 **모두** 원본일 때만 면책 |
| 그 가운데 **적재 코드 섹션(`.text`)의 채움**만 | 그 섹션에서 편집이 바꾼 함수 코드가 모두 원본이면(줄 프로그램은 아직이어도), 또는 그 섹션의 함수 코드를 안 바꿨는데 링커 veneer 가 바뀌었으면 면책 — 단 채움 변화가 정렬이 허용하는 만큼일 때만: 바뀐 함수·veneer 하나에 섹션 정렬(`sh_addralign`)의 2배, 거기에 veneer 바이트. 수치(LOAD 구간·파일)에서는 편집이 바꾼 섹션 통째 몫(`.rodata`)이 아직 원본이 아니면 이 면책이 없다 |
| 링커 veneer(이름 없는 함수 심볼 — Cortex-A8 우회 토막: `.text` 의 코드, `.symtab` 의 심볼) | 묶지 않음. 따로 세어 보이고 어느 분기 몫인지 적음 |
| 적재되지 않는 섹션 사이 정렬(마지막 LOAD 뒤) | 묶지 않음. 적어 줌. **정렬인 바이트만**: 뒤 섹션의 `sh_addralign` 이 요구하는 꼭 그만큼인 틈(허용 폭 없음). 그 밖의 바이트는 따라오는 것에 남는다 |

전·후(각각 테스트 `t1_link_gate_…` 로 고정): ① veneer 로 `.symtab` 이 +32/+48 늘면 전에는 거부 → 이제 veneer 몫을 뺀 나머지만 판정(veneer 아닌 심볼 증가·함수 제 몫 악화·채움 악화는 여전히 거부). ② `.debug_ranges`/`.debug_frame` 은 전에는 섹션 통째 → 이제 함수별(한 함수가 원본이 되면서 다른 함수의 반대 차이가 드러난 경우 통과, 함수 몫이나 나머지가 멀어지면 거부). ③ 디버그 섹션 사이 정렬 2 B 로 파일 크기에 걸리던 것 → 통과(적재 구간 안 정렬은 여전히 거부). ④ 채움의 면책은 전에는 "편집이 바꾼 모든 제 몫이 원본" → 이제 적재 코드 섹션의 채움에 한해 "그 섹션의 코드가 원본"(코드는 원본인데 줄 프로그램이 아직인 경우 통과, 코드가 가까워지기만 하고 채움이 멀어지면 여전히 거부). 여전히 거부: 정렬이 허용하는 것보다 큰 채움 변화(veneer 10 B 옆 채움 +2000), 채움이 아닌 것(줄 프로그램 헤더, 편집에만 있는 함수, 적재 섹션 사이 정렬). ⑤ 세 파일 중 하나라도 디버그 섹션 몫을 못 읽으면(`dbg` null, 또는 섹션에 바이트가 있는데 몫이 하나도 없는 파일) 그 섹션은 통째로 판정한다 — 못 읽은 몫은 0 이 아니다.

거부 줄에는 섹션별 내역이 붙는다: `by section: .text +0 -> +8 B: padding +4 -> +8 AWAY, s code -8 -> -4; not altered +4 (r code +4)` 와 `kind:`(제 몫이 멀어짐 `own` / 따라오는 것만 `follows`, 적재 구간인지). `variants` 는 적재 밖에만 걸린 변형을 `LINK AWAY (not loaded):`, 채움·정렬에만 걸린 것을 `[what follows only: padding, alignment]` 로 표시한다. JSON: `layout.by_section`·`held_kind`·`held_where`·`veneers`.

**status — 함수는 다 맞는데 SHA 가 다를 때**: 불일치 함수가 3개 이하인 단위마다 기본 출력에 한 줄(`why the sha256 differs`), `-v` 에서는 섹션마다. 섹션별 다른 바이트 수·첫 차이 자리(섹션 안 오프셋 = 주소)·그 바이트가 든 심볼, **`.rodata` 문자열 차례**(같은 문자열 집합이 다른 차례 — 옮겨진 문자열과 그것을 참조하는 함수), **링커 스텁 차례**(양쪽 이름 차례), **build-id**(그것만 다르면 그렇다고 적음). JSON: `rows[].link.why`, `rows[].why`.

**status 종료 코드**: 0 = 경고 없음, 2 = 경고(이전 기록보다 나빠졌거나 기대와 다름). `--lenient`(또는 `RECODER_STATUS_LENIENT=1`)를 주면 **약한 경고만** 있을 때 0 — 약한 경고는 링크본 크기 수치(`.text`·LOAD·파일 크기)가 이전 기록보다 원본에서 멀어진 것뿐이고, 빌드 실패·SHA 같음→다름·일치 감소·diff/missing 증가·디버그 항목 악화·done 인데 다름·`--no-build` 사본이 낡음은 실패(2)다. JSON `failures`·`soft`. 옵션 없이는 전과 같이 어느 쪽이든 2.

**apply-patch 로 빌드 스크립트 고치기**: `[target.<이름>] build_files = ["build.sh"]` 를 주면 그 파일의 수정본(이름이 같은 파일·`--as build.sh`·폴더·diff)을 같은 관문으로 받는다 — 사본에서 지금 스크립트와 고친 스크립트로 전체 빌드, 함수·링크 배치·함수/스텁 차례·디버그 항목 비교, `link layout` 줄의 링크본 SHA-256 전→후(원본과 같으면 `IDENTICAL`), 백업(대상 폴더 전체), 제자리 쓰기, 재빌드, 일치 수가 줄면 되돌림. `--dry-run` 됨, `--strict` 는 거절(`build-file-strict`). 결과의 `build_files[]`.

**exec 덮개**: `apply-patch --exec`·`variants --exec` 의 exec 줄 끝에 함수마다 `원본 실행된 명령/전체 (%) · 재빌드 …`, 그리고 편집(변형)이 그 함수에서 바꾼 명령 수와 그 가운데 실행된 수(`the edit changes 13 instruction(s): 13 reached`, 하나도 안 돌았으면 `THE EDIT WAS NOT RUN`, 일부면 안 돈 오프셋). 편집한 함수가 제 코드 없이 인라인되기만 하면(또는 `.part` 조각만 따로 있으면) 디버그 정보에서 그 코드가 들어간 함수를 찾아 대신 돌린다(여섯 개까지, 나머지는 이름만).

**variants**: `--only` 는 여러 번·쉼표·글롭(`--only 'num_*,g[12]?'`), `--list` 도 `--only` 를 따른다. `--tsv` 는 줄마다 칸 수가 같은 탭 구분 표(`variant judge same_as cu dcu function grade d bt osize rsize rows scopes num drows dline dscopes link sha256 why`; 일치 함수도 `d 0 bt 0` 과 크기). `--dump` 는 여러 번 줄 수 있고(합쳐짐), `-save-temps`/`-save-temps=obj` 의 `.s`·`.i`/`.ii` 가 `--keep` 폴더에 남는다(GCC 4.6 에서 `=obj` 가 덤프 경로를 `out/out/` 으로 만들어 실패하던 것은 도구가 `-save-temps` 로 바꿔 주고 파일을 옮긴다). `scopes N` 은 호출 자리·블록이 달라져 extents 를 더는 견주지 않게 된 경우 `[… not fewer]`·`[no gain: …]` 로 표시하고, 판정도 나무(호출 자리·블록·선언 줄)를 먼저 보고 extents 는 나무의 차이 수가 같을 때만 본다. 이 규칙은 **양쪽으로** 예전(네 수의 합)과 달라진다: 호출 자리가 달라져 extents 를 못 견주게 되면 합이 줄어도(`5 -> 2`) **멀어짐**, 호출 자리가 같아져 extents 를 처음 견주게 되면 합이 늘어도(`2 -> 4`) **가까워짐** — 그 extents 차이는 전부터 있었고 세지 않았을 뿐이다. 반영 경로는 뒤의 경우를 `(its call sites / blocks agree now: N extent(s) are compared that were not)` 로 적는다(JSON `scopes.closer[].shown`).

**wait**: recoder 명령 이름도, 설정의 대상·빌드 단위 이름도 아니고 도는 recoder 명령의 인자에도 없는 낱말(`recoder wait x7.py`, `recoder wait 12345`)은 오류와 사용법 한 줄, 종료 코드 2(전에는 "nothing to wait for" 로 바로 0). 뜻 없는 낱말만 거절한다 — 명령·대상·단위 이름은 아무것도 돌지 않을 때 예전처럼 "nothing to wait for", 종료 0. `[wait] words = false`(또는 `RECODER_WAIT_WORDS=0`)면 낱말은 모두 거절. 이미 끝난 `--pid` 는 바로 `not running (ended already, or no such process)`·`nothing to wait for - ended already: <pid>` 로 끝난다(종료 0, JSON `gone[]`).

**BUILD BLIND — 빌드가 편집을 컴파일하지 않을 때**: 반영 관문의 모든 수치(일치 수·링크 배치·`IDENTICAL`)는 사본에서 한 전체 빌드 둘(지금 소스, 편집을 써 넣은 사본)에서 나온다. 빌드 스크립트가 사본이 아닌 곳의 소스를 읽으면(스크립트나 그것이 부르는 스크립트에 적힌 프로젝트 경로, 대상의 빌드 환경에 빠진 소스 폴더 변수) 지금 소스를 두 번 짓게 되어, 함수를 깨는 편집도 "match 그대로 … IDENTICAL" 로 통과했다. 이제 수치를 읽기 전에, 편집이 쓴 CU(제 소스 파일 앞 넷; 헤더를 고쳤으면 다른 CU 로 넘어가 편집이 실제로 바꾸는 CU 를 찾을 때까지, 많아야 16개)를 설정의 툴체인으로 따로 컴파일해(지금 소스·편집본) 두 전체 빌드의 `.o` 와 "적재되는 내용의 다이제스트"로 — 코드는 그대로이고 줄 행만 옮기는 편집은 "`.o` 전체의 다이제스트"(줄 프로그램·프레임 항목·심볼 표; 컴파일 폴더가 적히는 `.debug_info`·`.debug_str` 은 뺌)로 — 견준다: 따로 컴파일하면 코드가 바뀌는데(그리고 두 컴파일 방법이 지금 소스에서는 같은 코드를 내는데) 전체 빌드의 `.o` 가 전·후 같으면 **blind** — `! BUILD BLIND: …` 를 내고 아무것도 판정하지 않는다(사유 `build-blind`, 종료 코드 7; `--dry-run` 도 같고 `--force` 로 넘을 수 없음). 두 방법이 지금 소스에서도 다른 코드를 내면 판정하지 않고 경고(`suspect`)만. `apply` 도 같고, `variants` 의 링크 검사는 그런 변형을 `LINK NOT CHECKED (BUILD BLIND …)` 로 표시한다. 고치는 곳은 설정: `[target.<이름>]` 의 `build = { cmd = [...], env = { ..., <변수> = "{root}" } }`(또는 대상의 `env = { <변수> = "{root}" }` — `{root}`·`{out}` 을 이제 여기서도 채운다). 결과의 `build_seen`. 고친 파일이 있는데 CU 를 하나도 판정하지 못하면(따로 컴파일 실패 `unknown`, 헤더 편집이 16개 안에서 아무 CU 도 안 바꿈 `limit`, 편집이 어떤 `.o` 도 안 바꿈 `unchanged`, 다이제스트 없음·검사 실패) 전에는 말없이 지나갔다 — 이제 `warning: BUILD NOT CHECKED: …` 한 줄을 내고 `build_seen.unjudged`·`warning` 에 적는다(거부는 아님, 종료 코드 그대로). `variants` 의 링크 검사 캐시 키에는 빌드 명령·환경(`build`·`env`)과 빌드 스크립트(`build_files`·`aux`) 내용이 들어가, 설정이나 스크립트를 고치면 blind 였던 옛 결과를 다시 쓰지 않는다.

**variants --rows**: 변형 아래에는 줄 행이 기준선과 다른 감시 함수만 적는다(같은 함수는 `(rows as in the baseline, not repeated: …)` 한 줄). 전처럼 모두 보려면 `--rows-all`.

**그 밖**: `#line` 으로 바꾼 구간을 핀 바로 뒤의 `#line` 이 끝내는 꼴(`@1143` / `#line 1144`)은 더 이상 "still in force" 경고가 아니다. `why`·`cmp` 는 클론을 소스 이름으로 찾는다(`f.part.14`·`f.part` — 이미 되어 있음을 확인; 지금 없는 번호 `f.part.22` 는 물은 그대로 "no such function").

## lint 출력 읽는 법
함수마다 `[가장 높은 등급] 이름  fcmp 등급  원본/재빌드 크기` 한 줄, 그 아래 범주마다 `등급 범주  original only: … | rebuilt only: …`.
A 확실 · B 가능성 높음 · C 참고. 반영 경로의 의미 검사와 audit 는 A·B 항목만 센다. 범주 전체와 규칙은 [manual.md](manual.md) 5절.

값 출처 범주(lint v7, 간선 규칙은 v8 — 호출이 받는 인자 워드와 반환 레지스터의 값을 복사·스필·합류를 거슬러 따라가 "무엇이 만든 값인가"를 견준다):

| 보고 꼴 | 뜻 |
|---|---|
| `B argument source  original only: f(arg0='fmt %d') arg1=0 \| rebuilt only: f(arg0='fmt %d') arg1=[+0x4]` | 그 형식 문자열로 부르는 `f` 호출의 둘째 워드가 원본은 0, 재빌드는 멤버 적재값. 괄호 없이 `f arg1=…` 이면 그 대상의 모든 호출을 합쳐 본 것 |
| `B return value source  original only: r0=find() \| rebuilt only: r0=argument r0` | 반환값의 출처가 다름(r0, 두 워드 값이면 r1 도, hard-float 실수 반환이면 d0) |
| `B return value undefined  original only: d0 after log()` | 원본은 그 경로에서 값을 정하지 않고 돌아감(값 없는 `return;`·함수 끝 낙하). `r0 left over (computed)` 는 임시값이 남은 것 |
| `C float constant as integer  original only: 0.0` | 한쪽은 실수 상수로, 다른 쪽은 정수 워드로 가진 같은 값(0.0 은 항상) — 코드 꼴 차 |

출처 표기: `0`·`'글'`·`이름+8`(상수·문자열·전역 주소) · `f()`(호출 결과, `high word` 는 r1) · `argument r1`(진입 인자, `+24` 는 오프셋) ·
`[이름+4]`·`[+0x10]`·`[stack]`·`[?]`(전역·멤버·스택·따라가지 못한 포인터에서 적재) · `computed`(계산값) · `&local` ·
`&local (arg0 of f('fmt'))`(v10 — 어느 지역 변수인지: 그 호출의 그 인자로도 넘기는 것) · `not set`.
비교 분기로 값이 정해진 경로에서는 그 상수로 읽는다(`bl f ; subs r3, r0, #0 ; bne …` 뒤의 r3 는 `0`, `cmn r5, #1 ; beq` 뒤의 r5 는 `-1`,
`cmp r4, r6`(r6 = `&객체`) 뒤의 r4 는 그 주소). 같지 않은 쪽 간선에서는 그 상수가 아니다 — 합류에 0 으로 들어왔다가 뒤에서 검사된 포인터
(`if (p) use(p)`)의 `use` 인자 출처에 `0` 은 없다. 조건부 실행 묶음(IT 블록 포함)은 플래그 조건이 알려진 곳 — 같은 조건 아래, 그리고 같은
플래그를 보는 조건 분기의 각 간선 — 에서 실행된 쪽 팔로만 읽는다(사이에 무조건 명령이 끼어도: `movlt r4, r5 ; ldr r2, [sp] ; blt L` 의 L 에서
r4 = r5). 트랩(`udf` — `__builtin_trap`, 컴파일러가 미정의로 증명한 경로의 끝) 뒤에 놓인 블록은 그 경로에서 이어지지 않는다.
`free(0)`·널 `delete` 는 아무 일도 하지 않으므로 한쪽만 0 을 넘기는 것은 항목이 아니다.

**`C call always followed by (inlined on the other side)`**(lint v12): `B call always followed by original only: ~string after assign('글')` 은 "원본은 그 assign 뒤에 늘 ~string 을 부르는데
재빌드는 아니다"라는 뜻이다. 재빌드가 그 자리에 같은 소멸자를 **인라인**했으면 같은 프로그램이다 — 개수 세는 `std::string`(GCC 5 이전)의 인라인된 소멸자는 마지막 참조가 사라질 때의
`_M_destroy` 호출을 제 경로에 남긴다. 그래서 한쪽에만 `X 뒤에 늘 E`(E = 그 소멸자)가 있고 반대쪽의 X 자리마다 `_M_destroy` 호출에 닿을 수 있으면 이 이름의 C 항목이 된다(방향 무관). C 라서
`apply-patch` 의 의미 검사에 걸리지 않는다(`--force` 불필요). 양쪽의 인라인 수는 `call count`(`~string 12→13`, `_M_destroy 9→8`)가 말한다.

`call argument`(상수 인자, lint v9)는 **대상이 받는 워드만** 본다 — 고정 원형 표 → (형식 문자열 함수는 전부) → 링크된 원본의 피호출 코드(결정적일 때:
인자 레지스터가 쓰이지 않은 채 "인자를 모르는 호출"에 닿는 길이 없을 때) → 코드가 열어 둔 곳·코드가 없는 곳은 C++ 맹글링 이름(둘 중 큰 수) → 아무것도
모르면 전처럼 r0~r3·스택 워드 전부. 그 수를 넘는 레지스터에 든 상수(분기 앞에서 미리 실은 `movw r2, #주소 절반` — 호출은 분기의 한쪽)는 인자도,
호출 자리 열쇠도, 정수 상수 항목도 아니다. 피호출 함수가 읽지 않는 인자 워드는 동작이 아니므로 견주지 않는다.

lint v13: "돌아오지 않는 호출" 집합은 그 lint 한 번이 읽는 파일(원본·그 `.o`·같이 준 `.o` 들)에서만 정한다 — 전에는 같은 프로세스에서 앞서 lint 한 `.o` 들의 것이 쌓였고, 적재한 파일에 붙여 둔 사실은 그때의 집합으로 계산된 채 남았으며, 파일별 스캔은 경로로만 기억했다. 그래서 같은 함수의 결과가 앞서 무엇을 lint 했는지에 따라 달라졌고(단독으로는 통과하던 회귀 테스트가 다른 테스트 뒤에서 실패), 반영 관문이 같은 경로에 지은 before/after `.o` 를 한 프로세스에서 읽을 때 after 가 before 의 스캔을 썼다. 이제 집합은 호출마다 새로 정하고, 붙여 둔 사실은 그 집합이 바뀌면 버리며, 스캔·등록 표의 키에 파일 내용 요약이 들어간다.

lint v10 이 더 읽는 것(자세한 규칙은 [manual.md](manual.md) 5절):

| 보고 꼴 | 뜻 |
|---|---|
| `B argument source  original only: log(arg0='msg : %s') arg1=&local (arg0 of sprintf(arg1='%s/%s')) \| rebuilt only: log(arg0='msg : %s') arg1=&local (arg0 of sprintf(arg1='%s &'))` | **어느 지역 변수인가** — 양쪽 다 지역 변수의 주소를 넘기지만 같은 변수가 아니다(원본은 첫 sprintf 가 채우는 버퍼, 재빌드는 둘째가 채우는 버퍼). 스택 위치는 두 빌드에서 다르므로 변수를 **역할**(그 주소만 넘기는 다른 호출 인자 자리)로 알아본다. 역할 하나가 짝지은 두 변수가 각각 다른 변수와 더 많은 역할을 같이할 때만 항목이 된다 |
| `B argument source  original only: find(arg2=1) arg1=computed`(다른 자리는 양쪽 다 `argument r0+64`) | **스택 칸 경로별 출처 + computed 의 바탕** — 함수 자신의 스택 칸(스필 칸)에서 읽는 값은 그 읽기에 닿는 저장들로 경로마다 따라간다(지역 변수 주소를 모르는 위치로 내주는 함수라 호출 뒤 칸을 믿지 못해 `[stack]` 으로 읽던 곳 포함). 계산값은 무엇으로 계산했는지를 들고 다녀, 그 인자·지역 변수에서 시작하지 않은 계산(적재한 포인터 + 색인)은 `argument + n`·`&local` 과 같은 주소로 보지 않는다 |
| `B argument width  original only: send arg0: whole word \| rebuilt only: send arg0: 8 bits (zero-extended)` | **인자 폭(v11)** — 한쪽만 값을 좁혀 넘긴다: `uxtb`·`sxth`, 바이트·하프워드 적재(자기 스택 칸에 스필한 워드를 `ldrb` 로 다시 읽는 꼴 포함), `and` 0xff/0xffff, 24/16 자리 왼쪽·오른쪽 이동 쌍 ↔ 워드 전체(`vcvt ; vmov r0, s15`). 한 소스에만 있는 `(unsigned char)` 캐스트 — 출처는 양쪽 다 `computed` 라 인자 출처로는 안 보인다. 폭은 값이 만들어진 곳의 폭(복사·스필은 폭을 유지, 상수는 폭 없음), 한쪽에 폭이 여럿이거나 모르면 항목 없음 |
| (항목 없음) `lsls r3, r0, #22 ; bmi` ↔ `tst r0, #512 ; bne` | **같은 비트 시험의 다른 꼴** — 상수 자리 이동이 플래그로 옮기는 비트의 시험으로 읽는다: `lsls #31-k` + mi/pl = 비트 k, `lsls #32-n` + eq/ne = 아래 n 비트, `lsls #n`·`lsrs #k+1` + cs/cc = 마지막으로 밀려난 비트, `lsrs`/`asrs #n` + ne/eq = `u>= 2^n`/`u< 2^n`(= `cmp #2^n-1 ; bhi` = `tst #-2^n`), 부호 비트 = `< 0`. `and`·`bic`·`ubfx`·`lsr` 로 만든 값을 0 과 견주는 것(`ubfx r3, r0, #0, #12 ; cbnz r3`)도 같은 시험. 그 마스크·경계값은 다른 쪽이 쓸 때만 정수 상수로 센다 |

## cmp -d 읽는 법 (`status -v` 의 diff 줄도 같다)
```
swap_cold      orig=52  rec=52  DIFF @+0xc(target) d0 bt4  {the same instructions, 4 branch targets differ: blocks of equal instructions are in another order - not alignment}
extra_head     orig=32  rec=36  DIFF @+0x18(bytes) d1 bt0
pool_order     orig=24  rec=24  DIFF @+0x0(lit) d0 bt0 pool2  {the same instructions and branch targets, 2 literal loads use another pool slot (pool order)}
pad_only       orig=36  rec=32  ALIGN d0 bt0  [alignment only (start %8: original 4, rebuilt 0) - …]
```
* `dN` — 차이 줄 수. 두 본문을 명령 단위로 맞춰 놓고 다른 명령을 센다. 이때 함수 안 분기는 "종류와 조건"만, 리터럴 적재는 내용만 본다 — **분기가 어디로 가는지는 d 에 들어가지 않는다.**
* `btN` — 분기 대상 차이. 명령으로는 같은 분기·점프 표 칸·레이블 워드가 함수의 다른 자리로 가는 곳의 수. 자리는 위의 맞춤을 거쳐 견주므로 한쪽에만 있는 코드가 뒤 자리를
  밀지 않는다(블록 머리에 명령 하나가 더 있으면 `d1 bt0` 이지 그 블록으로 가는 분기마다 bt 가 아니다).
* `poolN` — `d0` 일 때만: 내용이 같은 리터럴을 풀의 다른 칸에서 읽는 적재 수(풀 순서가 다름).

**`d0` 은 "정렬만 다름"이 아니다.** `bt` 가 0 이 아니면 명령은 같고 블록이 원본과 다른 자리에 있다: 명령이 같은 두 블록이 자리를 바꿨거나(`blocks of equal instructions are in
another order` — 다른 분기들이 가는 자리의 집합은 양쪽이 같음), 분기가 같은 꼴의 다른 블록으로 간다. `d > 0` 인 함수와 똑같이 블록 배치를 맞춰야 하는 차이다(`recoder probe`,
문장 순서). **정렬만 다른 것은 등급 `align` 뿐**이고 그 줄은 `d0 bt0` 이다.

`cmp -d --json` 은 함수마다 `d`·`bt`·`pool`·`bt_swap`(같은 블록의 자리 바꿈)·`layout`(위 문장)·`bt_sites[{at, rat, why, to, rto}]`(원본/재빌드의 분기 오프셋, `target`|`table`,
각자 가는 곳). 탐색이 줄이려는 거리(`run`·`probe`·`variants`, `todo` 의 diff 칸)는 `d + bt + pool` 이다 — 블록을 맞바꿔 `d0` 이 된 변형은 "0줄 차이"가 아니다.

## 디버그 스코프 읽는 법 — 인라인 호출 줄(`DW_AT_call_line`)·렉시컬 블록 (`status` · `cmp --calls` · `variants` · `apply-patch`)
바이트가 같은 빌드는 `.debug_info` 도 같아야 하는데, 그 일부는 **줄 표에 드러나지 않는 방식으로** 소스를 따른다. 코드가 있는 함수 항목 아래에 컴파일러는
인라인한 호출마다 `DW_TAG_inlined_subroutine`(피호출 함수, 호출의 파일·**줄** `DW_AT_call_file`/`DW_AT_call_line`)을, 남겨 두는 안쪽 스코프마다 `DW_TAG_lexical_block` 을
스코프가 겹친 대로·코드 순서대로 적는다. 호출의 닫는 괄호를 다음 줄로 옮기거나, 두 문장을 한 줄로 합치거나, 인라인 함수 선언이 한 줄 내려가거나, 원형 없는 함수를 부르면
— 줄 행은 전부 그대로이고 함수도 일치인데 디버그 정보는 다르다. 원본에 함수의 디버그 정보가 있는 대상은 이 트리도 견준다(`scopes.py`).
```
$ recoder status
target        state SHA   match align diff missing renum foreign extra    calls  blk/d/x  …
app.lib       wip   DIFF    299     0   21       0     0       0     0    10/60    3/1/3
$ recoder cmp app -q --calls
call_line      orig=36  rec=36  MATCH  <calls 1 (line)>
      by offset   1 of 1 call site(s) pair with the original by where their code begins (the bytes of the function are the same): 1 with another call line
      call line   twice +0x8  original scopes.c:36 | rebuilt scopes.c:34
call_order     orig=68  rec=76  DIFF @+0x0(bytes)  <calls 1 (order)>
      call order  original: twice:43 pick:43 twice:19 | rebuilt: pick:43 twice:19 twice:43
      call moved  twice @scopes.c:43  original: call site 1 of 3 | rebuilt: 3 of 3
extra_block    orig=48  rec=48  MATCH  <blocks 1>
      lexical block  in the scope of the function: original 0 | rebuilt 1  (a nested scope that declares something - …)
inline_only    orig=36  rec=36  MATCH  <calls 1 (inline)>
      - twice @scopes.c:58  (the original alone has it)
decl_line      orig=20  rec=20  MATCH  <decls 1>
      declared    moved  original scopes.c:24 | rebuilt scopes.c:22
debug scopes: inline call sites differ in 3 function(s) (3 site(s)), lexical blocks in 1 (1), declaration lines in 1 (1), extents in 0 (0)  - of 6 function(s) with debug entries on both sides
```
| 표시 | 뜻 | 무엇이 움직이나 |
|---|---|---|
| `calls N (line)` | 트리의 같은 자리·같은 피호출 함수인데 호출의 `파일:줄` 이 다름 | 소스에서 호출이 놓인 줄. **어느 줄을 적는지는 컴파일러마다 다르다** — g++ 4.9 는 호출이 *끝나는* 줄(닫는 `)`), 같은 GCC 의 C 컴파일러는 함수 이름이 있는 줄. 원본 줄을 읽고 호출의 그 부분을 그 줄에 둔다(줄 고정·빈 줄·문장 합치기/나누기) |
| `calls N (order)` | 같은 호출 자리들이 다른 순서(`call moved … call site 3 of 11 \| rebuilt: 11 of 11`) | GCC 는 한 스코프의 항목을 코드가 시작하는 주소 순서로 적는데, **변수를 선언하는 스코프**는 — 자기 항목을 남기지 않아도(`-g1`) — 그 안의 인라인 호출을 한 묶음으로 자기 코드가 시작하는 자리에 둔다. 그래서 코드가 같은데 순서만 다르면 **선언이 다른 스코프에 있다**는 뜻이다: 변수를 함수 머리 대신 `if { }` 블록 안에 선언하면(또는 반대로 안쪽 선언을 함수 스코프로 올리면) 코드 바이트는 그대로이고 그 블록의 호출 자리만 옮겨 간다 — `variants` 로 시험한다(`scopes-only`, `scopes -N`) |
| `calls N (inline)` | 한쪽에서만 인라인된 호출, 또는 겹침이 다름(`- callee @파일:줄 (the original alone has it)`) | 인라인 결정 자체 — 대개 코드도 다르다 |
| `blocks N` | 한쪽에만 있는 `DW_TAG_lexical_block` | 디버그 정보가 남기는 안쪽 스코프. **`-g1` 의 GCC 는 함수를 선언하는 스코프만 남긴다 — 원형이 보이지 않는 함수를 불러 생긴 암시적 선언 포함 —**(그리고 struct/union/enum 형을 선언하는 스코프), `-g2` 는 선언이 있는 스코프 모두. `-g1` 에서 재빌드에만 있는 블록은 거의 원형 없는 호출이다: 원본이 가졌을 헤더에 원형을 선언한다(줄 수가 바뀌지 않게 기존 줄 끝에) |
| `decls N` | 함수가 선언된 줄 — 함수 자신 또는 인라인된 피호출 함수(`declared  callee  original h.h:154 \| rebuilt h.h:150`) —, 또는 한쪽에서만 인라인 함수의 인스턴스(`DW_AT_abstract_origin`)인 함수 | 함수 이름이 놓인 줄(선언자를 두 줄로 나눈 꼴). 인스턴스: 그 CU 어딘가에서 한쪽만 그 함수를 인라인함 |
| `extents N` | 인라인 호출·블록의 코드가 함수 안 어디서 시작하고 끝나는지. 함수 바이트가 같고 트리가 같을 때만 견준다 | 어느 명령이 그 인라인 호출에 속하는가 — 대개 줄 행 차이와 함께 온다. 혼자 나오면 같은 줄의 명령이 다른 스코프에 속한 것 |

* **수.** `status` 의 `calls F/N` 은 호출 자리가 다른 함수 수 / 다른 자리 수(줄이 다른 자리·한쪽에만 있는 자리·순서가 옮겨진 자리를 한 번씩, 옮겨지고 줄도 다르면 두 번 셈 — 바이트가 같은 함수는 오프셋 짝으로, 코드가 다른 함수는 순서 짝으로: 아래), `blk/d/x` 는 블록 / 선언 줄 / 범위가
  다른 함수 수다. `status -v` 가 함수와 세부 첫 줄들을 적고, 기록(`total.scopes`)에 남으며, 지난 기록보다 다른 항목이 늘면 다른 악화와 같이 **경고**(종료 코드 2)한다.
* **`cmp`** 는 함수의 등급 뒤에 `<calls N (종류) blocks N decls N extents N>` 을 붙인다 — 일치 함수에도(그래서 `-q` 가 그 함수를 남긴다). `--calls`(또는 `-d`)가 그 아래 세부 줄을 낸다.
  `--json`: `funcs[].scopes{calls, blocks, decls, extents, kinds, detail, bysite}`, `scopes.total`.
* **오프셋 짝(바이트가 같은 함수).** 순서 읽기는 두 열을 나란히 놓고 n번째끼리 짝짓는다 — 순서도 다른 함수에서는 엉뚱한 줄끼리 짝이 된다(`1103 | 1047`). 함수의 바이트가
  같으면 각 항목의 코드는 양쪽에서 같은 오프셋에 있으므로, 호출 자리를 **피호출 함수·겹침·코드가 시작하는 오프셋**(`DW_AT_entry_pc`/`low_pc` — 범위가 같으면 범위 전체, 한쪽이
  몇 바이트 먼저 시작하면 겹치는 범위)으로 짝지어 **그 호출의 원본 줄**을 바로 낸다:
  ```
  render_page    orig=1972  rec=1972  MATCH  <calls 32 (line, order)>
        by offset   37 of 37 call site(s) pair with the original by where their code begins (the bytes of the function are the same): 25 with another call line, 7 at another place in the order of the entries
        call line   sprintf +0x444  original page.c:1103 | rebuilt page.c:1102
        call moved  sprintf +0x472 @page.c:1104  original: call site 9 of 37 | rebuilt: 23 of 37
  ```
  `call line` 줄의 원본 줄에 호출(g++ 은 닫는 괄호, C 는 함수 이름)을 두면 된다. 줄 차가 없고 `call moved` 만 남으면 머리 줄이 `every call line is the original's, only the order of
  the entries differs` 라고 말한다 — 줄을 옮겨서는 안 움직이고, 선언이 놓인 스코프의 문제다(위 `order`). **이런 함수의 집계(`calls N`)는 이 짝의 수**다 — 줄이 다른 자리 +
  다른 곳에 놓인 자리 + 짝 없는 자리, 곧 머리 줄의 수(위 예 25 + 7 = 32; 순서 읽기는 차이가 가장 적은 짝을 고르므로 28 이었다 — 어느 호출끼리 짝이 되든). 반대쪽에서 코드가
  다른 곳에서 시작하는 자리는 남은 것끼리 순서로 짝짓고(`+0x60 | +0x70 (paired by order: its code begins elsewhere)`), 그래도 짝이 없으면 한쪽에만 있는 자리다.
  `status -v`·반영 경고의 세부도 이 줄들이다. 코드가 다른 함수는 오프셋이 뜻이 없어 순서 읽기뿐이고 집계도 전과 같다. (일치 함수의 수는 이 규칙 전 기록과 다를 수 있다 —
  scopes 판 4. 그때 `status` 는 소스가 안 바뀌었어도 `calls +N` 을 한 번 경고한다.)
* **`cmp --sites`** 는 세부를 24줄에서 자르지 않고, 차이가 있는 함수마다(함수를 이름으로 주면 차이가 없어도) **양쪽 항목 전체**를 표로 낸다 — 원본 순서대로 한 줄에 한 항목:
  `o#`·`r#`(각 쪽 호출 자리 열에서의 순번), `at`(시작 오프셋; 코드가 다른 함수는 `원본 | 재빌드` 각자의 것), 들여쓴 피호출 함수(겹침; `{}` 는 렉시컬 블록),
  호출 줄(같으면 하나, 다르면 `원본 | 재빌드`), 표시(`line`·`moved`·`extent`·`original only`·`rebuilt only`). 바이트가 같은 함수는 오프셋 짝, 아니면 순서 짝이다.
  `--json`: `funcs[].sites{by, n, rows[{o, r, depth, kind, callee, orig, rebuilt, at, marks}]}`.
* **`cmp --cases`** 는 호출 자리가 아니라 점프 표를 읽는다 — case 값이 어느 몸통으로 가는지, case 몸통이 소스에서 어떤 순서로 놓였는지. call_line 열이 다 맞아 보여도
  알 수 없는 것이다(아래 "점프 표 읽는 법").
* **`variants`** 는 지켜보는 함수마다 `scopes N`(모든 종류 합), 줄 끝에 컴파일한 CU 전체의 기준선 대비 `scopes +N` 을 보이고 `--rows` 가 세부 줄을 낸다. 코드와 줄 행은 기준선과 같고
  스코프 트리만 다른 변형은 **`scopes-only`** 다(전에는 `no-change` 였고, 그 점만 다른 변형들이 `= 이름` 으로 접혔다) — 닫는 괄호 줄만 옮기는 변형, 헤더에 원형을 더하는 변형을 이것으로 시험한다.
* **`apply`·`apply-patch`** 는 전후 전체 빌드의 트리를 견줘 `debug scopes (…): 10 / 60 -> 10 / 61` 과, 원본에서 **멀어진 함수를 경고**로(거부 아님 — 줄 행과 같음) 항목과 함께 낸다
  (JSON `scopes{known, before, after, worse[], closer[], moved[]}`). `run`·`crossport` 는 스코프 트리가 멀어지는 후보를 `better` 로 치지 않고(`mixed`), crossport 줄 표 단계는 줄 행은 그대로 두고
  트리를 가깝게 하는 후보를 `better` 로 받는다.
* **함수 찾기.** 짝은 비교기(fcmp)가 짓고, 디버그 정보에서는 주소로 찾는다 — `.o` 에서는 `DW_AT_low_pc` 재배치가 가리키는 구역과 오프셋으로. 그래서 클론(`.isra`·`.constprop`·`.part`),
  이름이 같은 static 함수, 링크 이름이 없는 C++ 함수(`-g1`)를 구분한다. 한쪽에만 있는 함수, 약한 심볼의 다른 CU 사본(foreign), 한쪽에 디버그 항목이 없는 함수는 뺀다.
* **범위.** 코드가 있는 함수 아래만 본다(형·변수·매개변수·단위 항목은 안 봄). 코드가 다른 함수의 항목은 그 코드 차이도 따른다 — 코드를 먼저 맞추고 남는 것을 읽는다.
  `[target.<이름>] features = { scopes = false }`(단위는 `[unit.<이름>] scopes = false`)로 끈다. 디버그 정보 없는 원본은 표에 `-`. 원본의 트리는 작업 폴더에 캐시한다(`cache/scopes_*.pkl`).
* 프로젝트 없이 두 파일만: `python -m recoder.scopes <원본> <재빌드 .o|ELF> [함수…] [--sites]`.

## 디버그 항목 차례 읽는 법 — 추상 인스턴스·함수 배출 순서 (`dies` · `early` · `status` · `apply-patch` · `variants`)

함수·줄 표·스코프 트리·구역 크기가 모두 원본과 같아도 링크본이 원본이 아닐 수 있다. `.debug_info` 의 컴파일 단위 바로 아래에는 코드가 있는
함수·변수·형과 함께, 어디선가 인라인된 함수마다 **추상 인스턴스**(`DW_AT_inline` 이 붙은 `DW_TAG_subprogram`)가 선다. 컴파일러는 추상
인스턴스를 그 함수를 **처음 인라인하는 순간** 적으므로, 그 차례는 소스 차례가 아니라 패스가 함수들을 처리한 차례다. 어떤 함수에 호출을 하나
더하거나, 잎 함수로 만들거나, 주소를 잡으면 손대지 않은 함수들의 처리 차례가 바뀌고 — `.debug_info` 의 바이트(오프셋)만 달라진다.

```
$ recoder dies app                 # 단위의 빌드 사본 링크본 ↔ 원본
app.lib against app.lib: 62 compilation unit(s) with 10026 entries compared - 3 entries in 1 unit(s) not at the place of the original
  main.cpp: 3 of 226 entries the two have stand at another place
      key_up                                       -3   abstract instance (written when the function is first inlined)
      memcpy                                       +23   abstract instance (written when the function is first inlined)
$ recoder dies app --cu main       # 그 단위를 항목별로 나란히(원본 | 재빌드, 다른 곳만)
$ recoder dies app out/v1/main.o   # .o 하나(variants --keep 이 남긴 변형) 또는 링크본
```

* **수.** 단위마다(`DW_AT_name` 으로 짝) 항목을 이름 차례로 견준다(`name` 함수·추상 인스턴스, `@name` 인라인 함수의 코드, `tag:name` 그 밖; 같은
  이름이 여럿이면 `#2`). *자리가 다른 항목* = 한 차례를 다른 차례로 바꾸려면 옮겨야 하는 가장 적은 항목(`+N` 뒤로, `-N` 앞으로) + 한쪽에만 있는 항목.
* **`status`**: `dies` 칸(단위 합; `-` 는 디버그 정보 없음), `-v` 의 `dies: …` 줄이 항목을 이름으로 적는다. 이전 기록보다 늘면 경고.
  `-v` 의 `order:` 줄은 자리가 다른 함수마다 그것을 정의하는 CU 를 붙인다(`video: conv#2 -1`).
  `status --no-build` 는 빌드 사본이 지금 소스의 것이 아니면(반영 뒤 등) `STALE COPY (<파일> differs from the copy)` 로 표시·경고(종료 2)하고 기록하지 않는다.
* **`apply` / `apply-patch`**: `debug info of the edit …: A -> B out of place` 줄. 어떤 단위의 **추상 인스턴스**(자기들끼리 견준 차례)가 원본에서
  더 멀어지면 `DEBUG-INFO REGRESSION` — 사유 `dies-regressed`, 링크 배치 관문처럼 `--force` 로만 넘기고 `--dry-run` 은 미리 알린다. 나머지 항목(코드가
  있는 함수의 자리·유무)은 세어서 이름만 적는다 — 그것은 함수 비교·배출 순서·링크 배치가 판정한다.
* **`variants`**: 컴파일한 CU 마다 원본 대비 두 수 — `order N`(.o 가 원본과 다른 자리에 배출한 함수)·`dies N`. 변형 줄은 바뀐 곳에
  `order A→B`·`dies A→B`(이름). 코드·줄 행·스코프가 기준과 같고 항목 차례만 다른 변형은 `no-change` 가 아니라 **`dies-only`** 이고, 차례가 다른
  변형끼리 `= 이름` 으로 접히지 않는다. 지켜보는 함수 거리가 그대로인 변형은 order·num·추상 인스턴스 차례가 원본에 가까워지면 `better`, 멀어지면 `worse`
  (전에는 둘 다 `same`). 링크 검사도 링크본의 함수 순서·항목 차례를 견준다(멀어지면 `LINK AWAY`).

**항목의 속성(`attrs`).** 항목이 원본 자리에 있어도 원본 항목이 아닐 수 있다 — 원본은 `static` 인데 `static inline` 으로 쓴 함수의 추상
인스턴스는 `DW_AT_inline 3`(inline 선언 + 인라인됨, 원본은 `1`), 매개변수 형이 `unsigned int`(원본 `int`), 선언 줄이 다른 경우. `.debug_info`
크기는 원본과 같고 함수·줄 행·차례 어디에도 안 보이며 SHA 만 다르다. 그래서 두 파일이 짝지은 항목을 속성 단위로(매개변수·지역·멤버·열거자까지)
견준다 — 코드에서 나오는 것(주소·location·ranges·frame base·`DW_AT_sibling`·인라인 호출/호출 자리의 줄과 그 아래 전부·최적화가 변수에 준
상수 값)은 뺀다. 참조는 가리키는 항목 이름으로, 파일 번호는 줄 표의 파일로 견준다.
* `recoder dies <단위>` 끝에 `attributes of the paired entries …: 2 differ in 1 unit(s)` 와 행(`ring_full DW_AT_inline 1 → 3`), `--json` 은 `attrs`·`attr_rows`.
* `status`: 칸이 `dies N (attrs M)`, `-v` 의 `dies:` 줄 뒤에 `attrs: …`. 늘면 경고.
* `apply` / `apply-patch`: `debug info attrs of the edit …: A -> B differ from the original` 줄. 두 빌드에 다 있는 항목의 속성 차이가 늘면 차례 관문과
  같은 `DEBUG-INFO REGRESSION`(사유 `dies-regressed`, 결과의 `attrs_away[]`; `--force` 로만 넘김). 전에는 없던 항목(변경이 더한 함수)은 처음 비교되는
  것이라 세지 않는다.
* `variants`: (base) 줄 `attrs N`, 변형 줄 `attrs A→B (…)`. 코드·줄 행·스코프·차례가 기준과 같고 속성만 다르면 `dies-only`, 가까워지는 변형은 링크
  검사가 지어 본다(`link: IDENTICAL to the original` — 마지막 `.debug_info` 바이트가 이렇게 드러난다).

**`bbro --prob` (GCC 4.6 덤프도).** `--freq` 는 블록 빈도를 바꾸므로 그 블록에서 나가는 간선이 다 같이 움직인다. 루프 회전 조건·두 후속 중
고르기처럼 **간선 하나**가 문제면 `--prob 122-123=85`: 그 간선 빈도 = 원천 블록 빈도 × 85 %, 나머지 간선이 남은 몫을 나누고, 따라 바뀌는 블록
빈도는 어림한다(`--no-flow`: 덤프 그대로). 덤프의 빈도는 프로파일을 어림한 시점의 것이라 뒤에 바뀐 확률(VRP 가 지운 죽은 가드)은 들어 있지 않다 —
그런 블록은 `--freq` 로 빈도를 직접 준다.

**차례가 어디서 오는가 — `recoder early`.** `-fdump-ipa-visibility`(`<소스>.NNNi.visibility`)의 `Symbol table:` 로 GCC 4.9 의
`ipa_reverse_postorder`(피호출자 먼저, 탐색 나무는 심볼 표 차례)를 그대로 돌려 early pass 가 함수를 처리하는 차례를 낸다.
`--einline <소스>.NNNt.einline`(`-fdump-tree-einline`)으로 컴파일러가 실제로 쓴 차례와 대조한다(다르면 종료 6 — 먼저 이것부터).
`--first` 는 함수마다 거기서 처음 인라인된 피호출자, `--tree`·`--callers F` 는 함수가 왜 그 자리에 있는지, `--addr F`·`--drop 피호출:호출`·
`--always F` 는 컴파일 없이 "주소가 잡히면 / 이 호출이 없으면" 을 답한다. 함수는 호출자를 따라 닿는 뿌리 가운데 심볼 표에서 가장 먼저 오는 것의
나무에서 처리되고, 주소가 안 잡힌 외부 공개 함수의 나무가 먼저(pass 0) 돈다. 덤프는 `recoder variants --dump="-fdump-ipa-visibility
-fdump-tree-einline" --keep DIR` 로 변형마다 남긴다. (검증: GCC 4.9.3 — 다른 판은 `--einline` 대조가 맞는지 먼저 볼 것.)

**`bbro --blocks` 의 두 번호**(GCC 4.7+): `bb N` 은 패스·로그·`Final order:`·`--freq`/`--prob` 가 쓰는 번호, `#M` 은 덤프의 블록 목록
(`Reordered sequence:` 뒤)에서 그 블록이 가진 번호다 — 패스가 최종 순서로 번호를 다시 매기므로 목록의 `basic block 122` 와 그 `pred:`/`succ:` 줄은 bb 122 가 아니다.

**`why` 이름 꼴**: 컴파일러가 떼어 낸 클론은 소스 이름 + 접미사로도 찾는다(`f.part.14`·`f.part` → `_Z1fjPPcPv.part.14`). `why <단위> <파일.o> [함수…]` 는
그 `.o`(변형 폴더에 남긴 것 등)를 단위의 원본과 견준다.

## 점프 표 읽는 법 — case 값 → 몸통, case 몸통의 소스 순서 (`cmp --cases`)

컴파일러가 `switch` 를 표 점프(`cmp rX, #N ; ldrls pc, [pc, rX, lsl #2]` + 주소 표, `addls pc, …` + 분기 표, `tbb`/`tbh`, Thumb-2 주소 표)로 만들면 표가 코드에 남는다: i번째 칸이
case 값 `최저값 + i` 가 가는 곳이다. `recoder cmp <단위> [함수…] --cases`(또는 `cmp <대상|원본 ELF> <파일.o> [함수…] --cases`)가 원본과 재빌드의 표를 나란히 놓는다:

```
pick_pins    orig=1420  rec=1420  DIFF @+0x28(target)  {tables 1 (source order differs, layout differs)}
      switch 1    at +0x94 | +0x94 (original | rebuilt): values 0..6, 4 bodies, lines of board.c - SOURCE ORDER differs: the case bodies of the original stand in the order 1,2,6 → 0 → 4 → 3,5+default, those of the rebuild 0 → 1,2,6 → 4 → 3,5+default - write them in the order of the original (…); layout differs (by address: original 4 0 1,2,6 3,5+default | rebuilt 4 1,2,6 0 3,5+default)
        case 0            +0x1c8 lines 318-321 | +0x2d0 lines 312-315  #17 #18 #40 #41 ...
        case 1,2,6        +0x2a0 lines 312-315 | +0x1f4 lines 318-321  #52 #53 #60 #61 ...
        case 3,5+default  +0x3fc lines 330-331 | +0x428 lines 330-331  "unknown board\n" log()
        case 4            +0xb8 lines 324-327  | +0xe4 lines 324-327   #17 #18 #40 #41 ...
        first lines, original: 1,2,6@312  0@318  4@324  3,5+default@330
        first lines, rebuilt:  0@312  1,2,6@318  4@324  3,5+default@330
jump tables: 1 in 1 function(s); the case bodies stand in another order in the source in 1: pick_pins
```

* **몸통**은 그 칸의 대상에서 닿고 다른 칸의 대상에서는 닿지 않는 코드다(switch 뒤 코드·합쳐진 꼬리처럼 몸통들이 함께 쓰는 것은 누구의 것도 아니다). 한 줄에
  그 몸통으로 가는 case 값(`default` = 표 밖의 값이 가는 곳, `3,5+default` = 3·5 칸도 거기로), 양쪽 시작 오프셋, 놓인 소스 줄, 내용 — 호출(lint 값 추적이 찾은 문자열 인자 포함),
  비교·적재하는 상수(`#17`), 인라인된 피호출 함수 — 을 적는다(다른 몸통과 구별되는 것부터).
* **줄**은 switch 가 쓰인 함수의 줄이다 — 인라인된 호출은 호출 줄(`DW_AT_call_line`)로 치고, 인라인된 함수 안의 switch 는 그 함수의 줄로 읽는다. 디버그 정보는 명령 단위로
  정확하지 않으므로(복사·병합된 블록은 온 곳의 줄을 그대로 가짐) 한 줄은 그 줄의 바이트를 다른 몸통의 두 배 이상 가진 몸통의 것으로만 치고, 범위는 가운데 줄 둘레에서 바이트의 9할을 담는 구간이다.
* **`SOURCE ORDER differs`** — 몸통을 줄 순서로 늘어놓은 것이 원본과 재빌드에서 다르다. 원본의 순서가 곧 **원본 소스에 case 몸통이 쓰인 순서**(추정; `first lines, original:` 에 몸통마다 줄)다.
  몸통이 모두 제 case 에 있고 디버그 정보의 call_line 열이 다 맞아 보여도 — 배치가 소스 순서를 따르므로 몸통을 거꾸로 쓰면 둘이 함께 뒤집힌다 — 코드는 다르다: **case 몸통을 원본 순서로 다시 쓴다.**
  한쪽에서만 다른 몸통이 흘러드는 몸통(그쪽에서 컴파일러가 합친 꼬리 — 상대 몸통의 줄을 가짐)과 둘 이상이 흘러드는 몸통(switch 뒤 코드: 바로 나가는 case)은 순서에서 빼고, 그 줄에 그렇게 적는다.
* **`CONTENT`** — 재빌드의 한 몸통 내용이 원본의 다른 case 의 것이고 그 반대도 그렇다: case 라벨 둘이 맞바뀐 것, 곧 다른 프로그램이다. 서로 맞바뀐 경우만 말한다(한쪽에서 커지거나 줄어든 몸통은 짝 하나만 달라진다).
* **`values grouped differently`** — 한쪽에서만 여러 case 가 한 몸통을 쓴다(컴파일러가 같은 몸통을 합쳤거나, 소스가 라벨을 한 몸통에 붙였거나). **`layout differs`** — 주소 순서. 블록 배치만의 문제라
  소스 순서가 같을 때는 "배치에 남은 차이"로 읽는다. `original only`/`rebuilt only` — 한쪽에만 있는 표(다른 쪽은 비교 사슬 — 인라인이 달라 case 가 줄었거나 컴파일러가 비교를 골랐거나).
  그 표의 몸통은 있는 쪽만 적는다(`+0x450 lines 216-217 | -`).
* **표 밖의 값이 가는 곳(`default`)**: 조건부 표 점프(`cmp rX, #N ; ldrls pc, …`·`addls pc`)는 낙하 자리(점프 뒤 `b default`)가, 무조건 점프(`tbb`/`tbh`)는 범위 cmp 와 점프 사이의 `bhi` 가 default 다.
  범위 cmp **앞**의 조건 분기는 범위 검사가 아니다 — `cmp r4, #153 ; … ; beq L ; sub r4, r4, #150 ; cmp r4, #6 ; ldrls pc` 는 switch 앞에서 값 하나를 따로 검사한 것(소스의 `if`). 최저값은 범위 cmp 앞의
  뺄셈이며, 컴파일러가 그 사이에 프롤로그를 끼워도(`sub r0, r0, #150 ; push {…} ; mov r4, r1 ; cmp r0, #6`) 읽는다.
* **줄 표가 없으면**(디버그 정보 없는 대상) 소스 순서는 못 읽는다: 값·내용만 견주고, 배치가 다르면 다른 자리에 놓인 몸통을 짚는다(`at another place among the others: 0`) — case 몸통이 쓰인
  순서가 배치를 정하는 요인의 하나이므로, 그 몸통을 소스의 다른 자리에 두어 보라는 단서다.
* 함수를 이름으로 주면 모든 표의 몸통 줄을, 아니면 다른 표만 몸통 줄을 낸다(`layout` 뿐이면 한 줄). `-q` 는 표가 다른 일치 함수를 남긴다. `--json`: `funcs[].cases[{at, n, low, bodies[{label, values,
  default, orig{at, size, lines, mid, file, entered, content, calls}, rebuilt{…}, rlabel, sim, content_of}], order{file, orig, rebuilt, first, same}, layout, flags, text}]`, `funcs[].cases_flags`,
  전체 `cases{tables, functions, order[], content[], values[], layout[], …}`.
* 표는 (칸 수, 최저값)이 같은 것끼리 차례로 짝짓는다 — 블록 배치가 달라 표의 차례가 바뀐 함수에서도 맞는 표끼리 만난다. 비교 사슬로 바뀐 switch 는 표가 없어 보이지 않는다.

## 스택 틀 읽는 법 — 틀 크기와 칸 (`cmp --frames`, variants 의 `frame`·`slots`)

두 빌드의 함수가 지역 변수 자리만 다르면 지역을 건드리는 명령마다 오프셋이 달라 diff 줄 수는 크고 원인은 안 보인다. `recoder cmp <단위> [함수…] --frames` 는 다른 함수마다 등급 뒤에 틀을 붙인다:

```
open_panel      orig=4104  rec=4112  DIFF @+0x8(bytes)   [frame 131516/131476 slots 7/15]
      slots (original → rebuild): sp+24 → sp+28 (6 of 7 uses); sp+52 → sp+48 (3 of 3 uses); ...
run_command     orig=9216  rec=9240  DIFF @+0x8(lit)     [frame 1180 slots 21/140]
      slots (original → rebuild): sp+360 → sp+528 (3 of 4 uses); sp+528 → sp+360 (4 of 4 uses); ...
```

* **`frame A/B`** — 프롤로그가 지역용으로 sp 에서 떼는 바이트, 원본/재빌드(같으면 수 하나): 프롤로그의 `sub sp, sp, #N`, 즉치 하나에 안 들어가면 둘 다 합쳐서(`sub sp, sp, #0x20000 ; sub sp, sp, #444` = 131516),
  바로 앞에서 리터럴로 적재한 레지스터를 빼는 꼴도. 앞에서 push 하는 양이 다르면 `push A/B` 가 붙는다. push **앞**의 `sub sp`(Thumb `sub sp, #16 ; push {…}`)는 값으로 넘긴 구조체의 인자 레지스터를
  저장하는 영역이라 어느 쪽에도 안 센다. `-` 는 읽지 못한 프롤로그 꼴.
* **`slots N/M`** — 두 명령열을 명령의 **꼴**(니모닉·조건·피연산자 종류; 레지스터와 sp 오프셋은 빼고, 호출은 대상 이름)로 정렬하고, 양쪽이 칸을 쓰는 정렬 짝(`[sp, #N]`, `add rX, sp, #N`)마다 "원본 sp+X = 재빌드 sp+Y"
  로 읽는다. 짝이 지어진 원본 칸 M 개 가운데 N 개가 주로 다른 오프셋과 짝이다. 틀이 커져 함께 밀린 칸(제 오프셋 + 틀 차)은 세지 않는다. 아래 줄이 많이 쓰인 것부터 이름을 댄다.
* **읽는 법**: `frame` 이 다르면 재빌드에 지역·임시가 하나 더 있거나 덜 있다 — 차가 그 크기다(4·8: 스필 칸·정렬, 24: 원본이 따로 두는 객체를 재빌드가 다른 것과 한 칸에 둠). `frame` 이 같고 `slots` 가 크면 같은
  지역이 다른 순서로 놓인 것이다. 컴파일러는 같은 크기의 칸을 변수를 만나는 순서로 놓으므로 **선언 순서**가, 임시는 그것을 만드는 코드의 순서 — **switch 의 case 몸통 순서, if 의 두 갈래 순서** — 가 정한다.
  칸이 원본 자리에 오도록 그 순서를 맞춘 뒤 diff 를 다시 읽는다.
* **한계**: 짝은 코드 위치를 따른다 — 같은 모양 몸통이 여럿인 함수는 일부가 엇갈려 짝지어지고, 코드가 많이 다른 함수는 정렬이 나쁘다(`2 of 9 uses`). 변형끼리 견주는 척도이지 변수 개수가 아니다. 코드가 다른
  함수에만 붙는다. `--json`: `funcs[].frame{frame, push, slots, of, pairs, unpaired}`. capstone 필요.

`recoder variants` 는 지켜보는 함수(다른 것)의 칸에 같은 수치를 넣는다 — `DIFF d310 bt9 4104/4112 rows 12 frame 131516/131476 slots 7/15` — 변형 줄에서는 기준선 대비 바뀐 수치를 `frame 444/404→412`·
`slots 40→28/140` 로 적고, `--rows` 는 그 아래에 칸 이름을 낸다. 판정에는 들어가지 않는다(틀이 맞는 변형이 `mixed` 로 보일 때 틀 수치로 가른다).

## variants 쓰는 법
`recoder run` 은 패턴 지식에서 변형을 만든다. `recoder variants <대상> <명세>` 는 **직접 쓴 변형**을 받는다: 변형마다 소스 글 치환 몇 개. 변형을 사본에 적용해 관련 CU 만
컴파일하고(병렬, `run` 과 같은 캐시) 표 하나로 보여 준다. 소스는 건드리지 않는다.
```python
# spec.py — 파이썬 파일은 그대로 실행된다(반복문·도우미로 목록을 만든다). 같은 이름을 가진 .json 도 된다
# 명세로 읽는 이름은 대문자 그대로인 FILE · BASE · VARIANTS(또는 V) · FUNCS · CU · ENCODING · DUMP 뿐 — 그 밖의 이름(base, file, k …)은 마음대로 쓴다
from recoder.variants import grid, insert_each
FILE = 'codec.c.src'                        # 치환의 기본 파일(src 폴더의 이름; `codec.c` 로 적어도 찾는다)
FUNCS = ['find_slot']                       # 지켜볼 함수(없으면 치환이 건드린 함수)
VARIANTS = {
    'early': [('    int r = -1;\n', '    int r = -1;\n    if (n == 0) return r;\n')],       # (old, new): old 는 정확히 한 번 있어야 한다
    'both':  [('    int r = -1;\n', '    int r = -2;\n'), ('util.c.src', 'x + 1', 'x + 2')],  # 여러 치환, 다른 파일은 (file, old, new)
    'opt':   dict(edits=[('r = i;', 'r = i; break;')], extra='-fno-tree-vrp'),                  # 그 변형에만 컴파일 옵션 추가
}
DUMP = '-fdump-tree-optimized -fdump-rtl-expand'    # (선택) 기준선을 포함한 모든 컴파일에 주는 옵션 — 덤프용. --keep 폴더에 덤프 파일이 남는다(명령줄 --dump 로도)
VARIANTS.update(grid('return r;', 'return {v};', v={'plain': 'r', 'cast': '(int)r'}))           # 선택지마다 변형 하나(여러 자리면 곱)
VARIANTS.update(insert_each({'a': '    int r = -1;\n', 'b': '    r = i;\n'}, {'1': '    if (n < 0) n = 0;\n'}))   # 앵커마다 그 뒤에 줄 넣기
```
```
$ recoder variants app spec.py -j 8 [--list] [--only a,b] [--sort] [-q] [--fn 함수] [--cu CU] [--keep 폴더] [--dump 옵션] [--rows] [--full best|all]
                              [--types 함수[,함수]] [--kinds ret,param,local,cast] [--to width|sign|both|all] [--alias 이름=형] [--with 변형[,변형]] [--emit 파일]
variants of app: 7 - CU codec - watched: find_slot
  (base)              cu 6/11   find_slot DIFF d9 bt2 48/56 rows 1
  early     match     cu 7/11 (+1)   find_slot MATCH
  both      worse     cu 6/11   find_slot DIFF d11 bt2 48/60 rows 1 (+2)   also changed: scale MATCH->DIFF
  opt       better    cu 6/11   find_slot DIFF d4 bt0 48/52 (-7)
  plain     no-change the code and the line rows are those of the baseline
  cast      no-change = plain
  a1        bad       edit 1: the old text occurs 2 time(s) in codec.c.src, expected 1: '    int r = -1;\n'
  b1        worse     cu 6/11   find_slot DIFF d12 bt2 48/60 rows 2 (+3)   rows +1 line +0
match 1 / better 1 / worse 2 / no-change 2 / bad 1  (7 job(s))
```
* 칸 = 함수의 등급, `d`·`bt`(위), 원본/재빌드 크기, `rows N`(줄 행 거리), 괄호 안은 기준선 대비 거리(`d + bt + pool`) 변화.
* **`same` 은 거리이지 코드가 아니다** — 등급·수치·크기가 기준선과 같은데 바이트가 다른 함수는(지켜보든 아니든) 변형 줄에 이름으로 나온다:
  `bytes-changed: read_block.part.10 101 B - the grade and the size of the baseline, other code bytes`(`N B` 는 `--keep` 일 때 — 남긴 `.o` 두 벌에서
  같은 오프셋의 다른 바이트 수; `(relocations)` 는 바이트는 같고 재배치만 다름). `--json`: `bytes_changed[]`.
* **자리만 다른 줄 행** — 코드가 일치하는 함수는 원본 행을 개수까지 그대로 가지면서 다른 오프셋에 둘 수 있다(`rows 0` 인데 `line` 에 잡힘, `status -v` 의
  `0 (the rows of the original at other places: 2)`). `--rows` 가 함수 줄 아래에 `2 row(s) at another place than in the original - offset and row,
  original | rebuild: +0x1a 1234 | +0x1a 1240; …` 로 오프셋 쌍을 적는다.
* **링크본 SHA** — 링크 검사가 지은 변형은 줄 끝에 늘 `sha256 <값> (the file of the baseline, byte for byte | another file than the baseline's <값>; original <값>)`.
  배치 수치가 기준선과 같아도(`link = (the figures of the baseline)`) 바이트가 같은지는 이것으로 본다. 원본과 같으면 `link: IDENTICAL to the original (sha256 …)`.
* **지시 핀 `@#N` / `@#`** — 줄 핀 `@N` 은 생성 파일의 줄이라 뒤로 못 간다(`@553 unreachable (already 556 lines)`). 블록 차례를 줄 번호와 다르게 쓸 때는
  앞 줄 번호로 세어야 할 블록 앞에 `@#514`(그 자리에 `#line 514` 생성), 블록 뒤에 `@#`(`#line <그 지시문의 생성 줄 + 1>` — 파일 줄로 복귀)를 쓴다. `@#N` 뒤에
  보통 핀 `@M` 이 오면 저절로 복귀한다(M 앞 줄이 `#line M`). 지시문마다 한 줄을 차지하므로 그 구간에 빈 줄이 있어야 한다. `--keep` 폴더의 파일에는
  `#line` 이 들어 있고, `apply-patch` 도 편집본의 `@#` 를 같은 식으로 바꿔 반영한다.
* **대상 이름** — 모든 명령이 대상을 설정의 이름·빌드 단위 label·원본 파일 이름 어느 것으로도 받는다(`variants prog.exe spec.py` = `variants prog spec.py`).
* **`--json` 은 문서 하나뿐** — 진행 줄 등 표준 오류로 가던 글은 문서의 `stderr[]` 에 들어간다(`2>&1` 로 합쳐 읽어도 JSON 하나).
* **`rows N` 은 `apply-patch` 의 줄 행 검사와 같은 수다**: 함수의 줄 표를 (파일·줄·판별자 `/dN`·문장 시작이 아닌 행 `!`) 의 다중집합으로 보고(오프셋은 뺌) 원본과 다른 행 수 —
  같은 줄이라도 판별자가 다르거나 행 개수가 다르면 센다. 그래서 `variants` 에서 `rows 13 → 16` 인 변형은 `apply-patch` 도 `13 -> 16 (farther)` 로 말한다. 줄 끝의 `rows +N line +M` 은
  컴파일한 CU 의 모든 함수에 대한 같은 합의 변화와, 코드가 일치하는데 줄 표가 다른 함수 수의 변화. 코드는 같고 행만 바뀐 변형(`rows-only`)은 어느 함수의 행이 바뀌었는지
  붙는다(`rows +0 line +0 (rows changed in find_slot)` — 거리는 같아도 표가 달라진 것). `--rows` 는 변형마다 지켜보는 함수의 행을 이름으로 적는다:
  `find_slot rows 7: the original has more of 33, 33/d2, 34, 39; the rebuild has more of 33/d3, 34/d1, 38   | against the baseline: lost 33/d2, new 33/d3`
  (원본에 더 있는 행 / 재빌드에 더 있는 행 / 기준선과 견줘 잃은·생긴 행; `x3` 은 세 번). JSON 은 칸마다 `rows`·`nrows`·`rows_missing`·`rows_surplus`·`rows_lost`·`rows_new`·`rows_changed`,
  예전 잣대(코드가 있는 줄의 집합)는 `lines`·`lost`·`surplus` 로 남는다.
* **같은 CU 의 다른 함수.** 큰 CU 에서는 한 함수의 수정이 다른 함수를 바꾼다 — 함수들 사이의 자리(컴파일러가 함수를 내보내는 순서 = 링커가 놓는 순서)나 코드(단위의 인라인 예산):
  ```
    stack3    mixed     cu 41/46   parse DIFF d301 bt21 2664/2612 (-12)   num 0→2 (order: Reader::flush +1)
    stack1    worse     cu 40/46 (-1)   LOST MATCH: Reader::find   parse DIFF d313 bt20 2664/2612   also changed: Reader::find MATCH->DIFF
  ```
  `num A→B` 는 컴파일한 CU 의 num(`status`·반영 경로의 그 수 — 번호 붙은 심볼, 함수 순서로 재는 대상(`numgap = "order"`)은 함수 배출 순서가 원본에서 얼마나 먼가)이 기준선과 달라졌다는 것,
  `(order: f +1)` 은 기준선과 견줘 다른 자리에 내보내진 함수(뒤로 `+`, 앞으로 `-`; 옮겨야 하는 최소 함수)다 — num 이 그대로여도 순서가 바뀌면 적는다. `LOST MATCH: f` 는 기준선에서 일치하던
  같은 CU 의 함수가 깨졌다는 것(지켜보든 아니든; 칸 **앞**에 적고 `also changed` 에서도 맨 앞). `(base)` 줄은 기준선 num 이 0 이 아니면 `num N` 으로 끝난다. JSON: `num`·`dnum`·`order[{func, cu, by}]`·`lostmatch[]`.
  쌓기(`--with`)·탐욕 스크립트는 이 표시가 붙은 줄을 거른다 — `.text.*` 순서를 따로 대조할 필요가 없다.
* 판정: `match`(지켜보는 함수가 새로 일치) · `better`/`worse`(지켜보는 함수의 거리; 일치하던 함수가 깨져도 worse) · `same`(코드는 달라졌는데 거리는 같음) ·
  **`mixed`**(거리는 줄었거나 새로 일치했는데 **값을 치름** — 지켜보는 함수의 크기가 원본에서 더 멀어짐(`size gap 4→12`), 함수 배출 순서가 원본에서 더 멀어짐(`num 0→2`), 같은 CU 의 일치 함수가 깨짐(`LOST MATCH`)) ·
  **`suspect`**(거리는 줄었는데 **부호 민감 명령이 원본에서 더 멀어짐** — 칸에 `sign 0→1 [cc.s 6→5 (original 6)]`: 줄이 준 것이 `len < 0` 검사가 사라졌거나 두 본문이 합쳐진 탓일 수 있다. 동작 변경부터 의심할 것) ·
  `illusory`(CU 일치 수는 늘었는데 지켜보는 함수는 일치도 가까워짐도 없음 — 수정 뒤 함수들의 정렬이 맞았을 뿐) ·
  `rows-only`(코드는 같고 줄 행만 바뀜) · `no-change`(코드·줄 행이 기준선과 같음) · `error`(컴파일 실패) · `bad`(치환이 안 맞음: old 가 없거나 횟수가 다름 — 그런 변형은 빌드하지 않는다).
  `= 이름` 은 앞 변형과 코드가 같고 **모든 함수의 줄 행 목록(줄·판별자·문장 여부·오프셋)까지 같다**는 뜻(판별자만 다른 두 변형은 따로 나온다), `also changed` 는 지켜보는 함수 밖에서 등급이나 크기가 바뀐 함수
  (`N more with other bytes, the same grade and size` 는 대개 자리만 밀린 함수: 패딩, 이웃 함수로 가는 분기).
* **`sign` 칸(부호 민감 명령, `signs.py`)**: 함수의 명령 가운데 부호에 따라 뜻이 달라지는 것 — 부호 있는/없는 조건(`cc.s` = lt·ge·gt·le, `cc.u` = hi·ls·hs·lo, `cc.n` = mi·pl; 블록 배치가
  blt 를 bge 로 바꾸므로 종류로 센다), `asr`/`lsr`(명령이든 피연산자 시프트든), `sxtb`·`sxth`/`uxtb`·`uxth`, `ldrsb`·`ldrsh`/`ldrb`·`ldrh`, `sdiv`/`udiv`, `smull`/`umull`, `vcvt.s32.f64` 같은 변환,
  `call:__aeabi_idiv`/`__aeabi_uidiv`·`__aeabi_i2d`/`ui2d`·`d2iz`/`d2uiz` 같은 런타임 도우미 호출 — 을 다중집합으로 세어 원본 함수와 견준다. `sign N` = 서로 다른 명령 수.
  `(base)` 줄 아래 `f sign 2: cc.s 3/2, cc.u 1/2 (original/rebuild)` 는 원본/재빌드 개수이고, 짝이 반대로 움직였으면(`cc.s` 하나 적고 `cc.u` 하나 많음) 어느 선언의 부호가 반대라는 단서를
  `->` 줄로 적는다. 변형 칸의 `sign 2→0` 은 원본에 가까워진 것(좋은 근거), `sign 0→1` 은 멀어진 것(`suspect`). capstone 이 없으면 이 칸은 없다.
* **형 바꾸기 일괄 `--types 함수[,함수]`**(함수는 소스 이름 `f`·`Class::method` 나 심볼; 여러 파일이 같은 이름을 정의하면 `파일.c:f`): 명세 없이(또는 명세의 `BASE`·`VARIANTS` 에 더해) 그 함수들의 정수형 선언 자리마다 변형을 만든다 — 반환형(정의 + 같은 파일·헤더의 원형, `Class::method` 는
  그 클래스 안의 선언), 매개변수(C 만: C++ 은 매개변수 형이 심볼 이름에 들어 있어 원본 이름이 답이다), 지역 선언(`static`·`const` 포함)과 `for (int i …`, 캐스트 `(int)x`·`static_cast<int>`·`va_arg(ap, int)`.
  한 줄에 여러 변수를 선언했으면 줄 전체(`all`)와 변수 하나씩 그 줄에서 쪼갠 꼴(`int a, b;` → `int a; long b;` — 줄 번호 유지)을 모두 낸다. 포인터·참조·함수 선언자·여러 줄 선언, `short`·`char`·
  `long double`, `sizeof(int)`, C++ 에서 주소를 넘기는 변수(`&x`)는 건드리지 않는다. 대상이 32비트(원본 ELF 클래스)면 `int`=`long`, 64비트면 `long`=`long long` 이 짝이다.
  `--to width`(같은 부호의 다른 표기: `int`↔`long`) · `sign`(부호만: `int`↔`unsigned int`) · `both`(기본) · `all`, `--kinds` 로 자리 종류, `--alias u32="unsigned int"` 로 프로젝트 typedef.
  이름은 `<함수>.ret.<형>` · `<함수>.arg.<이름>.<형>` · `<함수>.L<소스 줄>.<변수|all|cast_c열>.<형>`(형 = int uint long ulong llong ullong). `--list` 는 변형마다 무엇을 어떻게 바꾸는지
  (`codec.c.src:25 local i: int → long   int i;  →  long i;`) 보여 준다. 좋은 변형이 나오면 `--with 그_변형` 으로 BASE 에 넣고 그 위에서 다시 훑는다(조합). `--with` 는 명세 파일의 변형에도 쓴다: `--with X` 는 X 를 BASE 로 옮기므로 X 는
  더는 목록의 변형이 아니다 — `--with X --only Y` 는 X 위에서 Y 만, `--with X --only X` 는 `(BASE)` 줄(X 혼자 한 일)만 낸다(메모 `--only X: part of BASE by --with …`).
  `--only` 에 없는 이름을 주면 가까운 이름과 목록을 적은 오류다. `--emit 파일.py` 는
  만든 변형을 명세 파일로 써 준다(손으로 고쳐 다시 실행). 명세 파일 안에서는 `from recoder.variants import types` → `VARIANTS = types('대상', ['함수'], to='sign')`.
  같은 부호 안의 바꿈(`int`↔`long`)이 하나도 코드를 바꾸지 않으면 그렇다고 `note:` 로 적는다(GCC 4.9 이전은 두 형을 내내 한 형으로 다룬다 — `--to sign` 으로 뺀다).
  **부호를 바꾸는 변형(`(signedness)`)이 `better` 로 보여도 `sign` 칸이 멀어졌으면 `suspect`** 다 — 값은 unsigned 로 담고 부호 쓰임만 `(int)` 캐스트로 살린 꼴을 따로 시험할 것.
* **형 조합 `--combine line|K`**: 자리 하나씩 바꿔서는 둘을 함께 바꿔야 나오는 꼴을 놓친다. `--combine line` 은 변수를 여럿 선언한 소스 줄(`int n; unsigned int buf[2]; long kind; unsigned int raw;`, `int a, b;`)마다
  그 변수들의 형 조합 — 둘 이상을 동시에, 각자의 대안마다 — 을 전부 더한다(`--to all` 이면 그 줄의 격자 전체: 변수 4개면 4⁴ − 1 줄). 그런 줄의 단독 변형은 저마다 줄 전체를 바꾸는 편집이라 `--emit` 원자를
  손으로는 못 섞는다 — 조합은 편집이 아니라 자리에서 만들어 한 줄의 여러 바꿈을 새 줄 하나로 쓴다. `--combine K`(2, 3 …)는 훑는 자리 전체에서 2~K 개 조합(지역 + 캐스트, 호출자 지역 + 피호출 반환형).
  둘 다는 `--combine line,2`. 이름은 부분들을 이은 `f.L10.kind.uint+L10.raw.int`(다른 함수는 제 이름을 붙여 `f.ret.long+g.ret.int`), `--list` 에는 `combo kind+raw: long, unsigned int → unsigned int, int`,
  `--with` 로 BASE 에 넣는 것도 같다. 조합은 곱으로 는다: `--limit`(기본 2000)을 넘는 훑기는 개수를 적고 거절한다 — `--kinds`·`--to`·함수 수로 줄인다.
* **피호출 함수의 형 `--callees [N]`**: 이름 준 함수가 부르는 함수 가운데 같은 파일이나 헤더에 정의된 것의 반환형(원형 포함)과 매개변수를 훑기에 넣는다(N 단계, 기본 1): `get_level.ret.long`,
  `get_level.arg.pin.uint`. 피호출의 반환형은 호출자가 그 값을 변환·비교하는 꼴을 정하고, 인라인되면 매개변수 형이 곧 호출자 코드의 형이다 — 도우미 함수 머리의 형이 원본과 같아지기 전에는 호출자가 안 풀리는
  경우가 있다. 지켜보는 함수는 이름 준 함수 그대로다(제 심볼이 있는 피호출의 변화는 `also changed`·`LOST MATCH` 에). 효과 있는 피호출 변형은 `--with` 로 BASE 에 넣고 호출자를 그 위에서 다시 훑는다.
  헤더에 정의된 함수는 그 헤더를 포함하는 CU 가 모두 C 소스면 C 로 본다(매개변수도 바꾼다). 피호출의 지역·캐스트는 훑지 않는다 — 필요하면 그 함수를 `--types` 에 직접 적는다.
* `BASE` 가 있으면 `(base)` 아래에 `note: BASE: N edit(s) … are applied before every variant` 와 BASE 만 적용한 줄 **`(BASE)`** 가 나온다(`--keep` 폴더는 `_BASE/`). 변형이 BASE 의 치환을
  되풀이하면(`VARIANTS = {'a': BASE + […]}`) 오류다 — BASE 는 명세가 읽는 이름이니 보조 목록은 `base` 처럼 다른 이름으로. `FUNC`·`VARIANT`·`FILES`·`DUMPS` 처럼 명세 이름과 비슷한
  대문자 이름은 읽지 않으며 그렇다고 `note:` 로 알린다. 변형 이름은 글자·숫자·`_.+=,@-`(첫 글자는 글자·숫자·`_`; `_base`·`_BASE` 는 예약).
* 컴파일은 됐지만 컴파일러가 옵션에 대해 한 말(`warning: ignoring unknown option 'x' in '-fdump-tree-optimized'`)은 `(base)` 아래 `! the compiler about its options:` 와 변형 줄의
  `! compiler:` 로 표에 나온다(덤프 파일이 안 생긴 까닭). 옵션을 아예 거부하면(`unrecognized command line option`) 기준선은 실행 전체의 오류, 변형의 `extra` 는 그 변형의 `error`.
* 작업 프로세스가 죽으면(메모리 부족으로 강제 종료 등) 결과 없는 작업만 더 적은 프로세스로 다시 돌리고(`! a worker process died … running them again with 2 worker(s)`), 혼자 돌려도 죽는 작업만
  `error worker died` 가 된다 — 예전처럼 전체가 `BrokenProcessPool` 로 끝나지 않는다. (큰 `.bss` 를 가진 CU 에서 객체마다 그 크기만큼 메모리를 쓰던 문제는 고쳐졌다.)
* `--list` 는 치환이 맞는지만 확인(컴파일 안 함). 헤더를 고치면 그 헤더를 포함하는 CU 를 include 줄로 찾고, 못 찾으면 `--cu`. `--full best|all` 은 좋은 변형(또는 전부)에 사본 전체 빌드
  수치(전체 일치·line·num·크기·IDENTICAL)를 더한다.
* `--keep 폴더` → `폴더/<변형>/` 에 고친 소스 파일(`recoder apply-patch <대상> 폴더/<변형>` 이 받는 폴더 꼴)과 컴파일된 `<CU>.o`(`cmp`·`lint`·`exec --rebuilt` 용; 남긴 두 `.o` 는 `recoder cmp 폴더/a/<CU>.o 폴더/b/<CU>.o -q -d` 로 함수별 비교).
  **현재 소스를 같은 옵션으로 컴파일한 것은 `폴더/_base/<CU>.o`** 에 남는다(기준선 — 무변 변형을 따로 만들 필요가 없다; `VARIANTS = {}` 에 `CU = '…'` 만 적으면 기준선만 얻는다).
  컴파일 옵션이 만든 **덤프 파일**(`DUMP`·`--dump` 는 모든 컴파일에, 변형의 `extra=` 는 그 변형에)은 `.o` 옆에 제 이름으로(`codec.c.192t.optimized`), 컴파일러가 낸 글(경고, `-fopt-info`, 실패한 컴파일의 오류)은
  `<CU>.log` 로 남는다. `--dump` 값이 `-` 로 시작해도 그대로 쓴다(`--dump -fdump-rtl-ira` 또는 `--dump='-fdump-tree-all'`). 같은 폴더를 다시 쓰면 이름이 같아도 내용이 다른 변형은 다시 컴파일해 `.o` 와 덤프를 바꾼다.
* 파일은 바이트 그대로 읽고 쓴다: 글이 아닌 바이트와 CRLF 줄 끝이 보존된다(`\n` 으로 쓴 치환도 CRLF 파일에 맞는다). UTF-8 이 아닌 소스(예: 한글 주석이 cp949)는 `ENCODING = 'cp949'` 로
  치환 글을 그 인코딩으로 넣는다 — ASCII 만 든 치환은 인코딩과 무관하게 된다.

## why 읽는 법 — 차이의 종류 (`recoder why`)
`cmp -d` 의 `d`·`bt` 는 "얼마나 먼가"만 말한다. `recoder why` 는 "어떤 종류의 차이인가"를 말한다. 두 본문을 명령 하나씩 토큰으로 만들고(패딩·리터럴 풀 워드는 빼고, 리터럴 적재는 읽는 내용,
호출은 대상 이름, movw/movt 는 만드는 주소를 싣는다), 레지스터 이름과 sp 오프셋을 뺀 열쇠로 맞춘다: 순서를 지킨 맞춤 = 제자리 명령, 남은 것끼리 다시 맞춘 것 = **옮겨진 구간**, 그래도 남은 것은
더 느슨한 열쇠(상수·조건 제외)로 짝짓거나 한쪽에만 있는 명령이다. 짝마다 정확히 견줘 같음 / 레지스터만 다름 / sp 오프셋만 다름을 센다.
```
$ recoder why app find_slot
find_slot  DIFF  orig=1182 rec=1176 (-6 B)  d22 bt5
  kind: if-conversion
  shares (instructions): layout 35% (7), regs 30% (6), ifconv 25% (5), order 10% (2)
  instructions: original 377, rebuild 377 - 367 the same, 6 another register, 0 another sp offset, 0 both; 6 moved (4 to another block place, 2 inside a block); ...
  first difference: +0x1f0 (line codec.c:1089)  original `mov r3, r6` - conditional on one side only; the rebuild has `str r2, [sp, #0x28]` here (+0x200)
  ifconv: conditional execution: original 3 group(s), rebuild 4
          only the rebuild: +0x1f8 (line codec.c:1089) `itt hi; movhi r2, r6; movhi sl, r6`  <- the original has a branch `bls` at +0x1ee
  layout: 4 instruction(s) in 2 stretch(es) stand elsewhere: +0x232..+0x23c (lines codec.c:1051, codec.c:1052) -> rebuild +0x1d2 (3); ...
  regs:   6 paired instruction(s) differ in registers only ...   substitutions (original -> rebuild): r3->r2 x4, lr->r3 x2   one consistent renaming explains them: ...
  size:   rebuild -6 B against the original; 2 B of padding behind the function in the original
          unit: the functions of the rebuild are +8 B in sum against the original (8 larger, 6 smaller)
          the code behind the unit (timer_create) stands where it does in the original, 0 B behind the end of the unit: the unit can grow by 0 B before it moves ...
          matching this function alone (+6 B) moves what follows the unit - pair it with 6 B or more saved elsewhere: parse +32, flush +16
  try [ifconv] isolate --grid: ...
```
| 종류 | 뜻 | 세부 줄이 적는 것 |
|---|---|---|
| `align` | 등급 align — 패딩만 다름 | 앞 함수 크기가 원인 |
| `pool` | 명령·분기 대상이 같고 리터럴이 풀의 다른 칸에 | `cmp -d` 의 `pool N` |
| `regs` | 같은 명령, 다른 레지스터 | 치환 표(`r4->r5 x8`), **일관된 한 가지 이름 바꿈으로 설명되는지**(`reg-permutation` ↔ `reg-mixed`), 저장 레지스터 집합, 한쪽에만 있는 복사 |
| `slots` | 같은 명령, 다른 sp 오프셋 | 틀 크기·칸 짝(`cmp --frames` 와 같은 수치): `frame-differs` / `slot-swap` |
| `layout` | 같은 명령이 다른 자리의 블록에 | 옮겨진 구간(원본 오프셋·줄 → 재빌드 오프셋), 반전된 조건 분기(`bne \| beq`), 한쪽에만 있는 무조건 점프, `cbz` ↔ `cmp + beq`(분기 거리) |
| `order` | 같은 블록 안에서 순서만 다름 | 옮겨진 명령(저장이면 `store-order`: memset·초기화 문장 순서) |
| `ifconv` | 조건부 실행이 한쪽에만(Thumb `it` 블록, 조건 붙은 ARM 명령) | 어느 쪽(`only the rebuild` / `only the original`)·오프셋·줄·묶음 내용, 반대쪽의 분기(`<- the original has a branch bls at +0x1ee`) |
| `tail` | 점프·반환 앞 명령열이나 호출이 한쪽에 더 많음(교차 점프·꼬리 공유) | 꼬리 내용과 횟수(`x2 in the original, x1 in the rebuild`), 호출 수(`log 30/13`)와 그 뜻: `merged tails - same calls, likely the same behaviour` / `calls missing` / 미정 / 인라인 결정 차 |
| `sign` | 부호 민감 명령 수가 다름(`variants` 의 sign 칸과 같은 수치) | `cc.s 4/5, cc.u 7/6` — 표시(tag)로만 붙고 몫은 없다 |
| `data` | 짝지은 명령이 **같은 정적 객체를 앵커에서 다른 오프셋으로** 가리킴 — 단위의 정적 데이터 배치가 다르다(사이 객체의 크기·순서). 원인은 그 함수 밖에 있고 대개 여러 함수가 한 원인을 나눠 갖는다 | 두 명령과 객체 이름(`sub r2, r4, #0x240 \| sub r2, r4, #0x238 (__FUNCTION__ of f)`) |
| `const` | 짝지은 명령이 상수나 가리키는 심볼만 다름 | 두 명령 — **동작 차이 후보**(`recoder lint`) |
| `struct` | 위 어느 것도 아닌, 한쪽에만 있는 명령 | 양쪽의 처음 몇 개(오프셋·줄), `first difference` |

* **`kind`** 는 몫이 가장 큰 종류다. 다만 한쪽에만 있는 코드(`struct` + `tail`)가 20% 이상이거나, 한쪽에만 있는 조건부 실행(`ifconv`)이 20% 이상이면 그것으로 이름 붙인다(`named-by-cause`) —
  레지스터·자리 차이는 그 결과일 수 있기 때문이다. 몫은 `shares` 줄에 전부 나온다(명령 수). 90% 이상이면 `almost nothing else`, 다른 몫이 없으면 `nothing else`.
* **호출 수가 다를 때(`calls (original/rebuild): log 30/13`)** — 꼬리가 합쳐진 같은 호출인지, 한쪽에 없는 코드인지를 가른다. 여러 경로가 호출 하나를 함께 쓰면(교차 점프: 호출 뒤 명령이 같아 한 번만 둠)
  경로마다 제 인자는 여전히 따로 준비하고 그 호출로 점프한다. 그래서 호출이 많은 쪽이 호출 앞에서 싣는 것(문자열, 줄 번호 같은 상수)을 반대쪽에서 찾는다: 빠진 것이 없으면
  `kind: … (merged tails - same calls, likely the same behaviour)`(표시 `tail-merged`), 문자열이 없으면 `(calls missing)`(`calls-missing`, 그 문자열을 적음), 상수만 없으면
  `(merged tails or calls missing - not decided)`(`calls-unclear`), 한쪽에서만 부르는 피호출 함수가 있으면 `another inlining decision`(`inline-differs`: 반대쪽은 그 몸통과 그 안의 호출이 함수 안에 있다).
  확정은 `recoder exec <단위> <함수>`(다른 세계 0 = 동작 같음); `recoder lint` 는 경로마다 다른 인자를 한쪽만의 상수로 적을 수 있다.
* **`first difference` 와 `largest stretches that differ`**: 첫 차이는 주소 순서로 처음일 뿐이다 — 레지스터와 블록 자리는 함수 전체로 정해지므로 뒤쪽 차이의 **결과(증상)** 일 수 있다. 그 아래에 원본에서 다른 구간을
  크기순으로 적는다(한쪽에만 있는 명령·옮겨진 명령·다른 상수 수, 레지스터만 다른 것은 뒤로): `+0x938..+0x9d4 (lines 227, 228): 39 instruction(s) - 22 only the original, 4 stand elsewhere, 2 another register / sp offset; begins …`
  (`-v` 는 전부, JSON `spans[]`·`nspans`).
* **줄**은 원본 줄 표의 줄(`line 파일:줄`, CU 자기 파일이면 줄만), 재빌드에만 있는 것은 재빌드 줄 표의 줄. 줄 표가 없는 원본은 오프셋만.
* **`size` 줄**: 함수 크기 차, 원본에서 함수 뒤 패딩, 단위 전체의 크기 합(`+N B in sum`), 그리고 **링크 여유** — 재빌드 산출물에서 단위 코드 바로 뒤의 함수가 원본과 같은 자리에 있는지와 그 앞 패딩
  (`can grow by N B before it moves`). 여유보다 크게 늘리는 수정은 뒤 코드를 민다: `matching this function alone (+16 B) moves what follows the unit - pair it with 16 B or more saved elsewhere: …`
  (짝 후보 = 지금 원본보다 큰 함수들). 뒤 코드가 이미 원본 자리에 없으면 그 거리와, 이 함수를 맞추면 가까워지는지를 적는다.
* **`recoder why <단위>`**(함수 없이, 또는 `--all`)는 다른 함수 전부를 종류별로 묶은 표와 마지막에 종류별 개수·크기 합·링크 줄을 낸다. `-v` 는 함수마다 전체 글도. `--cu` 로 CU 하나만.
* **힌트**(`try [종류] 근거: 글`): 종류와 표시(tag)에 맞는 조언. 일반 조언은 패키지의 `knowledge/why.toml`, 프로젝트의 것(번호 붙은 해법)은 설정 `[knowledge] why = "파일"`
  (기본 `<프로젝트>/.recoder/knowledge/why.toml`)에 같은 꼴로 적는다 — 프로젝트 힌트가 앞에 나온다:
  ```toml
  [kind.slots]
  title = "스택 칸"                       # (선택) 종류 이름
  [[kind.slots.hint]]
  ref = "(396)"                           # 근거(해법 번호 등)
  text = "칸이 쌍으로 맞바뀌면 연속 memset 문장 순서를 뒤집어 본다"
  when = "slot-swap"                      # (선택) 결과에 이 표시가 있을 때만
  ```
  표시: `thumb` `arm` `size-larger` `size-smaller` `reg-permutation` `reg-mixed` `push-differs` `frame-differs` `slot-swap` `store-order` `ifconv-rebuilt` `ifconv-original` `calls-differ`
  `tail-fewer` `tail-more` `tail-merged` `calls-missing` `calls-unclear` `inline-differs` `sign` `equal-blocks` `data` `named-by-cause`.
* **한계**: 분류는 무엇을 시험할지 고르는 도움이지 증명이 아니다(일치 판정은 fcmp 만 한다). 맞춤은 코드 위치를 따르므로 같은 모양 몸통이 많은 함수는 일부가 엇갈린다. 심볼에서 먼 주소
  (표 기저 − 상수)는 그 자리에 우연히 있는 내용으로 읽힌다 — 두 쪽이 그 주소를 같은 변위로 같은 객체에 쓰면(색인을 더하거나 복사한 뒤에도) 같은 자리로 본다; 다르게 쓰이는 것은 여전히 `const` 로 보일 수 있다.
  링크된 파일에서 `movw`/`movt` 주소의 두 반쪽은 레지스터 복사와 (호출이 보존하는 레지스터면) 호출을 건너서도 짝짓는다. 틀 수치는 `cmp --frames` 의 한계를 그대로 갖는다. 확률이 원인인 차이는 `regs`·`layout`·`ifconv` 로 **증상**만 보인다 —
  어느 분기가 몇 %여야 하는지는 `recoder isolate --grid` 가 잰다. capstone 필요. `--json`: `funcs[]{kind, pure, kinds[[종류, 몫, 명령 수]], tags, counts, first, detail, moved, inverted, groups_only, tails, calls, subs, frame, sign}`, `spans[]{at, end, n, hard, only_original, only_rebuilt, moved, other, regs, lines, text}`, `nspans`, `tail_verdict(merged|missing|unclear|inlined)`, `tail_lost{strings, consts, side}`, `kinds{종류: [함수]}`, `sizes{net, larger, smaller, room}`.

## isolate 쓰는 법 — 함수 하나만 컴파일·비교, 표시한 분기만 확률 (`recoder isolate`)
확률 진단(`probe`, variants 의 `--param builtin-expect-probability=N`)은 한 컴파일에 적중률이 하나뿐이라 CU 안의 모든 `__builtin_expect` — 다른 함수의 것, 그 함수가 인라인하는 헤더·매크로의 것 — 이 함께
움직이고, 채점도 CU 전체다. `recoder isolate` 는 함수 하나만 본다.
```
$ recoder isolate app find_slot --grid [-j 12] [--marker auto|stmt|expr|both] [--full] [--probs 5,10,20] [--step 2] [--branch 3,9] [--pairs [auto|moving|lead]] [--inlined] [--fresh] [--level closure|data|unit] [--keep 폴더]
app find_slot [codec]  DIFF  orig=856 rec=852  d54 bt6   (1.6 s the CU)
  isolated at level closure: the function has the bytes of the reference - 16 of 269 function bodies kept, 0.5 s a compile
  marked branches only: yes - without its own __builtin_expect ('-D__builtin_expect(e,c)=(e)') the function has the bytes of the reference; a hit rate moves the marked branch alone
  grid: 19 branch(es), first at 1, 50, 99 % (of 9: 1, 5, 17, 30, 50, 70, 83, 95, 99), then at the whole list of 29 where the function is not the same at all of them ...
  branch                                             probability (% true) at which the function matches | else the smallest distance (now d54 bt6; d = instructions that differ, bt = branch targets, as `recoder cmp -d` and the status table count them)
  (s = statement marker: no temporaries, the probability of the way into the guarded block - a copy of the compiler proper;  e = expression marker: __builtin_expect on the condition)
  #9  L204 (src 185) if        strncasecmp(argv[1], …  s closer: d28 bt3 at 1..9   changes at 1..44, 56..99
  #12 L216 (src 199) for       i < 18                  e closer: d31 bt3 at 91   changes at 1..93, 97..99   [expression marker: the compiler's own first match for the branch (loop iterations) stands in front of the statement marker's predictor]
  #14 L220 (src 203) if||      n < 201                 e marker changes the code (structure, not probability): d58 bt6 at every probability tried (4, the natural 39 % among them), 6 instruction(s) from the reference - the probability of this branch does nothing   [expression marker: no place for a statement marker (an operand guards no block of its own)]
  #17 L239 (src 218) if        ret != 0                s does nothing (the function is the reference at every probability tried: 3)
  read as probability: 17 of 19 branch(es) (the marked function is the reference at some probability); marker changes the code: 2 (#14, #15); with the statement marker: 12
```
1. **기준(reference)**: CU 를 지금 소스 그대로 컴파일한다. 그 `.o` 의 함수가 "전체 빌드의 그 함수"다 — status 빌드 사본이 최신이면 그 `.o` 와도 견줘, 다르면 `!` 줄로 알린다.
2. **가지치기**: 사본에서 그 함수가 필요로 하지 않는 함수 몸통을 뺀다. 줄 수는 그대로다(`__LINE__`·줄 표가 안 바뀜): 보통 함수는 선언으로(`{ … }` → `;`), `Class::method`·초기화 목록 있는 생성자는 통째로
   지운다. 전처리 줄(`#if`·`#define`)과 `@N` 줄 고정은 남긴다. 남기는 것 = 그 함수 + 그 글이 이름을 언급하는 함수(되풀이). 수준:
   `closure`(그것만) → `data`(단위의 정적 데이터를 건드리는 함수도 — 앵커 데이터 배치가 코드의 오프셋에 드러난다) → `unit`(아무것도 안 뺌).
   **수준마다 그 함수가 기준과 같은 바이트인지(비교기, `.o` 대 `.o`) 확인하고, 같은 첫 수준을 쓴다.** 다르면 사유를 적는다: 호출 목록이 다르면 `another inlining decision: calls gone (inlined here, called in the
   full build): f`, 아니면 `recoder why` 가 두 본문 사이에서 본 것(`the code differs (const 59% + regs 37%) - offsets of static data …`). 어느 수준도 안 되면 `not isolable: …`(종료 코드 6) — 조용히 틀린 결과를 내지 않는다.
3. **표시한 분기만**: 사본을 `-D'__builtin_expect(e,c)=(e)'` 로 컴파일해 소스·헤더의 모든 `__builtin_expect` 를 없애고, 표기는 매크로가 건드리지 않는 `(__builtin_expect)(!!(조건), 1)` 로 쓴다.
   그래도 함수가 기준과 같은 바이트면(제 expect 가 컴파일러 기본 적중률에서 아무 일도 안 함) 적중률 N 은 표시한 분기만 N % 로 만든다 — **`neutral`**. 아니면 expect 를 그대로 두고 표기 없는 사본을
   적중률마다 컴파일한다(대조군): 이미 달라지는 적중률은 빼고 나머지만 읽는다 — **`control`**. 남는 적중률이 없으면 **`none`**(그 함수의 expect 를 표시 분기와 구분할 수 없음 — 사유를 적음).
   `--param` 이 없는 컴파일러(GCC 4.9 미만)는 probe 와 같이 `caps.expect_patch` 의 진단 사본으로 적중률을 준다. 그런 컴파일러에서 `neutral` 이 안 되면(문자열 클래스처럼 함수가 인라인하는 헤더 코드의
   `__builtin_expect(x, 0)` 이 블록 배치를 정하는 경우) **`split`** 을 먼저 시험한다: 컴파일러 본체는 기대값을 두 호출 자리에서 예측한다 — 조건이 거짓으로 기대될 때와 참으로 기대될 때. 진단 사본은 참 쪽 자리의
   예측기 상수를 표의 빈 first-match 항목("loop iterations" — 그 예측은 표의 적중률을 읽지 않는다)으로 바꾸고 그 항목에 적중률을 준다(코드 1바이트 + 표 4바이트, `tools/expectpatch.find_split`; 32비트 x86 본체만).
   그러면 `__builtin_expect(x, 0)` 꼴은 원래 확률 그대로이고 참으로 기대되는 조건만 N % 가 된다. 사본 소스는 `-D'__builtin_expect(e,c)=((c)?(e):__builtin_expect((e),0))'`(likely 꼴은 없앰)로 컴파일하고,
   표기 없는 사본이 적중률마다 기준과 같은지 대조군으로 확인한다 — 절반 이상 같으면 `split`, 다른 적중률은 뺀다(조건이 뒤집혀 참 쪽으로 가는 unlikely 가 있으면 50 % 아래가 빠진다).
4. **격자 `--grid`**: 함수의 분기(`probe` 와 같은 번호: if/while/for 조건과 `&&`·`||` 피연산자)를 하나씩 표시해 그 함수만 원본과 견준다.
   `MATCH at 91..95` / `closer: d28 bt3 at 1..9`(지금보다 가까운 최솟값과 그 확률) / `moves the function, never closer` / `does nothing`. `changes at …` 는 함수가 기준과 달라지는 확률 구간.
   기본 목록은 29점(if-변환 문턱 12.5·37.5·62.5·87.5 % 와 20 % 양쪽; `--probs`·`--step` 으로 바꿈)이고 **세 번에 나눠** 컴파일한다: 먼저 목록의 두 끝과 가운데(1·50·99 %), 셋에서 함수가 모두 같지 않은 분기만 성긴 목록
   (1·5·17·30·50·70·83·95·99)의 나머지, 성긴 점 전부에서 같지 않은 분기만 목록 전체. 아무 일도 안 하는 분기는 3 컴파일로 끝나고, 성긴 점 사이의 좁은 창(25 % 한 점 MATCH)도 성긴 목록 어딘가에서
   함수가 달라지기만 하면 찾는다. `--full` 은 예전처럼 모든 분기 × 모든 확률을 한 번에(`--step`, 9점 이하 목록도 통째로). `split` 방식은 성긴 점에서 50 % 아래가 이미 달라지면 기본 목록을 50 % 이상으로 줄인다.
5. **표시 두 가지 `--marker auto|stmt|expr|both`**: 분기에 확률을 주는 방법은 둘이다.
   * **문장 표시**(표의 `s`) — 조건이 지키는 몸통 머리에 두는, 컴파일러가 예측만 읽어 가고 아무 코드도 남기지 않는 문장: `do { continue; } while (0);`(앞단이 그 블록으로 드는 길에 예측기 "continue" 를
     적어 둔다 — 그 예측기는 표에서 50 %·결합형이라 문장만으로는 아무 일도 없다) 또는 `레이블: __attribute__((hot));`. **임시 변수가 생기지 않고 조건식은 손대지 않는다.** 컴파일러 본체의 사본
     (`caps.expect_patch` 에 `cc1`·`cc1plus`; 사본은 작업 폴더에만 만들고 툴체인은 읽기만 한다)이 그 예측기 하나를 적중률 N 의 first match 로 바꾸면 그 블록으로 드는 길이 다른 예측기와 무관하게 N 이 된다.
     단위가 1/10000 이라 "컴파일러가 원래 준 확률에 표시를 둔" 대조가 정확하다. 어느 문장을 쓰는가: C 와 GCC 4.6 의 C++ 는 `continue`, GCC 4.9/5 의 C++ 는 레이블(그 C++ 앞단은 `continue` 에 예측을
     적지 않는다; 레이블은 GCC 4.8 부터) — `caps.predict_marker` 로 바꿀 수 있다. 몸통이 떠나는 문장(`return`·`goto`·`break`·`continue`)뿐이면 레이블이 설 제 블록이 없으므로 if 문 **뒤**에 두어
     "몸통을 지나치는 길"(100 − N)을 표시한다.
   * **식 표시**(`e`) — 조건에 `(__builtin_expect)(!!(조건), 1)`, 적중률은 `--param builtin-expect-probability`(또는 본체 사본). 식이므로 함수에 임시 변수를 넣는다 — 그 뒤 임시 변수의 번호가 바뀌고,
     동률로 갈리던 레지스터 배정이 분기와 먼 곳에서 달라진다 — 그리고 `&&`·`||` 의 피연산자에 붙이면 컴파일러가 피연산자를 합치지 못한다.

   `auto`(기본)는 문장 표시가 식 표시와 **같은 뜻**인 곳마다 문장 표시를 쓴다: 단순 조건, 몸통이 제 블록인 `||` 조건(모든 피연산자가 몸통으로 든다), 몸통이 떠나기만 하는 `&&` 조건(모든 피연산자가
   몸통을 지나친다), 컴파일러가 한 검사로 만드는 조건. 문장이 마지막 피연산자만 뜻할 수 있는 곳(몸통 있는 `a && b`: 몸통으로 드는 길은 `b` 의 것)은 조건 줄에 식 표시를 두고 **마지막 피연산자 줄**에
   문장 표시를 준다. 나머지 피연산자는 제 블록이 없어 식 표시로 남고, 컴파일러의 first match 가 표에서 표시의 예측기보다 앞서는 분기("loop iterations"; 레이블이면 "loop exit"·"noreturn call" 등도 —
   줄에 무엇인지 적는다)도 식 표시다. 함수가 스스로 가진(또는 인라인하는 피호출 함수의) `continue` 는 같은 표 항목으로 예측되므로 **표기 없는 함수를 사본으로 컴파일한 대조군**을 둔다. 움직이면
   그 함수의 `continue` 를 사본에서 단순 점프(루프 몸통 끝 레이블로 `goto` — 같은 흐름, 예측 메모만 없음; 함수가 기준 그대로일 때만 채택)로 바꾸고, 그래도 움직이면(인라인하는 피호출·라이브러리 코드에 `continue` 가 있을 때)
   레이블로 바꾸거나(GCC 4.9/5), 문장 표시를 포기하고 식 표시로 남긴다(식 표시도 못 쓰는 함수면 안 움직이는 적중률에서만 문장 표시를 읽는다). `stmt`·`expr` 는 한쪽만, `both` 는 문장 표시 줄을 식 표시로도 재어 **둘이 갈리는 곳을 적는다**.

   어느 표시든 한 줄은 **표시한 함수가 어느 확률에선가 기준과 같은 바이트일 때만** 확률로 읽는다(`neutral`). 목록 어느 확률에서도 기준이 안 나오면, 컴파일러가 원래 그 분기에 주는 확률(CU 를 한 번
   덤프 옵션으로 컴파일해 profile 덤프에서 읽음 — 문장 표시는 정확한 값, 식 표시는 정수 %가 아니면 양쪽, 그래도 아니면 100 − N)에 표시를 두고 다시 컴파일해 판정한다:
   * `marker changes the code (structure, not probability): d439 bt44 at every probability tried (5, the natural 61 % among them), 83 instruction(s) from the reference - the probability of this branch does nothing`
     — 확률과 무관하게 늘 같은(기준과 다른) 함수: 표시가 코드를 바꿨고 이 분기의 확률은 아무 일도 안 한다.
   * `marker changes the code (structure, not probability): the reference comes back at no probability, the natural 28 % (d451 bt45, 20 instruction(s) from the reference) included; with the marker: best d434 bt44 at 93..99`
     — 확률에 따라 움직이지만 표시가 바꾼 것 위에서다: 수치는 "표시 + 확률".
   * `not verified (marker or probability)` — 위와 같되 자연 확률에 둘 수 없었다: 모르거나(덤프 없음, 인라인된 피호출 함수의 분기) 그 방식이 줄 수 없는 적중률이다(`split`: 50 % 아래).

   이런 줄은 `MATCH`·`closer` 집계에서 빠지고(그 표시로 나온 일치는 `MATCH with the marker … - not counted` 로만 적음), 끝의 `read as probability: 25 of 40 branch(es) …; with the statement marker: 25`
   줄이 믿을 수 있는 줄 수를 말한다. 식 표시만 쓸 때 흔한 원인 둘: 컴파일러가 한 검사로 접는 사슬의 피연산자(`a < 201 || a > 254` 는 범위 검사 하나 — 피연산자의 분기가 원래 없다: 조건 전체 줄을 볼 것),
   그리고 레지스터 배정이 임시 변수 번호에 걸려 있는 함수(어느 분기에 식 표시를 해도 움직인다 — 문장 표시는 안 움직인다). 본체 사본이 없는 `--param` 방식 컴파일러에서는 이런 줄에 `hot`/`cold` 레이블을
   두 끝(`never taken = …`, `always taken = …`)으로만 시험한다.
6. **짝 `--pairs [auto|moving|lead]`**: 두 분기를 함께 — 첫째는 참 N %, 둘째는 N % 또는 (opposite) 100 − N %(식 표시만: 한 컴파일의 적중률은 하나, 문장 표시의 표 항목도 하나), 같은 세 단계로 훑는다. 두 표시를 섞은 짝도 된다(`[expr+stmt]`). `moving`: 혼자서 함수를 움직이는(모든 확률에서 같지는 않은)
   분기끼리, `lead`: 혼자 가장 가까워지는 분기 × 나머지 전부(혼자서는 아무 일도 안 하는 분기 포함), `auto`(기본): 둘 다 그 순서로 `--max-pairs` 컴파일 안에서. **`--branch a,b,…` 로 이름 붙인 분기는
   혼자 무엇을 하든 모두 짝짓는다**(혼자 무변인 분기가 짝에서 일치를 완성할 수 있다). 표시가 중립이 아닌 분기가 낀 짝은 줄에 그렇게 적는다.
7. **인라인된 피호출 함수의 분기 `--inlined`**: 그 함수가 품는 소스의 함수 — 글이 이름을 언급하고, 소스에 정의가 있고, 기준 `.o` 에서 호출되지 않는 것 — 의 분기를 제 분기 뒤 번호로 넣어
   `[피호출] 조건` 으로 보인다. 거기 표시는 그 피호출 함수의 모든 사본에 선다.

   **컴파일 한 번의 비용**: 칸 하나 = 컴파일 한 번 + 비교 한 번. 여기 세 종류 툴체인에서 잰 값 — 컴파일러 본체 0.2~3 초(가지친 단위), 비교 0.03~0.2 초, 그리고 컴파일마다 만드는 컨테이너가 혼자면 0.25 초,
   열둘을 한꺼번에 띄우면 0.8 초(데몬이 하나씩 만든다). 그래서 한 실행의 작업 프로세스는 끝까지 남고, 저마다 작업 사본과 **상주 컨테이너 하나**를 둔다: 컴파일은 그 안으로 `docker exec`(0.06 초, 열둘 동시에도 같음),
   Wine 은 그 안에 wine server 를 띄워 둔다. 상주 컨테이너도 다른 것과 같은 이름 규칙이고, 실행 끝에 지우며, 명령이 끊기면 세션 정리로 지워지고, 1~2분 안 쓰이면 스스로 끝난다. 칸의 `.o` 는 한 번만 읽고 기준 `.o` 는
   읽은 채 둔다. `--no-stay` 는 예전처럼 컴파일마다 컨테이너(결과는 칸마다 같다).

   칸의 거리는 status 표·`cmp -d` 와 같은 표기(`d` 다른 명령, `bt` 분기 대상, `pool`)로 적고 순위는 그 합이다. **진행 줄**은 긴 구간에서 10초마다 stderr 로 나온다(`--json` 에서도; `--no-progress` 로 끔):
   `[isolate find_slot] grid, pass 3 of 3 (the whole list, 12 of 19 that move): 181/348 compile(s), branch 6/12, 0:41 elapsed, about 0:38 left`. 칸은 컴파일되는 대로 DB `cache` 표에 남으므로
   **끊긴 실행은 다시 부르면 거기서 이어진다**(`… (120 from the cache)`); `--fresh` 는 다시 컴파일한다.
* **분기 번호가 바뀌었다**: 분기 목록(`probe` 와 공유)은 코드만 읽는다 — `/* */` 주석(여러 줄 포함)·`//` 뒤·문자열·전처리 줄·`#if 0` 구간의 `if (…)` 는 분기가 아니고, 여러 줄에 걸친 조건은 분기다(피연산자도).
  그 전(isolate 첫 판·예전 probe)에는 주석 속 `if (…)` 를 셌고 여러 줄 조건은 못 셌다. **그때 적어 둔 분기 번호는 지금 다른 분기일 수 있다** — 줄(`L204`)과 조건 글로 대조할 것.
* **여러 함수 / `--all`**(status 빌드 사본에서 다른 함수 전부): 함수마다 `수준 · 표시 분기 방식 · 실패한 수준의 사유` 한 줄과 집계 — `app: 23 function(s) - level: closure 14, data 3, unit 6 - marked branches only: neutral 20, split 2, none 1`.
* 소스는 건드리지 않는다. 사본은 탐색 작업 폴더에 만들고 끝나면 지운다. `--keep 폴더` 는 `ref.o`(CU 그대로)·`<수준>.o` 를 남긴다(`recoder cmp 폴더/ref.o 폴더/closure.o 함수`, `recoder why`).
* **한계**: 여기서 찾은 확률은 측정값이다 — 소스는 자연형으로 그 확률에 닿아야 한다(`probe` 의 자연형 후보, 설명서 9절), 그리고 자연형도 식 표시처럼 임시 변수를 바꾼다. 문장 표시는 블록으로 드는(또는 지나치는) 길에 확률을 준다 — 컴파일러가 여러 분기로 남기는 `&&`·`||` 조건에서는 "모든 피연산자" 또는 "마지막 피연산자"이지(줄에 적힘) 그 밖의 피연산자 하나가 아니다. 두 단계 격자는 성긴 점 전부에서 함수가 같은데
  그 사이에만 있는 창을 놓친다(`--full` 은 안 놓침). switch 에는 `__builtin_expect` 가 듣지 않는다. 한 컴파일의 적중률은 하나라
  두 분기를 서로 무관한 확률로 둘 수는 없다(`--pairs` 는 N / 100 − N 조합까지). 가지치기는 함수 정의를 글로 찾는다 — 매크로가 만드는 정의는 못 보고 남긴다. `split` 에서는 표시 분기의 확률이 대조군이 같은 적중률(대개 50 % 이상)로 제한되고 `--pairs` 의 반대 방향 조합이 없다.
  `--json`: `isolated, level, levels[], marked{mode, unstable, valid}, probs, coarse, now, statement{kind(continue|label|null), why, unstable}, branches[]{k, at, cond, fn, how(stmt|expr|null), side(body|after), note, expr{marker, match, best, best_dbt, best_at, agrees, cells}(`--marker both`), marker(neutral|changes|unverified|error|none), const, same, match, best, best_dbt, best_at, moved, points, natural, with{match, best, best_at, at_natural, from_ref, closer}, label{never, always}, cells{확률: {grade, d, bt, pool, dist, rsize, same, ref_d}}}`, `summary{branches, trusted, statement, changes, unverified, none, match, closer, with_marker_match, label_match, disagree, pair_match, compiles}`, `pairs{mode, pairs, rows[]{a, b, opposite, why, match, best, best_dbt, best_at, alone, trusted}, jobs, cut}`, `inlined[]`.

## cmp 이름 꼴
```
recoder cmp app -q -d                         # 단위 app 의 빌드 사본 .o 전부(소스가 바뀌었으면 다시 빌드)
recoder cmp app.lib find_slot                 # 단위는 이름·라벨·원본 파일 이름 어느 것으로나, 함수는 심볼 또는 소스 이름(f, Class::method, method)
recoder cmp app --cu codec -q                 # 그 단위의 CU 하나만(`recoder cmp app codec.o` 도 같다; --cu 는 여러 번)
recoder cmp codec                             # 한 단위에만 있는 CU 이름이면 그 단위·그 CU
recoder cmp app out/codec.o [함수…]           # 대상(또는 원본 ELF 경로)과 .o 파일 하나
recoder cmp 폴더/a/codec.o 폴더/b/codec.o -q -d   # .o 둘(variants --keep 의 두 변형)
```
여러 단위에 있는 CU 이름(`cmp main`)은 `main is a CU of the build units app_v1, app_v2 - say which one: recoder cmp <unit> --cu main` 으로, 단위도 CU 도 파일도 아닌 이름은
가까운 단위 이름과 위 꼴을 적은 안내로 끝난다(종료 코드 1). 소스 이름으로 준 함수는 결과에 심볼 이름으로 나온다(`_Z9dev_writejPPcPv`).

## 컨테이너 이름
`docker run --rm` 은 컨테이너가 끝나면 지우지만 **시작에 실패했거나 기다리던 프로세스가 죽으면** 지우지 못하고, 남은 것은 이름이 무작위라 누구 것인지 알 수 없다. 그래서 recoder
명령 아래에서 뜨는 컨테이너는 모두 `<접두어><세션>_<pid>[_<n>]`(예: `recoder_s48213t9f3a1_48377_2`) 이름을 갖는다.
* 접두어 = 환경 변수 `RECODER_CONTAINER_PREFIX`(기본 `recoder_`, `[A-Za-z0-9_.-]` 3~48자). 작업마다 따로 준다: `RECODER_CONTAINER_PREFIX=job7_app_ recoder run app …` →
  `docker ps -a --filter name=^job7_app_` 로 그 작업 것만 보인다. 세션 = 맨 위 recoder 프로세스 하나(`s<pid>t<시작 시각>`), 그 아래 프로세스·빌드 스크립트·작업자가 함께 쓴다.
* 툴체인 플러그인은 자기 컴파일 컨테이너에 직접 이름을 붙인다. 빌드 스크립트나 래퍼 안의 `docker run` 은 **shim** 이 붙인다: recoder 가 자기가 띄우는 모든 것의 `PATH` 맨 앞에 작은
  `docker` 스크립트를 두고, 이 스크립트는 모든 호출을 진짜 docker 로 넘기되 이름 없는 `docker run`/`docker create` 에만 `--name` 을 더한다(직접 이름을 준 호출은 그대로).
* 지우기: 시작 실패(종료 코드 125 이상)·대기 중단 때는 그 자리에서 이름으로, recoder 프로세스가 끝날 때(오류·Ctrl-C·SIGTERM 포함) 그 세션 것 전부. 이 꼴의 이름만 지운다 —
  "접두어로 시작하는 것 전부"를 지우는 일은 없다. SIGKILL 로 죽은 실행이 남긴 것은 `recoder containers rm`.
```
recoder containers [--prefix P]           # 이 방식으로 이름 붙은 컨테이너와, 그 recoder 프로세스가 아직 도는지
recoder containers rm [--prefix P]        # recoder 프로세스가 사라진 것만 지움(--force: 그 접두어 전부)
recoder containers run -- sh build.sh     # 아무 명령이나 이름 붙이기를 켠 채 실행(그 아래 모든 docker run), 남긴 것은 끝날 때 지움
```

## exec 출력 읽는 법
`recoder exec` 는 원본의 함수와 재빌드의 같은 함수를 에뮬레이터(ARM·Thumb-2, softfp·hard-float 는 ELF 속성으로 자동 판별, IT 블록·VFP·
ldrex/strex)에서 **같은 세계**로 실행하고, 호출자가 관찰할 수 있는 것을 순서대로 견준다. 프로그램은 실제로 실행되지 않고 파일·장치도 건드리지 않는다.

```
recoder exec <단위> [함수…]                       # 원본 ↔ status 빌드 사본의 링크본(없으면 .o). 함수를 안 적으면 fcmp 가 일치로 보지 않는 함수 전부
recoder exec <원본 ELF> <재빌드 ELF|.o> [함수…]    # 파일 두 개(프로젝트 없이)
recoder exec app parse_cmd --rebuilt /tmp/v/app.elf   # 직접 링크한 변형
recoder exec app main --stop-at sleep:1               # 끝나지 않는 함수: 첫 sleep() 까지 견줌
```
함수마다 한 줄: `이름  DIFFERS|no difference|not compared  worlds N: same a, differ b, uninit c, cut d, arity e  coverage original x/y rebuilt x/y`,
차이가 있으면 첫 차이의 세계(입력)와 원본/재빌드 사건을 `- original:` / `+ rebuilt:` 로 보인다(`--show N`, 전체 사건열은 `--trace`).

* **세계** — 함수가 읽는 것 중 자기 코드가 아닌 전부: 인자, 참조하는 전역(심볼 이름으로 심으므로 주소가 달라도 같은 값), 바깥 호출마다의 반환값과
  출력 인자. 무작위로 뽑은 뒤 **덮개 유도 변이**: 새 명령에 닿은 세계를 남겨 인자·"n번째 호출의 반환값"·출력 인자·전역 씨앗을 바꿔 본다. `strcmp` 류가
  비교한 문자열은 인자 낱말이 된다. `--seed` 로 재현, `-n`·`--time` 으로 예산. 참조하는 전역은 리터럴 워드·`movw`/`movt` 쌍·**그 주소 + 상수 변위(섹션 앵커)**·
  GOT 칸에서 찾고, 두 빌드 중 어느 쪽이든 참조하는 객체를 양쪽에 같은 값으로 채운다.
* **세계가 스스로 찾는 것**(세계 설명에 `mem={자리: 값}` 으로 찍힘)
  * **비교 대상 상수** — `strcmp`·`strncmp`·`memcmp`·`strstr`(대소문자 무시 꼴 포함)가 파일의 상수와 블록 인자·이름 있는 쓰기 가능 객체 안의 바이트를
    견주면, 뒤 세계는 그 자리에 그 상수를 둔다(`mem={arg2+0x6088: "spidev"}` 채널 이름, `mem={&rx_line+0x0: "VOLT"...}` 정적 수신 버퍼 머리).
  * **비교 대상 수** — 새 코드에 닿은 세계는 레지스터 값의 출처를 기록하며 한 번 더 돌린다: 블록 인자·이름 있는 객체·세계 포인터 뒤 블록에서 읽은
    값을 상수(`cmp`·`cbz`·`tst`, `sub`·`uxtb` 를 거친 것도)나 다른 값과 견주면, 뒤 세계는 그 비교를 가르는 값을 그 자리에 둔다
    (`mem={arg0+0x0: 74565, &g_level+0x0: 9001}`); 점프 표 앞 비교면 표의 아무 값.
  * **포인터** — 세계의 워드를 포인터로 쓰다 fault 난 실행(읽기·쓰기·라이브러리 호출·레지스터 간접 호출)은 레지스터마다 값의 출처를 기록하며 한 번 더
    돌리고, 같은 세계에 그 자리의 포인터를 넣은 세계가 바로 뒤따른다: 0 블록·세계 워드 블록(이름 `p:<자리>` — 그 안의 자리도 같은 식으로 채워짐)·문자열·
    함수 포인터면 callback, 또는 그 바깥 호출의 반환값을 포인터로. 포인터를 넣어 fault 자리를 지나간 자리는 그 뒤 새 세계의 절반이 포인터를 갖는다.
    고쳐도 같은 명령에서 계속 fault 나는 자리(세계가 끝도 준 범위를 도는 루프)는 몇 번 뒤 그만두고, 고침 사슬은 12 단계에서 끝낸다. 객체를 돌려주는 프로그램
    함수는 호출마다 같은 블록을 돌려준다(getter). 피호출이 돌려준 클래스 객체의 워드를 대상 함수가 문자열·포인터로 쓰면 그때부터 그렇게 채운다.
  * **초기값** — 초기값이 있는 객체(표·기본값)는 세계 둘 중 하나에서 파일 그대로 둔다(두 빌드의 표가 다르면 드러나야 하므로). 나머지 세계에서도 파일
    주소가 든 워드는 그대로다. 초기값 없는 객체는 세계 셋 중 하나에서 0(프로그램 시작 상태)이다.
  * **점프 표의 case** — 세계의 정수는 함수가 비교하는 상수이고, 표 점프를 지키는 비교면 표의 값 전부다(`sub r3,#150; cmp r3,#73; ldrls pc,…` → 150…223).
* **C++** — 멤버 함수는 `this` 를 받는다: 세계 워드 블록의 첫 워드가 그 클래스의 가상 표(`_ZTV<클래스>+8`, 두 빌드에 다 있을 때)라서 가상 호출이
  메서드 이름의 바깥 호출이 된다(블록 크기는 코드의 오프셋이 닿는 만큼). 첫 인자 워드의 주소로 클래스 객체를 돌려주는 피호출(코드가 맹글 이름보다 한
  워드 더 읽음)은 그 코드가 거기에 쓰는 것을 세계가 채운다 — 문자열 생성자가 그 주소에서 돌거나 rep 포인터를 저장하면 COW `std::string`, 저장하는
  정수(대상 함수가 비교하는 상수에서)·실수 — 그리고 그 주소를 돌려준다. `models = ["cow-string"]` 이면 세계의 문자열이 모두 C 문자열이자 COW
  문자열이라, 세계 객체의 `std::string` 멤버는 그 워드가 문자열을 가리키기만 하면 유효하다. C++ 라이브러리 객체(`std::cout`, 빈 문자열 rep)와
  컴파일러 표는 채우지 않는다.
* **관찰** — 바깥 호출과 인자(문자열은 내용, `printf` 류는 **채운 결과**, 포인터는 가리키는 곳 `&심볼+8`·`heap2+0`·`argv`·`stack`), 스트림 출력,
  두 호출 사이에 바뀐 스택 밖 메모리(순 효과 — 호출 사이 저장 순서는 동작이 아님), 반환값(r0, r0:r1, d0). 글 안의 숫자가 실행 중 주소면
  `<stack>`·`<&표+4>` 처럼 뜻으로 바꿔 견준다(`%p` 로 찍은 포인터는 차이가 아님). 라이브러리 층이 직접 서식을 채운 글(`printf` 류 호출)은
  32비트 값의 `%x`·`%d`·`%u`·`%p` 변환마다 그 변환으로 읽는다(숫자만으로는 `%x` 로 찍은 포인터와 십진수를 가릴 수 없다). 출처를 모르는 글은 `0x…`·십진수,
  그리고 글자가 섞인 16진수만 읽는다. `read`·`recv`·`fgets`·`fread`·`readlink`·`getcwd`(fortify 꼴 포함)에 넘긴 버퍼는 주소로만 견준다 — 호출 전에 들어 있던
  내용(스택의 묵은 부분)은 인자가 아니다. 글이 아무도 쓰지 않은 바이트로 이어지면(안 채운 버퍼를 `%s` 로 찍음)
  거기 앞까지만 견주고 끝에 `…` 를 붙인다. `strlen`·`memcpy`·`sprintf` 같은 계산 함수는 모델이 실행만 하고
  사건이 아니다(`--strict` 는 모든 호출을 사건으로).
* **세계별 판정**

| 분류 | 뜻 |
|---|---|
| `same` | 관찰이 같음 |
| `differ` | 쓰레기 값 무늬를 바꿔도 남는 차이 — **동작 차이** |
| `uninit` | 한쪽이 아무도 쓰지 않은 값을 넘기거나 저장·반환함, 무늬를 바꾸면 차이가 사라지거나 옮겨 감(소스가 미초기화 변수를 읽는 경로), 또는 양쪽 다 이름 있는 객체도 글도 아닌 바이트를 보임(세계 값이 표 밖 색인·포인터로 쓰인 무효 입력). 재빌드의 차이가 아님. 이런 사건이 나와도 대조는 끝나지 않는다 — 그 뒤 사건도 계속 견주고, 뒤에서 나온 차이(한쪽만 하는 호출, 다른 상수 인자)는 쓰레기 무늬를 모두 바꿔도 같은 차이로 남으면 `differ` 다(사건 전체가 아니라 두 사건이 **다른 부분**을 견준다: 안 채운 버퍼로 만든 경로 글이 진짜 차이 옆에 있어도 된다) |
| `cut` | 실행이 끊김(걸음 상한, 세계의 널 포인터 같은 fault, 모델에 없는 명령)이고 끊긴 데까지는 같음. 양쪽이 함께 멈춘 세계는 따로 센다(`both stopped` 줄) |
| `arity` | 인자 수를 모르는 호출의 둘째 이후 레지스터만 다름, 또는 `ioctl`·`fcntl` 의 셋째 워드만 다름(호출에 따라 인자이기도 남은 값이기도 함) — 인자 수를 알려 줄 것(`--nargs`, `[exec] nargs`·`protos`) |

* 세계가 전부 끊기거나 걸러진 함수는 `not compared` 로 따로 센다(차이 없음이 아니다).
* **차이 없음 ≠ 같음.** 덮개(`coverage original 212/234`)가 닿은 명령만 견준 것이다. `-v` 는 원본에서 닿지 못한 주소 구간과 끊긴 이유를 보인다 —
  덮개가 낮으면 구동기(인자 지정·심기·훅)를 먼저 고친다. 어느 한 빌드라도 덮개가 30% 미만(`[exec] weak`)이면 그 줄에 **`WEAK`** 가 붙고 끊긴 이유가
  바로 아래에 나오며, 끝줄에 개수가, JSON 에 `weak: true` 가 들어간다 — 그런 "차이 없음"은 근거가 약하다.
* **끊긴 자리** — 끊긴 이유마다 위치가 붙는다: `fault: address N at +0x1c4, last call strlen`(fault 난 명령의 함수 안 오프셋 — 따라 들어간 피호출이면
  `<함수>+0x..` — 과 그 앞 마지막 바깥 호출), `fault: string at N at +0x49c in the call of strlen`(그 호출에 답하던 중: 오프셋은 호출 다음 명령),
  `steps in the loop +0x29c to +0x2b4`(걸음 상한 뒤 실행된 명령이 있던 구간 = 끝나지 않은 루프). `-v` 는 이유별 첫 세계를, JSON 은
  `cuts[{reason, build, n, world, input, func, offset, in_call, last_call, last_call_return, loop}]` 를 준다.
* **바깥 호출의 인자 수**는 lint v9 와 같은 순서: 원형 표(라이브러리 모델, `[exec] protos` 로 읽은 프로젝트 원형, lint 표) → 형식 문자열 → 링크된 원본의
  피호출 코드(결정적일 때; 수 안에서 피호출 함수가 읽지 않는 워드 — 64비트 인자 앞 채움 — 는 견주지 않음) → 맹글 이름. 아무것도 모르면 "앞 호출 뒤에
  쓴 레지스터"를 인자로 보고 첫 워드만 확실한 것으로 친다.
* **구동기(`--args`)**: `N`(정수) `?`(세계 정수) `Q`(64비트) `s:글` `S`·`S:a|b`(세계 문자열) `b:크기`(0 버퍼) `B:크기`(세계 바이트) `ctx[:크기]`(세계
  워드 블록의 주소) `v[:크기]`(값 전달 구조체) `d:X` `D` `F`(실수 — hard-float 면 VFP 레지스터) `f:심볼` `g:심볼` `null` `argc argv`·`argv:a|b|c` `a`(아무것) `cs`(GCC 5 앞 libstdc++ 의 `std::string` 객체) `this[:크기]`(C++ 멤버 함수의 객체 — 첫 워드가 가상 표인 `ctx`; 멤버 함수의 기본값).
  기본은 프로젝트 원형 → 맹글 이름 → 코드가 읽는 인자 워드 수만큼 `a`. `--cmd` = `argc argv ctx`.
  값 전달 클래스(`v`)의 크기는 이름에 없으므로 코드에서 얻는다: 함수가 읽는 인자 워드(레지스터 + 프레임 위 스택 워드)에서 다른 인자의 워드를 뺀 것
  (`v:0x11c ctx  (from: mangled name + the stack words the code reads)`). 세계의 정수는 함수의 범위 검사에서도 뽑는다: `sub r3, r0, #193 ; cmp r3, #18` →
  192…212, 짧은 범위면 그 안의 값 전부(뒤에 비트 마스크가 값을 하나씩 고를 수 있다).
  훅이 있으면 보고의 입력은 세계 생성값이 아니라 **함수가 실제로 받은 인자**다 — `hook args=[3, ["1", "@x", ""], arg2]`(`setup`·`args` 가 돈 뒤의 메모리에서 읽음:
  정수, 글, `argc, argv` 는 글 목록, 블록은 이름; 연속 호출은 `hook calls=N: …`). 함수 이름은 옵션 뒤에 적어도 된다(`exec <원본> --rebuilt X.o f1 f2`).
  **양쪽이 함께 멈춘 세계**: 원본과 복원이 둘 다 일찍 멈춘 세계는 한쪽만 멈춘 세계와 따로 센다 — `both stopped: in 57 of the 57 cut world(s) … 55 with the same kind of stop, 2 with another`
  (JSON `both_stopped{worlds, same, other, examples[]}`). 두 정지가 같다는 것은 종류·사유(수는 뺌)·정지한 호출·그 앞 마지막 호출·거기까지의 사건 수가 같다는 뜻이다(자리는 아님 — 두 빌드의 코드가 다르다).
  다르면 `another stop` 으로 종류 쌍마다 첫 세계와 양쪽 정지를 보여 준다. 이런 세계에서 견주는 것: 정지 전까지의 호출(늘 하던 대로)과, 양쪽이 **같은 호출 안에서 fault 로 끝났을 때 그 호출과 인자**
  (`end fault` 앞의 마지막 사건) — 호출 순서가 곧 소스 순서인 경우만: 메모리·스트림에 쓰는 모델 함수(`memcpy` 의 나쁜 포인터·터무니없는 크기), 함수가 아닌 수를 통한 호출(`call indirect(N)`).
  거기서 인자가 다르면 다른 호출처럼 `differ`. 읽기만 하는 함수(`strlen`·`strtod`)와 함수 자체 코드의 fault 는 종류만 견준다 — 같은 동작의 코드가 두 읽기를 어느 순서로든 할 수 있어서,
  인자·주소가 달라도 `another stop` 일 뿐 차이로 치지 않는다. 한쪽만 멈추고 다른 쪽이 계속 가면 예전대로 `cut`. 끊긴 세계에서는 마지막 호출 뒤의 저장을 견주지 않는다(fault 난 명령 앞뒤로 두 빌드의
  저장 순서가 다를 수 있음) — 이런 세계가 많은 함수는 세계를 fault 에서 떼어 놓는 구동기(훅)가 필요하다.
  **차이가 아닌 것·결과가 기대지 않는 것**: `free(NULL)`(널 포인터 `delete`)은 무동작이라 한쪽만 부르는 그 호출은 사건이 아니다 — 결과에 `ignored: free(NULL) one side ×22`
  로 세고, `--strict` 는 다른 호출처럼 견준다(해제하지 않은 블록은 그대로 차이). `open(path, flags, mode)` 의 mode(`openat` 은 넷째 워드)는 flags 에 파일을 만드는
  비트(`O_CREAT`, `O_TMPFILE` 비트)가 있을 때만 피호출이 읽는다 — 없으면 그 워드는 앞 계산이 레지스터에 남긴 값이라 견주지 않고(사건에 `-` 로 표시), 두 빌드의 값이
  다른 횟수를 `ignored: open() mode without O_CREAT ×169` 로 센다(`--strict` 는 견줌). `O_CREAT` 가 있으면 mode 는 인자이고 flags 는 언제나 인자다(`open` 3워드·`openat` 4워드 —
  원본에 링크된 C 라이브러리 코드가 몇 워드를 읽든). 인자 수를 피호출 코드에서 얻는 호출은 스택 인자도 견준다(피호출이 첫 분기 앞에서
  읽는 5번째 인자 포함). 같은 수가 두 파일에서 서로 다른 글의 머리에 닿은 경우, 그 앞 바이트까지 배치가 같을 때만 "바뀐 문자열 상수"이고 아니면 수다(저장한 화소·길이).
  함수의 결과는 같은 프로세스가 앞에 무엇을 돌렸는지와 무관하다(실행 사이에 힙을 비운다). 같은 단위의 명령은 나란히 돈다 — 사본이 낡았는지는 공유 잠금 아래에서 보고
  배타 잠금은 다시 빌드할 때만 잡는다; 기다려야 하면 `waiting for the build copy (…)` 를 찍는다.
  **`.o` ↔ 링크본 대조**는 링크본끼리와 같다: `.o` 의 섹션은 코드 먼저, 바깥 함수 자리는 코드 바로 뒤(`.bss` 가 아무리 커도 `bl` 이 닿음), 세계가 심는
  callback 은 어느 파일에서나 같은 주소(그 주소가 든 세계 워드가 두 빌드에서 같은 수), 글 안의 숫자를 한쪽만 주소로 읽어도 같은 글이면 같다.
  함수 안쪽(시작이 아닌 곳)에 떨어지는 값은 수로 보이고 수로 견준다(`80000` — `함수+516` 이 아님).
  **"주소가 든 워드"는 두 파일 모두에 묻는다.** 모르는 피호출이 포인터 인자로 쓰는 것을 흉내 낼 때 주소가 든 워드는 건드리지 않는데, 자기 파일에만 물으면
  두 빌드가 같은 수로 가진 워드(글의 두 글자 `'E', 0, '2', 0` = 0x00320045)가 큰 파일 안에만 떨어질 때 한쪽은 포인터, 다른 쪽은 아님이 되어 한쪽만 쓰기가 일어나고
  그 뒤 메모리가 갈린다(같은 코드인데 `call parse("2")` ↔ `call parse("1")`). 어느 한 파일의 주소이면 양쪽 모두에서 주소로 본다 — 크기가 다른 링크본끼리도 같다.
  **세계의 수를 주소로 쓴 저장**이 두 파일의 큰 객체 안에 떨어지면 자리 이름이 갈린다(`mem &frame_pool+509191296=…` ↔ `&frame_pool+510791732=…`: 주소는 하나, `.o` 에서는
  그 객체의 시작이 다름). `.o` ↔ 링크본에서는 이런 저장을 **주소로 짝지어** 저장값을 견준다 — 두 파일에서 같은 주소에 놓인 객체가 없으므로 같은 수는 한 객체를 가리키는
  포인터일 수 없다. 링크본끼리·`.o` 끼리는 배치가 너무 비슷해(객체가 밀린 만큼 색인이 어긋난 버그가 같은 주소로 보일 수 있어) 예전처럼 이름으로 견준다.
  **`.o` 가 비워 둔 것은 견주는 링크본대로 정한다**(`.o` 를 그 링크본을 짝으로 읽음; `.o` 끼리는 각자): ① 링크본이 채운 **약한 참조**는 `.o` 에서도 주소다(0 아님) —
  libstdc++ 는 `pthread_cancel != 0` 으로 스레드 프로그램인지 가려, `.o` 만 읽으면 문자열 참조 수마다 단일 스레드 경로로 갔다. ② **형 없는 이름**(주소만 넘기는 스레드
  함수)이 링크본에서 함수면 함수(`fn:worker`). ②′ **다른 CU 의 객체**(`.o` 의 미정의 자료 심볼)는 링크본에 있는 크기(1 KB~1 MB)와 거기서의 초기값으로 시작한다
  (기본값·수 표; 그 파일의 주소인 워드는 `.o` 에서 뜻이 없어 0) — `.o` 만 읽으면 1 KB 의 0 이라, 첫 1 KB 뒤 멤버는 다른 메모리였고 "전역을 파일 그대로 두는 세계"가 두 빌드에서 달랐다.
  ③ **링크본에만 있는 객체**를 훅이 이름으로 물으면(`E.sym("table")`) 0 블록을 빌려준다(그 객체 크기, 1 KB~1 MB) — 다른 CU 의
  전역에 표를 심는 훅이 두 빌드에 같은 블록을 만들게(빠지면 뒤 힙 블록 번호가 어긋나 두 빌드가 다른 세계에서 돈다). ④ 훅이 피호출을 이름으로 찾을 때는
  `E.img.funcs`(파일이 정의한 함수)와 `E.img.ext`(파일 밖으로 부르는 함수)를 **둘 다** 본다 — 다른 CU 의 함수는 링크본에서는 앞, `.o` 에서는 뒤에 있다.
  0 채움 섹션은 바이트가 아니라 크기로만 든다(1 GB `.bss` 가 프로세스마다 2 GB 를 써 함수마다 메모리 한도에 걸리던 것). 컴파일러 런타임 도우미의 두 이름은 한 함수다
  (`__fixunsdfdi` = `__aeabi_d2ulz`, `__floatundidf` = `__aeabi_ul2d` … — 링크본은 그 주소를 어느 이름으로든 보이는데, 다른 이름으로는 모델이 안 붙어 한쪽만의 호출 사건이 됐다).
  남는 차이: 여러 `.o` 에 약한 사본으로 있는 함수(템플릿 인스턴스)는 링크본이 고른 사본과 그 `.o` 의 사본이 다른 몸체일 수 있다 — 링크한 재빌드로 견줄 것;
  다른 CU 객체의 초기 내용 안의 포인터는 없다(0); 한 파일에서만 주소인 세계의 수는 두 빌드에서 다른 바이트를 읽는다(글로 넘겨지면 한쪽은 글·한쪽은 수, 그 주소로 읽으면
  다른 워드) — 아주 큰 0 채움 객체가 있는 파일에서는 작은 수의 4분의 1 이 그런 주소다.
* **심기·따라가기**: `--plant 이름[+오프셋][+간격*개수][:크기]=값[/값…]`(전역 또는 `arg<k>`·`ctx`; 값은 정수·`s:글`·`&심볼`·`blob`),
  `--returns 이름=값[/값…]`, `--follow 이름`(한쪽만 인라인한 피호출 함수를 같이 실행 — 함수 자신의 `.part`·`.cold` 조각은 늘 같이 실행),
  `--init 이름`(정적 초기화 먼저), `--dump 이름:인자:길이`(스택 버퍼 내용도 대조), `--ret r0|r0r1|d0|s0|none`,
  **`--stop-at 이름[:N]`**(그 함수의 N 번째 호출 — 기본 첫 번째 — 에서 함수가 거기서 돌아온 것처럼 끝냄: 호출 사건은 남고 메모리·훅 관찰·끝을 견줌.
  `sleep`·`poll`·`mq_receive` 를 도는 main·스레드처럼 끝나지 않는 함수용 — 없으면 모든 세계가 끊김; 설정은 `stop_at = ["sleep:1"]`),
  **`--heap 크기`**(에뮬레이터 힙, 기본 8 MB — `64M`; 힙에 더 안 들어가는 요청은 실행을 끊고, 힙 전체보다 큰 요청은 `malloc` 실패처럼 0).
  같은 값을 설정의 `[[exec.func]]` 에 함수별로 둘 수 있고, 설정으로 안 되는 것은 **훅**(Python 파일: `setup(E, world)`·`args(E, world)`·
  `rets(E, world)`·`observe(E, world)`)으로 붙인다 — `E.sym(이름)`·`E.mem.w32/wr`·`E.malloc(n, zero=True)`·`E.inbuf(이름, 바이트)`, 블록 인자 주소 `E.bufs[k]`
  (값 전달 구조체 `v` 도 인자 워드로 펴기 전의 블록), 세계 번호 `world['seed']`; `args` 가 인자 목록의 목록을 돌려주면 한 세계에서 연속 호출. 선택 모델: `--model cow-string`(GCC 5 앞 libstdc++ 의 COW `std::string`).
  `E.sym(이름)` 은 심볼 이름뿐 아니라 소스 이름으로도 찾는다: 정적 지역 `buf.1234` → `buf`, C++ 객체 `_ZL5table`·`_ZN2ns5tableE` → `table`·`ns::table`,
  C++ 정적 지역 → `count`·`run::count`. 훅 파일은 전역 dict **`HOOK`** 을 본다: `func`(대상 함수 심볼)·`name`(소스 이름)·`target`(빌드 단위)과
  `[[exec.func]] hook_args = {…}`·`--hook-arg 키=값` 의 항목 — 한 파일로 여러 함수·판을 맡길 수 있다.
* **`--hook` 이 덧씌우는 함수** — 명령줄 훅은 **그 훅이 맡은 함수에만** 덧씌우고, 나머지 함수는 설정에 등록된 구동기(`[[exec.func]]` 의 훅·`args`·`steps` …)를 그대로 쓴다.
  ```
  recoder exec app --hook parse_cmd,net_*=/tmp/h.py     # 이름[,이름…]=파일: 그 이름(셸 패턴)의 함수에만
  recoder exec app parse_cmd net_send --hook /tmp/h.py  # 파일만: 명령줄에 적은 함수에
  recoder exec app --hook /tmp/h.py                     # 파일만·함수 이름 없음: 파일이 스스로 적은 함수(맨 위 `HOOK_FOR = ["parse_cmd", "net_*"]`) — 없으면 거부
  recoder exec app --hook '*=/tmp/h.py'                 # 실행하는 모든 함수에(등록된 훅 대신) — 예전 동작
  recoder exec app --hook /tmp/h.py --no-registered     # [[exec.func]] 항목을 아예 안 씀: 명령줄만으로 구동
  ```
  `--hook` 은 여러 번 줄 수 있다(같은 함수는 뒤 것이 이김). 이름은 `[[exec.func]] match` 처럼 심볼 또는 소스 이름. 등록된 훅이 있는 함수에 덧씌우면 훅 파일만 바뀌고
  그 항목의 다른 설정(`args`·`steps`·`init`·`follow`)은 남는다. 실행하는 함수 가운데 맡을 함수가 하나도 없는 훅은 오류다. (예전에는 `--hook 파일` 이 실행하는 **모든** 함수의
  훅이 되어, 함수 하나를 위해 쓴 훅의 `args()` 가 다른 함수의 인자까지 정하고 그 함수들의 등록 훅도 사라졌다 — 덮개 80~90% 가 말없이 12~18% 로.)
  무엇이 구동하는지는 실행 앞에 찍히고 결과에도 들어간다(`drivers{}`, `funcs[].driver{entries, hook, hook_from, replaced}`):
  ```
  drivers: registered ([[exec.func]]) for app - used for 9 of 23 function(s)
  drivers: --hook h.py for 1 function(s): parse_cmd (in place of the registered parse_reg.py); the other 22 keep their registered drivers
  ```
* **파일 꼴에서의 등록 구동기** — `recoder exec <원본 ELF> --rebuilt <파일>` 은 첫 파일이 어느 빌드 단위의 원본인지(같은 파일이거나 바이트가 같은 사본) 알아내
  그 단위의 `[[exec.func]]` 와 원형(`protos`)을 쓴다 — `recoder exec <단위> --rebuilt <파일>` 과 같게. 다른 파일이면 `--target 단위` 로 알려 주고, 등록 구동기 없이 돌리려면
  `--no-registered`. 쓰는지 안 쓰는지는 늘 찍힌다:
  ```
  drivers: app.elf is the original of the build unit app - its registered drivers ([[exec.func]]) are used, for 1 of 1 function(s) (--no-registered: without them)
  drivers: variant.o is not the original of a build unit of the configuration - the [[exec.func]] entries registered for a unit are NOT used (name the unit: --target NAME)
  ```
* **bool 을 돌려주는 피호출에는 0/1 만** — bool 함수의 결과를 코드가 워드 전체로 볼 수도(`cmp r0, #0`), 아래 바이트만 볼 수도(`tst r0, #255`·`uxtb`) 있다. 피호출이 0/1 을 돌려주는 한 같은 프로그램이고,
  세계가 −1·256 으로 답하면 갈라지지만 그런 실행은 실제로 없다. 그래서 반환형이 `bool` 로 선언된 피호출의 호출에는 0/1 만 답한다. 선언은 빌드 단위의 소스, `[exec] protos`·`bool_protos` 의 파일
  (`bool f(…)`, `bool Class::f(…)`, 클래스 안 선언은 맨이름으로; 두 가지로 선언된 이름 — 오버로드·두 클래스의 같은 이름 — 은 bool 로 치지 않는다)과 형이 있는 디버그 정보(`DW_AT_type` 이 boolean 기본형)에서 읽는다.
  `-v` 에 `bool results: is_ready answered with 0 / 1 only`, `--json` 에 `bool_calls[]`. 그 함수에 준 범위(`[exec] values`·`--returns`·훅)가 먼저다. 끄기: `[exec] bool_returns = false` 또는 `--no-bool-returns`.
* **호출 이름 별칭** — 라이브러리 함수에 준 답(훅 `rets`·`--returns`·`[exec] values`·`strings`·`alloc`·`nofill`·`pure`·`stub`·`noreturn`·`--stop-at`)은 그 별칭과
  fortify 꼴에도 적용된다: `read` = `__read`·`__read_chk`, `poll` = `__poll`·`__poll_chk`, `sprintf` = `__sprintf_chk`, `open` = `__open_2`. 기본 이름으로 준
  함수는 기본 함수의 인자(`read(fd, buf, n)` — `__read_chk` 의 대상 크기 없이)를 받고, 변형의 정확한 이름으로 준 함수는 호출이 넘긴 그대로 받는다.
  사건에 찍히는 호출 이름은 파일에 있는 이름 그대로다.
* **상한**: `-j`(기본 = CPU 절반·빈 메모리 1.5 GB 당 하나·최대 8, 아무리 줘도 16), `--mem`(프로세스당 MB), `--steps`(한 실행의 명령 수), `--time`(함수당 초).
  두 글은 두 빌드에서 같은 주소에 있어도 다른 값이다(배치가 같은 재빌드에서 문자열 상수만 바뀐 경우). 널 포인터를 통한 호출은 fault.
  세계가 스스로 찾는 데는 한계가 있다 — 피호출이 하나씩 내주는 토큰·줄·패킷 열, 세계가 채운 블록의 카운터로 끝나는 루프, 서로 맞아야 하는 수 —
  그런 함수는 `WEAK`·cut 으로 남고 그렇게 표시된다(훅이 필요한 자리).
