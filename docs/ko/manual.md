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
recoder apply-patch app <patch|수정된 .src|폴더> [함수] [--dry-run] [--force] [--note ..] [--as 소스파일]   # 수정본은 원래 파일 이름 그대로(다른 이름이면 --as)
recoder rescore app net_send '변형'    # 기록된 변형을 지금 규칙으로 다시 채점
recoder verify app                     # 현재 소스 전체 빌드(사본) 수치
recoder pat list | pat show 이름 | pat add 이름 --cause .. --evidence .. [--variant 코드이름]
recoder log app net_send [이름 --result better|worse|same --note ..]   # 이름을 주면 기록, 안 주면 조회(--result/--note 만 주면 오류)
recoder note app net_send 메모… [--state guess]
recoder cmp <대상|원본 ELF> <.o> [함수…] [-v] [-q] [-d]         # -d: 함수마다 dN btN [poolN] (4절)
recoder cmp <단위> [--cu <CU>] [함수…] [-q] [-d]                # 단위의 빌드 사본 .o 전부(단위: 이름·라벨·원본 파일 이름; 함수: 심볼·소스 이름)
recoder cmp <단위> [함수…] --calls | --sites                    # 디버그 스코프 세부(바이트가 같은 함수는 오프셋 짝) / 자르지 않은 세부 + 호출 자리 전체 표
recoder cmp <단위> [함수…] --frames                             # 스택 틀: frame 원본/재빌드(sub sp 바이트) · slots N/M(정렬 짝이 다른 오프셋을 가리키는 원본 칸) — variants 칸에도 같은 수치
recoder cmp <단위> [함수…] --cases                              # 점프 표(switch): case 값 → 몸통, case 몸통의 소스 순서 원본 | 재빌드(SOURCE ORDER differs)
recoder wait [--pid PID]… [낱말…] [--any] [--timeout 초]        # 프로세스·다른 recoder 명령이 끝나기를 기다림(인자 없으면 도는 recoder 명령 목록, 11절)
recoder variants app spec.py [-j 8] [--list] [--only a,b] [--keep 폴더] [--dump 옵션] [--rows] [--full best|all]   # 손으로 쓴 변형 목록을 한꺼번에 컴파일해 표로(15절)
recoder why <단위> [함수…]                                       # 차이 분류: regs · slots · layout · order · ifconv · tail · data · const · struct 의 몫, 처음 갈라지는 오프셋·줄, 크기 합과 링크 여유, 종류별 힌트(commands.md "why 읽는 법")
recoder isolate <대상> <함수> [--grid]                           # 함수 격리 진단: 다른 함수 몸통을 뺀 사본에서 그 함수가 전체 CU 와 같은 바이트인지 확인, 표시한 분기만 확률 격자(commands.md "isolate 쓰는 법")
recoder containers [rm|run -- 명령…] [--prefix P]               # 이름 붙은 컨테이너 목록·정리·이름 붙여 실행(11절)
recoder status [--all] [대상…] [--no-build] [--no-record] [-v]
recoder lint <대상|all> [함수…] [-g A|B|C] [-a] [-v] [-d]      또는  recoder lint <원본 ELF> <.o> [함수…]
recoder audit [대상…] [-v]             # 반영 이력 재검사
recoder prov [대상…] [--refresh] [-v]  # 출처 표시
recoder probe app net_send [--dump|--dump-only] [--probs 50,55,65,…] [--branch k,…] [--combos N] [--quick] [--bisect]
recoder crossport [원천…] [--to 대상,…] [--func 이름,…] [--from backups|current|both] [--all] [--apply] [--no-lines|--only-lines]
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
`apply-patch` 의 입력은 셋 중 하나다: ① unified diff, ② **수정본 파일** — 경로가 소스 파일 이름으로 끝나야 한다(`/tmp/w/net.c.src` → `net.c.src` 전체를 바꿈),
③ 수정본 폴더(소스 파일과 이름이 같은 파일만 읽는다). 수정본을 다른 이름으로 둔 경우(`net.c.src.new`, `net_v2.src`)는 `--as <소스 파일>` 로 어느 파일의 수정본인지 알려 준다.
`--as` 없이 주면 아무것도 빌드하지 않고 `name-mismatch` 로 거부한다(예전에는 patch(1) 로 넘어가 "Only garbage was found in the patch input" 만 나왔다):
```
patch failed: /tmp/w/net_v2.src is neither a diff nor named like a source file of libnet_v1 (no source file net_v2.src)
  an edited copy must carry the name of the source file it replaces (the names are those of <소스>/libnet_v1/src); a patch must be a unified diff (`--- file` / `+++ file` / `@@` lines)
  closest by content: net.c.src (99% of the lines in common)
  if it is the edited copy of net.c.src: rename it, or name the file with --as:  recoder apply-patch libnet_v1 /tmp/w/net_v2.src --as net.c.src
```
결과의 `closest[{file, likeness}]` 는 내용이 가장 비슷한 소스 파일들이다(likeness = 공통 줄 × 2 / 두 글의 줄 수; 0.5 이상이면 글 출력에 이름이 나온다).
이름이 맞는 파일이 하나도 없는 폴더도 같은 사유로 거부한다(예전에는 "no change"). `--as` 는 수정본 파일 하나에만 쓴다 — diff·폴더에는 거부하고, 검사(사본 전체 빌드·의미 검사·백업·재확인)는 다른 반영과 같다.

**줄 행 검사.** `now match M line L num N` 의 `line` 은 코드가 원본과 일치하는 함수 가운데 줄 표가 다른 것의 수다. 수정이 줄 행을 바꾸는 곳은 그 밖에도 있다:
코드가 일치하지 않는 함수, 그리고 **수정이 건드리지도 않은 함수** — 구간의 줄 번호를 바꾼 `#line` 을 되돌리지 않았거나, 줄 고정(`@N`)을 지나쳤거나, 함수 위에 줄을
더해 생성기가 그 아래 빈 줄을 접은 경우다. 코드는 그대로라 다른 어디에도 드러나지 않는다. 그래서 `apply`·`apply-patch` 는 (어차피 하는) 전후 전체 빌드에서 **모든 함수의
행을 다중집합으로**(줄·판별자, 같은 행은 있는 수만큼, 오프셋 없이) 견준다:
```
line rows of the edited function(s) (rows away from the original, before -> after): net_send 3 -> 0
warning: line rows changed in 1 function(s) the edit does not touch - 1 farther from the original, 0 closer, 0 as far as before (1 of them with their code unchanged: rows only)
  poll_ports                               28 -> 34 rows away from the original   net.c:105 x3 -> net.c:103 x3
  (the edit is not rejected for it: check the line numbers behind the edit - a `#line` that is not ended, a pin, lines added or joined above these functions)
warning: net.c.src:89 `#line 97` is still in force at the pin @99 (line 92): the compiler counts line 97 there, so every row behind it is 2 line(s) low, over 2 pins - end the renumbered stretch with `#line 99` in front of the pin
```
* *rows away from the original* = 그 함수의 행 다중집합이 원본과 다른 행 수. 코드가 일치하지 않는 함수는 블록 배치가 달라 생기는 행도 들어 있으므로 **전후 변화**가 뜻이 있다.
* 수정이 고친 함수(소스 글의 함수 범위 — `extern "C" { }` 안도 봄)는 요약 한 줄(멀어지면 `(farther)`), 그 밖에 행이 바뀐 함수는 경고 아래 줄줄이 —
  함수의 바이트도 바뀌었으면 `(its code changed too)`(인라인한 도우미가 고쳐진 경우).
* `#line` 항목은 소스에서 찾고(`@N` 뒤 글은 생성 파일의 N 줄 — 그 자리에서도 줄 번호를 바꾸고 있는 지시문), **빌드의 줄 행으로 판정**한다. 소스만으로는 둘을
  가를 수 없기 때문이다: 되돌리지 않은 실수일 수도, 일부러 번호를 바꾼 구간일 수도 있다 — 뒤의 `@N` 을 생성 파일의 물리 줄로 쓴 꼴(지시문 줄도 물리 줄을
  차지하므로 컴파일러가 세는 줄은 핀보다 낮다). 지시문 뒤(다음 지시문까지)의 줄에 행이 있는 함수의 행을, 컴파일러가 세는 번호와 핀 번호 두 가지로 원본과 견준다:
  | 판정 | 뜻 | 출력 |
  |---|---|---|
  | `intended` | 코드가 일치하는 함수가 그 구간의 줄에 행을 갖고, 전부 원본과 같다 — 컴파일러가 세는 줄이 원본의 줄 | `note: … - and so does the original: the line rows of N function(s) … (nothing to do)` |
  | `consistent` | 어긋난 행은 없는데 근거가 약하다: 구간 밖의 사본이 같은 번호를 쓰거나(`#line` 으로 같은 줄을 준 사본 — 줄 표로는 구별 불가), 코드가 다른 함수의 "코드가 있는 줄"만 같음 | `note: … - and no row of the line table says otherwise …` |
  | `differs` | 코드가 일치하는 함수의 행이 원본과 다르다, 또는 코드가 다른 함수의 줄이 **핀 번호로 세면** 원본과 정확히 같다 | `warning: … - end the renumbered stretch with `#line N` in front of the pin` |
  | `unverified` | 그 구간에 행이 있는 함수가 없거나, 있어도 코드도 줄도 달라 판정 불가(빌드가 없을 때도) | `warning: … the line table cannot say which count is meant …` |
  `recoder lint <단위>` 도 지금 소스의 항목을 빌드 사본의 줄 행으로 판정해 `differs`·`unverified` 만 `source: …` 줄(JSON `source[]`)로 내고, `intended`·`consistent` 는
  `-v` 에서만 `source (as the original has it): …` 로 보인다(JSON `source_ok[]`). 반영 결과의 `line_drift[]` 항목에는 `verdict` 가 붙는다.
* 모두 **경고**다(거부 아님, `rows_lost` 와 같음). 까닭: 아무도 고치지 않은 함수의 행은 정당하게도 바뀐다(인라인한 도우미의 줄을 바로잡을 때), 반영의 문은 일치 수와
  의미 검사이고, `--force` 는 그 모두를 한꺼번에 여는 스위치라 줄 행 때문에 늘 붙이게 되면 의미 검사까지 꺼진다. JSON 은 `rows_changed{known, edited[], other[], worse, closer, same}`·`line_drift[]`.

**디버그 스코프 검사.** 줄 행이 전부 그대로여도 `.debug_info` 는 달라질 수 있다: 인라인된 호출마다 적히는 **호출 줄**(`DW_AT_call_line` — g++ 4.9 는 호출의 닫는 `)` 줄, C 컴파일러는
함수 이름 줄), 그 순서와 겹침, 렉시컬 블록, 인라인 함수의 선언 줄이다(`scopes.py`; [commands.md](commands.md) "디버그 스코프 읽는 법"). 같은 전후 전체 빌드에서 함수별 트리를 원본과 견준다:
```
debug scopes (inlined call sites, lexical blocks, declaration lines; functions / entries that differ from the original): 10 / 60 -> 10 / 61
warning: the debug scopes of 1 function(s) end farther from the original (the line table does not show it):
  fmt_text                                 1 -> 2 entries that differ  (line)
      call line   strcat  original fmt.h:154 | rebuilt fmt.h:159
  (the edit is not rejected for it: check where each inlined call ends - a closing parenthesis or a statement moved to another line, statements joined or split, a new `{ }` scope with a declaration; `recoder cmp app <function> --calls` names the entries)
debug scopes closer to the original in 2 function(s): net_open 3 -> 0, net_send 1 -> 0
```
줄 행 경고와 같은 까닭으로 **경고**다(JSON `scopes{known, before[함수, 항목], after, worse[{cu, func, before, after, kinds, detail}], closer[], moved[]}`). 원본에 함수의 디버그 정보가 없는 대상은 `known: false`.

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
채점은 CU 전체 일치 수(fcmp: match + align), 대상 함수의 거리(정규화 diff 줄 수 d + 분기 대상 차이 bt + 풀 칸 차이 — 4절), 번호 심볼 간격 불일치(`tools/numsyms`), 줄 표 불일치 함수 수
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
| align | 명령·상수·대상은 같고 정렬 nop·리터럴 풀 패딩·풀 위치만 다름. 이 함수는 고칠 것이 없다 — 메모에 흡수 자리와 원인(아래) |
| diff | 명령이 다름(`@+오프셋(이유)`: bytes 명령·상수, sym 재배치 대상, call 호출 대상, lit 리터럴, target 분기 위치, length 길이) |
| missing / extra | 원본 CU 에 있는데 재빌드에 없음(DWARF aranges, 없으면 STT_FILE 묶음) / 재빌드에만 있음(`--gc-sections` 대상은 정상) |
| renum | 코드는 같고 클론 번호(`.part.N` 등)만 다름 — match 로 세지 않음 |
| foreign | 약한(COMDAT) 함수가 다르지만 원본에는 다른 CU 의 사본이 링크된 것 — diff 로 세지 않음 |

**align 의 메모(흡수 자리와 원인)** — `cmp` 와 `status -v`(align 줄은 자르지 않고 전부 보여 줌)에 나온다:
`alignment only (start %8: original 4, rebuilt 0) - taken up here: padding in front of the 8-byte aligned literal pool at +0x1c: 4 B in the original, 0 B in the rebuild; start shifted +12 B, size 44->40, shift behind this function +8 B (it ends when the size differences in front add up to a multiple of 8) - cause: size difference of preceding functions (+12 B in total, 2 preceding functions differ in size: find_slot -8, pick_entry +4; only in the rebuild: slot_free +16; nearest pick_entry 48->52)`.
*taken up here* 는 패딩이 다른 자리(뒤따르는 것이 리터럴 풀·점프 표·코드·함수 끝 중 무엇인지, 원본 기준 오프셋, 두 빌드에서의 정렬)다. 8바이트 상수 풀은 8에 정렬되므로
함수 시작이 4 B 밀리면 풀 앞 패딩이 4 B 줄거나 늘고, 함수 크기가 그만큼 바뀌며(`size 44->40`), 뒤 함수들의 밀림이 그만큼 달라진다(`shift behind this function`) —
곧 **사이에 낀 이 함수가 ±4 B 를 흡수**해서 뒤 함수들이 다시 같은 8의 배수에서 시작한다. *cause* 는 이 함수 시작의 밀림을 이루는 것: 앞 함수 가운데 크기가 다른 것
(마지막 넷은 이름과 차이, 그 자신이 align 이면 `(align: its padding)`), 재빌드에만 있는 함수, 그것으로 설명되지 않는 나머지(`N B besides`: 원본에만 있는 함수·함수 순서·
함수 사이 패딩). align 은 앞 함수가 전부 일치해야 끝나는 것이 아니라 **앞의 크기 차이 합이 정렬의 배수가 되면** 끝난다. `cmp --json` 에는 같은 내용이
`pads[{at, next, align, orig, rebuilt}]`·`shift`·`shift_after` 로 있다.

**차이 줄 수와 분기 대상(`cmp -d`, `status -v` 의 diff 줄)** — `DIFF @+0xc(target) d0 bt4  {the same instructions, 4 branch targets differ: blocks of equal instructions are in another order - not alignment}`.
`d` 는 두 본문을 명령 단위로 맞춘 뒤(`difflib`, 함수 안 분기는 종류·조건만, 리터럴 적재는 내용으로) 다른 명령 수다 — **분기가 어디로 가는지는 세지 않는다.** 그것은 따로 `bt`:
명령으로는 같은 분기·점프 표 칸·레이블 워드가 함수의 다른 자리로 가는 곳의 수. 자리는 위 맞춤의 "열"로 견준다(한쪽에만 있는 구간 바로 뒤 명령은 그 구간의 열까지 대표하므로, 블록
머리에 명령이 하나 더 있어도 그 블록으로 가는 분기는 같은 자리로 본다 → `d1 bt0`). `pool` 은 `d0` 일 때만 세는, 내용이 같은 리터럴을 풀의 다른 칸에서 읽는 적재 수.
**`d0` 은 정렬만 다르다는 뜻이 아니다**: `bt > 0` 이면 명령이 같은 블록들이 다른 순서로 놓였거나(같은 꼴 블록 맞바꿈: `bt_swap`) 분기가 같은 꼴의 다른 블록으로 간다 —
블록 배치를 맞춰야 하는 차이다. 정렬만 다른 것은 등급 `align`(`d0 bt0`)뿐. 탐색(`run`·`probe`·`variants`)이 줄이려는 거리와 `todo` 의 diff 칸은 `d + bt + pool` 이라,
블록을 맞바꿔 `d0` 이 된 변형이 "나아짐"으로 뽑히지 않는다. `cmp -d --json`: `d`·`bt`·`pool`·`bt_swap`·`layout`·`bt_sites[{at, rat, why, to, rto}]`.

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
| B 가능성 높음 | 정수 상수 \|v\|>255(num) · 호출 횟수(cnt) · 호출 인자 상수(arg) · **인자 출처(asrc) · 인자 폭(awid, v11) · 값 없는 반환(rundef) · 반환값 출처(rsrc)** · 전역+오프셋(goff) · 이름 없는 읽기 전용 데이터(rb) · 호출 뒤 반드시 따르는 호출(follow) · 뒤집힌 호출 조건(flip) |
| C 참고 | 호출을 결정하는 비교(path: 상수 있음 / pathv: 상수 없음) · 작은 상수(small) · **정수로도 가진 실수 상수(fint)** · 필드 오프셋(off) · 반환 직전 r0 상수(ret) · 상수 저장(store) · 전역 저장 순서(ord) · 펼친 본문에만 있는 것(inl) · 문자열 중간 주소(smid) |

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
  블록(착륙 패드)이 넘기는 주소는 본문의 스택 포인터로 읽는다. 주소를 **모르는 위치**로 넘기는 함수(`p = 조건 ? 버퍼1 : 버퍼2` 처럼 두 지역
  변수 중 하나를 담은 레지스터)는 어느 칸도 호출을 지나 믿지 않는다 — 그런 칸에서 읽는 값의 출처는 v10 부터 저장을 거슬러 찾는다(아래
  "스택 칸 경로별 출처"). 스택 주소를 담은 다른 레지스터로 하는 `ldm`·`stm`(`add r4, sp, #60 ; ldm r4, {r4, r5, sl}`)도 sp 기준 꼴과 같이
  칸을 읽고 쓴다(v10), `vstr` 로 쓴 칸은 값을 모르는 칸이 된다.
* 인자 수가 정해진 C 라이브러리·컴파일러 런타임 함수(`strlen` 1, `memset` 3, 정수 나눗셈 도우미 2 … `lint.ARGWORDS`)는 그 수를 넘는 레지스터를 인자로
  세지 않는다 — 다른 길에서 쓰려고 일찍 실어 둔 상수가 `memset(arg3=…)` 으로 보이던 것. 가변 인자·실수 인자 함수는 표에 없다.
* **상수 인자가 보는 워드(v9)**: 표에 없는 함수도 `call argument`·호출 자리 열쇠는 **대상이 받는 워드만** 본다(전에는 r0~r3 전부 —
  `f(int, char)` 호출 앞 분기에서 다른 길을 위해 미리 실은 `movw r2, #주소 절반` 이 `f(arg2=16944)` 와 `integer constant 16944` 로 보였다). 순서:
  ① 고정 원형 표(`ARGWORDS`·`ARGWORDS2`) ② 형식 문자열 함수(`VARFMT`, 첫 명령이 r0~r3 를 push 하는 함수)는 전부 ③ **링크된 원본에 있는 피호출 함수의
  코드** — 쓰기 전에 읽는 r0~r3 의 가장 높은 것 + 1. 단 **결정적일 때만**: 인자 레지스터가 쓰이지 않은 채 "인자를 모르는 호출"(포인터 호출, 표에도 원본에도
  없고 맹글링 이름도 아닌 함수)에 닿는 길이 있으면 그 레지스터가 넘겨지기만 하는 인자일 수 있어 코드로는 정하지 못한다(`_argwords` 의 넷째 값 `most` >
  `words`). 원본에 없는 함수를 부르는 자리는 그 함수의 맹글링 이름이 읽는 워드를 말해 준다 ④ 코드가 열어 둔 곳과 코드가 없는 곳(원본에 없는 함수, 링크본
  없이 `.o` 끼리)은 **C++ 맹글링 이름**의 매개변수(코드와 이름 중 큰 수 — 이름은 클래스 반환값이면 하나 모자라고 static 멤버면 하나 넘치며, 코드는
  넘치게 읽지 않는다) ⑤ 어느 것도 모르면 전처럼 r0~r3 와 그 호출을 위해 쓴 스택 워드 전부. 네 워드 이상이면 스택 워드는 호출 자리에서 본다.
  **맹글링 이름이 코드보다 앞서지 않는 까닭**: 이름만으로는 static 멤버(this 없음)·클래스 반환(숨은 첫 인자)을 알 수 없고, 코드가 결정적이면 "읽지 않는
  워드"는 동작과 무관하다 — 피호출 함수가 읽지 않는 인자 워드는 견주지 않는다. 값 출처(`asrc`)의 인자 수도 ③에서 코드가 열어 둔 곳은 맹글링 이름을 쓴다(이름이 없으면 전처럼 코드가 읽는 워드까지 — 모르는 워드는 보지 않는다).
* 대상은 status 의 빌드 사본의 `.o` 를 쓴다 — 사본이 현재 소스와 다르면 그 대상만 다시 빌드한다.
* **경로 사실** — 호출 집합·상수가 같아도 "어느 길로 가는가"가 다르면 드러나도록, 함수의 블록 그래프에서 두 가지를 뽑는다.
  호출 자리는 대상 이름으로, 그리고 대상 + 레지스터·스택 상수 인자(로그 함수의 `__LINE__` 자리는 뺌)로 이름 붙인다. 한 블록에서 같은 작은
  상수를 12바이트 이상 저장하면(인라인된 memset·집합 초기화) 가짜 호출 `(fill)(값, 바이트)` 로 친다.
  * `follow`(B): "X 를 부른 뒤에는 함수를 나가기 전에 **반드시** E 를 부른다"가 한쪽에서만 성립 — 예: 원본은 `continue` 로 정리 호출을 건너뛰는데
    복원은 항상 부른다. 보고 꼴 `E after X`. 양쪽에 다 있는 호출 이름(같은 인자로 구분되는 자리)끼리만 본다.
  * `path`/`pathv`(C): 그 호출이 일어날지를 가르는 비교 `(호출, 관계, 상수)` — `> K` 는 `>= K+1` 로, `subs`/`cbz`/`tst` 는 같은 비교로 읽는다.
    앞선 조건 때문에 뜻이 같은 비교(`u>= 2` 와 `== 2`)도 다르게 나오므로 참고용이다.
  * **같은 비트 시험의 다른 꼴(v10)**: 컴파일러는 같은 시험을 `tst` 로도, 플래그를 세우는 상수 자리 이동으로도 낸다(Thumb-2 는 낮은 임시
    레지스터가 비면 16비트 `lsls`, 아니면 `tst.w`; ARM 은 `tst`·자리 이동 붙은 `movs`). 자리 이동은 **플래그로 옮겨지는 비트의 시험**으로 읽어
    `tst`·`cmp` 와 같은 관계가 된다:

    | 코드 | 읽는 법 |
    |---|---|
    | `lsls rY, rX, #31-k` + mi / pl | 비트 k 가 섬 / 꺼짐 = `tst rX, #1<<k` + ne / eq (`lsls r3, r0, #22 ; bmi` = `tst r0, #512 ; bne` → `&!=0 512`) |
    | `lsls rY, rX, #32-n` + eq / ne | 아래 n 비트 = `tst rX, #(1<<n)-1` |
    | `lsls #n` + cs / cc · `lsrs #k+1` + cs / cc | 마지막으로 밀려난 비트(캐리): 비트 32-n · 비트 k |
    | `lsrs`·`asrs rY, rX, #n` + ne / eq | `rX u>= 2^n` / `u< 2^n` — `cmp rX, #2^n-1 ; bhi`, `tst rX, #-2^n`(위쪽 비트 전부인 마스크)과 같다 |
    | `tst rX, #0x80000000`, 캐리가 비트 31 인 꼴, `asrs` + mi / pl | `rX < 0` / `>= 0` |
    | `and`·`bic`·`ubfx`·`lsr`(상수)로 만든 값을 `cmp rZ, #0`·`cbz`/`cbnz` (rZ 는 복사본이어도 됨) | 원래 레지스터의 그 비트들의 시험(`ubfx r3, r0, #0, #12 ; cbnz r3` = `tst r0, #0xfff`) |

    GCC 4.9·5 가 실제로 내는 것은 mi/pl·eq/ne 꼴이고(캐리 꼴은 손으로 쓴 코드용), 그 밖의 조건은 전처럼 명령 이름으로 남는다(`lsls hi`).
    시험의 마스크·경계값은 **다른 쪽이 그 상수를 쓸 때만** 이 함수의 정수 상수로 센다(`tst #512` 쪽에만 `integer constant 512` 가 나오지
    않는다). 같게 읽지 않는 것: `bics`(`bics ne` 로 남음), 좁힌 복사(`uxtb r3, r0 ; cmp r3, #0` — 그 형의 변수 값), 왼쪽으로 민 값의 0 비교
    (`lsl r5, r3, #3 ; cmp r5, #0` — 크기로 환산한 개수), 그런 명령 둘을 거친 값.
  * **64비트(두 워드) 비교**도 한 비교로 읽는다 — `cmp aH, bH ; cmpeq aL, bL`(Thumb-2 는 사이에 `it eq`) + 부호 없는 조건(eq ne hs lo hi ls),
    `cmp aL, bL ; sbcs t, aH, bH` + ge/lt(부호 있음)·hs/lo. 상수는 두 워드를 합친 값이고(피연산자를 바꾼 `999 >= x` 꼴은 두 워드가 모두
    레지스터에 있다), 32비트와 같은 정규화를 64비트 폭으로 한다: `999 >= x` = `x <= 999` = `x u< 1000`. 보고 꼴 `E when (64-bit) u< 1000`.
    폭이 다른 비교는 다른 비교다(`u< 1000` 과 `(64-bit) u< 1000`). 그 쌍이 실제로 세우지 않는 플래그의 조건(cmp+cmpeq 뒤의 ge/lt 등)은 사실로 삼지 않는다.
  * `flip`(B): 같은 호출을 가르는 **같은 비교·같은 상수인데 방향만 반대**(원본 `x u< 1000` 일 때 호출, 복원 `x u>= 1000` 일 때 호출)이고 상수가
    작은 수(\|K\| ≤ 255)가 아닐 때. 블록 배치를 바꿔 조건이 반대로 인코딩된 것(`bhs` 로 건너뜀 ↔ `blo` 로 들어감)은 같은 사실이라 여기 오지 않는다 —
    남는 것은 동작이 뒤집힌 경우다(예: 타임아웃 검사 `경과 < 한계` ↔ `경과 >= 한계`). 보고 꼴 `call condition reversed original only: … | rebuilt only: …`.
    A·B 항목이므로 반영 경로의 의미 검사(`moves away from the original`)와 audit 에도 잡힌다. 작은 상수(`== 0` ↔ `!= 0`)는 무엇을 0 과 견주는지
    알 수 없어 C(`path`)로 남는다.
  * 돌아오지 않는 호출(`abort`·`__stack_chk_fail`… + 코드 끝에 놓인 `bl`)과 트랩(`udf`, v8)에서 블록을 끊고, 끝없는 루프는 진입 블록을 출구로 본다.
    `.part` 조각 구성이 다르거나 인라인 본문을 펼친 함수는 경로 사실을 비교하지 않는다.
* 스택 인자는 sp 에서 위로 **이어서** 쓰인 칸만, 그리고 함수가 다시 읽지 않는 칸만 센다(인자 옆에 스필된 상수를 인자로 보지 않는다).
* **값 출처**(v7; 간선 규칙 — 같지 않은 쪽·조건부 묶음·트랩 — 은 v8) — 위의 사실은 "어떤 상수·이름이 쓰이는가"만 본다. 상수 대신 변수를 넘기거나, 호출 결과 대신 버퍼 시작을 돌려주거나, 값을 정하지
  않고 돌아가는 차이는 집합이 같아 안 보인다. 그래서 호출마다 인자 워드(r0~r3, 이어지는 스택 워드), 반환마다 반환 레지스터의 값을
  **복사·스필·합류를 거슬러** 따라가 출처를 구하고 원본과 재빌드에서 견준다. 출처 종류: 상수·문자열·전역 주소 / 호출 결과(`f()`; r1 은
  `high word`) / 진입 인자(`argument r1`, 포인터 + 오프셋이면 `+24`) / 메모리 적재(전역 `[이름+4]`, 멤버 `[+0x10]`, 스택 `[stack]`, 따라가지
  못한 포인터 `[?]`) / 계산값(`computed`) / 지역 변수 주소(`&local`) / 아무도 쓰지 않음(`not set`).
  * **경로에서 정해진 값**: 분기가 그 값을 상수와 견줬으면 같은 쪽 간선에서는 그 상수다 — `bl strcasecmp ; subs r3, r0, #0 ; bne …` 를 지난 r3 는
    `0`(`cbz`·`movs`·`tst r, r`·조건부 실행 `popeq` 도 같다). `cmn r5, #1 ; beq` 는 `-1`, `adds r3, r0, #1 ; beq` 도 `-1` 이다. 주소와의
    비교(`cmp r4, r6`, r6 = `&객체`)는 그 주소를 알려 준다 — 링크된 파일에서는 수, .o 에서는 재배치된 심볼이지만 같은 것으로 읽는다.
    그 값에 상수를 섞는 연산(`eor r0, r0, #1`, `rsb`, 시프트)도 접는다.
    그래서 "그 경로에서 0 인 레지스터를 넘긴 원본"과 "상수 0 을 넘긴 복원"은 같고, 변수를 넘긴 복원만 나온다.
  * **같지 않은 쪽 간선**(v8): 같은 분기의 반대쪽에서는 그 값이 **그 상수가 아니다**. 블록 진입마다 "이 값은 K 가 아님"을 모든 진입 경로의
    교집합으로 흘려 두고, 출처를 거슬러 가다 그 값이 K 가 되는 길(합류에 상수 K 로 들어온 간선, 앞선 분기로 K 로 정해진 간선)은 따라가지
    않는다. 예: `p = 조건 ? f() : 0; … if (p) use(p);` — 검사가 남은 꼴(`subs r0, r5, #0 ; beq`)과 컴파일러가 0 경로를 사용 지점 뒤로 바로
    보낸 꼴(jump threading)이 둘 다 `use` 인자 = `f()` 로 읽힌다(전에는 앞의 꼴만 `0` 이 더 나왔다). 좁힌 복사(`uxtb` 등)를 지나면 이 제외를
    잇지 않는다(다른 수가 되므로). 제외하고 나면 출처가 하나도 남지 않는 경우(도달 불가 코드)는 제외 없이 읽는다.
  * **조건부 묶음과 분기 간선**(v8): 조건부 실행 묶음(ARM 조건부 명령, Thumb-2 IT 블록)의 결과는 "실행된 팔 | 건너뛴 팔"의 합류지만, 같은
    플래그의 조건이 알려진 곳에서는 한쪽 팔이다 — ① 같은 조건으로 이어지는 다음 묶음(v7) ② **그 플래그를 보는 조건 분기의 각 간선**:
    `cmp r0, #0 ; movlt r4, r5 ; ldr r2, [sp, #4] ; ldrlt r5, [r6, #44] ; blt L` 처럼 무조건 명령이 묶음을 끊어도 L 에서 r4 = r5 다(건너뛴 팔의
    옛 값·호출이 남긴 찌꺼기는 출처가 아니다). 분기 뒤 단일 진입으로 이어지는 블록들에서도, 조건부 호출·반환 명령 자체의 조건에서도 같다.
    근거: 묶음과 분기가 같은 플래그 설정 명령을 보고(사이에 플래그를 바꾸는 명령·호출이 없음) 그 명령에서 분기까지 길이 하나뿐일 때만 적용한다.
  * **트랩에서 끝나는 경로**(v8): `udf`(GCC 의 `__builtin_trap`, 미정의 동작으로 증명된 경로 끝의 `movs r3, #0 ; ldrb r3, [r3] ; udf #255`)는
    돌아오지 않는 호출처럼 경로의 끝이다. 배치상 그 뒤에 놓인 블록은 다른 분기로만 들어오므로 트랩 경로의 값은 그 블록의 출처가 아니고,
    경로 사실에서는 함수의 출구다(전에는 트랩에서 다음 블록으로 흐르는 가짜 경로가 생겨 `cmp r8, #1 ; itt ne ; … ; beq` 로만 들어오는
    블록의 r8 이 `1` 외에 트랩 경로의 값으로도 읽혔다).
  * **`free(0)`**: `free`·`operator delete`·`operator delete[]` 에 널을 넘기는 것은 아무 일도 하지 않는다 — 한쪽만 0 을 넘기는 차이(다른 쪽은
    포인터를 검사하거나 컴파일러가 그 경로의 호출을 건너뜀)는 인자 출처 항목이 아니다(`lint.NULLFREE`).
  * **어느 지역 변수인가(v10)**: 양쪽이 같은 인자 워드에 지역 변수의 주소를 넘겨도 같은 변수인지는 `&local` 만으로 알 수 없다(스택 위치는
    두 빌드의 프레임이 달라 견줄 수 없다). 지역 변수를 **역할**로 알아본다 — 양쪽에 다 있는 호출 자리(대상 + 상수 인자, 또는 대상 전체)에서
    "이 변수의 주소만 넘기는 인자 워드". 역할 하나는 그 역할을 가진 원본의 변수와 재빌드의 변수를 짝짓는다. 한 역할이 짝지은 두 변수가
    **각각 다른 변수와 더 많은 역할을 같이하면** 그 워드에 다른 변수를 넘긴 것이다(B, `argument source`): 보고 꼴
    `log(arg0='msg : %s') arg1=&local (arg0 of sprintf(arg1='%s/%s'))` ↔ `… arg1=&local (arg0 of sprintf(arg1='%s &'))` — 원본은 첫 sprintf 의
    대상 버퍼를, 재빌드는 둘째 sprintf 의 대상 버퍼를 넘긴다(괄호 안은 그 변수의 다른 역할 하나). 못 잡는 것: 다른 역할이 없는 변수
    (한 번만 쓰는 버퍼), 역할 하나 대 하나(어느 쪽이 다른지 모름), 위치를 모르는 주소(실행 중에 고른 원소), 한쪽에서만 스택 칸을 같이
    쓰는 서로 다른 범위의 변수 둘(그쪽에서는 한 변수로 읽힌다 — 거짓 항목을 내지 않으려고 "양쪽 모두 더 많은 역할" 조건을 둔다).
  * **스택 칸 경로별 출처(v10)**: 함수 자신의 칸(스필 칸, 주소를 넘기지 않는 지역 변수 — 주소를 넘기는 가장 낮은 *알려진* 자리보다 아래)에서
    읽는 값이 상태에 없으면(두 길이 합류하는데 한쪽이 그 칸을 쓰지 않았거나, 위의 "어느 칸도 믿지 않는" 함수의 호출 뒤) 그 읽기에 **닿는
    저장들**로 블록 그래프를 거슬러 따라간다. 전에는 `[stack]`(모름)으로 읽어 상대 쪽이 더 가진 출처를 가렸다. 대부분의 경로에서 한 포인터를
    담고 한 경로에서만 다른 값으로 다시 쓰이는 칸(컴파일러가 스필 칸을 두 번 씀)은 읽는 자리마다 그 길에서 저장된 값이 된다. 저장 뒤의
    분기가 그 값에 대해 말한 것은 읽는 자리에서도 성립한다(`str r0, [sp, #4] ; cmp r0, #0 ; bne` … 같은 쪽에서 `ldr r0, [sp, #4]` 는 `0` —
    값을 새로 만들 때마다 같은 블록에서 다시 저장하는 경우에 한해). 진입부터 저장 없이 닿는 길, 바이트·`vstr`·push 로 쓴 칸은 `[stack]` 그대로다.
  * **computed 의 바탕(v10)**: 계산값은 무엇으로 계산했는지(진입 인자 rN / 지역 변수 주소 / 그 밖의 알려진 값 — 적재값·호출 결과·전역)를
    들고 다닌다(여섯 단계까지; 루프를 도는 값·모르는 출처가 섞이면 "모름"). `computed` ↔ `argument + n`·`&local` 을 같은 주소로 보는 규칙은
    **계산이 그 인자·지역 변수에서 시작했거나 바탕을 모를 때만** 적용한다 — 객체 안 배열의 원소(`&this->row[i]`)는 그대로 항목이 아니고,
    적재한 포인터 + 색인(`this->table[i]`)을 `this + n` 자리에 넘기는 것은 `arg1=computed` 로 나온다. 계산값끼리는 바탕으로 견주지 않는다.
  * **호출 자리 짝짓기**는 경로 사실과 같다: 대상 + 상수 인자(형식 문자열 등)가 양쪽에 다 있는 자리끼리, 그리고 대상 전체(모든 자리의 출처를
    합친 집합 — 꼬리가 합쳐지거나 복제돼도 같다)로. 보고 꼴 `f(arg0='fmt %d') arg1=0`(자리 지정) / `f arg1=0`(대상 전체).
  * **인자 수**는 ① 고정 원형 표(`lint.ARGWORDS`·`ARGWORDS2`) ② 형식 문자열(`lint.VARFMT` 의 printf 계열; 64비트·double 은 짝수 워드에서 두 워드)
    ③ 링크된 원본에 있는 피호출 함수의 코드(쓰기 전에 읽는 인자 레지스터, 프레임 위에서 읽는 스택 워드; 첫 명령이 r0~r3 만 push 하면 가변 인자
    함수이고 마지막 이름 있는 인자 = 형식 문자열) ④ C++ 맹글링 이름 순으로 정한다. 어느 것도 모르는 호출(대부분의 포인터 호출)은
    보지 않는다 — 인자가 아닌 레지스터의 찌꺼기를 견주지 않으려는 것이다. r0~r3 가운데 변환 지시가 있는 형식 문자열이 보이면 그 뒤만 센다.
  * **반환 레지스터**: 명령 모드(ARM/Thumb)는 함수마다, 부동소수 ABI 는 객체의 빌드 속성(`Tag_ABI_VFP_args`; 옛 링커의 실행 파일은 `e_flags` 에
    표시가 없다)에서 읽는다. "호출자를 위해 쓴 값" = 그 레지스터를 쓰고 반환까지 아무도 읽지 않는 명령(컴파일된 코드에 죽은 쓰기는 없다;
    다른 경로의 호출 인자로 먼저 실어 둔 값, 플래그 때문에 쓴 값은 임시값). 이런 쓰기가 d0 에 있으면 d0 만(hard-float 실수 반환 — r0 는
    찌꺼기), 아니면 r0, r1 에도 있으면 r1 까지(soft-float double·64비트) 견준다. 양쪽 어디에도 없으면 값을 돌려주지 않는 함수라 건너뛴다.
  * `rundef`(값 없는 반환): 반환 레지스터가 **호출이 남긴 그대로**이고 그 호출이 값을 남기지 않는 것으로 알려진 경우(`free` 등 표의 void
    함수; d0 는 실수를 돌려주지 않는 함수 — 원본에서 그 함수가 d0 를 호출자용으로 쓰지 않으면), 또는 임시값이 남은 채 돌아가는
    경우(`r0 left over (…)`). 원본만이면 원본 소스는 그 경로에서 `return;`/끝 낙하다. 값을 남기는지 모르는 호출이면 `rsrc` 의 `r0=f()` 로 나온다.
  * **잡음 억제**: 레지스터·스택 칸이 달라도 출처는 같다. Thumb-2 IT 블록·ARM 조건부 실행이 같은 플래그로 이어질 때는 맞는 쪽 팔만 따라간다.
    한쪽에 모르는 출처(`[stack]` — 주소를 넘긴 지역 변수 등 따라가지 못한 스택 내용, 미도달 블록)나 `not set`(초기화 안 된 변수의 경로)이
    있으면 상대 쪽의 "더 있는 출처"는 보고하지 않는다. `computed` 와 `argument + n`·`&local`(배열 원소 주소를 푸는 방식 차 — v10: 그 인자·지역 변수에서 시작한 계산이거나 바탕을 모를 때), 양쪽 다
    `computed` 가 있을 때의 상수(루프 카운터의 단계), 멤버 적재와 `[?]` 는 서로 같은 것으로 본다. 위치 독립 코드(공유 라이브러리)에서는
    "어느 전역에서 적재했는가"를 견주지 않는다(GOT 기준을 잃는 경로가 있다). fcmp 가 match/align 으로 본 함수에는 이 항목들이 나오지 않는다.
  * 살펴보기: `recoder lint <대상> <함수> -d` 는 양쪽의 사실 집합을 찍는다 — `asrc`(호출 자리마다 본 인자 워드와 출처), `aloc`(v10: `&local` 인 워드마다 어느 지역 변수인지 — 그 빌드의 스택 위치 `entry sp-N`), `rsrc`(반환 레지스터의
    출처와, 반환 직전에 그 레지스터를 마지막으로 쓴 명령의 종류: set = 호출자용 쓰기, temp = 임시값, ('call', f) = 호출이 남긴 값, entry = 진입값).
  * **간선 규칙의 한계**: 값을 알려 주는 것은 추적 중인 값 하나를 상수·주소와 견준 같음/다름 분기(`eq`/`ne`, `cbz`/`cbnz`)뿐이다 — 범위
    비교(`<`, `>`)는 알려 주지 않는다. 이름 없이 상수 집합으로 합류한 레지스터(`0` 또는 `5`)는 검사로 좁혀지지 않는다. 이미 검사한 값을 다시
    검사하는 둘째 분기는 "같지 않음"만으로는 판정하지 않는다(두 간선 모두 경로로 남는다; 값이 상수로 정해진 경우에만 안 가는 간선을 뺀다).
  * **한계**: 출처의 *종류*를 본다 — 계산값끼리는 구분하지 않는다(`a+b` ↔ `a-b`), 조회표·switch 의 상수 집합과 시프트 계산(`1 << n`)처럼 값이
    같은 다른 꼴은 B 로 나온다(코드 꼴 단서). VFP 레지스터로 넘기는 실수 인자, 인자 수를 모르는 호출, 도달 불가 경로 판정은 하지 않는다.
    `.part` 조각 구성이 다르거나 인라인 본문을 펼친 함수는 견주지 않는다(경로 사실과 같다).
* `fint`(C) — 한쪽에만 있는 실수 상수의 워드를 상대 쪽이 정수 상수로 갖고 있으면(0.0 은 항상: `vldr`+`vstr` 로 0 을 저장하는 원본과 정수
  `strd` 로 저장하는 복원) 값은 같고 꼴만 다르므로 A(float constant)가 아니라 C 다. 반환값이 실제로 다르면 `rsrc` 가 따로 알려 준다.
* 한계: 값 추적은 근사다 — B·C 는 최적화 차이로도 달라진다. 값이 레지스터를 거치지 않는 차이(산술식 구조, 자료형 폭)는 못 본다.
  경로 사실은 호출과 큰 상수 저장만 본다 — 호출이 없는 길의 차이(지역 변수 한 개 저장)는 못 보고, 컴파일러가 가지를 합치거나 나누는
  방식(점프 스레딩, 루프 조건 복사)이 다르면 달라질 수 있다.

## 6. audit · prov · status
* **audit** — 반영 직전에 남긴 백업(`<backups>/<대상>_<시각>`)을 시간순으로 잇고 마지막에 현재 소스를 붙여, 구간마다 바뀐 CU 를 컴파일해
  함수별 (등급, lint A·B 항목)을 구한다. 반영 뒤에도 일치하지 않는 함수의 항목이 늘어난 구간 = 의미가 원본에서 멀어진 반영. 고치지 않고 목록만 낸다.
* **prov** — 함수별 출처 표시: `confirmed`(바이트 일치 + 추정 기록 없음) / `bytes-only`(바이트는 같지만 형태 일부가 추정) /
  `unverified`(미일치). 키워드·문서는 `[provenance]` 설정. 추정 기록으로 읽는 글은 정해져 있다 — 함수 자체에 적혔거나 그 함수에 한 일의 기록만:
  함수 안의 자리표시 선언(placeholder), 함수 안 주석의 키워드(comment), 그 함수의 apply·apply-patch 기록(search·manual·dead-guard),
  문서에서는 **그 대상·그 함수의 태그 `[<tag>:<대상>:<함수>]` 가 붙은 키워드 줄**(doc)뿐이다. 문서 산문이나 build.sh 머리 주석에서 함수 이름이
  키워드 가까이(90자) 있는 것은 `mention` 으로 적어 두기만 하고 분류를 바꾸지 않는다(반영하지 않은 시험·원인 추측·다른 함수 이야기가 섞인 글이라서) —
  `prov <대상> -v` 가 따로 센다. 따라서 표시는 소스·빌드 결과·반영 기록·태그 줄이 바뀔 때만 바뀐다. 세는 단위는 소스의 함수다: 컴파일러가 나눈
  클론(`f.part.0`, `f.constprop.3` …)은 원래 함수와 한 건으로 센다(그중 하나라도 미일치면 unverified) — 심볼 단위인 status 의 match 수보다 작을 수 있다.
* **status** — `[unit.*]` 보고 단위를 사본에서 빌드해 SHA 와 CU별 등급 수를 기록하고, 이전 기록보다 나빠지면 경고(종료 코드 2):
  빌드 실패, SHA 일치→불일치, match 감소, diff·missing 증가, `done` 단위의 SHA 불일치, **디버그 스코프 항목 증가**.
  `calls F/N`·`blk/d/x` 칸은 원본에 함수의 디버그 정보가 있는 단위에서 `.debug_info` 의 함수별 스코프 트리를 견준 수다(`scopes.py`): 인라인 호출 자리(피호출 함수·호출 줄
  `DW_AT_call_line`·순서·겹침)가 다른 함수 수/자리 수, 렉시컬 블록·선언 줄·범위가 다른 함수 수. 줄 표 비교(`line`·`rows`)가 보지 못하는 차이이고, 기록의 `total.scopes` 에 남는다.
  `status -v` 는 그 함수들을 세부 첫 세 줄과 함께 적고(더는 `recoder cmp <단위> <함수> --calls`), `cmp` 는 등급 뒤에 `<calls N (line) blocks N …>` 을 붙인다.
  **바이트가 같은 함수**의 호출 자리는 코드가 시작하는 오프셋으로도 짝짓는다: `call line <callee> +0x<오프셋>  original L | rebuilt L` 이 "바로 그 호출의 원본 줄"이다
  (순서로 짝지으면 순서도 다른 함수에서 엉뚱한 줄끼리 짝이 된다) — 그런 함수는 집계 `calls N` 도 이 짝의 수다(줄이 다른 자리 + 옮겨진 자리 + 짝 없는 자리; 코드가 다른 함수는 순서 짝).
  `cmp --sites` 는 세부를 자르지 않고 양쪽 호출 자리 전체를 표로 낸다(명령 안내 "디버그 스코프 읽는 법"). switch 의 case 몸통이 원본 소스와 다른 순서로 쓰였는지는 call_line 으로는
  알 수 없다(배치와 함께 뒤집힌다) — `cmp <단위> <함수> --cases` 가 점프 표로 읽는다(명령 안내 "점프 표 읽는 법").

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
1. 함수의 조건 분기(`if`/`while`/`for` 조건 — 여러 줄에 걸친 것 포함, 주석·문자열·`#if 0` 구간 제외 — 와 최상위 `&&`·`||` 피연산자)를 찾는다.
   **probe 의 표시는 식이다**(`__builtin_expect`): 임시 변수를 넣고 `&&`·`||` 묶음을 바꾸므로 표시 자체가 코드를 바꿀 수 있다. 분기마다 "표시를 둔 채 기준선(판정·diff 수)이 어느 설정에선가
   돌아오는가"를 보아(`branches[].reference`), 돌아오지 않는 분기는 줄 끝 `! marker: the baseline comes back at no setting` 과 `! marker: …` 요약 줄(`marker_changes[]`)로 알린다 — 그 줄의 수치는
   "표시 + 확률"이다. 최선 분기는 끝에서 `recoder isolate` 의 **문장 표시**(임시 변수 없음 — commands.md "isolate 쓰는 법" 5)로 함수 하나만 다시 재어 한 줄로 붙인다(`best.statement`; 컴파일러 본체
   사본이 있어야 한다 — `caps.expect_patch`; `--no-verify` 로 끔). 둘이 갈리면 문장 표시 쪽이 표시 효과 없는 값이다.
2. 분기 하나에 `__builtin_expect(!!(조건), 0|1)` 를 넣고 `--param builtin-expect-probability=N`(기본 50,55,65,75,85,90,95,99)을 훑어 그 CU 만 컴파일,
   대상 함수의 판정·diff 줄 수를 기준선과 비교. 좋아진 분기 상위 2개는 최선 확률 둘레를 1~2 % 간격으로 다시 훑는다.
   **격자는 적중률 N(50~100)의 목록**이다: 방향 1 표기는 참 N %, 방향 0 표기는 참 100−N % 이므로 N 하나가 참 확률 둘을 뜻하고, **50 은 하나**다(두 방향이
   같은 컴파일 — 분기마다 한 번만 돈다: 분기당 2×8−1 = 15 설정, 전에는 2×7 = 14). 50 이 없던 격자는 참 45 %·55 % 만 보아 그 사이에만 있는 창(46~54 %)을
   놓쳤다. 최선이 50 에 닿으면 촘촘한 훑기는 50 의 **양쪽**(참 46~49 %, 51~54 %)으로 간다. `--probs`·`[probe] probs` 에 적은 50 아래 값은 반대 방향의
   적중률 100−p 로 읽는다(`5,15,30,50,70,85,95` → `50,70,85,95` — 같은 참 확률을 두 번 컴파일하지 않는다; 출력 둘째 줄이 접은 격자를 보인다).
   `[probe] probs` 를 적어 둔 프로젝트에 50 이 없고 일치가 안 나오면 `note: the sweep of [probe] probs has no 50 …` 한 줄이 나온다.
3. 일치가 안 나오면 **분기 둘을 함께** 건다. 한 번의 컴파일에는 적중률 N 이 하나뿐이라(`--param` 도, 진단용 사본도) 표기를 단 분기는 저마다
   참일 확률이 N % 이거나 100−N % 다 — **방향은 분기마다 따로, N 은 훑는 값 전부**를 시험한다(한 분기 60 %·다른 분기 40 % = `1` + `0`, N=60).
   쌍마다 방향 4가지 × N 개수만큼(N = 50 은 둘 다 참 50 % 인 설정 하나) 설정이 있으므로 분기 하나씩의 결과로 순서를 매긴다(`probe.pair_plan`): ⓪ 한 분기로 가장 좋아진 설정 3개에
   다른 분기를 겹친 것 ① 두 분기 모두 혼자서 함수를 움직이고(어느 확률에서든) 그 설정이 혼자서는 기준선보다 나쁘지 않은 것 ② 한쪽·양쪽이 혼자서는
   나빠지는 것 ③ 혼자서는 어느 확률에서도 아무것도 바꾸지 않는 분기가 낀 것 — 같은 등급 안에서는 두 설정의 diff 합이 작은 것, 소스 줄이 가까운 것 먼저.
   컴파일 수는 분기 하나씩 훑은 횟수까지(최소 64, 최대 `[probe] max_combo` = 240; `--combos N` 으로 지정, 0 이면 건너뜀)이고 일치가 나오면 멈춘다.
   **컴파일 수와 시간**: 분기 하나씩 훑기는 분기 수 × 15 설정(기본 격자), 두 분기 단계가 그만큼 더 — 분기 20개 함수면 600 컴파일 남짓이고, 큰 CU 에서는 `-j 4` 로 15분을 넘는다.
   30초마다 표준 오류에 진행 줄이 나온다(`... single-branch sweep (20 branches x 2 directions x 8 settings): 96 of 300 compiles (12 from the cache), 140 s so far, about 300 s left`).
   **`--quick`** 은 먼저 가려낸다: 분기마다 두 방향을 가장 센 설정(격자의 최대 적중률, 컴파일러 자체 설정이 있으면 그것도)으로만 컴파일해(분기당 2~4회) 함수가 그대로인 분기(`inert`)는
   훑기와 두 분기 단계에서 뺀다(`quick: 5 of 20 branches move the function … inert: #0 #2 …`; 결과의 `inert[]`). 양 끝에서는 안 움직이고 중간 확률에서만 움직이는 분기는 놓치므로
   기본은 전체 훑기다 — 분기가 많은 함수는 `--quick` 으로 먼저 보고, 움직이는 분기가 없거나 결론이 안 나면 `--branch k,…`·`--depth 1` 로 좁혀 전체 훑기를 한다(컴파일은 캐시되어 겹치는 설정은 다시 돌지 않는다).
   **`--bisect`** 는 분기 하나씩 훑기를 격자 전체 대신 **이분**으로 한다(`probe.bisect_sweep`): 방향마다 50 %·가장 센 적중률·가운데를 컴파일하고, 두 끝의 함수가 다른 구간만 가운데를 더 컴파일한다.
   두 끝이 같은 함수인 구간의 안쪽은 컴파일하지 않고 그 결과로 채운다(표에 `65:68~`, JSON 칸의 `assumed`; `sweep{mode: bisect, compiled, grid, rounds}`). `--quick` 이 거를 것이 없는 함수 —
   **대부분의 분기가 양 끝에서 움직이는 함수** — 에서 `--quick --bisect` 로 쓴다: 분기 34개 가운데 26개가 움직이는 함수에서 훑기 컴파일 390 → 292(25 % 감소), 채운 칸 98개 가운데 실제와 다른 것 2개였다
   (같은 구간 안에서 바뀌었다 되돌아오는 좁은 변화 — 이분이 놓치는 것). 가운데를 늘 컴파일하는 까닭: 컴파일러가 "거의 안 일어남"으로 보는 분기를 따로 다뤄, 가장 센 적중률이 50 % 와 같은 함수를
   내고 그 사이만 다른 경우가 실제로 있다. 최선 칸이 `~` 근처면 `--branch k` 로 그 분기만 전체 훑기로 확인한다.
   가장 좋은 조합은 같은 방향으로 나머지 N 과 그 둘레(1 % 간격)를 더 훑어 창을 낸다:
   `two-branch combination: #0 L57 (src 61) … true 51~63% + #1 L58 (src 62) … true 37~49% -> match` / `markers #0=1, #1=0 at hit rate N=51~63 [N:diff …]`.
   출력 `N of M settings compiled` 의 M 이 전체, N 이 실제 컴파일 수다(한도에 걸렸으면 `limit …`). JSON `pairs{tried, of, limit, stop, tier}`,
   `combo{ok, diff, N, window, cells, sets[{k, dir, p, ps, line, file, src_line, at, cond, hints}]}`.
4. `-fdump-tree-profile_estimate-details-lineno` 덤프로 **지금 소스에 컴파일러가 매긴 예측 확률과 근거 휴리스틱**을 분기 줄에 붙이고
   (덤프의 `[파일 : 줄]` 과 분기의 **컴파일러가 세는 줄**을 맞춘다 — 아래 "줄 번호"),
   목표 창에 드는 한 단계 변경(휴리스틱 하나 빼기·더하기·바꾸기 — 이 CU 덤프에서 관측된 값만)을 힌트로 낸다.
   **결합 방식.** 컴파일러는 한 분기의 예측들을 둘 중 하나로 합치고 덤프에 적는다: 전부 함께(DS theory), 또는 가장 센 예측이 혼자 결정하는 종류(loop exit·loop branch·
   loop iterations·noreturn call·`__builtin_expect` …)면 **그것 하나만**(first match — 나머지는 덤프에 `(ignored)`). probe 는 이를 읽어 쓰이지 않은 예측을 구분한다:
   `prediction for the current source (bb 9): true 9%  <- first match: loop exit 9% (not used: call 71%)` — 이 분기의 9 % 는 loop exit 혼자의 값이고 call 71 % 는 계산에
   들지 않는다(표시 없이 `call 71%, early return 39%` 로 나열된 것은 DS 로 함께 합친 것). 힌트도 같은 규칙으로 계산한다(`probe.combine`): 혼자 결정하는 예측이 든 조합은 그 값이고
   (다른 예측을 더해도 그대로), 그것을 빼거나 바꿔야 확률이 움직인다 — `remove loop exit 9% → call 71%`. 어떤 휴리스틱이 혼자 결정하는지는 외운 표가 아니라 그 CU 덤프에서
   first match 로 쓰인 것을 본 것이고(`probe.kinds_of`), 무시된 적만 있는 휴리스틱이 낀 조합·혼자 결정하는 것이 둘인데 우선순위를 덤프에서 못 본 조합은 힌트로 내지 않는다.
   JSON `branches[].pred[]` 는 first match 인 bb 에 `how: "first match"`, `ignored[[이름, %]]` 을 더 싣는다. 휴리스틱이 하나뿐인 분기에서 그것을
   빼면 예측이 없어 **50 %** 다(`remove opcode values positive 27% → no heuristic left (50%)`). opcode 예측을 빼는 힌트에는 방법이 한 줄 붙는다: 비교를
   **비단락 `&`** 로 그 자리에서 이미 참인 순수 비교와 묶는다 — `if ((a == b) & (n >= 0))` 는 0/1 값을 0 과 견주는 분기가 되어 opcode 휴리스틱이 걸리지
   않는다(덧붙인 비교를 컴파일러가 증명해 지울 때만 바이트가 그대로다 — 확인할 것). 최선에 해당하는 확률이 없으면(창이 없음) 힌트 대신 그렇다고 말한다. 조합이 최선이면 그 두 분기
   각각에 창과 힌트를 낸다(`hints for #k of the combination (both branches at once)` — 두 창은 함께 맞아야 하고, 표기의 방향이 50 % 의 어느 쪽인지를 정한다).
5. 자연형 후보를 진단 표기 없이 채점: 가드·반환·비교·switch 계열 패턴 + 중첩 중복 가드 · 죽은 부정 가드(순수식만).
판정: `probability-cause` / `probability-partial` / `not-probability`, 일치하는 자연형이 있으면 `+natural`; 훑은 적중률 전부에서 대조가 흔들려 읽을 칸이 없으면 `control-unstable`(아래 "대조").
**대조(control).** 적중률은 컴파일 한 번에 하나라, 함수가 제 `__builtin_expect` 를 싣고 있으면(매크로, 인라인되는 헤더 코드 — C 라이브러리의 stdio 인라인, C++ 라이브러리의 문자열
클래스) 훑기가 그것까지 움직인다. 그래서 **표기 없는 소스를 훑는 적중률마다 컴파일**해 기준선과 견준다 — `patch` 방식은 늘, `--param` 방식은 전처리한 CU 에 `__builtin_expect` 가
하나라도 있을 때(`probe.foreign_expect`: `-E` 한 번). 대조가 기준선과 다른 적중률은 표기한 분기에 대해 아무것도 말해 주지 않으므로 **읽지 않는다**: `[p:diff …]` 에 괄호로 보이고
(`(65:M)`), 분기별 최선·촘촘한 훑기·두 분기 조합·판정·힌트에서 빠진다. 출력:
`! control: without any marker the function changes with the hit rate (65:38 75:38) - it carries a __builtin_expect of its own …` /
`… Hit rates that count: 50, 55, 85, 90, 95, 99` / `__builtin_expect in what this CU compiles: stdio.h x7, basic_string.h x3 …`(어느 헤더에서 오는지 — 함수가 실제로 인라인한 것은
`--dump` 의 inline 요약으로), 판정 끝에 `read from the hit rates … only: the control is unstable at …`. 남는 칸은 대조가 안 흔들린 적중률과, 기준선이 쓰는 값(`patch` 는 컴파일러 자체 설정
`0`·`100` 칸, `--param` 은 컴파일러 기본값)이다. 흔들리는 칸 안에 창이 있으면 probe 로는 못 본다 — 그 분기는 덤프의 지금 예측과 자연형 시험(`variants`)으로 판단한다.
JSON: `control{N: {ok, diff}}`, `unstable[N]`, `foreign_expect{파일: 수}`, `cells{p: {…, unstable}}`.
**줄 번호.** 줄을 세는 방법은 셋이고 섞으면 안 된다: ① 고치는 파일(`.src`)의 줄 ② 생성 파일의 줄(`@N` 줄 고정을 적용한 것) ③ 컴파일러가 세는 줄(②에 `#line` 을 적용한 것 —
덤프, `__LINE__`, 줄 표의 수이고 원본의 줄 번호와 견주는 수). probe 가 대는 줄은 전부 ③이다: 분기 목록·조합·판정의 `#k L<n>`, 자연형 후보 이름 끝의 `#L<n>`,
`--dump` 의 `bb … line <n>`. ①이 다르면 `(src N)` 을 붙인다(`#4 L133 (src 141) if fd == -1`, `bb 7 line 133 (src 141)`), `#line` 이 다른 파일을 가리키면 `파일:줄`.
JSON 은 `branches[]`·`best`·`combo.sets[]` 에 `line`·`file`(③), `src_line`(①), `at`(표기)를 주고, `gen_file`(생성 파일 이름)과 `lines`(`exact` | `approximate: …`)를 둔다.
**분기 번호 `#k`.** 분기 목록(`isolate --grid` 와 같은 목록)은 코드만 읽는다: `/* */` 주석(여러 줄 포함)·`//` 뒤·문자열·전처리 줄·`#if 0` 구간의 `if (…)` 는 분기가 아니고, 여러 줄에 걸친 조건은
분기다(피연산자도 — 자연형 후보는 한 줄 조건에만 낸다). 이전 판은 주석 속 `if (…)` 를 세고 여러 줄 조건을 빠뜨렸으므로 **그때 기록한 `#k` 는 지금 다른 분기일 수 있다** — 줄(`L<n>`)과 조건 글로 대조한다.
①→② 는 대상의 줄 생성기 그 자체로 구한다(`core.line_map` → `tools/linepad.linemap`: 생성기가 내는 줄마다 어느 `.src` 줄에서 왔는지 들고 있다). "`@N` 뒤 줄은 N, 그 뒤는 하나씩"으로
세면 틀린다 — `fit`·`fit-tail`·`trim` 은 앞 구간이 넘치면 빈 줄을 지우거나 줄을 합쳐 `@N` 을 지키므로 그 뒤 줄이 당겨진다(합친 줄은 같은 번호). 생성기가 거부하는 글(지나간
줄을 가리키는 `@N` 등)은 줄 고정만으로 세고 `lines` 와 출력의 `!` 줄이 어림임을 알린다. crossport 의 `pin` 꼴이 두 판의 줄 번호 차이를 잴 때도 같은 지도를 쓴다.
**진단 표기는 반영할 수 없다** — 반영 경로가 `[diag] markers` 가 새로 든 변경을 거부한다(`--force` 로도 통과 안 됨).
`--param builtin-expect-probability` 가 없는 컴파일러(GCC 4.9 앞 — "invalid parameter" 로 거부한다)는 `__builtin_expect` 의 확률이 컴파일러 본체의 예측 표에
든 적중률 하나(99.96 %)로 고정이다. 이때 probe 는 둘 중 하나로 돈다(출력 첫 줄의 `probabilities …`, JSON `expect`):
* `patch` — 툴체인 `caps.expect_patch` 에 컴파일러 본체(`cc1`·`cc1plus`, 호스트 경로)를 적어 두면, 작업 폴더 사본에 **적중률 숫자 하나만 N % 로 바꾼 진단용 사본**을
  만들어 `-B` 로 앞세워 같은 훑기를 한다(`tools/expectpatch` — 예측 표를 내용으로 찾는다: "__builtin_expect" 이름의 주소 뒤에 적중률·플래그가 오고 표가 "combined" 로
  시작; 나머지 바이트는 그대로라 다른 코드 생성은 같다). 컴파일러 자체 설정도 함께 시험해 `0`·`100` 칸으로 보인다(GCC 4.6 은 0.04 %·99.96 % — 본체에서 읽은 값을 출력에 적는다; 1 %·99 % 와 결과가 다를 수 있다).
  표기 없는 소스를 각 N 으로 컴파일한 대조(`control`)가 기준선과 다르면 `! control: …` 줄이 나오고 그 적중률의 칸은 읽지 않는다(위 "대조") — 그 함수에 이미
  `__builtin_expect`(매크로·인라인된 헤더 코드)가 있어 훑기가 그것까지 움직인다는 뜻이다. 툴체인 폴더는 읽기만 하고, 이 사본으로 만든 것은 결과물이 아니다.
* `fixed` — `caps.expect_patch` 가 없거나 표를 못 찾으면 컴파일러 자체 설정 둘(`1`·`99` 칸)만 시험하고, 그 까닭과 설정 방법을 `!` 줄로 낸다. 확률 창이 없으므로
  조합 힌트는 내지 않는다(`prediction-combination hints: not available`). 이때는 `--dump` 의 예측 확률과 자연형 후보로 판단한다.
한계: 확률 N 은 컴파일 한 번에 하나(그 CU 의 모든 `__builtin_expect` 가 같이 움직인다) — 두 분기 조합에서 각 분기는 N % 또는 100−N % 이므로
50 % 에서 떨어진 정도가 서로 다른 조합(60 % 와 85 %, **한 분기 50 % + 다른 분기 90 %**)은 표기로 만들 수 없다 — 50 % 가 필요한 분기를 먼저 자연형
(`& (늘 참 비교)` 등)으로 맞춘 사본에서 다른 분기를 훑는다. CU 일치 수는 다른 함수의 `__builtin_expect` 때문에 적중률에 따라 달라질 수 있다(같은 diff 의 순위에만 쓴다). 조합은 분기 둘까지, 한도 안에서 순서대로만 본다. 여러 줄 조건·삼항·switch 는 대상 아님.

## 10. crossport — 판 사이 이식
한 대상에서 일치로 반영된 변경을 같은 묶음(`[families]`)의 다른 대상의 같은 이름 함수에 시험한다(예: `libnet_v1` → `libnet_v2`, 컴파일러 판이 달라도 됨).
변경을 줄 묶음으로 나눠 대상 함수에서 **앞뒤 줄까지 같은 자리가 하나뿐일 때만** 넣는다. 채점은 `run` 과 같고, 개선만 보고하며 반영하지 않는다 —
`--apply` 는 better 만 apply-patch 경로로 반영한다. 한계: 글 수준 이식이다 — 의미는 아래 의미 검사와 반영 경로의 lint 가 본다.
원천 함수는 기본으로 지금 일치하는 것만 쓴다. `--any-state` 는 아직 일치하지 않는 원천 함수의 변경도 쓴다(원본이 뒷받침하는 동작 교정을 다른 판에 옮길 때).
* **시험하지 않은 쌍과 그 사유**: 대상의 불일치 함수와 원천 판의 쌍 가운데 후보가 만들어지지 않은 것은 모두 결과의 `skipped[]` 에 사유와 함께 들어가고(`skip{사유: 수}`),
  글 출력은 다시 볼 만한 것을 이름으로 낸다 — 예전에는 조용히 빠져서 `--any-state` 를 돌려 봐야만 알 수 있었다.
  ```
    not tried (source-differs): 26 (function, source) pair(s) - the function does not match here and the same-named function of the source variant does not match there either; 26 of them have something to carry:
        libnet_v1        net_send                       ← libnet_v2        1 backup change(s), text differs
        `--any-state` tries them (add --func <name> to try one) - …
    no candidate: no-place=6 unlike=4  (pairs with a source function that matches; no-source = functions no source variant has)
  ```
  * `source-differs` — 원천 판의 같은 이름 함수도 제 대상에서 불일치라 기본 모드가 그 글을 쓰지 않은 쌍. 기록에 `--any-state` 가 옮길 것이 붙는다: `backup` = 원천 백업 사슬에 있는
    그 함수의 변경 수(`--from current` 면 null), `text` = 원천의 지금 글과 이 판 글의 관계(`differs`·`same`·`unlike`; `--from backups` 면 null), `carry` = 둘 중 하나라도 있음,
    `judged` = `now`(현재 소스 컴파일의 판정)·`table`(컴파일이 그 함수를 몰라 마지막 scan 의 표가 정함 — `recoder scan <원천>`), `last` = 원천 백업 사슬에서 그 함수가 마지막으로 바뀐 때
    (`now` = 마지막 백업 뒤). 글 출력은 `carry` 인 쌍을 **원천에서 가장 최근에 바뀐 함수부터**(같으면 백업 변경이 많은 순) 8개까지 보인다(`1 backup change(s), last 2026-01-03 09:00:00`).
    **같은 라운드에 다른 판에서 방금 좋아진 꼴이 후보로 안 나오는 것은 이 경우다** — crossport 가 옛 상태를 읽어서가 아니라(어느 함수가 일치하는지는 매번 현재 소스 컴파일에 묻는다: 소스가 같으면 캐시, 바뀌면 다시 컴파일),
    좋아졌어도 아직 일치하지 않는 함수는 기본 모드의 원천이 아니기 때문이다. 목록 맨 위에 그 함수가 보이면 `--any-state --func <이름>` 으로 옮겨 본다.
  * `same-text` — 원천은 일치하고 글이 이 판과 같으며 백업 변경도 없음(차이는 컴파일러·주변 코드·헬퍼에서 온다), `unlike` — 이름만 같은 다른 함수(글이 절반 미만 일치),
    `no-change` — `--from backups` 인데 원천 백업 사슬에 그 함수의 변경이 없음, `no-place` — 변경은 있으나 줄 묶음이 이 판 함수에서 자리를 못 찾음(이 판이 이미 그 변경을 갖고 있거나 앞뒤 줄이 다름), `no-text` — 두 판 중 한쪽 소스에서
    함수를 못 찾음, `no-source` — 어느 원천 판에도 그 이름의 함수가 없음(`src` 는 null).
  * `source-differs` 는 결함이 아니라 의도된 거르기다 — 제 대상에서도 안 맞는 글은 해법이라는 증거가 없으므로 요청할 때만(`--any-state`, 보통 `--func` 와 함께) 시험한다.
    전형적인 경우: 어떤 차이가 모든 판에 아직 남아 있는데, 한 판이 이미 다른 판을 더 가깝게 만드는 변경(선언 순서·줄 나눔)을 갖고 있다 — 그 판이 일치하기 전에는 `--any-state` 만 그것을 옮긴다.
    `--from backups` 에서는 원천 백업 사슬에 변경이 하나도 없으면 그 원천에 대해 대상을 보지 않는다(기록도 없다).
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
  `pin`·`layout` 꼴에서 **바뀌는 줄 바로 앞에 대상이 가진 `@N` 은, 원천의 빈 줄(또는 옮긴 `@N`)이 그 줄에 주는 번호와 같으면 그대로 남는다** — 원천에는 그 자리에 고정 없이 빈 줄만 있어도
  대상의 `@120` 이 빈 줄로 바뀌지 않는다(줄 표는 같고, 고정은 위쪽이 나중에 고쳐져도 그 줄을 지킨다). 번호가 다르면(원천의 줄 간격이 다름) 전처럼 원천의 꼴을 따른다.
* **아직 쓰는 지역 변수(`drops-local`) 고치기**: 옮긴 글이 지역 변수의 선언을 지우는데 옮기지 못한 줄이 그 변수를 계속 쓰면, 대상의 그 선언 줄을 제자리에 되살린 후보로 시험한다
  (`h0.keep+keep(ret)` — `int i, ret = -1;` 에서 원천이 `int i;` 만 남겼으면 `int ret = -1;` 한 줄을 그 뒤에). 선언만 하는 줄(초기값 없음 또는 상수)일 때만 한다: 호출로 초기화하는 선언은
  되살리면 호출이 두 번이 되므로 그대로 `na` 다. 그래도 지역 변수 때문에 컴파일 못 하는 후보(`drops-local`·`needs-local`·`redeclares-local`)는 함수·원천마다 가장 많이 옮긴 것 하나를
  `stage/crossport/<대상>/review_<함수>_<해시>/` 에 써 두고(`crossport.patch` + 고친 파일) `to review by hand (drops-local:ret, from … ): … crossport.patch` 로 알린다(결과의 `review[]`).
* **함수 머리**: 머리(원형과 여는 중괄호 줄)는 판마다 다를 수 있어 옮기지 않는다. 두 판의 머리가 다르면 그렇다고 적는다
  (`the head differs from <원천> (a head is not carried over): here `int f(…)` - there `unsigned int f(…)``; `unported[].heads`). **정수 반환형만 다르고 폭이 같으면**(`int` ↔ `unsigned int` ↔ `long`)
  그 원천의 변경 전체를 옮긴 후보에 **원천의 반환형을 정의와 원형에 함께 적용해 한 번 더 시험한다**(`heads: 1 candidate(s) …`, 후보 이름 `all4.pin+head(return type int → unsigned int + its declaration in x.h.src)`).
  대상에 원형이 없고 원천 헤더에는 있으면(C 에서 정의보다 위에서 부르는 함수는 원형이 없으면 `int` 로 선언된 것으로 친다) 그 원형을 같은 헤더의 가까운 공통 줄 뒤에 붙인다 — 빈 줄이 있으면 거기에,
  없으면 그 줄 끝에(헤더의 줄은 하나도 움직이지 않는다). 매개변수가 다르거나 포인터·다른 폭이면 시험하지 않으니 `recoder variants <대상> --types <함수> --kinds ret,param` 으로 직접 본다.
* **`#line` 구역**: 원천 판이 `#line N`·`#line N "헤더"` 로 문장의 줄만 바꾸고 다음 `@N` 앞에서 `#line <그 지시문의 생성 파일 줄 + 1>` 로 되돌린 꼴은,
  첫 지시문부터 되돌리는 지시문까지 컴파일러가 세는 줄이 생성 파일의 줄과 다르다. 그래서 그 사이(지시문·사이 줄·빈 줄)를 **한 덩어리**(`z<n>`, 미리보기
  `#line zone, 11 line(s) → 16: + #line … / …`)로 옮긴다 — 지시문을 하나씩 옮기면 지시문 줄만큼 물리 줄이 늘어 뒤따르는 대상의 `@N` 을 생성기가 맞출 수
  없다(`line-pin:@N`: 줄 고정 검사는 `#line` 을 오해하는 것이 아니라 실제로 생성되지 않는 글을 거른다). 구역 안에 있던 대상의 `@N` 은 원천처럼 지시문이
  대신한다(꼴은 `pin`·`layout` 뿐). **번호**: 파일 자신의 줄을 세는 지시문(이름 없음, 또는 자기 파일 이름)은 `@N` 처럼 두 판의 줄 차이만큼 옮기고, 다른
  파일을 가리키는 지시문(`#line 110 "…/string3.h"`)과 그 뒤 이름 없는 지시문(그 헤더를 계속 센다)은 그대로 둔다. **경로**: 지시문의 파일 이름은 **대상 판이
  쓰는 꼴**로 쓴다 — 파일 자신은 대상의 지시문이 이미 쓰는 경로로, 그 밖에 원천 판 마운트 아래의 파일은 대상 판 마운트 아래의 같은 경로로(`[target.*] mount`).
  이 바꿈은 두 판을 견주기 **전에** 한다(`crossport._rename`): 판 경로만 다른 지시문(`#line 412 "<원천>/x.c"` ↔ `"<대상>/x.c"`)은 옮길 변경이 아니므로 hunk 로
  세지 않고 미리보기에도 나오지 않으며, 어떤 형식도 원천 판 경로를 대상에 쓰지 않는다. **되돌림**: 고친 함수 안에서 `@N` 바로 앞(빈 줄만 사이)에 선 지시문은 대상
  생성 파일에서 그 지시문이 놓인 줄 + 1 로 다시 맞춘다(`crossport.resync` — `@N` 은 생성 파일의 줄이므로 그 뒤로는 컴파일러가 다시 그 파일을 세야 한다).
  구역에는 지시문 수만큼 다음 `@N` 앞의 빈 줄이 필요하다. 옮긴 번호는 "앞의 같은 줄의 줄 차이"일 뿐이다 — 그 판 원본이 그 명령에 다른 줄(앞 행의 줄,
  다른 헤더 경로)을 주거나 행을 내지 않으면 `same`/`worse` 로 남는다(헤더 경로는 원천의 것 그대로: 툴체인이 다른 판이면 손으로 고친다).
* **적용 가능 검사**: 컴파일 전에 대상 판의 소스와 대조해, 대상에 없는 이름을 쓰는 후보는 error 가 아니라 `na`(not applicable)로 세고 사유를 붙인다 —
  `missing-identifier`(원천이 자기 소스에 선언한 함수·전역·매크로가 대상에 없음), `missing-member`(대상의 구조체에 없는 멤버), `needs-local`(지역
  변수의 선언이 옮기지 않는 줄 묶음이나 안쪽 블록에 있음), `drops-local`(아직 쓰는 지역 변수의 선언을 지움), `redeclares-local`, `unbalanced:braces`(중괄호 — 코드의 괄호만 센다: 주석·문자열·문자 상수 안의 `{` `}` `(` `)` 는 아님. 대상 판 글 자체가 깨끗이 세어질 때만 냄),
  `unbalanced:else`·`unbalanced:case`·`unbalanced:default`·`unbalanced:break`·`unbalanced:continue`(문장의 반쪽만 옮겨짐 — 중괄호 수는 맞는데 어느 `if` 도
  받지 않는 `else`, switch 밖의 `case`/`default`, 루프·switch 밖의 `break`/`continue`. 대상 판이 그 자리에서 다른 블록을 닫거나 그 `if` 에 이미 `else` 가
  있는 경우다), `duplicate-case:라벨`(대상의 switch 에 이미 있는 case 라벨 — 쓰인 글이 같을 때, 숫자는 값으로 비교),
  `needs-label:이름`(옮긴 `goto 이름` 의 라벨이 함수 어디에도 없음 — 라벨은 옮기지 않는 줄 묶음에 있다), `redeclares-label:이름`(함수에 이미 있는 goto 라벨),
  `line-pin`(`@N` 을 줄 생성기가 맞출 수 없음 — `line-pin:@N`; 다른 파일을 가리키는 `#line "헤더"` 바로 뒤에 `@N` 이 오면 `line-pin:@N behind #line "헤더"`), `arg-count`(옮긴 줄의 호출이 넘기는 인자 수를 대상 판의 선언이 받지 않음 — 두 판이 같은 함수를 인자 수가
  다르게 선언한 경우. 대상의 선언이 모두 인자 수를 고정할 때만 본다: `...`·기본 인자·빈 괄호·매크로·같은 이름의 지역 변수는 컴파일러에 맡긴다. 같은 후보가 그
  함수 자체의 변경을 함께 옮기면 거르지 않는다). 두 판 어디에도 선언이 없는 이름(라이브러리 함수·시스템 매크로)은 컴파일러에 맡긴다. `--no-check` 는 전부 컴파일.
  **옮긴 호출이 필요한 정의(`needs-definition`)**: 옮긴 줄이 부르는 함수를 원천 판이 **다른 매개변수 목록**으로도 정의하는데 대상에는 그 정의가 없으면 — 원천에서
  더한 C++ 오버로드, 매개변수가 `const` 로 바뀐 도우미 — 컴파일러는 그 호출을 대상에 있는 정의에 맞춰 읽고 `invalid conversion from 'const T*' to 'T*'`·
  `no matching function` 만 말한다. crossport 는 그 오류에 원인을 붙인다: `errors[].cause = "needs-definition:이름(형, …)"`, `errors[].needs[]`(원천의 정의 위치
  `file:line`, 대상에 있는 정의 `here[]`, 바뀌는 줄이 부르던 옛 이름 `was[]`), 글에는 `cause: the carried lines call f, and <원천> defines f(const T*) (x.src:86) where this
  variant has only f(T*) …`. 그리고 C++ 단위에서는 그 정의를 **대상의 같은 이름 정의의 머리 줄 앞에 한 줄로** 써 넣어(주석·`@N`·`#line` 제외 — 어느 줄도 움직이지
  않는다) 한 번 더 시도한다(`definitions: N candidate(s) … tried again …`, 후보 이름 `…+def(이름)`, `found[].defs`). 그 후보는 "정의가 있으면 이 변경이 되는가"의
  답이다: 정의의 줄(선언 줄·몸의 행)은 머리 줄 하나에 놓이므로 원천이 준 줄(`#line` 구역 등)은 손으로 옮긴다 — 결과 줄 `! with a definition of <원천> the destination did not have: …` 가 그 말이다.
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
* **줄 표 단계**(둘째 단계 — `--no-lines` 로 끄고 `--only-lines` 로 이것만 돌린다): 위의 단계는 **코드가 바뀌는** 변경만 찾는다. 코드는 이미 일치하고 줄 표(.debug_line)만
  원본과 다른 함수는 대상이 아니고, 줄 행만 옮기는 해법(호출 결과의 비교를 다음 줄로, 연산자를 줄 끝으로, 선언을 블록 안으로, 빈 줄 하나, `@N` 하나)은 변경으로 잡히지도
  않는다. 이 단계가 그것을 다룬다.
  - **대상** = 대상 판에서 코드가 일치(match·align — 클론이 있으면 전부)하는데 줄 표가 원본과 다른 함수(현재 소스 컴파일의 `linebad`. functions 표에는 줄 표 상태가 없으므로
    현재 소스 판정이 있어야 한다) **또는 디버그 정보의 인라인 호출 줄(`DW_AT_call_line`)·호출 순서·선언 줄이 원본과 다른 함수**(`crossport.scope_bad` — 줄 표에는 안 보이지만 줄 배치가
    정한다; 판정은 `search.line_judge`: 줄 행은 그대로이고 스코프 항목만 줄어도 `better`, 스코프가 멀어진 함수가 있으면 `mixed`, 결과 `lines.calls`·`fcalls`·`calls_worse`). **원천** = 다른 판의 같은 이름 함수 가운데 코드·줄 표가 모두 일치하는 것, 또는 코드는 일치하고 줄 표가 자기 원본과 다른 행 수가
    대상보다 **적은** 것(부분 해법 — `from:` 줄에 `differs in fewer rows now (여기 N, 거기 M)`). 행 수는 함수의 줄 표를 원본과 행 단위(오프셋:줄/판별자)로 견준 차이다.
  - **옮기는 것** = 원천의 지금 글(`current` — `--from backups` 만 주면 이 단계는 돌지 않는다). 글이 다른 줄 묶음(`h3`)에 더해, **글은 같고 줄 배치만 다른 자리**도 줄 묶음이다
    (`g3`, 배치 묶음: 이웃한 두 코드 줄 사이의 생성 줄 거리 — 빈 줄·`@N` — 가 두 판에서 다른 곳. 미리보기 `~ return ret;  2 → 1 line(s) below the line before`). 줄 번호는
    줄 생성기가 만든 번호로 견주므로 `@N` 숫자만 다른 것은 차이가 아니다. 꼴은 `lines`·`pin`·`layout` — `layout` 은 `pin` 과 같되 줄 묶음 **뒤의 같은 줄도 원천에서의 자리**에
    둔다(대상의 `@N` 을 남기지 않는다). `@N` 은 줄 묶음 바로 앞의 같은 줄에서 잰 두 판의 거리만큼 옮기고, 같은 후보의 위쪽 줄 묶음이 그 줄을 밀었으면 그만큼 더한다.
    판 고유 이름 등은 첫 단계와 같은 적용 가능 검사(`na`)를 거친다.
  - **채점** = 후보를 코드 상태와 함께 컴파일한다(오브젝트가 싣는 섹션 전부 — 코드·리터럴 풀·데이터 — 와 재배치의 다이제스트, 함수별). `code` = CU 의 어느 함수든 바이트나
    재배치가 기준선과 다름 → **줄 표 후보로서 실격**(행이 어떻게 되든. 원천 판의 그 줄이 이 판에서는 다르게 컴파일된다는 뜻), `better` = 코드가 그대로이고, CU 의 코드 일치
    함수들의 줄 표 다른 행 수가 줄고, 행이 늘어난 함수가 없고, 원본 행 손실(apply-patch 가 경고하는 것)이 없음, `mixed` = 행은 줄지만 둘 중 하나가 어긋남, `same`·`worse`.
    코드가 그대로이므로 의미 검사는 하지 않는다. 혼자서 무해한 줄 묶음(better·mixed·same)은 한꺼번에 묶어 다시 채점하고, 그 뒤 조합 단계가 이어진다.
  - **출력** = 첫 단계 결과 뒤에 `line tables:` 줄들. `대상 함수 ← 원천 [current all8.layout] line-match  rows 5→0 (CU 40→35) line -1 code same better` —
    `rows` 는 그 함수의 다른 행 수, `CU` 는 그 CU 전체, `line` 은 줄 표가 다른 함수 수의 변화. `line-match` = 그 함수의 줄 표가 원본과 같아짐, `line-better` = 줄기만 함.
    JSON 은 `found[].kind = "line"`(첫 단계 후보는 `"code"`)·`found[].lines{before, after, cu_before, cu_after, fixed, worse, lost, src_rows, code}`·`found[].ok`(줄 표 일치),
    단계 집계는 `result.lines{targets{대상: {differ, sourced}}, pairs, candidates, tried, stats, na, reasons}`. 반영 명령의 note 는 `crossport-line:<원천>`, attempts 의 pattern 은
    `crossport-line:…` 이다. `--apply` 는 이 단계의 better 도 apply-patch 경로로 반영한다.
  - **반영 명령은 diff 를 넘긴다**: 후보 폴더(`found[].dir`)에는 바뀐 파일이 통째로(지금 소스 + 그 후보 하나) 들어 있어, 같은 파일의 다른 후보를 먼저 반영한 뒤 폴더째 반영하면
    앞의 반영이 되돌려진다. 줄 표 후보는 한 파일에 여럿인 것이 보통이라 명령이 폴더 안의 통합 diff(`crossport.patch`, `found[].diff` — 모든 후보에 쓴다)를 넘긴다. 첫 단계 후보의 명령은
    전과 같이 폴더이고, 한 파일을 여러 후보가 고치면 `! <대상> <파일>: N candidates edit this file …` 줄로 알린다. `--apply` 는 두 단계 모두 diff 로 반영한다.
  - 한계: 원천이 될 판이 하나도 줄 표를 맞추지 못한 함수는 후보가 없다. 글이 두 판에서 완전히 같은데 한쪽만 줄 표가 다른 함수는 옮길 것이 없다(원인이 인라인된 헬퍼나 그 판
    원본의 줄 배치에 있다). `@N` 을 줄 생성기가 맞출 수 없는 후보는 `na`(`line-pin`) — 본문 구조가 다른 판의 글을 옮기면 옮겨 온 `@N` 과 대상에 남은 `@N` 이 겹쳐 흔히 나온다(코드가 바뀌는 후보들이다). 헬퍼(헤더의 inline 함수)의 줄 배치를 옮긴 후보는 그 CU 로만 채점하므로 다른 CU 는
    apply-patch 의 전체 빌드가 본다.
* 개선이 없는 (대상, 함수)는 `no improvement (na=… same=… worse=…); 사유` 한 줄로 왜 못 옮겼는지 보인다. JSON 은 `stats` `na` `reasons` `errors` `nobase` `unported`.

* **옮긴 주석의 근거 표시** — 변경은 주석과 함께 옮겨진다. 그 주석이 **원천 판 원본**을 근거로 든 것(오프셋 `+0x1c`, 주소, 인용한 명령, 낱말 `original` ·
  `[crossport] evidence_words` 의 낱말)이면 대상 판에서는 다른 바이너리의 근거다(오프셋이 다르고 그 명령이 없을 수도 있다). 후보와 패치에서 그 주석 머리에
  표시를 단다: `/* [evidence of app_v1] original +0x1c: cmp r0, #193 … */`(`[crossport] evidence_mark` 로 글을 바꿈, `evidence = "drop"` 이면 주석을 뺌,
  `"keep"` 이면 그대로). 대상 판 원본에서 확인한 뒤 표시를 지우거나 고쳐 쓴다. 표시가 붙은 주석은 다음 실행에서 원천의 주석과 같은 글로 본다(다시 옮기지 않음).

**함수 범위와 주석 속 괄호(37단계 수정)** — 함수 정의의 끝은 코드의 중괄호로만 찾는다(`srctext.find_func`·`code_text`): `/* 원본 닫는 } 행 */` 같은 `/* */` 주석(한 줄·여러 줄),
그 안의 `//`, 문자 상수 `'"'` 안의 따옴표는 코드가 아니다. 예전에는 닫는 `}` 바로 앞 줄 주석에 `}` 가 있으면 함수가 한 줄 일찍 끝난 것으로 읽혀 그 함수의 crossport 후보가
전부 `unbalanced:braces` 로 걸러졌고(원천 판 쪽 글이 잘려도 같음), 함수 이름 줄 주석의 `{`·`;` 는 범위를 다음 함수들까지 늘리거나 정의를 원형으로 읽게 했다 — crossport 만이 아니라
`apply-patch`·`run`·`probe` 가 쓰는 함수 범위 전체에 해당한다. `struct s { … }; int f(void) {` 처럼 이름 줄에 형 정의가 함께 있는 함수는 중괄호 수로 판정하지 않는다(컴파일러에 맡김).

## 11. 툴체인 플러그인
`recoder/toolchain/` 은 로컬·Docker·Wine 공통 인터페이스(`compile(T, w, cu, extra)` · `command()` · `caps` · `describe()`)만 갖고 프로젝트 값이 없다.
`docker` 는 작업 폴더를 원본 절대 경로(`mount`)에 붙여 디버그 정보의 경로를 재현하고, `wine` 은 Windows 용 크로스 컴파일러를 Docker 안 Wine 으로 돌린다
(`script` 는 이미 있는 래퍼를 부른다). `caps.expect_prob` 가 false 인 툴체인(GCC 4.9 앞)은 `--param` 으로 확률을 훑지 못한다 — `caps.expect_patch` 에 컴파일러 본체를
적어 두면 플러그인이 `--param builtin-expect-probability=N` 을 "적중률 N 인 진단용 사본을 작업 폴더에 쓰고 `-B` 로 앞세움"으로 바꿔 실행한다(`expect_mode()` 가
`param`·`patch`·`fixed` 중 무엇인지와 안 되는 까닭을 알려 준다, 9절).

**컨테이너 이름** — `docker run --rm` 은 시작에 실패했거나 기다리던 프로세스가 죽은 컨테이너를 지우지 못한다. 그래서 recoder 명령 아래의 컨테이너는 모두
`<접두어><세션>_<pid>[_<n>]` 이름을 갖는다(`toolchain/containers.py`). 접두어는 환경 변수 `RECODER_CONTAINER_PREFIX`(기본 `recoder_`; 작업마다 `job7_app_` 처럼 따로 주면
`docker ps -a --filter name=^job7_app_` 로 그 작업 것만 보인다), 세션은 맨 위 recoder 프로세스 하나(`s<pid>t<시각>`)다. `docker`·`wine` 플러그인은 자기 컴파일에 직접 이름을 붙이고
시작 실패(종료 코드 125 이상)·대기 중단 때 그 이름으로 바로 지운다. 빌드 스크립트·`script` 래퍼 안의 `docker run` 은 `PATH` 맨 앞의 shim(`docker` 스크립트 — 진짜 docker 로 넘기면서
이름 없는 `run`/`create` 에 `--name` 을 더함)이 붙인다. recoder 프로세스가 끝날 때(오류·Ctrl-C·SIGTERM 포함) 그 세션의 남은 컨테이너를 이름으로 지운다 — 이 꼴의 이름만.
`recoder containers` 는 목록, `containers rm` 은 recoder 프로세스가 사라진 것(SIGKILL 로 죽은 실행)의 정리(`--force`: 접두어 전부), `containers run -- <명령…>` 은 아무 명령이나 이
이름 붙이기를 켠 채 돌리고 남긴 것을 지운다(직접 돌리는 build.sh·실험 스크립트용).

**기다리기** — 백그라운드로 띄운 명령이 끝나기를 셸 루프로 기다릴 때 `pgrep -f "recoder status"` 를 쓰면 안 된다: `-f` 는 명령줄 전체를 보므로 그 낱말을 제 명령줄에
가진 **기다리는 셸 자신**(과 그 부모)이 늘 걸려 루프가 끝나지 않는다. `recoder wait` 는 recoder 명령을 프로세스 **자신의 인자 벡터**(`/proc/<pid>/cmdline` 이
`python -m recoder <명령> …` 인 것)로만 찾는다 — 낱말을 문자열로 품은 셸은 recoder 명령이 아니다.
```
recoder wait                      # 지금 도는 recoder 명령 목록(pid · 인자 · 경과 초)
recoder wait --pid 12345          # 그 프로세스가 끝날 때까지(아무 프로세스나; 여러 번 줄 수 있음)
recoder wait status               # 인자에 그 낱말이 모두 든 다른 recoder 명령이 끝날 때까지(`recoder wait probe app`)
recoder wait --any --timeout 150  # 다른 recoder 명령 전부; 150 초가 지나면 남은 것을 적고 종료 코드 3(기본 3600, 0 = 제한 없음)
```
자기 자신, 다른 `wait`, 풀 작업 프로세스, 자기 위의 프로세스(띄운 셸)는 대상에서 뺀다. 기다릴 것이 없으면 바로 0 으로 끝난다.

**종료 코드 3 = 같은 wait 를 다시 부른다.** 전경 명령을 오래 두지 않는 호출자가 있다 — 에이전트 하네스는 전경 명령이 몇 분(예: 180초)을 넘거나 그 사이 메시지가 도착하면 그 명령을
백그라운드로 옮기고, 옮겨진 wait 는 보이지 않는 채 계속 돈다. 그래서 **한 번의 wait 는 그 한도 아래로**(`--timeout 150`), **한 명령 줄에 wait 하나만**(둘을 이어 쓰면 합쳐서 넘는다) 두고 종료 코드로
되풀이한다. 설정에 `[wait] limit = 150`(또는 환경 `RECODER_WAIT_LIMIT=150`)을 두면 프로젝트의 규칙이 된다: `--timeout` 을 크게 주거나 안 줘도 그 초에서 종료 코드 3 과
`run the same wait again to go on waiting (one wait is limited to 150 s here …)` 로 끝난다. 그래도 백그라운드로 옮겨진 wait(메시지 도착)는 아무 일도 하지 않은 것이니 그 작업을 멈추고 다시 부른다 —
wait 는 잠금을 쥐지 않고 아무것도 쓰지 않는다.

**누구의 명령을 기다리나.** 낱말(과 `--any`)은 이 기계의 모든 recoder 명령과 맞춘다 — 다른 세션이 띄운 것도: 두 대상을 맡은 두 에이전트가 저마다 `recoder status` 를 돌리면 한쪽의 `recoder wait status` 가
남의 것까지 기다린다. `--mine` 은 **이 세션의 명령** — 환경의 `RECODER_CONTAINER_PREFIX` 가 이 명령과 같은 것(컨테이너를 세션별로 가르는 그 접두어, `cli.proc_session` 이 `/proc/<pid>/environ` 에서 읽는다) — 으로
좁힌다. 설정 `[wait] mine = true`(또는 환경 `RECODER_WAIT_MINE=1`)면 그것이 기본이고 `--all` 이 전부를 본다. 빼놓은 것은 `not waited for (--mine: 1 matching command(s) of another session …)` 로, `--mine` 없이
남의 것을 기다리면 `[another session]` 표시와 안내로 알린다. `--pid` 는 좁히지 않는다. 둘 다 안 쓸 때는 낱말에 대상 이름을 넣는다(`recoder wait status app_v2`).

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
* `recoder cmp <단위> [--cu <CU>] [함수…]` — `.o` 를 주지 않으면 그 단위의 status 빌드 사본에 있는 `.o` 전부와 비교한다(소스가 바뀌었을 때만 다시 빌드). 단위는 이름·라벨·
  원본 파일 이름(`app.lib`)으로 주고, 한 단위에만 있는 CU 이름(`cmp codec`, `cmp codec.o`)은 그 단위의 그 CU 로 읽는다. 여러 단위에 있는 CU 이름은 어느 단위인지 묻는 안내로,
  어느 것도 아닌 이름은 가까운 단위 이름과 쓸 꼴을 적은 안내로 끝난다(`cli._cmp_unit`). 함수는 심볼 말고 소스 이름(`f`, `Class::method`, `method`)으로도 된다(`cli._cmp_names` —
  결과에는 심볼로 나온다).
* `recoder pat search <낱말…>` — 패턴 지식(이름·원인·근거)을 낱말로 찾는다. 프로젝트 설정 없이도 된다.
* 공개 테스트: `tests/test_exec.py`(`exec`: 에뮬레이터를 qemu 결과와 대조, `tests/fixtures/exec` 의 객체 쌍으로 차이 찾기·거짓 차이 거르기 — 14절), `tests/test_fixtures.py`(패키지에 든 fixture `tests/fixtures/demo` · `paths`(경로 사실) · `regs`(값 추적) · `cand`(후보 의미 검사) · `wide`(64비트 비교) · `vsrc`·`edges`(값 출처) · `argw`(인자 워드) · `slots`(v10: 어느 지역 변수 · 스택 칸 경로별 출처 · 비트 시험 꼴) · `order`(`cmp -d` 의 d·bt·pool: 같은 명령의 블록 맞바꿈, 점프 표, 풀 순서, 정렬만 다른 함수) — 컴파일러 불필요), `tests/test_example.py`(예제 프로젝트
  `examples/demo` 를 사본에서 끝까지: env verify → status → variants(x3d; x3e = 판별자만 옮기는 변형의 줄 행 수가 apply-patch 와 같음 · `--keep` 의 덤프와 `_base/` · `cmp` 이름 꼴) → run → apply → apply-patch → 바이트 일치), `tests/test_generic.py` 의 컨테이너 이름(가짜 docker 로: 이름·shim·시작 실패 정리·SIGTERM)과 variants 명세·치환(i12)·줄 행 잣대·남기는 파일·명세 이름(i13)·`cmp` 이름 풀이(i14)·probe 의 first match 읽기와 힌트(g14)·대조가 흔들리는 적중률 빼기(g15), `tests/test_mcp.py`(MCP 서버를 실제 stdio 로),
  `tests/test_parallel.py`(명령 여러 개를 동시에: 새 DB, DB 쓰기, 빌드 사본 한 번만 빌드, 수정 직후 섞어 돌리기, apply-patch 차례 지키기).
  컴파일이 필요한 테스트는 예제의 컴파일러가 든 Docker 이미지가 없으면 건너뛴다(`RECODER_VAR_IMAGE` 로 지정 가능).
  프로젝트 설정이 없는 곳에서 `recoder selftest` 를 돌리면 예제 프로젝트 사본을 설정으로 삼아 돈다.

## 14. exec — 실행 대조와 덮개
fcmp 는 바이트가 같은지, lint 는 코드에 적힌 사실(문자열·상수·호출·값 출처)이 같은지 본다. `exec` 는 **실제로 실행해** 본다: 바이트가 다른 함수가
"같은 일을 다른 코드로" 하는 것인지, 정말 다른 일을 하는지를 입력을 넣어 가린다. lint 의 B·C 항목(오탐 가능)을 확정하거나 버리는 데, crossjump·꼬리
복제·근사본 판정을 확인하는 데 쓴다.

```
recoder exec app parse_header net_send          # 단위 app 의 원본 ↔ 빌드 사본 링크본
recoder exec app                                # fcmp 가 일치로 보지 않는 함수 전부(-j 로 동시 수)
recoder exec app parse_header -v --trace        # 인자 지정·닿지 못한 구간·끊긴 이유, 첫 차이의 전체 사건열
recoder exec orig/app.elf /tmp/v/parse.o parse_header   # 파일 두 개(변형 .o 도 됨)
recoder exec app main --stop-at sleep:1         # 끝나지 않는 함수는 N 번째 호출에서 끝냄
recoder exec app build_index --heap 64M        # 큰 할당이 있는 함수
```

* **구성** — `emu.py`(에뮬레이터: capstone 으로 해독한 ARM·Thumb-2·VFP 명령을 한 함수만 실행, 함수 밖으로 나가는 호출에서 멈춤),
  `emulib.py`(바깥 호출: C 라이브러리 핵심의 실제 구현 — 문자열·메모리·서식·`strtod`/`strtol`(endptr 포함)·`malloc`/`new`·libm·컴파일러 런타임 도우미 —
  과 그 밖 호출의 스텁, 인자 수·종류 결정), `execcmp.py`(세계 생성·변이, 대조·분류, 병렬 실행). 에뮬레이터는 같은 C 코드를 qemu 로 돌린 결과와
  대조해 검증한다(`tests/fixtures/exec/ops.c`·`ops.json`, 공개 테스트 e1).
* **파일 읽기** — 링크본은 PT_LOAD 세그먼트(공유 객체는 재배치 적용), `.o` 는 섹션을 차례로 놓고 재배치를 적용한다. PLT·IRELATIVE(`.iplt` 의 `memcpy` 등)
  호출은 이름을 붙여 바깥 호출로 본다. softfp/hard-float 는 `Tag_ABI_VFP_args`(없으면 `e_flags`), ARM/Thumb 는 함수 심볼의 비트 0 과 사상 심볼(`$a`·`$t`·`$d`).
* **세계** — 인자(구동기), 함수가 참조하는 쓰기 가능한 전역(리터럴 풀·`movw`/`movt` 쌍·그 주소 + 상수 변위(섹션 앵커)·위치 독립 코드의 GOT 칸에서 찾아 **심볼 이름으로** 채움 —
  어느 한 빌드만 참조하는 객체도 양쪽에 같은 값으로), 바깥 호출의 반환·출력 인자
  (계획: "이름#n번째" → 값·채움). 미초기화 메모리와 레지스터는 **쓰레기 무늬**(한 바이트 반복, 주소도 문자열도 아닌 값)로 채운다.
  바깥 호출의 출력 인자 채움은 포인터 바로 뒤 인자가 길이로 보이면 그 길이를, 스택 보호값 자리와 주소가 든 워드를 넘지 않는다.
* **세계가 실행에서 배우는 것** — ① 비교 대상 상수: `strcmp`·`strncmp`·`memcmp`·`strstr` 가 파일의 상수와 견준 자리(블록 인자 안, 이름 있는 정적 객체 안)에
  뒤 세계가 그 상수를 둔다(채널 이름, 정적 수신 버퍼의 머리말). ② 포인터: 세계의 워드를 포인터로 쓰다 fault 가 나면 그 세계를 출처 추적 모드로 한 번 더
  돌려 어느 워드였는지 알아내고(레지스터 이동·상수 덧셈·스택에 넣었다 꺼낸 것까지 따라감), 그 자리에 0 블록·세계 블록(`p:<자리>`)·문자열·callback 을 넣은
  세계를 바로 이어 돌린다 — 바깥 호출의 반환값이었으면 그 호출이 포인터를 돌려주게 한다. 포인터 사슬(`d->first->next->id`)은 세계 몇 개로 풀린다.
  ③ 비교 대상 수: 새 코드에 닿은 세계를 출처 추적 모드로 한 번 더 돌려, 세계의 자리에서 읽은 값이 상수·다른 값과 비교되는 곳을 모으고(`cmp`·`cbz`·`tst`,
  `sub`·확장 명령을 거친 것 포함) 뒤 세계가 그 비교를 가르는 값을 그 자리에 둔다 — `if (ctx->mode == 3)`, `switch (this->token.kind)`, `if (g_state == 9001)`.
  ④ 점프 표: 표 점프 앞 비교의 범위 전체가 세계의 정수가 된다. 세계 설명의 `mem={…}` 가 ①②③으로 넣은 것이다.
  초기값이 있는 전역(표·기본값)은 세계 둘 중 하나에서 파일 그대로 두고(두 빌드의 표 차이가 드러나게), 초기값 없는 전역은 셋 중 하나에서 0 이다.
* **C++ 멤버 함수** — `this` 는 첫 워드가 그 클래스 가상 표(`_ZTV…+8`)인 블록이다(두 빌드에 표가 다 있을 때). 가상 호출이 메서드 이름의 바깥 호출이 되므로
  훅 없이도 첫 가상 호출에서 끊기지 않는다. 클래스 객체를 값으로 돌려주는 피호출(숨은 첫 인자 = 결과 주소)은 원본 코드에서 "그 주소에 무엇을 쓰는지"를
  읽어(문자열 생성자 → COW `std::string`, 워드·실수 저장) 세계가 채우고 주소를 돌려준다. `cow-string` 모델에서는 세계의 문자열이 전부 COW rep 를 겸한다.
* **대조** — 사건열(호출·스트림 출력·호출 사이 메모리 순 효과·반환값)을 차례로. 값은 정규화(심볼+오프셋, 문자열 내용, 힙 블록 번호, `stack`)한 것과
  원래 수 둘 다 갖고, 정규화가 달라도 수가 같으면(주소처럼 보이는 상수) 같은 것으로 본다 — 스택·힙·입력 블록 주소는 예외(내용으로 견줌),
  **양쪽 다 글이고 글이 다르면 주소가 같아도 다른 값**이다(배치가 같은 재빌드에서 문자열 상수만 바뀐 경우를 놓치지 않게).
  글이 아무도 쓰지 않은 바이트로 이어지면 그 앞까지만 글로 견준다(끝에 `…`) — 미초기화 문자열이 섞인 출력에서도 앞부분 차이를 잡는다.
* **거짓 차이 거르기** — ① 인자 수 밖 레지스터는 보지 않는다(원형 표 → 서식 → 원본의 피호출 코드 → 맹글 이름; 피호출 함수가 읽지 않는 워드 제외).
  ② 다른 클론(`.constprop`·`.isra`)을 부르는 호출은 인자를 견주지 않는다. ③ 차이가 나면 다른 쓰레기 무늬로 다시 돌려, 같은 자리 같은 사건으로
  남는 것만 `differ`, 아니면 `uninit`. 한쪽 값이 "아무도 안 쓴 값"이면 바로 `uninit`. ④ 끊긴 실행은 끊긴 데까지 같으면 `cut`. ⑤ 인자 수를 모르는
  호출은 첫 워드만 확실한 것으로, 뒤 워드 차이는 `arity`. ⑥ 코드를 자료로 읽는 실행(세계 값이 우연히 코드 주소)은 끊는다.
* **bool 반환 피호출** — 반환형이 `bool` 로 선언된 피호출(단위의 소스·`protos`·`bool_protos` 의 선언, 형이 있는 디버그 정보; `emulib.bool_results`·`dwarf_bool_results`·`Sigs.isbool`)의 호출에는 0/1 만 답한다:
  워드 전체 검사(`cmp r0, #0`)와 아래 바이트 검사(`tst r0, #255`)는 0/1 에서 같은 프로그램이고, −1·256 같은 답은 실제 실행에 없는 세계다. `-v` 의 `bool results: …`, 끄기 `--no-bool-returns` / `[exec] bool_returns = false`.
* **구동기** — 기본은 원형(`[exec] protos` 로 읽은 프로젝트 소스) → 맹글 이름 → 코드가 읽는 인자 워드 수. `(int, char **, void *)` 꼴은 `argc argv ctx`.
  값 전달 구조체는 `v:크기`, 연속 호출·상태 심기·추가 관찰은 훅(예: 키 사건열을 차례로 넣기, 전역 표를 힙 블록으로 심고 끝난 뒤 내용을 관찰에 넣기,
  `poll`·`read` 가 사건을 채우게 하기 — 예전에 따로 짜던 구동기가 하던 일). 함수별 설정은 [config.md](config.md) 의 `[exec]`·`[[exec.func]]`.
* **결과 쓰는 법** — `differ` 가 나오면 첫 차이의 입력과 사건을 원본 디스어셈블리에서 확인한 뒤 소스를 원본 쪽으로 고친다(반영은 apply-patch).
  `no difference` 는 덮개와 함께 적는다("실행 대조 2000 세계 차이 0, 덮개 212/234") — 닿지 못한 구간(`-v`)에 무엇이 있는지 보고, 필요하면 `--plant`·
  `--returns`·`--stop-at`·훅으로 연다. 덮개 30% 미만은 줄에 `WEAK` 가 붙는다 — 그 "차이 없음"은 판정 근거로 쓰지 않는다. 끊긴 이유에는 자리가 붙는다
  (`fault: address N at +0x1c4, last call strlen`, `steps in the loop +0x29c to +0x2b4`): 그 오프셋을 원본 디스어셈블리에서 보면 무엇이 필요한지 보인다.
* **끝나지 않는 함수·큰 할당·이름 별칭** — `--stop-at sleep:1`(설정 `stop_at`)은 그 호출에서 정상 끝으로 끝낸다(예전엔 훅에서 `raise Stop`). `--heap 64M`
  (설정 `heap`)은 8 MB 를 넘는 할당용. 훅·설정에서 `read`·`poll`·`sprintf` 로 준 답은 `__read`·`__read_chk`·`__poll_chk`·`__sprintf_chk` 호출에도 적용된다
  (기본 이름으로 준 함수는 기본 함수 꼴의 인자를 받는다). `E.sym("이름")` 은 C++ 내부 연결 정적 변수(`_ZL<길이><이름>`)·정적 지역도 소스 이름으로 찾는다.
  훅 파일의 전역 `HOOK`(`func`·`name`·`target` + `hook_args`)로 한 파일이 여러 함수·판을 맡는다. `uninit`·`arity`·`cut` 수가 크면 그 까닭(미초기화 읽기, 원형 없는 호출, 널 포인터 세계)을 먼저 없앤다.
* **35단계에 바뀐 것** — ① 미초기화 값이 든 사건(`uninit`)이 나와도 뒤 사건을 계속 견주고, 뒤의 차이는 쓰레기 무늬 셋 모두에서 같은 차이(`diff_sig`: 두 사건이
  다른 부분)로 남으면 `differ`. 글 표시 `…`(상수 안쪽·쓰레기로 이어지는 글)는 글의 바이트가 아니다. ② `.o` 대조를 링크본과 같게: 섹션을 코드 → 자료 → 0 채움
  순으로 놓고 바깥 함수 자리를 코드 뒤에 둠(큰 `.bss` 너머로 `bl` 이 닿지 않아 호출이 `indirect(주소)` 가 되던 것), 세계의 callback 주소를 파일과 무관하게
  고정(`emu.CALLBACKS0`), 한쪽만 숫자를 주소로 읽은 같은 글은 같은 값. ③ 훅이 정한 실제 인자를 입력에 표시(`hook args=[…]`), 함수 이름을 옵션 뒤에 둬도 받음.
  ④ 값 전달 클래스의 크기를 원본 코드의 스택 읽기에서 추정(`lint._stackwords`), 함수 안쪽 주소 값은 수. ⑤ 범위 검사(`sub #B ; cmp #N`)의 범위 값을 세계 정수로.
* **35단계 뒤 고친 것** — ① 한쪽만 부르는 `free(NULL)`·널 `delete` 는 사건에서 빼고 센다(`ignored: free(NULL) one side ×N`, `--strict` 는 견줌; lint 의 free(0) 규칙과 같음).
  ② 같은 단위의 `exec`·`lint` 가 나란히 돈다: 사본이 낡았는지 공유 잠금 아래에서 확인하고 다시 빌드할 때만 배타 잠금(예전엔 확인 내내 배타라 앞 명령이 끝나야 다음이 시작),
  기다릴 때 알림. ③ 결과가 실행 순서와 무관: `malloc` 은 블록을 되돌림 기록 밖에서 채우므로 앞 실행(앞 함수)의 블록 채움이 힙에 남아 블록 밖 읽기에 보였다 —
  `Cpu.reset` 이 지난 실행이 쓴 힙을 0 으로 되돌린다. ④ 피호출 코드에서 얻는 인자 수가 스택 인자를 놓치던 경우(프롤로그 단계 사이·첫 분기 앞의 스택 적재)를 셈.
  ⑤ 같은 주소의 다른 글 규칙을 "그 앞 24바이트가 두 파일에서 같을 때"로 좁힘(배치가 다르면 우연히 닿은 수).
* **36단계에 바뀐 것** — ① `--hook` 은 그 훅이 맡은 함수에만 덧씌운다: `이름[,이름…]=파일`, 파일의 `HOOK_FOR = […]`, 또는 명령줄에 적은 함수. 나머지 함수는
  등록된 구동기(`[[exec.func]]`) 그대로. 함수 이름도 `HOOK_FOR` 도 없이 단위 전체에 주면 거부한다(모든 함수에 덧씌우려면 `'*=파일'`, 등록 구동기를 끄려면 `--no-registered`).
  예전에는 `--hook` 하나가 실행하는 모든 함수의 훅이 되어 다른 함수의 인자까지 정했다. ② 파일 꼴(`exec <원본 ELF> --rebuilt <.o>`)도 원본이 어느 단위의 것인지 알아내
  (같은 파일·같은 바이트) 그 단위의 등록 구동기와 원형을 쓴다; 모르면 `--target 단위`. 쓰는지 여부는 `drivers: …` 줄과 결과의 `drivers{}`·`funcs[].driver{}` 에 남는다.
  ③ "주소가 든 워드" 판정(모르는 피호출의 쓰기가 건드리지 않는 워드)을 두 파일 모두에 묻는다 — 한쪽 파일에만 떨어지는 수(글 두 글자) 때문에 `.o` ↔ 링크본에서 한쪽만
  쓰기가 일어나 같은 코드가 `differ` 로 나오던 것(`emulib.Lib.address`, 크기가 다른 링크본끼리도 해당). ④ `.o` ↔ 링크본에서 세계의 수를 주소로 쓴 저장이
  두 파일의 큰 객체 안에 떨어지면(자리 이름 `&객체+오프셋` 이 갈림) 주소로 짝지어 저장값을 견준다(`execcmp._APART`; 링크본끼리·`.o` 끼리는 이름 그대로).
  ⑤ `.o` 를 견주는 링크본을 짝으로 읽는다(`emu.Image(path, peer=…)`, `execcmp.sides`): 링크본이 채운 약한 참조는 주소(libstdc++ 의 `pthread_cancel` 판정),
  형 없는 이름이 링크본에서 함수면 함수, 다른 CU 의 객체는 링크본의 크기·초기값으로(`Image._peer_object`, 그 파일의 주소인 워드는 0), 링크본에만 있는 객체를 훅이 물으면 0 블록을 빌려줌(`Image.lend`). ⑥ `.o` 의 0 채움 섹션을 바이트로 만들지 않음
  (995 MB `.bss`: 읽기 1.3 초·1.9 GB → 0.1 초·41 MB). ⑦ 런타임 도우미 별칭(`__fixunsdfdi` = `__aeabi_d2ulz` 등 6쌍)을 한 모델로 — 링크본끼리에서도 그 호출이
  사건이 아니라 실제 변환이 된다. ⑧ 훅이 피호출을 이름으로 찾을 때는 `E.img.funcs` 와 `E.img.ext` 를 함께 본다(`.o` 에서는 다른 CU 의 함수가 `ext` 에 있음).
* **37단계에 바뀐 것** — ① `open`/`openat` 의 mode 워드는 flags 에 `O_CREAT`·`O_TMPFILE` 비트가 있을 때만 견준다(없으면 레지스터에 남은 값: 사건에 `-`, 두 빌드의 값이 다른
  횟수를 `ignored: open() mode without O_CREAT ×N`, `--strict` 는 견줌). `open` 3워드·`openat` 4워드는 표로 안다(`emulib.OPENMODE`). ② 양쪽이 함께 멈춘 세계를 따로 센다
  (`both stopped: …` 줄, `both_stopped{worlds, same, other, examples}`; 두 정지가 같은지는 `execcmp.stop_sig`·`same_stop`). ③ 양쪽이 같은 호출 안에서 fault 로 끝나면 그 호출을
  마지막 사건으로 넣어 인자를 견준다(`execcmp.sync_stops`) — 메모리·스트림에 쓰는 모델 함수와 함수가 아닌 수를 통한 호출만(`STOPCMP`); 읽기만 하는 함수와 함수 자체 코드의
  fault 는 `another stop` 으로 보고만 한다(같은 동작의 코드가 읽기 순서를 바꿀 수 있어 차이로 치지 않음). ④ 시스템 호출 래퍼의 인자 워드를 표로 안다(`emulib.ARGN`·`SOFTARGS`):
  워드가 레지스터째 커널로 가므로 원본에 링크된 C 라이브러리 코드는 그것을 읽지 않는다 — 코드에서 얻은 수로는 `ioctl` 이 1워드라 **요청 번호를 견주지 않았고**(`call ioctl(0)`),
  `ioctl` 전용 응답(`_IOR` 요청의 버퍼를 세계가 채움)도 걸리지 않았다. `creat` 2 · `mq_send`/`mq_receive` 4 · `ioctl`/`fcntl` 3(앞 2워드는 언제나 인자, 셋째는 남은 값일 수 있어
  그 워드만 다르면 `arity` — 사건에 `[words after the first 2 may be left-overs]`; 프로젝트의 호출이 모두 셋째를 넘기면 `nargs = { ioctl = 3 }`).
* **한계** — NEON·포화 연산·스레드·신호·실제 파일/시간 없음. 끊긴 세계에서는 마지막 호출 뒤의 저장을 견주지 않는다(양쪽이 함께 멈춘 세계 포함). 세계는 실제 피호출 함수가 만들지 않는 조합일 수 있다(범위가 알려진 라이브러리 함수는
  그 범위만 반환; 프로젝트 함수는 `[exec] values`). 스택 버퍼는 문자열로 넘겨질 때와 `--dump` 로 지정한 곳만 내용을 본다.
  세계가 스스로 못 여는 것: 피호출이 하나씩 내주는 토큰·줄·패킷 열, 세계 블록의 카운터로 끝나는 루프, 서로 맞아야 하는 수 — 훅이 필요하고, 없으면 `WEAK`·cut 으로 표시된다.

## 15. variants — 손으로 쓴 변형 일괄 시험 · 형 바꾸기 일괄
`recoder run` 이 패턴 지식에서 변형을 만든다면, `recoder variants <대상> <명세>` 는 직접 쓴 변형 목록을 받는다(`variants.py`). 명세는 파이썬 파일(그대로 실행 — 반복문과
도우미 `grid`·`insert_each` 로 목록을 만든다) 또는 같은 이름을 가진 JSON:
`FILE`(기본 파일) · `BASE`(모든 변형 앞에 적용할 치환) · `VARIANTS = {이름: [(old, new) | (file, old, new) | dict(file, old, new, count)]}`(또는 `dict(edits=…, extra='-f…')`) ·
`FUNCS`(지켜볼 함수; 없으면 치환이 건드린 함수) · `CU` · `ENCODING` · `DUMP`(기준선 포함 모든 컴파일에 주는 옵션 — 덤프용). 파이썬 명세에서 이 이름들은 **대문자 그대로만** 읽는다
(`base`·`file` 같은 보조 변수는 명세가 아니다; JSON 은 소문자도 받는다). `old` 는 정확히 한 번(또는 `count` 번) 있어야 하고, 안 맞는 변형은 `bad` 로 보고만 하고 빌드하지 않는다.
변형마다 관련 CU 만 `run` 과 같은 경로(`search.evaluate`: 사본 + 캐시 + 병렬)로 컴파일해, 지켜보는 함수의 등급·`d`·`bt`·크기·줄 행 거리(`rows`)와 기준선 대비 변화, 지켜보는 함수 밖에서
등급·크기가 바뀐 함수(`also changed`), 코드와 모든 함수의 줄 행 목록이 같은 변형(`= 이름`)을 표로 낸다. `rows` 는 반영 경로의 줄 행 검사와 같은 잣대다 — 함수의 줄 표를
(줄·판별자·문장 여부)의 다중집합으로 보고 원본과 다른 행 수(`core.bag_dist`; 컴파일 결과의 `rowsig`·`rowbag`, `search.row_state`). 코드가 있는 줄의 집합만 보던 예전 잣대는 판별자만 옮기거나
행 개수만 바꾸는 변형을 무변으로 보았다(JSON `lines` 로 남음). `--rows` 는 그 행들을 이름으로 적는다. 판정은 `match` · `better` · `same` · `illusory`(CU 일치만 늘고 지켜보는 함수는 그대로 — 정렬 착시) · `worse` · `rows-only` · `scopes-only`(코드·줄 행은 기준선 그대로, 디버그 스코프 트리만 다름 — 인라인 호출 줄·렉시컬 블록; 칸의 `scopes N` 과 줄 끝 `scopes ±N`, `--rows` 가 항목을 적는다) · `no-change` · `error` · `bad`.
`--keep 폴더` 는 변형마다 고친 소스(→ `recoder apply-patch <대상> 폴더/<변형>`)와 `.o`(→ `cmp`·`lint`·`exec --rebuilt`), 컴파일 옵션이 만든 덤프 파일, 컴파일러 출력(`<CU>.log`)을 남기고,
현재 소스를 같은 옵션으로 컴파일한 것을 `폴더/_base/` 에 남긴다(`search.keep_products`; `.o` 옆의 `.<CU>.o.key` 가 무엇을 컴파일한 것인지 적어 두어, 같은 폴더·같은 이름에 다른 변형이 오면 다시 컴파일한다).
`--full best|all` 은 사본 전체 빌드 수치를 더한다.
소스는 바이트 그대로 읽고 쓴다(글이 아닌 바이트·CRLF 보존). 예와 출력 읽는 법은 [commands.md](commands.md) "variants 쓰는 법". 반영은 여전히 `apply-patch` 로만 한다.

**형 바꾸기 일괄 `--types 함수[,함수]`**(`typesweep.py`): 32비트 대상에서 `int`·`long`·`unsigned int`·`unsigned long` 은 크기가 같은 네 형이고 값도 같지만, 변수(반환값·매개변수·캐스트)가 그 가운데
어느 것인지는 코드에 드러난다(승격·접기·레지스터 배정). 원본 소스는 그중 하나를 썼고 복원 소스는 짐작한 것이므로, 함수의 정수형 선언 자리를 하나씩 폭이 같은 다른 형으로 바꾼 변형을 소스에서 직접 만든다:
`ret`(정의 + 원형 — 같은 파일, 헤더, 그 이름의 함수를 스스로 정의하지 않는 다른 소스; `Class::method` 는 그 클래스 안의 선언) · `param`(C 만) · `local`(지역·`static`·`for` 선언; 여러 변수 줄은
전체와 변수별로 그 줄에서 쪼갠 꼴) · `cast`(`(int)x`, `…_cast<int>`, `va_arg(ap, int)`). 치환은 그 줄과 유일해질 때까지의 이웃 줄을 통째로, 파일에서 읽은 바이트 그대로 쓴다(`raw` — 인코딩·줄 끝 변환 없음).
`--kinds`·`--to width|sign|both|all`·`--alias 이름=형`·`--with 변형[,변형]`(BASE 로 올리고 그 위에서 다시 훑기 — BASE 가 바뀌면 변형을 다시 만든다)·`--emit 파일`(명세로 쓰기)·명세 도우미 `types(대상, 함수)`.
데이터 모델은 원본 ELF 클래스로 정한다(32비트: `int`=`long`, 64비트: `long`=`long long`). 명세 파일과 함께 주면 명세의 `BASE` 위에서 만들고 명세의 `VARIANTS` 옆에 둔다.
변형은 편집 글이 아니라 **자리와 열 연산**으로 만든다(`typesweep._render`: 한 줄의 여러 바꿈을 오른쪽부터 넣고, 한 선언의 변수들은 새 선언 글 하나로 — 같은 형의 이웃은 한 선언으로 남는다). 그래서 자리를 묶을 수 있다:
**`--combine line`** = 변수를 여럿 선언한 소스 줄마다 그 변수들의 형 조합 전부(둘 이상 동시; 줄 전체를 바꾸는 단독 편집끼리는 손으로 못 섞는다), **`--combine K`** = 훑는 자리 전체에서 2~K 개 조합, `--limit` = 변형 수 상한(기본 2000).
**`--callees [N]`** = 이름 준 함수가 부르는 함수(같은 파일·헤더에 정의된 것, N 단계)의 반환형·매개변수도 자리로 넣는다(`typesweep.callees_of`) — 피호출의 반환형과 인라인된 피호출의 매개변수 형은 호출자 코드의 형이다.
지켜보는 함수는 이름 준 함수 그대로. 헤더에 정의된 함수는 그 헤더를 넣는 CU 가 전부 C 면 C 로 본다.

**스택 틀 `frame`·`slots`**(`frames.py`, 컴파일 결과의 `frames`, 캐시됨): 지켜보는 함수가 다르면 칸에 `frame 원본/재빌드`(프롤로그 `sub sp` 바이트; 같으면 수 하나)와 `slots N/M`(두 명령열을 꼴로 정렬해 양쪽이 칸을
쓰는 짝을 모으고, 짝이 지어진 원본 칸 M 개 가운데 주로 다른 오프셋과 짝인 것 N 개 — 틀 차만큼 밀린 것은 제외)이 붙는다. 변형 줄은 기준선 대비 `404→412`·`40→28/140`. 틀이 다르면 지역·임시의 개수가, 틀이 같고 칸이 다르면
선언·case 몸통·if 갈래의 **순서**가 다르다. 판정에는 넣지 않는다. `recoder cmp <단위> --frames` 가 같은 것을 함수마다 낸다. 읽는 법: [commands.md](commands.md) "스택 틀 읽는 법".

**판정의 두 안전 장치**(모든 변형에, `--types` 가 아니어도): ① **부호 민감 명령**(`signs.py`) — 지켜보는 함수의 부호 있는/없는 조건·`asr`/`lsr`·`sxt`/`uxt`·좁은 적재·`sdiv`/`udiv`·`smull`/`umull`·
`vcvt` 변환·부호별 런타임 도우미 호출을 다중집합으로 세어 원본 함수와 견준 수가 `sign N`(컴파일 결과의 `signs`, 캐시됨). 거리(`d + bt + pool`)는 줄었는데 이 수가 기준선보다 커진 변형은
`better` 가 아니라 **`suspect`** 다: `unsigned` 로 바꾸자 `len < 0` 검사가 사라지거나 부호만 다르던 두 본문이 합쳐져 줄이 준 것은 원본에 가까워진 것이 아니다. 반대로 `sign` 이 준 변형은
원본이 정말 그쪽 부호로 비교·변환한다는 근거다. `(base)` 아래 줄이 원본/재빌드 개수와, 짝이 반대로 움직였을 때의 단서를 적는다. ② **크기** — 거리는 줄었는데 지켜보는 함수의 크기가
원본에서 더 멀어지면 **`mixed`**(`size gap A→B`). `--full best` 는 여전히 `match`·`better` 만 전체 빌드한다.

**알림 줄**: `(base)` 아래 `note:` 로 BASE 가 있다는 것과(BASE 만 적용한 `(BASE)` 줄이 함께 나온다), `--types` 가 무엇을 만들었는지·무엇을 건드리지 않았는지, 명세 이름과 비슷한데 읽지 않은 대문자 이름,
같은 부호 안의 형 바꾸기가 전부 무변이었는지를 적는다. 컴파일러가 옵션에 대해 한 말(무시한 덤프 옵션)은 `! the compiler about its options:` / `! compiler:` 로 표에 나온다.
**작업 풀**(`search.pool`, `run`·`probe`·`crossport` 도 같이 쓴다): 작업 프로세스가 죽으면 결과 없는 작업만 프로세스 수를 반으로 줄여 다시 돌리고, 세 번 뒤에는 하나씩 돌려 혼자서도 죽는 작업만
`error: worker died` 로 남긴다. 큰 `.bss`(1 GB 프레임 버퍼 같은)는 더 이상 객체마다 그 크기의 메모리가 되지 않고(`fcmp.Zeros`, `core.code_state` 는 크기만 해시), 채점한 변형의 `.o` 는 바로 캐시에서
내린다. 부모가 포크 전에 읽은 객체는 작업 프로세스가 다시 연다(파일 위치를 나눠 쓰지 않는다).

## 16. 파일 구성
`cli.py`(명령), `config.py`(설정 로더), `core.py`(어댑터·컴파일·채점·함수 위치), `fcmp.py`(비교기), `scopes.py`(디버그 스코프 비교 — 인라인 호출 줄·렉시컬 블록·선언 줄·범위), `lint.py`(의미 대조), `emu.py`·`emulib.py`·`execcmp.py`(실행 대조 `exec`), `search.py`(실행기·기준선·
전체 빌드·백업·작업 풀), `patterns.py` + `knowledge/patterns.toml`(변형과 지식), `why.py`(차이 분류) + `knowledge/why.toml`(종류별 힌트), `isolate.py`(함수 격리 진단·표시 분기 확률 격자), `variants.py`(손으로 쓴 변형 일괄 시험) + `typesweep.py`(형 바꾸기 변형) + `signs.py`(부호 민감 명령), `probe.py`, `crossport.py`, `audit.py`, `prov.py`, `status.py`,
`guards.py`(진단 표기 검사·엄격 규칙), `report.py`(근거·한계·JSON), `snapshot.py`, `contracts.py`, `env.py`(빌드 환경 파악), `scrub.py` + `knowledge/scrub_allow.toml`,
`toolchain/`(플러그인, `containers.py` = 컨테이너 이름·정리), `tools/`(linepad·linetable·numsyms·funcorder·expectpatch), `mcp/`(MCP 서버), `selftest.py` + `tests/`(+ `tests/fixtures/demo`). 예제 프로젝트는 저장소의 `examples/demo`.
