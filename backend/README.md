# 第一轮业务切片：启动与验收

更新：2026-09-16。代码实现了账号与个人文本资料库；未实现结构化抽取、OCR、RAG、AI 答案或模拟面试。Mock 演示仍单独保留，不能作为这些功能已完成的证明。

本轮未连接实际 PostgreSQL/Redis 做业务验收，也未执行新增迁移。历史数据库记录为 `0005_rls_function_grants`；当前代码要求 `0006_private_workspace`。以下命令均从 `D:\code3\MJAI` 执行。

## 1. 依赖

已有 `backend/.venv` 可直接使用。新环境先执行 `python -m venv backend/.venv`：

```powershell
backend/.venv/Scripts/python -m pip install -r backend/requirements-db.lock
backend/.venv/Scripts/python -m pip check
```

`requirements.txt` 是直接运行依赖；历史命名的 `requirements-db.lock` 现在是完整运行环境快照，包含 FastAPI。测试另外安装 `requirements-dev.txt`。脚本不自动读取 `.env`，`.env.example` 只是变量说明。

## 2. 执行前向迁移并配置独立角色

先备份需要保留的数据。0006 新建两个集群角色、收紧旧 RLS、增加授权确认/演示标识和幂等表，不删除业务数据；其他业务模块默认拒绝运行角色访问。新增角色名若与非本项目管理角色冲突会主动终止。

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

删除为逻辑删除，历史正文不再通过应用开放；并非物理清除、备份擦除或完整派生数据删除。未开放其他派生模块的运行角色权限。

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

未实施项：邮箱验证、找回密码、会话管理页、过期会话/幂等记录清理策略、真实多连接并发测试、完整审计/删除治理、AI 链路。当前不是可直接公开上线的生产版。
