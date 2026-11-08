from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from backend.modules.library.schemas import LibraryFilter
from backend.modules.learning.schemas import LearningSelectionFilter
from backend.modules.learning.schemas import StateInput, NoteCreate, NoteUpdate, VersionInput, ReviewCreate, ReviewAction, ReviewStart, ReviewComplete, InterviewReviews, LearningQuestionFilter, LearningNoteFilter, LearningReviewFilter

Key = Annotated[UUID, Header(alias="Idempotency-Key")]


def learning_router(config):
    router = APIRouter(prefix="/api/v1/learning")

    def token(r):
        return r.cookies.get(config.cookie_name)

    def service(r):
        return r.app.state.learning

    def write(r, note=False):
        u = r.app.state.auth.me(token(r))
        r.app.state.rates.check("learning-write", str(u["id"]), 120, 60)
        if note:
            r.app.state.rates.check("learning-note", str(u["id"]), 30, 60)

    @router.get("/overview")
    def overview(request: Request, filters: Annotated[LibraryFilter, Query()]):
        return service(request).overview(token(request), filters)

    @router.get("/selection")
    def selection(request: Request, filters: Annotated[LearningSelectionFilter, Query()]):
        return service(request).selection(token(request), filters, filters.tab, filters.view)

    @router.get("/questions")
    def questions(request: Request, filters: Annotated[LearningQuestionFilter, Query()]):
        return service(request).questions(token(request), filters, filters.tab)

    @router.get("/questions/{qid}/state")
    def state(qid: UUID, request: Request):
        return service(request).state(token(request), qid)

    @router.put("/questions/{qid}/state")
    def change_state(qid: UUID, payload: StateInput, request: Request, idempotency_key: Key):
        write(request)
        return service(request).write(token(request), "state", qid, payload, idempotency_key)

    @router.get("/questions/{qid}/answers")
    def answers(qid: UUID, request: Request):
        return service(request).answers(token(request), qid)

    @router.get("/notes")
    def notes(request: Request, filters: Annotated[LearningNoteFilter, Query()]):
        return service(request).notes(token(request), filters, filters.question_id)

    @router.post("/notes", status_code=201)
    def create_note(payload: NoteCreate, request: Request, idempotency_key: Key):
        write(request, True)
        return service(request).write(token(request), "note_create", payload.question_id, payload, idempotency_key)

    @router.get("/notes/{nid}")
    def note(nid: UUID, request: Request):
        return service(request).note(token(request), nid)

    @router.patch("/notes/{nid}")
    def edit_note(nid: UUID, payload: NoteUpdate, request: Request, idempotency_key: Key):
        write(request, True)
        return service(request).write(token(request), "note_update", nid, payload, idempotency_key)

    @router.delete("/notes/{nid}")
    def remove_note(nid: UUID, request: Request, idempotency_key: Key, row_version: Annotated[int, Query(ge=1)]):
        write(request, True)
        return service(request).write(token(request), "note_delete", nid, VersionInput(row_version=row_version), idempotency_key)

    @router.get("/reviews")
    def reviews(request: Request, filters: Annotated[LearningReviewFilter, Query()]):
        return service(request).reviews(token(request), filters, filters.view)

    @router.post("/reviews", status_code=201)
    def add_review(payload: ReviewCreate, request: Request, idempotency_key: Key):
        write(request)
        return service(request).write(token(request), "review_add", payload.question_id, payload, idempotency_key)

    def register_action(kind):
        def handler(rid: UUID, payload: ReviewAction, request: Request, idempotency_key: Key):
            write(request)
            return service(request).write(token(request), kind, rid, payload, idempotency_key)
        handler.__name__ = "review_" + kind
        router.add_api_route("/reviews/{rid}/" + kind, handler, methods=["POST"])

    for kind in ("reschedule", "pause", "resume", "configure", "cancel", "rebase"):
        register_action(kind)

    @router.post("/reviews/{rid}/start")
    def start(rid: UUID, payload: ReviewStart, request: Request, idempotency_key: Key):
        write(request)
        return service(request).write(token(request), "start", rid, payload, idempotency_key)

    @router.get("/attempts/{aid}")
    def attempt(aid: UUID, request: Request):
        return service(request).attempt(token(request), aid)

    @router.post("/attempts/{aid}/reveal")
    def reveal(aid: UUID, payload: VersionInput, request: Request, idempotency_key: Key):
        write(request)
        return service(request).reveal(token(request), aid, payload, idempotency_key)

    @router.post("/attempts/{aid}/complete")
    def complete(aid: UUID, payload: ReviewComplete, request: Request, idempotency_key: Key):
        write(request)
        return service(request).write(token(request), "complete", aid, payload, idempotency_key)

    @router.get("/events")
    def events(request: Request, before: Annotated[int | None, Query(ge=1)] = None):
        return service(request).events(token(request), before)

    @router.get("/commands/{key}")
    def receipt(key: UUID, request: Request):
        return service(request).receipt(token(request), key)

    @router.get("/unavailable")
    def unavailable(request: Request):
        return service(request).unavailable(token(request))

    @router.post("/unavailable/{kind}/{rid}/remove")
    def remove(kind: Literal["note", "review", "state"], rid: UUID, payload: VersionInput,
               request: Request, idempotency_key: Key):
        write(request, kind == "note")
        return service(request).write(token(request), "remove_"+kind, rid, payload, idempotency_key)

    @router.post("/interviews/{sid}/reviews")
    def from_interview(sid: UUID, payload: InterviewReviews, request: Request, idempotency_key: Key):
        write(request)
        return service(request).from_interview(token(request), sid, payload, idempotency_key)

    return router
