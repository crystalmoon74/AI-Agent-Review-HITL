# 배포 방법

| 역할 | 서비스 | 요금제 |
|---|---|---|
| 화면 | GitHub Pages | 무료 |
| API 서버 | Render | 무료(15분 동안 요청이 없으면 잠들고, 깨는 데 최대 1분) |
| 저장소 | Supabase Postgres | 무료(일주일 동안 활동이 적으면 멈춤) |
| 메일 | Brevo | 무료(하루 300통) |

키와 비밀번호는 Render의 환경변수 화면에만 넣습니다. 저장소, 채팅, 화면 코드에는 적지 않습니다. 각 서비스의 메뉴 이름은 조금 다를 수 있습니다.

## 1. Supabase

1. https://supabase.com 에서 **New project**를 누른다. Region은 **Southeast Asia (Singapore)**. DB 비밀번호는 영문과 숫자로만 길게 만들어 보관한다(기호가 있으면 주소에 넣을 때 바꿔 적어야 한다).
2. **Data API**를 켜는 선택지가 보이면 끈다. 이 서비스는 쓰지 않는다. 켜져 있어도 모든 테이블에 RLS가 걸려 있어 읽히지 않는다.
3. 위쪽 **Connect** → **Session pooler**의 주소(포트 5432)를 복사하고 `[YOUR-PASSWORD]`를 비밀번호로 바꾼다. 이 값이 `DATABASE_URL`이다. Direct connection은 IPv6라 Render에서 연결되지 않는다.

## 2. Brevo(메일을 보내려면)

1. https://www.brevo.com 에 가입한다. Organization name은 회사가 없으면 본인 이름이나 프로젝트 이름을 넣는다.
2. **Senders, Domains & Dedicated IPs → Senders**에서 발신 주소를 추가하고 메일로 온 확인을 마친다. 이 주소가 `MAIL_FROM`이다.
3. **SMTP & API → API Keys**에서 키를 만든다. 이 값이 `BREVO_API_KEY`다.

발신 주소가 Gmail처럼 무료 메일이면 받는 사람에게는 `...brevosend.com` 주소로 보이고 스팸함에 들어갈 수 있다. 소유한 도메인을 인증하면 해결된다.

## 3. Render

1. https://render.com 에 GitHub 계정으로 가입한다.
2. **New → Blueprint**에서 이 저장소를 고른다. `render.yaml`의 설정이 채워진다.
3. 비어 있는 값 4개를 넣는다: `OPENAI_API_KEY`, `DATABASE_URL`, `BREVO_API_KEY`, `MAIL_FROM`. 메일을 쓰지 않으면 뒤의 두 개는 비워 둔다.
4. 배포가 끝나면 `https://....onrender.com/api/health`가 `{"ok":true,"store":"postgres","mail":true}`를 보여 준다. `mail`이 `false`이면 `BREVO_API_KEY`나 `MAIL_FROM`이 빠진 것이다. `DATABASE_URL`이 없으면 서버가 켜지지 않는다.

OpenAI 콘솔에서 이 프로젝트의 월 사용 한도도 정해 둔다. 서비스 안에도 하루 100건 한도가 있다.

## 4. GitHub Pages

1. 저장소 **Settings → Pages → Source**를 **GitHub Actions**로 둔다.
2. **Settings → Secrets and variables → Actions → Variables**에 `API_URL` = Render 주소(끝에 `/` 없이)를 넣는다.
3. **Actions → pages → Run workflow**를 누른다.

## 5. 첫 관리자

1. 배포된 화면에서 회원가입하고, 메일을 쓴다면 이메일 확인까지 마친다.
2. Supabase **SQL Editor**에서 가입한 이메일로 바꿔 실행한다.

```sql
update users set role = 'admin', status = 'active' where email = '가입한 이메일';
```

3. 로그인해 **사용자** 화면에서 다른 사람의 가입을 승인하고 AX 담당자를 2명 이상 지정한다.

## 운영할 때 알아 둘 것

- 서버 코드를 고쳤으면 Render에서 **Manual Deploy → Deploy latest commit**을 누른다. 자동 배포로 설정했지만 실제로는 동작하지 않았고 원인은 확인하지 못했다. 화면(`web/`)은 올리면 자동으로 배포된다.
- 과제 제출이나 발표 전에는 데모를 한 번 열어 서버를 깨우고, Supabase 프로젝트가 멈추지 않았는지 본다.
- 새 버전이 배포되는 동안 실행 중이던 건은 90초 뒤 새 서버가 이어서 실행한다.
- 메일이 "확인 필요"이면 나갔는지 알 수 없는 상태다. 자동으로 다시 보내지 않으며 발송함에서 다시 보낼 수 있다.
- 한도를 세는 기록에는 접속 IP와 로그인에 쓴 이메일이 들어 있고 7일 뒤 지운다.
- 비밀번호 재설정 화면은 없다.
- 같은 `github.io` 주소에 있는 다른 페이지와 브라우저 저장 공간을 함께 쓴다. 믿을 수 없는 코드를 같은 계정의 Pages에 올리지 않는다.
