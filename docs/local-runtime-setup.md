# 本机实机测试：运行前配置

最新部署：2026-11-16第22轮已升级 **0041_link_imports**（121表）。链接另运行 `backend.link_worker`，环境沿用原extraction worker；登录通过应用里的专用浏览器。备份与平台验收限制见[第22轮](iteration-22-link-imports.md)。下列0040及更早为历史记录。

最新部署：2026-11-12第21轮已升级0040，语音配置/本机服务启动见[第21轮](iteration-21-realtime-voice.md)。新增媒体和runtime有一条组合启动命令；原API/Worker配置保留。以下0031等内容为历史记录，不能用于判断当前head。

更新：2026-11-06。代码及业务库head均为 **0031_resume_asset_retention**（96张app表）。已备份完整解码、业务0028→0030→0031和重复upgrade，原93表原列摘要/RLS/窄权限核验通过；原密码/主密钥不变。API/三个Worker未重启，按原配置启动并刷新前端；个人信息先保存再建新训练，详见[第16轮交接](iteration-16-training-coaching-and-profile.md)。

2026-10-12目录重构后，`backend.main:app` 和三个原Worker模块名继续兼容，原PyCharm配置可以直接重启使用。实现改为 `core/`、`infrastructure/`、`modules/`、`workers/` 和 `cli/`，详情见 [后端目录说明](backend-structure.md)。第15轮仅只读业务诊断，未改业务数据、密码、主密钥或上传位置；新增浏览器语音输入，修复答案截断与筛选超时，无新迁移。重启API/答案Worker并刷新前端，见[第15轮交接](iteration-15-filter-answer-and-voice.md)。

## 1. 本次已完成的数据库操作

- 数据库：`127.0.0.1:5432 / InterviewFlow`，PostgreSQL 18.3。
- 2026-11-06第16轮最终head为0031；最新备份`.local-backups/InterviewFlow-before-0031-20261106-142514.dump`，完整解码、96表原列摘要/RLS核验通过；兼容简历图片保留，详见第16轮文档。
- 2026-11-06第16轮0030前备份`.local-backups/InterviewFlow-before-0030-20261106-141831.dump`，SHA与详细审计见第16轮文档；用户停API/Worker后仅断开PID55564无事务pgAdmin，业务0028→0030→0031及重复升级通过，原93表数据不变。
- 2026-11-05第14轮最新归档`.local-backups/InterviewFlow-before-0028-20261105-172516.dump`；完整解码、0027→0028及重复upgrade、93表原列审计/RLS通过。只断开PID2716无事务pgAdmin空闲连接，无模型调用。SHA及完整交接见第14轮文档。
- 2026-11-05经隔离9项SQL验证，用户停止Worker并授权断开pgAdmin无事务空闲连接，实际断开PID70352后完成业务0026→0027及重复upgrade；93表原列摘要、RLS与窄权限核验通过。最新归档`.local-backups/InterviewFlow-before-0027-20261105-161154.dump`，SHA-256 `018863affced8b141f87546a1043f6ca0defd274a6e2e11b234fcf976144c1a3`，同前缀无密码角色备份与前后审计保留，完整解码通过、未另恢复演练。无业务夹具/模型调用，密码/主密钥不变。
- 2026-11-04隔离6项SQL验证通过后，用户审批并在本机窗口输入管理员密码；只断开PID57980的pgAdmin无事务空闲连接，完成业务0025→0026及重复upgrade。93表原有列行数/摘要一致、全部ENABLE/FORCE RLS、0未验证约束，Worker窄权限核验通过。没有写入业务测试夹具、调用模型或更改密码/主密钥。
- 0026历史归档：`.local-backups/InterviewFlow-before-0026-20261104-195105.dump`，SHA-256 `436623e5e9044729fefefc77bb025b03bbc4f5312b6e023a3299d9d09364981a`；同前缀无密码角色备份和前后审计JSON保留，完整解码通过，未另做恢复演练。
- 2026-10-29先确认无其他数据库连接，备份并完整解码核验，然后完成0023→0025及重复upgrade。业务库审计显示93表原有列的行数与内容摘要一致，全部ENABLE/FORCE RLS，未验证约束为0；Worker没有模型凭据表及学习正文表直接SELECT，学习窄任务函数权限保留。没有写入业务测试夹具或调用供应商。
- 0025历史用户库归档：`.local-backups/InterviewFlow-before-0025-20261029-231744.dump`，SHA-256 `bee62364b39405e6fe84a3c19309c239257bbac800ec9e0572c08d6e3d3e347b`；同前缀`-roles.sql.backup`不含角色密码，`-audit-before.json`与`-audit-after.json`保存逐表审计。完整解码通过，未恢复演练；未修改运行密码或模型主密钥。
- 2026-10-16先备份/完整解码核验，完成0022→0023_openai_ocr和重复升级，原93表原列行数/内容指纹一致、全部ENABLE/FORCE RLS、0未验证约束。原API/Worker受限账号检查通过，迁移后已使用原本机环境恢复API和三个Worker，/health/live、/health/ready均200，数据库/Redis正常。没有向用户库写入测试夹具或主动调用供应商。
- 0023历史用户库备份：`.local-backups/InterviewFlow-before-0023-20261016-221706.dump`，SHA-256 `d928cc8f5c087d0cd6e2078074214a72d5f5a6f5eb10def9f2f0277b2800025e`；同前缀`-roles.sql.backup`不含角色密码，`-audit-before.json`/`-audit-after.json`/`-verified.json`记录当时核验。该归档完整解码通过，未恢复演练。
- 2026-10-04先备份完整解码核验，再完成0020→0021_study_assistant及重复upgrade；原86表原列行数/内容摘要全部一致，93表ENABLE/FORCE RLS，0未验证约束。Worker只有学习任务函数权，无正文直接读权，PUBLIC无领取权。
- 0021历史备份：`.local-backups/InterviewFlow-before-0021-20261004-155254.dump`，SHA-256 `c9b48d97727de9d14971ec1e5eb09fff27995ff65160f7ceb8bc248a8d0c60f2`；同前缀`.roles.sql`无密码、`.verified.json`存审计。此归档完整解码通过，未实际恢复；不更改运行密码或主密钥。
- 2026-10-03已先备份核验，升级 `0018_interview_agent` → `0019_learning_reviews` → `0020_learning_guards` 并重复upgrade。当时86表全部ENABLE/FORCE RLS，0个未验证约束，学习写入仅固定窄函数，API/Worker运行角色不变。
- 0020历史迁移前备份：`.local-backups/InterviewFlow-before-0020-20261003-154332.dump`，SHA-256为 `bb5ad819dcc6b657d2270b859097e29e0a1127788dc833f7ece9bc1d707d39b1`；同前缀 `-roles.sql.backup` 无密码，`-audit-before.json` / `-audit-after.json` 保存核查。归档目录/完整解码通过，0019→0020的全部86表原列摘要不变。
- 0019迁移前真实备份：`.local-backups/InterviewFlow-before-0019-20261003-150126.dump`，SHA-256为 `824e9366a80efed352cade3ada8f9779a543719fee62f80c1bc9e9fc156d11ef`。0019序列回填触发workspace row_version+1/updated_at，严格摘要检查曾阻止后检查；已实际恢复该归档到独立55445库并验证恢复82表原摘要，再对照升级库业务内容全部不变，仅上述元数据变化。证明见同前缀 `-verified.json`。恢复库还完成前向0020/重复升级；没有运行夹具或模型。最新0020前归档仅完整解码，未另行恢复。
- 2026-10-02已先备份核验，再完成 `0017_image_imports` → `0018_interview_agent`，并重复upgrade验证。当时82张app表全部ENABLE/FORCE RLS，0个未验证约束；原58张表的原列行数/内容指纹完全一致。Worker可执行面试领取函数，但不能直接读取会话或凭据表；PUBLIC没有面试领取执行权。
- 历史0018前用户库备份：`.local-backups/InterviewFlow-before-0018-20261002-155604.dump`，SHA-256为 `e2f0ff8ec83b81157a3b7bf08325e5c5d2308a44541e8368b14b7638bdbb94b4`。同前缀 `-roles.sql.backup` 不含密码，`-audit-before.json` / `-audit-after.json` 记录逐表核查。归档目录与完整解码exit0，该历史归档未恢复。`interview_upgrade_check_v1-before-0018-*` 来自隔离合成库，不能当作用户库备份。
- 2026-09-28从 `0006_private_workspace` 升级到 `0015_retrieval_guards`；2026-09-29再次备份并升级到 `0016_openai_compatible`。
- 2026-10-01先备份核验再升级至 `0017_image_imports`；当时58张app表均开启ENABLE/FORCE RLS，没有未验证的约束。原有55张表按原列核查行数/内容摘要不变，重复upgrade成功。
- 0017迁移前用户库备份：`.local-backups/InterviewFlow-before-0017-20261001-144200.dump`，SHA-256为 `c2cf2926afd0756031c35c014e441c47e3e3fdd75d1e5eac93a730ea9d800d8b`；同前缀roles.sql.backup不含密码，audit-before/after.json为逐表核查。归档目录/完整解码exit0；不是恢复演练。144048前缀归档来自隔离测试库，不要误作用户库备份。
- 原有 40 张表的行数和原列内容指纹一致；原本为空的 `embedding_spaces` 按 0013 迁移新增一条固定模型元数据。
- 对0016重复执行 `upgrade head` 成功，没有重复执行迁移；升级前后55张表共11行，逐表行数与内容摘要全部一致，RLS仍全部 ENABLE/FORCE，未验证约束为0，Worker没有得到凭据表直接读取权限。
- 2026-09-28迁移完成当时Worker尚为NOLOGIN，用户随后成功启用。2026-10-02只读核查API/Worker均为LOGIN、非超级用户/无BYPASSRLS，认证函数执行者仍为NOLOGIN。未重设密码或实际验证运行密码登录；本机无需再执行下一节。

迁移前备份保存在项目的 `.local-backups/`，该目录已加入 Git 忽略：

| 文件 | 用途 |
| --- | --- |
| `InterviewFlow-before-0015-20260928-161434.dump` | 迁移前数据库自定义格式归档，247782 字节 |
| `InterviewFlow-roles-before-0015-20260928-161434.sql.backup` | 迁移前角色定义，不包含角色密码 |
| `InterviewFlow-upgrade-20260928-161434.json` | 备份校验、迁移、数据指纹与权限核查记录 |

主归档 SHA-256：`fe1f0bd8a12258e718d39371ee9b00924c17173f25b3a93678599b565bbbc2b4`。

2026-09-29新生成的0016迁移前备份和核查记录（同样位于Git忽略的 `.local-backups/`）：

| 文件 | 用途 |
| --- | --- |
| `InterviewFlow-before-0016-20260929-185442.dump` | 迁移前数据库归档，473381字节；SHA-256 `c27544a45810a2829364b2df7fc5e89c38e54e746ceb5bfe64786cce242e6c48` |
| `InterviewFlow-roles-before-0016-20260929-185442.sql.backup` | 迁移前角色定义，未包含角色密码 |
| `InterviewFlow-audit-before-0016-20260929-185442.json` / `InterviewFlow-audit-after-0016-20260929-185442.json` | 逐表行数/内容摘要以及迁移前后权限和约束核查 |

以上历次数据库归档均已读取目录并完整解码；2026-10-03实际恢复并核验了0019前真实归档，其他归档没有据此声称恢复通过。备份仍在同一台机器，建议另存一份到你自己的备份位置。数据库归档不代替图片文件和加密主密钥备份。学习无费用实机步骤见 [学习验收](iteration-7-learning.md)，原PyCharm配置继续使用。

## 2. 首次设置 Worker 数据库密码

只在尚未启用 Worker 时执行一次。你之前已经报告成功配置 Worker，现有机器无需重复执行。新环境才在 **PowerShell 终端**运行（不要在 Python Console 中运行）：

```powershell
cd D:\code3\MJAI
$env:PGHOST = '127.0.0.1'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'

$adminCredential = Get-Credential -UserName 'postgres' -Message '输入数据库管理员密码，仅用于启用 Worker'
$env:PGPASSWORD = $adminCredential.GetNetworkCredential().Password
$adminCredential = $null

$workerCredential = Get-Credential -UserName 'interviewflow_worker' -Message '设置新的 Worker 密码：至少16位，且不同于管理员和 API 密码'
$env:WORKER_DB_PASSWORD = $workerCredential.GetNetworkCredential().Password
$workerCredential = $null

try {
    .\backend\.venv\Scripts\python.exe -m backend.provision_runtime --worker
    if ($LASTEXITCODE -ne 0) { throw 'Worker 配置失败，请先处理错误' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

成功后显示“独立运行角色已配置；密码没有写入文件”。把新密码保存在自己的密码管理器中，随后给三个 Worker 使用。以后普通启动不再执行该命令；本次没有修改 API 角色的密码，API 仍用原来的密码。

## 3. 准备一个持久加密主密钥

API 和三个 Worker 使用**相同的** `MODEL_ENCRYPTION_KEY`，用来加密保存用户的模型 API Key。它与 PostgreSQL 密码、Redis 密码和提供商 API Key 是四种不同的凭据。

如果你已经保存过主密钥，继续使用原值。只有新环境从未生成过主密钥时，才在自己的本机终端执行一次：

```powershell
cd D:\code3\MJAI
.\backend\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

将输出保存在仓库外的密码管理器中，然后填入各运行配置。不要每次启动重新生成，不要将输出分享为日志或截图。丢失主密钥后无法解密用它保存的旧 API Key。

## 4. PyCharm 配置

通过“运行 → 编辑配置”创建四个 **Python 模块**运行配置。统一使用：

- Python 解释器：`D:\code3\MJAI\backend\.venv\Scripts\python.exe`
- 工作目录：`D:\code3\MJAI`
- 运行方式：**模块名称**，不要选择 `main.py`、`services/*.py` 或 `migrations/env.py` 作为脚本。

| 配置名称 | 模块名称 | 参数 |
| --- | --- | --- |
| InterviewFlow API | `uvicorn` | `backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers` |
| InterviewFlow Extraction | `backend.extraction_worker` | 留空 |
| InterviewFlow Answers | `backend.answer_worker` | 留空 |
| InterviewFlow Retrieval | `backend.retrieval_worker` | 留空 |

### 四个配置的共同环境变量

在每个配置的“环境变量”编辑器中填写以下项：

| 变量 | 本机值 |
| --- | --- |
| `APP_ENV` | `development` |
| `APP_DB_HOST` | `127.0.0.1` |
| `APP_DB_PORT` | `5432` |
| `APP_DB_NAME` | `InterviewFlow` |
| `REDIS_HOST` | `127.0.0.1` |
| `REDIS_PORT` | `6379` |
| `REDIS_DB` | `0` |
| `REDIS_TLS` | `false` |
| `REDIS_PASSWORD` | 你现有的 Redis 密码；若本机 Redis 确实未设置认证则省略 |
| `MODEL_ENCRYPTION_KEY` | 上一步保存的同一个主密钥 |

API 额外填写：

| 变量 | 值 |
| --- | --- |
| `APP_DB_USER` | `interviewflow_app` |
| `APP_DB_PASSWORD` | 你以前为 API 运行角色设置的独立密码 |

三个 Worker 分别额外填写：

| 变量 | 值 |
| --- | --- |
| `WORKER_DB_PASSWORD` | 第 2 节设置的同一个 Worker 密码 |

Worker 用户名由代码固定为 `interviewflow_worker`，无需设置 `WORKER_DB_USER`。它们不需要 `APP_DB_PASSWORD`。普通 API/Worker 配置中不填写 `PGPASSWORD` 或管理员账号。

含凭据的 PyCharm 配置保留在本机；不要勾选将配置作为项目文件共享。脚本**不会自动加载** `backend/.env`；`.env.example` 仅说明变量。新终端也不会自动继承另一个独立终端中设置的环境变量。

## 5. 启动及健康检查

1. 启动 PostgreSQL 和 Redis。本轮确认业务 PostgreSQL 仍监听5432；Redis以你的当前运行状态和健康检查为准。如果你将Redis配置为别的端口，同步修改四个运行配置。
2. 在 PyCharm 启动 API。
3. 浏览器访问 `http://127.0.0.1:8000/health/ready`，应返回 `{"database":"ok","redis":"ok"}`。`/health/live` 只检查进程；访问 `/` 返回 404 正常。
4. 启动三个 Worker，确认出现对应 `worker_ready` 日志。启动 Worker 会处理已排队的任务；`--once` 也会执行任务，并非 dry-run。2026-10-16迁移收尾曾恢复API和三个Worker后台进程；2026-10-29数据库迁移后本轮未重启/检查这些服务。先检查当前监听与进程，再决定是否在PyCharm启动，避免重复占用端口。
5. 在另一个终端启动前端：

```powershell
cd D:\code3\MJAI\frontend
npm run dev:live
```

访问 `http://127.0.0.1:5173`。`npm run dev` 为独立 Mock 模式，不用于真实后端验收。5173 如果被占用，先处理占用再启动，不要随意更换端口。

## 6. 提供商 API Key

登录真实前端后，点击右上角用户头像/昵称→模型设置。弹窗有聊天、参考答案、Embedding和图片识别四个标签页：

- 聊天/抽取/面试：由用户填写名称、OpenAI兼容基础URL、模型名称及API Key；现有DeepSeek配置仍可使用。
- 参考答案：独立保存默认答案模型，生成页自动采用，无需逐题配置。
- 向量索引/向量查询：由用户填写独立的名称、兼容基础URL、模型名称、输出维度及API Key；现有硅基流动配置仍可使用。
- 图片识别：通用OCR填写名称、OpenAI兼容基础URL、供应商模型ID、API Key和识别指令；可选多模态或已有精确OCR协议。连接测试发送系统生成的OCR TEST 123文字图片，需确认费用。

不需要将提供商API Key填入PyCharm环境变量。保存配置不会调用远端；连接测试、图片导入、抽取、索引、题干向量化、答案生成按页面确认，可能产生费用。

代码更新后重启API和三个现有Worker；2026-10-16本轮已完成恢复。图片处理由 `backend.extraction_worker` 执行，面试由 `backend.answer_worker` 执行，没有第四个Worker。API和抽取Worker默认使用同一项目根 `uploads/`，无需额外配置；如改目录，双方设置同一个绝对 `UPLOAD_ROOT` 且可写。备份同时保存图片目录和原有加密主密钥。前端运行 `npm run dev:live` → 面经资料 → 录入面经，按需添加图片；验收见README第13、17节。

## 7. 本轮模拟面试如何开始

原PyCharm四个Python运行配置与端口不变，数据库已由助手完成升级，项目虚拟环境也已安装并锁定LangGraph依赖。保留你之前设置的API运行密码、Worker密码、Redis配置和同一个MODEL_ENCRYPTION_KEY，停止再启动API及三个Worker即可；不要另生成或替换加密主密钥。

前端使用 `npm run dev:live`，进入“模拟面试”→“创建练习”。建议首次选择1道主问题、0次追问、关键词检索和一份自编技术参考，使用已有聊天配置。默认仅选人工核对且非演示的真实被问题目；测试材料或自动整理题需显式勾选纳入。

“无费用检查范围”和“保存设置”不调用模型。进入会话后确认内容外发/费用→制定计划→确认计划→输入并正式提交回答→结束后查看复盘。草稿不发模型、保存7天；模拟模式结束后显示评价，训练模式每组结束后显示。面试排队不动时检查答案Worker日志，刷新不会重新发模型。

模型结果未知不自动收费重试，可保留回答、略过评价继续，或显式同意主动重试（全会话最多两次）。配置修改后在暂停/阻塞页重新绑定；若会话已结束但复盘因配置失效而失败，可在复盘页绑定新模型，再单独重试汇总。工程测试未调用真实供应商，评分尚未人工校准。

完整用户流程、恢复/保留规则和已实现边界见 [面试迭代说明](iteration-6-interview-agent.md) 与README第14节。收藏复习与选词助手已分别在7A/7B-1实现；选词助手现支持有界结构化段落SSE展示，长期画像和语音后置。

停止使用PyCharm停止按钮或对应终端Ctrl+C；取消任务不保证供应商停止已接收的计费请求。

## 选词助手7B-1

原四个Python模块重启即可，answer_worker现公平处理答案/面试/助手三类任务。供应商URL/模型/Key仍在页面模型设置；不增加第四Worker或新的环境Key。用户先按[7B验收](iteration-7b-study-assistant.md)检查选词、预览、草稿和最近讨论，再自行确认一次有费用的真实供应商请求。
## 链接导入获取进程

第22轮第一阶段需在原进程之外运行 `backend.link_worker`（工作目录项目根目录，`backend/.venv`解释器）；PyCharm环境沿用原extraction worker的 `WORKER_DB_PASSWORD`、`MODEL_ENCRYPTION_KEY` 与 `APP_DB_*`。无需配置平台URL/模型名/Cookie。数据库已迁移至0041，刷新页面后从“我的面经资料→录入面经→链接导入”进入。首次登录在专用本机浏览器完成，不是日常浏览器；当前仅本机部署。详见[第22轮交付](iteration-22-link-imports.md)。
