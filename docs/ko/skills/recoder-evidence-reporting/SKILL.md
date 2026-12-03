---
name: recoder-evidence-reporting
description: recoder 출력의 근거(evidence)·한계(limitations)·JSON 계약, 상태 스냅샷(export/import), 계약 문서(contracts) — 결과를 보고하거나 다른 도구·에이전트에 넘길 때 읽는다.
---
# 근거·한계와 재현성

* 모든 판정·보고 명령은 글 출력 끝에 `Evidence:` / `Limitations:` 줄을 붙인다(`--no-evidence` 로 생략). 보고서에 수치를 쓸 때는 이 두 줄의 내용(어떤 비교로 판정했는지, 무엇을 가렸거나 근사했는지)을 함께 옮긴다.
* `--json` 을 붙이면 JSON 문서 하나만 나온다: `{schema, command, argv, target, ok, exit, result{…, text[]}, evidence[{kind, what, …}], limitations[{kind, what, …}], versions}`. 스크립트·다른 에이전트에는 이 형식으로 넘긴다. 명령별 result 키는 `recoder contracts`(docs/commands.md).
* 근거 kind: bytes(바이트·항목 비교) · symbol(재배치 대상) · build(빌드·SHA) · semantic(lint) · record(DB 기록 — 다시 컴파일한 것이 아님) · source(소스 글) · diag(진단 사본 실험). 한계 kind: masked(미확인 가림 수) · approx · coverage · toolchain.
* `record` 근거뿐인 수치(todo, fn)는 마지막 scan 시점의 것이다 — 보고 전에 `recoder scan` 또는 `recoder status --all` 로 갱신한다.
* "일치"라고 쓸 수 있는 것은 fcmp 의 match/align 과 SHA 일치뿐이다. 형태가 추정인 일치는 `recoder prov` 의 bytes-only 로 구분해 적는다. 동작 차이 후보가 남았으면(`recoder lint`) 같이 적는다. [behavior-check] 값 출처 항목(`argument source`·`return value source`·`return value undefined`)은 출처의 *종류*가 다르다는 후보다 — 원본 디스어셈블리의 그 호출·반환 자리를 확인한 뒤 "동작 차이"(값이 다름)인지 "코드 꼴 차"(조회표 ↔ 계산처럼 값은 같음)인지 구분해 적는다.
* 빌드 환경을 적을 때는 `recoder env detect <원본>` 의 항목별 확신(certain / inferred / unknown)을 그대로 옮긴다 — inferred 를 확정처럼 쓰지 않는다.

## 스냅샷
```
recoder export [대상…] -o snap.json.gz      # functions·attempts·status·probes·patterns + 소스 해시 + 도구·툴체인 판
recoder import snap.json.gz [--dry-run] [--replace]
```
라운드 시작·끝에 내보내 두면 수치가 어느 소스·어느 도구 판의 것인지 나중에 재현할 수 있다. 가져올 때 소스 해시나 도구 판이 다르면 경고가 나온다. 컴파일 캐시·백업 폴더는 담기지 않는다.

## 계약 문서
명령을 추가·변경하면 `contracts.py` 의 표를 고치고 `recoder contracts --write` 로 docs/commands.md 를 다시 만든다(`recoder selftest` 가 최신인지 본다).
