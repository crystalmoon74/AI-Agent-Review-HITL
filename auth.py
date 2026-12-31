"""로그인과 역할. 역할은 요청자(user), 관리자(admin), 체험(demo)이고 AX 담당자는 따로 표시한다(is_ax).

첫 관리자 지정:  python auth.py admin <가입한 이메일>   (DATABASE_URL 이 있으면 그 저장소에 적용)
"""
import hashlib
import hmac
import re
import secrets
import sys
import threading
import uuid
from datetime import datetime, timedelta, timezone

from db import now, open_database

SESSION_HOURS = 12
MIN_PASSWORD = 10
CONFIRM_HOURS = 24
# 하루에 틀릴 수 있는 횟수. 이메일만으로 잠그면 남이 일부러 잠글 수 있어, 같은 접속 주소에서 틀린 횟수를 먼저 본다
LOGIN_TRIES = 10       # 이메일 + 접속 주소
LOGIN_TRIES_IP = 50    # 접속 주소
LOGIN_TRIES_EMAIL = 200
_PUBLIC = ("id", "email", "name", "department_id", "role", "status", "is_ax", "email_verified", "created_at")
_scrypt = threading.Semaphore(2)   # 한 번에 16MB 를 쓰므로, 요청이 몰려도 작은 서버의 메모리가 넘치지 않게 한다


class AuthError(Exception):
    def __init__(self, message: str, code: int = 400):
        super().__init__(message)
        self.code = code


def _hash(password: str, salt: bytes) -> str:
    with _scrypt:
        return salt.hex() + ":" + hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def public(user: dict) -> dict:
    return {k: user[k] for k in _PUBLIC}


class Auth:
    def __init__(self, db):
        self.db = db
        self._dummy = _hash("x", secrets.token_bytes(16))

    # ── 가입과 로그인 ──
    def signup(self, email: str, password: str, name: str, department_id: str) -> tuple[str, str] | None:
        """이미 있는 이메일이어도 같은 응답을 준다. 누가 가입했는지 알아낼 수 없게 하기 위해서다.

        이메일 확인이 필요하면 (이메일, 확인 토큰)을 돌려준다. 메일을 보내는 것은 부르는 쪽이 한다.
        """
        email, name = email.strip().lower(), name.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise AuthError("이메일 형식을 확인해 주세요")
        if len(password) < MIN_PASSWORD:
            raise AuthError(f"비밀번호는 {MIN_PASSWORD}자 이상으로 정해 주세요")
        if not name:
            raise AuthError("이름을 입력해 주세요")
        if not self.db.one("select 1 from departments where id = ?", department_id):
            raise AuthError("부서를 골라 주세요")
        # 승인도 확인도 되기 전이면 다시 신청할 수 있다. 남이 먼저 내 주소로 신청해 두어도 내가 새로 신청하면 된다
        self.db.run("""insert into users (id, email, password, name, department_id, created_at) values (?,?,?,?,?,?)
                       on conflict (email) do update set password = excluded.password, name = excluded.name, department_id = excluded.department_id
                       where users.status = 'pending' and users.email_verified = 0""",
                    uuid.uuid4().hex, email, _hash(password, secrets.token_bytes(16)), name, department_id, now())
        user = self.db.one("select id, status, email_verified from users where email = ?", email)
        return self.confirm_token(user["id"]) if user["status"] == "pending" and not user["email_verified"] else None

    def confirm_token(self, user_id: str) -> tuple[str, str] | None:
        user = self.db.one("select email, email_verified from users where id = ? and role != 'demo'", user_id)
        if not user or user["email_verified"]:
            return None
        token = secrets.token_urlsafe(32)
        expires = (datetime.now(timezone.utc) + timedelta(hours=CONFIRM_HOURS)).isoformat(timespec="seconds")
        self.db.run("delete from email_tokens where user_id = ? or expires_at < ?", user_id, now())   # 앞서 보낸 주소는 못 쓰게 한다
        self.db.run("insert into email_tokens values (?,?,?)", _token_hash(token), user_id, expires)
        return user["email"], token

    def confirm(self, token: str, password: str, ip: str) -> None:
        """메일을 받은 사람과 비밀번호를 정한 사람이 같은지 함께 확인한다.

        주소만 열어도 확인되면, 남이 내 이메일로 신청한 계정을 내가 모르고 확인해 줄 수 있다.
        """
        if self.db.take({f"confirm-ip:{ip}": LOGIN_TRIES_IP}):
            raise AuthError("오늘은 더 시도할 수 없습니다", 429)
        user = self.db.one("select u.id, u.password from email_tokens t join users u on u.id = t.user_id where t.token_hash = ? and t.expires_at > ?",
                           _token_hash(token), now())
        if not user:
            raise AuthError("쓸 수 없는 주소입니다. 기한이 지났거나 새 메일을 보냈다면 가장 나중에 받은 메일을 열어 주세요")
        if not self._match(user["password"], password):
            raise AuthError("가입할 때 정한 비밀번호와 다릅니다")
        self.db.run("update users set email_verified = 1 where id = ?", user["id"])
        self.db.run("delete from email_tokens where user_id = ?", user["id"])

    @staticmethod
    def _match(stored: str, password: str) -> bool:
        return hmac.compare_digest(stored, _hash(password, bytes.fromhex(stored.split(":")[0])))

    def login(self, email: str, password: str, ip: str) -> tuple[str, dict]:
        email = email.strip().lower()
        limits = {f"login:{email}:{ip}": LOGIN_TRIES, f"login-ip:{ip}": LOGIN_TRIES_IP, f"login:{email}": LOGIN_TRIES_EMAIL}
        for key, limit in limits.items():
            used = self.db.one("select n from usage where day = ? and key = ?", now()[:10], key)
            if used and used["n"] >= limit:
                raise AuthError("로그인 시도가 많아 오늘은 잠겼습니다. 관리자에게 문의해 주세요", 429)
        user = self.db.one("select * from users where email = ?", email)
        stored = user["password"] if user else self._dummy   # 없는 이메일도 같은 시간이 걸리게 한다
        ok = self._match(stored, password)
        if not (user and ok):
            self.db.take(limits)
            raise AuthError("이메일 또는 비밀번호가 맞지 않습니다", 401)
        if user["status"] == "pending":
            raise AuthError("관리자의 가입 승인을 기다리고 있습니다", 403)
        if user["status"] != "active":
            raise AuthError("사용이 정지된 계정입니다. 관리자에게 문의해 주세요", 403)
        return self._session(user["id"], SESSION_HOURS), public(user)

    def demo(self, days: int) -> tuple[str, dict]:
        """방문자마다 따로 만드는 체험 사용자. 자기가 만든 건만 볼 수 있다."""
        uid = uuid.uuid4().hex
        self.db.run("insert into users (id, name, role, status, created_at) values (?,?,?,?,?)", uid, "체험 사용자", "demo", "active", now())
        return self._session(uid, days * 24), public(self.db.one("select * from users where id = ?", uid))

    def _session(self, user_id: str, hours: int) -> str:
        token = secrets.token_urlsafe(32)   # DB 에는 해시만 남긴다
        expires = (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")
        self.db.run("delete from sessions where expires_at < ?", now())
        self.db.run("insert into sessions values (?,?,?)", _token_hash(token), user_id, expires)
        return token

    def user_of(self, token: str) -> dict | None:
        """요청마다 다시 읽으므로 정지나 권한 변경이 바로 적용된다."""
        user = self.db.one("select u.* from sessions s join users u on u.id = s.user_id where s.token_hash = ? and s.expires_at > ?",
                           _token_hash(token), now())
        return public(user) if user and user["status"] == "active" else None

    def logout(self, token: str) -> None:
        self.db.run("delete from sessions where token_hash = ?", _token_hash(token))

    # ── 관리자가 하는 일 ──
    def change(self, admin: dict, user_id: str, status: str | None = None, role: str | None = None, is_ax: bool | None = None,
               need_verified: bool = False) -> dict:
        user = self.db.one("select * from users where id = ? and role != 'demo'", user_id)
        if not user:
            raise AuthError("없는 사용자입니다", 404)
        if user_id == admin["id"]:
            raise AuthError("본인의 권한은 스스로 바꿀 수 없습니다. 다른 관리자에게 요청해 주세요", 403)
        new = {"status": status or user["status"], "role": role or user["role"], "is_ax": user["is_ax"] if is_ax is None else int(is_ax)}
        if new["status"] not in ("active", "suspended") and new["status"] != user["status"]:
            raise AuthError("바꿀 수 없는 상태입니다")
        if need_verified and user["status"] == "pending" and new["status"] == "active" and not user["email_verified"]:
            raise AuthError("이메일을 확인하지 않은 사용자입니다. 본인이 메일을 열어 확인한 뒤에 승인할 수 있습니다")
        if new["role"] not in ("user", "admin"):
            raise AuthError("알 수 없는 역할입니다")
        if is_ax and new["status"] != "active":
            raise AuthError("활성 상태인 사용자만 AX 담당자로 지정할 수 있습니다")
        if new["status"] != "active":   # 정지하면 승인 권한도 함께 없앤다
            new["is_ax"] = 0
            self.db.run("delete from sessions where user_id = ?", user_id)
        self.db.run("update users set status = ?, role = ?, is_ax = ? where id = ?", new["status"], new["role"], new["is_ax"], user_id)
        changed = ", ".join(f"{k}: {user[k]} → {v}" for k, v in new.items() if user[k] != v)
        if changed:
            self.db.audit(admin["id"], "user.change", user_id, changed)
        return public(self.db.one("select * from users where id = ?", user_id))


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "admin":
        sys.exit(__doc__)
    db, _ = open_database("var")
    n = db.run("update users set role = 'admin', status = 'active' where email = ?", sys.argv[2].strip().lower())
    db.audit("cli", "user.first_admin", sys.argv[2])
    print("관리자로 지정했습니다" if n else "가입한 이메일을 찾지 못했습니다. 먼저 화면에서 회원가입해 주세요")
