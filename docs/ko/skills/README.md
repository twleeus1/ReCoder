# ReCoder 스킬 문서

바이트 일치 복원 작업의 절차와 규칙을 작업 단위로 묶은 문서다. 사람이 읽어도 되고, 작업을 돕는 에이전트의 스킬 문서로 그대로 써도 된다.
각 폴더의 `SKILL.md` 는 머리말(name, description) + 본문이고, 규칙에는 `[규칙-id]` 꼬리표가 붙는다. 규칙 목록은 프로젝트의 `recoder.toml`
`[[rule]]`(없으면 패키지 기본 규칙 네 개)에서 오고, `recoder selftest` 가 모든 규칙이 문서에 있는지와 문서 속 명령이 실제로 있는지 확인한다.
프로젝트마다 규칙이 다르면 이 폴더를 복사해 고친 뒤 `[skills] dir` 로 가리킨다.

| 스킬 | 언제 읽나 |
|---|---|
| `recoder-round-loop` | 복원 라운드를 시작할 때(무엇부터 보고 어떤 순서로 돌리나) |
| `recoder-apply-workflow` | 소스를 고쳐 반영하려 할 때 |
| `recoder-probe-diagnosis` | 블록 배치·분기 방향만 다른 함수가 정체됐을 때 |
| `recoder-crossport` | 한 판에서 맞춘 것을 다른 판에 옮길 때 |
| `recoder-flat-targets` | 디버그 정보가 없는 원본, Wine 으로 돌리는 Windows 용 크로스 컴파일러 대상을 다룰 때 |
| `recoder-evidence-reporting` | 결과를 보고·기록할 때(근거·한계, JSON, 스냅샷) |
| `recoder-rules` | 항상(금지 사항·기록 규칙 전체) |
