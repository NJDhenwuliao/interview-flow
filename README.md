# InterviewFlow

InterviewFlow 是一个面向技术求职者的面经整理、题库训练和 AI 模拟面试平台。你可以把散落在帖子、截图和笔记里的面试问题整理成自己的题库，再用它做专项训练，或围绕目标岗位和个人经历进行一场有动态追问的模拟面试。

**面经录入 → AI 提取 → 人工审核 → 个人题库 → 训练或模拟面试 → 复盘与补练**

[本地启动](#本地启动) · [开始使用](#开始使用) · [技术设计](#技术设计) · [开发与贡献](#开发与贡献)

## 功能

| 功能 | 使用方式 |
| --- | --- |
| 面经录入 | 粘贴正文、上传截图，或粘贴牛客、小红书、抖音的单篇文字或图文分享链接。文字交给语言模型整理，截图先做视觉识别，再提取面试题。 |
| 审核与题目溯源 | 对照原文核对题目、岗位和轮次，确认后入库。可把同类题归并成标准题，保留各自的原始提问和来源。 |
| 个人题库 | 按知识点、题型、公司、岗位等条件筛题。支持收藏、笔记、复习排期和参考答案。技术参考资料可选，支持 Word（.docx）、Markdown 和 TXT，生成时可按资料引用。 |
| 题库训练 | 从已有题目组卷，选择逐题反馈或集中测验。AI 按十分制评价作答，低于 8 分时给出具体不足、改进建议和可对照练习的回答。 |
| 动态模拟面试 | 结合目标岗位、JD、个人经历和已覆盖的话题，逐轮决定追问、换题或收尾。题库可以关闭，也可以供面试官选题或改编。结束后按话题复盘。 |
| 实时语音面试 | 可选 LiveKit 语音运行器，支持流式识别与合成、语音打断和文字降级。需要额外部署媒体服务并配置兼容的语音供应商。 |
| 学习助手与专项补练 | 可对题干或参考答案划词提问。围绕模拟面试复盘指出的具体缺口进行补练，按同一指标对照前后两次作答。 |
| 个人信息与长期记忆 | 可保存技术栈、项目、实习和开源经历，审核从简历图片中提取的信息，并查看或管理用于个性化的学习记忆。 |

## 本地启动

下方命令以 Windows PowerShell 为例，从仓库根目录执行。初次体验可以先用前端演示模式。真实模式需要 PostgreSQL、Redis 与后端，模型可以在登录后配置。

环境建议使用 Python 3.13、Node.js 24.12 或更高的 24.x 版本（也支持 22.18 或更高的 22.x 版本）、带 `vector` 扩展的 PostgreSQL 及一个可访问的 Redis 实例。历史验证使用 PostgreSQL 18.3 和 pgvector 0.8.5。

### 演示模式

```powershell
git clone https://github.com/NJDhenwuliao/interview-flow.git
Set-Location interview-flow
Set-Location frontend
npm ci
npm run dev
```

打开 <http://127.0.0.1:5173>。这个模式使用内置示例数据，适合先浏览题库和学习界面。运行接下来的真实模式前，先停止演示服务器并回到仓库根目录。

### 真实模式

**1. 安装依赖。**

```powershell
python -m venv backend/.venv
$ifPython = (Resolve-Path backend/.venv/Scripts/python.exe).Path
& $ifPython -m pip install -r backend/requirements-db.lock -r backend/requirements.txt
& $ifPython -m pip check
```

**2. 初始化数据库。** 先启动 PostgreSQL 和 Redis。用 `psql` 或数据库管理工具，以 PostgreSQL 管理员身份在已有的 `postgres` 数据库中创建 `InterviewFlow`，保留大小写。

```sql
CREATE DATABASE "InterviewFlow" WITH ENCODING 'UTF8';
```

迁移会创建 `vector` 扩展、业务表、访问策略与受限角色。运行角色各自使用独立密码，至少 16 位。已有数据库应先备份，然后只执行所需的前向迁移。角色初始化面向新实例，已有运行角色继续使用原密码。

```powershell
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'
$env:PGPASSWORD = (Get-Credential -UserName postgres -Message 'PostgreSQL 管理员').GetNetworkCredential().Password
$env:APP_DB_PASSWORD = (Get-Credential -UserName interviewflow_app -Message '设置 API 运行密码').GetNetworkCredential().Password
$env:WORKER_DB_PASSWORD = (Get-Credential -UserName interviewflow_worker -Message '设置独立 Worker 密码').GetNetworkCredential().Password
try {
    & $ifPython -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '数据库迁移失败' }
    & $ifPython -m backend.provision_runtime
    if ($LASTEXITCODE -ne 0) { throw 'API 运行角色初始化失败' }
    & $ifPython -m backend.provision_runtime --worker
    if ($LASTEXITCODE -ne 0) { throw 'Worker 运行角色初始化失败' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

同一 PostgreSQL 实例内的角色由各数据库共享。已有同名角色或需要并行运行测试实例时，先参考数据库运行说明。 [数据库运行说明](backend/DATABASE.md)

**3. 配置运行环境。** 使用下面的命令生成一次 Fernet 主密钥，并保存到仓库之外的安全位置。API 和所有需要读写模型配置的 Worker 使用同一个固定值。

```powershell
& $ifPython -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

在各服务的终端或 IDE 运行配置里设置变量。`backend/.env.example` 是变量清单，后端读取进程环境。

| 变量 | 默认值与用途 |
| --- | --- |
| `APP_DB_HOST`、`APP_DB_PORT`、`APP_DB_NAME` | 默认 `localhost`、`5432`、`InterviewFlow`。API 和 Worker 连接同一个库。 |
| `APP_DB_USER`、`APP_DB_PASSWORD` | API 用户固定为 `interviewflow_app`，密码使用上一步为该角色设置的值。 |
| `WORKER_DB_PASSWORD` | 各后台 Worker 使用 `interviewflow_worker` 的独立密码。 |
| `REDIS_HOST`、`REDIS_PORT`、`REDIS_DB` | 默认 `localhost`、`6379`、`0`。Redis 启用了密码或 TLS 时，设置 `REDIS_PASSWORD` 或 `REDIS_TLS=true`。 |
| `MODEL_ENCRYPTION_KEY` | 为 API 和 Worker 设置刚保存的同一个主密钥。更换或丢失它会导致已加密保存的供应商密钥无法解密。 |
| `UPLOAD_ROOT` | 可选。生成的上传文件默认保存在仓库根目录的 `uploads/`，使用同一套目录供 API 与相关 Worker 读取。 |
| `APP_ORIGINS`、`APP_HOSTS` | 使用默认的本地地址时可以省略。改变前端域名或端口时，在 API 配置中加入浏览器实际使用的 Origin，并按需配置 Host。 |

**4. 启动服务。** 每行是一个独立的长期运行进程，分别放在配置好环境变量的终端里运行。PyCharm 可使用 `-m` 后的模块名作为运行目标，工作目录选仓库根目录。

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
.\backend\.venv\Scripts\python.exe -m backend.extraction_worker
.\backend\.venv\Scripts\python.exe -m backend.answer_worker
.\backend\.venv\Scripts\python.exe -m backend.retrieval_worker
```

| 进程 | 负责的功能 |
| --- | --- |
| `uvicorn` | API、认证、任务提交和状态查询。 |
| `backend.extraction_worker` | 文字抽取、图片识别和整理。 |
| `backend.answer_worker` | 参考答案、学习助手、题库训练、文字模拟面试、复盘、记忆与补练。 |
| `backend.retrieval_worker` | 向量索引及相关检索预览。 |
| `backend.link_worker` | 按需启动，获取已授权的单篇面经内容。 |

启动前端并打开 <http://127.0.0.1:5173>。Vite 会把同源的 `/api` 请求转发到 `127.0.0.1:8000`。API 使用其他端口时，在前端启动环境设置 `INTERVIEWFLOW_API_PROXY_TARGET`。

```powershell
Set-Location frontend
npm ci
npm run dev:live
```

API 自检地址为 <http://127.0.0.1:8000/health/live>，数据库和 Redis 就绪检查为 <http://127.0.0.1:8000/health/ready>，接口文档为 <http://127.0.0.1:8000/docs>。

## 开始使用

1. 注册并登录个人空间。在「模型设置」添加可用的公网 HTTPS OpenAI 兼容聊天配置，设为默认。图文识别需另配图片识别模型，向量检索需另配 Embedding 模型并建立索引。模型设置页的连接测试会向供应商发请求。
2. 用一份自编或有权使用的面经测试。录入后启动 AI 整理，对照原文核对抽出的题目、岗位和轮次，确认后写入个人题库。
3. 从个人题库开始练习，或新建一场文字模拟面试，填入目标岗位和 JD。练习结束后，在复盘中查看评分依据和改进建议。适用的话题可进入专项补练。

### 链接导入

在本机另开终端，沿用抽取 Worker 的环境配置。Windows 上安装了 Edge 时，系统可用 Edge 的 Chromium 内核。也可安装 Playwright 的 Chromium。

```powershell
.\backend\.venv\Scripts\python.exe -m playwright install chromium
.\backend\.venv\Scripts\python.exe -m backend.link_worker
```

在面经录入中粘贴链接或完整分享文案。若平台要求认证，在导入进度中点击「连接平台并继续」，在弹出的专用浏览器窗口登录。后续可复用对应平台的登录态。这个交互要求 Worker 与用户桌面位于同一台机器。视频转录未接入。帖子被平台拒绝访问或页面结构不兼容时，可以改用授权正文或截图录入。 [链接导入说明](docs/iteration-22-link-imports.md)

### 实时语音

语音模式在本地 Windows 环境可单独启用。先安装语音运行器和 LiveKit，再用迁移管理员环境运行 `python -m backend.cli.provision_voice` 初始化 `interviewflow_voice` 受限角色及本机媒体配置。API 与运行器继续使用同一个 `MODEL_ENCRYPTION_KEY`。然后启动媒体服务和语音运行器。

```powershell
powershell -NoProfile -File .\scripts\install-voice-runtime.ps1
# 使用 backend/.venv 内的解释器，并先配置上文的本机迁移管理员环境
.\backend\.venv\Scripts\python.exe -m backend.cli.provision_voice
# 清理 PGPASSWORD，再从已设置 MODEL_ENCRYPTION_KEY 的终端启动
powershell -NoProfile -File .\scripts\start-voice.ps1
```

需要重启 API 以读取本机媒体配置。在「模型设置 → 实时语音」填写账户可用的百炼实时 WSS 地址、识别模型、合成模型和音色。麦克风启用前可以在页面检查设备。当前实现以语音面试为主，语音识别、音色和中断体验取决于具体供应商及运行环境。 [语音配置与验证范围](docs/iteration-21-realtime-voice.md)

### 常见问题

|现象|检查项|
| --- | --- |
|启动时提示数据库版本不匹配|执行 `python -m alembic -c backend/alembic.ini current` 和 `heads` 对照版本，检查迁移连接与 API 的 `APP_DB_*` 是否指向同一个库。|
|页面可读但保存时提示从本站发起|通过 Vite 代理访问同源 `/api`，确认 API 的 `APP_ORIGINS` 包含浏览器所用的协议、主机及端口。|
|模型任务一直排队|确认对应 Worker 已启动，连接同一个数据库，使用相同的主密钥。图文整理还需在页面配置图片识别模型。|

上面的启动方式用于本机。面向外网部署需单独配置 HTTPS、同源 `/api` 代理及显式的 `APP_ORIGINS`、`APP_HOSTS`，并设置 `APP_ENV=production`。Cookie 和代理参数见后端运行说明。 [后端运行说明](backend/README.md)

## 技术设计

```mermaid
flowchart LR
    UI[Vue 3 前端] -->|HTTP 和 SSE| API[FastAPI]
    API -->|业务写入与任务登记| PG[(PostgreSQL 和 pgvector)]
    API -->|短期唤醒与限流| Redis[(Redis)]
    Redis -.->|提示空闲 Worker| Worker[后台 Worker]
    Worker <-->|领取任务与发布结果| PG
    Worker -->|文本 图片 向量| Model[已配置的模型供应商]
    Worker -->|按需获取单篇面经| Browser[HTTP 和 Playwright]
    UI <-->|语音媒体| LiveKit[LiveKit]
    LiveKit <--> Voice[独立语音运行器]
    Voice --> PG
    Voice --> Model
```

- **面经到题库的证据链**。来源文件和正文有独立版本，已发布题目通过原文出现记录关联到标准题。模型产出先经过结构与原文证据校验，再由用户审核。归并题目时保留多条来源。 [个人题库与证据](docs/iteration-3-library.md)
- **题库训练与模拟面试分开设计**。训练从当前题库按规则选择题目。模拟面试每轮把岗位、当前回答、覆盖状态和可选题库候选交给模型，程序校验动作、题目来源与轮数，面试结束后按话题复盘。 [动态面试与个性化](docs/iteration-18-dynamic-interview-and-memory.md)
- **可恢复的异步任务**。PostgreSQL 持久化任务、状态和结果，Redis 发送轻量唤醒提示，Worker 持续轮询数据库。文字模拟面试等流程用 LangGraph 编排模型调用和发布。结果已落库时可继续发布，租约检查拒绝过期 Worker 写入，外部调用结果未知时保留状态供用户处理。 [任务恢复设计](docs/iteration-19-mock-reliability.md)
- **可核对的学习反馈**。复盘引用用户真实作答。专项补练绑定明确缺口，前后作答使用同一标准比较，并可回到对应证据。 [专项补练设计与实现](docs/iteration-28-evidence-practice.md)
- **数据和模型访问边界**。用户会话、工作区权限和 PostgreSQL RLS 约束数据访问。模型密钥加密保存。第三方模型可接收本次整理或学习所需的内容，使用前请确认内容授权及供应商的数据和计费规则。

## 开发与贡献

| 路径 | 内容 |
| --- | --- |
| [`frontend/`](frontend/) | Vue 3、TypeScript、Pinia、Vite，包含演示与真实模式。 |
| [`backend/modules/`](backend/modules/) | 面经、题库、参考答案、训练、模拟面试和学习等领域模块。 |
| [`backend/workers/`](backend/workers/) | 后台任务执行与调度。 |
| [`backend/migrations/`](backend/migrations/) | Alembic 前向迁移、数据库策略和任务函数。 |
| [`voice_runtime/`](voice_runtime/) | 独立 LiveKit 语音会话运行器。 |
| [`docs/`](docs/) | 业务设计、功能边界、迭代记录与工程踩坑。 |

后端测试从仓库根目录执行。真实 PostgreSQL 测试默认跳过，数据库验证请使用独立测试实例。 [后端开发与测试](backend/README.md)

```powershell
.\backend\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
```

前端检查从 `frontend/` 执行。

```powershell
npm run test:unit -- --run
npm run build:live
```

欢迎通过 GitHub Issues 报告可复现的问题，或通过 Pull Request 提交改进。请附上运行模式、复现步骤与预期行为，使用合成数据或脱敏样例。开发前可查阅 [后端模块导航](docs/backend-structure.md)、[数据库设计](SQL_Desgin.md) 和 [工程问题复盘](docs/engineering-pitfalls.md)。

### 许可

仓库目前尚未附带开源许可证。代码可公开查阅，复制、修改或再分发的授权以维护者正式公布的许可证为准。第三方依赖和用户导入的材料适用各自的许可或授权。
