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
```
변경의 출처: `backups` = 원천의 백업 사슬(apply·apply-patch 가 남긴 백업)에서 함수 글이 바뀐 구간 + attempts 의 반영 기록, `current` = 원천에서 지금 일치인 함수 글과 대상의 불일치 함수 글의 차이. 기본은 둘 다.
옮기는 방법: 변경을 줄 묶음으로 나눠 **앞뒤 줄까지 같은 자리에만** 넣는다(함수 머리는 안 건드림). `keep` = 대상의 줄 수·`@N` 줄 고정 유지, `lines` = 원천의 줄 나눔.

## 결과 다루기
* 보고는 개선만, 반영은 하지 않는다. 각 항목에 사본 파일과 `recoder apply-patch <대상> <폴더> <함수> --note crossport:<원천>` 명령이 붙는다. [apply-only]
* 먼저 `--dry-run` 을 붙여 전체 빌드·의미 검사 판정을 본다. `match` 로 나온 것부터, `better`(diff 만 줄어듦)는 변경 내용을 읽고 판단한다.
* 다른 판은 소스 개정이 다를 수 있다 — 글이 같다고 동작이 같은 것은 아니므로 의미 검사 결과를 확인한다. `risky`(호출 수 증가)는 자동 반영하지 않는다. [behavior-check]
* 묶음(같은 소스를 쓰는 판)은 `recoder.toml` 의 `[families]`. 묶음 밖끼리는 `--all`.
