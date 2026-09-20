# InterviewFlow：启动与验收

更新：2026-09-19。代码实现账号、私有文本资料、模型配置、持久化抽取/审核，以及组合筛选、题目/分类纠错、同题人工归并、多来源题库和离线评测工具。未实现OCR、RAG、AI答案、自动语义归并或模拟面试。Mock仍独立保留。

用户已报告本机执行0006、配置应用角色和后端启动成功，尚未收到后续实机验收结果。当前API/Worker要求 **0009_text_segment_guard**；本轮只在隔离临时集群验证，**没有升级用户5432数据库，没有实际调用收费模型**。0007模型配置见第8节，目标化题库升级见第9节。以下命令均从 `D:\code3\MJAI` 执行。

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

本节最初对应0007；现在 `upgrade head` 会继续到 `0009_text_segment_guard (head)`。`interviewflow_app` 已启用则不用再次配置；之后只使用原来的APP_DB_PASSWORD。Worker密码由你设置，不会写入文件。角色已启用后只有明确更换密码才加 `--rotate`。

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

1. 前端用 `npm run dev:live`，登录后进入“模型设置”；添加 DeepSeek API Key，保存不收费。
2. “测试连接”需要弹窗确认，会发送短测试消息，**可能计费**。这一步可跳过。
3. 保存自编/获许可的面经 → 详情“AI 整理” → 核对原文和模型 → 勾选发送与费用同意 → 创建任务。
4. 后台 Worker 读取任务，页面显示排队/运行/待审核；关闭网页不会取消任务。未启动 Worker 会一直排队。
5. 左侧原文，右侧修改公司、岗位、轮次、问题及连续证据；可添加/移除经历、轮次、问题；保存草稿，或拒绝，或确认入库。
6. “个人题库”查看问题、提问来源标签、演示标识和可折叠原文证据。当前没有参考答案，不把作者建议算成真实被问。
7. 双标签审核冲突时先保留草稿并重新读取服务器状态，核对服务器草稿再提交；发布后为只读。修改原文后旧题隐藏，重新抽取新版本。
8. 移除来源后任务详情与题目不可访问。取消只能丢弃结果，不能保证撤回远端请求或避免已产生费用。

首批仅接入固定 DeepSeek 官方域名与 `deepseek-chat` 标识，未实测你账号的远端模型可用性/JSON输出效果；如果供应商改变模型别名，需要显式更新适配和迁移，不静默替换模型。暂不支持任意 URL、其他提供商、本地模型或模型效果保证。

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

本节为0009题库版本历史说明。当前执行 `upgrade head` 的预期已更新为 `0012_answer_guards (head)`，见第10节。按原PyCharm配置重新启动API和Worker，前端仍 `npm run dev:live`。若尚未完成0007所需Worker角色/主密钥配置，仍需先完成第8节相应部分；不要通过跳过迁移、切换postgres运行API或放宽表权限绕开报错。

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

## 10. 参考资料与答案 v1：当前启动入口

先停止API和两个Worker，备份自己的数据库；沿用第9节迁移命令执行 `upgrade head`，预期 `0012_answer_guards (head)`，49张app表。新增0010—0012；不修改已发布0001—0009，不需要新密码或新密钥变量。

已有API和抽取Worker启动方式不变。另开一个终端或PyCharm运行配置：

```powershell
cd D:\code3\MJAI
backend/.venv/Scripts/python -m backend.answer_worker
```

PyCharm选择**模块名称** `backend.answer_worker`，解释器 `D:\code3\MJAI\backend\.venv\Scripts\python.exe`，工作目录 `D:\code3\MJAI`。环境变量沿用抽取Worker的APP_DB_HOST/PORT/NAME、WORKER_DB_PASSWORD、MODEL_ENCRYPTION_KEY及Redis配置。不要直接运行services里的文件；不要把PGPASSWORD留给运行服务。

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

参考资料及Markdown以安全源文展示，答案为纯文本结构化段落；不执行HTML或自动加载远程图片。第一版是关键词检索，不是向量RAG；尚无收藏、选词问答或模拟面试。

离线评测工具：

```powershell
backend/.venv/Scripts/python -m backend.evaluation.answers --export-dataset --split test
backend/.venv/Scripts/python -m backend.evaluation.answers --self-check --split all
```

自检不是模型成绩，12条合成草案尚未人工认证。完整接口、故障及删除边界见 [迭代4A说明](../docs/iteration-4a-answers.md)。本次未升级用户5432库、未调用付费模型；实机及真实效果由用户后续验收。
