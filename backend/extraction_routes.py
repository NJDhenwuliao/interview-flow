"""HTTP boundary for the private extraction workflow."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request

from .extraction_schema import ExtractionCreate, ModelInput, ModelUpdate, PaidConsent, ReviewInput
from .library_schema import LibraryFilter, QuestionEdit, ClassificationEdit, MergeInput, TermCreate, WithdrawInput
from .image_routes import PublicationRetry


def extraction_router(config):
    router = APIRouter(prefix="/api/v1")

    def token(request):
        return request.cookies.get(config.cookie_name)

    def write(request, scope="extraction-write", limit=60, window=60):
        user = request.app.state.auth.me(token(request))
        request.app.state.rates.check(scope, str(user["id"]), limit, window)

    @router.get("/model-configs")
    def models(request: Request):
        return request.app.state.models.list(token(request))

    @router.post("/model-configs", status_code=201)
    def create_model(payload: ModelInput, request: Request):
        write(request)
        return request.app.state.models.save(token(request), payload)

    @router.patch("/model-configs/{config_id}")
    def update_model(config_id: UUID, payload: ModelUpdate, request: Request):
        write(request)
        return request.app.state.models.save(token(request), payload, config_id)

    @router.delete("/model-configs/{config_id}", status_code=204)
    def delete_model(config_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.models.remove(token(request), config_id, row_version)

    @router.post("/model-configs/{config_id}/probe")
    def probe(config_id: UUID, payload: PaidConsent, request: Request):
        write(request, "model-probe", 3, 60)
        write(request, "model-probe-day", 20, 86400)
        return request.app.state.models.probe(token(request), config_id)

    @router.post("/sources/{source_id}/extractions", status_code=202)
    def create(source_id: UUID, payload: ExtractionCreate, request: Request,
               idempotency_key: Annotated[UUID, Header()]):
        write(request)
        request.app.state.gateway.vault.cipher()
        return request.app.state.extractions.create(token(request), source_id, payload, idempotency_key)

    @router.get("/extractions")
    def jobs(request: Request, source: UUID | None = None,
             page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.extractions.list(token(request), source, page)

    @router.get("/extractions/{job_id}")
    def detail(job_id: UUID, request: Request):
        return request.app.state.extractions.detail(token(request), job_id)

    @router.post("/extractions/{job_id}/review")
    def review(job_id: UUID, payload: ReviewInput, request: Request):
        write(request)
        return request.app.state.extractions.review(token(request), job_id, payload)

    @router.delete("/extractions/{job_id}", status_code=204)
    def cancel(job_id: UUID, request: Request, row_version: Annotated[int, Query(ge=1)]):
        write(request)
        request.app.state.extractions.cancel(token(request), job_id, row_version)

    @router.post("/extractions/{job_id}/withdraw")
    def withdraw(job_id: UUID, payload: WithdrawInput, request: Request):
        write(request)
        return request.app.state.extractions.withdraw(token(request), job_id, payload)

    @router.post("/extractions/{job_id}/confirm-automatic")
    def confirm_automatic(job_id: UUID, payload: PublicationRetry, request: Request):
        write(request)
        return request.app.state.extractions.confirm_automatic(token(request), job_id, payload.row_version)

    @router.get("/questions")
    def questions(request: Request, filters: Annotated[LibraryFilter, Query()]):
        return request.app.state.library.list(token(request), filters)

    @router.get("/library-terms")
    def terms(request: Request):
        return request.app.state.library.terms(token(request))

    @router.post("/library-terms", status_code=201)
    def create_term(request: Request, payload: TermCreate):
        write(request)
        return request.app.state.library.create_term(token(request), payload)

    @router.get("/questions/{qid}")
    def question(qid: UUID, request: Request):
        return request.app.state.library.detail(token(request), qid)

    @router.get("/questions/{qid}/sources")
    def question_sources(qid: UUID, request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.library.sources(token(request), qid, page)

    @router.get("/questions/{qid}/history")
    def history(qid: UUID, request: Request, page: Annotated[int, Query(ge=1, le=100000)] = 1):
        return request.app.state.library.history(token(request), qid, page)

    @router.get("/questions/{qid}/duplicates")
    def duplicates(qid: UUID, request: Request):
        return request.app.state.library.duplicates(token(request), qid)

    @router.patch("/questions/{qid}")
    def edit(qid: UUID, payload: QuestionEdit, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.edit(token(request), qid, payload, idempotency_key)

    @router.post("/questions/{qid}/classifications")
    def classify(qid: UUID, payload: ClassificationEdit, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.classify(token(request), qid, payload, idempotency_key)

    @router.post("/questions/{qid}/merge")
    def merge(qid: UUID, payload: MergeInput, request: Request, idempotency_key: Annotated[UUID, Header()]):
        write(request)
        return request.app.state.library.merge(token(request), qid, payload, idempotency_key)

    return router
