"""Independent connections; committed fixtures only in an empty study_check_* DB."""
from uuid import uuid4
from sqlalchemy import create_engine, text
from backend.infrastructure.database.migration_config import database_url
from backend.core.errors import ApiError
from backend.modules.study.service import StudyService
from backend.modules.study.schemas import StudySend, StudyNote
from backend.tests.test_study_database import StudyDatabaseTests, RESULT
from backend.tests.interview_concurrency_check import RestrictedTestDatabase, race
import json


def main():
    url = database_url()
    if url.port == 5432 or not url.database.startswith("study_check_"):
        raise SystemExit("Use an explicitly named isolated study_check_* database")
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as c:
        if c.scalar(text("SELECT count(*) FROM app.app_users")):
            raise SystemExit("An empty synthetic database is required")
    fixture = StudyDatabaseTests()
    fixture.setUp()
    try:
        fixture.setup_study(); fixture.preview(); fixture.c.commit()
        service = StudyService(RestrictedTestDatabase(engine))
        payload = StudySend(row_version=fixture.t["row_version"], preview_id=fixture.p["id"],
                            preview_hash=fixture.p["preview_hash"], consent=True)
        key = uuid4()
        results = race(lambda: service.action(fixture.ta, "send", fixture.t["id"], payload, key))
        jid = results[0]["receipt"]["job_id"]
        assert jid == results[1]["receipt"]["job_id"]
        assert str(service.receipt(fixture.ta, key)["job_id"]) == str(jid)
        def worker(sql, params=None):
            with engine.begin() as c:
                c.execute(text("SET LOCAL ROLE interviewflow_worker"))
                return c.scalar(text(sql), params or {})
        claims = race(lambda: worker("SELECT app.claim_study()"))
        assert sum(bool(c) for c in claims) == 1
        claim = next(c for c in claims if c)
        worker("SELECT app.mark_study_started(:id,:l)", {"id": jid, "l": claim["lease_token"]})
        assert worker("SELECT app.finish_study(:id,:l,CAST(:r AS jsonb),'{}',NULL)",
                      {"id": jid, "l": claim["lease_token"], "r": json.dumps(RESULT)})
        assert all(race(lambda: worker("SELECT app.publish_study(:id)", {"id": jid})))
        messages = service.messages(fixture.ta, fixture.t["id"])["items"]
        assert len(messages) == 2
        msg = messages[-1]
        notes = race(lambda: service.action(fixture.ta, "note", msg["id"],
            StudyNote(row_version=msg["row_version"], body="并发导出笔记"), uuid4()))
        assert notes[0]["receipt"]["note_id"] == notes[1]["receipt"]["note_id"]
        t = service.thread(fixture.ta, fixture.t["id"])
        fixture.preview()
        fixture.c.commit()
        payload = StudySend(row_version=t["row_version"], preview_id=fixture.p["id"],
                            preview_hash=fixture.p["preview_hash"], consent=True)
        def competing():
            try:
                return service.action(fixture.ta, "send", t["id"], payload, uuid4())
            except ApiError as error:
                return error.code
        assert sum(isinstance(r, dict) for r in race(competing)) == 1
        print("PASS: same-key send/receipt, exclusive claim, duplicate publication, unique note, different-key send")
    finally:
        fixture.doCleanups(); engine.dispose()


if __name__ == "__main__":
    main()
