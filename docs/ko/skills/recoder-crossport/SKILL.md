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
```
변경의 출처: `backups` = 원천의 백업 사슬(apply·apply-patch 가 남긴 백업)에서 함수 글이 바뀐 구간 + attempts 의 반영 기록, `current` = 원천에서 지금 일치인 함수 글과 대상의 불일치 함수 글의 차이. 기본은 둘 다.
옮기는 방법: 변경을 줄 묶음으로 나눠 **앞뒤 줄까지 같은 자리에만** 넣는다(함수 머리는 안 건드림). `keep` = 대상의 줄 수·`@N` 줄 고정 유지, `lines` = 원천의 줄 나눔, `pin` = 원천의 줄과 `@N` 을 가져오되 `@N` 을 두 판의 줄 번호 차이만큼 옮김.
헬퍼: 함수가 부르는 static·inline 헬퍼(자기 행이 없는 것)의 변경도 함께 옮겨 호출자로 채점한다 — 손으로 헬퍼를 통째로 옮기기 전에 먼저 돌려 본다. 후보 이름 `함수/h1.keep+헬퍼/all6.pin` 은 묶음(bundle).
"지금 일치"는 현재 소스를 컴파일해 판정한다(functions 표는 마지막 `scan` 때의 것 — 그 뒤에 맞춘 함수와 그 헬퍼의 변경도 원천이 된다). 표와 다르면 `… changed between match and no match since the last scan` 줄이 나온다.

## 출력 읽기
```
result: better=105 na=64 same=62 worse=63
  not applicable 64 (not compiled): missing-identifier 27 (rx_main 25, …), drops-local 18 (name 18), missing-member 12 (opened 3, …)
  compile errors 3: type 2, syntax 1
  app_v2   net_open   ← app_v1   [current net_open/h1.keep+set_params/all6.pin] match  CU 69→70 diff 49→0 num -1 line +0 better
  app_v3   net_open   ← app_v1   no improvement (na=6 same=7 worse=19); missing-member 4 (opened 1, …)
```
* `na` 는 컴파일하지 않고 거른 후보다: 대상 판에 그 이름(함수·전역·매크로·구조체 멤버)이 없거나, 지역 변수 선언이 따라오지 않거나, 중괄호·`@N` 이 맞지 않는다. **사유의 이름이 그 판에 정말 없는지**(다른 이름으로 있는지)를 보고, 있으면 그 이름으로 바꿔 손으로 옮긴다.
* `no improvement` 줄은 그 판에 옮길 것이 없다는 뜻이 아니라 **글 그대로는 안 된다**는 뜻이다 — 사유가 `missing-*` 뿐이면 판 고유 차이, `worse` 만 있으면 그 판은 다른 꼴이 맞는 것.
* `line +1` 로 나온 match 는 코드는 맞고 줄 표 한 곳이 다른 것 — 반영한 뒤 그 판의 원본 줄 표에 맞춰 줄 나눔만 손본다.
* `--no-check`(전부 컴파일), `--no-helpers`, `--depth 0`(조합 끔)은 결과가 이상할 때 비교용.

## 결과 다루기
* 보고는 개선만, 반영은 하지 않는다. 각 항목에 사본 파일과 `recoder apply-patch <대상> <폴더> <함수> --note crossport:<원천>` 명령이 붙는다. [apply-only]
* 먼저 `--dry-run` 을 붙여 전체 빌드·의미 검사 판정을 본다. `match` 로 나온 것부터, `better`(diff 만 줄어듦)는 변경 내용을 읽고 판단한다.
* 다른 판은 소스 개정이 다를 수 있다 — 글이 같다고 동작이 같은 것은 아니므로 의미 검사 결과를 확인한다. `risky` 는 자동 반영하지 않는다: 호출 수가 늘었거나, `moves away from the original: 함수 - 항목` 줄이 붙은 것(그 판의 원본에 있는 문자열·호출을 지움, 원본에 없는 전역을 만듦, 원본이 넘기는 상수 인자를 바꿈 — 다른 줄 수가 줄어도 개선이 아니다). 항목을 원본 디스어셈블과 대조해 원본이 정말 그 변경 쪽일 때만 손으로 반영한다. [behavior-check]
* 묶음(같은 소스를 쓰는 판)은 `recoder.toml` 의 `[families]`. 묶음 밖끼리는 `--all`.
