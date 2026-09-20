# 迭代4A：技术参考资料与可追溯答案

## 范围与入口

真实模式 `npm run dev:live` 新增 `/references`，题目详情新增参考答案区域。Mock仍独立。
面经用于证明“问过什么”，技术资料用于支持答案；两者接口隔离。当前实现通用中文答案，不按公司/薪资预生成，不声称官方标准答案。

流程：录入获许可的参考资料 → 题目详情选模型/资料 → 无模型调用的片段预览 → 明确外发与费用同意 → 后台生成 → 展开草稿/引用 → 人工修订、采用或撤回。

本轮不包含向量召回、Embedding、选词问答、收藏/笔记/复习、LangGraph模拟面试、爬虫、PDF/OCR、语音。不调用付费模型验收。

## 资料与检索

- `.md` / `.txt` 在浏览器按UTF-8读取为JSON正文，不上传二进制、不保存文件路径；服务端再验证。最多30000 Unicode字符，整请求仍受131072字节限制，因此某些高字节内容需拆分。
- 出处链接仅记录、以文本展示，不抓取、不执行HTML、不加载外链图片。Markdown首版显示源文；答案按纯文本结构化段落显示，代码仅展示。
- 文档稳定ID、追加不可变版本；出处、授权说明、技术名称/版本在 `reference_metadata` 中随正文版本固定。演示标记创建时确定。
- `reference_blocks_v1` 按段落/标题/代码围栏识别，合并相邻短文本，每片最多1800字符，超长代码拆分；每份最多80片，拒绝病态碎片输入。
- 坐标以规范化不可变原文的Unicode码点计数，API直接返回精确片段，不用JS UTF-16切片重新解释坐标。
- `technical_bigram_v1` 是中文双字词+少量显式技术词+英文词项基线，非语义分词/向量检索。索引为既有 `search_terms`/GIN；召回使用参数化 `to_tsquery`、`ts_rank_cd`。
- 最多选10份资料，可填写技术名称/版本精确约束，空值不限制；不推断SemVer范围兼容性。
- 权限/当前版本过滤后取候选、正文哈希去重，最多8片、12000字符。相关性不是证据充分性。
- 预览摘要包含题目版本、有效参考版本、约束、片段/哈希/顺序和策略版本；创建任务在空间锁内重算，变化返回409。无证据返回422，不创建模型任务。

## 数据与权限

迁移0010—0012，当前49张app表。0010复用documents/document_versions/document_segments/retrieval_chunks；0011新增answer_generation_jobs、answer_job_sources、answer_job_evidence；0012增加精确题目版本外键和运行状态/资料种类守卫。

新技术资料片段权限要求 `extraction_job_id IS NULL` 且父文档为当前用户技术资料；不放宽既有面经抽取策略。

答案复用answer_sets/versions/sections/citations。版本绑定生成任务、题目版本、可选父版本/理由/请求键；任务证据只引用同空间资料版本的真实chunk。引用触发器拒绝任务证据之外的chunk。生成内容绝不进入技术参考检索。

答案内容RLS通过受限NOLOGIN函数所有者计算依赖可见性。Worker无业务表直接访问权限，只能调用领取/完成窄函数；API不能调用Worker入口。API任务UPDATE仅允许取消，不能自行复活任务或标记成功。

人工修订使用原任务证据，保存新版本，所有引用保守重置pending；“采用”仅表示个人学习选择，不能声称引用已核验。

## 任务与故障

- API/Worker共享现有 `MODEL_ENCRYPTION_KEY`；Worker复用 `WORKER_DB_PASSWORD`。新增独立进程 `python -m backend.answer_worker`，不替代抽取Worker。
- Redis仅 `interviewflow:{environment}:v1:answer:wake` 60秒提示；数据库队列为事实，5秒内轮询对账。没有新增全文缓存或Celery。
- 每用户最多5个活动答案任务，滚动24小时30次提交，失败/取消/删除资料仍计数。抽取额度与答案额度分开，非统一账单。
- queued → running → succeeded/insufficient_evidence/failed/cancelled/invalidated。生成成功创建pending答案，不自动采用。
- 行锁领取、3分钟租约和随机令牌；事务外调用模型，每任务最多1次尝试，无自动修复/付费重试。只持久化已知token/延迟；未知费用不编造。
- 完成事务先锁空间再锁任务，重核版本/权限/配置，原子保存答案与引用。同任务重复完成被拒绝。
- 网络超时或断连可能已经计费，标记MODEL_OUTCOME_UNKNOWN。保存结果失败不重新调用模型，租约到期转为未知失败。取消不能撤回已外发内容或保证免计费。
- 刷新页面只查状态，展开答案只读取，均不创建新任务。前端轮询在隐藏标签降频，离开/登出停止。
- “资料不足”任务只保存终态/用量与通用原因码，不将模型自由文本理由作为可绕过删除权限的任务字段。

## 失效规则

| 变化 | 行为 |
| --- | --- |
| 技术资料更新 | 新任务使用新版本；旧答案保留旧引用并标记references_updated，不能直接采用 |
| 资料删除/授权撤回 | 任一固定参考范围资料不可用时，整个答案正文不可读；审计元数据保留，不是物理擦除 |
| 题目更新 | 旧答案标记stale；旧输入的运行任务不能发布 |
| 题目归并/最后有效面经来源移除 | 旧题答案不可读，不自动迁移至目标题 |
| 配置更新/停用 | 排队/运行结果不能偷偷切换配置发布；已保存答案仍可学习 |
| 草稿冲突 | 保留用户输入并允许重新读取服务端状态 |

所有被选择且通过版本约束的参考文档都进入固定范围，删除其中即使未最终被某段引用的文档，也保守隐藏答案。前端已下载的正文不能从用户设备追回；新读取必须重新鉴权。

## API

前缀 `/api/v1`，所有写接口保留Origin、自定义请求头、Cookie鉴权、正文大小和限流。

- `GET/POST /references`；`GET/PATCH/DELETE /references/{id}`。
- `GET /references/{id}/versions`、`/versions/{number}`、`/chunks?version=N&page=N`。
- `POST /questions/{id}/answer-preview`：reference_ids，可选technology/tech_version；不调用模型。
- `POST /questions/{id}/answer-jobs`：上述范围、preview_hash、model_config_id、consent:true、UUID Idempotency-Key；返回202及id。
- `GET /questions/{id}/answer-jobs`、`GET /answer-jobs/{id}`、`POST /answer-jobs/{id}/cancel`。
- `GET /questions/{id}/answers`、`GET /answers/{id}`。
- `POST /answers/{id}/revisions`：row_version、reason、结构化result及Idempotency-Key。
- `POST /answers/{id}/adopt`、`/withdraw`：row_version。版本操作CAS以答案集合row_version为准。

资料创建/更新也要求Idempotency-Key。列表每页20；原文/答案受限返回404，已失效资源请求重放410，同键异输入/版本冲突409，资料不足422，额度429。

## 验证与效果边界

测试覆盖权限、来源种类、Unicode位置、预览变化、无证据、题目过期、删除传播、任务幂等、取消/迟到结果、引用伪造、采用/修订/撤回及旧数据升级。独立脚本在严格限定的测试端口验证并发领取。

新增 `python -m backend.evaluation.answers --export-dataset --split test` 和 `--predictions FILE --split test`。
12条自编草案（6dev/6test），全部human_verified=false；支持Recall@K/MRR@K、覆盖标签和缺失预测记录。
`--self-check --split all` 使用标注自身作输入，只检查工具，明确输出NOT_model_quality。
当前没有真实模型结果、人工认证的正确率或引用蕴含率。正式AI验收前需扩展至约30条获许可/自编样例、人工复核并另行确认模型费用。

尚未做：真实提供商端到端/费用测量、浏览器视觉与真实用户端到端、实际Redis故障演练、生产负载、备份恢复。安全检查和合成测试不能替代生产审计。

2026-09-19独立复审已修复异步刷新、草稿CAS基准、文件读取、任务追踪与输入校验问题；最新验证为107项后端、34项前端测试及两种构建通过。具体发现、复测与未验证边界见[复审记录](iteration-4a-review.md)。
