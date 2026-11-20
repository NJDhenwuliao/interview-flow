# InterviewFlow 数据库运行说明

> 当前 head 为 `0042_evidence_practice`（2026-11-18，123 表），原 121 表旧列摘要一致，备份、RLS、约束和权限已核验。无需重复运行迁移。专项补练见[第28轮](../docs/iteration-28-evidence-practice.md)，链接导入见[第22轮](../docs/iteration-22-link-imports.md)。下文早期版本为历史记录。

> 2026-11-12第21轮当前head为 `0040_voice_partial_guard`，119表，原114表原列摘要一致、备份解码及RLS核验通过。新增受限语音角色与5张语音表，本机凭据配置完成。证据与启动见[第21轮](../docs/iteration-21-realtime-voice.md)。下文0038及以前为历史状态。

> 2026-11-10第20轮当前head为`0038_mock_learning_stream`、114表。已备份完整解码、0037→0038和重复upgrade、原114表原列摘要及RLS/权限核验；新增学习进度受限RPC及分离任务通道，不触发模型或重放旧任务。用户停服务后助手未重启，按原配置启动即可。备份及边界见[第20轮](../docs/iteration-20-mock-learning-and-pacing.md)。下文0037及以前为历史记录。

> 2026-11-10第19轮：当前代码/业务库为`0037_mock_recovery`、114张app表。0036→0037及重复upgrade、备份完整解码、114表原列摘要与RLS/约束/运行权限检查通过。仅新增/替换受限恢复和复盘重绑函数，无业务夹具或真实模型调用；API/三个Worker未自动启动。备份SHA与变更见[第19轮](../docs/iteration-19-mock-reliability.md)。下文0036及以前为历史记录。

> 2026-11-08第18轮：当前代码与本机业务库为 `0036_memory_context_guards`（114张app表）。0032–0033新增长期记忆/上下文/任务与独立模拟面试18表，0034–0036完善个性化与来源/恢复守卫；0031→0035→0036均先备份完整解码、重复upgrade，原表原列摘要一致、全表RLS/约束与运行权限通过。新模拟面试和记忆由原answer_worker处理。API/三个Worker保持用户已停止状态，启动后刷新前端；无真实模型调用。详见[第18轮](../docs/iteration-18-dynamic-interview-and-memory.md)。下面0031及以前为历史记录。

> 2026-11-06：代码与本机5432库均为 `0031_resume_asset_retention`（96张app表）。8项隔离SQL验证后，业务0028→0030→0031和重复upgrade通过；备份完整解码，原93表原列摘要不变，96表ENABLE/FORCE RLS、0未验证约束，窄权限核验通过。见[第16轮交接](../docs/iteration-16-training-coaching-and-profile.md)。原API/Worker未重启，密码/主密钥不变。

2026-11-04用户已持续授权每轮迭代完成相应迁移。0026现已部署，无需再次执行补迁移脚本。维护工具保留备份/连接/版本守卫；显式指定PID选项仅可断开同库同用户无打开事务的pgAdmin空闲连接。管理员密码只通过本机窗口交互使用、进程结束恢复环境；未改运行密码或模型主密钥，未调用模型。

> 2026-10-04 历史状态：当时代码及用户5432库为 `0021_study_assistant`，93张app表。新增选词学习助手七表、笔记来源关联、固定证据/命令/任务与失效传播；不新增Worker。备份和恢复核查见 [本机运行配置](../docs/local-runtime-setup.md)，学习助手验收见README第16节。

2026-10-12目录更新：运行连接位于 `infrastructure/database/session.py`，管理员迁移配置位于 `infrastructure/database/migration_config.py`，管理脚本实现位于 `cli/`；旧管理模块入口仍兼容。Alembic环境导入已同步，历史revision内容不变，本轮未连接、备份或升级用户库。目录导航见 [后端结构说明](../docs/backend-structure.md)。

## 当前落地范围

本机数据库：`localhost:5432`，数据库名严格保留大小写 `InterviewFlow`，UTF-8。
历史验证环境：PostgreSQL 18.3、pgvector 0.8.5、Python 3.13.5。当前已实现 Redis 限流/健康检查代码；7B浏览器已使用真实Redis测试DB15，未做停启故障测试。

按照根目录 `SQL_Desgin.md` 第21节分阶段实施，0025业务库为 **93张app业务表**，另有 `public.alembic_version`。0022—0025只增加字段、函数和索引，不新增业务表：

| 迁移 | 范围 |
| --- | --- |
| `0001_foundation` | 33 表：账户、空间、公司/分类、岗位版本与薪资、文档/资产/证据、应聘流程/轮次/原始提问、标准题、审核、答案版本/段落、收藏/笔记/学习事件 |
| `0002_retrieval` | 6 表：切块、向量空间、向量、索引代次、代次成员、答案引用；安装 vector 扩展 |
| `0003_integrity` | 分类类型、证据范围、内容版本保护触发器，缺失的外键查询索引 |
| `0004_auth_rls` | 登录会话表、请求上下文函数、个人空间 RLS 策略 |
| `0005_rls_function_grants` | 为 RLS 安全函数授予最小执行权限 |
| `0006_private_workspace` | 非超级用户运行/认证函数角色、私有资料 RLS、幂等表、演示与授权确认字段 |
| `0007_extraction`（用户库已执行） | 加密模型配置、持久化抽取任务、Worker窄函数/角色、来源关联的审核/题目权限 |
| `0008_question_library`（用户库已执行） | 私人公司/岗位标签、提问分类版本、题库修改审计、标准题知识点、多来源可见性、发布撤回 |
| `0009_text_segment_guard`（用户库已执行） | 分离图片与文本校验分支，避免批量文本入库触发无关图片表权限检查 |
| `0010_reference_library`（用户库已执行） | 文档版本技术元数据、参考资料片段与关键词检索权限 |
| `0011_reference_answers`（用户库已执行） | 3张答案任务/来源/证据表，答案版本关联、领取/发布函数与依赖RLS |
| `0012_answer_guards`（用户库已执行） | 答案任务精确题目版本外键、状态与参考资料种类守卫 |
| `0013_embedding_jobs`（用户库已执行） | 3表：独立Embedding配置、索引任务与片段进度；复用既有向量空间/向量/索引表；窄Worker函数 |
| `0014_retrieval_previews`（用户库已执行） | 3表：固定预览、资料版本范围、证据清单；后台检索、依赖RLS、答案预览外键 |
| `0015_retrieval_guards`（用户库已执行） | 固定预览/答案清单一致性、来源索引绑定守卫 |
| `0016_openai_compatible`（用户库已执行） | 聊天及Embedding基础URL/模型配置；变维Embedding身份注册与Worker透传；检索维度约束跟随向量空间；私有空间目录权限 |
| `0017_image_imports`（用户库已执行） | 3张图片导入/有序任务/不可变识别批次表，vision配置用途与默认、受控图片/转录段、自动发布来源标记、Worker领取/完成/发布/清理窄函数 |
| `0018_interview_agent`（用户库已执行） | 24张面试会话/候选/来源/计划/问答/草稿/命令/run/invocation/证据/评价/报告/事件/工具/检查点与pending writes表，ENABLE/FORCE RLS，API模式授权，窄Worker执行与租约恢复 |
| `0019_learning_reviews`（用户库已执行） | 4张review_tasks/review_attempts/learning_commands/learning_interview_links表；复用学习状态/笔记/事件表；事件序列与学习revision、RLS/窄写函数、归并及面试删除来源解除 |
| `0020_learning_guards`（用户库已执行） | 空值及来源ID守卫、本地上午排期、完成状态/版本关系约束、整批幂等回执；不新增表 |
| `0021_study_assistant`（用户库已执行） | 七张study线程/消息/预览/证据/任务/引用/命令表，笔记来源关联、RLS/窄任务函数、失效及删除传播 |
| `0022_import_model_settings`（2026-10-16用户库已执行） | answer用途独立默认；recognition_mode及OCR约束；Worker领取协议和识别版本；保留RLS与原窄函数权限，不新增表 |
| `0023_openai_ocr`（2026-10-16用户库已执行） | 增加供应商无关的OpenAI兼容图片对话OCR、可配置识别指令和协议版本；保留0022旧协议兼容，不新增表 |
| `0024_study_stream_progress`（2026-10-29业务库已执行） | 学习助手部分回答及受限读写函数；不新增表 |
| `0025_default_embedding_config`（2026-10-29业务库已执行） | 每个个人空间最多一个启用的默认Embedding配置；不新增表 |
| `0026_general_answers`（2026-11-04业务库已执行） | 可选资料的general答案模式、答案依赖/发布守卫；新题库训练自动开始及预算，不新增表 |
| `0027_study_context`（2026-11-05业务库已执行） | 服务端按段落提取划词语境、新任务study_v2提示词版本及领取元数据，不新增表 |
| `0028_answer_learning_context`（2026-11-05业务库已执行） | 学习答案冻结必要面经背景、领取/发布及撤回依赖守卫，不新增表 |
| `0029_training_coaching`（2026-11-06业务库已执行） | 十分制/综合分、具体不足及改进答案，保留历史量表 |
| `0030_personal_profile`（2026-11-06业务库已执行） | 私有个人档案、简历任务/图片三表，经验快照与窄任务函数 |
| `0031_resume_asset_retention`（2026-11-06业务库已执行） | 旧闲置上传清理识别简历图片引用，防止误删 |

`agent_runtime` 仍为空私有Schema。LangGraph 1.2.12采用官方BaseCheckpointSaver契约的受限适配，业务表为app.interview_checkpoints与interview_checkpoint_writes，保存typed全snapshot和pending writes；没有伪造官方PostgresSaver内部表，也不向Worker授予Schema建表权。

**这不是设计稿全部未来模块的一次性落地。** 面试、单次复盘和基础学习复习已实现；长期画像、全站聊天、通用任务/outbox、完整删除治理与公开发布尚未落地。各模块专用任务不能当作通用工作流/计费平台。数据库测试通过不代表用户实机与远端模型已经验收。字段、关联和保留规则见SQL_Desgin.md第24.14—24.16节。

## 创建与迁移

从项目根目录执行。`requirements.txt` 是后端运行与数据库迁移的直接依赖声明，`requirements-db.txt` 保留为数据库专用依赖；`requirements-db.lock` 是本次实测的完整版本快照。

```powershell
python -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements.txt
$env:PGHOST = 'localhost'
$env:PGPORT = '5432'
$env:PGUSER = 'postgres'
$env:PGDATABASE = 'InterviewFlow'
$credential = Get-Credential -UserName $env:PGUSER -Message '输入本机 PostgreSQL 凭据'
$env:PGPASSWORD = $credential.GetNetworkCredential().Password
try {
    backend/.venv/Scripts/python backend/create_database.py
    if ($LASTEXITCODE -ne 0) { throw '创建数据库失败' }
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini upgrade head
    if ($LASTEXITCODE -ne 0) { throw '迁移失败' }
    backend/.venv/Scripts/python -m alembic -c backend/alembic.ini current
} finally {
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
    $credential = $null
}
```

脚本只创建精确命名的 `InterviewFlow`，已有同名数据库时保留，不执行 DROP、重置或覆盖。迁移有数据库级 advisory lock 和事务保护，重复 `upgrade head` 不重复建表。生产使用独立迁移管理员，不能将 postgres 管理员凭据交给 API。

`.env.example` 仅说明变量，本次工具不自动加载 `.env`。密码只在当前进程环境中短期提供；不出现在配置、URL、迁移、测试样本或说明中。

## 权限边界

- 全部 40 张业务表已 `ENABLE/FORCE ROW LEVEL SECURITY`；撤销 PUBLIC 对 app Schema、表和函数的访问。
- Redis 不作为 PostgreSQL 的替代存储：缓存、限流、会话辅助状态和队列可放 Redis，但业务事实、版本、幂等结果、权限与审计必须持久化在 PostgreSQL。缓存丢失时应能重建或安全降级。
- 后续 Redis 接入需使用独立配置与命名空间，包含 TTL、序列化版本、容量/淘汰策略和访问认证；权限缓存键需绑定用户/空间及 `access_revision`，内容缓存需绑定 `content_revision` 和内容/模型版本。
- **0006 待执行**：新增 interviewflow_app 和不可登录的认证函数执行角色，后者也不具备 BYPASSRLS。API 不直接读取密码表，认证由固定 search_path 的窄 SECURITY DEFINER 函数完成。身份来源为有效会话摘要而非任意用户 UUID；仅开放个人空间及文档/版本，其他业务表默认拒绝。真实授权测试尚未执行，不得使用管理员绕过启动检查。
- 超级用户天然绕过 RLS，`FORCE` 不能限制 postgres；当前管理员仅用于建库、迁移和本机验证。
- 私有/公共引用的复合 FK 保证对象和版本匹配，不等于已经完成跨空间读取授权。公开发布、成员身份修改、最后一个 owner、合并防循环及撤回传播仍需后续服务事务/治理模块。
- 不设置真实用户、默认登录密码、公开目录数据或演示业务数据。

## 验证

先设置上述 PG 环境变量和密码，然后执行：

```powershell
$env:INTERVIEWFLOW_DB_TEST = '1'
try {
    backend/.venv/Scripts/python -m unittest discover -s backend/tests -v
    if ($LASTEXITCODE -ne 0) { throw '数据库测试失败' }
} finally {
    Remove-Item Env:INTERVIEWFLOW_DB_TEST -ErrorAction SilentlyContinue
    Remove-Item Env:PGPASSWORD -ErrorAction SilentlyContinue
}
```

测试必须显式启用；使用真实 PostgreSQL，每个测试的样本写入均回滚。RLS 测试在事务内临时创建 NOLOGIN/NOBYPASSRLS 角色并回滚，因此需要本机管理员权限。不要对未经授权的生产数据库运行这些测试。

覆盖：版本归属、跨空间写入、重复版本/学习事件、未知经验语义、分类类型、来源版本匹配、解析批次、字符范围、不可变正文、乐观锁版本递增、向量维度/哈希/零向量、索引代次唯一性与 RLS 默认拒绝。

## 后续扩展与限制

当前代码及用户5432库head均为 `0031_resume_asset_retention`（96张app表），0031已部署。后续业务变更先隔离验证、备份核验，再执行前向revision，禁止修改已部署迁移。0010—0012是历史4A增量；详细历史范围见顶部迁移表。

技术参考资料更新保留旧引用版本；移除时通过依赖RLS阻止派生答案读取。答案任务事实在PostgreSQL，Redis仅短期唤醒。详细设计见 `../docs/iteration-4a-answers.md` 及 `../SQL_Desgin.md` 24.10节。

- 后续变更新建 Alembic revision；已执行迁移不得原地修改。当前无自动 ORM 建表；FastAPI 使用独立 APP_DB_* 连接参数，要求完成0006。
- 本次省略指向未实现模块的字段，例如 `processing_job_id`、`extraction_run_id`、`generation_run_id` 和 `deletion_request_id`，后续与实际 FK 一起增加；不创建无约束的 UUID 占位字段。
- `question_occurrences.document_version_id` 是用于复合 FK 的明确冗余列，保证来源链接和片段属于同一文档版本。
- 向量空间没有预设真实模型和维度，不创建任意 1536 维索引。本次验证了真实向量存储与距离运算；生产 ANN 索引需选定模型、建立固定维度/space 部分索引，再验证计划和召回。
- 内容更新触发器禁止原地改写版本正文；当前允许有限审核/生命周期元数据更新。完整删除/脱敏需后续受控迁移与服务，不能直接绕过触发器。当前并未实现安全的自助物理删除或严格的全链路内容发布封存，管理员仍有物理删改权限。
- 非法状态集合在库中约束，合法状态之间如何流转仍由服务事务实现；FK、唯一键不代替授权、模型调用幂等或外部计费控制。
- 普通外键使用 PostgreSQL 默认 `NO ACTION`，不默认级联删除主业务记录；current-version FK 可延迟至事务末尾检查。
- 禁用自动破坏性 downgrade，不执行 schema CASCADE 删除。回退需单独评审恢复或前向修复，不承诺可无损回滚已写入的业务数据。
- 已进行隔离SQL/RLS跨用户验证与0019前真实用户备份独立恢复核查；未进行生产规模性能、异机灾备恢复或真实向量检索质量验收。
- Redis Python 客户端已安装并记录版本；本机 Redis 3.2.100 已用 RESP2 (`protocol=2`) 验证 `PING` 成功。Redis 服务的故障恢复、缓存越权、过期和队列重复投递测试尚未执行。Redis 3.2 不支持 RESP3 `HELLO`，连接配置必须显式使用 RESP2，后续升级 Redis 后再评估切换。
- Redis 限流故障通过离线替身测试；真实故障恢复、缓存越权、过期和队列重复投递尚未验证。

## 学习权限、升级与验证

学习涉及七张表：已有user_question_states/learning_notes/study_events及四张新增表。API通过有效会话读RLS投影，写入只执行固定动作的窄函数，不获得任意表写入权限；Worker无新增学习表直接读写权。NOLOGIN执行者在函数内检查owner/空间、版本和可见性，PUBLIC没有写函数执行权。

任务同用户同题待复习/暂停部分唯一，attempt活动部分唯一，parent_task唯一保证唯一后继；事件复合FK绑定同用户同题，完成状态/事件和答案版本归属有库约束。完成、事件和续排在同一事务，排期依赖服务器时间与用户时区，不依赖Redis时钟。

助手已先备份完整解码再升级0018→0019→0020。0019事件序列回填导致workspace版本/更新时间更新，实际恢复0019前用户归档到隔离55445后核验82表业务内容不变；0019→0020核验86表原列摘要全一致。两个revision现已部署，禁止原地修改。备份前缀、SHA-256与恢复范围见 [学习实施](../docs/iteration-7-learning.md)；恢复真实数据的库只做私有核查，不跑测试夹具或模型。

本轮203项后端测试在新建隔离库全部通过，随后29项定向回归及双连接学习竞态验证通过。测试不能指向用户业务5432库；真正的长期画像、通知、笔记正文修订历史与完整账号擦除仍需后续独立设计。

## 选词学习助手权限与升级

0021新增七表并给learning_notes增加source_study_message_id/source_mode。所有新表ENABLE/FORCE RLS、同owner复合FK；API只窄写，Worker只领取/开始/完成/发布/sweep，不直接读取消息或凭据。每线程一个活动任务，命令键和正式消息唯一，模型结果先持久化再发布。

2026-10-04助手备份完整解码后升级0020→0021及重复验证，原86表原列内容不变，93表全部RLS、0未验证约束。备份前缀InterviewFlow-before-0021-20261004-155254，SHA及核查报告见[7B实现](../docs/iteration-7b-study-assistant.md)。0021已部署，不得原地改写。

## 0023业务部署核验（2026-10-16）

停止原API/Worker并确认无其他数据库连接后，执行maintenance_upgrade先备份及完整解码，再升级/重复并审计。93表原列内容一致、全部ENABLE/FORCE RLS、0未验证约束；Worker没有凭据表SELECT，图片领取函数仍有EXECUTE。原API及Worker登录/角色/版本检查通过，随后使用原本机环境恢复API和三个Worker，/health/live、/health/ready均200（数据库/Redis正常）。没有向用户库写入测试夹具或主动调用供应商。

归档InterviewFlow-before-0023-20261016-221706.dump及同前缀审计/验证记录保存在.local-backups并Git忽略；SHA-256 d928cc8f5c087d0cd6e2078074214a72d5f5a6f5eb10def9f2f0277b2800025e。本轮未恢复演练，密码/主密钥保持原值。0023已部署，后续追加迁移，不可原地改写。

## 0024/0025业务迁移（2026-10-29）

0024增加学习助手有界流式输出字段及受限读写函数；0025为个人空间Embedding配置增加默认标记及唯一默认索引，均不新增业务表。

业务库迁移前归档 `.local-backups/InterviewFlow-before-0025-20261029-231744.dump`，SHA-256 `bee62364b39405e6fe84a3c19309c239257bbac800ec9e0572c08d6e3d3e347b`。归档完整解码后，隔离PostgreSQL及业务库均执行0023→0025和重复upgrade。业务审计前后93表原有列的行数及内容摘要一致，RLS全部ENABLE/FORCE，未验证约束为0。Worker未获得模型凭据表或学习正文的直接SELECT，学习窄任务函数权限保留。没有做真实归档恢复演练，也没有更改数据库运行密码或模型主密钥。

迁移后API/Worker未由本轮重启或健康检查。隔离实例已停止，数据目录和审计文件保留。后续启动前确认进程状态，避免重复启动。


第21轮实时语音迁移 `0039_realtime_voice`：新增5张强制RLS表和受限 `interviewflow_voice` 运行角色，原114表原列保留。迁移与本机账户初始化见[第21轮交付说明](../docs/iteration-21-realtime-voice.md)；语音账户不使用 API/Worker 密码，也不能直接读取模型或对话表。
第22轮链接导入迁移 `0041_link_imports`：新增2张强制RLS表（共121表），Worker仅固定领取/心跳/完成函数，原模型凭据读取权限不扩大。2026-11-16已备份完整解码、0040→0041/重复upgrade、原119表原列摘要一致及RLS/约束/权限核验；业务已完成迁移，无需重跑补迁移脚本。备份与验收边界见[第22轮](../docs/iteration-22-link-imports.md)。
