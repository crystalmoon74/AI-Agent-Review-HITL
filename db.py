"""사용자, 부서, 세션, 건 목록, 발송함, 감사 기록 테이블.

로컬은 SQLite 파일, 배포는 Postgres(DATABASE_URL)를 쓴다. SQL 은 둘 다에서 도는 문법만 쓴다.
업무 내용과 진행 상태는 체크포인트가 가지고 있고, cases 는 누구 건인지만 안다.
"""
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

_TABLES = {
    "departments": "id text primary key, name text not null unique",
    # role: user | admin | demo, status: pending | active | suspended
    "users": """id text primary key, email text unique, password text, name text not null, department_id text,
        role text not null default 'user', status text not null default 'pending', is_ax integer not null default 0,
        email_verified integer not null default 0, created_at text not null""",
    "sessions": "token_hash text primary key, user_id text not null, expires_at text not null",
    "email_tokens": "token_hash text primary key, user_id text not null, expires_at text not null",
    # needs_review: 한 번이라도 AX 담당자에게 갔는지
    "cases": """id text primary key, owner_id text not null, demo integer not null, created_at text not null,
        needs_review integer not null default 0, finished integer not null default 0""",
    "usage": "day text not null, key text not null, n integer not null, primary key (day, key)",
    "audit": "at text not null, actor_id text not null, action text not null, target text not null, detail text not null",
    # mail: off(보내지 않음) | queued | sending | sent | failed | unknown(보내던 중 서버가 꺼짐)
    "outbox": """case_id text primary key, requester_id text not null, title text not null, grade text not null,
        notice text not null, document text not null, backlog integer not null, mail text not null, published_at text not null""",
}
_CHECKPOINT_TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def database_url() -> str | None:
    return os.environ.get("DATABASE_URL") or None


class _Base:
    def all(self, sql: str, *args) -> list[dict]:
        with self._tx() as run:
            return [dict(r) for r in run(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        rows = self.all(sql, *args)
        return rows[0] if rows else None

    def run(self, sql: str, *args) -> int:
        """바꾼 줄 수를 돌려준다."""
        with self._tx() as run:
            return run(sql, args).rowcount

    def audit(self, actor_id: str, action: str, target: str, detail: str = "") -> None:
        self.run("insert into audit values (?,?,?,?,?)", now(), actor_id, action, target, detail)

    def take(self, limits: dict[str, int]) -> str | None:
        """오늘 사용량을 1씩 올린다. 하나라도 한도를 넘으면 모두 되돌리고 그 이름을 돌려준다."""
        try:
            with self._tx() as run:
                for key, limit in limits.items():
                    row = run("""insert into usage values (?,?,1) on conflict (day, key) do update set n = usage.n + 1
                                 returning n""", (now()[:10], key)).fetchall()[0]
                    if row["n"] > limit:
                        raise _Full(key)
        except _Full as e:
            return str(e)
        return None

    def forget_old_usage(self, days: int = 7) -> None:
        """한도 기록에는 접속 주소가 들어 있으므로 오래 두지 않는다."""
        self.run("delete from usage where day < ?", (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()[:10])


class _Full(Exception):
    pass


class Database(_Base):
    """SQLite 파일."""

    def __init__(self, path: str):
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._tx() as run:
            for name, columns in _TABLES.items():
                run(f"create table if not exists {name} ({columns})")
            if "email_verified" not in {r["name"] for r in run("pragma table_info(users)").fetchall()}:   # M3 에서 만든 파일
                run("alter table users add column email_verified integer not null default 0")
            if "mail" not in {r["name"] for r in run("pragma table_info(outbox)").fetchall()}:
                run("alter table outbox rename column mail_status to mail")
                run("update outbox set mail = 'off'")

    @contextmanager
    def _tx(self):
        with self._lock, self._conn:
            yield lambda sql, args=(): self._conn.execute(sql, args)

    def close(self) -> None:
        self._conn.close()


class Postgres(_Base):
    """Supabase 등 Postgres. 체크포인터와 연결을 나눠 쓴다."""

    def __init__(self, url: str):
        from psycopg.rows import dict_row
        from psycopg_pool import ConnectionPool
        # 연결 풀러 뒤에서도 되도록 prepared statement 는 쓰지 않는다. 쉬는 동안 끊긴 연결은 check 가 걸러 낸다
        self.pool = ConnectionPool(url, min_size=1, max_size=8, timeout=20, max_idle=120, check=ConnectionPool.check_connection,
                                   kwargs={"autocommit": True, "prepare_threshold": None, "row_factory": dict_row}, open=True)
        with self._tx() as run:
            for name, columns in _TABLES.items():
                run(f"create table if not exists {name} ({columns})")
        self.lock_down(_TABLES)

    def saver(self):
        from langgraph.checkpoint.postgres import PostgresSaver
        saver = PostgresSaver(self.pool)
        saver.setup()
        self.lock_down(_CHECKPOINT_TABLES)
        return saver

    def lock_down(self, tables) -> None:
        """Supabase 는 public 테이블을 공개 API 로도 내보낸다. RLS 를 켜고 허용 규칙을 두지 않아, 주인인 이 서버만 읽게 한다."""
        with self._tx() as run:
            for name in tables:
                run(f"alter table {name} enable row level security")

    @contextmanager
    def _tx(self):
        with self.pool.connection() as conn, conn.transaction():
            yield lambda sql, args=(): conn.execute(sql.replace("?", "%s"), args)

    def close(self) -> None:
        self.pool.close()


def open_database(folder: str | Path):
    """DATABASE_URL 이 있으면 Postgres, 없으면 folder 안의 SQLite. (저장소, 체크포인터)를 돌려준다."""
    if url := database_url():
        db = Postgres(url)
        return db, db.saver()
    if os.environ.get("RENDER"):   # 디스크가 재시작할 때 지워진다. 조용히 데이터를 잃느니 켜지 않는다
        raise RuntimeError("DATABASE_URL 이 없습니다. Render 의 Environment 에 Supabase 의 Session pooler 주소를 넣어 주세요")
    from langgraph.checkpoint.sqlite import SqliteSaver
    folder = Path(folder)
    folder.mkdir(exist_ok=True)
    return Database(str(folder / "app.db")), SqliteSaver(sqlite3.connect(folder / "checkpoints.db", check_same_thread=False))
