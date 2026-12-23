# recoder.toml — 프로젝트 설정

찾는 순서: 환경 변수 `RECODER_CONFIG` → 현재 폴더에서 위로 올라가며 `recoder.toml`. 상대 경로는 설정 파일이 있는 폴더 기준이다.
`RECODER_CONFIG=-` 는 "프로젝트 없이 실행"이다(프로젝트 폴더 안에서도 설정을 찾지 않는다).

문자열에는 변수를 쓸 수 있다: `${project}`(설정 파일 폴더) `${sources}` `${originals}` `${scratch}` `${home}` `${name}`(그 표의 이름)과 `[vars]` 의 값.
`[vars]` 의 값은 환경 변수 `RECODER_VAR_<이름>` 으로 기계마다 바꿀 수 있다(도커 이미지 이름, 도구 경로 등 — 예: `RECODER_VAR_IMAGE=my-image`).
`{root}` `{out}` 처럼 **중괄호만** 있는 것은 실행할 때 채워지는 자리다(빌드 사본 루트, 산출물 폴더).

## [project]
| 키 | 뜻 | 기본값 |
|---|---|---|
| `sources` | 대상 폴더들이 있는 곳(`<sources>/<대상>/…`) | `src` |
| `originals` | 원본 바이너리 폴더 | `orig` |
| `db` | 상태 DB(SQLite) | `.recoder/recoder.db` |
| `scratch` | 작업 폴더 루트(빌드 사본·캐시·임시 파일) | `.recoder/work` |
| `review_doc`, `review_tag` | 안 풀린 문제를 적는 문서와 꼬리표(`[<tag>:<대상>:<함수>]`) — `fn` 이 그 줄을 찾아 준다 | 없음, `recoder` |
| `link_dirs` | 빌드 스크립트가 상대 경로로 찾는 프로젝트 폴더 — 빌드 사본 옆에 심볼릭 링크로 둔다 | `[]` |
| `build_dir` | 전체 빌드 확인용 산출물 폴더 이름 | `_rcbuild` |
| `copy_skip`, `verify_clean` | 사본을 만들 때 빼는 패턴 / verify 사본에서 지우는 폴더 | |
| `backup_prefix` | 백업 폴더 이름 접두어(`<backups>/<접두어><대상>_<시각>`) | `""` |
| `snapshot_formats` | `import` 가 받아들일 옛 스냅샷 형식 이름 | `[]` |

## [paths] (선택)
`search` `status` `stage3` `audit` `backups` `tests_tmp` — 기본값은 `scratch` 아래. 환경 변수 `RECODER_DB` `RECODER_SCRATCH` `RECODER_SEARCH`
`RECODER_STATUS` `RECODER_STAGE` `RECODER_AUDIT` `RECODER_BACKUPS` `RECODER_TESTTMP` 가 설정보다 앞선다.
`RECODER_CONTAINER_PREFIX`(기본 `recoder_`)는 recoder 아래에서 뜨는 Docker 컨테이너 이름의 접두어다 — 작업마다 따로 주면 그 작업의 컨테이너만 골라 볼 수 있다([commands.md](commands.md) "컨테이너 이름").

## [tools] (선택)
`ld`(줄 표 비교를 위한 `.o` 임시 링크용 ARM 크로스 링커), `readelf`, `nm`.

## [toolchain.<이름>]
| 키 | 뜻 |
|---|---|
| `kind` | `local`(호스트 컴파일러) · `docker`(이미지 안 gcc, 작업 폴더를 대상의 `mount` 경로에 붙임) · `wine`(Docker 이미지 안 Wine 으로 `.exe`) · `script`(래퍼 스크립트) |
| `cc`, `cxx`, `c_flags`, `cxx_flags` | 컴파일러와 기본 옵션 |
| `image` | docker·wine: 이미지 이름 |
| `exe`, `mount`, `volumes`, `env` | wine: 도구 경로 틀(`{tool}` 자리), 작업 폴더를 붙일 경로, 추가 볼륨, 환경 변수 |
| `script` | script: `<script> <도구> <인자…>` 로 부를 래퍼 |
| `caps` | `expect_prob`(`--param builtin-expect-probability` 지원 여부 — GCC 4.9 부터 있다), `expect_patch`(컴파일러 본체 `cc1`·`cc1plus` 의 호스트 경로 목록 — 툴체인 폴더는 읽기만: 그 옵션이 없는 컴파일러에서는 probe 가 작업 폴더에 `__builtin_expect` 적중률만 바꾼 진단용 사본을 만들어 `-B` 로 앞세우고, **옵션이 있는 컴파일러에서도** `isolate` 의 문장 표시가 예측기 표 항목 하나("continue" 또는 "hot label")를 first match 로 바꾼 사본을 만드는 데 쓴다. Docker 이미지 안의 컴파일러면 본체를 호스트로 복사해 그 사본 경로를 적는다), `predict_marker`(문장 표시의 종류를 규칙 대신 지정: `"continue"` | `"label"` 또는 `{ c = …, cxx = … }`), `dumps`(덤프 옵션 이름: fnsplit·inline·ira·profile) |
| `note` | 판정 근거에 붙는 설명 |

## [template.<이름>]
대상·보고 단위가 `template = "<이름>"` 으로 물려받는 공통 값(틀도 다른 틀을 물려받을 수 있다). 물려받은 키는 통째로 바뀌고 `features` 만 합쳐진다.

## [target.<이름>] — 단일 CU 컴파일·채점 대상
| 키 | 뜻 |
|---|---|
| `toolchain` (필수), `orig` (필수) | 툴체인 이름, 원본 파일(`originals` 기준) |
| `cus` (필수) | `{CU 이름 = "생성물 상대 경로"}` — 순서가 채점·보고 순서 |
| `dir`, `layout`, `product` | 대상 폴더 이름(기본 = 이름), `src`(기본) 또는 `flat`, 빌드 산출물 이름(기본 = orig 파일 이름) |
| `mount` | 원본이 컴파일된 절대 경로(컨테이너 안에서 재현 — 디버그 정보의 경로) |
| `inc`, `cxxinc`, `cxxpost`, `c_flags`, `cxx_flags`, `flags` | 대상별 옵션(`flags` 는 wine·script 플러그인이 쓰는 한 줄 옵션) |
| `date`, `datecu` | `__DATE__`/`__TIME__` 을 고정할 값 `["Mmm dd yyyy", "hh:mm:ss"]` 과 그 CU 목록 |
| `image`, `vols`, `env` | 대상별 Docker 이미지·추가 볼륨 인자·빌드 환경 변수 |
| `dest_default`, `dest_rules` | 편집본 파일 → 생성물 폴더: `[{ dir = "app", match = ["*_main.cpp"] }]`(처음 맞는 규칙) |
| `linepad`, `linepad_rules` | 줄 고정 방식 `pad`·`trim`·`fit`·`fit-tail` 과 파일별 예외 `[{ match = ["big.c"], method = "fit" }]` |
| `gen_ext` | `X.src` 의 생성물 확장자(기본: `.src` 만 뗀다) |
| `skip`, `srcglob`, `bakskip` | 건너뛸 파일 패턴, flat 배치의 소스 패턴, 백업·사본에서 뺄 패턴 |
| `prep` | 작업 폴더에 미리 복사할 것 `[[원본 경로, 상대 경로], …]`(툴체인 밖 머리 파일 등) |
| `build` | 전체 빌드 방법 `{ cmd = ["sh", "{root}/build.sh"], env = { OUT = "{out}" }, cwd = "{root}", out = "abs"|"rel" }` |
| `env` | 전체 빌드에 더 줄 환경 변수(미리 지은 라이브러리 위치 등). 값의 `{root}`(빌드가 도는 폴더 — 사본)·`{out}` 은 `build.env` 처럼 채운다: 빌드 스크립트가 소스 폴더를 변수로 받으면 여기서 `{root}` 를 줘야 사본을 컴파일한다(안 주면 `apply-patch` 가 `BUILD BLIND` 로 거절) |
| `build_files` | 소스 밖 파일 가운데 `apply-patch` 가 관문을 거쳐 고쳐도 되는 것(빌드 스크립트 — 링크 줄). 대상 폴더 아래 상대 경로 목록, 예 `["build.sh"]`. 기본은 없음(없으면 빌드 스크립트 편집은 `build-file-not-allowed` 로 거절하고 이 키를 알려 준다). `--strict` 에서는 늘 거절 |
| `aux` | 빌드 스크립트가 부르는 다른 대상의 파일(`sources` 기준 상대 경로) — 사본에 같이 둔다 |
| `features` | `lines`(줄 표 비교), `numgap`(번호 심볼 간격: true·`"order"`=함수 순서·false), `dwarf`(원본에 CU 정보), `weakpass`, `thumb_lines`, `scopes`(디버그 스코프 비교 — 인라인 호출 줄·렉시컬 블록; 기본 켬, 원본에 함수의 디버그 정보가 없으면 저절로 꺼짐. 보고 단위는 `[unit.<이름>] scopes = false`) |
| `cxxnames` | 맹글 이름을 `Class::method` 로 풀어 소스에서 찾는다 |
| `line_defsym` | 줄 표 비교용 임시 링크에 넘길 `이름=값` |
| `audit` | `false` 면 `audit` 기본 목록에서 뺀다 |

## [unit.<이름>] — 전체 빌드·SHA 보고 단위(status)
`label`, `dir`, `cmd`, `env`(값에 `{root}`), `prod = [[원본 파일, 산출물 상대 경로], …]`(필수), `objs`(`.o` glob — 없으면 링크본끼리 비교),
`clean`, `done`(원본과 같아진 단위: SHA 불일치면 경고), `split`(산출물마다 한 줄로 보고), `subdirs`, `aux`, `mode`. 적은 순서가 보고 순서다.

## [exec] — 실행 대조(`recoder exec`)
| 키 | 뜻 |
|---|---|
| `worlds`, `time`, `steps`, `seed` | 함수당 세계 수(기본 500)·초(기본 60, 0 = 무제한)·한 실행의 명령 수(기본 200000)·세계 생성 씨앗 |
| `mem`, `stack`, `heap`, `events` | 프로세스당 메모리 상한 MB(기본 2048 + 두 파일의 주소 공간), 에뮬레이터 스택·힙 바이트, 한 실행의 사건 수 상한 |
| `ctx`, `struct` | 세계 블록 인자(`ctx`)·값 전달 구조체(`v`)의 기본 크기(기본 0x4000) |
| `protos` | 원형을 읽을 소스·머리 파일 glob 목록(`{target}` = 단위 폴더 이름). 인자 종류(문자열·포인터·실수·64비트·`char **`)와 반환 종류, 가변 인자의 형식 자리를 얻는다 |
| `nargs`, `format` | `{함수 = 인자 워드 수}`, `{함수 = 형식 문자열 인자 번호}` — 원형이 없는 바깥 호출용. `ioctl`·`fcntl` 은 기본이 3워드에 셋째는 "남은 값일 수 있음"(그 워드만 다르면 `arity`)이다 — 프로젝트의 호출이 모두 셋째 인자를 넘기면 `nargs = { ioctl = 3 }` 으로 전부 인자로 견준다 |
| `values`, `strings`, `alloc` | 스텁 반환 범위 `{함수 = [값…]}`, 문자열을 돌려주는 함수 `{함수 = ["글", …]}`, 할당자 `{함수 = 크기 인자 번호}` |
| `noreturn`, `nofill`, `pure`, `stub` | 돌아오지 않는 함수, 출력 인자를 채우지 않을 함수, 사건으로 치지 않을 함수, 모델 대신 스텁으로 답할 라이브러리 함수 |
| `bool_returns`, `bool_protos` | `bool_returns = false`: 반환형이 bool 로 선언된 피호출에도 세계의 아무 값이나 준다(기본은 0/1 만 — 선언은 단위의 소스·`protos`·디버그 정보에서 읽는다). `bool_protos = [glob…]`: 그 선언을 더 읽을 파일(`{target}` 가능) |
| `words` | 문자열 인자·`argv` 낱말에 더할 프로젝트 낱말 |
| `models` | 선택 모델(`"cow-string"`: GCC 5 앞 libstdc++ 의 COW `std::string`) |
| `stop_at` | `["이름[:N]", …]` — 그 함수의 N 번째 호출(기본 첫 번째)에서 실행을 정상 끝으로 끝냄(끝나지 않는 함수: `["sleep:1"]`). 보통 `[[exec.func]]` 에 둔다 |
| `weak` | 덮개가 이 % 미만이면 결과에 `WEAK` 표시(기본 30) |

함수 이름을 키로 받는 항목(`values`·`strings`·`alloc`·`noreturn`·`nofill`·`pure`·`stub`·`stop_at`, 훅의 `rets`)은 별칭·fortify 꼴에도 적용된다
(`read` → `__read`·`__read_chk`, `poll` → `__poll_chk`). `nargs`·`format` 은 인자 배치가 다르므로 적은 이름에만 적용된다.

`[[exec.func]]` — 함수별 설정(여러 개; 맞는 항목을 차례로 적용, 뒤가 앞을 덮고 명령줄이 마지막):
`target = ["app*"]`(단위 패턴), `match = ["parse_*"]`(심볼·소스 이름 패턴), `args = "argc argv ctx:0x9000"`, `follow`, `init`, `plant`, `returns`, `dump`,
`ret`, `hook = "tools/exec/parse.py"`(프로젝트 기준 경로), `hook_args = { cls = "B" }`(훅 파일이 전역 `HOOK` 으로 받는 값 — `func`·`name`·`target` 은 늘 들어 있음),
`stop_at = ["sleep:1"]`, `heap = 0x4000000`, 그리고 위 표의 키(`worlds`·`steps`·`time`·`ctx`·`struct`·`nargs`·`values` …).
이 항목들이 **등록된 구동기**다: `recoder exec <단위>` 뿐 아니라 파일 꼴(`recoder exec <원본 ELF> --rebuilt <파일>`)도 원본이 그 단위의 것이면(같은 파일·같은 바이트, 또는
`--target 단위`) 쓴다. 명령줄 `--hook` 은 그 훅이 맡은 함수에만 덧씌우고(`이름=파일`·훅 파일의 `HOOK_FOR = […]`·명령줄에 적은 함수) 나머지 함수는 등록된 그대로 돈다;
`--no-registered` 는 `[[exec.func]]` 를 쓰지 않는다(`[exec]` 본문은 그대로). 여러 함수가 쓰는 훅 파일에는 `HOOK_FOR = ["parse_*", "key_event"]` 를 적어 두면 `--hook 파일` 만으로 그 함수에만 붙는다.

```toml
[exec]
protos = ["src/{target}/*.h", "src/{target}/*.c"]
format = { log_msg = 2 }
values = { probe_level = [-1, 0, 1, 2] }
[[exec.func]]
match = ["*_cmd"]
args = "argc argv ctx:0x2000"
[[exec.func]]
target = ["app"]
match = ["key_event"]
hook = "tools/exec/key_event.py"      # args(E, world) 가 사건열(인자 목록의 목록)을 돌려준다
```

## 그 밖
* `[families]` — crossport 묶음 `{이름 = [대상…]}`(같은 소스를 쓰는 판끼리).
* `[crossport]` — 옮긴 줄의 주석 가운데 **원천 판 원본을 근거로 든 것**(오프셋 `+0x1c`·주소·명령 인용·낱말 `original`)의 처리: `evidence = "mark"`(기본 — 후보와
  패치의 그 주석 머리에 표시를 단다: `/* [evidence of app_v1] original +0x1c … */`) `| "drop"`(그 주석을 뺀다) `| "keep"`(그대로), `evidence_mark = "evidence of {source}"`
  (표시 글, `{source}` = 원천 대상), `evidence_words = ["원본"]`(근거 주석으로 볼 낱말·정규식 추가). 표시가 붙은 주석은 다음 실행에서 원천의 주석과 같은 글로 본다.
  `alias = [["poll_thread", "poll_thr"], …]` — **판마다 이름이 다른 같은 함수**의 이름 묶음. crossport 는 대상 판 함수를, 원천 판에서 같은 묶음의 다른
  이름을 가진 함수와 짝짓는다(한쪽에만 있는 이름이 양쪽에 하나씩일 때). 원천 글은 대상 판 이름으로 바꿔 읽으므로 후보가 함수 이름을 바꾸지 않고,
  후보 설명에 `[<원천 이름> there]` 가 붙는다. `--func` 는 묶음의 어느 이름으로 줘도 된다.
* `[[rule]]` — 스킬 문서에 있어야 하는 규칙 `id`, `text`.
* `[diag] markers` — 반영 경로에서 거부할 진단 표기. `[probe] probs`(적중률 격자, 기본 `50,55,65,75,85,90,95,99` — 방향 0/1 로 참 1~99 %, 50 은 한 번; 50 아래 값은 100−p 로 접는다. 적어 둔 격자에 50 이 없으면 probe 가 알린다)`, max_branch, max_combo`(두 분기 조합 단계의 컴파일 수 상한, 기본 240).
* `[provenance]` — `keywords`(추정 표시 정규식), `noise`, `dead`, `placeholder`(자리표시 선언 접두어), `docs`(추정 기록 문서), `stop_names`, `skip`, `src_ext`, `subdirs`.
* `[patterns.<패턴 이름>]` — 패턴별 옵션(예: `[patterns.ioctl_struct] helper_prefixes = ["drv_"]` — 호출되지 않아도 함께 바꿀 헬퍼 접두어).
* `[knowledge] files` — 프로젝트 쪽 패턴 지식 TOML(패키지의 `knowledge/*.toml` 에 더하고, 같은 이름은 덮어쓴다). 항목: `name, kind, cause, evidence, gcc, arch, source`.
  `[knowledge] why` — `recoder why` 의 종류별 힌트 파일(기본 `<프로젝트>/.recoder/knowledge/why.toml`): `[kind.<종류>]` `title`, `[[kind.<종류>.hint]]` `ref`·`text`·`when`(표시) — 패키지의 일반 힌트 앞에 나온다([commands.md](commands.md) "why 읽는 법").
  프로젝트의 사례(함수 이름·작업 기록)가 든 근거는 여기에 두고 공개 저장소에는 넣지 않는다.
* `[tests]` — `dir`(프로젝트 테스트 모듈 `test_*.py` — 각 모듈은 `run(verbose, out) → (통과, 실패)` 와 선택 `TITLE`), `modules`(순서), `fixtures`, `pattern_examples`.
* `[scrub] words` — `scrub-check` 의 기본 금지어 목록, `allow` — 프로젝트가 확인하고 허용한 낱말(패키지의 `knowledge/scrub_allow.toml` 에 더한다). `[skills] dir` — 스킬 문서 폴더.
* `[wait] limit` — `recoder wait` 한 번의 상한(초). 넘으면 `--timeout` 과 무관하게 종료 코드 3 으로 끝난다(같은 wait 를 다시 부른다) — 전경 명령을 오래 두지 않는 호출자(에이전트 하네스)용.
  환경 변수 `RECODER_WAIT_LIMIT` 가 있으면 그것이 먼저다. 없거나 0 이면 제한 없음.
* `[wait] words = false` — `recoder wait <낱말>` 을 받지 않는다(오류와 사용법 한 줄, 종료 코드 2). 프로세스는 번호(`--pid`)로만 기다리게 하는 프로젝트용. `RECODER_WAIT_WORDS=0|1` 이 덮어쓴다. 켜 둔 기본값에서도 recoder 명령 이름이 아니고 도는 recoder 명령 인자에도 없는 낱말(`recoder wait x7.py`)은 같은 오류다.
* `[wait] mine = true` — `recoder wait <낱말>`·`--any` 가 이 세션의 명령(환경의 `RECODER_CONTAINER_PREFIX` 가 같은 것)만 본다. 여러 작업자가 한 설정으로 저마다 다른 접두어를 쓰는 프로젝트용
  (남의 `status`·`crossport` 까지 기다리지 않는다). 명령 줄 `--all` 이 전부를 보고, 환경 `RECODER_WAIT_MINE`(1/0)이 설정보다 먼저다. `--pid` 는 그대로.

값을 어디서 얻나: `recoder env detect <원본>` 의 `path.source_root` → `mount`, `build.timestamps` → `date`, `flags.c.typed` / `flags.c++.typed` → 툴체인의 `c_flags` / `cxx_flags`,
`cu.order`(또는 `link.order`) → `cus` 의 순서, `compiler.user`·`distro` → 툴체인 이미지(`recoder env dockerfile`). 적은 뒤 `recoder env verify <대상>` 으로 확인한다.
