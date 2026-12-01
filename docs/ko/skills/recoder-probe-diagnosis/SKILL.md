---
name: recoder-probe-diagnosis
description: 분기 확률 진단(recoder probe) 사용법과 결과 읽는 법 — 어느 분기를 몇 % 로 보면 일치하는지, 그 확률을 내는 자연 소스 형태 찾기. 블록 배치·분기 방향만 다른 함수가 정체됐을 때 읽는다.
---
# probe — 분기 확률 진단

증상: 명령은 거의 같은데 블록 순서·분기 방향·조기 return 위치·fnsplit(.part) 여부가 다르다. 원인은 대개 컴파일러가 분기에 매긴 **예측 확률**이다.

```
recoder probe <대상> <함수> [-j 24] [--top 8]        # 분기마다 __builtin_expect + 확률 훑기 → 자연형 후보 시험
recoder probe <대상> <함수> --dump                    # + fnsplit / ipa-inline / IRA / 예측(profile_estimate) 덤프 요약
recoder probe <대상> <함수> --dump-only               # 덤프 요약만(빠름)
recoder probe <대상> <함수> --branch 4 --probs 76,78,80,82   # 특정 분기·확률만
recoder probe <대상> <함수> --combos 400              # 두 분기 조합 단계의 컴파일 수 한도(기본: 한 분기 훑기 횟수, 64~240; 0 = 건너뜀)
```
하는 일(전부 작업 폴더 사본에서): ① 조건 분기(if/while/for 조건, `&&` `||` 피연산자) 찾기 ② 분기 하나에 `__builtin_expect(!!(조건), 0|1)` 를 넣고 `--param builtin-expect-probability=N` 을 훑어 그 CU 만 컴파일·fcmp ③ 좋아진 분기는 최선 확률 둘레를 1~2 % 간격으로 다시 ④ 일치가 안 나오면 두 분기 조합 — 방향은 분기마다 따로(참 N % 또는 100−N %), N 은 훑는 값 전부; 한 분기씩의 결과로 순서를 매겨 한도까지, 일치에서 멈춤 ⑤ 진단 표기 없는 자연형 후보(기존 패턴의 가드·반환·비교·switch 계열 + 중첩 중복 가드 + 죽은 부정 가드) 채점.

## 결과 읽기
* `#4 L133 (src 141) if fd == -1 → match diff 0 (p=20%)` — 4번 분기의 조건이 **참일 확률을 20 %** 로 보면 일치한다. `[p:diff …]` 는 확률별 diff 줄 수(M = 일치).
* 줄 번호는 하나의 좌표계다: `L133` 은 **컴파일러가 세는 줄**(생성 파일의 줄에 `#line` 을 적용한 것 — `--dump` 의 `bb … line 133`, `__LINE__`, 줄 표, 곧 원본의 줄 번호와 같은 수), `(src 141)` 은 고칠 파일(`@N` 줄 고정이 든 `.src`)에서의 줄이고 둘이 같으면 생략된다. `#line` 이 다른 파일을 가리키면 `파일:줄` 로 나온다. 자연형 후보 이름 끝의 `#L133` 도 같은 줄이다. 분기와 bb 를 짝지을 때는 이 `L` 과 `--dump` 의 `line` 을 맞춘다(`.src` 줄 번호로 맞추지 않는다).
* `two-branch combination: #0 L57 (src 61) … true 51~63% + #1 L58 (src 62) … true 37~49% -> match` / `markers #0=1, #1=0 at hit rate N=51~63` — 분기 하나로는 안 되고 **둘을 함께** 그 확률로 보면 일치한다. 두 분기가 반대쪽으로 기울 수 있다(한쪽 60 %, 다른 쪽 40 %): 블록 이동·투기 실행 문턱처럼 **두 확률의 곱**으로 정해지는 판정이 이런 꼴이다. 바로 위 `N of M settings compiled` 에 `limit …` 이 붙었으면 한도에 걸려 다 보지 못한 것 — `--combos` 로 늘린다. 조합이 최선이면 힌트도 두 분기 각각에 나온다(두 창을 함께 맞춰야 한다).
* `prediction for the current source (bb 7): true 3.8% <- opcode values nonequal 28%, call 71%, negative return 4%` — 컴파일러가 지금 소스에 매긴 확률과 그 근거 휴리스틱. 목표 확률과의 차이가 고칠 방향이다. 그 분기 줄(`L`)에 조건을 둔 bb 의 예측이다 — 줄 생성기가 합친 줄처럼 한 줄에 조건이 여럿이면 여러 줄이 나오고 힌트는 나오지 않는다.
* `prediction-combination hints` — 지금 휴리스틱에서 하나를 빼거나/더하거나/바꿔 목표 창에 드는 조합(이 CU 덤프에서 실제로 관측된 값만 씀). 예: 비교가 0 과의 비교면 opcode 휴리스틱이 없어진다, 실패 경로의 반환값이 음수 상수가 아니면 negative return 이 없어진다, 경로에 호출이 생기면 call 이 붙는다.
* 첫 줄의 `probabilities …` 가 훑은 값이다. `… + the compiler's own setting (patched copy of the compiler proper …)` 면 `--param` 이 없는 컴파일러(GCC 4.9 앞)를 **컴파일러 본체의 진단용 사본**으로 훑은 것 — `[p:diff …]` 의 `0`·`100` 칸은 컴파일러 자체 `__builtin_expect`(0.04 %·99.96 %)이고 나머지는 훑은 확률이다. `fixed (no --param in this GCC)` 면 `1`·`99` 두 칸뿐이고, 바로 아래 `!` 줄이 까닭과 설정(`caps.expect_patch`)을 알려 준다 — 이때는 확률 창이 없어 조합 힌트가 나오지 않는다.
* `! control: without any marker the function changes with the hit rate (90:38 …)` — 표기를 넣지 않아도 적중률에 따라 함수가 달라진다: 함수 안에 이미 `__builtin_expect`(매크로·인라인된 헤더 코드)가 있다. 아래 표는 그 값과 견줘 읽는다.
* 판정: 분기 확률이 원인(진단 표기로 일치) / 부분(줄지만 다른 원인이 겹침) / 확률이 아님(식 구조·자료형·인라인·레지스터 할당을 볼 것 — `--dump` 의 inline·IRA 요약).
* 자연형 후보가 match 로 나오면 출력된 명령(`recoder apply …` 또는 `recoder apply-patch …`)으로 반영한다.

## 규칙
* 진단 표기(`__builtin_expect`, `--param`)는 사본에만 있다. 진단 결과를 그대로 소스에 넣지 않는다 — 반영 경로가 거부한다. [no-diag-markers]
* 자연형으로 중복·죽은 가드를 쓸 때는 순수식만. [pure-guards]
* 자연형을 못 찾은 채 근거 있는 가설이 정해진 횟수만큼 실패하면 probe 결과(분기, 확률, 지금 예측)를 프로젝트의 검토 문서(`review_doc`)에 적고 넘어간다. [ten-failures]

## 한계
확률 N 은 컴파일 한 번에 하나다 — 두 분기 조합에서 각 분기는 N % 또는 100−N % 이고, 50 % 에서 떨어진 정도가 서로 다른 조합(60 % 와 85 %)은 못 본다. 조합은 분기 둘까지다. `--param builtin-expect-probability` 가 없는 컴파일러(GCC 4.9 앞)는 툴체인에 `caps.expect_patch`(컴파일러 본체 `cc1`·`cc1plus` 경로)가 있어야 중간 확률을 훑는다 — 없으면 컴파일러 자체 설정 둘(1 %·99 % 로 표시)만 본다. 진단용 사본도 진단 표기와 같다: 작업 폴더에만 있고, 그것으로 찾은 확률은 자연 소스 형태로 내야 한다. 여러 줄에 걸친 조건·삼항·switch 는 진단 대상이 아니다.
