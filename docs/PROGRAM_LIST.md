# 프로그램 목록

파일을 만들거나 바꿀 때마다 갱신한다. 마지막 갱신: 2026-12-31

**상태:** 예정 → 초안(실행·검증 전) → 완료(테스트 통과, [TEST_LOG](TEST_LOG.md)에 기록)

## 직접 작성하는 프로그램

| 파일 | 역할 | 단계 | 상태 |
|---|---|---|---|
| `masking.py` | 개인정보 6종 가리기. 원본 `mask.ts`를 Python으로 옮김 | M1 | 완료 |
| `grading.py` | C1~C8 점수로 등급과 신뢰도 계산. 원본 `grading.ts`를 Python으로 옮김 | M1 | 완료 |
| `gate.py` | 멈춤 기준 계산 | M1 | 완료 |
| `agent.py` | LangGraph 그래프, LLM 노드, 사람 확인, 내보내기 | M1 | 완료 |
| `schemas.py` | LLM이 채울 칸(분석, 판정, PRD) 정의 | M1 | 완료 |
| `documents.py` | PRD, 사유 리포트, 통보문 만들기와 필수 섹션 검사 | M1 | 완료 |
| `outbox.py` | 발송함과 백로그. 같은 건은 한 번만 기록 | M1 | 완료 |
| `evaluate.py` | 평가셋 실행(`run`)과 기준별 개입률, 미탐, 오탐 비교(`report`) | M2 | 완료 |
| `app.py` | FastAPI 서버. 건 처리, 승인, 사용자 관리 API와 화면 제공. 실행 한도, 재시작 뒤 이어 가기 | M3 | 완료 |
| `auth.py` | 회원가입, 로그인, 역할(요청자·AX 담당자·관리자·체험) 권한. 첫 관리자 지정 명령 | M3 | 완료. M4에서 이메일 확인 추가 |
| `db.py` | 사용자, 부서, 로그인 세션, 건, 사용량, 발송함, 감사 기록 테이블. 로컬은 SQLite, 배포는 Postgres | M3, M4 | 완료 |
| `web/` | STEP 1~5, 승인 대기함, 검토 상세, 사용자 목록, 부서, 발송함, 기준 검증 화면. 아래 표에 파일별로 정리 | M3 | 완료 |
| `seed_local.py` | 로컬 시험 계정 만들기. 배포에서는 쓰지 않음 | M3 | 완료 |
| `mailer.py` | 이메일 확인, 요청자 결과 메일, AX 담당자 알림(Brevo). 한 번만 보내기와 재발송 | M4 | 완료 |
| `render.yaml` | Render 배포 설정 | M4 | 완료 |
| `.github/workflows/` | `test.yml` 자동 테스트(SQLite, Postgres), `pages.yml` 화면 배포 | M4 | 완료 |
| `tests/` | 자동 테스트. `test_agent.py`, `test_gate.py`, `test_ported.py`, `test_evaluate.py`, `test_app.py`, `test_mail.py`, LLM 대역 `fakes.py` | M1~M4 | 완료(92건) |

`python -m pytest`로 전체 테스트를 실행한다(LLM 비용 없음).

### 화면 파일(`web/`)

| 파일 | 역할 |
|---|---|
| `index.html`, `css/app.css` | 틀과 디자인. 색은 CSS 변수로 모음 |
| `js/main.js` | 화면 이동, 메뉴, 주기적 갱신 |
| `js/api.js`, `js/config.js` | API 호출과 로그인 상태, API 주소 |
| `js/dom.js`, `js/parts.js` | 공통 도구(확인 창, Markdown 정화)와 공통 표시 |
| `js/public.js` | 첫 화면, 로그인, 회원가입, 기준 검증 |
| `js/requester.js` | 내 업무, STEP 1~5, 다운로드 |
| `js/reviewer.js` | 승인 대기함, 검토 상세, 발송함 |
| `js/admin.js` | 사용자 목록과 AX 담당자 지정, 부서 |

## 데이터와 설정

| 파일 | 역할 | 출처 | 상태 |
|---|---|---|---|
| `rules/grading_rules.json` | 등급 규칙 `grading.v1` | 원본 복사 | 그대로 사용 |
| `prompts/analyze.v1.md` | 분석 프롬프트 | 원본 복사 | 그대로 사용 |
| `prompts/assess.v2.md` | 판정 프롬프트 | 원본 v1 + 담당자 지시 블록 | 완료 |
| `prompts/prd.v2.md` | PRD 프롬프트 | 원본 v1 + 담당자 지시 블록 | 완료 |
| `rules/prd_sections.json` | PRD 15개 섹션과 필수 칸 | 원본 복사 | 그대로 사용 |
| `tests/golden/original.json` | 원본 TypeScript의 실행 결과 | 원본을 실행해 생성 | 완료 |
| `data/evalset.csv` | 평가 입력과 정답 24건 | 원본 5건 + 새로 작성 19건 | 완료. 정답 확정 |
| `data/eval_run1.json`, `data/eval_run2.json` | 평가 2회의 판정 결과(개인정보는 가려짐) | `evaluate.py run`으로 생성 | 완료 |
| `requirements.txt`, `requirements-dev.txt` | 패키지 목록 | 새로 작성 | 완료. 버전 고정 |
| `.env.example`, `.gitignore` | 환경변수 예시, 올리지 않을 파일 | 새로 작성 | 완료 |
| `docs/img/` | 보고서에 쓴 화면 캡처 14장. 가상 계정만 나온다 | 로컬 서버에서 캡처 | 완료 |

## 외부 라이브러리 사본

| 파일 | 역할 | 버전 |
|---|---|---|
| `web/vendor/marked.esm.js` | Markdown 변환 | 18.4.1 |
| `web/vendor/purify.es.mjs` | HTML 정화 | 3.5.1 |

라이선스 파일은 같은 폴더에 있다.
