# AI Agent 전환 검토 (LangGraph + Human-in-the-Loop)

업무를 적으면 AI가 분석, 판정, PRD 작성까지 끝내고, **판정이 모호하거나 위험한 건만** 내보내기 전에 멈춰 AX 담당자의 확인을 받는 서비스입니다.

![승인 화면](docs/img/07-review.png)

- **데모:** https://crystalmoon74.github.io/AI-Agent-Review-HITL/ (가입 없이 체험 가능. 처음 여는 데 최대 1분쯤 걸릴 수 있습니다)
- 제출 보고서: [REPORT.md](REPORT.md) · 설계: [PRD.md](PRD.md)
- 기록: [논의](docs/DISCUSSION_LOG.md) · [프로그램 목록](docs/PROGRAM_LIST.md) · [테스트](docs/TEST_LOG.md) · [배포 방법](docs/DEPLOY.md)

## 이 컴퓨터에서 실행하기

Python 3.14와 OpenAI API 키가 필요합니다.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
set OPENAI_API_KEY=발급받은_키
python -X utf8 app.py
```

http://localhost:8000 에서 **가입 없이 체험하기**를 누르면 요청자와 AX 담당자 역할을 모두 해 볼 수 있습니다. 메일 설정이 없으면 메일은 보내지 않고 화면에만 결과가 나옵니다.

## 테스트

```
python -m pytest
```

LLM과 메일은 대역을 쓰므로 비용이 들지 않습니다. `TEST_DATABASE_URL`에 이 컴퓨터의 **시험용** Postgres 주소를 넣으면 같은 테스트를 Postgres로 돌립니다. 이때 public 스키마를 비웁니다.
