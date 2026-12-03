---
name: recoder-apply-workflow
description: 복원 중인 소스에 변경을 반영하는 유일한 절차(apply / apply-patch)와 반영 전 확인 사항 — 동작 불변, 진단 표기 금지, 순수식 가드. 소스를 고치려 할 때 읽는다.
---
# 반영 절차

**소스 반영은 `recoder apply` 또는 `recoder apply-patch` 로만 한다.** 편집기로 소스 폴더를 직접 고치지 않는다. [apply-only]
(직접 고치면 백업·의미 검사·되돌림이 빠지고, audit 의 백업 사슬이 끊겨 crossport 가 그 변경을 못 쓴다.)

```
recoder show  <대상> <함수> '<패턴@위치>'            # 변형 diff 만 보기
recoder apply <대상> <함수> '<패턴@위치>[+…]'        # 패턴 변형 반영
recoder apply-patch <대상> <patch|수정본|폴더> <함수> --dry-run   # 손 수정: 먼저 판정만
recoder apply-patch <대상> <patch|수정본|폴더> <함수> --note '<무엇을 왜>'
```
두 명령이 하는 일: 진단 표기 검사 → 사본 전체 빌드(전·후) → lint 의미 검사 → 백업(`<backups>/<대상>_<시각>`) → 반영 → 실제 폴더에서 빌드 스크립트 재확인(일치 수가 줄면 되돌림) → attempts 기록.

## 반영 전에 확인할 것
* **동작 불변** — 원본과 같은 동작이어야 한다. 의미 검사가 "일치하지 않은 채 의미 집합이 원본에서 멀어지는 함수"를 내면 반영하지 않는다. 의미 집합에는 호출 인자·반환값의 **출처**도 들어간다(`argument source`·`return value source`·`return value undefined`): 원본이 넘기던 상수 자리에 변수를 넘기거나, 원본이 값 없이 돌아가는 경로에 `return 0;` 을 넣는 수정은 바이트가 가까워져도 거부된다. 호출 수가 느는 변형(risky)도 마찬가지. `--force` 는 원본 근거(문자열·상수가 원본에 실제로 있음)를 확인했을 때만. [behavior-check]
* **진단 표기 금지** — `__builtin_expect`, `--param builtin-expect-probability` 같은 진단용 표기는 작업 폴더 사본에서만 쓴다. 반영 경로는 이런 표기가 새로 들어간 변경을 거부하고(`diag-rejected`), `--force` 로도 통과하지 않는다. 진단으로 원인을 찾았으면 그 확률을 내는 **자연 소스 형태**로 바꿔서 반영한다. [no-diag-markers]
* **순수식 가드만** — 중복 가드·죽은 가드(코드에 안 남고 예측 확률만 바꾸는 형태)는 호출·대입·증감이 없는 순수 비교·논리식만 복제한다. 부작용 있는 식을 복제하면 동작이 바뀐다. [pure-guards]
* 일치했더라도 형태가 추정이면(죽은 가드, 자리표시 변수) 근거를 `--note` 에 남긴다 — `recoder prov <대상>` 에 bytes-only 로 표시된다. 보고서 산문에만 적은 추정은 분류에 들어가지 않는다(mention): 함수 안 주석이나 반영 기록, 아니면 문서의 그 함수 태그 줄에 적는다.

## 반영 뒤
`recoder scan <대상>` 으로 functions 표를 갱신하고, 같은 함수가 다른 판에 있으면 `recoder crossport <대상> --func <함수>`.
