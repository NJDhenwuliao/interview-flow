# 选词学习助手7B-1：实际实现与验收

更新：2026-10-30。此文档记录7B-1及0021时期的实现基线；本机当前数据库为0025。2026-10-28另增学习助手有界结构化段落SSE展示（0024）、Markdown呈现和活动任务恢复订阅；逐token前端展示、跨次分析7C和个性化7D仍后置。

## 1. 已实现的使用流程

1. 用live前端打开个人题库中的题目。题干、折叠参考答案是阅读主区；来源、修正、分类、归并和历史收在“来源与管理”。
2. 选中题干或单个答案段落的1—600个Unicode码点，使用“解释 / 举例 / 比较 / 问AI”；也可用整题或整段问AI入口。原文不trim、不替换换行、不执行代码。
3. 侧栏绑定固定题目/答案版本及选段，先填写问题、选择已命名的聊天模型和技术参考资料。设置按钮继续打开原账号模型设置弹窗，保留学习草稿。
4. “查看发送内容”执行本地关键词检索，展示固定的题目、必要上下文、本次问题、有限同题历史和最多6个片段。此操作不请求供应商。
5. 勾选本次外发/费用同意后发送。回答由原answer_worker轮转处理，界面显示排队、生成、保存、完成或错误状态。查询和展开不触发模型。
6. 引用在回答内展开，避免阅读、助手、引用三列并排。资料命中或引用标签存在均不代表论断已核实。
7. 关闭侧栏不取消任务；在原题“最近讨论”恢复。结果未知不自动重发，主动重试重新准备预览并同意，沿用原用户消息，最多两次。
8. 回答可编辑后保存到学习笔记，每条助手消息至多一个初始导出。默认关联来源；在笔记编辑页可明确转成独立笔记。

无检索证据时不调用模型。用户可以主动改为“通用解释（未由资料核对）”，此模式引用为空、笔记保留未核对标记。学习助手不自动收藏、改自评、排复习或改参考答案。

## 2. 实现位置与数据边界

| 位置 | 职责 |
| --- | --- |
| backend/study_schema.py、prompts/study_v1.txt | 严格请求、码点选段、结构化结果、长度/引用约束和版本提示词 |
| backend/services/study.py、study_routes.py | Cookie身份、关键词固定证据、服务端历史、受限读写与回执 |
| backend/study_runtime.py、answer_worker.py | 答案/面试/学习公平轮转，一次模型尝试，保存与发布分开恢复 |
| backend/migrations/versions/0021_study_assistant.py | 七表、复合FK、RLS、幂等/CAS、领取/开始/完成/发布与失效清理 |
| frontend/src/composables/useTextSelection.ts | 跨文本节点的UTF-16 DOM区间到Unicode码点映射、原文一致性校验 |
| frontend/src/components/study/ | 可选择原文、浮动工具条、响应式侧栏、预览/同意/任务/引用/笔记 |
| frontend/src/composables/studyPending.ts | 按账号隔离的会话级待确认命令；仅ID、版本、hash和原同意，不保存正文或Key |
| backend/maintenance_upgrade.py | 沿用既有备份工具，补指定revision/输出目录及学习Worker权限核查 |

七张新表为study_threads、study_messages、study_previews、study_evidence、study_jobs、study_message_citations、study_commands。learning_notes增加source_study_message_id及source_mode。线程绑定题目版本、可选答案版本/段落、码点区间、原文hash；来源、任务、消息、引用及笔记使用同owner/空间/题目的复合外键。

API只有受RLS过滤的读取和窄写函数执行权；Worker只有限定的任务函数，不直接读写学习正文或凭据表。所有函数固定search_path、撤销PUBLIC执行权，执行者NOLOGIN且有明确策略；角色仍不得BYPASSRLS。既有学习函数通过0021前向更新，不改已部署0019/0020。

## 3. 恢复、生命周期与限额

模型结果先保存为publishing，再另事务发布正式助手消息；保存后崩溃由下次领取直接发布，不调用模型。开始标记、租约token、版本及来源重查拒绝迟到完成。请求结果未知时不自动付费重试；无法保证撤回已外发内容或供应商费用。

发送HTTP响应丢失后暂停新的发送，保留原命令标识。重开侧栏先查回执；确无回执时用户可主动恢复，以同一标识及不可变输入重放。恢复不创建第二份用户消息。浏览器sessionStorage被禁用时只有当前组件内存恢复；关标签后仍可从原题最近讨论查询已入库任务。

题干或答案集合版本变化后旧讨论可历史阅读，但不能继续当前生成，需要重新选新版。题目没有有效来源、答案撤回、参考资料撤回/删除、线程删除时，受影响正文不可读并清理关联导出笔记。首版保守处理：任一已消费预览的资料失效，整个线程及仍关联笔记失效；不宣称精确到单条下游消息。已显式独立化的笔记保留，题目本身失效仍遵守学习中心的题目可见性。

删除前请求笔记影响预览，以线程版本和关联笔记指纹确认；并发独立化/编辑使旧确认失效。数据库清理不包括用户已复制的文本、第三方及历史归档。账号/模型状态部分清理依赖Worker sweep，RLS先阻止读取；无后台自动物理删除到期预览。

| 限制 | 首版值 |
| --- | --- |
| 有效讨论 | 每题20个、个人200个 |
| 讨论轮数 | 6轮 / 12条消息 |
| 选段 / 整段 | 600 / 6000码点 |
| 本次问题 / 回答总正文 | 1200 / 6000字符 |
| 参考范围 / 固定证据 | 10份 / 6片且总8000字符 |
| 预览有效期 | 30分钟 |
| 待消费有效预览 / 24小时预览 | 5 / 100 |
| 活动学习任务 / 24小时创建任务 | 2 / 60，包含失败取消重试 |
| 每条用户消息的主动重试 | 2次 |
| 学习笔记 | 每题50、个人2000，沿用7A |

这些是当前SQL固定产品限额，尚未做部署级动态配置。全文历史超过12000字符或请求总上下文超过26000字符时拒绝；不偷偷截掉必要历史。

## 4. 验证记录

在55449全新隔离集群从空库至0020，再至最终0021；带自编面经/题目/参考/学习记录的0020库先归档、完整解码后升级/重复，原86表原列指纹一致。不能复用早期study_v1或55448开发草案库宣称最终迁移通过。

后端本轮最终27项定向测试全通过：包含选段/严格同意/结构/引用、真实SQL权限和幂等、结果保存与发布恢复、未知/重试/取消fencing、错误Worker结果转失败、来源/答案撤回、导出与独立笔记、7A回归和93表schema检查。独立双连接验证同键发送/回执、唯一领取、重复发布、笔记唯一导出及异键发送冲突。

最终默认发现217项，79离线通过/138真实SQL按配置跳过；Python编译与pip check通过。此前全套SQL209项中208通过，仅表数旧期望86失败；已改93并在最终迁移重验通过。本轮不把此前开发库全套当最终空库的全套验证。前端69项单元/组件测试及Mock/live类型检查、两种构建通过，涵盖选段和丢响应恢复。最终结果以本次交接记录为准。

四项真实浏览器测试通过。套件使用5175→8001→受限API账号→55449合成库→受限Worker，Redis测试DB15及独立前缀；模型HTTP使用httpx.MockTransport注入，只在测试模块生效，没有允许用户配置内网模型端点。真实流程覆盖导入、自编抽取替身、审核发布、技术参考、答案生成替身、选词、固定证据、回答、笔记和资料撤回。未知结果恢复不增加用户消息；答案段落导出后在UI独立化/删讨论保留笔记、丢发送响应后刷新查真实回执、模型弹窗保留学习草稿均通过。截图1440/1280/768/360px已人工查看。

复现入口：

```powershell
.\backend\.venv\Scripts\python.exe -m unittest backend.tests.test_study -v
# 真实SQL须配置隔离PG*并设置INTERVIEWFLOW_DB_TEST=1；禁止指向5432业务库。
.\backend\.venv\Scripts\python.exe -m unittest backend.tests.test_study_database -v
# 空的study_check_*隔离库：
.\backend\.venv\Scripts\python.exe -m backend.tests.study_concurrency_check
# 真实浏览器的隔离配置见测试模块docstring，不运行生产模型。
.\backend\.venv\Scripts\python.exe -m backend.tests.study_browser_server
cd frontend
npx playwright test --config playwright.study.config.ts
```

未做供应商真实请求、人工正确性/引用支持率评测、Redis停启故障、生产负载或本轮用户归档恢复。页面和SQL替身通过不等于真实模型质量。7B-0目前贯通导入/题库/答案/助手，尚未把真实浏览器面试→复盘→再练纳入此套件。

## 5. 用户数据库与启动

2026-10-04业务5432升级前无其他连接。归档为`.local-backups/InterviewFlow-before-0021-20261004-155254.dump`，SHA-256：

```text
c9b48d97727de9d14971ec1e5eb09fff27995ff65160f7ceb8bc248a8d0c60f2
```

同前缀.roles.sql不包含角色密码，.verified.json包含前后原列摘要和核查结果。目录读取/完整解码成功，两次upgrade成功；原86表原列行数/摘要不变，93表ENABLE/FORCE RLS，0未验证约束。Worker可领取而不可直接SELECT正文，PUBLIC无领取执行权。没有向业务库写入测试夹具或换运行密码/主密钥；0021现已部署，后续修复追加revision。

沿用原PyCharm配置重启backend.main的Uvicorn、backend.extraction_worker、backend.answer_worker、backend.retrieval_worker，前端`npm run dev:live`。聊天URL/模型/Key依旧在右上角模型设置填写；不增加环境供应商Key、第四Worker或Embedding请求。先做无费用选词/预览/草稿/历史检查，再由用户自己确认一次外发测试。

## 6. 技术依据核对

2026-10-04已取得官方正文并核对RLS/执行权限、行锁及Lifespan边界；不是只依据设计时失败的联网结果：

- PostgreSQL18：`https://www.postgresql.org/docs/18/ddl-rowsecurity.html`
- PostgreSQL18：`https://www.postgresql.org/docs/18/explicit-locking.html`
- PostgreSQL18：`https://www.postgresql.org/docs/18/sql-createfunction.html`
- FastAPI：`https://fastapi.tiangolo.com/advanced/events/`

本轮没有升级框架、新增依赖、提交或推送Git；保留7A原有改动与无关pelican-ride.html。
