# 后端目录与重构说明

更新：2026-10-12。本次按职责整理已有代码，继续采用模块化单体。接口、业务规则、数据库结构和已有运行配置保持兼容。

## 目录导航

```text
backend/
├── main.py                    # 稳定的 Uvicorn 入口，导出 app/create_app
├── application.py             # 应用工厂、生命周期、服务装配与路由注册
├── core/                      # 全局配置、安全、错误、健康检查、共享输入约束
│   ├── config.py
│   ├── paths.py                # 项目根、后端根、提示词与评分规则路径
│   ├── security.py
│   ├── http_security.py
│   ├── errors.py
│   ├── exception_handlers.py
│   ├── health.py
│   └── schemas.py              # InputModel / PaidConsent
├── infrastructure/            # 外部依赖的具体适配
│   ├── database/              # 运行数据库连接、迁移配置、受限检查点
│   ├── redis/                 # 限流、短期任务唤醒
│   ├── models/                # 聊天/视觉/Embedding网关、OpenAI兼容网络请求
│   └── storage/               # 本地图片存储
├── modules/                   # 按业务能力组织
│   ├── auth/                  # 注册、登录、会话、当前个人空间
│   ├── sources/               # 面经原文、版本、重复检查
│   ├── model_configs/         # 用户聊天/视觉/Embedding配置与密钥管理
│   ├── image_imports/         # 图片上传与导入任务
│   ├── extraction/            # 结构化抽取、审核与确认
│   ├── library/               # 标准题、分类、归并、发布
│   ├── references/            # 参考资料、版本与切块
│   ├── retrieval/             # 关键词/向量/混合检索、索引任务与固定预览
│   ├── answers/               # 参考答案、生成任务与答案版本
│   ├── interviews/            # 文字面试、候选题、Graph与运行状态
│   ├── learning/              # 收藏、自评、笔记、复习与排期
│   └── study/                 # 选词学习助手、固定证据与任务运行
├── workers/                   # 三个后台进程实现与共用角色检查
├── cli/                       # 建库、运行角色配置、备份升级管理命令
├── migrations/                # Alembic迁移环境及历史revision
├── prompts/                   # 版本化提示词
├── rubrics/                   # 版本化评分规则
├── evaluation/                # 评测数据构建与离线评测工具
├── tests/                     # 离线与显式启用的SQL测试、并发/浏览器辅助工具
├── extraction_worker.py       # 保留原启动命令的薄入口
├── answer_worker.py           # 保留原启动命令的薄入口
├── retrieval_worker.py        # 保留原启动命令的薄入口
├── create_database.py         # 保留原建库入口
├── provision_runtime.py       # 保留原角色配置入口
└── maintenance_upgrade.py     # 保留原备份升级入口
```

各业务模块通常包含 `routes.py`、`schemas.py`、`service.py`。有额外职责时再增加文件，例如 `interviews/graph.py`、`learning/scheduler.py`、`answers/jobs.py`。模块不强制创建空的 repository/model 层；当前使用显式 SQL、服务事务与 PostgreSQL 窄函数，继续遵循已有风格。

模型设置同时包含聊天/视觉配置与Embedding配置，分别使用 `routes.py` / `embedding_routes.py` 和对应Schema、服务。检索的旧同步关键词预览单独保存在 `keyword_routes.py`，原请求和限流行为保留。

## 常用文件迁移表

| 原位置 | 当前实现位置 |
| --- | --- |
| `backend/main.py` 的应用工厂 | `backend/application.py` |
| `backend/main.py` 的认证、原文接口 | `backend/modules/auth/routes.py`、`sources/routes.py` |
| `backend/app_config.py`、`errors.py`、`security.py` | `backend/core/config.py`、`errors.py`、`security.py` |
| `backend/app_db.py`、`db_config.py` | `backend/infrastructure/database/session.py`、`migration_config.py` |
| `backend/redis_client.py`、`task_signal.py` | `backend/infrastructure/redis/rate_limiter.py`、`task_signal.py` |
| `backend/model_gateway.py`、`embedding_gateway.py`、`openai_compatible.py` | `backend/infrastructure/models/` 下对应网关和协议文件 |
| `backend/image_storage.py` | `backend/infrastructure/storage/images.py` |
| `backend/scoped_checkpoint.py` | `backend/infrastructure/database/checkpoints.py` |
| `backend/services/models.py`、`embedding_configs.py` | `backend/modules/model_configs/service.py`、`embedding_service.py` |
| `backend/services/extractions.py`、`image_imports.py` | `backend/modules/extraction/service.py`、`image_imports/service.py` |
| `backend/services/library.py`、`publication.py` | `backend/modules/library/service.py`、`publication.py` |
| `backend/services/references.py`、`reference_chunking.py` | `backend/modules/references/service.py`、`chunking.py` |
| `backend/services/retrieval.py`、`retrieval_previews.py`、`embedding_jobs.py` | `backend/modules/retrieval/service.py`、`previews.py`、`embedding_jobs.py` |
| `backend/services/answers.py`、`answer_jobs.py` | `backend/modules/answers/service.py`、`jobs.py` |
| `backend/interview_*`、`services/interviews.py`、`interview_candidates.py` | `backend/modules/interviews/` |
| `backend/learning_*`、`services/learning.py`、`review_scheduler.py` | `backend/modules/learning/` |
| `backend/study_*`、`services/study.py` | `backend/modules/study/` |
| 三个 `backend/*_worker.py` 中的实现 | `backend/workers/extraction.py`、`answers.py`、`retrieval.py` |
| 三个管理脚本中的实现 | `backend/cli/` |

旧 `schemas.py` 已拆分为全局输入约束、认证Schema、原文Schema；`ModelInput` / `ModelUpdate` 放入模型配置模块，`PaidConsent` 放入 `core/schemas.py`，`EmbeddingJobCreate` 放入检索模块。`PublicationRetry` 从图片路由移到图片Schema，消除路由之间的类型导入。

历史文档中的旧源码路径仅代表当时的实现位置，查当前代码时使用本表。旧的内部Python导入路径已更新，外部自写脚本如导入了 `backend.services.*`，也需改为当前模块路径。

## 运行方式

原PyCharm解释器、项目根工作目录和环境变量继续使用：

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
.\backend\.venv\Scripts\python.exe -m backend.extraction_worker
.\backend\.venv\Scripts\python.exe -m backend.answer_worker
.\backend\.venv\Scripts\python.exe -m backend.retrieval_worker
```

需要采用新入口时，三个Worker模块分别为 `backend.workers.extraction`、`backend.workers.answers`、`backend.workers.retrieval`；管理入口为 `backend.cli.create_database`、`backend.cli.provision_runtime`、`backend.cli.maintenance_upgrade`。薄入口只转交执行，不复制实现。

提示词、评分规则、默认上传目录和备份目录统一从 `core/paths.py` 定位。默认上传目录仍为项目根的 `uploads/`；已有 `UPLOAD_ROOT` 仍有效。Alembic配置将项目根加入导入路径；从其他工作目录执行时，向 `-c` 传配置文件的绝对路径。

本次没有新migration，也没有备份/升级或连接用户数据库。现有数据库和密码不需要重新配置。停止并重启原API/三个Worker，让进程加载新的包路径即可。

## 验证范围

重构前的220项后端测试为82离线通过、138SQL测试按配置跳过。重构后验证包含完整离线回归、包导入无外部IO、异工作目录资源读取、旧启动入口、Alembic历史加载及迁移环境导入。重构前后115个路径的完整OpenAPI内容一致；历史migration、提示词、评分规则的29份文件内容哈希一致。

未连接用户业务库、未调用供应商模型。本轮不把历史SQL、真实浏览器或供应商质量验收记录当作重构后的复测结果。具体最终测试数量见根 `codex.md` 的本次交接记录。
