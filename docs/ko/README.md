# ReCoder — 바이트 일치 재빌드 검증·탐색 도구

원본 바이너리와 **같은 바이트**가 나오는 소스를 복원하는 작업을 돕는다. 디컴파일러가 아니다 — 원본 바이너리, 복원 중인 소스,
(정확한) 컴파일러는 사용자가 준비하고, ReCoder 는 ① 어디가 아직 다른지 함수 단위로 정확히 알려 주고 ② GCC 출력이 달라지는 소스 변형을
자동으로 시험하고 ③ 반영할 때마다 검사 문(전체 빌드·의미 검사·백업·되돌림)을 거치게 한다.

## 범위
* 지원: **ARM 32비트 ELF**(ARM/Thumb-2, 리틀 엔디언; `.o`·`.ko`·공유 객체·실행 파일, PIC/비 PIC), **GCC 4.6 ~ 5** 가 만든 코드(C/C++).
  툴체인은 로컬·Docker·Wine(Windows 용 크로스 컴파일러) 플러그인으로 돌린다. 리눅스, Python 3.11 이상.
* 비지원: 다른 아키텍처(AArch64·x86·MIPS·RISC-V), 빅 엔디언, 다른 컴파일러(Clang·armcc·IAR·MSVC)와 범위 밖 GCC 판, LTO 빌드,
  ELF 가 아닌 형식, 심볼 표가 없는 원본, Windows·macOS 호스트. 소스를 자동으로 만들어 주지 않는다(사용자가 쓴 소스의 *변형*을 찾는다).

## 설치·실행
```sh
pip install .                                          # `recoder` 명령 설치(capstone, pyelftools 필요)
PYTHONPATH=/path/to/ReCoder python -m recoder --help    # 설치 없이
PYTHONPATH=/path/to/ReCoder python -m recoder selftest  # 프로젝트 없이: 예제(examples/demo) 사본에서 자체 테스트
```
따라 해 볼 수 있는 완결된 예제 프로젝트(원본 바이너리·미완성 소스·설정·단계별 안내)는 [../../examples/demo](../../examples/demo/README.md)(영어)에 있다.
호스트에 GNU binutils(`readelf`, `nm`, ARM 크로스 `ld`)와 프로젝트의 컴파일러(또는 Docker 이미지)가 있어야 한다.

## 프로젝트 준비
0. `recoder env detect <원본>` — 원본이 남긴 흔적에서 컴파일러 판·옵션·경로·링크 조건을 뽑는다(항목마다 certain / inferred / unknown 과 근거).
   `recoder env dockerfile <원본>` 은 그 결과로 크로스 툴체인 Dockerfile 초안을 낸다.
1. 프로젝트 루트에 `recoder.toml` 을 둔다([config.md](config.md)). 프로젝트 고유 값(경로·툴체인·대상·빌드 방법·규칙)은 모두 여기에 적는다.
2. `recoder init` — 상태 DB 를 만들고 패턴 지식(`recoder/knowledge/*.toml`)을 넣는다.
3. `recoder status --all` — 모든 보고 단위를 작업 폴더 사본에서 빌드해 SHA·함수 등급 기준선을 기록한다.
4. `recoder scan <대상>` — 단일 CU 컴파일로 함수별 상태(functions 표)를 채운다.
5. `recoder env verify <대상>` — 설정한 툴체인이 원본과 같은 `.comment`·producer·속성을 내는지 확인한다.

## 작업 흐름
```
recoder todo <대상>                     불일치 함수 목록
recoder fn <대상> <함수>                상태·시도 이력·관련 지식
recoder lint <대상> [함수]              바이트가 안 맞는 함수의 '동작' 차이 후보(문자열·호출·상수·전역·로그 줄)
recoder run <대상> [함수…]              패턴 변형 탐색(병렬 컴파일·채점) → 개선 후보
recoder show / apply <대상> <함수> <변형>   변형 보기 / 검사 문을 거쳐 반영
recoder apply-patch <대상> <patch|파일|폴더> [함수] [--dry-run]   손으로 고친 것을 같은 문으로 반영
recoder probe <대상> <함수>             분기 확률 진단(사본에서만) + 자연형 후보
recoder crossport [원천…]               한 대상에서 맞춘 변경을 같은 묶음의 다른 대상에 시험
recoder status [--all]                  전체 기준선 갱신·나빠짐 경고
recoder audit / prov                    반영 이력 재검사 / 출처 표시(confirmed·bytes-only·unverified)
```
명령마다 `--json`(JSON 문서 하나) 과 근거·한계 줄(`Evidence:` / `Limitations:`)이 붙는다. 명령 출력은 영어다. 요약은 [commands.md](commands.md), 전체 목록과 입출력 계약은 [../commands.md](../commands.md).

## 소스 배치
* 기본 배치(`layout = "src"`): `<소스>/<대상>/src/` 에 편집본을 두고(줄 고정 표시 `@N` 이 든 `.src` 포함), 생성물은 `dest` 규칙이 정한 폴더로 간다.
* flat 배치(`layout = "flat"`): 소스가 대상 폴더에 바로 있다.
* `.src` 파일의 `@N` 줄은 "다음 내용이 생성물의 N번째 줄에 온다"는 표시다 — 디버그 정보의 줄 번호를 원본에 맞춘다(linepad 방식은 config.md).
  그래서 `.src` 의 줄 번호와 컴파일러가 세는 줄 번호는 다르다. 도구가 대는 줄(probe 의 `L<n>`·`--dump` 의 `line`, lint 의 로그 줄 번호, crossport·run 의 `rows`)은 모두
  컴파일러가 세는 줄이고, probe 는 `.src` 줄이 다르면 `(src N)` 을 함께 적는다(manual.md 9장 "줄 번호").

## 판정 등급(fcmp)
`match` 바이트 일치(재배치 자리는 가리킨 대상이 같아야 함) · `align` 정렬 nop·리터럴 풀 패딩만 다름 · `diff` 명령이 다름 ·
`missing` 원본에만 있음 · `extra` 재빌드에만 있음 · `renum` 클론 번호만 다름 · `foreign` 약한 심볼의 다른 CU 사본.

**등급이 match 여도 디버그 정보까지 같은 것은 아니다.** 줄 표(`line`·`rows`)에 더해, 원본에 함수의 디버그 정보가 있으면 `.debug_info` 의 함수별 스코프 트리 —
인라인 호출 자리(피호출 함수·호출 줄 `DW_AT_call_line`·순서·겹침), 렉시컬 블록, 선언 줄, 범위 — 도 견준다: `status` 의 `calls F/N`·`blk/d/x` 칸, `cmp <단위> -q --calls`(바이트가 같은 함수는 호출 자리를 시작 오프셋으로 짝지어 그 호출의 원본 줄을 내고 그 짝으로 센다; `--sites` 는 양쪽 전체 표), 스택 틀(`cmp --frames`: 틀 크기 원본/재빌드와 다른 오프셋으로 짝지어지는 칸 수 — `variants` 칸의 `frame`·`slots`), switch 의 case 몸통 순서는 `cmp <단위> <함수> --cases`(점프 표)
([commands.md](commands.md) "디버그 스코프 읽는 법").

## 금지어 검사(공개 전 점검)
```
recoder scrub-list <원본 바이너리 폴더> -o words.txt --common /usr/include --add i:회사이름
recoder scrub-check <공개할 폴더> --words words.txt
```
목록은 비공개 자료에서 만든 것이므로 저장소에 넣지 않는다. 원본에도 들어 있지만 그 자체로 공개된 이름(툴체인 런타임 심볼, 배포판 패키지 판 조각,
공개 제품명)은 `recoder/knowledge/scrub_allow.toml` 에 사유와 함께 적혀 있어 "allowed" 로 따로 보고된다(건수에 넣지 않음).

## 문서
* [config.md](config.md) — `recoder.toml` 키 설명
* [commands.md](commands.md) — 명령 요약, [../commands.md](../commands.md) — 명령 목록·입출력 계약(자동 생성, 영어)
* [manual.md](manual.md) — 자세한 설명서(환경 파악, 채점·판정, 비교기, lint, probe, crossport, 패턴 추가)
* [skills/](skills/) — 작업 절차와 규칙을 작업 단위로 묶은 문서(에이전트용 스킬 문서로도 쓸 수 있다)

## 테스트
`recoder selftest` = 패키지 일반 테스트 + 공개 테스트(패키지에 든 작은 fixture, 예제 프로젝트 끝까지, MCP 서버) + 설정의 `[tests] dir` 에 있는
프로젝트 테스트. 공개 fixture 는 이 저장소에서 직접 쓴 소스로 만든 것이고(`examples/demo/regen.sh`), 프로젝트의 실제 `.o` 로 도는 회귀 테스트는
프로젝트 쪽에 둔다. 에이전트용 MCP 서버(`recoder mcp`)는 [manual.md](manual.md) 13절.
