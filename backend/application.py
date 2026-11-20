"""Application factory. No DB connections, migrations or real calls on import."""

from contextlib import asynccontextmanager

from anyio import to_thread
from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.core.config import Settings
from backend.infrastructure.database.session import Database
from backend.core.http_security import RequestGuard
from backend.infrastructure.redis.rate_limiter import RateLimiter
from backend.modules.auth.service import AuthService
from backend.modules.sources.service import SourceService
from backend.modules.model_configs.routes import chat_router
from backend.modules.extraction.routes import extraction_router
from backend.modules.library.routes import library_router
from backend.infrastructure.models.chat_gateway import KeyVault, ModelGateway
from backend.modules.model_configs.service import ModelService
from backend.modules.extraction.service import ExtractionService
from backend.modules.library.service import LibraryService
from backend.infrastructure.redis.task_signal import TaskSignal
from backend.modules.references.routes import reference_router
from backend.modules.retrieval.keyword_routes import keyword_router
from backend.modules.answers.routes import answer_router
from backend.modules.references.service import ReferenceService
from backend.modules.retrieval.service import RetrievalService
from backend.modules.answers.jobs import AnswerJobService
from backend.modules.answers.service import AnswerService
from backend.infrastructure.models.embedding_gateway import EmbeddingGateway
from backend.modules.model_configs.embedding_service import EmbeddingConfigService
from backend.modules.retrieval.embedding_jobs import EmbeddingJobService
from backend.modules.retrieval.previews import RetrievalPreviewService
from backend.modules.model_configs.embedding_routes import embedding_router
from backend.modules.retrieval.routes import retrieval_router
from backend.modules.image_imports.routes import image_router
from backend.infrastructure.storage.images import LocalImageStorage
from backend.modules.image_imports.service import ImageImportService
from backend.modules.link_imports.service import LinkImportService
from backend.modules.link_imports.routes import link_router
from backend.modules.interviews.routes import interview_router
from backend.modules.interviews.service import InterviewService
from backend.modules.learning.service import LearningService
from backend.modules.learning.routes import learning_router
from backend.modules.study.routes import study_router
from backend.modules.study.service import StudyService
from backend.modules.profile.service import ProfileService
from backend.modules.profile.routes import profile_router
from backend.modules.memory.routes import memory_router
from backend.modules.memory.service import MemoryService
from backend.modules.mock_interviews.routes import mock_interview_router
from backend.modules.mock_interviews.service import MockInterviewService
from backend.modules.practice.routes import practice_router
from backend.modules.practice.service import PracticeService
from backend.modules.voice_interviews.service import VoiceService
from backend.modules.voice_interviews.routes import voice_router

from backend.core.exception_handlers import register_exception_handlers
from backend.core.health import health_router
from backend.modules.auth.routes import auth_router
from backend.modules.sources.routes import source_router


def create_app(settings: Settings | None = None, *, database=None, limiter=None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(application):
        config.validate()
        db = database or Database(config)
        rates = limiter or RateLimiter(config)
        signal = TaskSignal(config)
        answer_signal = TaskSignal(config, purpose="answer")
        retrieval_signal = TaskSignal(config, purpose="retrieval")
        interview_signal = TaskSignal(config, purpose="interview")
        study_signal = TaskSignal(config, purpose="study")
        try:
            try:
                await to_thread.run_sync(db.verify_runtime)
            except Exception:
                raise RuntimeError(
                    "数据库初始化失败：请检查独立运行角色、APP_DB_* 配置和待执行迁移；未启动 API。"
                ) from None
            application.state.db = db
            application.state.rates = rates
            application.state.auth = AuthService(db, config)
            storage = LocalImageStorage(config.upload_root)
            application.state.sources = SourceService(db, storage)
            application.state.image_imports = ImageImportService(db, storage, signal)
            application.state.gateway = ModelGateway(KeyVault(config.model_encryption_key))
            application.state.link_imports = LinkImportService(db, application.state.gateway.vault)
            application.state.models = ModelService(db, application.state.gateway)
            application.state.extractions = ExtractionService(db, signal)
            application.state.library = LibraryService(db)
            application.state.references = ReferenceService(db)
            application.state.retrieval = RetrievalService(db)
            application.state.answer_jobs = AnswerJobService(db, answer_signal)
            application.state.answers = AnswerService(db)
            application.state.embedding_gateway = EmbeddingGateway(application.state.gateway.vault)
            application.state.embedding_configs = EmbeddingConfigService(db, application.state.embedding_gateway)
            application.state.embedding_jobs = EmbeddingJobService(db, retrieval_signal)
            application.state.retrieval_previews = RetrievalPreviewService(db, retrieval_signal)
            application.state.interviews = InterviewService(db, interview_signal)
            application.state.learning = LearningService(db)
            application.state.study = StudyService(db, study_signal)
            application.state.profile = ProfileService(db, answer_signal)
            application.state.memory = MemoryService(db)
            application.state.practice = PracticeService(db, answer_signal)
            application.state.mock_interviews = MockInterviewService(db, answer_signal, application.state.practice)
            application.state.voice_interviews = VoiceService(db, application.state.gateway.vault, config, application.state.mock_interviews)
            yield
        finally:
            await to_thread.run_sync(db.close)
            await to_thread.run_sync(rates.close)
            await to_thread.run_sync(signal.close)
            await to_thread.run_sync(answer_signal.close)
            await to_thread.run_sync(retrieval_signal.close)
            await to_thread.run_sync(interview_signal.close)
            await to_thread.run_sync(study_signal.close)

    application = FastAPI(title="InterviewFlow API", version="0.3.0", lifespan=lifespan)
    application.include_router(chat_router(config))
    application.include_router(extraction_router(config))
    application.include_router(library_router(config))
    application.include_router(reference_router(config))
    application.include_router(keyword_router(config))
    application.include_router(answer_router(config))
    application.include_router(embedding_router(config))
    application.include_router(retrieval_router(config))
    application.include_router(image_router(config))
    application.include_router(link_router(config))
    application.include_router(interview_router(config))
    application.include_router(learning_router(config))
    application.include_router(study_router(config))
    application.include_router(profile_router(config))
    application.include_router(memory_router(config))
    application.include_router(mock_interview_router(config))
    application.include_router(practice_router(config))
    application.include_router(voice_router(config))
    application.add_middleware(RequestGuard, settings=config)
    application.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts))

    register_exception_handlers(application)
    application.include_router(health_router(config))
    application.include_router(auth_router(config))
    application.include_router(source_router(config))

    return application
