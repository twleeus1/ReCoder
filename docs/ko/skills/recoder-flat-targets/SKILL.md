---
name: recoder-flat-targets
description: 디버그 정보가 없는 원본, flat 배치(소스가 대상 폴더에 바로 있음), Wine 으로 돌리는 Windows 용 크로스 컴파일러 대상을 다루는 법 — 폴더 배치, 줄 고정(.src), 채점 범위의 차이. 이런 대상을 scan/run/probe/apply 할 때 읽는다.
---
# flat 배치 · 디버그 정보 없는 대상 · Wine 툴체인

원본이 Windows 에서 크로스 컴파일된 경우(`recoder env detect` 의 `host.os = Windows` — DWARF 의 작업 폴더가 `X:\…` 꼴)에는 같은 판의
리눅스용 컴파일러가 아니라 **그 Windows 용 실행 파일**을 Wine 으로 돌려야 같은 코드가 나오는 일이 많다(예: SysGCC 같은 Windows 용 GCC 배포판).
`recoder.toml` 의 `[toolchain.<이름>] kind = "wine"`(Docker 이미지 안 Wine) 또는 `kind = "script"`(이미 있는 래퍼)로 등록한다.

| 예시 대상 | 원본 | 소스 | 컴파일 |
|---|---|---|---|
| `app` | app.elf(실행 파일, 디버그 정보 없음) | `<소스>/app/*.src`(→ linepad 로 `.cpp` 생성, `@N` 줄 고정) + 직접 `.cpp`/`.h` | `g++ -O2 -ffunction-sections -w` |
| `libnet` | libnet.so | `<소스>/libnet/*.cpp` 직접 편집 | `g++ -O2 -fPIC -ffunction-sections -w` |

```
recoder scan app libnet
recoder todo app ; recoder fn app Parser::next_token
recoder run app send_reply ; recoder probe libnet net_rotate --dump
recoder apply-patch app <수정한 Main.src> main --dry-run
```
* 공유 Wine 접두사와 툴체인 폴더는 **읽기만** — 고치지 않는다.
* `X.src` 가 있으면 그것이 원본이고 `X.cpp` 는 생성물이다. 고칠 때는 `.src` 를 고친다(`@N` 줄은 그대로 둔다). 어느 쪽이든 반영은 apply-patch 로. [apply-only]
* 클래스 멤버 함수는 `Class::method` 로 찾는다(`cxxnames = true`; 짧은 이름이 하나뿐이면 짧게도 된다).
* 채점 범위(`features`): 원본에 디버그 정보가 없으면 **줄 표 비교가 없고**(line 지표 0), 번호 심볼 대신 **.o 안 함수 순서**를 num 지표로 쓴다(`numgap = "order"`). CU별 누락 함수는 scan 이 못 보고 `recoder status` 가 주소 범위로 추정한다. 약한 심볼(인라인·템플릿)은 다른 CU 사본이 일치하면 foreign.
* GCC 4.6 에는 `--param builtin-expect-probability` 가 없다 → 툴체인에 `caps.expect_patch`(컴파일러 본체 `cc1.exe`·`cc1plus.exe` 경로)를 적어 두면 probe 가 적중률만 바꾼 진단용 사본으로 중간 확률을 훑고, 없으면 컴파일러 자체 설정 둘만 본다(출력의 `!` 줄이 알려 준다). 진단 표기도 진단용 사본도 작업 폴더에만. [no-diag-markers]
* 대상의 `flags` 는 전체 빌드 스크립트의 옵션과 같아야 한다 — scan 의 CU별 일치 수가 전체 빌드의 수치와 다르면 옵션이 어긋난 것이다. `recoder env verify <대상>` 으로 `.comment`·속성을 대조해 본다.
