"""Opt-in committed fixtures in an EMPTY isolated database; never a business DB.

PGDATABASE must start with interview_check_, PGPORT must not be 5432.
Run: python -m backend.tests.interview_concurrency_check
Synthetic fixtures remain in this disposable database for inspection.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from threading import Barrier
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from backend.infrastructure.database.session import Database
from backend.infrastructure.database.migration_config import database_url
from backend.core.errors import ApiError
from backend.modules.interviews.runtime import InterviewRuntime, ExecutionBlocked
from backend.modules.interviews.schemas import InterviewAnswer, InterviewDraft
from backend.modules.interviews.service import InterviewService
from backend.tests.test_interview_database import InterviewDatabaseTests


class RestrictedTestDatabase(Database):
    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def anonymous(self):
        with self.engine.begin() as c:
            c.execute(text("SET LOCAL ROLE interviewflow_app"))
            c.execute(text("SET LOCAL statement_timeout='10s'"))
            c.execute(text("SELECT set_config('app.session_hash','',true)"))
            yield c


def race(callback):
    barrier = Barrier(2)
    def invoke():
        barrier.wait(timeout=10)
        return callback()
    with ThreadPoolExecutor(max_workers=2) as workers:
        return list(workers.map(lambda _: invoke(), range(2)))


def main():
    url = database_url()
    if not url.database.startswith("interview_check_") or url.port == 5432:
        raise SystemExit("Only an explicitly named isolated test database is allowed")
    os.environ["INTERVIEWFLOW_DB_TEST"] = "1"
    engine = create_engine(url, hide_parameters=True)
    try:
        with engine.connect() as c:
            if c.scalar(text("SELECT count(*) FROM app.app_users")):
                raise SystemExit("Concurrency fixture requires an empty synthetic database")
        fixture = InterviewDatabaseTests()
        fixture.setUp()
        try:
            fixture.setup_interview()
            fixture.action("prepare", consent=True)
            fixture.c.commit()
            def claim():
                with engine.begin() as c:
                    c.execute(text("SET LOCAL ROLE interviewflow_worker"))
                    c.execute(text("SET LOCAL statement_timeout='10s'"))
                    return c.scalar(text("SELECT app.claim_interview()"))
            claims = race(claim)
            assert sum(bool(j) for j in claims) == 1, "Double claim"
            fixture.c.execute(text("UPDATE app.interview_runs SET status='queued',lease_token=NULL,lease_until=NULL"))
            fixture.c.commit()
            fixture.tick()
            fixture.c.commit()
            s = fixture.service.detail(fixture.ta, fixture.s["id"])
            fixture.action("confirm", plan_hash=s["plan_hash"])
            fixture.c.commit()
            job = claim()
            runtime = InterviewRuntime(fixture.engine, job, fixture.fake)
            runtime.advance(runtime.read())  # question committed before original worker parks
            fixture.c.commit()
            service = InterviewService(RestrictedTestDatabase(engine))
            s = service.detail(fixture.ta, s["id"])
            def draft():
                try:
                    return service.draft(fixture.ta, s["id"], s["current_item_id"], InterviewDraft(body="并发草稿"))
                except ApiError as error:
                    return error.code
            drafts = race(draft)
            assert sum(x == "DRAFT_CONFLICT" for x in drafts) == 1, "Draft CAS lost update"
            key = uuid4()
            payload = InterviewAnswer(row_version=s["row_version"], body="并发正式回答")
            responses = race(lambda: service.answer(fixture.ta, s["id"], s["current_item_id"], payload, key))
            assert all(x["status"] == "processing" for x in responses)
            assert fixture.c.scalar(text("SELECT count(*) FROM app.interview_answer_versions")) == 1
            try:
                runtime.step("park")
            except (ExecutionBlocked, DBAPIError):
                pass
            else:
                raise AssertionError("Old worker parked over a newly accepted answer")
            fixture.c.commit()
            fixture.tick()
            fixture.c.commit()
            assert fixture.c.scalar(text("SELECT count(*) FROM app.interview_evaluations")) == 1
            assert len(fixture.fake.calls) == 2
            print("PASS: dual claims, draft CAS, same-key submission, answer-before-park fencing and graph recovery")
        finally:
            fixture.doCleanups()
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
