---
name: recoder-crossport
description: 한 대상에서 일치로 반영된 변경을 같은 이름 함수가 있는 다른 대상(같은 공용 소스를 쓰는 판, 컴파일러 판이 달라도 됨)에 자동 시험하는 recoder crossport 사용법. 함수를 맞춘 직후나 라운드 처음에 읽는다.
---
# crossport — 판 사이 이식

같은 공용 소스(예: `lib/util.c`, `lib/net.c`)를 여러 판의 제품이 쓰는 경우가 많다. 한 판에서 맞춘 형태는 다른 판에서도 맞을 가능성이 높다.

```
recoder crossport                                  # 모든 대상을 원천으로(같은 묶음 안에서)
recoder crossport app_v1 --func net_send
recoder crossport app_v2 --to app_v1,app_v3 --from backups
recoder crossport <원천> --apply                   # 개선(better)을 apply-patch 경로로 반영
recoder crossport <원천> --func f --any-state      # 원천에서 아직 일치하지 않는 함수의 변경도 시험(동작 교정 이식)
recoder crossport --to app_v2 --only-lines         # 줄 표 단계만: 코드는 일치하고 줄 표만 다른 함수에 다른 판의 줄 배치를 시험
```
변경의 출처: `backups` = 원천의 백업 사슬(apply·apply-patch 가 남긴 백업)에서 함수 글이 바뀐 구간 + attempts 의 반영 기록, `current` = 원천에서 지금 일치인 함수 글과 대상의 불일치 함수 글의 차이. 기본은 둘 다.
옮기는 방법: 변경을 줄 묶음으로 나눠 **앞뒤 줄까지 같은 자리에만** 넣는다(함수 머리는 안 건드림). `keep` = 대상의 줄 수·`@N` 줄 고정 유지, `lines` = 원천의 줄 나눔, `pin` = 원천의 줄과 `@N` 을 가져오되 `@N` 을 두 판의 줄 번호 차이만큼 옮김.
헬퍼: 함수가 부르는 static·inline 헬퍼(자기 행이 없는 것)의 변경도 함께 옮겨 호출자로 채점한다 — 손으로 헬퍼를 통째로 옮기기 전에 먼저 돌려 본다. 후보 이름 `함수/h1.keep+헬퍼/all6.pin` 은 묶음(bundle).
"지금 일치"는 현재 소스를 컴파일해 판정한다(functions 표는 마지막 `scan` 때의 것 — 그 뒤에 맞춘 함수와 그 헬퍼의 변경도 원천이 된다). 표와 다르면 `… changed between match and no match since the last scan` 줄이 나온다.

## 출력 읽기
```
result: better=105 na=64 same=62 worse=63
  not applicable 64 (not compiled): missing-identifier 27 (rx_main 25, …), drops-local 18 (name 18), missing-member 12 (opened 3, …)
  compile errors 3: too-many-args 2 (put_var 2), syntax 1 ('else' without a previous 'if' 1)
      too-many-args:put_var ×2: io.c:31:61: too many arguments to function 'int put_var(const char*, const char*, void*, int)'  [app_v2 read_all ← app_v1 current h3.keep]
      syntax:'else' without a previous 'if' ×1: io.c:40:2: 'else' without a previous 'if'  [app_v2 read_all ← app_v1 current h5.keep]
  app_v2   net_open   ← app_v1   [current net_open/h1.keep+set_params/all6.pin] match  CU 69→70 diff 49→0 num -1 line +0 rows -0/+0 better
  app_v2   dev_probe  ← app_v1   [current h3.keep] better  CU 69→69 diff 50→39 num +0 line +0 rows -2/+0 mixed
      ! line rows of the original lost: dev_init 1 row; dev_probe net.c:260  (2 lost, 0 regained; rows the original does not have: 0 new, 1 gone) - …
  app_v3   net_open   ← app_v1   no improvement (na=6 same=7 worse=19); missing-member 4 (opened 1, …)
```
* `na` 는 컴파일하지 않고 거른 후보다: 대상 판에 그 이름(함수·전역·매크로·구조체 멤버)이 없거나, 호출의 인자 수가 대상 판의 선언과 다르거나(`arg-count:함수` — 두 판이 그 함수를 다르게 선언한다), 지역 변수 선언이 따라오지 않거나, 중괄호·`@N` 이 맞지 않거나, 문장의 반쪽만 옮겨진다(`unbalanced:else` — 어느 `if` 도 받지 않는 `else`, `unbalanced:case`/`break` — switch·루프 밖, `duplicate-case:라벨` — 이미 있는 case, `needs-label:이름`/`redeclares-label:이름` — goto 의 라벨이 없거나 두 번. 대상 판의 블록 구조가 달라서이니 나머지 반쪽과 함께 그 판의 구조에 맞춰 손으로 옮긴다). **사유의 이름이 그 판에 정말 없는지**(다른 이름으로 있는지)를 보고, 있으면 그 이름으로 바꿔 손으로 옮긴다.
* `compile errors` 는 검사를 통과했지만 컴파일러가 거부한 후보다. 사유는 `종류:내용` 이고 내용은 비지 않는다(이름, 이름이 없으면 진단 메시지). 아래 줄에 사유마다 예 하나 — 컴파일러가 댄 `파일:줄:열`(생성된 소스의 줄), 메시지, `[대상 함수 ← 원천 출처 후보]` — 가 붙고, 전부는 `--json` 의 `errors[]` 에 있다. 대부분 줄 묶음 하나만으로는 문장이 완성되지 않는 경우(`syntax`)나 판 고유 선언(`no-member` `conflicting` `too-*-args`)이라 정당한 탈락이다 — 메시지를 읽고 그 판의 이름·선언에 맞춰 손으로 옮길지 정한다.
* `not tried (source-differs): N (function, source) pair(s) … K of them have something to carry:` — 기본 모드는 **원천 대상에서 지금 일치하는 함수**의 글만 쓰므로, 이 판에서도 원천 판에서도 불일치인 함수는 시험하지 않는다. 그 가운데 옮길 것이 있는 쌍(원천 백업 사슬에 그 함수의 변경이 있거나 두 판의 글이 다름)이 `대상 함수 ← 원천  1 backup change(s), text differs` 로 나온다(백업 변경이 많은 순, 8개까지 — 전부는 `--json` 의 `skipped[]`). **`found 0` 이어도 이 줄에 지금 붙들고 있는 함수가 있으면 `recoder crossport <원천> --to <대상> --func <함수> --any-state` 를 돌린다** — 모든 판에 같은 차이가 남아 있을 때 한 판이 이미 가진 변경(선언 순서·줄 나눔)이 다른 판을 더 가깝게 만드는 경우가 여기 숨어 있다. 그런 후보는 "원천에서 일치한 해법"이 아니므로 원본 근거(원본 실행파일의 명령·줄 표)를 확인하고 반영한다. `judged by the functions table` 줄이 붙으면 그 원천 함수는 현재 소스 컴파일이 판정하지 못한 것 — `recoder scan <원천>`.
* `no candidate: same-text=… unlike=… no-place=… no-source=…` — 원천이 일치하는데도 후보가 없던 쌍의 사유별 수: `same-text` 두 판의 글이 같음(차이는 컴파일러·주변 코드·헬퍼), `unlike` 이름만 같은 다른 함수, `no-place` 변경의 줄 묶음이 이 판에서 자리를 못 찾음(이미 옮겨져 있거나, 앞뒤 줄이 달라 손으로 옮겨야 하는 것), `no-change` `--from backups` 인데 백업 변경 없음, `no-source` 어느 원천 판에도 그 이름이 없음.
* `the head differs from <원천> (a head is not carried over): here `int f(…)` - there `unsigned int f(…)`` — 함수 머리는 옮기지 않는다. 정수 반환형만 다르고 폭이 같으면 원천의 반환형을 정의·원형에
  함께 넣은 후보를 한 번 더 시험해 준다(`heads: 1 candidate(s) …`, 후보 이름 `…+head(return type int → unsigned int + its declaration in x.h.src)` — 대상에 원형이 없으면 원천 헤더의 원형을 같이 옮긴다).
  그 밖의 머리 차이(매개변수·포인터)는 `recoder variants <대상> --types <함수> --kinds ret,param` 이나 손으로 본다.
* `…+keep(ret)` 가 붙은 후보는 원천이 지운 지역 변수 선언을, 옮기지 못한 줄이 아직 쓰기 때문에 대상의 선언 한 줄만 되살린 것이다(예전에는 `drops-local:ret` 로 `na`). 여전히 지역 변수 때문에 안 되는 후보는
  `to review by hand (drops-local:x, from …): … crossport.patch` 로 파일이 남는다(`review[]`) — 손으로 마저 고쳐 `apply-patch --dry-run` 에 준다.
* `not tried (source-differs)` 목록은 **원천에서 가장 최근에 바뀐 함수부터** 나온다(`1 backup change(s), last 2026-01-03 09:00:00` / `last since the last backup`). 같은 라운드에 다른 판에서 좋아졌지만
  아직 일치하지 않는 꼴이 여기 있다 — crossport 가 옛 상태를 본 것이 아니다(일치 여부는 매번 현재 소스 컴파일로 묻는다). `recoder crossport <원천> --to <대상> --func <함수> --any-state` 로 옮겨 본다.
* `pin` 꼴 후보가 대상의 `@N` 고정을 빈 줄로 바꾸는 일은 없다(원천의 빈 줄이 같은 줄 번호를 줄 때 대상의 고정이 남는다) — 후보 패치에서 `@N` 이 사라졌다면 줄 번호가 실제로 달라지는 것이다.
* `no improvement` 줄은 그 판에 옮길 것이 없다는 뜻이 아니라 **글 그대로는 안 된다**는 뜻이다 — 사유가 `missing-*` 뿐이면 판 고유 차이, `worse` 만 있으면 그 판은 다른 꼴이 맞는 것.
* `line +1` 로 나온 match 는 코드는 맞고 줄 표 한 곳이 다른 것 — 반영한 뒤 그 판의 원본 줄 표에 맞춰 줄 나눔만 손본다(다른 판이 이미 맞췄으면 아래 줄 표 후보로 나온다).
* `line` 은 **일치 함수만** 센다. 아직 불일치인 함수의 줄 표는 `rows -L/+N` 으로 본다(행 = 줄 표에 코드가 있는 소스 줄 `파일:줄`): L = 원본에 있고 지금 소스에도 코드가 있던 줄 가운데 후보에서 코드가 없어지는 줄 수, N = 원본에 없는 줄에 코드가 새로 생긴 수. L 이 0 이 아니면 `!` 줄에 잃는 행(`파일:줄`)이 나오고 판정이 `mixed` 가 된다(`--apply` 는 넘어간다) — 원천 판은 한 줄(`if (f() != 0)`)인데 이 판 원본은 두 줄(호출·비교)인 경우다. 코드 꼴만 가져오고 **줄은 이 판 원본의 줄 표대로 다시 나눈다**(예: 호출 결과를 지역 변수에 받고 다음 줄에서 비교). apply-patch 도 같은 손실을 `warning: … line row(s) of the original lost` 로 알린다.
* `--no-check`(전부 컴파일), `--no-helpers`, `--depth 0`(조합 끔)은 결과가 이상할 때 비교용.

## 줄 표 후보(둘째 단계)
코드가 일치(match·align)하는데 줄 표만 원본과 다른 함수는 첫 단계의 대상이 아니다. 둘째 단계가 그런 함수마다 **다른 판에서 코드·줄 표가 모두 일치하는 같은 함수**(또는 줄 표가
덜 어긋난 함수)의 글과 줄 배치를 후보로 만든다. 한 판에서 줄 표를 맞춘 해법(호출 결과 비교를 다음 줄로, `||` 를 줄 끝으로, 선언을 case 블록 안으로, 빈 줄·`@N` 이동,
손으로 풀어 쓴 꼴을 원래 호출로)을 손으로 옮기기 전에 먼저 돌린다.
```
line tables: 12 function(s) whose code matches and whose line table differs - or the call lines of their inlined calls in the debug information - (app_v2 12), 5 with a source … - 5 (function, source) pairs (0 of helpers), 31 candidates: 28 scored, 3 not applicable
line tables: better=9 code=11 mixed=1 na=3 same=4 worse=3
  app_v2   io_set     ← app_v1   [current all8.layout] line-match  rows 5→0 (CU 40→35) line -1 code same better (+6 more candidates)
      change: - if ((ret = ioctl(fd, 0x11, data)) != 0) / return -1;  + ret = ioctl(fd, 0x11, data); / if (ret != 0) return -1; ; …
      from: now text whose line table agrees now
  app_v2   get_chan   ← app_v1   [current g0.layout] line-better  rows 6→3 (CU 40→37) line +0 code same better
      change: ~ return ch;  3 → 2 line(s) below the line before
      from: now text whose line table differs in fewer rows now (6 here, 3 there)
  app_v2   volt_set   ← app_v1   no line-table improvement (code=3)
```
* `rows A→B` = 그 함수의 줄 표가 원본과 다른 행 수(오프셋:줄 단위). `line-match` 는 0 이 된 것, `line-better` 는 줄기만 한 것(원천도 다 못 맞춘 부분 해법이거나, 이 판 원본의 줄 배치가 다른 곳이 남은 것).
* `code same` 은 **CU 의 모든 함수**의 바이트·재배치가 기준선과 같다는 뜻이다. 하나라도 바뀌면 그 후보는 `code` 로 세고 버린다(`no line-table improvement (code=N)` — 원천 판의 그 줄이 이 판에서는 다르게 컴파일된다: 판 고유 조건·형이 낀 자리이니 그 줄만 빼고 손으로 옮긴다).
* `g3` 은 글은 같고 줄 배치(빈 줄·`@N`)만 다른 자리, `h3` 은 글이 다른 줄 묶음. `layout` 꼴은 줄 묶음 뒤의 줄까지 원천에서의 자리에 둔다.
* `z3` 은 **`#line` 구역**(`change: #line zone, 11 line(s) → 16: + #line … / …`): 원천이 `#line N`·`#line N "헤더"` 로 문장의 줄만 바꾸고 `@N` 앞에서 생성 파일 줄로 되돌린 꼴을 첫 지시문부터 마지막까지 한 덩어리로 옮긴다. 지시문 번호는 `@N` 처럼 두 판의 줄 차이만큼 옮기고(헤더를 가리키는 것은 그대로), 지시문의 파일 이름은 **대상 판이 쓰는 경로**로(자기 파일은 대상의 지시문이 이미 쓰는 경로, 그 밖에 원천 마운트 아래의 파일은 대상 마운트 아래로 — 판 경로만 다른 지시문은 변경이 아니라 hunk 도 미리보기도 없다: 미리보기에 `- #line N "<대상 경로>" + #line N "<원천 경로>"` 가 보이는 일은 없고, 후보 글의 경로는 늘 대상의 것이다), `@N` 바로 앞 지시문은 대상 생성 파일의 줄 + 1 로 맞춘다. 구역 안에 있던 대상의 `@N` 은 사라진다(지시문이 대신한다). `same` 으로 나오면 꼴은 옮겨졌으나 그 판 원본이 그 명령에 준 줄이 다른 것이다 — `recoder cmp` 의 줄 표로 원본 행을 보고 번호(앞 행의 줄)·헤더 경로를 손으로 맞춘다. 원본에 그 행이 아예 없으면 이 꼴의 자리가 아니다.
* `na … line-pin:@N` 은 줄 생성기가 그 글을 만들 수 없다는 뜻이다(구간이 꽉 찼는데 줄이 늘었다 — `#line` 구역은 지시문 수만큼 다음 `@N` 앞에 빈 줄이 있어야 한다). 본문 구조가 다른 판(조건·블록이 더 있거나 없는 판)의 글을 통째로 옮긴 후보도 여기에 걸린다 — 옮겨 온 `@N` 과 대상에 남은 `@N` 이 같은 줄을 다투는 것으로, 어차피 코드가 바뀌는 후보다(`#line` 과 무관한 정당한 거부).
* **디버그 스코프도 대상이다**: 코드·줄 표는 일치하는데 인라인 호출 줄(`DW_AT_call_line`)·호출 순서·선언 줄이 원본과 다른 함수(`recoder cmp <단위> -q --calls` 의 `MATCH <calls N …>`)도 이 단계의 대상이 되고, 다른 판에서 그 함수의 줄 표와 스코프가 모두 맞으면 그 줄 배치를 시험한다. 줄 행은 그대로(`rows 0→0`)이고 스코프 항목만 주는 후보는 `debug scopes (…): 1→0 in the function, 12→11 over the CU` 줄과 함께 `better`; 다른 함수의 스코프가 멀어지면 `! debug scopes farther from the original in: …` 와 함께 `mixed`.
* **`cause: … needs-definition`**(오류 묶음 아래 줄, `errors[].cause`): 옮긴 줄이 부르는 함수를 원천 판은 **다른 매개변수 목록**으로도 정의하는데(원천에서 더한 C++ 오버로드, `const` 로 바뀐 도우미) 대상에는 그 정의가 없다 — 컴파일러는 `invalid conversion from 'const T*' to 'T*'`·`no matching function` 만 말한다. 줄에 원천의 정의 위치(`x.src:86`), 대상에 있는 정의, 바뀌는 줄이 부르던 옛 이름(`…_p` 가 그 오버로드로 바뀐 경우)이 나온다. C++ 단위면 그 정의를 대상의 같은 이름 정의 머리 줄에 한 줄로 넣어 다시 시도한 결과(`definitions: N candidate(s) … tried again`, 후보 `…+def(이름)`)가 함께 나온다: 그 후보가 `better`/`mixed` 면 **정의를 옮기면 되는 변경**이다. 다만 정의의 줄(선언 줄·몸의 행)은 머리 줄 하나에 놓인 것이므로(`! with a definition of <원천> the destination did not have …`, 행 손실·`mixed` 로 보이기 쉽다) 원천이 준 줄 배치(`#line` 구역)대로 정의를 손으로 옮긴 뒤 crossport 를 다시 돌린다.
* `better` 는 행이 줄고, 행이 늘어난 함수가 없고, 원본 행 손실이 없는 것 — `--apply` 대상. `mixed` 는 다른 함수의 행이 늘었거나(`! more rows differ in: …`) 원본 행을 잃는 것 — 읽고 판단한다.
* 반영: `recoder apply-patch <대상> <폴더>/crossport.patch <함수> --note crossport-line:<원천>`(먼저 `--dry-run`) — 출력에 붙은 명령 그대로다. 폴더가 아니라 **diff** 를 넘기므로 같은 파일의 함수 여럿을 차례로 반영해도 앞의 반영이 되돌려지지 않는다. 코드가 그대로라 의미 검사 항목은 변하지 않는다. [apply-only]
* 후보가 없다는 것은 줄 표가 맞는 판이 아직 없다는 뜻이다 — 한 판에서 맞춘 뒤 다시 돌린다. 글이 두 판에서 같은데 한쪽만 다른 함수는 인라인된 헬퍼나 그 판 원본의 줄 배치가 원인이다.

## 결과 다루기
* 보고는 개선만, 반영은 하지 않는다. 각 항목에 사본 파일과 `recoder apply-patch <대상> <폴더> <함수> --note crossport:<원천>` 명령이 붙는다. [apply-only]
* 폴더에는 바뀐 파일이 **통째로**(지금 소스 + 그 후보 하나) 들어 있다. 같은 파일을 고치는 후보가 둘이면(`! … N candidates edit this file` 줄) 하나를 반영한 뒤 폴더째 다음 것을 반영하면 앞의 것이 되돌려진다 — 하나 반영하고 crossport 를 다시 돌리거나, 폴더 안의 `crossport.patch`(diff)를 apply-patch 에 넘긴다.
* 손으로 고친 수정본을 `apply-patch` 에 줄 때는 파일 이름이 원래 소스 파일 이름이어야 한다(`…/net.c.src`). 다른 이름(`net_v2.src`, `net.c.src.new`)이면 `--as net.c.src` 를 붙인다 — 안 붙이면 `name-mismatch` 로 거부하고 내용이 가장 비슷한 파일을 알려 준다(예전의 "Only garbage was found in the patch input").
* 먼저 `--dry-run` 을 붙여 전체 빌드·의미 검사 판정을 본다. `match` 로 나온 것부터, `better`(diff 만 줄어듦)는 변경 내용을 읽고 판단한다.
* 다른 판은 소스 개정이 다를 수 있다 — 글이 같다고 동작이 같은 것은 아니므로 의미 검사 결과를 확인한다. `risky` 는 자동 반영하지 않는다: 호출 수가 늘었거나, `moves away from the original: 함수 - 항목` 줄이 붙은 것(그 판의 원본에 있는 문자열·호출을 지움, 원본에 없는 전역을 만듦, 원본이 넘기는 상수 인자를 바꿈 — 다른 줄 수가 줄어도 개선이 아니다). 항목을 원본 디스어셈블과 대조해 원본이 정말 그 변경 쪽일 때만 손으로 반영한다. [behavior-check]
* 묶음(같은 소스를 쓰는 판)은 `recoder.toml` 의 `[families]`. 묶음 밖끼리는 `--all`.
