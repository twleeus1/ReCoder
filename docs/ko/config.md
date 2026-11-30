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
| `caps` | `expect_prob`(`--param builtin-expect-probability` 지원 여부 — GCC 4.9 부터 있다), `expect_patch`(그 옵션이 없는 컴파일러의 본체 `cc1`·`cc1plus` 의 호스트 경로 목록: probe 가 작업 폴더에 `__builtin_expect` 적중률만 바꾼 진단용 사본을 만들어 `-B` 로 앞세운다 — 툴체인 폴더는 읽기만), `dumps`(덤프 옵션 이름: fnsplit·inline·ira·profile) |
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
| `aux` | 빌드 스크립트가 부르는 다른 대상의 파일(`sources` 기준 상대 경로) — 사본에 같이 둔다 |
| `features` | `lines`(줄 표 비교), `numgap`(번호 심볼 간격: true·`"order"`=함수 순서·false), `dwarf`(원본에 CU 정보), `weakpass`, `thumb_lines` |
| `cxxnames` | 맹글 이름을 `Class::method` 로 풀어 소스에서 찾는다 |
| `line_defsym` | 줄 표 비교용 임시 링크에 넘길 `이름=값` |
| `audit` | `false` 면 `audit` 기본 목록에서 뺀다 |

## [unit.<이름>] — 전체 빌드·SHA 보고 단위(status)
`label`, `dir`, `cmd`, `env`(값에 `{root}`), `prod = [[원본 파일, 산출물 상대 경로], …]`(필수), `objs`(`.o` glob — 없으면 링크본끼리 비교),
`clean`, `done`(원본과 같아진 단위: SHA 불일치면 경고), `split`(산출물마다 한 줄로 보고), `subdirs`, `aux`, `mode`. 적은 순서가 보고 순서다.

## 그 밖
* `[families]` — crossport 묶음 `{이름 = [대상…]}`(같은 소스를 쓰는 판끼리).
* `[[rule]]` — 스킬 문서에 있어야 하는 규칙 `id`, `text`.
* `[diag] markers` — 반영 경로에서 거부할 진단 표기. `[probe] probs, max_branch, max_combo`(두 분기 조합 단계의 컴파일 수 상한, 기본 240).
* `[provenance]` — `keywords`(추정 표시 정규식), `noise`, `dead`, `placeholder`(자리표시 선언 접두어), `docs`(추정 기록 문서), `stop_names`, `skip`, `src_ext`, `subdirs`.
* `[patterns.<패턴 이름>]` — 패턴별 옵션(예: `[patterns.ioctl_struct] helper_prefixes = ["drv_"]` — 호출되지 않아도 함께 바꿀 헬퍼 접두어).
* `[knowledge] files` — 프로젝트 쪽 패턴 지식 TOML(패키지의 `knowledge/*.toml` 에 더하고, 같은 이름은 덮어쓴다). 항목: `name, kind, cause, evidence, gcc, arch, source`.
  프로젝트의 사례(함수 이름·작업 기록)가 든 근거는 여기에 두고 공개 저장소에는 넣지 않는다.
* `[tests]` — `dir`(프로젝트 테스트 모듈 `test_*.py` — 각 모듈은 `run(verbose, out) → (통과, 실패)` 와 선택 `TITLE`), `modules`(순서), `fixtures`, `pattern_examples`.
* `[scrub] words` — `scrub-check` 의 기본 금지어 목록, `allow` — 프로젝트가 확인하고 허용한 낱말(패키지의 `knowledge/scrub_allow.toml` 에 더한다). `[skills] dir` — 스킬 문서 폴더.

값을 어디서 얻나: `recoder env detect <원본>` 의 `path.source_root` → `mount`, `build.timestamps` → `date`, `flags.c.typed` / `flags.c++.typed` → 툴체인의 `c_flags` / `cxx_flags`,
`cu.order`(또는 `link.order`) → `cus` 의 순서, `compiler.user`·`distro` → 툴체인 이미지(`recoder env dockerfile`). 적은 뒤 `recoder env verify <대상>` 으로 확인한다.
