"""TEST_DATABASE_URL 을 주면 같은 테스트를 Postgres 로 돌린다. 테스트마다 public 스키마를 비우므로 시험용 DB 만 쓴다."""
import os

import pytest


@pytest.fixture(autouse=True)
def _database(monkeypatch):
    for name in ("DATABASE_URL", "BREVO_API_KEY", "MAIL_FROM", "SITE_URL", "RECOVER_DELAY"):
        monkeypatch.delenv(name, raising=False)
    if url := os.environ.get("TEST_DATABASE_URL"):
        import psycopg
        assert "127.0.0.1" in url, "이 컴퓨터의 시험용 DB 만 쓸 수 있습니다"
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute("drop schema public cascade")
            conn.execute("create schema public")
        monkeypatch.setenv("DATABASE_URL", url)
