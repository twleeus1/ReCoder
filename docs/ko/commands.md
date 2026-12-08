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
| `apply-patch <대상> <patch\|파일\|폴더> [함수]` | 손으로 고친 것을 같은 문으로 반영(`--dry-run` 은 판정만, `--strict` 는 엄격 방식: `--force` 없음·착시·호출 추가 거부). 전후 전체 빌드에서 모든 함수의 줄 행을 견줘 고친 함수는 요약, **건드리지 않은 함수의 행이 바뀌면 경고**, 줄 고정 자리까지 살아 있는 `#line` 은 빌드의 줄 행으로 판정해 원본과 어긋나거나 판정할 수 없을 때 경고(원본과 같으면 `note:` — 의도한 번호 바꿈), **디버그 스코프(인라인 호출 줄·렉시컬 블록)가 원본에서 멀어진 함수도 경고**(모두 거부 아님 — 설명서 "반영 문"). 수정본 파일은 원래 소스 파일 이름이어야 하고, 다른 이름이면 `--as <소스 파일>` — 아니면 `name-mismatch`(가장 비슷한 파일을 알려 줌) |
| `rescore`, `verify` | 변형 하나를 다시 채점 / 현재 소스 전체 빌드(사본) |
| `pat`, `log`, `note` | 패턴 지식 조회·추가 / 시도 기록(`log <대상> <함수> <이름> --result … --note …` — 이름 없이 `--result`·`--note` 만 주면 기록하지 않고 오류) / 함수 메모·상태 |
| `status [--all]` | 모든 보고 단위 빌드·SHA·등급 기록, 나빠지면 경고(종료 코드 2). 인자 없으면 마지막 기록. `calls F/N`·`blk/d/x` 칸은 디버그 정보의 **인라인 호출 자리(호출 줄 `DW_AT_call_line`·순서·겹침)** / 렉시컬 블록·선언 줄·범위가 원본과 다른 함수 수(아래 "디버그 스코프 읽는 법") — 늘면 경고, `-v` 가 함수와 세부를 적는다 |
| `cmp <대상\|원본 ELF> <파일.o>` / `cmp <단위> [--cu <CU>] [함수…]` | 함수 비교기 fcmp(뒤 꼴은 단위의 빌드 사본 `.o` 전부, `--cu` 로 CU 하나만). 단위는 이름·라벨·원본 파일 이름(`app.lib`)으로, 한 단위에만 있는 CU 이름(`cmp codec`)은 그 단위와 CU 로 읽고, 함수는 심볼 또는 소스 이름(`f`, `Class::method`)으로 준다 — 아래 "cmp 이름 꼴". `-d` 는 함수마다 `dN btN [poolN]`: 다른 명령 수 · **분기 대상이 다른 곳 수** · (명령이 같을 때) 풀 칸이 다른 리터럴 적재 수 — `d0` 이라도 `bt` 가 0 이 아니면 블록 순서가 다른 것이지 정렬이 아니다(아래 "cmp -d 읽는 법"). 등급 뒤 `<calls N (line) …>` 은 디버그 스코프 차이(일치 함수에도 붙고 `-q` 가 남긴다), **`--calls`** 가 원본 줄 ↔ 재빌드 줄과 피호출 함수를 적는다 — 바이트가 같은 함수는 호출 자리를 **시작 오프셋으로 짝지어** 그 호출의 원본 줄을 바로 낸다(`call line <callee> +0x<오프셋> original L \| rebuilt L`). **`--sites`** 는 세부를 자르지 않고 양쪽 호출 자리·블록 전체를 표로 낸다(아래 "디버그 스코프 읽는 법") |
| `variants <대상> [<명세>] [--types 함수…]` | **손으로 쓴 변형 일괄 시험 + 형 바꾸기 일괄(`--types`)**: 명세 파일(이름 → 소스 글 치환 목록)의 변형, 또는 함수의 정수형 선언을 하나씩 폭이 같은 다른 형으로 바꾼 변형(`int`↔`long`↔`unsigned int`↔`unsigned long`: 반환형+원형·매개변수·지역·for·캐스트)을 사본에서 컴파일해 변형마다 지켜보는 함수의 등급·`d`·`bt`·줄 행 거리(`apply-patch` 줄 행 검사와 같은 잣대: 줄·판별자·문장 여부의 다중집합), 디버그 스코프 거리(`scopes N`), 함께 바뀐 함수, 코드와 줄 행이 모두 같은 변형을 표 하나로(코드·줄 행은 같고 인라인 호출 줄·블록만 다른 변형은 `scopes-only`). `--keep` 은 변형의 소스·`.o`·덤프·컴파일러 출력과 현재 소스의 `.o`(`_base/`)를 남긴다. `--with X` 로 BASE 에 넣은 변형을 `--only` 에도 적으면 `(BASE)` 줄이 그 답이다(아래 "variants 쓰는 법") |
| `lint <대상\|all> [함수…]` | 의미 대조(동작 차이 후보): 문자열·상수·호출·경로 사실 + **호출 인자·반환값의 출처**(아래 "lint 출력 읽는 법"). 대상이 먼저다 — 첫 인자가 대상도 파일도 아니면(`lint v11 app`) 어느 인자가 틀렸는지와 사용법을 내고 종료 1. 소스 점검 `source: … #line … still in force at the pin` 은 빌드 사본의 줄 행이 원본과 어긋나거나 판정할 수 없을 때만 나온다(원본과 같은 의도한 번호 바꿈은 `-v`·JSON `source_ok[]`) |
| `exec <단위> [함수…]` / `exec <원본 ELF> <재빌드 ELF\|.o> [함수…]` | **실행 대조**: 원본 함수와 재빌드 함수를 에뮬레이터에서 같은 세계(입력·전역·바깥 호출 반환)로 돌려 동작을 견준다(아래 "exec 출력 읽는 법"). 차이가 있으면 종료 코드 5. 설정에 등록된 구동기(`[[exec.func]]`)는 파일 꼴에도 쓰이고(원본으로 단위를 찾음, `--target`), `--hook [이름=]파일` 은 맡은 함수에만 덧씌운다(`--no-registered`: 등록 구동기 없이) |
| `audit`, `prov` | 반영 이력 재검사 / 출처 표시(confirmed·bytes-only·unverified) |
| `probe <대상> <함수>` | 분기 확률 진단 + 자연형 후보. 지금 소스의 예측은 결합 방식까지 보인다(`first match: loop exit 9% (not used: call 71%)`), 함수가 제 `__builtin_expect`(헤더 인라인)를 실어 표기 없이도 적중률에 흔들리면 그 칸은 괄호로 보이고 판정에서 뺀다. `--quick` 은 양 끝에서 안 움직이는 분기를 거르고, **`--bisect`** 는 움직이는 분기를 격자 전체 대신 이분으로 훑는다(같은 함수가 나오는 두 적중률 사이는 컴파일하지 않고 `~` 로 표시 — 대부분의 분기가 움직이는 함수에서 `--quick --bisect`) |
| `crossport [원천…]` | 한 대상에서 맞춘 변경을 같은 묶음의 다른 대상에 시험(코드 단계 + 줄 표만 다른 함수에 다른 판의 줄 배치를 시험하는 줄 표 단계). 후보가 없던 (함수, 원천) 쌍은 사유와 함께 `skipped[]` 에 — 원천에서도 불일치라 거른 쌍(`source-differs`)은 `not tried …` 줄에 이름으로 나온다(`--any-state` 로 시험). `#line "경로"` 는 대상 판의 경로로 쓴다(판 경로만 다른 지시문은 변경이 아님). 옮긴 호출이 대상에 없는 정의(원천의 오버로드)를 필요로 해 컴파일이 실패하면 원인을 `cause: … needs-definition` 으로 적고 그 정의를 넣어 한 번 더 시도한다(`+def(이름)`) |
| `export`, `import` | 상태 스냅샷 |
| `scrub-list`, `scrub-check` | 금지어 목록 만들기 / 공개 전 점검(금지어가 있으면 종료 코드 3) |
| `contracts`, `selftest` | 명령·계약 문서 생성 / 자체 테스트(공개 fixture·예제 프로젝트·MCP 포함) |
| `containers [rm\|run -- 명령…]` | recoder 명령 아래에서 뜨는 Docker 컨테이너는 모두 `<접두어><세션>_<pid>[_<n>]` 이름을 갖는다(접두어 = 환경 변수 `RECODER_CONTAINER_PREFIX`, 기본 `recoder_`). 목록 / 죽은 실행이 남긴 것 지우기 / 아무 명령이나 이름 붙이기를 켠 채 실행(아래 "컨테이너 이름") |
| `wait [--pid PID]… [낱말…] [--any]` | 프로세스(pid) 또는 인자에 낱말이 모두 든 다른 recoder 명령이 끝날 때까지 기다림(`--timeout` 초 뒤 종료 코드 3; 인자 없으면 도는 recoder 명령 목록). recoder 명령은 프로세스 자신의 인자 벡터로 찾는다 — `pgrep -f` 루프는 기다리는 셸 자신을 찾아 끝나지 않는다 |
| `pat search <낱말…>` | 패턴 지식 찾기(프로젝트 없이도 됨) |
| `mcp` | MCP 서버(stdio): status · fcmp · lint · search_patterns · env_detect · probe · submit_patch |

공통 옵션: `--json`(JSON 문서 하나: `schema, command, argv, target, ok, exit, result, evidence, limitations, versions`), `--no-evidence`.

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

`call argument`(상수 인자, lint v9)는 **대상이 받는 워드만** 본다 — 고정 원형 표 → (형식 문자열 함수는 전부) → 링크된 원본의 피호출 코드(결정적일 때:
인자 레지스터가 쓰이지 않은 채 "인자를 모르는 호출"에 닿는 길이 없을 때) → 코드가 열어 둔 곳·코드가 없는 곳은 C++ 맹글링 이름(둘 중 큰 수) → 아무것도
모르면 전처럼 r0~r3·스택 워드 전부. 그 수를 넘는 레지스터에 든 상수(분기 앞에서 미리 실은 `movw r2, #주소 절반` — 호출은 분기의 한쪽)는 인자도,
호출 자리 열쇠도, 정수 상수 항목도 아니다. 피호출 함수가 읽지 않는 인자 워드는 동작이 아니므로 견주지 않는다.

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

* **수.** `status` 의 `calls F/N` 은 호출 자리가 다른 함수 수 / 다른 자리 수(줄이 다른 자리·한쪽에만 있는 자리·순서가 옮겨진 자리를 한 번씩, 옮겨지고 줄도 다르면 두 번 셈), `blk/d/x` 는 블록 / 선언 줄 / 범위가
  다른 함수 수다. `status -v` 가 함수와 세부 첫 줄들을 적고, 기록(`total.scopes`)에 남으며, 지난 기록보다 다른 항목이 늘면 다른 악화와 같이 **경고**(종료 코드 2)한다.
* **`cmp`** 는 함수의 등급 뒤에 `<calls N (종류) blocks N decls N extents N>` 을 붙인다 — 일치 함수에도(그래서 `-q` 가 그 함수를 남긴다). `--calls`(또는 `-d`)가 그 아래 세부 줄을 낸다.
  `--json`: `funcs[].scopes{calls, blocks, decls, extents, kinds, detail, bysite}`, `scopes.total`.
* **오프셋 짝(바이트가 같은 함수).** 순서 읽기는 두 열을 나란히 놓고 n번째끼리 짝짓는다 — 순서도 다른 함수에서는 엉뚱한 줄끼리 짝이 된다(`1103 | 1047`). 함수의 바이트가
  같으면 각 항목의 코드는 양쪽에서 같은 오프셋에 있으므로, 호출 자리를 **피호출 함수·겹침·코드가 시작하는 오프셋**(`DW_AT_entry_pc`/`low_pc` — 범위가 같으면 범위 전체, 한쪽이
  몇 바이트 먼저 시작하면 겹치는 범위)으로 짝지어 **그 호출의 원본 줄**을 바로 낸다:
  ```
  render_page    orig=1972  rec=1972  MATCH  <calls 28 (line, order)>
        by offset   37 of 37 call site(s) pair with the original by where their code begins (the bytes of the function are the same): 25 with another call line, 7 at another place in the order of the entries
        call line   sprintf +0x444  original page.c:1103 | rebuilt page.c:1102
        call moved  sprintf +0x472 @page.c:1104  original: call site 9 of 37 | rebuilt: 23 of 37
  ```
  `call line` 줄의 원본 줄에 호출(g++ 은 닫는 괄호, C 는 함수 이름)을 두면 된다. 줄 차가 없고 `call moved` 만 남으면 머리 줄이 `every call line is the original's, only the order of
  the entries differs` 라고 말한다 — 줄을 옮겨서는 안 움직이고, 선언이 놓인 스코프의 문제다(위 `order`). 모든 자리가 짝지어지면 순서 읽기의 `call line`·`call moved` 줄은 내지
  않고, 짝 없는 자리가 있으면 `by order` 아래에 순서 읽기도 함께 낸다. **집계(`calls N`)는 순서 읽기 그대로**다(수가 달라 보일 수 있다 — 머리 줄의 수가 오프셋 읽기).
  `status -v`·반영 경고의 세부도 이 줄들이다. 코드가 다른 함수는 오프셋이 뜻이 없어 순서 읽기뿐이다.
* **`cmp --sites`** 는 세부를 24줄에서 자르지 않고, 차이가 있는 함수마다(함수를 이름으로 주면 차이가 없어도) **양쪽 항목 전체**를 표로 낸다 — 원본 순서대로 한 줄에 한 항목:
  `o#`·`r#`(각 쪽 호출 자리 열에서의 순번), `at`(시작 오프셋; 코드가 다른 함수는 `원본 | 재빌드` 각자의 것), 들여쓴 피호출 함수(겹침; `{}` 는 렉시컬 블록),
  호출 줄(같으면 하나, 다르면 `원본 | 재빌드`), 표시(`line`·`moved`·`extent`·`original only`·`rebuilt only`). 바이트가 같은 함수는 오프셋 짝, 아니면 순서 짝이다.
  `--json`: `funcs[].sites{by, n, rows[{o, r, depth, kind, callee, orig, rebuilt, at, marks}]}`.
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
* **`rows N` 은 `apply-patch` 의 줄 행 검사와 같은 수다**: 함수의 줄 표를 (파일·줄·판별자 `/dN`·문장 시작이 아닌 행 `!`) 의 다중집합으로 보고(오프셋은 뺌) 원본과 다른 행 수 —
  같은 줄이라도 판별자가 다르거나 행 개수가 다르면 센다. 그래서 `variants` 에서 `rows 13 → 16` 인 변형은 `apply-patch` 도 `13 -> 16 (farther)` 로 말한다. 줄 끝의 `rows +N line +M` 은
  컴파일한 CU 의 모든 함수에 대한 같은 합의 변화와, 코드가 일치하는데 줄 표가 다른 함수 수의 변화. 코드는 같고 행만 바뀐 변형(`rows-only`)은 어느 함수의 행이 바뀌었는지
  붙는다(`rows +0 line +0 (rows changed in find_slot)` — 거리는 같아도 표가 달라진 것). `--rows` 는 변형마다 지켜보는 함수의 행을 이름으로 적는다:
  `find_slot rows 7: the original has more of 33, 33/d2, 34, 39; the rebuild has more of 33/d3, 34/d1, 38   | against the baseline: lost 33/d2, new 33/d3`
  (원본에 더 있는 행 / 재빌드에 더 있는 행 / 기준선과 견줘 잃은·생긴 행; `x3` 은 세 번). JSON 은 칸마다 `rows`·`nrows`·`rows_missing`·`rows_surplus`·`rows_lost`·`rows_new`·`rows_changed`,
  예전 잣대(코드가 있는 줄의 집합)는 `lines`·`lost`·`surplus` 로 남는다.
* 판정: `match`(지켜보는 함수가 새로 일치) · `better`/`worse`(지켜보는 함수의 거리; 일치하던 함수가 깨져도 worse) · `same`(코드는 달라졌는데 거리는 같음) ·
  **`mixed`**(거리는 줄었는데 지켜보는 함수의 **크기가 원본에서 더 멀어짐** — 칸에 `size gap 4→12`) ·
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
* **호출 이름 별칭** — 라이브러리 함수에 준 답(훅 `rets`·`--returns`·`[exec] values`·`strings`·`alloc`·`nofill`·`pure`·`stub`·`noreturn`·`--stop-at`)은 그 별칭과
  fortify 꼴에도 적용된다: `read` = `__read`·`__read_chk`, `poll` = `__poll`·`__poll_chk`, `sprintf` = `__sprintf_chk`, `open` = `__open_2`. 기본 이름으로 준
  함수는 기본 함수의 인자(`read(fd, buf, n)` — `__read_chk` 의 대상 크기 없이)를 받고, 변형의 정확한 이름으로 준 함수는 호출이 넘긴 그대로 받는다.
  사건에 찍히는 호출 이름은 파일에 있는 이름 그대로다.
* **상한**: `-j`(기본 = CPU 절반·빈 메모리 1.5 GB 당 하나·최대 8, 아무리 줘도 16), `--mem`(프로세스당 MB), `--steps`(한 실행의 명령 수), `--time`(함수당 초).
  두 글은 두 빌드에서 같은 주소에 있어도 다른 값이다(배치가 같은 재빌드에서 문자열 상수만 바뀐 경우). 널 포인터를 통한 호출은 fault.
  세계가 스스로 찾는 데는 한계가 있다 — 피호출이 하나씩 내주는 토큰·줄·패킷 열, 세계가 채운 블록의 카운터로 끝나는 루프, 서로 맞아야 하는 수 —
  그런 함수는 `WEAK`·cut 으로 남고 그렇게 표시된다(훅이 필요한 자리).
