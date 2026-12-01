# ReCoder 설명서

바이트 일치 복원(원본 바이너리와 같은 바이트가 나오는 소스를 되찾는 일)에서 "어디가 아직 다른가"를 정확히 재고, 알려진 해법 패턴을
불일치 함수마다 자동으로 시험하며, 소스를 고칠 때마다 검사 문을 거치게 하는 도구다. 소스 폴더(`<소스>/<대상>`)는 반영 명령 말고는
건드리지 않는다 — 컴파일·채점은 모두 작업 폴더(`scratch`)의 사본에서 한다.

이 문서의 예시는 가상의 프로젝트다: 대상 `app`(실행 파일), `libnet_v1`·`libnet_v2`(같은 공용 소스를 쓰는 두 판), 함수 `net_send`, `parse_header`.
명령의 전체 목록과 입출력 계약은 [../commands.md](../commands.md)(자동 생성), 설정 키는 [config.md](config.md).

## 1. 빌드 환경부터: `recoder env`
바이트 일치는 **같은 컴파일러 판·같은 옵션**이 아니면 시작할 수 없다. 원본이 남긴 흔적에서 환경을 뽑는다.

```
recoder env detect orig/app.elf [-w] [--json] [-o detect.json]     # 항목별 값 + 확신(certain / inferred / unknown) + 근거
recoder env dockerfile orig/app.elf [-o Dockerfile]                # Ubuntu 공식 아카이브 기반 크로스 툴체인 Dockerfile 초안
recoder env verify app [--cu util]                                 # 설정한 툴체인으로 짧은 CU 하나를 컴파일해 원본과 대조
```

| 보는 곳 | 알 수 있는 것 |
|---|---|
| `.comment` | 컴파일러 판과 배포판 패키지 판(`GCC: (Ubuntu/Linaro 4.9.3-13ubuntu2) 4.9.3`). 문자열이 여럿이면 어느 것이 사용자 코드의 컴파일러인지 DWARF producer·런타임 CU 로 가린다 |
| `DW_AT_producer` | 옵션(GCC 4.8 이상의 디버그 빌드만 기록), 언어 표준. 순서는 드라이버 묶음(-m, -g, -O, -std, -f) 안에서만 보존된다. `-I -D -W -w` 는 기록되지 않는다 |
| `DW_AT_name` / `DW_AT_comp_dir` | 소스를 넘긴 경로(절대·상대)와 컴파일러의 작업 폴더. `X:\…` 꼴이면 Windows 에서 돌린 크로스 컴파일러 |
| `.ARM.attributes`, ELF 머리 | 아키텍처·FPU·부동소수 인자 전달(armel/armhf)·Thumb 사용 가능 여부(링크본은 모든 객체의 합) |
| 프로그램 머리·`.dynamic` | 정적/동적, `PT_GNU_RELRO`, `-z now`(정적 링크는 `.got` 이 RELRO 안에 있는지로 판단), soname·rpath·`DT_NEEDED` 순서 |
| 심볼 표 | crt1.o 경로(크로스/네이티브 배치, 타깃 triple, gcc 계열), 함수 주소의 홀짝(ARM/Thumb), 매핑 심볼(`-ffunction-sections`), 클론 심볼(최적화 수준 단서), 객체 링크 순서 |
| DWARF DIE | `low_pc` 0 이고 심볼이 없는 함수 = 링크 때 버려진 섹션(`--gc-sections`), 인라인·위치 목록(최적화 단서) |
| 읽기 전용 문자열 | `__DATE__`/`__TIME__` 꼴 빌드 시각 후보, 정적 링크된 라이브러리의 판 문자열(zlib·libpng·libjpeg·freetype·OpenSSL 등), libc 판 |
| ELF 뒤 | 링크 뒤에 덧붙인 꼬리 데이터(판 꼬리표 등) |

`inferred` 는 간접 흔적이나 내장 표(패키지 판 → 배포판 릴리스)에서 추론한 것이므로 확인하고 쓴다. `dockerfile` 초안은 판을 아는 패키지는
`패키지=판` 으로 고정하고, 모르면 설치 뒤 `gcc --version` 을 원본의 `.comment` 문자열과 대조해 **다르면 빌드가 실패**하게 한다
(업데이트로 밀려난 판은 아카이브 색인에 없을 수 있다 — 그 표시도 초안에 들어간다). 배포판 패키지가 아닌 컴파일러(벤더 툴체인)는
"아카이브에서 구할 수 없음"으로 표시하고 뼈대만 낸다.

## 2. 프로젝트 준비
```
recoder init                   # 상태 DB(SQLite) 생성 + 패턴 지식 등록
recoder status --all           # 모든 보고 단위를 사본에서 빌드 → SHA·함수 등급 기준선
recoder scan app libnet_v1     # 대상의 CU 를 하나씩 컴파일 → functions 표(match/diff/missing, diff 줄 수)
```
DB 표: patterns, functions, attempts, cache, status, probes, provmeta.

## 3. 날마다 쓰는 명령
```
recoder todo app                       # 불일치 목록(원본/재빌드 크기, diff 줄, 시도 수)
recoder fn app net_send                # 상태·시도 요약·관련 지식·검토 문서의 꼬리표 줄
recoder run app [함수…] [-j 16] [--pat a,b] [--beam 3] [--no-combo]   # 탐색(개선 후보만 출력)
recoder show app net_send '패턴@위치[+패턴@위치]'      # 변형 diff 보기(적용 안 함)
recoder apply app net_send '패턴@위치'                 # 사본 전체 빌드 확인 → 백업 → 반영 → 재확인(줄면 되돌림)
recoder apply-patch app <patch|수정된 .src|폴더> [함수] [--dry-run] [--force] [--note ..]
recoder rescore app net_send '변형'    # 기록된 변형을 지금 규칙으로 다시 채점
recoder verify app                     # 현재 소스 전체 빌드(사본) 수치
recoder pat list | pat show 이름 | pat add 이름 --cause .. --evidence .. [--variant 코드이름]
recoder log app net_send [패턴 --result better|worse|same --note ..]
recoder note app net_send 메모… [--state guess]
recoder cmp <대상|원본 ELF> <.o> [함수…] [-v] [-q] [-d]
recoder status [--all] [대상…] [--no-build] [--no-record] [-v]
recoder lint <대상|all> [함수…] [-g A|B|C] [-a] [-v] [-d]      또는  recoder lint <원본 ELF> <.o> [함수…]
recoder audit [대상…] [-v]             # 반영 이력 재검사
recoder prov [대상…] [--refresh] [-v]  # 출처 표시
recoder probe app net_send [--dump|--dump-only] [--probs 55,65,…] [--branch k,…] [--combos N]
recoder crossport [원천…] [--to 대상,…] [--func 이름,…] [--from backups|current|both] [--all] [--apply]
recoder export [대상…] [-o 파일.json.gz] ; recoder import <파일> [--dry-run] [--replace]
recoder contracts [--write|--check] ; recoder selftest [-v]
recoder scrub-list <원본…> -o 목록 ; recoder scrub-check <폴더…> [--words 목록]
```
모든 명령 공통: `--json`(JSON 문서 하나: result·evidence·limitations), `--no-evidence`(글 출력 끝의 `Evidence:`/`Limitations:` 줄 생략).

### 반영 문
`apply`·`apply-patch` 는 반영 전에 ① 진단 표기 검사(무시 옵션 없음) ② 사본 전체 빌드(현재/변경) ③ **의미 검사** — 함수별 lint A·B 항목을
비교해, 반영 뒤에도 일치하지 않는 함수의 항목이 새로 생기면(의미 집합이 원본에서 멀어짐) 거부하고 attempts 에 `lint-rejected` 로 남긴다
(`--force` 로만 반영 → `applied:lint-forced` / `manual:lint-forced`) ④ 호출 수가 느는 변형은 risky 로 보류. 통과하면 백업 → 반영 →
실제 폴더에서 빌드 스크립트 재확인(일치 수가 줄면 되돌림). `apply-patch --dry-run` 은 판정만 보여 준다.
패치(unified diff)의 파일 경로는 접두가 무엇이든(`a/src/x.c.src`, `src/x.c.src`, `<대상>/src/x.c.src`, 절대 경로) 이름으로 소스 파일을 찾으므로 `-p` 수준을 맞출 필요가 없다.

`apply-patch --strict` 는 사람이 지켜보지 않는 반영(MCP 도구 `submit_patch`)용 엄격 방식이다. `--force` 를 쓸 수 없고, 위 검사에 더해
* 의미 상태를 못 구하면 거부(`lint-unavailable`),
* **착시(illusory)**: 일치 수는 느는데 새로 일치한 함수 가운데 이 수정이 고친(또는 새로 넣은) 함수가 하나도 없으면 거부,
* **호출 추가(call-added)**: 수정 뒤에도 match/align 이 아닌 함수의 본문에 호출이 늘면 거부(원본과 일치하게 된 함수의 호출은 바이트가 증명하므로 통과).
함수 귀속은 소스 글(중괄호 짝으로 찾은 함수 범위)로 한다. 함수 밖 수정(매크로·형·전역)은 귀속할 수 없어 착시 규칙을 적용하지 않는다.
`--json` 결과의 `gates` 에 각 검사가 본 값이 들어 있다(`match_decreased, lint_state, lint_worse, illusory, call_added, new_match, edited, scope_change`).

### 동시에 여러 명령
여러 셸·여러 에이전트가 한 프로젝트에서 명령을 동시에 돌려도 된다.
* 상태 DB: 쓰기는 다른 프로세스의 잠금을 기다리고(`core.DB_TIMEOUT` 초), 쓰기 트랜잭션은 계산을 끝낸 뒤 짧게 연다. 병렬 채점의 작업 프로세스는 저마다 자기 연결을 연다.
* 제자리에서 다시 만드는 작업 폴더(기준선 사본, `status`·`cmp`·`lint` 가 쓰는 빌드 사본, verify 사본, audit 스냅샷)는 폴더마다 잠금 파일(`<작업 폴더>/locks/`)이 있다.
  소스가 바뀐 직후 `cmp <단위>` 를 16개 띄우면 하나가 사본을 다시 빌드하고 나머지는 기다렸다가 그 사본을 읽는다(읽는 동안은 다른 프로세스가 다시 빌드하지 못한다).
  다른 단위의 사본에 있는 파일을 부르는 빌드(설정의 `aux`)는 그 단위의 사본도 빌드하는 동안 다시 만들어지지 않게 잡아 둔다.
* `apply`·`apply-patch` 는 대상마다 한 번에 하나씩 돈다 — 같이 시작한 둘째는 첫째가 남긴 소스에서 시작한다. 다른 대상끼리는 서로 기다리지 않는다.
잠금은 프로세스가 끝나면(죽어도) 풀린다. `flock` 을 쓸 수 없는 환경(`fcntl` 이 없는 플랫폼)에서는 잠금이 아무 일도 하지 않으므로 그런 곳에서는 병렬로 돌리지 않는다.

### 채점과 판정
채점은 CU 전체 일치 수(fcmp: match + align), 대상 함수의 정규화 diff 줄 수, 번호 심볼 간격 불일치(`tools/numsyms`), 줄 표 불일치 함수 수
(`tools/linetable`)로 한다. CU 일치 수가 줄면 worse, 늘면 better, 같으면 함수 diff 감소 + 번호·줄 표 악화 없음 = better(악화 동반은 mixed).
줄 표 불일치 함수 수는 코드가 일치하는 함수만 세므로, 불일치 함수까지 포함해 **원본에 코드가 있는 줄을 후보가 잃는지**(줄 표 행, 10절)도 악화로 본다.
같은 소스(해시)는 `cache` 표로 재컴파일하지 않는다(캐시 키에 비교기 판이 들어간다).
**illusory(착시)**: CU 일치만 +1 이고 '새로 일치한 함수' 중 변형이 본문을 바꾼 함수가 없으며 대상 diff 도 안 줄었으면 뒤 함수의 정렬 nop·리터럴 풀
정렬 효과일 뿐이다 → 후보·빔에서 뺀다. 빔: 함수별 상위 후보 3개의 2개·3개 조합.

## 4. 비교기 fcmp
원본(링크된 ELF·`.ko`)의 함수와 재빌드 `.o` 의 같은 이름 함수를 항목(명령·데이터 워드·분기표) 단위로 비교한다. ARM 과 Thumb-2 모두
`$a/$t/$d` 매핑 심볼로 나눈다.

| 등급 | 뜻 |
|---|---|
| match | 바이트 단위로 같음(재배치 자리는 가리킨 대상이 같아야 함) |
| align | 명령·상수·대상은 같고 정렬 nop·리터럴 풀 패딩·풀 위치만 다름. 이 함수는 고칠 것이 없다 — 메모에 원인(앞 함수 크기 차이) |
| diff | 명령이 다름(`@+오프셋(이유)`: bytes 명령·상수, sym 재배치 대상, call 호출 대상, lit 리터럴, target 분기 위치, length 길이) |
| missing / extra | 원본 CU 에 있는데 재빌드에 없음(DWARF aranges, 없으면 STT_FILE 묶음) / 재빌드에만 있음(`--gc-sections` 대상은 정상) |
| renum | 코드는 같고 클론 번호(`.part.N` 등)만 다름 — match 로 세지 않음 |
| foreign | 약한(COMDAT) 함수가 다르지만 원본에는 다른 CU 의 사본이 링크된 것 — diff 로 세지 않음 |

원칙: ① 가림은 재빌드 `.o` 에 **재배치가 있는 자리만**, 그리고 원본 값을 재배치 종류(ABS32, REL32+PIC 기준, GOT_BREL/GOTOFF, MOVW/MOVT 짝,
호출·PLT·베니어)대로 풀어 **대상이 같은지 확인**한다(심볼 이름+오프셋, 문자열·상수 내용, 함수 안 위치, GOT 칸의 심볼). 다른 문자열·다른 심볼·
GOT 칸 순서는 diff(sym). 재배치 없는 워드는 그대로 비교한다. ② pc 상대 분기·리터럴 적재는 오프셋이 아니라 가리킨 항목으로 비교(함수 밖
16비트 `b helper.part.N` 은 이름). ③ 이름은 자르지 않고, 같은 이름 지역 함수는 원본 후보 전부와 비교(STT_FILE 묶음 우선). ④ 번호만 다른
이름(`buf.1234` ↔ `buf.1240`)은 크기·읽기 전용 내용까지 같아야 인정. ⑤ 확인 못 하고 가리기만 한 자리는 `unverified masks` 수로 센다.
한계: Thumb PIC(REL32) 기준 추적·TLS 는 가리기만, 풀 항목 순서가 바뀐 경우는 diff, 링크본 대 링크본(`.o` 가 없는 단위)은 재배치 정보가
없어 주소 워드를 추정으로 가린다. 판정 규칙을 바꾸면 `fcmp.VERSION` 을 올린다.

## 5. lint — 의미 대조(동작 차이 후보)
원본과 재빌드 함수를 capstone 으로 풀어 **레지스터 값을 추적**(블록 단위 고정점)하고, 값이 *쓰이는 곳*에서 사실을 모아 집합으로 비교한다.
레지스터 번호·블록 배치·명령 순서·리터럴 풀 위치·스택 프레임은 결과에 들어가지 않는다.

| 등급 | 범주 |
|---|---|
| A 확실 | 문자열(str) · 호출 대상(call) · 실수 상수(flt) · 전역/함수 주소 이름(glob) · 로그 줄 번호(line: 로그 함수의 `__LINE__` 인자 — 자리는 원본 통계로 자동 판별) |
| B 가능성 높음 | 정수 상수 \|v\|>255(num) · 호출 횟수(cnt) · 호출 인자 상수(arg) · 전역+오프셋(goff) · 이름 없는 읽기 전용 데이터(rb) · 호출 뒤 반드시 따르는 호출(follow) · 뒤집힌 호출 조건(flip) |
| C 참고 | 호출을 결정하는 비교(path: 상수 있음 / pathv: 상수 없음) · 작은 상수(small) · 필드 오프셋(off) · 반환 직전 r0 상수(ret) · 상수 저장(store) · 전역 저장 순서(ord) · 펼친 본문에만 있는 것(inl) · 문자열 중간 주소(smid) |

* 자기 `.part` 조각은 본체에 합친다. 한쪽에만 있는 호출 대상이 사용자 함수이고 상대 쪽에 그 본문의 흔적이 있으면(인라인 차이) 본문을 펼쳐 다시 비교한다.
* 원본이 비 PIC 실행 파일이면 리터럴이 정수인지 주소인지 알 수 없다 → 두 해석을 다 들고 가서 재빌드 쪽(재배치로 확실)에 있는 해석을 고른다.
  그런 상수 둘을 더하는 곳(앵커 + 오프셋인데 오프셋 값이 우연히 코드 주소 범위에 듦)은, 합이 둘 중 한쪽의 섹션에만 들면 그쪽을 주소로 보고 한 주소로 접는다.
* 앞 블록을 모르는 블록(예외 착륙 패드 등)은 r4~r11 가운데 **함수 전체에서 한 값만 담는 레지스터**(GOT 기준 주소·앵커)만 물려받는다 — 다른 값도
  담는 레지스터의 값을 물려주면 없는 주소·인자를 지어낸다. lr 도 값 레지스터로 본다(`ldr lr, =K ; cmp r0, lr`, `[rN, lr]`).
* **돌아오지 않는 호출 뒤로는 값이 흐르지 않는다** — 에필로그 뒤에 놓인 `bl __stack_chk_fail`, 던지기(`__cxa_throw`, 정리 뒤 되던지기, `__throw_…`) 다음 자리의
  블록은 그 호출에서 오는 것이 아니다. 이 길을 이으면 에필로그·정리 블록의 "모름" 상태가 본문 루프로 흘러들어, 한쪽은 `전역+오프셋`
  다른 쪽은 `필드 오프셋`으로 갈린다.
* **섹션 앵커는 오프셋과 함께 쓰이는 곳에서만 이름이 된다** — 재빌드 `.o` 의 `.bss+0`(원본에서는 그 주소의 숫자)은 앵커일 뿐, 그 자리에 놓인
  첫 객체를 가리키는 것이 아니다. 앵커를 스택 칸에 넣어 두기만 하는 것(스필)은 그 객체를 쓴 것으로 치지 않고(상대 쪽이 그 객체를 실제로
  쓸 때만 사실이 된다), `vstr` 처럼 따로 규칙이 없는 명령의 메모리 피연산자 기준 레지스터도 값으로 세지 않는다(접근하는 곳 = 기준 + 변위만 센다).
  앵커는 섹션 끝 **뒤**에 놓이기도 한다(양쪽 방향 오프셋으로 객체에 닿게 컴파일러가 정한다): 링크된 실행 파일에서 데이터 섹션 끝 뒤
  4096 바이트 안의 상수를 스택 칸에 넣어 두는 것도 같은 앵커로 보고 정수 상수로 세지 않는다.
* **지역 변수의 주소를 넘기는 함수의 스택 칸**: 불린 함수가 그 지역 변수를 바꿀 수 있으므로 호출 뒤에는 칸을 믿지 않는다 — 단, 주소를 넘기는
  가장 낮은 자리보다 **아래**의 칸(컴파일러가 쓰는 스필 칸·나가는 인자)은 그 함수만 쓰므로 호출을 지나도 값이 남는다. 스택 포인터를 모르는
  블록(착륙 패드)이 넘기는 주소는 본문의 스택 포인터로 읽는다.
* 인자 수가 정해진 C 라이브러리·컴파일러 런타임 함수(`strlen` 1, `memset` 3, 정수 나눗셈 도우미 2 … `lint.ARGWORDS`)는 그 수를 넘는 레지스터를 인자로
  세지 않는다 — 다른 길에서 쓰려고 일찍 실어 둔 상수가 `memset(arg3=…)` 으로 보이던 것. 가변 인자·실수 인자 함수는 표에 없다.
* 대상은 status 의 빌드 사본의 `.o` 를 쓴다 — 사본이 현재 소스와 다르면 그 대상만 다시 빌드한다.
* **경로 사실** — 호출 집합·상수가 같아도 "어느 길로 가는가"가 다르면 드러나도록, 함수의 블록 그래프에서 두 가지를 뽑는다.
  호출 자리는 대상 이름으로, 그리고 대상 + 레지스터·스택 상수 인자(로그 함수의 `__LINE__` 자리는 뺌)로 이름 붙인다. 한 블록에서 같은 작은
  상수를 12바이트 이상 저장하면(인라인된 memset·집합 초기화) 가짜 호출 `(fill)(값, 바이트)` 로 친다.
  * `follow`(B): "X 를 부른 뒤에는 함수를 나가기 전에 **반드시** E 를 부른다"가 한쪽에서만 성립 — 예: 원본은 `continue` 로 정리 호출을 건너뛰는데
    복원은 항상 부른다. 보고 꼴 `E after X`. 양쪽에 다 있는 호출 이름(같은 인자로 구분되는 자리)끼리만 본다.
  * `path`/`pathv`(C): 그 호출이 일어날지를 가르는 비교 `(호출, 관계, 상수)` — `> K` 는 `>= K+1` 로, `subs`/`cbz`/`tst` 는 같은 비교로 읽는다.
    앞선 조건 때문에 뜻이 같은 비교(`u>= 2` 와 `== 2`)도 다르게 나오므로 참고용이다.
  * **64비트(두 워드) 비교**도 한 비교로 읽는다 — `cmp aH, bH ; cmpeq aL, bL`(Thumb-2 는 사이에 `it eq`) + 부호 없는 조건(eq ne hs lo hi ls),
    `cmp aL, bL ; sbcs t, aH, bH` + ge/lt(부호 있음)·hs/lo. 상수는 두 워드를 합친 값이고(피연산자를 바꾼 `999 >= x` 꼴은 두 워드가 모두
    레지스터에 있다), 32비트와 같은 정규화를 64비트 폭으로 한다: `999 >= x` = `x <= 999` = `x u< 1000`. 보고 꼴 `E when (64-bit) u< 1000`.
    폭이 다른 비교는 다른 비교다(`u< 1000` 과 `(64-bit) u< 1000`). 그 쌍이 실제로 세우지 않는 플래그의 조건(cmp+cmpeq 뒤의 ge/lt 등)은 사실로 삼지 않는다.
  * `flip`(B): 같은 호출을 가르는 **같은 비교·같은 상수인데 방향만 반대**(원본 `x u< 1000` 일 때 호출, 복원 `x u>= 1000` 일 때 호출)이고 상수가
    작은 수(\|K\| ≤ 255)가 아닐 때. 블록 배치를 바꿔 조건이 반대로 인코딩된 것(`bhs` 로 건너뜀 ↔ `blo` 로 들어감)은 같은 사실이라 여기 오지 않는다 —
    남는 것은 동작이 뒤집힌 경우다(예: 타임아웃 검사 `경과 < 한계` ↔ `경과 >= 한계`). 보고 꼴 `call condition reversed original only: … | rebuilt only: …`.
    A·B 항목이므로 반영 경로의 의미 검사(`moves away from the original`)와 audit 에도 잡힌다. 작은 상수(`== 0` ↔ `!= 0`)는 무엇을 0 과 견주는지
    알 수 없어 C(`path`)로 남는다.
  * 돌아오지 않는 호출(`abort`·`__stack_chk_fail`… + 코드 끝에 놓인 `bl`)에서 블록을 끊고, 끝없는 루프는 진입 블록을 출구로 본다.
    `.part` 조각 구성이 다르거나 인라인 본문을 펼친 함수는 경로 사실을 비교하지 않는다.
* 스택 인자는 sp 에서 위로 **이어서** 쓰인 칸만, 그리고 함수가 다시 읽지 않는 칸만 센다(인자 옆에 스필된 상수를 인자로 보지 않는다).
* 한계: 값 추적은 근사다 — B·C 는 최적화 차이로도 달라진다. 값이 레지스터를 거치지 않는 차이(산술식 구조, 자료형 폭)는 못 본다.
  경로 사실은 호출과 큰 상수 저장만 본다 — 호출이 없는 길의 차이(지역 변수 한 개 저장)는 못 보고, 컴파일러가 가지를 합치거나 나누는
  방식(점프 스레딩, 루프 조건 복사)이 다르면 달라질 수 있다.

## 6. audit · prov · status
* **audit** — 반영 직전에 남긴 백업(`<backups>/<대상>_<시각>`)을 시간순으로 잇고 마지막에 현재 소스를 붙여, 구간마다 바뀐 CU 를 컴파일해
  함수별 (등급, lint A·B 항목)을 구한다. 반영 뒤에도 일치하지 않는 함수의 항목이 늘어난 구간 = 의미가 원본에서 멀어진 반영. 고치지 않고 목록만 낸다.
* **prov** — 함수별 출처 표시: `confirmed`(바이트 일치 + 추정 기록 없음) / `bytes-only`(바이트는 같지만 형태 일부가 추정: 자리표시 선언, 소스의
  추정 주석, 죽은 가드 같은 탐색·수동 반영, 문서의 추정 기록) / `unverified`(미일치). 키워드·문서는 `[provenance]` 설정.
* **status** — `[unit.*]` 보고 단위를 사본에서 빌드해 SHA 와 CU별 등급 수를 기록하고, 이전 기록보다 나빠지면 경고(종료 코드 2):
  빌드 실패, SHA 일치→불일치, match 감소, diff·missing 증가, `done` 단위의 SHA 불일치.

## 7. 대상 추가
`recoder.toml` 에 `[target.<이름>]`(단일 CU 컴파일·채점)과 `[unit.<이름>]`(전체 빌드·SHA 보고)을 적는다. 값은 `recoder env detect` 결과에서 온다:
`mount`(원본이 컴파일된 절대 경로 = `path.source_root`), `date`(`build.timestamps` 의 `__DATE__`/`__TIME__`), 툴체인의 `c_flags`
(`flags.c.typed`), CU 표 `cus`(`cu.order` — 링크 순서). 예시는 [config.md](config.md)와 README.

소스 배치는 두 가지다. 기본(`layout = "src"`): `<소스>/<대상>/src/` 에 편집본(`@N` 줄 고정 표시가 든 `.src`)을 두고 생성물은 `dest` 규칙의
폴더로 간다. flat(`layout = "flat"`): 소스가 대상 폴더에 바로 있다. `.src` 의 `@N` 줄은 "다음 내용이 생성물의 N번째 줄에 온다"는 표시 —
디버그 정보의 줄 번호를 원본에 맞춘다(linepad 방식 pad·trim·fit·fit-tail).

## 8. 패턴 추가
1. 변형 코드: `patterns.py` 에 `@pattern('이름')`(위치가 여럿이면 `@sites` 도) 함수 `gen(ctx)` 를 쓰고 `Variant(이름, 위치 꼬리표, 새 함수 줄 목록,
   other=[(파일, 다른 함수, 새 줄)], gsubs=[(정규식, 치환)], risky=…)` 를 yield 한다. `ctx.L` 은 함수 줄(`@N` 줄 포함 — 건드리지 말 것),
   `ctx.files` 는 모든 편집본 글. 줄 수는 되도록 유지한다.
2. 원인·근거: `knowledge/patterns.toml`(또는 프로젝트의 `[knowledge] files`)에 `name, kind, cause, evidence, gcc, arch` 를 적고 `recoder init`.
   `evidence` 는 "확인 사례 N건, 툴체인 X" 꼴로, `gcc`·`arch` 는 그 효과를 확인한 GCC 판과 코드 생성(arm/thumb2)이다 — 정보용이며 탐색은 모든 패턴을 시험한다.
`__builtin_expect` 는 진단용으로만 쓰고 변형으로 넣지 않는다.

## 9. probe — 분기 확률 진단
1. 함수의 조건 분기(한 줄 안에서 닫히는 `if`/`while`/`for` 조건, 최상위 `&&`·`||` 피연산자)를 찾는다.
2. 분기 하나에 `__builtin_expect(!!(조건), 0|1)` 를 넣고 `--param builtin-expect-probability=N`(기본 55,65,75,85,90,95,99)을 훑어 그 CU 만 컴파일,
   대상 함수의 판정·diff 줄 수를 기준선과 비교. 좋아진 분기 상위 2개는 최선 확률 둘레를 1~2 % 간격으로 다시 훑는다.
3. 일치가 안 나오면 **분기 둘을 함께** 건다. 한 번의 컴파일에는 적중률 N 이 하나뿐이라(`--param` 도, 진단용 사본도) 표기를 단 분기는 저마다
   참일 확률이 N % 이거나 100−N % 다 — **방향은 분기마다 따로, N 은 훑는 값 전부**를 시험한다(한 분기 60 %·다른 분기 40 % = `1` + `0`, N=60).
   쌍마다 방향 4가지 × N 개수만큼 설정이 있으므로 분기 하나씩의 결과로 순서를 매긴다(`probe.pair_plan`): ⓪ 한 분기로 가장 좋아진 설정 3개에
   다른 분기를 겹친 것 ① 두 분기 모두 혼자서 함수를 움직이고(어느 확률에서든) 그 설정이 혼자서는 기준선보다 나쁘지 않은 것 ② 한쪽·양쪽이 혼자서는
   나빠지는 것 ③ 혼자서는 어느 확률에서도 아무것도 바꾸지 않는 분기가 낀 것 — 같은 등급 안에서는 두 설정의 diff 합이 작은 것, 소스 줄이 가까운 것 먼저.
   컴파일 수는 분기 하나씩 훑은 횟수까지(최소 64, 최대 `[probe] max_combo` = 240; `--combos N` 으로 지정, 0 이면 건너뜀)이고 일치가 나오면 멈춘다.
   가장 좋은 조합은 같은 방향으로 나머지 N 과 그 둘레(1 % 간격)를 더 훑어 창을 낸다:
   `two-branch combination: #0 L57 (src 61) … true 51~63% + #1 L58 (src 62) … true 37~49% -> match` / `markers #0=1, #1=0 at hit rate N=51~63 [N:diff …]`.
   출력 `N of M settings compiled` 의 M 이 전체, N 이 실제 컴파일 수다(한도에 걸렸으면 `limit …`). JSON `pairs{tried, of, limit, stop, tier}`,
   `combo{ok, diff, N, window, cells, sets[{k, dir, p, ps, line, file, src_line, at, cond, hints}]}`.
4. `-fdump-tree-profile_estimate-details-lineno` 덤프로 **지금 소스에 컴파일러가 매긴 예측 확률과 근거 휴리스틱**을 분기 줄에 붙이고
   (덤프의 `[파일 : 줄]` 과 분기의 **컴파일러가 세는 줄**을 맞춘다 — 아래 "줄 번호"),
   목표 창에 드는 한 단계 변경(휴리스틱 하나 빼기·더하기·바꾸기 — 이 CU 덤프에서 관측된 값만)을 힌트로 낸다. 조합이 최선이면 그 두 분기
   각각에 창과 힌트를 낸다(`hints for #k of the combination (both branches at once)` — 두 창은 함께 맞아야 하고, 표기의 방향이 50 % 의 어느 쪽인지를 정한다).
5. 자연형 후보를 진단 표기 없이 채점: 가드·반환·비교·switch 계열 패턴 + 중첩 중복 가드 · 죽은 부정 가드(순수식만).
판정: `probability-cause` / `probability-partial` / `not-probability`, 일치하는 자연형이 있으면 `+natural`.
**줄 번호.** 줄을 세는 방법은 셋이고 섞으면 안 된다: ① 고치는 파일(`.src`)의 줄 ② 생성 파일의 줄(`@N` 줄 고정을 적용한 것) ③ 컴파일러가 세는 줄(②에 `#line` 을 적용한 것 —
덤프, `__LINE__`, 줄 표의 수이고 원본의 줄 번호와 견주는 수). probe 가 대는 줄은 전부 ③이다: 분기 목록·조합·판정의 `#k L<n>`, 자연형 후보 이름 끝의 `#L<n>`,
`--dump` 의 `bb … line <n>`. ①이 다르면 `(src N)` 을 붙인다(`#4 L133 (src 141) if fd == -1`, `bb 7 line 133 (src 141)`), `#line` 이 다른 파일을 가리키면 `파일:줄`.
JSON 은 `branches[]`·`best`·`combo.sets[]` 에 `line`·`file`(③), `src_line`(①), `at`(표기)를 주고, `gen_file`(생성 파일 이름)과 `lines`(`exact` | `approximate: …`)를 둔다.
①→② 는 대상의 줄 생성기 그 자체로 구한다(`core.line_map` → `tools/linepad.linemap`: 생성기가 내는 줄마다 어느 `.src` 줄에서 왔는지 들고 있다). "`@N` 뒤 줄은 N, 그 뒤는 하나씩"으로
세면 틀린다 — `fit`·`fit-tail`·`trim` 은 앞 구간이 넘치면 빈 줄을 지우거나 줄을 합쳐 `@N` 을 지키므로 그 뒤 줄이 당겨진다(합친 줄은 같은 번호). 생성기가 거부하는 글(지나간
줄을 가리키는 `@N` 등)은 줄 고정만으로 세고 `lines` 와 출력의 `!` 줄이 어림임을 알린다. crossport 의 `pin` 꼴이 두 판의 줄 번호 차이를 잴 때도 같은 지도를 쓴다.
**진단 표기는 반영할 수 없다** — 반영 경로가 `[diag] markers` 가 새로 든 변경을 거부한다(`--force` 로도 통과 안 됨).
`--param builtin-expect-probability` 가 없는 컴파일러(GCC 4.9 앞 — "invalid parameter" 로 거부한다)는 `__builtin_expect` 의 확률이 컴파일러 본체의 예측 표에
든 적중률 하나(99.96 %)로 고정이다. 이때 probe 는 둘 중 하나로 돈다(출력 첫 줄의 `probabilities …`, JSON `expect`):
* `patch` — 툴체인 `caps.expect_patch` 에 컴파일러 본체(`cc1`·`cc1plus`, 호스트 경로)를 적어 두면, 작업 폴더 사본에 **적중률 숫자 하나만 N % 로 바꾼 진단용 사본**을
  만들어 `-B` 로 앞세워 같은 훑기를 한다(`tools/expectpatch` — 예측 표를 내용으로 찾는다: "__builtin_expect" 이름의 주소 뒤에 적중률·플래그가 오고 표가 "combined" 로
  시작; 나머지 바이트는 그대로라 다른 코드 생성은 같다). 컴파일러 자체 설정도 함께 시험해 `0`·`100` 칸으로 보인다(GCC 4.6 은 0.04 %·99.96 % — 본체에서 읽은 값을 출력에 적는다; 1 %·99 % 와 결과가 다를 수 있다).
  표기 없는 소스를 각 N 으로 컴파일한 대조(`control`)가 기준선과 다르면 `! control: …` 줄이 나온다 — 그 함수에 이미 `__builtin_expect`(매크로·인라인된 헤더 코드)가
  있어 훑기가 그것까지 움직인다는 뜻이다. 툴체인 폴더는 읽기만 하고, 이 사본으로 만든 것은 결과물이 아니다.
* `fixed` — `caps.expect_patch` 가 없거나 표를 못 찾으면 컴파일러 자체 설정 둘(`1`·`99` 칸)만 시험하고, 그 까닭과 설정 방법을 `!` 줄로 낸다. 확률 창이 없으므로
  조합 힌트는 내지 않는다(`prediction-combination hints: not available`). 이때는 `--dump` 의 예측 확률과 자연형 후보로 판단한다.
한계: 확률 N 은 컴파일 한 번에 하나(그 CU 의 모든 `__builtin_expect` 가 같이 움직인다) — 두 분기 조합에서 각 분기는 N % 또는 100−N % 이므로
50 % 에서 떨어진 정도가 서로 다른 조합(60 % 와 85 %)은 표기로 만들 수 없다. 조합은 분기 둘까지, 한도 안에서 순서대로만 본다. 여러 줄 조건·삼항·switch 는 대상 아님.

## 10. crossport — 판 사이 이식
한 대상에서 일치로 반영된 변경을 같은 묶음(`[families]`)의 다른 대상의 같은 이름 함수에 시험한다(예: `libnet_v1` → `libnet_v2`, 컴파일러 판이 달라도 됨).
변경을 줄 묶음으로 나눠 대상 함수에서 **앞뒤 줄까지 같은 자리가 하나뿐일 때만** 넣는다. 채점은 `run` 과 같고, 개선만 보고하며 반영하지 않는다 —
`--apply` 는 better 만 apply-patch 경로로 반영한다. 한계: 글 수준 이식이다 — 의미는 아래 의미 검사와 반영 경로의 lint 가 본다.
원천 함수는 기본으로 지금 일치하는 것만 쓴다. `--any-state` 는 아직 일치하지 않는 원천 함수의 변경도 쓴다(원본이 뒷받침하는 동작 교정을 다른 판에 옮길 때).
* **"지금 일치"의 기준**: functions 표가 아니라 현재 소스다 — 관련 대상의 CU 를 한 번씩 컴파일해(캐시됨) 함수별 판정을 얻는다. functions 표는 마지막
  `scan` 때의 판정이라, 그 뒤 반영으로 일치하게 된 함수가 표에는 `diff` 로 남아 있다(그 함수와 그 헬퍼의 변경이 원천에서 빠지던 원인). 표와 다르면
  `<대상>: N function(s) changed between match and no match since the last scan` 한 줄을 낸다. 대상 쪽의 불일치 함수 목록도 같은 판정으로 고른다.
* **함수 이름도 현재 컴파일의 것**이다. 클론 번호(`f.constprop.50`)는 그 앞에 만들어진 클론 수라, 다른 함수를 고치면 바뀐다 — 표에는 마지막
  `scan` 때의 번호가 남는다. 표의 심볼과 지금 컴파일된 심볼을 CU 안에서 짝짓고(`search.relink`: 번호만 다른 심볼끼리 번호 순서대로, 개수가
  다르면 같은 이름 먼저·남은 것이 하나씩일 때만), 그 뒤로는 지금 심볼로 표시(JSON `found[].func`)·컴파일·판정한다. 판정도 그 심볼의 것이다
  (한 함수의 클론이 둘이면 각각). 후보가 번호를 스스로 옮기는 경우도 같은 방법으로 따라간다(`search.verdict_in`). 번호가 달라졌으면
  `<대상>: N function(s) carry another clone number than at the last scan (f.constprop.50 → .constprop.49)` 한 줄을 낸다. 시도 기록(attempts)은
  `fn` 등 다른 명령이 찾는 표의 심볼로 남긴다.
* **의미 검사**: better·mixed 로 판정된 후보는 lint 사실을 뽑아 기준선과 비교한다. 일치하지 않는 함수에 lint A·B 항목이 새로 생기거나(원본에 있는
  문자열·호출이 사라짐, 원본에 없는 전역이 생김, 로그 줄 번호가 어긋남) 원본과 같이 넘기던 상수 인자가 사라지면(`f(0)` → `f(&x)`) `risky` 로 바꾸고
  `moves away from the original: 함수 - 항목` 줄(JSON `found[].semantic`)을 붙인다. 이런 후보는 조합의 바탕으로 쓰지 않고 `--apply` 로 반영하지도 않는다 —
  다른 줄 수가 줄어도 원본이 하는 일을 지우는 변경은 개선이 아니다.
* **헬퍼 묶음**: 함수가 부르는 함수 가운데 functions 표에 자기 행이 없는 것(컴파일러가 호출자에 합친 static·inline 헬퍼)은 호출자를 통해서만 코드에
  나타난다. 그런 헬퍼의 변경을 호출자의 변경으로 함께 옮기고 호출자로 채점한다(`net_open/h1.keep+set_params/all6.pin` 처럼 표시, `--no-helpers` 로 끔).
  헬퍼는 자기 판정이 없으므로 원천에서는 **호출자가 지금 일치하는지**로 쓸지 말지를 정한다.
* **옮기는 꼴**: `keep`(대상의 줄 수·`@N` 유지), `lines`(원천의 줄 나눔, 원천의 `@N` 은 버림), `pin`(원천의 줄과 `@N` 을 그대로 가져오되 `@N` 을 그
  자리의 두 판 줄 번호 차이만큼 옮김 — 줄 묶음 바로 앞의 같은 줄의 줄 번호 차이). 중괄호가 서로 맞물리는 이웃 줄 묶음은 한 묶음으로 다룬다.
* **적용 가능 검사**: 컴파일 전에 대상 판의 소스와 대조해, 대상에 없는 이름을 쓰는 후보는 error 가 아니라 `na`(not applicable)로 세고 사유를 붙인다 —
  `missing-identifier`(원천이 자기 소스에 선언한 함수·전역·매크로가 대상에 없음), `missing-member`(대상의 구조체에 없는 멤버), `needs-local`(지역
  변수의 선언이 옮기지 않는 줄 묶음이나 안쪽 블록에 있음), `drops-local`(아직 쓰는 지역 변수의 선언을 지움), `redeclares-local`, `unbalanced:braces`(중괄호),
  `unbalanced:else`·`unbalanced:case`·`unbalanced:default`·`unbalanced:break`·`unbalanced:continue`(문장의 반쪽만 옮겨짐 — 중괄호 수는 맞는데 어느 `if` 도
  받지 않는 `else`, switch 밖의 `case`/`default`, 루프·switch 밖의 `break`/`continue`. 대상 판이 그 자리에서 다른 블록을 닫거나 그 `if` 에 이미 `else` 가
  있는 경우다), `duplicate-case:라벨`(대상의 switch 에 이미 있는 case 라벨 — 쓰인 글이 같을 때, 숫자는 값으로 비교),
  `needs-label:이름`(옮긴 `goto 이름` 의 라벨이 함수 어디에도 없음 — 라벨은 옮기지 않는 줄 묶음에 있다), `redeclares-label:이름`(함수에 이미 있는 goto 라벨),
  `line-pin`(`@N` 을 줄 생성기가 맞출 수 없음), `arg-count`(옮긴 줄의 호출이 넘기는 인자 수를 대상 판의 선언이 받지 않음 — 두 판이 같은 함수를 인자 수가
  다르게 선언한 경우. 대상의 선언이 모두 인자 수를 고정할 때만 본다: `...`·기본 인자·빈 괄호·매크로·같은 이름의 지역 변수는 컴파일러에 맡긴다. 같은 후보가 그
  함수 자체의 변경을 함께 옮기면 거르지 않는다). 두 판 어디에도 선언이 없는 이름(라이브러리 함수·시스템 매크로)은 컴파일러에 맡긴다. `--no-check` 는 전부 컴파일.
  문장 구조 사유(`unbalanced:else` 등·`duplicate-case`·`needs-label`·`redeclares-label`)는 읽기가 확실할 때만 낸다: 주석·문자열·전처리 줄 안의 낱말은 문장이 아니고, 함수 몸에 조건부
  지시문(`#if` `#else` …)이나 `#include` 가 있거나, 문장 가운데에 키워드가 나오거나(`EACH(i) if (…)` 처럼 문장의 일부를 대신하는 매크로), 매크로로 시작한
  문장 바로 뒤의 `else`(`CHECK(x); else …` — 매크로가 `if` 를 열어 둘 수 있다)이거나, 대상 판의 글이나 원천 판의 글 자체가 깨끗이 읽히지 않으면 판정하지 않고
  컴파일러에 맡긴다. `이름(...) { … }` 꼴 블록은 루프이자 switch 로 본다(그 안의 `break`·`case` 는 따지지 않는다). 반쪽 사유로 걸린 줄 묶음은 버리지 않는다 —
  나머지 반쪽을 가진 다른 줄 묶음과 합친 후보(`h1+h2`, 전체, 조합 단계)는 그대로 만들어 검사한다.
* **컴파일 오류의 사유**: 검사를 통과했는데 컴파일러가 거부한 후보는 `error` 로 세고, 컴파일러의 첫 진단에서 읽은 `종류:내용` 사유를 붙인다. 내용은 비지 않는다 —
  이름이 있는 종류는 그 이름(`undeclared:이름` `no-member:멤버` `redeclared:이름` `too-many-args:함수` `too-few-args:함수` `conflicting:이름`
  `conversion:형 to 형` `line-pin:@N`), 이름이 없는 종류는 진단 메시지 자체(`syntax:메시지` `type:메시지` `other:메시지`, 64자까지)다. 그래서 서로 다른 오류가
  한 칸으로 합쳐지지 않는다. 요약 줄 아래에 사유마다 예 하나가 붙는다: `사유 ×건수: 파일:줄:열: 메시지  [대상 함수 ← 원천 출처 후보]`(자주 나온 8개까지).
  파일·줄은 컴파일러가 댄 것(생성된 소스의 줄 = 컴파일러가 세는 줄)이다. JSON `errors[]` 에는 오류 후보 전부가 `{target, func, name, src, via, hunk, reason,
  at, message, preview}` 로 실린다. 줄 생성기·툴체인 단계에서 난 예외가 사유가 될 때는 예외 클래스·인자·발생 위치(`KeyError('') at 파일:줄 (함수)`)를 적는다.
  대상 판의 CU 가 지금 소스로 컴파일되지 않으면 그 CU 의 후보는 견줄 기준이 없어 채점하지 않는다 — `! <대상> <CU>: the current sources of this CU do not
  compile (사유 - 위치)` 줄과 JSON `nobase[]` 로 알린다. 대상을 여기서 아예 빌드할 수 없어 현재 소스 판정을 못 구하면(functions 표로 대신한다) `! <대상>: the
  current sources could not be compiled (예외 …)` 줄이 나온다.
* **조합**: 함수와 헬퍼 각각의 가장 좋은 후보를 합치고(bundle), 그 뒤 줄 묶음을 하나씩 더해 좋아지는 동안 계속한다(`--depth` 단계, 0 = 끔).
* **줄 표 행**: `line +N` 은 **코드가 일치하는 함수** 가운데 줄 표가 다른 것의 수라, 아직 일치하지 않는 함수의 줄 표는 거기 잡히지 않는다(후보가 두 줄을 한 줄로
  합쳐 원본의 행을 잃어도 `line +0`). 그래서 함수마다 **줄 표에 행이 있는 소스 줄**(`파일:줄` — 주소·줄마다의 행 수·판별자는 블록 배치를 따라 달라지므로 뺀다)의
  집합을 원본과 견준다: `rows -L/+N` 의 L 은 원본에 있고 지금 소스에도 코드가 있던 줄 가운데 후보에서 코드가 없어지는 줄 수, N 은 원본에 없는 줄에 코드가 새로 생긴 수.
  L 이 0 이 아니면 `! line rows of the original lost: 함수 행, …` 줄에 행을 적고, 판정은
  better 가 아니라 **mixed** 다(`--apply` 는 넘어간다). 묻는 함수는 행 이름까지, 그 함수를 인라인한 호출자 같은 다른 함수는 수만(`함수 2 rows`) 보인다.
  이런 후보는 원천 판과 이 판의 줄 나눔이 다른 것이다(원천은 `if (f() != 0)` 한 줄, 이 판 원본은 호출 줄·비교 줄 둘) — 코드 꼴은 가져오되 이 판 원본의 줄 표에 맞춰
  줄을 다시 나눈다. `apply`·`apply-patch` 도 전체 빌드 전후를 같은 방법으로 견줘 `warning: N line row(s) of the original lost - …` 를 낸다(거부는 아님, JSON `rows_lost`).
  같은 점수면 행이 원본에 가까운 후보가 앞선다. JSON 은 `found[].rows{lost, back, new, gone, funcs}`·`found[].rows_lost`. `run` 의 후보 줄에도 잃는 행이 붙는다.
  한계: 코드가 다른 함수에서는 줄 나눔이 아니라 코드 차이 때문에(문장이 다른 줄 코드에 합쳐짐, 두 출구가 하나로 합쳐짐) 줄의 코드가 없어질 수도 있다 — 행 이름을 보고 판단한다.
* 개선이 없는 (대상, 함수)는 `no improvement (na=… same=… worse=…); 사유` 한 줄로 왜 못 옮겼는지 보인다. JSON 은 `stats` `na` `reasons` `errors` `nobase` `unported`.

## 11. 툴체인 플러그인
`recoder/toolchain/` 은 로컬·Docker·Wine 공통 인터페이스(`compile(T, w, cu, extra)` · `command()` · `caps` · `describe()`)만 갖고 프로젝트 값이 없다.
`docker` 는 작업 폴더를 원본 절대 경로(`mount`)에 붙여 디버그 정보의 경로를 재현하고, `wine` 은 Windows 용 크로스 컴파일러를 Docker 안 Wine 으로 돌린다
(`script` 는 이미 있는 래퍼를 부른다). `caps.expect_prob` 가 false 인 툴체인(GCC 4.9 앞)은 `--param` 으로 확률을 훑지 못한다 — `caps.expect_patch` 에 컴파일러 본체를
적어 두면 플러그인이 `--param builtin-expect-probability=N` 을 "적중률 N 인 진단용 사본을 작업 폴더에 쓰고 `-B` 로 앞세움"으로 바꿔 실행한다(`expect_mode()` 가
`param`·`patch`·`fixed` 중 무엇인지와 안 되는 까닭을 알려 준다, 9절).

## 12. 근거·한계, 스냅샷, 계약, 금지어 검사
* 모든 판정·보고 명령은 근거(어떤 바이트/명령/심볼/빌드/기록 비교로 판정했는지)와 한계(가림·근사·범위·툴체인)를 붙인다. 실제 값에서 만든다.
* `export`/`import`: 대상별 상태·시도 이력·패턴 + 소스 파일 SHA-256 + 도구·툴체인 판을 JSON(.gz)으로. 캐시·산출물·백업은 담지 않는다.
* `contracts`: argparse 정의 + `contracts.CONTRACTS` 에서 [../commands.md](../commands.md) 를 생성. 명령을 바꾸면 `recoder contracts --write`.
* `scrub-list` 는 원본 바이너리의 심볼·문자열·DWARF 이름에서 금지어 목록을 만들고, `scrub-check` 는 공개할 폴더에 그 낱말·전자우편·홈 경로가
  있는지 본다(바이너리는 안의 인쇄 가능한 문자열 — 심볼·DWARF 이름·경로·문자열 — 을 꺼내 같은 방식으로 검사하고, 압축 파일은 "들여다보지 못함"으로 따로 알린다). 원본에 들어 있지만 그 자체로 공개된 이름(툴체인 런타임 심볼, 배포판 패키지 판 조각, 공개 제품명)은
  `knowledge/scrub_allow.toml` 에 **사유와 함께** 적혀 있어 "allowed" 로 따로 보고되고 건수에 넣지 않는다. 프로젝트가 확인한 낱말은 `[scrub] allow`.

## 13. MCP 서버와 공개 테스트
* `recoder mcp` — 표준 입출력 JSON-RPC(MCP) 서버. 표준 라이브러리만 쓴다. 도구 `status` `fcmp` `lint` `search_patterns` `env_detect` `probe`
  `submit_patch` 는 각각 해당 명령을 `--json` 으로 자식 프로세스에서 돌리고 그 JSON 문서(result·evidence·limitations)를 그대로 돌려준다.
  `submit_patch` 는 따로 쓰는 경로가 없다 — 수정(통합 diff 또는 파일 전체)을 `apply-patch --strict` 에 넘길 뿐이다(진단 표기 → 사본 빌드 비교 →
  의미 검사 → 착시·호출 추가 → 백업 → 반영 → 제자리 재빌드 → 일치 수가 줄면 되돌림). 도구 호출은 한 번에 하나씩 돌고, 빌드 중에도 `ping` 에 답한다.
  Claude Code 등록은 `recoder.toml` 옆의 `.mcp.json`(영문 README 의 "MCP server" 참고).
* `recoder cmp <단위> [함수…]` — `.o` 를 주지 않으면 그 단위의 status 빌드 사본에 있는 `.o` 전부와 비교한다(소스가 바뀌었을 때만 다시 빌드).
* `recoder pat search <낱말…>` — 패턴 지식(이름·원인·근거)을 낱말로 찾는다. 프로젝트 설정 없이도 된다.
* 공개 테스트: `tests/test_fixtures.py`(패키지에 든 fixture `tests/fixtures/demo` · `paths`(경로 사실) · `regs`(값 추적) · `cand`(후보 의미 검사) — 컴파일러 불필요), `tests/test_example.py`(예제 프로젝트
  `examples/demo` 를 사본에서 끝까지: env verify → status → run → apply → apply-patch → 바이트 일치), `tests/test_mcp.py`(MCP 서버를 실제 stdio 로),
  `tests/test_parallel.py`(명령 여러 개를 동시에: 새 DB, DB 쓰기, 빌드 사본 한 번만 빌드, 수정 직후 섞어 돌리기, apply-patch 차례 지키기).
  컴파일이 필요한 테스트는 예제의 컴파일러가 든 Docker 이미지가 없으면 건너뛴다(`RECODER_VAR_IMAGE` 로 지정 가능).
  프로젝트 설정이 없는 곳에서 `recoder selftest` 를 돌리면 예제 프로젝트 사본을 설정으로 삼아 돈다.

## 14. 파일 구성
`cli.py`(명령), `config.py`(설정 로더), `core.py`(어댑터·컴파일·채점·함수 위치), `fcmp.py`(비교기), `lint.py`(의미 대조), `search.py`(실행기·기준선·
전체 빌드·백업), `patterns.py` + `knowledge/patterns.toml`(변형과 지식), `probe.py`, `crossport.py`, `audit.py`, `prov.py`, `status.py`,
`guards.py`(진단 표기 검사·엄격 규칙), `report.py`(근거·한계·JSON), `snapshot.py`, `contracts.py`, `env.py`(빌드 환경 파악), `scrub.py` + `knowledge/scrub_allow.toml`,
`toolchain/`(플러그인), `tools/`(linepad·linetable·numsyms·funcorder·expectpatch), `mcp/`(MCP 서버), `selftest.py` + `tests/`(+ `tests/fixtures/demo`). 예제 프로젝트는 저장소의 `examples/demo`.
