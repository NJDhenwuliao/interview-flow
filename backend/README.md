# InterviewFlow：启动与验收

当前部署：代码/业务库 **0042_evidence_practice**，复盘专项补练使用现有 API 和 `backend.answer_worker`，无需新变量或进程，详见[第28轮](../docs/iteration-28-evidence-practice.md)。链接导入仍另运行 `backend.link_worker`，见[第22轮](../docs/iteration-22-link-imports.md)。下列早期版本为历史状态。

当前部署（2026-11-12第21轮）：代码/业务库 **0040_voice_partial_guard**，新增实时语音模拟面试、独立运行器和LiveKit媒体服务；原114表数据核对一致，119表RLS核验通过。本机初始化已完成，启动与语音设置见[第21轮说明](../docs/iteration-21-realtime-voice.md)。只做离线/本机RTC验证，真实云语音待用户验收；下列0038及以前为历史状态。

当前部署（2026-11-10第20轮）：代码/本机业务库为 **0038_mock_learning_stream**，114表原数据摘要/备份解码/RLS核验通过。原answer_worker默认三路复盘，继续学习、记忆、实时问答独立执行；可选`--review-concurrency 1`至`4`。按原配置重启API和三个Worker并刷新前端即可，无需第4个Worker；不要重复迁移或自动重放失败任务。右侧流式学习、动态基础题与技术栈原文详见[第20轮](../docs/iteration-20-mock-learning-and-pacing.md)。下列0037及以前为历史状态。

当前部署（2026-11-10）：代码及本机业务库已为 **0037_mock_recovery**（114张app表），备份解码/原数据摘要/RLS核验完成。模拟面试恢复、复盘重试权限与输出预算、简短自然提问已修复；按原配置启动API和三个Worker并刷新前端，旧失败任务需主动重试，无需重复迁移。实现及验证见[第19轮](../docs/iteration-19-mock-reliability.md)。以下更新日期较早的记录为历史状态。

更新：2026-11-06。代码与本机5432业务库均为 **0031_resume_asset_retention**（96张app表）。十分制训练辅导、个人信息/简历提取及深度答案已编码并迁移；原93表数据摘要及RLS/窄权限核验通过。按原配置重启API和三个Worker、刷新前端即可；个人背景在创建新训练时冻结。未调用真实模型或改密码/主密钥。详见[第16轮交接](../docs/iteration-16-training-coaching-and-profile.md)。

第15轮继续修复公司筛选超时、答案6000输出上限与Word入口，并接入浏览器语音转写。本轮没有schema变更或业务写入，版本保持0028；重启API/答案Worker、刷新前端即可。真实模型与麦克风由用户验收，详见[第15轮交接](../docs/iteration-15-filter-answer-and-voice.md)。

历史部署：2026-10-16业务库备份后升级至0023；2026-10-29再备份并升级至0025，仍93张app表。以下旧章节保留各历史版本的说明。

## 1. 依赖

已有 `backend/.venv` 可直接使用。新环境先执行 `python -m venv backend/.venv`：

```powershell
backend/.venv/Scripts/python -m pip install -r backend/requirements-db.lock
backend/.venv/Scripts/python -m pip check
```

`requirements.txt` 是直接运行依赖；历史命名的 `requirements-db.lock` 现在是完整运行环境快照，包含 FastAPI。测试另外安装 `requirements-dev.txt`。脚本不自动读取 `.env`，`.env.example` 只是变量说明。

## 2. 执行前向迁移并配置独立角色

以下为新环境初始化步骤；已有应用角色不要重复 provision。先备份需要保留的数据。0006 新建应用/认证函数角色并收紧 RLS；0007 增加 Worker 角色、模型配置/抽取任务表、发布来源关系和对应窄权限，不删除业务数据。已有同名 Worker 角色会终止0007，需人工检查来源，不能擅自删除角色。

```powershell
$env:PGHOST = 'localhost'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'
$migrationCredential = Get-Credential -UserName $env:PGUSER -Message '本机迁移管理员'
$env:PGPASSWORD = $migrationCredential.GetNetworkCredential().Password
$runtimeCredential = Get-Credential -UserName 'interviewflow_app' -Message '设置独立运行密码，至少16位且不同于管理员'
$env:APP_DB_PASSWORD = $runtimeCredential.GetNetworkCredential().Password
try {
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '迁移失败，停止后续操作' }
    backend/.venv/Scripts/python -m backend.provision_runtime
    if ($LASTEXITCODE -ne 0) { throw '角色配置失败；已启用的角色无需重复配置，更换密码需显式 --rotate' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    $migrationCredential = $null
    $runtimeCredential = $null
}
```

不要让 API 使用 postgres，不要关闭 RLS。迁移使用事务且禁止破坏性 downgrade；回退需要经过评审的前向修复或备份恢复。已经启用角色的后续启动，只需设置原有 `APP_DB_PASSWORD`，不用重跑 provision。

## 3. 启动真实后端

在同一个终端中保留上一步 `APP_DB_PASSWORD`；新终端通过 `Get-Credential` 再输入已有运行密码：

```powershell
$env:APP_DB_USER = 'interviewflow_app'
$env:APP_DB_NAME = 'InterviewFlow'
$redisCredential = Get-Credential -UserName 'redis' -Message '本机 Redis 密码'
$env:REDIS_PASSWORD = $redisCredential.GetNetworkCredential().Password
$redisCredential = $null
backend/.venv/Scripts/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload --no-proxy-headers
```

启动后 `/health/live` 仅检查进程；`/health/ready` 检查 PostgreSQL、Redis，故障返回 503。Redis 使用 RESP2，支持现有本机实例协议；这不代表旧版 Redis 适合生产。认证/写入限流在 Redis 故障时拒绝请求，已登录读取和退出不依赖 Redis。

运行角色不合规或迁移不匹配会阻止启动。不要把原始数据库异常、凭据或完整连接 URL 粘贴到公开日志。结束开发后清理进程环境：

```powershell
Remove-Item Env:APP_DB_PASSWORD,Env:REDIS_PASSWORD -ErrorAction SilentlyContinue
```

## 4. 启动前端

另开终端：

```powershell
cd D:\code3\MJAI\frontend
npm run dev:live
```

打开本机 5173 端口。Vite 将 `/api` 转发到 127.0.0.1:8000，浏览器使用同源 HttpOnly Cookie。固定端口若占用会报错，不会悄悄换端口破坏 Origin 配置。`npm run dev` 保留 Mock 模式；`npm run build:live` 构建真实模式。正式部署需同源 `/api` 反向代理、HTTPS、明确 APP_ORIGINS/APP_HOSTS，并配置可信代理，不可直接照搬开发部署。

写请求必须携带允许的 `Origin`、`X-InterviewFlow-Request: 1`；POST/PATCH/PUT 使用 JSON。脚本/API 调试工具也要显式设置。Swagger 默认写请求不会自动满足这些要求。Cookie 不存 localStorage。

## 5. 接口契约

- `/api/v1/auth/register|login|logout|me`：注册、登录、退出、当前用户。注册密码至少12字符，首尾空格原样保留；邮箱尚未实施所有权验证。
- `/api/v1/workspaces/current`：个人空间信息。
- `GET /api/v1/sources?page=1&page_size=20&search=...`：标题字面搜索与分页。
- `POST /api/v1/sources`：`title/raw_text/is_demo/authorization_ack:true`，必须 UUID `Idempotency-Key`。
- `GET/PATCH/DELETE /api/v1/sources/{id}`：详情、更新、逻辑删除。PATCH 包含 `row_version` 和新请求键；DELETE 包含查询参数 `row_version`。
- `GET /api/v1/sources/{id}/versions?page=1` 与 `/versions/{number}`：历史目录/正文。

写入幂等键作用域为用户、空间、操作。相同键和相同规范化输入重试返回当前可访问资料；相同键不同输入返回409，原资料移除返回410。编辑冲突返回409并保留前端草稿；重新读取后由用户核对再提交。幂等键目前仅在当前页面尝试中保留，刷新后重新录入相同正文仍可创建新资料；它不等于内容去重。

正文最多20000字符、标题120字符。原文不渲染 HTML。当前仅保存私有文本，不接受公司、岗位、薪资等未实现字段，不把原文“保存”显示成“AI 解析完成”。

删除为逻辑删除，历史正文和本轮来源关联的抽取/题目不再通过应用开放；并非物理清除、备份擦除或完整派生数据删除。修改原文后旧任务可查看但不能发布，旧版派生题目隐藏。

## 6. 自动化检查

```powershell
backend/.venv/Scripts/python -m pip install -r backend/requirements-dev.txt
backend/.venv/Scripts/python -m unittest discover -s backend/tests -v
cd frontend
npm run test:unit -- --run
npm run build:live
npm run build
```

后端默认跳过真实数据库测试。完成迁移后，可在本机隔离测试环境设置 PG 管理员凭据和 `INTERVIEWFLOW_DB_TEST=1` 运行同一测试命令。全部测试夹具置于回滚事务；仍建议使用独立测试数据库。测试需要管理员 `SET ROLE` 权限，不能给应用运行角色授权来迁就测试。

`test_private_workspace.py` 使用实际认证函数、运行角色、RLS、服务事务，覆盖跨用户读写拒绝、伪造 UUID 无效、会话撤销、版本/冲突/重试/删除。它没有模拟独立连接并发，不证明真实并发或负载行为；真实连接池与多连接并发验证尚待补充。

## 7. 手工验收建议

1. 注册账号 A，刷新仍已登录；错误密码不能登录；退出后资料不可访问。
2. 保存自编材料，查看/编辑并检查 v1、v2 历史正文。
3. 两个标签页打开同一版本，先后修改，第二次保存应409且保留草稿；核对最新正文再保存。
4. 使用独立浏览器配置或无痕窗口注册 B，验证无法访问 A 的资料 URL（同一浏览器标签页共享 Cookie，不能用于模拟两个独立会话）。
5. 原样重试创建/修改不会重复写入；更换内容复用同一键返回409。
6. 移除资料后详情/历史不可读，旧创建请求重试返回410；刷新不恢复资料。
7. Redis 暂停时认证/写入返回503，已有会话读取仍可用，退出仍能撤销数据库会话。检查数据库断开时 readiness503。
8. 断网、会话失效、长正文、移动端与键盘弹窗操作由实机验收确认。

未实施项：邮箱验证、找回密码、会话管理页、过期记录清理策略、真实多连接并发/负载测试、完整审计/物理删除治理、OCR/RAG/答案/模拟面试。当前不是可直接公开上线的生产版。

## 8. 已有0006环境升级：文本抽取与审核

详细实现与限制见 [../docs/iteration-2-extraction.md](../docs/iteration-2-extraction.md)。先停止 API；备份用户数据库后，在 PowerShell 执行（不是 Python Console）：

```powershell
backend/.venv/Scripts/python -m pip install -r backend/requirements-db.lock
backend/.venv/Scripts/python -m pip check
$env:PGHOST = 'localhost'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'
$migrationCredential = Get-Credential -UserName 'postgres' -Message '输入迁移管理员密码'
$env:PGPASSWORD = $migrationCredential.GetNetworkCredential().Password
$migrationCredential = $null
try {
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '迁移失败，停止后续操作' }
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini current
    $workerCredential = Get-Credential -UserName 'interviewflow_worker' -Message '设置Worker独立密码，至少16位，不同于管理员和API密码'
    $env:WORKER_DB_PASSWORD = $workerCredential.GetNetworkCredential().Password
    $workerCredential = $null
    backend/.venv/Scripts/python -m backend.provision_runtime --worker
    if ($LASTEXITCODE -ne 0) { throw 'Worker角色配置失败' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

本节最初对应0007；当前代码与本机业务库均为 `0031_resume_asset_retention`。后续执行新迁移前必须先按当前数据库指南完成备份和隔离验证。`interviewflow_app` 已启用则不用再次配置；之后只使用原来的APP_DB_PASSWORD。Worker密码由你设置，不会写入文件。角色已启用后只有明确更换密码才加 `--rotate`。

### 加密主密钥：生成一次，API 与 Worker 共用

在本机安全终端生成（输出为敏感信息，不要截图分享）：

```powershell
backend/.venv/Scripts/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

把结果保存在密码管理器等仓库外安全位置，并为 **API 和 Worker 设置相同的 MODEL_ENCRYPTION_KEY 环境变量**。不要每次启动生成新值。丢失或随意更换该值会导致旧凭据无法解密；当前没有自动密钥轮换工具。数据库备份与密钥备份分开保管。

脚本不会读取 `.env`。PyCharm 中解释器选择 `D:\code3\MJAI\backend\.venv\Scripts\python.exe`，工作目录都是 `D:\code3\MJAI`，配置两个 Python **模块运行**：

| 配置 | 模块名称 | 参数 | 环境变量 |
| --- | --- | --- | --- |
| API | `uvicorn` | `backend.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers` | 原有 APP_DB_PASSWORD、REDIS_PASSWORD、APP_DB_*，另加 MODEL_ENCRYPTION_KEY |
| 抽取 Worker | `backend.extraction_worker` | 留空 | WORKER_DB_PASSWORD、MODEL_ENCRYPTION_KEY、REDIS_PASSWORD；数据库地址用 APP_DB_HOST/PORT/NAME |

不要运行 `services/*.py` 或 `migrations/env.py`。不要把含密码的运行配置作为共享项目文件提交 Git。Worker 不需要 APP_DB_PASSWORD 或 PGPASSWORD。

终端也可以运行：

```powershell
backend/.venv/Scripts/python -m backend.extraction_worker
```

看到 `worker_ready` 表示角色/迁移/主密钥格式检查通过，不代表 DeepSeek 密钥或远端服务已经验证。`--once` 会实际处理至多一个待执行任务（可能付费），不是 dry-run。停止使用 Ctrl+C 或 PyCharm 红色停止按钮；运行中停止可能导致请求结果未知。结束后按需清理进程环境中的 WORKER_DB_PASSWORD/MODEL_ENCRYPTION_KEY/APP_DB_PASSWORD/REDIS_PASSWORD。

### 页面操作与验收

1. 前端用 `npm run dev:live`，登录后点击右上角头像 → “模型设置”；在弹窗添加聊天模型的名称、OpenAI兼容URL、模型名称和API Key，保存不收费。
2. “测试连接”需要弹窗确认，会发送短测试消息，**可能计费**。这一步可跳过。
3. 保存自编/获许可的面经 → 详情“AI 整理” → 核对原文和模型 → 勾选发送与费用同意 → 创建任务。
4. 后台 Worker 读取任务，页面显示排队/运行/待审核；关闭网页不会取消任务。未启动 Worker 会一直排队。
5. 左侧原文，右侧修改公司、岗位、轮次、问题及连续证据；可添加/移除经历、轮次、问题；保存草稿，或拒绝，或确认入库。
6. “个人题库”查看问题、提问来源标签、演示标识和可折叠原文证据。当前没有参考答案，不把作者建议算成真实被问。
7. 双标签审核冲突时先保留草稿并重新读取服务器状态，核对服务器草稿再提交；发布后为只读。修改原文后旧题隐藏，重新抽取新版本。
8. 移除来源后任务详情与题目不可访问。取消只能丢弃结果，不能保证撤回远端请求或避免已产生费用。

历史首批固定接入DeepSeek；目前也支持自定义公网HTTPS OpenAI兼容端点（见第12节），但未实测你账号的模型可用性或JSON输出效果。不支持内网/本地地址，也不保证第三方所有协议细节都兼容。

### 新增 API

- `GET/POST /api/v1/model-configs`、`PATCH/DELETE /model-configs/{id}`：加密配置管理；PATCH需要row_version，留空密钥表示保留。
- `POST /model-configs/{id}/probe`：`{"consent":true}`；每用户每分钟3次、每天20次的 Redis 限流，不自动重试。
- `POST /sources/{id}/extractions`：UUID Idempotency-Key，正文 `model_config_id/source_row_version/consent:true`；202返回任务ID。
- `GET /extractions?source=UUID&page=1`、`GET /extractions/{id}`：任务列表/详细原文与结构；每页20条。
- `POST /extractions/{id}/review`：`row_version/action/result`，action为draft/approve/reject；非法证据422、冲突409。
- `DELETE /extractions/{id}?row_version=N`：取消未终结任务。
- `GET /questions?page=1&search=...`：已审核、当前有效来源的问题，字面题干搜索。

抽取按用户持久化限制同时5个排队/执行任务、滚动24小时30次，包括失败/取消及删除来源的任务。Redis丢失不重置此抽取额度；连接测试限流仍依赖Redis。自动重试次数为0，每个任务最多一次模型尝试，需主动创建新任务重试。待审核结果与已发布结果保留版本，不覆盖模型原始结果。

## 9. 目标化题库 v1：已有环境升级

先停止API/Worker并备份需保留数据。0008追加3张私有表、分类回填和多来源权限；0009修复纯文本批量发布时的触发器权限分支。0001—0007没有改写。两条迁移没有新增运行密码/环境变量，不需要重建已有app/worker角色。

```powershell
cd D:\code3\MJAI
$env:PGHOST = 'localhost'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'
$migrationCredential = Get-Credential -UserName 'postgres' -Message '数据库迁移管理员密码'
$env:PGPASSWORD = $migrationCredential.GetNetworkCredential().Password
$migrationCredential = $null
try {
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '迁移失败，停止后续启动' }
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini current
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

本节为0009题库版本历史说明。历史部署时曾升级至 `0023_openai_ocr`；当前代码与本机业务库head均为 `0031_resume_asset_retention`。后续迁移按数据库指南先备份、隔离验证；若尚未完成0007所需Worker角色/主密钥配置，仍需先完成第8节相应部分；不要通过跳过迁移、切换postgres运行API或放宽表权限绕开报错。

新增操作：

1. 进入个人题库，选择公司/岗位、用工/招聘类型、题型/知识点、提问来源及演示属性。点击应用，筛选保存在URL。
2. 打开题目详情，逐条查看原始提问/证据及分类。修正标准题或某条来源分类，必须填写理由；历史保留。
3. 相同题干候选先对照来源再人工归并，保留当前标准题。删除最初来源后，有其他有效来源的题目继续可见。
4. 原文改版或任务撤回后，对应来源退出题库。可在任务详情撤回错误整批发布；没有有效来源的标准题隐藏。
5. 再录入相同正文时显示已有资料。确需保存副本可明确勾选，不把副本当作新面试次数。

分类为私人词表，不自动合并公司别名；未知保留未知。自动语义归并、归并一键撤销、薪资/经验/日期范围筛选仍未接入；参考答案见第10节。详细题库API/边界见 [目标化题库说明](../docs/iteration-3-library.md)。

评测工具不调用模型：

```powershell
backend/.venv/Scripts/python -m backend.evaluation.extraction --validate-dataset --split all
backend/.venv/Scripts/python -m backend.evaluation.extraction --self-check --split all
```

24条合成标注尚待人工复核。自检不是模型质量测量，真实评测需另行确认费用；见 [评测基线记录](../docs/extraction-evaluation-baseline.md)。

## 10. 参考资料与答案 v1：4A历史说明

4A版本新增0010—0012，曾对应49张app表；当前请按第11节启动和验收。不要把历史head用于当前API。

已有API和抽取Worker启动方式不变。另开一个终端或PyCharm运行配置：

```powershell
cd D:\code3\MJAI
backend/.venv/Scripts/python -m backend.answer_worker
```

PyCharm选择**模块名称** `backend.answer_worker`，解释器 `D:\code3\MJAI\backend\.venv\Scripts\python.exe`，工作目录 `D:\code3\MJAI`。环境变量沿用抽取Worker的APP_DB_HOST/PORT/NAME、WORKER_DB_PASSWORD、MODEL_ENCRYPTION_KEY及Redis配置。业务实现已归入 `modules/`，请通过API/Worker模块启动；不要把PGPASSWORD留给运行服务。

API、两个Worker必须共享同一持久MODEL_ENCRYPTION_KEY；不要为每次启动重新生成。只试参考资料/检索预览时不需要调用模型；生成答案仍需有效模型配置并在页面确认费用。

前端：

```powershell
cd D:\code3\MJAI\frontend
npm run dev:live
```

验收顺序：

1. `/references` 添加有权使用的技术文本，或选择UTF-8 `.md/.txt`导入。填写出处/授权/技术版本。最多30000字符，单请求131072字节，过大则拆分。
2. 在个人题库打开已审核题目，点击“生成答案”，选择资料与模型；可选技术版本精确匹配约束。
3. 点击“预览参考片段”，此步不调用模型。无证据不允许生成；有证据不保证足够回答。
4. 查看证据并同意外发与费用，提交后台任务。刷新不会重复建任务；没有答案Worker会停留在排队中。
5. 生成后手动“展开答案”，点引用核对原文；可以修订为新版本、设为当前学习答案或撤回。
6. 更新参考资料后旧答案提示需更新；移除资料后相关答案不可读。取消任务不能保证撤回远端费用。

参考资料及Markdown以安全源文展示，答案为纯文本结构化段落；不执行HTML或自动加载远程图片。4A当时仅有关键词检索；当前已另行实现4B混合检索、面试和收藏复习，选词问答仍未接入。

离线评测工具：

```powershell
backend/.venv/Scripts/python -m backend.evaluation.answers --export-dataset --split test
backend/.venv/Scripts/python -m backend.evaluation.answers --self-check --split all
```

自检不是模型成绩，12条合成草案尚未人工认证。完整接口、故障及删除边界见 [迭代4A说明](../docs/iteration-4a-answers.md)。本次未升级用户5432库、未调用付费模型；实机及真实效果由用户后续验收。

## 11. 外部 Embedding 与固定预览：原 4B 验收流程

4B新增0013—0015、6张表，0016升级配置，当时55张app表；当前图片、面试、学习与助手增量后共93张。新环境升级时先停止API及所有Worker，备份需要保留的数据，再执行经验证的前向迁移。代码 `upgrade head` / 隔离库 `current` 升级并验证后应显示 `0031_resume_asset_retention`；本机5432已于2026-11-06备份核验后升级至0031。**不要直接运行迁移env.py或服务模块文件**。本机备份、审计和启动边界见[本机配置](../docs/local-runtime-setup.md)。

无需安装torch、GPU运行时或本地Embedding模型，没有新增依赖。复用原持久 `MODEL_ENCRYPTION_KEY`，不重新生成；API、抽取/答案/检索Worker使用同一个主密钥。Embedding API Key通过登录后的“模型与密钥”页输入，后端加密保存，不写代码、环境示例或浏览器长期存储。与DeepSeek聊天密钥分别配置。

保留API、抽取Worker、答案Worker；另开终端：

```powershell
cd D:\code3\MJAI
backend/.venv/Scripts/python -m backend.retrieval_worker
```

PyCharm运行配置：

- 解释器：`D:\code3\MJAI\backend\.venv\Scripts\python.exe`
- 运行目标选“模块名称”：`backend.retrieval_worker`
- 工作目录：`D:\code3\MJAI`
- 环境变量沿用现有抽取Worker：`APP_DB_HOST/PORT/NAME`、`WORKER_DB_PASSWORD`、`MODEL_ENCRYPTION_KEY`及Redis设置。不要使用postgres账号运行Worker。
- `--once`只处理一个预览或一批最多4片的索引，不代表完成整份长资料。
- 正常运行Ctrl+C或PyCharm停止按钮退出。Redis是唤醒提示，PG任务不会因Redis缓存丢失而消失。

使用顺序：

1. 模型设置页新增独立的Embedding配置；当前支持用户填写受限制的公网HTTPS OpenAI兼容URL、模型和维度，旧硅基流动 `Qwen/Qwen3-Embedding-0.6B` / 1024维配置保留。保存不调用模型，见第12节。
2. 在参考资料详情查看“语义索引”，选择Embedding配置并明确同意发送**本份资料**及可能产生费用，再点击建立索引。上传/编辑资料不会自动外发。
3. 在题目详情选择参考范围和答案模型。关键词模式无需Embedding密钥；所有新预览都由检索Worker处理。向量/混合模式需先完成所选资料当前版本的同空间索引，并另行同意发送**题干**。
4. 混合模式可勾选“索引未就绪则降级关键词”。这是整次降级，不会静默遗漏未索引资料；预览显示实际策略与原因。提供商超时/余额错误不会自动切换供应商或付费重试。
5. 检查固定证据后，再勾选答案外发同意并生成。此时向聊天模型发送题目和证据；使用预览ID/哈希及答案配置版本，不重检索。预览可用期30分钟，题目/资料更新后需要重建。

6. 网络中断后可刷新状态或“找回本题近期预览”，不会因轮询重发Embedding。超时标记“结果未知，可能计费”；主动重建索引只复用已成功入库的片段。

最大值：每份资料80片、每外部批次4片；每用户3个活动索引任务/24小时20次索引提交、5个活动预览/24小时100次预览提交；失败和取消也计入。预览最多10份资料、8片、12000字符。仍沿用已有30次/日答案限额。使用量缺失标记未知，不提供虚构账单。

删除参考资料后相关检索证据不可读；旧向量保留在数据库但不能通过正常检索访问。不是物理擦除，也无法追回外部服务已收到的内容。密钥删除不删除已完成向量；凭据版本变化使尚未完成的绑定任务失效。

完整实现、API、保留期与效果限制见 [4B说明](../docs/iteration-4b-retrieval.md)。图片输入使用第13节独立上传接口，不能把图片直接提交给文字资料接口。

## 12. 用户自定义 OpenAI 兼容模型（当前代码）

0016 前向迁移让“模型与密钥”页分别填写**聊天**和 **Embedding** 的配置名称、API 基础 URL、模型名和 API Key；Embedding 还需填写实际输出维度（1–2000）及是否向接口发送 `dimensions` 参数。URL 只支持公网 HTTPS 443（可省略端口），例如 `https://api.openai.com/v1`。应用分别追加 `/chat/completions` 和 `/embeddings`；不要填写完整接口路径。保存配置不发请求；聊天连接测试、抽取、生成、建立索引和向量预览均可能产生费用，按页面分别确认。客户端的模型 Key 仍只经 API 加密入库，旧 DeepSeek/硅基流动配置保留。

聊天兼容范围为 Chat Completions，抽取/答案要求模型返回有效 JSON；服务不支持 `response_format: json_object`、`max_tokens` 或返回其他内容时会给出失败反馈。Embedding 接受标准浮点数组，可选 `dimensions` 请求参数，校验响应实际维度、数值和顺序。模型别名若被供应商重新指向不同权重，系统无法自动识别；请新建 Embedding 配置并重建索引。Embedding 已建空间的 URL、模型、维度和参数方式不能原地修改，名称、密钥及启用状态可以修改。不同 URL、模型、维度和参数方式分别建空间，旧索引不混用；被删配置的向量不立即物理清除。

自定义 URL 在请求时解析所有地址并拒绝非公网 IP；实际 TCP 连接固定到已检查 IP，通过原始域名作 Host、TLS SNI 和证书验证。禁用代理和重定向，不支持本机/内网 HTTP 兼容服务。这是公开互联网 HTTPS 接口的受控接入，并非声称所有第三方兼容服务均可用。避免使用会路由到非公网地址的分流 DNS；网络防火墙仍建议限制出站。

**本机升级历史：**2026-09-29曾备份并完成0015→0016，2026-10-04已继续备份升级到 `0021_study_assistant (head)`；没有调用真实模型，也未更换API/Worker数据库密码或模型加密主密钥。备份与行数/内容核查详见 [本机运行配置](../docs/local-runtime-setup.md) 第1节。以下为0016时期的历史示例，本机无需运行。后续由助手使用 `backend.maintenance_upgrade` 先备份、完整解码核验，再迁移并核对原列指纹。

本机管理员备份与升级示例（只在已停 API/Worker 时执行；请在自己的 PowerShell 中输入密码，不要发送给聊天或提交到仓库）：

```powershell
cd D:\code3\MJAI
$env:PGHOST='127.0.0.1'; $env:PGPORT='5432'
$env:PGUSER='postgres'; $env:PGDATABASE='InterviewFlow'
$credential=Get-Credential -UserName 'postgres' -Message 'PostgreSQL 迁移管理员密码'
$env:PGPASSWORD=$credential.GetNetworkCredential().Password
$credential=$null
try {
    New-Item -ItemType Directory -Force .\.local-backups | Out-Null
    $archive=Join-Path (Resolve-Path .\.local-backups) "InterviewFlow-before-0016-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
    & 'D:\code2\pgsql\bin\pg_dump.exe' -h 127.0.0.1 -p 5432 -U postgres -d InterviewFlow -Fc -f $archive
    if ($LASTEXITCODE -ne 0) { throw '备份失败；不要继续迁移' }
    & 'D:\code2\pgsql\bin\pg_restore.exe' -l $archive | Out-Null
    if ($LASTEXITCODE -ne 0) { throw '归档目录读取失败；不要继续迁移' }
    .\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '迁移失败；先检查错误' }
    .\backend\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini current
    if ($LASTEXITCODE -ne 0) { throw '迁移版本校验失败' }
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

读取归档目录不是恢复演练；建议额外保存归档到仓库之外，并在独立环境演练恢复。

## 13. 图片面经导入

图片识别由现有 `backend.extraction_worker` 处理，不配置第四个Worker，不需要OSS。安装快照新增Pillow与python-multipart，本机项目虚拟环境已安装；新环境用第1节命令安装。

API与抽取Worker共享本地目录，默认项目根 `uploads/`。可在两者PyCharm环境中填写同一绝对 `UPLOAD_ROOT`；目录必须可写。备份需额外备份图片目录与原有加密主密钥，PG归档不包含图片文件。

使用 `npm run dev:live`，右上角账号→模型设置→图片识别，填写配置名称/公网HTTPS URL/视觉模型名/API Key。文本整理选择已有聊天模型。无需在PyCharm再配置供应商Key。

资料页点击“图片录入”，选择/拖拽/在表单内Ctrl+V粘贴图片并排序，填写标题，选择自动或人工核对模式，确认同帖/权限/外发费用后开始。自动发布标记未经人工核对；异常可在图片进度查看原图/转录，再进入既有整理审核页。自动发布失败可复用保存结果重新入库，不再次调用模型。

输入限制、任务权限、取消/重试/删除和验收边界见 [图片迭代说明](../docs/iteration-5-image-imports.md)。

## 14. 题库训练（原文字模拟面试 Agent v1）

本机项目虚拟环境已安装LangGraph 1.2.12及依赖，完整版本写入requirements-db.lock。新环境按第1节安装。沿用已有PyCharm API与三个Worker配置，重启四个Python模块；面试由 `backend.answer_worker` 调度，不增加Worker，不在环境变量填供应商Key。运行配置和数据库升级结果见 [本机配置](../docs/local-runtime-setup.md)。

完成0026验证和部署后，前端 `npm run dev:live` → 题库训练 → 创建训练，或从题库“按当前范围练习”/题目详情“单题练习”进入。选择严格题库范围、逐题反馈/集中测验、问题数与时限，岗位背景与技术参考可选，使用已配置聊天模型。创建时自动检查范围，进入会话确认一次外发和费用；规则准备题目后直接作答。旧会话与旧链接兼容。详见[第12轮](../docs/iteration-12-question-bank-training.md)。

建议首次用1道题、0次追问、关键词与自编资料。默认排除演示/自动整理来源，题目不足时检查来源标记并按需要显式纳入。没有参考资料也能练习，但技术维度允许不评分。混合模式需先为所选资料建立同空间索引，或本次明确允许关键词降级。

草稿自动保存7天、不发模型；正式提交后才评价。训练模式一组结束后反馈，模拟模式结束后复盘。暂停/刷新恢复已有记录；未知模型结果不自动重试，主动重试最多两次且重新确认。可保留回答、不评价继续。模型改版时暂停/阻塞页面重新绑定；Embedding空间变更需新会话。

结束后复盘独立生成，汇总失败不丢失问答，可单独重试。逐项0–4练习评价有回答引文与固定参考片段，不计算总分或录取概率。真实模型效果和量表尚未人工验收。实现/限制/工程测试见 [本次说明](../docs/iteration-6-interview-agent.md)。

## 15. 学习中心7A：先做无模型费用验收

本机数据库曾于2026-10-04升级至0021，后于2026-10-29迁移至0025；0026已于2026-11-04完成隔离验证、备份核验和升级；无需再次provision、生成主密钥或添加依赖。API和三个Worker配置保持；服务启动前检查现有进程。收藏、笔记、复习及排期无需模型服务，也不需要新的Worker或Redis定时任务。

从题目详情收藏、设置自评、写笔记并加入立即复习；打开学习中心，先回忆再展开参考，主动选择回忆结果、提示情况及可选自评后提交。独立且明确无提示的连续回忆按1/3/7/14/30天续排；其他情况1天后。没有参考时需确认“仅记录自报结果”，多个采用答案需选择。查看答案不自动完成，不代表掌握或技术正确性。

检查任务暂停、恢复、改期、取消、关闭续排与下一日期；刷新验证持久化。题干改版需按新版重新安排，普通分类调整不改变冻结题干。笔记冲突保留草稿，只有明确重新加载才换编辑基准；回忆文字仅在当前页面临时保存，离开会提示。

已结束面试复盘可批量加入最多10项；已有同题任务保留排期。学习中心选最多10道题进入原面试设置，无费用检查范围；真正准备/评价仍需原外发与费用确认。工作台同步近期学习，来源失效时隐藏内容并在“需要处理”清理关联。

接口前缀 `/api/v1/learning`，写入带UUID `Idempotency-Key` 与对应row_version；身份来自Cookie。设计差异、203后端/64前端/8live替身/5Mock测试、备份恢复核查和完整验收步骤见 [学习实现说明](../docs/iteration-7-learning.md)。选词AI问答已在第16节实现；跨次分析与个性化仍后置。

## 16. 选词AI学习助手7B-1

0021为学习助手最初的数据库基线；本机现已升级至0025。0024增加有界段落进度和SSE订阅，关闭侧栏不取消任务，恢复活动讨论会重新订阅。沿用原密码、MODEL_ENCRYPTION_KEY、API与三个Worker；学习助手由backend.answer_worker处理，不增加Worker、Embedding调用或环境供应商Key。

进入题目详情，选择题干或展开答案后选择单段文字，点击解释/举例/比较/问AI；也可使用整题/整段问AI。选模型和参考资料，先查看固定发送内容，再逐次确认外发。没有证据时不会调用模型，可主动选择标记未核对的通用解释。关闭侧栏不取消任务；最近讨论恢复已有记录，HTTP响应丢失时先核对回执，结果未知只能主动重试。

可将解释编辑后存为来源关联笔记，来源撤回或讨论删除后会失效；笔记编辑中可明确转为独立笔记。桌面阅读区与助手并列，窄屏覆盖抽屉，手机全屏；引用就地展开。无费用选词/预览、真实供应商测试步骤、限额与验证边界见[7B实现说明](../docs/iteration-7b-study-assistant.md)。

## 17. 统一录入、OCR、答案模型和经验单位

- 升级0022后，在“模型设置 → 参考答案”保存一次默认模型。之后各题生成答案自动采用，只需选择本次参考范围并确认外发；Embedding保持独立配置。
- “模型设置 → 图片识别”提供通用OCR和多模态识别。通用OCR使用OpenAI兼容的 `/chat/completions` 图片输入，填写任意兼容供应商的公网HTTPS基础URL、模型ID、Key和识别指令；硅基流动可按其兼容接口填写。基础URL不包含最终资源路径。保留PaddleOCR/Mistral精确协议模式用于已有配置，不根据供应商域名或模型名称分支。
- 图片测试使用系统生成的 `OCR TEST 123` 文字图片，走正式识别和解析流程，不发送面经。账号所有模型共用10次/分钟、100次/天测试额度，失败也计次；429显示实际等待时间，前端只倒计时，不自动重试。
- 在“面经资料 → 录入面经”填写标题，再提供正文、图片或两者。无图片时直接保存，不需要模型；有图片才展开识别与整理、单篇顺序和外发确认。保留原去重、权限及持久任务恢复。
- 创建面试的岗位要求经验、实际经验均默认“年”，可分别切为“月”，如3年=36月；1.5年可用，分数月不可用，空值与0不同。

完整输入契约、迁移边界、测试与业务部署记录见[本轮说明](../docs/iteration-8-import-model-experience.md)。真实OCR识别质量、速度和费用尚未实测。
# 第18轮运行提示（2026-11-08）

业务库已升级至`0036_memory_context_guards`。按原配置启动API与原三个Worker后刷新前端：侧栏“模拟面试”是新的动态问答，旧“题库训练”保留；账号菜单“长期记忆”可管理记忆和个性化设置。后台自动整理会使用已配置聊天模型，可能计费，可关闭自动记录。无需额外启动Worker进程，新任务由answer_worker处理。迁移/验证与实际限制见[第18轮交接](../docs/iteration-18-dynamic-interview-and-memory.md)。


实时语音面试：新增独立 LiveKit 媒体服务与 Voice Runtime，配置、PyCharm 启动及验证范围见[第21轮交付说明](../docs/iteration-21-realtime-voice.md)。原文字模式仍只需原 API/Worker。
## 面经链接导入进程（第22轮）

数据库需升级到当前 head（链接导入自 `0041_link_imports` 起支持）。在启动原有 API/Worker 后，额外运行模块 `backend.link_worker`，工作目录为项目根目录，解释器使用 `backend/.venv`。PyCharm 环境沿用原 extraction worker 的 `WORKER_DB_PASSWORD`、`MODEL_ENCRYPTION_KEY` 和 `APP_DB_HOST/PORT/NAME`；不新增平台 API Key/URL，也不要求复制 Cookie。

浏览器依赖为 requirements 中的 Playwright；Windows 有已安装 Edge 时使用其独立资料目录，否则安装 Chromium：`backend/.venv/Scripts/python.exe -m playwright install chromium`。点击“录入面经→链接导入”后后台获取，需登录时点击进度中的“连接平台并继续”。专用登录资料在已忽略提交的 `.local-link-browser/`，不使用日常浏览器 profile。

本机也可在已配置 Worker 变量的终端运行 `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\start-links.ps1`。普通终端不会继承 PyCharm 的单个运行配置变量。当前是本机桌面方案，视频和远程用户桌面连接器尚未实现。验证、迁移与限制见[第22轮交付](../docs/iteration-22-link-imports.md)。
