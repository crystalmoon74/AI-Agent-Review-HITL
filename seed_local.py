"""이 컴퓨터에서 화면을 확인할 때 쓰는 가상 계정을 만든다. 공개 서버에서는 실행하지 않는다.

python seed_local.py
"""
from auth import Auth
from db import Database

PASSWORD = "local-test-only"   # 로컬 DB 에만 쓰는 시험용 비밀번호
USERS = [("admin", "관리자", "admin", 0), ("ax1", "AX담당1", "user", 1), ("ax2", "AX담당2", "user", 1), ("user", "요청자", "user", 0), ("new", "가입대기", None, 0)]

if __name__ == "__main__":
    db = Database("var/app.db")
    auth = Auth(db)
    dept = db.one("select id from departments order by name")
    if not dept:
        raise SystemExit("먼저 python app.py 를 한 번 실행해 주세요")
    for login, name, role, ax in USERS:
        auth.signup(f"{login}@local.test", PASSWORD, name, dept["id"])
        if role:
            db.run("update users set status='active', email_verified=1, role=?, is_ax=? where email=?", role, ax, f"{login}@local.test")
        print(f"{login}@local.test  {name}")
