# 文字模拟面试 Agent v1：实际实现与验收

更新：2026-10-02。用户授权实现6A恢复、6B评价/有限追问、6C单次复盘。本说明描述实际代码；原始方案在 `iteration-6-interview-agent-design.md`，其中尚未实施的扩展不能当作已有功能。

## 使用流程

启动live前端与原API、三个Worker。面试由 `backend.answer_worker` 处理，无第四个Worker，无新供应商环境Key；仍使用右上角模型设置中的聊天与独立Embedding配置。

1. 模拟面试→创建练习，填写岗位、公司背景、经验、用工/招聘类型、期望知识点和薪资背景。公司背景本身不强制限定题库；在题库范围另外选择公司/岗位标签。薪资不直接决定难度。
2. 默认只选真实被问、人工核对、非演示来源。可显式纳入自动整理或演示材料。最多200道候选，规划外发窗口最多40道；问题数1–10、每题追问0–2、时间5–90分钟。
3. 选择聊天配置与最多10份技术参考。关键词不调用Embedding；混合检索使用已经建立的同空间索引。需要容错时显式允许关键词降级，不能默认略过缺失索引。
4. 无费用检查范围→保存设置。此时不调用模型。进入会话后确认目标、题干、正式回答、必要同题历史和参考片段的外发及费用；混合模式另包含题干发往Embedding服务。
5. Worker生成有限覆盖计划，用户确认后开始。训练模式展示题干/理由，完成一组主问题与追问后展示评价；模拟模式隐藏未来题干与实时评价，结束后统一复盘。模式限制同时在数据库RLS生效。
6. 输入停止约1秒保存短期草稿，草稿不发模型。Enter换行、Ctrl+Enter正式提交。只有正式回答进入评价/复盘；草稿冲突保留本地文字，需手动合并。
7. 可跳过、暂停、恢复或主动结束。处理中的页面可以离开再恢复。未知结果保留原提交键并从正式记录确认；刷新/轮询不调用模型。
8. 模型失败或结果未知会停止收费步骤。当前评价可选择保留回答、略过评价继续；主动重试须重新同意，整个会话最多两次。配置改版可在暂停/阻塞状态重新绑定聊天模型，再恢复/重试；Embedding空间更换需新建会话。
9. 结束后显示事实计数、逐题回答、维度评价、原回答引用/固定参考片段和有评价依据的建议。汇总单独排队、失败单独重试；没有评价时仅生成事实报告，不调用聊天模型。

## 实现结构

| 文件 | 责任 |
| --- | --- |
| `backend/interview_schema.py` | 有界输入、候选规划、0–4五维评价、回答引文和报告引用校验 |
| `backend/services/interview_candidates.py` | 同一条面经来源满足全部SQL筛选，冻结题目、来源/分类/资料版本与索引代次 |
| `backend/services/interviews.py` / `interview_routes.py` | 私人会话、命令/CAS/幂等、草稿、正式提交、模式DTO、记录/报告/删除 |
| `backend/interview_graph.py` / `interview_runtime.py` | LangGraph等待/恢复、有界激活、检索与模型调用、持久结果复用、独立报告 |
| `backend/scoped_checkpoint.py` | 官方BaseCheckpointSaver契约：get/list/put/pending writes，线程/租约限定的PG存储 |
| `backend/migrations/versions/0018_interview_agent.py` | 24张面试表、真实FK/状态约束、RLS与窄API/Worker函数 |
| `backend/prompts/interview_*_v1.txt` / `rubrics/interview_v1.json` | 版本化提示与评分锚点 |
| `frontend/src/views/LiveInterview*View.vue` / `LiveInterviewsView.vue` | 创建、会话、复盘和历史；题库支持当前范围/单题练习 |

API前缀 `/api/v1/interviews`。固定命令为prepare、confirm-plan、pause、resume、finish、retry、continue-without-evaluation、rebind-model、report/retry；另有scope-preview、私人列表/detail/plan/items、正式answers/skip、草稿GET/PUT/DELETE、report、events和DELETE。写命令使用Cookie身份、同源请求头、服务端限流、Idempotency-Key和row_version。客户端不能传Graph state、node、goto或任意工具。

## 恢复、权限与费用

业务问答、命令、调用尝试、检索证据和报告保存在PostgreSQL；Redis只作短期唤醒。Worker轮询能恢复丢失提示，不通过伪造用户Cookie读取私有资料。

会话先锁、run后锁；领取租约3分钟，epoch和token共同限制发布。LangGraph采用同步检查点，每激活最多一次聊天调用，随后让出任务；答案与面试在原Worker交替优先处理。模型调用发生在数据库事务之外。

模型输出先持久化到invocation，再发布评价/报告；发布或检查点失败后复用已存结果。过期未完成调用标记未知，不自动收费重试。迟到结果只能归档原尝试，不能取得新租约的发布权。领域完成但检查点/释放失败时，恢复任务仅补终态检查点与释放，不追加题目或评价。暂停/正式作答在park前到达会撤销旧租约，旧Worker不能覆盖新队列。

聊天硬上限为 `2 + 主问题数 × (1 + 追问上限) + 主动重试数`，分别覆盖规划、评价、报告。查询Embedding最多 `主问题数 × (1 + 追问上限) + 主动重试数`；每item/配置/输入结果复用，固定bundle后不再向量化。输出上限规划2000、评价1600、报告2500 Token；总输入字符上限65000，资料最多8片/12000字符。缺失用量和价格标未知，不伪造费用。

所有82张app表ENABLE/FORCE RLS。Worker只执行窄函数，无直接凭据/领域表读取或任意检查点线程权限。Graph channels仅session_id、activation、terminal；不存Key、题干、私有回答/原文。序列化禁用pickle，外部LangSmith tracing在流程中禁用。

配置和来源在领取、外发前及发布前重核。资料撤回后隐藏评价/报告；新报告不能外发已失效评价。题库题干版本更新与已删除/撤回来源按冻结依赖保守阻塞；尚未完成会话需结束或重新创建。不能追回供应商已接收的数据。

草稿7天；结束/删除清理草稿。已结束检查点和pending writes保留30天。删除会话先墓碑关闭读取，Worker清理问答/候选/计划/证据/评价/报告/检查点/模型结果及该会话专用目标版本；保留最小会话/run/调用用量与工具哈希审计。备份与外部供应商副本不在即时删除范围。清理依赖答案Worker运行。

## 与设计稿的实际差异

- Graph将各职责封装到有界advance激活函数，业务事实仍由受限SQL操作，未创建自治多Agent或通用工作流平台。
- 评分JSON使用assessments/rationale/answer_evidence/references，优势/缺口合并入理由和建议；整份非法输出判失败，不保留部分非法输出的合法维度。资料不足可以不评分，无参考的技术追问改为中性澄清。
- 时间上限按开始后的墙钟时间，在处理/换题边界检查，暂停也计入；不强行中断正在输入的用户。达到时间上限后不再追问或问下一题。
- 模型finish动作在当前回答评价发布后执行，结束原因记录model_finish；程序仍限制轮数/预算。规划深度是练习侧重点，主问题保留题库原文，尚不对原题自动改写难度。
- 候选清单在创建时冻结，prepare重核依赖；scope_hash用于确认版本，未另建短期scope_token表。
- 新建/正式提交返回当前会话DTO，items中包含answer_version_id/submission_key用于确认，而非另设accepted响应对象。列表仅分页，尚无服务端状态/模式过滤。
- 聊天换绑除暂停/阻塞外，还允许已结束且报告失败的会话，仅影响之后的汇总；用于配置改版后的复盘恢复，不允许修改已成功报告。
- 报告输入是本次事实与五维结构化评价，不拉取全部历史。未实现跨面试画像、掌握度更新、收藏/复习、选词问答、实时语音或长期建议6D。

## 验证与真实效果边界

工程测试使用自编材料、真实隔离PostgreSQL/pgvector、真实LangGraph与离线模型替身。新增覆盖流程恢复、模拟反馈屏蔽、训练追问限、草稿CAS/提交幂等、租约失效/迟到归档、发布后崩溃、配置变化/重绑、资料撤回、固定关键词/3维混合证据、终态清理及无回答无模型费用报告。浏览器使用API替身验证外发确认→计划→回答→引用报告及桌面/移动布局。

2026-10-02最终验收：187项后端测试、59项前端测试、6项live/5项Mock Chromium通过，Mock/live类型检查和生产构建、pip check、Python编译及差异检查通过。另验证独立双连接领取/草稿CAS/同键回答/park前作答恢复，以及空库和0017合成旧库前向升级/重复迁移。双连接工具在提交夹具后的清理阶段有SQLAlchemy事务已解除关联提示，业务断言通过；合成数据保留在隔离库，不用于证明生产负载。

助手已先备份完整解码核验，再将本机业务库升级到0018：82张app表全部ENABLE/FORCE RLS，无未验证约束，原58表原列内容指纹不变，运行密码及主密钥保留。备份与核查记录见 [本机配置](local-runtime-setup.md)。55444/55445测试集群已停止且保留合成目录，用户5432数据库和既有5173前端未停止。

可复现命令（数据库测试只能指向已迁移的隔离合成库）：

```powershell
.\backend\.venv\Scripts\python.exe -m unittest discover -s backend/tests -v
.\backend\.venv\Scripts\python.exe -m pip check
cd frontend
npm run test:unit -- --run
npm run build
npm run build:live
npm run test:e2e:account
npm run test:e2e -- --project chromium
```

SQL套件需 `INTERVIEWFLOW_DB_TEST=1` 与隔离PG环境。独立双连接检查为 `python -m backend.tests.interview_concurrency_check`，只允许空库、非5432端口与 `interview_check_` 前缀，使用提交的合成夹具并留在该可丢弃库供复查。不可对用户业务库运行测试。

工程验证不代表模型评分质量。未调用真实付费模型，量表尚未人工校准；引用位置/标签存在验证不能证明技术论断正确。实机先用1道自编题、0次追问、关键词和少量技术资料，由用户在页面确认费用。检查引用是否支持理由，记录错误后再扩充人工小样本。
