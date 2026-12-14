---
name: recoder-round-loop
description: 바이트 일치 복원 라운드의 표준 순서 — 기준선 확인, 대상 고르기, 탐색·진단·이식, 반영, 다시 기준선. 라운드를 시작하거나 다음 할 일을 정할 때 읽는다.
---
# 복원 라운드 순서

0. **환경 확인(처음 한 번)** — `recoder env detect <원본>` 으로 컴파일러·옵션·링크 조건을 뽑고, 설정을 만든 뒤 `recoder env verify <대상>` 으로 툴체인이 원본과 같은 `.comment`·producer·속성을 내는지 본다. 컴파일러가 다르면 그 뒤의 모든 탐색이 헛돈다.
1. **기준선** — `recoder status` 로 마지막 기록을 본다. 라운드 처음과 끝에는 `recoder status --all` (모든 보고 단위를 사본에서 빌드). 경고(종료 코드 2)가 나오면 먼저 그 원인을 본다. 이미 원본과 같아진 단위(`done`)의 SHA 일치는 항상 유지돼야 한다.
2. **대상·함수 고르기** — `recoder todo <대상>` (diff 줄 수 작은 것부터), `recoder fn <대상> <함수>` 로 시도 이력·관련 지식·검토 문서 줄 확인. 소스가 바뀐 뒤에는 `recoder scan <대상>`.
   함수가 얼마나 먼지는 `recoder cmp <단위> <함수> -d` 의 `dN btN [poolN]` 으로 본다: `d` = 다른 명령 수, `bt` = **분기 대상이 다른 곳 수**, `pool` = 풀 칸이 다른 리터럴 적재 수.
   **`d` 가 0 이거나 작다고 "정렬·앵커만 다름"으로 적지 않는다** — `bt` 가 0 이 아니면 명령이 같은 블록들이 다른 순서로 놓인 것이고(`blocks of equal instructions are in another order`),
   블록 배치를 맞춰야 한다. 정렬만 다른 것은 등급이 `align`(`d0 bt0`)인 함수뿐이다.
   **일치(MATCH)·줄 행 일치여도 끝이 아니다 — 디버그 스코프를 본다**: `recoder status` 의 `calls F/N`·`blk/d/x` 칸, `recoder cmp <단위> -q --calls`. `.debug_info` 의 인라인 호출 줄
   (`DW_AT_call_line`: g++ 4.9 는 호출의 닫는 `)` 줄, C 는 함수 이름 줄)·호출 순서·렉시컬 블록·선언 줄은 줄 표에 안 나오고 바이트를 바꾼다. `<calls N (line)>` 은 원본 줄 ↔ 재빌드 줄을
   읽어 줄 고정·빈 줄·문장 합치기/나누기로, `<calls N (order)>` 는 **선언 스코프**로 맞춘다 — 항목은 주소 순서인데 변수를 선언하는 `{ }` 가 그 안의 인라인 호출을 한 묶음으로 만든다: 원본에서 한 블록의 호출들이 붙어 있으면
   그 블록 안에 변수 선언을 두고(함수 머리의 선언을 블록 안으로), 재빌드에서만 붙어 있으면 안쪽 선언을 함수 스코프로 올린다(코드·줄 행은 그대로 — `variants` 판정 `scopes-only`), `<blocks N>` 이 재빌드에만 있으면(`-g1`) 원형 없는 함수 호출(암시적 선언)부터 의심해 헤더에 원형을 더한다(기존 줄 끝에 — 줄 수 불변).
   **바이트가 같은 함수는 `--calls` 가 호출 자리를 시작 오프셋으로 짝지어 준다**: `call line <피호출> +0x<오프셋>  original L | rebuilt L` 의 원본 줄 L 에 그 호출을 두면 된다(순서로 짝지은 줄이 아니다).
   머리 줄이 `every call line is the original's, only the order of the entries differs` 면 줄은 다 맞고 선언 스코프만 남은 것이다. 한 함수의 양쪽 호출 자리 전체(순번·오프셋·겹침·줄)는
   `recoder cmp <단위> <함수> --sites`(세부도 자르지 않는다). call_line·블록·DIE 열을 뽑는 스크립트(readelf -wi 파서)를 따로 만들지 않는다. 읽는 법: docs/ko/commands.md "디버그 스코프 읽는 법".
   **switch 가 있는 함수는 `recoder cmp <단위> <함수> --cases` 를 먼저 본다**: 점프 표의 case 값 → 몸통(시작 오프셋·줄·상수·호출)과 case 몸통의 소스 순서(원본 | 재빌드). `SOURCE ORDER differs` 면
   case 몸통을 원본 순서로 다시 쓴다 — 몸통이 제 case 에 있고 call_line 열이 맞아 보여도 소스 순서와 배치가 함께 뒤집혀 있을 수 있다(점프 표 대상의 상수를 손으로 대조하지 않는다).
   `original only`/`rebuilt only` 는 한쪽에만 있는 표(다른 쪽은 비교 사슬 — 인라인·case 수가 다르다는 단서).
   `CONTENT` 는 case 라벨이 맞바뀐 것(동작 차이). 줄 표 없는 대상은 내용 짝과 배치 순서만 나온다. `recoder cmp <단위> -q --cases` 는 단위 전체에서 표가 다른 함수를 짚는다. 읽는 법: docs/ko/commands.md "점프 표 읽는 법".
   **지역을 건드리는 명령이 줄줄이 다르면 `recoder cmp <단위> <함수> --frames` 로 틀부터 본다**: `[frame 444/404]` 처럼 틀 크기(프롤로그 `sub sp`)가 다르면 재빌드에 지역·임시가 하나 더 있거나 덜 있는 것(차 = 그 크기),
   `[frame 1180 slots 21/140]` 처럼 틀은 같고 칸만 다르면 같은 지역이 다른 순서로 놓인 것 — 선언 순서, switch 의 case 몸통 순서, if 의 두 갈래 순서를 원본 칸 배치(`sp+360 → sp+528`)에 맞춘다.
   틀·칸을 뽑는 스크립트(sub sp 대조·sp 칸 짝 맞추기)를 따로 만들지 않는다. `variants` 표의 칸에도 같은 `frame`·`slots` 가 붙으므로 d 가 아니라 틀·칸이 원본과 같아지는 변형을 고를 수 있다(읽는 법: docs/ko/commands.md "스택 틀 읽는 법").
3. **싼 것부터 자동으로**
   - `recoder crossport <원천>` — 다른 판에서 이미 맞춘 형태가 있으면 그대로 옮겨 본다(가장 싸다).
   - `recoder run <대상> <함수>` — 알려진 패턴 변형 전부.
   - `recoder probe <대상> <함수>` — 블록 배치·분기 방향이 다르면(`bt` 가 0 이 아닌 함수 포함) 분기 확률 진단.
   - `recoder variants <대상> <명세.py>` — **직접 떠올린 변형 여러 개**를 한꺼번에: 명세 파일에 `VARIANTS = {이름: [(old, new), …]}` 를 적으면(반복문·`grid`·`insert_each` 로 생성)
     변형마다 관련 CU 만 컴파일해 지켜보는 함수의 등급·`d`·`bt`·줄 행 거리, 함께 바뀐 함수, 같은 코드인 변형을 표로 낸다. 변형 생성·빌드·비교 스크립트를 따로 만들지 않는다.
     **큰 CU 는 줄 끝도 읽는다**: `num 0→2 (order: f +1)` = 그 변형이 CU 안 함수 배출 순서를 바꿈(반영하면 status 의 num 이 나빠진다), 칸 앞 `LOST MATCH: f` = 같은 CU 의 일치 함수가 깨짐(인라인 예산 경계).
     둘 중 하나가 붙으면 판정은 `better`·`match` 가 아니라 `mixed` 다 — 쌓기에서 그런 변형은 빼고 같은 함수의 다른 자리 꼴을 찾는다(`.text.*` 순서를 따로 대조하는 스크립트는 필요 없다).
     `--list` 로 치환이 맞는지 먼저 보고, `--keep 폴더` 로 남긴 `폴더/<변형>/` 을 `recoder apply-patch <대상> 폴더/<변형>` 에 그대로 준다(`.o` 는 `exec --rebuilt` 에). 읽는 법: docs/ko/commands.md.
     `rows` 는 `apply-patch` 줄 행 검사와 같은 수(줄·판별자·문장 여부의 다중집합)이고 `--rows` 가 행을 이름으로 적는다 — 줄 행을 따로 뽑는 스크립트를 만들지 않는다.
     `scopes N` 은 디버그 스코프(인라인 호출 줄·순서·블록·선언 줄)가 원본과 다른 항목 수, 줄 끝 `scopes ±N` 은 기준선 대비 변화다. 코드·줄 행은 그대로이고 이것만 바뀐 변형은 `scopes-only`
     (`no-change` 가 아님) — 닫는 괄호 줄 옮기기, 헤더 원형 추가 같은 시도는 이 판정과 `scopes -N` 으로 고른다.
     덤프가 필요하면 `--dump '-fdump-…'`(또는 명세의 `DUMP`, 변형의 `extra=`) + `--keep`: 덤프 파일이 `.o` 옆에, 현재 소스의 것은 `폴더/_base/` 에 남는다(덤프용 컴파일 스크립트를 따로 만들지 않는다).
     쌓기: 좋은 변형 X 는 `--with X` 로 BASE 에 넣고 나머지를 그 위에서 본다 — `--with X --only Y`(X 위의 Y 만), `--with X --only X`(`(BASE)` 줄 = X 혼자 한 일).
     명세로 읽는 이름은 대문자(`FILE`·`BASE`·`VARIANTS`·`FUNCS`·`CU`·`ENCODING`·`DUMP`)뿐이다. `BASE` 는 예약 이름이다(보조 목록은 `base` 로) — BASE 가 있으면 표에 `note: BASE: …` 와 `(BASE)` 줄이 나온다.
   - `recoder variants <대상> --types <함수>[,<함수>]` — **폭이 같은 형 바꾸기 일괄**(명세 불필요): 그 함수의 정수형 선언(반환형+원형, C 매개변수, 지역·`static`·`for`, 캐스트)을 하나씩
     `int`↔`long`↔`unsigned int`↔`unsigned long` 으로 바꾼 변형을 도구가 만든다. 형 바꾸기 생성기를 따로 만들지 않는다. `--list` 로 먼저 보고, `--to sign`(부호만)·`--to width`(int↔long 만)·`--kinds local,cast` 로 좁히고,
     좋은 변형은 `--with <변형>` 으로 BASE 에 올려 그 위에서 다시 훑는다(조합), `--emit 파일.py` 로 명세를 받아 손으로 잇는다.
     **한 줄에 변수 여럿을 선언했으면 `--combine line`**(`int n; unsigned int buf[2]; long kind; unsigned int raw;` — 그 줄 변수들의 형 조합 전부; 단독 변형끼리는 줄 전체 편집이라 손으로 못 섞는다. `--to all` 이면 격자 전체),
     자리 둘씩은 `--combine 2`. **호출자가 안 풀리면 `--callees`**: 부르는 함수(같은 파일·헤더)의 반환형·매개변수형까지 훑는다 — 피호출 반환형·인라인된 피호출의 매개변수형은 호출자 코드의 형이다.
     효과 있는 피호출 변형은 `--with <피호출 변형>` 으로 BASE 에 올리고 호출자를 그 위에서 다시 훑는다. 조합 수가 `--limit`(2000)을 넘으면 `--kinds`·`--to` 로 좁힌다.
     **판정 `suspect`** = 거리는 줄었는데 부호 민감 명령(`sign A→B [cc.s 6→5 (original 6)]`)이 원본에서 멀어짐 — `unsigned` 로 바꿔 `< 0` 검사가 사라졌거나 부호별 두 본문이 합쳐진 **동작 변경**일 가능성이 크다.
     반영하지 말고, 원본 디스어셈블리에서 그 비교·변환을 확인한 뒤 "값은 unsigned 로 담고 부호 쓰임만 `(int)` 캐스트" 같은 꼴을 따로 시험한다. **`mixed`** = 거리는 줄었는데 크기가 원본에서 멀어짐(`size gap A→B`) — 그냥 better 로 적지 않는다.
     `(base)` 아래 `f sign N: cc.s 3/2, cc.u 1/2 (original/rebuild)` 는 원본과 부호 민감 명령 수가 다르다는 뜻이다: 짝이 반대로 움직였으면 어느 선언의 부호가 반대다(`--types f --to sign` 으로 찾는다).
   - `recoder lint <대상> <함수>` — 바이트가 안 맞는 함수의 의미 차이 후보(문자열·상수·호출이 원본과 다른지)부터 없앤다.
     (`recoder lint <대상>` 끝의 `source: … #line … still in force at the pin` 은 빌드의 줄 행이 원본과 어긋나거나 판정할 수 없는 것만 나온다 — 의도한 번호 바꿈은 `-v` 에서만 `source (as the original has it)` 로 보인다.)
     `C call always followed by (inlined on the other side)` 는 한쪽이 부르는 `~string` 을 다른 쪽이 인라인한 것(같은 소멸자) — 동작 차이가 아니고 반영을 막지 않는다. 인라인 수는 `call count` 로 본다.
     `argument source`·`return value source`·`return value undefined`(B)는 **값의 출처**가 다르다는 뜻이다: 원본은 상수 0 인데 복원은 변수를 넘김,
     원본은 호출 결과를 돌려주는데 복원은 버퍼 시작을 돌려줌, 원본은 그 경로에서 값 없이 돌아감(`return;`·끝 낙하). 항목에 적힌 호출(형식 문자열)·
     레지스터로 원본 디스어셈블리의 그 자리를 확인하고 소스를 원본 쪽으로 고친다 — 바이트 차이의 원인인 경우가 많다. 읽는 법: `docs/ko/commands.md`.
   - `recoder exec <대상> [함수…]` — **실행 대조와 덮개**: 원본 함수와 재빌드 함수를 에뮬레이터에서 같은 세계(인자·전역·바깥 호출 반환)로 돌려 동작을 견준다.
     · 언제: lint 의 B·C 항목이 오탐인지 가릴 때, "crossjump·꼬리 복제·근사본이라 동작은 같다"고 적기 전에, 동작을 건드릴 수 있는 수정을 반영하기 전·후에
       (`--rebuilt <변형 링크본|.o>`), 라운드 끝에 불일치 함수 전부(`recoder exec <대상>`).
     · 읽는 법: `differ` > 0 이면 동작 차이 — 첫 차이의 입력과 `- original:` / `+ rebuilt:` 사건을 원본 디스어셈블리에서 확인하고 소스를 원본 쪽으로 고친다.
       `uninit`(미초기화 읽기)·`arity`(인자 수 모르는 호출)·`cut`(끊김)은 차이로 세지 않는다. **`no difference` 는 덮개와 함께만 쓴다**:
       `coverage original a/b` 가 낮으면 `-v` 로 닿지 못한 구간을 보고 `--args`·`--plant`·`--returns`·훅으로 연 뒤 다시 돌린다.
       `both stopped: …` 줄은 원본·재빌드가 함께 멈춘 세계 수다 — 거기서는 정지 전 호출과(양쪽이 같은 쓰는 호출 안에서 fault 로 끝났으면) 그 호출 인자까지만 견주고
       마지막 호출 뒤의 저장은 견주지 않는다. 고친 경로가 그런 세계에만 있으면 세계를 fault 에서 떼어 놓는 훅을 쓴다. `another stop` 은 두 정지가 달랐다는 알림(차이 판정은 아님).
       반환형이 `bool` 로 선언된 피호출에는 0/1 만 답한다(`-v` 의 `bool results: …`) — `cmp r0,#0` ↔ `tst r0,#255` 차는 그래서 differ 가 아니다. 그 함수가 실제로 다른 값을 돌려준다고 의심되면 `--no-bool-returns`.
       `ignored: …` 는 차이가 아니라서 뺀 것의 수(한쪽만 부른 `free(NULL)`, `O_CREAT` 없는 `open` 의 mode 워드) — `--strict` 로 견줄 수 있다.
     · 새 훅은 `--hook <함수>[,<함수>…]=<파일>`(또는 함수 이름을 적고 `--hook <파일>`)로 준다 — 그 함수에만 덧씌워지고 나머지 함수는 설정에 등록된 구동기 그대로 돈다
       (이름 없이 단위 전체에 `--hook <파일>` 은 거부). 파일 꼴(`exec <원본 ELF> --rebuilt <.o>`)도 원본으로 단위를 찾아 등록 구동기를 쓴다 — 출력 첫머리의 `drivers:` 줄로 확인한다.
     · 한쪽만 피호출 함수를 인라인했으면 `--follow <이름>`. 구동기·원형은 설정의 `[exec]`·`[[exec.func]]`(docs/ko/config.md), 읽는 법은 docs/ko/commands.md.
4. **반영** — `recoder-apply-workflow` 대로 `recoder apply` / `recoder apply-patch` 로만. [apply-only]
5. **기록** — 손으로 한 시도는 `recoder log <대상> <함수> <이름> --result worse --note …`, 알게 된 것은 `recoder note`. 근거 있는 가설을 정해진 횟수(예: 10회) 시도해도 안 풀리면 검토 문서(`review_doc`)에 `[<tag>:<대상>:<함수>]` 꼬리표로 대상·증상·시도한 가설·재현 방법을 적고 다음으로 넘어간다. [ten-failures]
6. **마무리** — `recoder status --all` 로 나빠진 것이 없는지, `recoder audit` 로 의미가 멀어진 반영이 없는지 확인. 보고 전에 자신이 띄운 백그라운드 명령을 모두 끝낸다. [background-cleanup]
   기다리기: 오래 걸리는 명령이 끝나기를 `while pgrep -f "recoder …"` 같은 셸 루프로 기다리지 않는다 — `pgrep -f` 는 그 낱말을 제 명령줄에 가진 기다리는 셸 자신을 찾아 끝나지 않는다.
   `recoder wait --pid <pid> --timeout 150`(또는 `recoder wait <명령 낱말…> --timeout 150` — 지나면 종료 코드 3: 같은 wait 를 다시 부른다)를 앞에서 돌린다. 한 번은 150초 이하, 한 명령 줄에 wait 하나만
   (하네스는 180초를 넘는 전경 명령과 메시지가 도착한 순간의 전경 명령을 백그라운드로 옮긴다 — 옮겨진 wait 는 바로 멈추고 다시 부른다). 설정 `[wait] limit` 이 있으면 `--timeout` 과 무관하게 그 초에서 끊긴다.
   **낱말로 기다리면 다른 작업자의 같은 명령까지 잡힌다** — `--mine`(같은 `RECODER_CONTAINER_PREFIX` 의 명령만; 설정 `[wait] mine = true` 면 기본, `--all` 로 전부)을 쓰거나 낱말에 대상 이름을 넣는다. `--pid` 가 가장 확실하다. `recoder wait` 만 치면 지금 도는 recoder 명령이 pid 와 함께 나온다(멈출 때는 그 pid 로 `kill`).
   컨테이너: 작업을 시작할 때 `RECODER_CONTAINER_PREFIX=<작업 이름>_` 을 환경에 두면 recoder 아래에서 뜨는 모든 컨테이너(빌드 스크립트 안의 `docker run` 포함)가
   `<접두어><세션>_<pid>` 이름을 갖고 명령이 끝날 때 이름으로 지워진다. recoder 밖에서 직접 돌리는 빌드·실험은 `recoder containers run -- <명령…>` 으로 감싼다. 끝낼 때
   `recoder containers` 로 남은 것이 없는지 보고, 죽은 실행이 남긴 것은 `recoder containers rm` 으로 지운다(다른 작업의 컨테이너는 접두어가 달라 건드리지 않는다).

판정 용어: match(바이트 일치) · align(정렬·패딩만 다름 — 고칠 것 없음) · diff · renum(클론 번호만 다름) · foreign(약한 심볼의 다른 CU 사본) · illusory(CU 일치만 늘고 건드린 함수는 안 맞음 — 후보에서 뺀다).
