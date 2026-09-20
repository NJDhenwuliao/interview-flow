# 目标化题库 v1：实现与验收

日期：2026-09-19。范围：分类筛选、题目详情/纠错、最小去重、离线抽取评测。没有扩展到RAG、参考答案、模拟面试、爬虫或OCR。

## 用户操作

1. 录入面经时检查当前个人空间的相同正文。可跳转已有资料；确需副本时明确勾选再保存。副本不是新的独立面试样本。
2. 抽取审核页可选已有公司/岗位标签，仍须保留原文证据。确认入库后，个人题库支持公司、岗位、实习/正式/未知、校招/社招/未知、题型、知识点、提问来源和演示属性组合筛选。
3. 点击标准题打开详情：查看各条有效来源、原始措辞、证据、原文分类与当前分类。
4. 修正标准题的题干、题型、知识点，填写理由；生成新版本。不会修改原始提问、抽取模型原始结果或证据。
5. 对某条来源修正规范公司/岗位/用工/招聘类型，可建立私人标签。分类以追加版本保存，其他来源不变。
6. 同题候选仅在个人空间内按去首尾空格后的相同题干查找，最多显示20个。对照来源后确认人工归并，保留当前标准题的题干/题型/知识点；候选题退出列表，来源独立保留。不自动语义合并，不等同于面试场次去重。
7. 发现整批审核发布错误，可在任务详情填写理由撤回发布。该任务贡献的来源退出题库；归并题若仍有其他有效来源则保留。原文不删除，可重新抽取。

## 数据/权限变化

- `0008_question_library` 新增3表：`library_terms`（私人公司/岗位词表）、`occurrence_classifications`（逐条提问的追加分类版本）、`question_changes`（修改/归并及幂等审计），迁移后46张app表。
- 标准题版本追加 `topic_labels text[]` 和GIN索引；问题来源的公司/岗位通过同空间、指定kind的复合FK引用私人词表。
- 原始提问、片段、岗位原文版本继续绑定抽取任务，不改变不可变证据。标准题和版本改用“至少一个有效来源”的可见性，避免删除第一份来源就误删归并结果。
- `library_question_visible(uuid)` 是受限SECURITY DEFINER布尔函数：根据当前有效session、空间、所有者、接受的关联、原始提问、已发布任务及当前可用原文判断。不可登录executor只增加所需SELECT，不向API授予其角色成员关系。
- 新词表/分类/审计全表FORCE RLS。分类与审计无运行角色UPDATE/DELETE权限；新增分类/版本必须附理由和CAS版本。修改接口使用UUID请求键，同键不同内容409。
- 筛选条件中的公司/岗位/用工/招聘/提问来源/演示属性必须由**同一条有效来源**满足。列表与总数同一SQL快照；标准题只出现一次，完整来源在详情分页读取。
- `0009_text_segment_guard` 修复旧触发器在连续批量入库进入通用查询计划后，纯文本也检查图片关联表权限的问题。使用PL/pgSQL分支隔离图片查询，不扩大API表权限，不修改0001—0007。
- 旧数据回填采用已审核公司/岗位原文标签，只去首尾空格，不推断公司别名；招聘类型只有明确“校招”“社招”才映射，其他未知。历史文本/内容哈希保持不变。

## 接口

| 接口 | 用途 |
| --- | --- |
| `GET /api/v1/questions` | page/search/company_id/role_id/employment/recruitment/kind/topic/origin/demo；返回标准题列表、total及来源条数 |
| `GET /questions/{id}` | 当前标准题版本及首批有效来源 |
| `GET /questions/{id}/sources?page=N` | 每页50条来源 |
| `GET /questions/{id}/history?page=N` | 每页20条追加修改记录 |
| `GET /questions/{id}/duplicates` | 相同题干候选 |
| `PATCH /questions/{id}` | 题干/题型/知识点修正；row_version、reason、Idempotency-Key |
| `POST /questions/{id}/classifications` | 指定occurrence_id、分类版本、题目row_version及理由，追加来源分类 |
| `POST /questions/{id}/merge` | 当前题和候选题两个row_version、source_question_id、reason、Idempotency-Key |
| `GET/POST /library-terms` | 个人空间词表读取/添加，kind为company或role |
| `POST /sources/check-duplicate` | 使用SourceCreate输入，私有正文hash+原文精确匹配，最多20条提示 |
| `POST /extractions/{id}/withdraw` | row_version、reason；撤回已发布任务 |

除首行外接口也都带 `/api/v1` 前缀。原 `GET /questions` DTO从“一题一来源”升级为标准题列表；前端已同步，外部消费者需适配，不再依赖列表中的单个source_title/evidence。

来源创建新增 `allow_duplicate:false`；默认同空间现有相同正文409，明确true可保留副本。新字段默认false时仍按旧输入算法计算请求哈希，兼容0007的历史幂等键。预检查不替代事务内重复检查；重试已有请求键时前端不因预检查阻断重放。

## 评测资产

`backend/evaluation/corpus.py` 包含24条自编合成样例（12 dev / 12 test），按主题族隔离，不下载第三方内容。覆盖多经历/多轮、未知字段、推荐/转述、重复提问、薪资语义、非面经、Unicode、提示注入和脚本文本。

所有标注标记 `human_verified:false`，**没有冒充人工认证真值**。需要用户复核，并补充获许可的真实材料，才能用于对外报告效果。当前只交付评测工具与合成回归基线，没有运行收费模型，也没有真实准确率结论。

```powershell
backend/.venv/Scripts/python -m backend.evaluation.extraction --validate-dataset --split all
backend/.venv/Scripts/python -m backend.evaluation.extraction --export-dataset --split test
backend/.venv/Scripts/python -m backend.evaluation.extraction --self-check --split all
backend/.venv/Scripts/python -m backend.evaluation.extraction --predictions <本地预测JSON文件> --split test
```

所有命令仅本地读取/计算并输出JSON到终端，不自动调用模型。`--self-check` 用标注作为预测，只检查评测代码，输出明确标识 **NOT_model_quality**。预测文件格式见模块顶部说明，10MB上限；样本ID重复或越界拒绝。运行元信息应填写模型、提示词版本，不能放API Key或真实隐私。

指标：结构失败/缺失率、面经二分类、严格题干文本precision/recall/F1、按经历/轮次位置比较的非空字段正确率、未知字段误填数量、连续证据通过率，以及调用方提供的Token/延迟。重复题使用多重集，不会因集合去重掩盖漏提。无用量/价格时返回null，不伪造账单。字段重排、同义改写会影响严格分数；证据子串存在不证明语义支持。提问来源/题型与证据蕴含还需人工评估。

## 验证与限制

- 80项后端测试（34离线+46真实SQL）、26项前端测试、Mock/live构建与类型检查、Python编译、依赖一致性检查通过。
- 隔离集群验证0008/0009升级、真实RLS、修改历史/CAS/幂等、跨用户拒绝、不同来源条件不能交叉命中、归并后首个来源删除仍保留题目、全部来源失效隐藏、拒绝不同题干归并、撤回及重新抽取、字面通配符搜索和24题分页。
- 单独临时集群验证：0007中保存正常/改版/删除三组已发布合成数据，再升级head、重复upgrade；分类回填正确，失效来源仍不可见，原文哈希未变化。旧版夹具使用force_custom_plan绕开已确认的旧触发器缺陷；新版批量回归强制force_generic_plan验证0009修复。
- 前端测试覆盖URL恢复、未提交筛选不影响分页、冲突保留草稿与服务器新版本分离，以及请求版本/幂等键。
- 会话失效立即卸载私有页面，题目草稿确认不阻止跳转登录；新增回归通过。
- 未做用户5432数据库升级、真实模型效果评测、浏览器端到端/视觉验收、独立多连接竞争/负载、生产备份恢复或Redis实际停启。
- 不支持自动语义归并、别名自动推断、归并一键撤销、批量分类修正、薪资/经验/日期数值筛选。候选详情大于50条来源时前端禁止快捷归并；后端单次最多1000条。
- 不提供问频/录取概率：来源条数不等于独立面试场次。副本明确保留时仍是独立存储记录，不纳入未经实现的统计。
- 分类词表是用户空间内独立维护的标签；删来源不物理删除标签、标准题历史或审计。标准题最后一个有效来源失效时，API/RLS隐藏题目和相关修改历史。仍是逻辑可见性治理，不是备份/存储擦除。
- 无新第三方依赖、角色或密码变量；0007尚未升级的用户仍须完成上一轮模型/Worker配置。升级步骤见backend/README.md第9节。
