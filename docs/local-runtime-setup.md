# 本机实机测试：运行前配置

更新：2026-09-29。本说明对应 `D:\code3\MJAI` 的当前代码与本机 PostgreSQL。**当前代码和本机用户数据库均为0016**，无需重复升级。

## 1. 本次已完成的数据库操作

- 数据库：`127.0.0.1:5432 / InterviewFlow`，PostgreSQL 18.3。
- 2026-09-28从 `0006_private_workspace` 升级到 `0015_retrieval_guards`；2026-09-29再次备份并升级到 `0016_openai_compatible`。
- 当前 55 张 app 表均开启 ENABLE/FORCE RLS；没有未验证的约束。
- 原有 40 张表的行数和原列内容指纹一致；原本为空的 `embedding_spaces` 按 0013 迁移新增一条固定模型元数据。
- 对0016重复执行 `upgrade head` 成功，没有重复执行迁移；升级前后55张表共11行，逐表行数与内容摘要全部一致，RLS仍全部 ENABLE/FORCE，未验证约束为0，Worker没有得到凭据表直接读取权限。
- 2026-09-28 迁移完成当时，`interviewflow_app` 已启用、`interviewflow_worker` 尚为 NOLOGIN；用户随后报告已成功执行 `backend.provision_runtime --worker`。本次未重新核查密码登录；如果已经按之前步骤启用 Worker，不必再执行下一节。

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

两次数据库归档均已读取目录并完整解码；未执行恢复演练。备份仍在同一台机器，建议另存一份到你自己的备份位置。数据库归档不代替加密主密钥备份。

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

如果你已经保存过主密钥，继续使用原值。本次数据库检查显示聊天和 Embedding 配置均为零；如果从未生成过主密钥，可在自己的本机终端执行一次：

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

1. 启动 PostgreSQL 和 Redis。本次核查时 PostgreSQL 已监听 5432，Redis 默认 6379 未监听；如果你将 Redis 配置为别的端口，同步修改四个运行配置。
2. 在 PyCharm 启动 API。
3. 浏览器访问 `http://127.0.0.1:8000/health/ready`，应返回 `{"database":"ok","redis":"ok"}`。`/health/live` 只检查进程；访问 `/` 返回 404 正常。
4. 启动三个 Worker，确认出现对应 `worker_ready` 日志。启动 Worker 会处理已排队的任务；`--once` 也会执行任务，并非 dry-run。本次仅执行迁移，没有启动这些进程或调用外部模型。
5. 在另一个终端启动前端：

```powershell
cd D:\code3\MJAI\frontend
npm run dev:live
```

访问 `http://127.0.0.1:5173`。`npm run dev` 为独立 Mock 模式，不用于真实后端验收。5173 如果被占用，先处理占用再启动，不要随意更换端口。

## 6. 提供商 API Key

登录真实前端后，点击右上角的用户头像/昵称，在下拉菜单选择“模型设置”。弹窗分为“聊天模型”和“Embedding · 语义检索”两个标签页，分别保存：

- 聊天/抽取/答案：由用户填写名称、OpenAI兼容基础URL、模型名称及API Key；现有DeepSeek配置仍可使用。
- 向量索引/向量查询：由用户填写独立的名称、兼容基础URL、模型名称、输出维度及API Key；现有硅基流动配置仍可使用。

不需要将这两种提供商 API Key 填入 PyCharm 环境变量。保存配置不会调用远端；连接测试、抽取、索引、题干向量化、答案生成按页面分别确认，可能产生费用。

停止使用 PyCharm 的停止按钮，或在对应终端按 Ctrl+C。完整功能验收顺序见 `backend/README.md` 第 11 节；图片/OCR和模拟面试尚未实现。
