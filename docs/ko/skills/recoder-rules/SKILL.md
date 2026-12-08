---
name: recoder-rules
description: 바이트 일치 복원 작업의 금지 사항과 기록 규칙 전체(반영 경로, 진단 표기, 가드, 다운로드, 백그라운드 정리, 반복 실패 기록, 건드리면 안 되는 것). 작업을 시작할 때 항상 읽는다.
---
# 규칙

패키지 기본 규칙은 앞의 네 개(소스 반영)이고, 나머지는 여러 사람·에이전트가 같이 일하는 프로젝트에서 흔히 두는 규칙의 예다.
프로젝트의 `recoder.toml` `[[rule]]` 에 적은 규칙은 이 문서들에 `[id]` 로 나와야 한다(`recoder selftest` 가 확인).

## 소스 반영
1. 소스 반영은 `recoder apply` / `recoder apply-patch` 로만 한다. 직접 편집 금지. [apply-only]
2. 반영 전에 동작이 원본과 같은지 확인한다 — lint 의미 검사 통과, 호출 수 증가 없음. 바이트를 맞추려고 동작을 바꾸지 않는다. [behavior-check]
3. 진단 표기(`__builtin_expect`, `--param builtin-expect-probability` 등)는 작업 폴더 사본에서만. 최종 소스에 넣지 않는다(반영 경로가 거부). [no-diag-markers]
4. 중복 가드·죽은 가드는 순수식(호출·대입·증감 없는 비교·논리식)만 복제한다. [pure-guards]

## 환경
5. 툴체인·라이브러리는 출처가 분명한 곳에서만 받는다 — 배포판 컴파일러는 공식 아카이브(Ubuntu 라면 archive.ubuntu.com·old-releases·Launchpad)의 그 판, 그 밖의 것은 프로젝트가 승인한 예외만. 판이 다른 "비슷한" 컴파일러로 대신하지 않는다(`recoder env dockerfile` 초안의 판 확인 줄 참고). [ubuntu-archive-only]
6. 원본 바이너리·장비 이미지는 읽기만 한다. 공유 툴체인 폴더(Wine 접두사 포함)를 고치지 않는다.
7. 임시 파일은 작업 폴더(`scratch`) 아래에만 둔다. 도구는 소스 폴더에 쓰지 않고 사본에서 빌드한다(반영 명령 제외).
8. 버전 관리 커밋은 요청이 있을 때만.

## 진행
9. 근거 있는 가설을 정해진 횟수(예: 10회) 시도해도 풀리지 않는 문제는 검토 문서(`recoder.toml` 의 `review_doc`)에 대상·증상·시도한 가설·재현 방법을 `[<tag>:<대상>:<함수>]` 꼬리표로 적고 다음 대상으로 넘어간다. 시도는 `recoder log` 로 남겨 횟수를 셀 수 있게 한다. [ten-failures]
10. 보고 전에 자신이 띄운 백그라운드 명령(sleep·tail·감시 루프 포함)을 모두 종료한다. 대기용 백그라운드 명령은 쓰지 않는다(기다려야 하면 `recoder wait --pid <pid>` — `pgrep -f` 루프는 자기 자신을 찾아 끝나지 않는다). [background-cleanup]
11. 라운드 끝에는 `recoder status --all` 로 완료 단위의 SHA 일치와 진행 대상 수치가 나빠지지 않았는지 확인한다.

## 보고
12. 수치에는 근거와 한계를 붙인다(`--json` 출력의 evidence/limitations). 추정으로 맞춘 형태는 추정이라고 적는다.
13. 공개하기 전에 `recoder scrub-check <폴더>` 로 원본에서 나온 이름·경로·사용자 이름이 섞이지 않았는지 확인한다.
