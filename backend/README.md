# InterviewFlow：启动与验收

更新：2026-09-29。代码实现账号、私有文本资料、抽取/审核、目标化题库、技术参考资料、固定证据预览、版本化答案/引用，以及4B外部Embedding配置、索引任务和关键词/向量/混合检索。未实现OCR、收藏复习、选词问答、自动语义归并或模拟面试。Mock仍独立保留。

当前API/Worker要求 **0016_openai_compatible**。2026-09-29已按用户授权对本机5432的InterviewFlow完成备份与0015→0016前向升级；升级前后55张表行数及内容摘要一致，RLS与约束复查通过。本机无需再次升级，直接沿用现有API/Worker密码与加密主密钥。该机器运行前配置、备份位置和PyCharm步骤见 [本机运行配置](../docs/local-runtime-setup.md)；原4B功能验收流程为第11节，自定义兼容模型配置见第12节。以下命令均从 `D:\code3\MJAI` 执行。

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

本节最初对应0007；现在 `upgrade head` 会继续到 `0016_openai_compatible (head)`。`interviewflow_app` 已启用则不用再次配置；之后只使用原来的APP_DB_PASSWORD。Worker密码由你设置，不会写入文件。角色已启用后只有明确更换密码才加 `--rotate`。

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

本节为0009题库版本历史说明。当前执行 `upgrade head` 的预期为 `0016_openai_compatible (head)`，见第12节。按原PyCharm配置重新启动API和Worker，前端仍 `npm run dev:live`。若尚未完成0007所需Worker角色/主密钥配置，仍需先完成第8节相应部分；不要通过跳过迁移、切换postgres运行API或放宽表权限绕开报错。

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

## 11. 外部 Embedding 与固定预览：原 4B 验收流程

4B新增0013—0015、6张表，0016升级配置；当前仍55张app表。新环境升级时先停止API及所有Worker，备份需要保留的数据，再使用第12节的管理员迁移命令。`upgrade head` / `current` 应显示 `0016_openai_compatible (head)`。**不要直接运行迁移env.py或服务模块文件**。用户5432已于2026-09-29备份并升级到0016，不需要再重复操作。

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

完整实现、API、保留期与效果限制见 [4B说明](../docs/iteration-4b-retrieval.md)。图片上传/OCR仍未实现，已作为后续独立切片记录；不能把截图直接提交给当前文字资料接口。

## 12. 用户自定义 OpenAI 兼容模型（当前代码）

0016 前向迁移让“模型与密钥”页分别填写**聊天**和 **Embedding** 的配置名称、API 基础 URL、模型名和 API Key；Embedding 还需填写实际输出维度（1–2000）及是否向接口发送 `dimensions` 参数。URL 只支持公网 HTTPS 443（可省略端口），例如 `https://api.openai.com/v1`。应用分别追加 `/chat/completions` 和 `/embeddings`；不要填写完整接口路径。保存配置不发请求；聊天连接测试、抽取、生成、建立索引和向量预览均可能产生费用，按页面分别确认。客户端的模型 Key 仍只经 API 加密入库，旧 DeepSeek/硅基流动配置保留。

聊天兼容范围为 Chat Completions，抽取/答案要求模型返回有效 JSON；服务不支持 `response_format: json_object`、`max_tokens` 或返回其他内容时会给出失败反馈。Embedding 接受标准浮点数组，可选 `dimensions` 请求参数，校验响应实际维度、数值和顺序。模型别名若被供应商重新指向不同权重，系统无法自动识别；请新建 Embedding 配置并重建索引。Embedding 已建空间的 URL、模型、维度和参数方式不能原地修改，名称、密钥及启用状态可以修改。不同 URL、模型、维度和参数方式分别建空间，旧索引不混用；被删配置的向量不立即物理清除。

自定义 URL 在请求时解析所有地址并拒绝非公网 IP；实际 TCP 连接固定到已检查 IP，通过原始域名作 Host、TLS SNI 和证书验证。禁用代理和重定向，不支持本机/内网 HTTP 兼容服务。这是公开互联网 HTTPS 接口的受控接入，并非声称所有第三方兼容服务均可用。避免使用会路由到非公网地址的分流 DNS；网络防火墙仍建议限制出站。

**本机用户库已升级：**2026-09-29迁移前已备份并完成0015→0016升级，重复 `upgrade head` 后仍为 `0016_openai_compatible (head)`；没有调用真实模型，也未更换API/Worker数据库密码或模型加密主密钥。备份与行数/内容核查详见 [本机运行配置](../docs/local-runtime-setup.md) 第1节。以下命令仅供未来新环境或新迁移参考，本机当前无需再次运行。下次用户要求备份/升级时由助手代为执行。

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
