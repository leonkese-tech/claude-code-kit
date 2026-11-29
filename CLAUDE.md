# claude-code-kit

작은 도구 모음. 대부분 표준 라이브러리와 POSIX sh 만 쓴다(`quote-from-template` 만 `openpyxl`).
이 파일은 **색인**이다 — 규칙 전문·사용법 전문을 여기 쌓지 않는다. 자세한 것은 아래 표의 파일에서.

## 자주 쓰는 명령

```bash
python -I -m unittest                      # 구성 폴더 안에서 (루트에는 테스트 없음)
git safepush "feat: ..."                   # bin/git-safepush.sh 를 alias 로 설치한 경우
python tools/session_waste_report.py --dir ~/.claude/projects/<프로젝트> --days 14
python tools/turn_budget.py --dir ~/.claude/projects/<프로젝트> --days 14
python code-map/code_map.py --file X.py    # 또는 --grep WORD src tools
python bin/mcp-cli.py index --search mail  # MCP 서버를 CLI 로 (있으면)
```

## 어디를 읽나 — 통째로 읽지 말고 찾아서

| 하려는 일 | 먼저 볼 것 |
|---|---|
| 커밋·푸시가 꼬였을 때 | `bin/git-safepush.sh` 머리 주석(종료 코드 0~6), README 의 Exit codes |
| 세션 토큰·시간 낭비 보기 | `tools/session_waste_report.py` 독스트링의 «계약» 절 |
| 턴당 왕복·중간 결과 재기 | `tools/turn_budget.py` 독스트링 |
| 큰 파이썬 파일에서 함수 찾기 | `code-map/README.md` → `--grep` 먼저, 그다음 `--lines` |
| MCP 서버를 코드로 부르기 | `bin/mcp-cli.py` 독스트링(계약 4줄) |
| 견적서 채우기 | `quote-from-template/README.md` |
| 컨텍스트 절감을 «재는» 방법 | `docs/measuring-agent-context-cost.md` |
| 이미 실패한 실험 | `docs/negative-results.md` (같은 실험 반복 금지) |
| 한글 인코딩 사고 | `docs/korean-encoding-pitfalls.md` |
| 리뷰어 규칙 | `docs/independent-review-rule.md` |
| 워크플로 스크립트 | `workflows/plan-check.js`, `workflows/expert-task-generic.md` |

## 규칙 (짧게 — 늘리는 대신 여기서 지운다)

- **재기 전에 바꾸지 않는다.** 새 도구·새 구조는 «지금 실제로 하는 방식» 을 대조군으로 두고
  토큰·호출·시간·정확도를 함께 잰 뒤에 채택한다(`docs/measuring-agent-context-cost.md`).
- **실패는 남긴다.** 접은 실험은 이유와 재개 조건을 `docs/negative-results.md` 에 적는다.
- **의존성은 표준 라이브러리까지.** 새 패키지가 필요하면 그 폴더 README 에 이유를 적는다.
- **구성 폴더마다 테스트를 둔다.** 테스트가 없는 도구는 «베타» 로 README 에 적는다.
- **출력에 사용자 글을 싣지 않는다.** 계량 도구는 고정 라벨·숫자만 낸다(각 도구의 계약 참고).

## 더 필요할 때만

- 컨텍스트 예산을 재고 줄이는 절차: `.claude/skills/context-budget/SKILL.md`
  (본문은 필요할 때만 읽힌다 — 이 파일에는 요약만 둔다)
