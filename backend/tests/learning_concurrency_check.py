"""Committed synthetic fixtures only in an explicitly named isolated database."""
from uuid import uuid4
from sqlalchemy import create_engine, text
from backend.infrastructure.database.migration_config import database_url
from backend.core.errors import ApiError
from backend.modules.learning.schemas import ReviewCreate, ReviewStart, ReviewComplete, ReviewAction
from backend.modules.learning.service import LearningService
from backend.tests.test_learning_database import LearningDatabaseTests
from backend.tests.interview_concurrency_check import RestrictedTestDatabase, race


def main():
    url = database_url()
    if url.port == 5432 or not url.database.startswith("learning_check_"):
        raise SystemExit("Only an explicitly named isolated test database is allowed")
    engine = create_engine(url, hide_parameters=True)
    with engine.connect() as c:
        if c.scalar(text("SELECT count(*) FROM app.app_users")):
            raise SystemExit("An empty synthetic database is required")
    fixture = LearningDatabaseTests()
    fixture.setUp()
    try:
        fixture.setup_learning()
        fixture.c.commit()
        service = LearningService(RestrictedTestDatabase(engine))
        payload = ReviewCreate(question_id=fixture.qid, question_version_id=fixture.qv)
        added = race(lambda: service.write(fixture.ta,"review_add",fixture.qid,payload,uuid4()))
        assert added[0]["review"]["id"] == added[1]["review"]["id"], "Duplicate active tasks"
        t = added[0]["review"]
        a = service.write(fixture.ta,"start",t["id"],ReviewStart(row_version=t["row_version"]),uuid4())["attempt"]
        complete = ReviewComplete(row_version=a["row_version"],task_row_version=t["row_version"],
                                  recall_grade="independent",used_hint=False,allow_without_reference=True)
        key = uuid4()
        completed = race(lambda: service.write(fixture.ta,"complete",a["id"],complete,key))
        assert completed[0]["attempt"]["next_review"]["id"] == completed[1]["attempt"]["next_review"]["id"]
        with engine.connect() as c:
            assert c.scalar(text("SELECT count(*) FROM app.study_events WHERE event_kind='review_completed'")) == 1
            assert c.scalar(text("SELECT count(*) FROM app.review_tasks WHERE parent_task_id=:id"),{"id":t["id"]}) == 1
        following = completed[0]["attempt"]["next_review"]
        a = service.write(fixture.ta,"start",following["id"],ReviewStart(row_version=following["row_version"]),uuid4())["attempt"]
        complete = complete.model_copy(update={"row_version":a["row_version"],"task_row_version":following["row_version"]})
        def competing_complete():
            try:
                return service.write(fixture.ta,"complete",a["id"],complete,uuid4())
            except ApiError as error:
                return error.code
        responses = race(competing_complete)
        assert sum(isinstance(x,dict) for x in responses) == 1, "Different keys completed the same cycle twice"
        following = next(x["attempt"]["next_review"] for x in responses if isinstance(x,dict))
        a = service.write(fixture.ta,"start",following["id"],ReviewStart(row_version=following["row_version"]),uuid4())["attempt"]
        complete = complete.model_copy(update={"row_version":a["row_version"],"task_row_version":following["row_version"]})
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        barrier = Barrier(2)
        def competing_pause_complete(pause):
            barrier.wait(timeout=10)
            try:
                return service.write(fixture.ta,"pause" if pause else "complete",
                    following["id"] if pause else a["id"],
                    ReviewAction(row_version=following["row_version"]) if pause else complete,uuid4())
            except ApiError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(competing_pause_complete,(True,False)))
        assert sum(isinstance(x,dict) for x in responses) == 1, "Pause and complete both succeeded"
        print("PASS: simultaneous add, same/different-key complete, unique successor, pause/complete fencing")
    finally:
        fixture.doCleanups()
        engine.dispose()


if __name__ == "__main__":
    main()
