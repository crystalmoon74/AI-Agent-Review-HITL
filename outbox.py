"""발송함. 결과가 실제로 나가는 곳이다. 요청자에게 공개되고, 메일은 mailer 가 여기 적힌 것만 보낸다."""
from db import Database, now


class Outbox:
    def __init__(self, db):
        self._db = Database(db) if isinstance(db, str) else db

    def publish(self, case_id: str, requester_id: str, title: str, grade: str, notice: str, document: str) -> dict:
        """case_id 가 기본 키라서, 노드가 다시 실행돼도 처음 나간 내용이 그대로 남고 두 번 나가지 않는다."""
        self._db.run("insert into outbox values (?,?,?,?,?,?,?,?,?) on conflict (case_id) do nothing",
                     case_id, requester_id, title, grade, notice, document, int(grade in "ABC"), "queued", now())
        return self.get(case_id)

    def get(self, case_id: str) -> dict | None:
        return self._db.one("select * from outbox where case_id = ?", case_id)

    def all(self) -> list[dict]:
        return self._db.all("select * from outbox order by published_at desc")

    def move(self, case_id: str, before: tuple[str, ...], after: str) -> bool:
        """메일 상태를 before 에서 after 로 바꾼다. 동시에 불러도 한 번만 True 다."""
        marks = ",".join("?" * len(before))
        return bool(self._db.run(f"update outbox set mail = ? where case_id = ? and mail in ({marks})", after, case_id, *before))

    def delete(self, case_id: str) -> None:
        self._db.run("delete from outbox where case_id = ?", case_id)

    def count(self) -> int:
        return self._db.one("select count(*) as n from outbox")["n"]

    def close(self) -> None:
        self._db.close()
