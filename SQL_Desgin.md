# InterviewFlow 数据库设计

> 版本：v1.0 设计草案；日期：2026-09-07。
> 状态：详细目标设计；当前代码与本机InterviewFlow均为0025、93张app业务表，7A学习中心、7B-1选词助手及0024—0025增量已实施。未落地模块仍是规划，历史增量见第24节及 `backend/DATABASE.md`。
> 范围：PostgreSQL 关系模型、pgvector 检索存储、权限隔离、历史版本、可靠执行、统计口径及需求演进。
> 文件名按用户指定保留为 `SQL_Desgin.md`。本文是数据库详细设计的权威入口，产品边界仍以根目录 `codex.md` 为准。

## 1. 结论与设计边界

### 1.1 核心方案

采用 PostgreSQL 作为业务事实的主存储，pgvector 作为可重建的检索索引；文件内容放对象存储，Redis/任务队列不作为唯一事实来源。

核心关系分为四条链：

1. 数据证据：来源文档 -> 文档版本 -> 内容片段 -> 真实面试轮次 -> 原始提问 -> 标准题。
2. 知识学习：标准题版本 -> 答案版本 -> 引用依据 -> 用户收藏、笔记与复习事件。
3. 模拟面试：目标版本 -> 会话 -> 主问题/追问 -> 回答版本 -> 评分证据 -> 报告与知识点状态。
4. AI 执行：工作流运行 -> 检索运行/模型调用/工具调用 -> 幂等写入、事件与费用记录。

不将帖子直接当作面试，不将参考答案内嵌为题目唯一字段，不将会话保存成一个不断增长的 JSON，不把向量索引作为业务记录的主键或唯一副本。

### 1.2 扩展性的现实边界

数据库不可能在任何未来需求下都无需迁移。“可扩展”在这里指：新增常见业务时主要新增模块、关系或版本，既有数据含义不变；需要改变核心含义时有可控迁移和回退方案。

- 稳定对象使用 UUID，显示名称、公司别名、岗位标签可以改变。
- 可增长的业务分类使用字典或关系表；可审计内容使用版本记录。
- JSONB 仅保存有 Schema 的配置、快照和低频扩展，不替代主干关系与可查询业务字段。
- 个人使用先行，预留空间成员关系，但不立即建设完整企业组织、计费或通用权限平台。
- 首版不采用全量事件溯源，不把所有业务抽象为 `entity(type, payload)` 或 EAV 万能字段表。
- 表按模块分阶段落地。本文完整设计中的后续表，不要求首次迁移全部创建。

### 1.3 已核实的项目状态

2026-09-07 已阅读 `codex.md`、前端领域类型/接口/统计实现与 FastAPI 示例；交付前复核当前目录为 `frontend/` 与 `backend/`，对应 `frontend/src/types/domain.ts`、`frontend/src/services/api.ts`、`frontend/src/services/explore.ts` 和 `backend/main.py`。旧交接中的 `InterviewFlow_vue/`、`FastApi/` 为历史路径。

- 已有 Vue 前端与本机 Mock 服务。`SourceDocument` 混合来源、面试目标、日期与题目数组；`Question` 混合题干与答案；`InterviewTurn` 仅包含一问一答。
- 这些是前端 DTO，不是关系数据库模型。后续 API 可以通过查询聚合维持兼容，但不能原样变成几张大表。
- 当前 `/bootstrap` 等 HTTP 路径是接口草案，不是数据库边界；生产环境不应向浏览器一次性返回全部私有资料与完整题库。
- 后端仍为 FastAPI 示例。本次不处理已有前端构建问题，也不将前端 Mock 状态当作后端已实现。

## 2. 统一约定

### 2.1 基础环境

建议使用受维护的 PostgreSQL 版本，以 PostgreSQL 16+ 的常见能力作为设计基线；实施时固定实际数据库和 pgvector 版本，并验证部署平台支持的扩展。

- 必需扩展：`vector`。中文全文检索分词方案需另行验证；不假设 PostgreSQL 默认配置已具备中文 BM25。
- `pg_trgm` 可用于短名称、别名和模糊匹配；是否安装由具体查询验证决定。
- 初期业务表置于 `app` Schema。LangGraph 检查点放独立 `agent_runtime` Schema，使用框架支持的表结构，不手工复制其内部实现。
- 一套数据库、一套可复现迁移，不按每个用户创建数据库或 Schema。

### 2.2 字段记法

本文为逻辑/物理设计说明，不提供可直接执行的全量建库脚本。

- `name:type` 表示非空字段，`name:type?` 表示允许 NULL；未列出的默认值不应自行推测。
- `FK(table)` 表示明确外键；所有关系表都需要真实 FK，而不是只有命名相似的 ID。
- `U(...)` 表示唯一约束/唯一索引；`I(...)` 表示建议索引；部分条件会明确标出。
- `B` 公共字段：`id:uuid` 主键、`created_at:timestamptz`，创建时间默认数据库当前时间。
- `W` 公共字段：`B` 加 `workspace_id:uuid FK(workspaces)`。空间内表提供 `U(workspace_id,id)`，供复合外键引用。
- `M` 附加字段：`updated_at:timestamptz`、`row_version:bigint`，初始 1，业务修改时递增。
- `D` 附加字段：`deleted_at:timestamptz?`、`deletion_request_id:uuid?`；仅在明确标为可逻辑删除的主对象上使用。
- `V` 内容版本约定：`W` 加所属对象 FK、`version_no:int`、`created_by:uuid? FK(app_users)`、`schema_version:int`、`content_hash:text`；版本号正整数，正文发布后不可原地改写。
- 无 `M` 的表默认追加写入；但删除、脱敏、合规清除和有限运行状态字段是明确例外。

默认 ID 可由应用生成 UUIDv4；以后可选择可用的 UUIDv7 生成器，但不假设数据库原生支持某个版本。`Q-101`、`DOC-001` 等是显示码/旧系统标识，不是唯一身份依据。

### 2.3 类型与语义

- 时刻使用 `timestamptz`，统一按 UTC 交换。面试日期这种日历信息使用 `date`，不擅自补成午夜发生时间。
- 月份或模糊日期使用上下界与精度，例如 `2026-08` 表达为起止日期和 `month` 精度，不伪装为 8 月 1 日的精确面试。
- 经验使用整数月数；金额使用 `numeric`，不能使用 float。Token/计数使用 `bigint`，非负；无数据不能当作零。
- 字符串长度通过领域校验限制；长文本使用 `text`。不为所有字符串统一设置 `varchar(255)`。
- 分类代码用稳定英文 code，中文显示名称可以调整。固定工作流状态先用 `text + CHECK`，增长型业务分类用字典 FK；不广泛使用难以回退的数据库 ENUM。
- JSONB 默认采用对象；包含 `schema_version` 或所在行的版本号，在入口校验、必要时增加数据库 CHECK。禁止把密钥或无限原始请求放进扩展字段。
- 不保存年龄、性别等与学习目的无关的个人字段，不设计“真实通过率”或未经验证的能力概率字段。

### 2.4 外键、版本与删除的共同规则

1. 同一空间的从属关系使用 `(workspace_id,parent_id)` 复合 FK，避免只校验对象存在而允许跨空间串联。
2. 跨空间读取公共资料是单独的授权引用：保留 `source_workspace_id` 与目标 ID，不能错误地强制其等于私有对象的 `workspace_id`。
3. FK 证明引用存在，不证明当前调用者有读取权；RLS 和服务端授权仍必须执行。
4. 引用具体版本时保留对象 ID 与版本 ID，使用 `U(workspace_id,parent_id,id)` 加复合 FK，防止把另一道题的版本挂到当前题目。
5. 对象的 `current_version_id` 只能指向自己的版本。创建对象、版本及当前指针在同一事务完成；循环 FK 使用延迟约束或明确的事务写入顺序。
6. 主业务对象默认 `ON DELETE RESTRICT`。只有确定属于父对象生命周期的纯关系行可显式 CASCADE；用户删除不能直接无条件级联到整个共享知识库。
7. 逻辑删除不会自动隐藏子行。读取、检索、统计和导出均需检查父对象可见性；物理清理由删除工作流控制。
8. CHECK 不能跨行查询其他表，跨表规则使用复合 FK、受控事务或约束触发器；全文禁止把应用约定误写为数据库已经保证。

## 3. 空间、公开资料与权限模型

### 3.1 默认空间模型

每位用户有一个个人空间，容纳上传、私人题目、答案、问答、面试与学习记录。系统另有受控的公共目录空间，发布经许可、经审核的资料。

- `workspaces.kind`：`personal`、`team`、`catalog`。第一版启用 personal/catalog，team 只保留数据兼容，不代表已经开放团队功能。
- 个人空间不通过修改一个 `public=true` 直接变成公共库。
- 私有材料公开时走明确的审核发布流程，创建目录空间内的新对象/版本及发布记录；不把私人笔记、模型配置和面试会话顺带公开。
- 公共题可以被个人收藏，也可以生成私人定制答案。个人记录的空间仍是个人空间，引用的题目可以来自目录空间。
- 相同文本在不同私有空间可以有不同 ID。跨用户全局去重结果不对普通用户暴露，避免泄露另一用户持有什么资料。

### 3.2 授权引用分类

| 关系 | 是否跨空间 | 规则 |
| --- | --- | --- |
| 文档 -> 文档版本 -> 原文片段 | 否 | 必须同一空间 |
| 真实面试 -> 轮次 -> 原始提问 | 否 | 必须同一空间 |
| 私有原始提问 -> 公共标准题 | 可 | 被引用题目必须在目录中可读且已发布 |
| 用户学习记录 -> 标准题 | 可 | 记录仅属于该用户，题目须可读 |
| 私有答案/问答 -> 公共技术片段 | 可 | 输出保留私有属性；引用不能扩大输入权限 |
| 公共答案 -> 私有来源 | 不可 | 必须先获得许可并发布可公开证据，不可仅隐藏引用 |
| 模拟会话 -> 回答/评分/报告 | 否 | 从属数据继承会话空间和所有者 |
| 模型配置 -> 密钥 | 否 | 同一拥有者和空间，不通过题目共享密钥 |

### 3.3 RLS 与连接池约束

- API 使用非表所有者、无 `BYPASSRLS` 的数据库角色；关键表开启并强制 RLS。迁移管理员与业务运行角色分离。
- 认证后在每个数据库事务内通过事务局部上下文设置用户和工作空间，提交后自动清除；不在池化连接中遗留会话级租户变量。
- 普通空间内容依成员资格与角色授权；学习、笔记、会话和凭据另外检查 `owner_user_id`，团队成员不能默认读取彼此私人面试。
- RLS 同时覆盖 SELECT、INSERT、UPDATE、DELETE，更新必须有相应 `WITH CHECK`；不能只配置读取策略。
- 目录空间可读范围仍受发布状态、许可和删除状态约束；普通用户不能给自己写入目录管理员成员资格。
- Worker 显式携带受控的用户/空间上下文和任务权限。管理任务的特权独立授权，不因来自队列就放开全库。
- 空间成员表的策略避免自引用递归；确需受控函数时固定 `search_path`、限定参数与权限，并进行安全测试。
- 不允许用户提交任意 SQL。事务上下文变量不是抵抗任意 SQL 注入的替代品。

## 4. 核心关系图

下图只表达关键关系，完整字段、分阶段范围与约束见后文。

```mermaid
erDiagram
    app_users ||--o{ workspace_memberships : joins
    workspaces ||--o{ workspace_memberships : contains
    workspaces ||--o{ documents : owns
    documents ||--|{ document_versions : versions
    document_versions ||--o{ document_segments : locates
    target_profiles ||--|{ target_profile_versions : versions
    target_profile_versions ||--o{ real_interview_cases : describes
    real_interview_cases ||--o{ real_interview_rounds : contains
    real_interview_rounds ||--o{ round_source_links : evidenced_by
    document_versions ||--o{ round_source_links : supports
    real_interview_rounds ||--o{ question_occurrences : contains
    document_segments ||--o{ question_occurrences : supports
    question_occurrences ||--o{ occurrence_question_links : maps
    questions ||--|{ question_versions : versions
    questions ||--o{ occurrence_question_links : canonicalizes
    questions ||--o{ answer_sets : answered_by
    answer_sets ||--|{ answer_versions : versions
    answer_versions ||--o{ answer_citations : cites
    retrieval_chunks ||--o{ answer_citations : supports
    retrieval_chunks ||--o{ chunk_embeddings : embedded_as
    embedding_spaces ||--o{ chunk_embeddings : defines_space
    questions ||--o{ user_question_states : studied
    interview_sessions ||--o{ interview_items : asks
    interview_items ||--o{ interview_answers : answered
    interview_answers ||--|{ interview_answer_versions : versions
    interview_sessions ||--o{ evaluation_runs : assessed
    evaluation_runs ||--o{ dimension_assessments : scores
    dimension_assessments ||--o{ assessment_evidence : justified_by
    knowledge_evidence ||--o{ knowledge_state_evidence : contributes
    user_knowledge_states ||--o{ knowledge_state_evidence : explained_by
```

## 5. 账户、空间与分类目录

### 5.1 `app_users`：用户主体

基类 `B + M`。字段：`display_name:text`、`status:text`、`locale:text` 默认 `zh-CN`、`timezone:text` 默认 `Asia/Shanghai`、`erased_at:timestamptz?`。

- status：active、disabled、erasing、erased。删除后可保留去标识的最小主体墓碑，防止审计 FK 悬空。
- 不把密码、API Key、简历和长期画像直接放用户表。
- 索引：主键；后台按 `(status,created_at,id)` 分页。昵称不唯一。

### 5.2 `auth_identities`：登录身份

基类 `B + M`。字段：`user_id:uuid FK(app_users)`、`provider:text`、`subject:text`、`email_normalized:text?`、`email_verified_at:timestamptz?`、`password_hash:text?`。

- `U(provider,subject)`。邮箱归一化规则由认证方案确定；不能默认相同未验证邮箱就是同一用户。
- 本地登录才保存专用密码哈希，不能可逆加密密码；OAuth 身份不要求有密码。
- 刷新令牌/会话是否落库由认证方案决定。若实现，另建保存令牌哈希与撤销状态的认证会话表，不存明文令牌；该表不属于本次已定核心清单。

### 5.3 `workspaces`：数据隔离边界

基类 `B + M`。字段：`name:text`、`kind:text`、`owner_user_id:uuid? FK(app_users)`、`status:text`、`content_revision:bigint` 默认 0、`access_revision:bigint` 默认 0。

- personal 必须有 owner；catalog 由系统管理。owner 和 membership 的一致性通过创建/转移事务校验。
- 活跃个人空间对 owner 设置部分唯一约束，防止重复创建；保留已注销空间不阻止明确创建新空间。
- 两个 revision 是应用维护的失效水位，不自动等于数据库事务编号：内容变化更新 content_revision，权限/删除变化更新 access_revision。
- 高频更新后如出现热点，可改成域级水位；首版不为每次只读查询递增。

### 5.4 `workspace_memberships`：成员关系

字段：`workspace_id:uuid FK(workspaces)`、`user_id:uuid FK(app_users)`、`role:text`、`status:text`、`joined_at:timestamptz`、`updated_at:timestamptz`。

- 主键 `(workspace_id,user_id)`；`I(user_id,status,workspace_id)`。
- 初始角色 owner、editor、viewer，目录 curator 需单独授权。角色可扩展但操作权限仍由受版本控制的策略映射决定。
- 禁止删除最后一位有效 owner；成员移除触发 access_revision 更新与缓存失效。

### 5.5 `companies` 与 `company_aliases`：公司目录

`companies` 基类 `B + M`。字段：`canonical_name:text`、`country_code:text?`、`website_domain:text?`、`status:text`、`merged_into_id:uuid? FK(companies)`。

`company_aliases` 基类 `B`。字段：`company_id:uuid FK(companies)`、`alias:text`、`normalized_alias:text`、`locale:text`、`provenance:text?`。

- 公司标准名称不做全局唯一断言，存在同名公司；别名允许歧义。`U(company_id,normalized_alias,locale)`，`I(normalized_alias)`。
- 目录由受信流程维护。私有来源中未识别的公司先保留在目标版本的 `company_raw`，不能自动写成公开目录条目。
- 公司合并需防自环/循环，保留别名与原始表述，不级联重写历史快照。

### 5.6 `classification_terms`：增长型分类

基类 `B + M`。字段：`kind:text`、`code:text`、`name:text`、`description:text?`、`parent_id:uuid? FK(classification_terms)`、`active:boolean` 默认 true、`sort_order:int` 默认 0。

- kind 初始包括 role、topic、skill、recruitment_type、round_type、seniority。`U(kind,code)`、`U(kind,id)`。
- parent 使用 `(kind,parent_id)` 复合 FK 保证同类；跨行防循环由受控维护事务/约束触发器保证。
- 初版采用单父级树；以后确需知识图谱时增加带关系类型的边表，不把树字段强行扩展成 JSON 数组。
- 停用而不删除已被引用的词条。用户自定义标签后续增加空间级扩展词表，不允许普通用户污染公共分类。
- 岗位经验区间、薪资值不是标签，不能塞入此表代替可计算字段。

## 6. 目标岗位与薪资模型

### 6.1 `target_profiles`：稳定的目标对象

基类 `W + M + D`。字段：`owner_user_id:uuid? FK(app_users)`、`profile_kind:text`、`name:text?`、`current_version_id:uuid? FK(target_profile_versions)`。

- profile_kind：reported_job（面经所述岗位）、user_goal（用户学习目标）、session_target（单次模拟目标）。所有者规则随种类校验。
- 模拟目标从用户目标复制一个版本，不引用一个可随时被修改的当前表单。
- `I(workspace_id,owner_user_id,profile_kind,updated_at,id)`；对 current 指针实施所属对象复合 FK。

### 6.2 `target_profile_versions`：岗位条件快照

基类 `V`，所属 `profile_id FK(target_profiles)`。

| 字段 | 类型 | 含义/约束 |
| --- | --- | --- |
| company_id / company_raw | uuid? FK(companies) / text? | 规范公司与原文；NULL 规范 ID 不抹去原名 |
| role_id / role_raw | uuid? FK(classification_terms) / text? | role 类型词条与岗位原称 |
| seniority_id / recruitment_type_id | uuid? / uuid?，FK(classification_terms) | 按对应 kind 校验 |
| employment_kind | text | internship、regular、unknown；不把未知当非实习 |
| experience_rule | text | range、unrestricted、unknown |
| experience_min_months / experience_max_months | int? / int? | 非负、上下界有序；range 至少一个边界 |
| city_name / country_code | text? / text? | 工作地点上下文，不依赖公司总部推断 |
| description | text? | 岗位职责与要求的原始说明 |
| origin_kind | text | user_input、extraction_review、copied_goal |
| extensions | jsonb，默认空对象 | 版本化低频扩展，不存任意权限字段 |

- `U(workspace_id,profile_id,version_no)`、`U(workspace_id,profile_id,id)`。
- unrestricted/unknown 的经验上下界必须同时为空；二者意义不同。任意上界为 NULL 表示未给出上界，不使用 999 代替无限。
- 知识点目标使用 `target_profile_topics(workspace_id,profile_version_id,topic_id,priority)` 关系表，主键为前两 FK 加 topic_id，priority 为正整数；topic 必须属于 topic 分类。

### 6.3 `compensation_items`：不同语义的薪资记录

基类 `W`。字段：`profile_version_id:uuid FK(target_profile_versions)`、`kind:text`、`amount_min:numeric(18,2)?`、`amount_max:numeric(18,2)?`、`currency:char(3)?`、`period:text?`、`months_per_year:numeric(4,1)?`、`tax_basis:text`、`component:text`、`raw_text:text`、`source_segment_id:uuid? FK(document_segments)`。

- kind：job_posted、candidate_expected、offer_received；component：base、bonus、equity、total、unknown；period：hour、day、month、year、one_time。
- 金额非负、范围有序。有结构化金额时必须有币种与周期；只有模糊原文时可以没有可计算金额。
- `months_per_year` 仅对适用的月薪年发放说明有值，不默认补 12 或 13；税前税后未知时明确 unknown。
- source_segment 只允许与该目标同空间的证据；跨空间复制先转为经授权的已发布证据。
- 不强制同一岗位只有一条薪资，允许基础工资与年包并存，但不自动相加，不跨币种/周期混算。
- 薪资修订随新的 profile_version 保存；已发布版本下的金额行不可原地改变。`I(workspace_id,profile_version_id,kind)`。

## 7. 来源文档、证据与导入

### 7.1 `documents`：来源材料主体

基类 `W + M + D`。字段：`owner_user_id:uuid?`、`document_kind:text`、`source_type:text`、`source_platform:text?`、`external_id:text?`、`canonical_url:text?`、`title:text`、`publication_state:text`、`license_state:text`、`license_note:text?`、`current_version_id:uuid? FK(document_versions)`。

- document_kind：interview_experience、technical_reference、other。这样面经和技术资料共用解析链路，但不混淆可信度。
- source_type：manual、upload、authorized_api、permitted_web。平台名可扩展，不等于平台已经授权。
- `U(workspace_id,source_platform,external_id)` 仅在两字段都非空且记录有效时建立。没有稳定外部 ID 的文档不靠 URL 字符串做绝对身份判断。
- 许可状态：unknown、user_confirmed、licensed、restricted、revoked。公开可读与导入审核是不同状态，不能共享一个 status 字段。
- `I(workspace_id,document_kind,created_at DESC,id DESC)`；对有效记录可使用部分索引。

### 7.2 `document_versions`：不可变内容版本

基类 `V`，所属 `document_id FK(documents)`。字段：`title_snapshot:text`、`raw_text:text?`、`published_at:timestamptz?`、`fetched_at:timestamptz?`、`language:text?`、`content_status:text`、`redacted_at:timestamptz?`。

- `U(workspace_id,document_id,version_no)`、`U(workspace_id,document_id,id)`、`I(workspace_id,content_hash)`。
- 相同哈希只用于发现候选，不全局唯一：不同合法来源可能恰有相同正文，仍需保存各自来源关系。
- 原始图片/文件通过 assets 与链接表引用；raw_text 可以为空，但已解析版本必须能定位到有效文本或合法文件内容。
- 更正不覆盖旧版本；删除/许可撤回可以清除正文并保留不含原文的墓碑，历史引用显示“已撤回”。

### 7.3 `assets` 与 `document_asset_links`：文件与排序

`assets` 基类 `W + M + D`。字段：`owner_user_id:uuid?`、`storage_backend:text`、`object_key:text`、`mime_type:text`、`byte_size:bigint`、`sha256:text`、`width:int?`、`height:int?`、`duration_ms:bigint?`、`scan_state:text`。

`document_asset_links` 字段：`workspace_id:uuid`、`document_version_id:uuid`、`asset_id:uuid`、`ordinal:int`、`role:text`。同空间双 FK，主键 `(workspace_id,document_version_id,asset_id,role)`，`U(workspace_id,document_version_id,ordinal)`。

- 文件大小/尺寸/时长非负，图片尺寸需要成对提供。视频扩展复用 duration_ms，不把视频二进制存数据库。
- object_key 是受控存储定位，不是客户端可以指定读取的本机路径或永久公开 URL。下载 URL 临时授权生成。
- 上传 -> 扫描 -> 就绪与文档审核分开。删除先收回访问权，再处理实际对象和共享引用。
- 空间内按 sha256 查找可复用文件，但不向其他空间泄露文件是否已存在。文件去重不等于面试去重。

### 7.4 `document_segments`：可定位的原文/OCR/字幕证据

基类 `W`。字段：`document_version_id:uuid`、`asset_id:uuid?`、`processing_job_id:uuid? FK(background_jobs)`、`parser_version:text`、`parse_revision:int`、`segment_no:int`、`text_content:text`、`char_start:int?`、`char_end:int?`、`page_no:int?`、`time_start_ms:bigint?`、`time_end_ms:bigint?`、`bbox:jsonb?`、`confidence:numeric(5,4)?`。

- `U(workspace_id,document_version_id,parse_revision,segment_no)`；parse_revision 是该文档版本内的正整数解析批次，不是解析器版本。同一逻辑解析任务的重试复用批次，用户明确重新解析则分配新批次，即使 parser_version 未变。
- 批次在锁定所属文档版本的短事务中分配并写入任务输入；未启用任务模块的人工片段写入也遵循此分配规则。parser_version 标识算法及配置，同一批次的解析配置必须一致。
- 字符区间采用 Unicode code point、左闭右开；浏览器 UTF-16 下标需转换，不能直接与 Python 字符串下标混用。
- 纯原文的字符区间相对于 document_versions.raw_text；OCR/字幕没有对应原文时该区间为空，依 asset/page/bbox/time 定位。非空 asset 必须已关联到该文档版本，由关系校验保证，不能仅校验文件存在。
- bbox 明确保存归一化坐标、页码和坐标系版本；非空时通过 Schema/范围校验。文本、图片和视频时间轴可以组合，不强行互斥。
- 时间/字符起止成对、有序并非负；page_no 从 1 开始。confidence 只代表解析信号，不宣称校准后的正确概率。
- 新解析批次产生新片段序列，不覆盖旧片段。审核与索引代次显式选择采用的片段 ID，不混入未完成批次；旧引用仍锚定旧片段。原始定位片段不等同于面向 Embedding 的切块。

### 7.5 `import_requests`：用户导入意图

基类 `W + M`。字段：`requested_by:uuid`、`client_request_id:text`、`payload_hash:text`、`document_id:uuid?`、`status:text`、`authorization_ack_at:timestamptz?`、`input_schema_version:int`、`error_code:text?`、`completed_at:timestamptz?`。

- `U(workspace_id,requested_by,client_request_id)`。相同幂等键、不同输入哈希返回冲突，不静默复用旧结果。
- 用户请求与后台执行尝试分开。一次请求可包含多项材料时，后续增加子项表；首版一请求一来源，不把批量文件隐含塞入一行。
- 导入状态不代替 publication_state；抽取完成不等于已经人工通过或公开发布。

### 7.6 `extraction_runs`：结构化抽取候选

基类 `W`。字段：`document_version_id:uuid`、`job_id:uuid FK(background_jobs)`、`ai_run_id:uuid? FK(ai_runs)`、`schema_version:int`、`status:text`、`candidate_payload:jsonb?`、`validation_errors:jsonb?`、`started_at:timestamptz?`、`finished_at:timestamptz?`。

- candidate_payload 是强 Schema 的暂存区，包含来源片段 ID 和未知状态；审核后的公司、问题、经验等必须进入相应关系表。任务输入固定 document_version_id、parse_revision 和实际片段 ID 集合，禁止重试时改读“最新片段”；校验候选证据来自该输入集合。
- `I(workspace_id,document_version_id,created_at DESC,id DESC)`。同一任务的执行重试由 job_attempts 记录，不重复创建“新的抽取结论”。
- 候选输出不得自动覆盖人工修订，审批时必须携带所审核的 run_id 和父对象 row_version。

### 7.7 `review_decisions`：人工审核轨迹

基类 `W`。字段：`reviewer_id:uuid`、`extraction_run_id:uuid?`、`document_version_id:uuid?`、`case_id:uuid?`、`round_id:uuid?`、`occurrence_id:uuid?`、`decision:text`、`reason:text?`、`before_snapshot:jsonb?`、`after_snapshot:jsonb?`、`expected_row_version:bigint?`。

- 五个受审核目标恰有一个非空，分别为真实 FK；如果目标属于其他空间则拒绝写入。
- decision：approve、reject、request_changes、correct、merge、split。状态转移和领域写入必须同事务完成。
- 快照只记录必要差异并脱敏，有明确保留期。不能在审计快照中无限保留已经要求删除的原始私有正文。
- `I(workspace_id,reviewer_id,created_at DESC,id DESC)`，目标外键分别建立索引。

## 8. 真实面试、原始提问与标准题

### 8.1 `real_interview_cases` 与 `real_interview_case_versions`

`real_interview_cases` 基类 `W + M + D`。字段：`status:text`、`current_version_id:uuid?`、`is_demo:boolean` 默认 false。

`real_interview_case_versions` 基类 `V`，所属 `case_id`。字段：`target_profile_version_id:uuid`、`candidate_experience_months:int?`、`candidate_background:text?`、`outcome:text`、`summary:text?`。

- case 表示一次应聘流程，可能包括初面、复试和 HR 面；不是帖子，也不是一场模拟面试。
- target_profile_version 同空间 FK，对 reported_job 类型实施业务校验。candidate_experience_months 非负，不能从岗位要求反推。
- outcome：unknown、ongoing、passed、rejected、withdrawn；结果来自材料，不是系统预测。背景文本只保留与准备有关的最小信息。
- 版本唯一规则同 V。系统不建立按真实候选人姓名聚合的个人档案，不要求识别分享者真实身份。
- 同一应聘流程的材料归并需要证据，不仅凭公司/岗位相同就合并。

### 8.2 `real_interview_rounds` 与 `real_interview_round_versions`

`real_interview_rounds` 基类 `W + M + D`。字段：`case_id:uuid`、`current_version_id:uuid?`、`status:text`、`merged_into_id:uuid?`、`round_resolution_state:text`。

`real_interview_round_versions` 基类 `V`，所属 `round_id`。字段：`round_type_id:uuid?`、`round_label_raw:text?`、`sequence_no:int?`、`occurred_from:date?`、`occurred_to:date?`、`date_precision:text`、`channel:text`、`duration_minutes:int?`、`notes:text?`。

- 轮次表示一次实际面试。round_resolution_state：identified、unspecified。只知道“整个流程问过这些题”的内容可以放在 unspecified 记录，但不能把它冒充一场已识别面试计入默认轮次统计。
- 日期精度：day、month、range、unknown；unknown 两边都为空，day 起止同一天，其余边界有序。
- sequence_no 未知允许 NULL，已知必须正整数；同流程同序号若需要第二场，应先确认业务含义，不用过强唯一约束误删真实记录。
- merged_into 同空间自 FK，只能指向有效规范轮次；拒绝自环、循环和无审核的跨流程合并。
- 合并保留原始 ID、版本和决策记录；查询使用规范根轮次。分拆可以撤销指向并重建相关映射，不物理删除旧轮次证据。
- `I(workspace_id,case_id)`、`I(workspace_id,merged_into_id)`；当前版本日期筛选通过版本 JOIN 或后续经验证的投影索引处理。

### 8.3 `round_source_links`：一帖多轮与一轮多来源

基类 `W`。字段：`round_id:uuid`、`document_version_id:uuid`、`evidence_segment_id:uuid?`、`relation_kind:text`、`review_state:text`、`review_decision_id:uuid?`。

- relation_kind：original、repost、supplement、uncertain。`U(workspace_id,round_id,document_version_id)`。
- evidence_segment 若存在，必须属于该 document_version，通过同空间同文档版本的复合 FK 保证。
- 不额外保存不可验证的“帖子数=面试数”计数；转载通过该关系合并到相同规范轮次。
- 一份文档可以关联多个轮次，一轮可以关联多个文档，解决前端 `SourceDocument` 无法表达的核心问题。

### 8.4 `question_occurrences`：原始提问事实

基类 `W`。字段：`round_id:uuid`、`source_link_id:uuid FK(round_source_links)`、`segment_id:uuid FK(document_segments)`、`sub_index:int`、`raw_question:text`、`question_origin:text`、`review_state:text`、`extraction_run_id:uuid?`、`supersedes_id:uuid? FK(question_occurrences)`、`invalidated_at:timestamptz?`。

- question_origin：directly_asked、author_suggestion、hearsay、uncertain。默认热点统计只采纳直接被问且审核通过的记录。
- 对 `invalidated_at IS NULL` 建 `U(workspace_id,source_link_id,segment_id,sub_index)`；修订先关闭旧记录再写新记录。需要重新抽取时复用同一事实或创建有明确修订关系的新记录，不按每次模型调用新增提问次数。
- source_link 所属 round 与本行 round 相同，segment 属于该来源版本；通过复合 FK/约束触发器保证，而不是依靠前端。
- 一个片段包含两道不同意图的问题时拆成两条 occurrence，sub_index 区分；不同原始措辞可以对应同一个标准题。
- 修正已确认 raw_question 产生替代记录并使旧记录失效，保留来源定位；不静默改变历史证据。
- `I(workspace_id,round_id,review_state)`、`I(workspace_id,segment_id)`。

### 8.5 `questions` 与 `question_versions`：标准题身份与题干版本

`questions` 基类 `W + M + D`。字段：`display_code:text`、`owner_user_id:uuid?`、`status:text`、`current_version_id:uuid?`、`merged_into_id:uuid? FK(questions)`。

`question_versions` 基类 `V`，所属 `question_id`。字段：`title:text`、`body_markdown:text?`、`question_kind:text`、`difficulty_level:smallint?`、`language:text`、`answer_expectation:text?`、`review_state:text`、`extensions:jsonb`。

- `U(workspace_id,display_code)`。题目文本不做硬唯一，语义不同的同名问题可并存。
- question_kind：concept、scenario、coding、system_design、behavioral；新增类型通过受控迁移增加约束，不改写旧题。
- difficulty_level 初始 1-5 的相对等级，NULL 为未标定；不要把公司薪资自动转换成固定难度。以后增加标定规则版本，而不是覆盖历史面试的难度快照。
- 题干、预期考点和题型变化产生新版本；是否影响旧掌握记录由题目变更策略判断，不自动清空用户学习历史。
- merged_into 必须同空间、防循环。跨空间采用“引用公共标准题/审核发布”，不将私人题目直接改为别人的对象。

### 8.6 `question_topics` 与 `question_relations`

`question_topics` 字段：`workspace_id:uuid`、`question_version_id:uuid`、`topic_id:uuid`、`weight:numeric(5,4)` 默认 1、`is_primary:boolean` 默认 false。

- 主键 `(workspace_id,question_version_id,topic_id)`；weight 在 (0,1]；topic 的 kind 校验为 topic/skill 中预先允许的类型。
- 若需要一个主主题，使用对 `is_primary=true` 的部分唯一索引；多个标签不等于多个题目或多个面试。
- 标签随版本保存，防止历史评测样本在重新打标签后被悄悄改变。

`question_relations` 基类 `W`。字段：`from_question_id:uuid`、`to_question_workspace_id:uuid`、`to_question_id:uuid`、`relation_kind:text`、`review_state:text`。

- relation_kind：follow_up、prerequisite、variant、related；`U(workspace_id,from_question_id,to_question_workspace_id,to_question_id,relation_kind)`。
- 同一对象不能关联自身；related 无向关系需规范化顺序去重，follow_up/prerequisite 有方向。
- 这是题库知识关系，不能代替会话中的实际追问记录。prerequisite 若要求无环，必须在写入事务校验。

### 8.7 `occurrence_question_links`：可撤销的归并结论

基类 `W`。字段：`occurrence_id:uuid`、`question_workspace_id:uuid`、`question_id:uuid`、`question_version_id:uuid`、`decision_method:text`、`confidence:numeric(5,4)?`、`status:text`、`reviewed_by:uuid?`、`reason:text?`、`valid_from:timestamptz`、`valid_to:timestamptz?`。

- occurrence 的空间等于本行 workspace；标准题可在同空间或可读目录空间，题目版本需属于对应题目。
- `U(workspace_id,occurrence_id) WHERE status='accepted' AND valid_to IS NULL`：一个原始问题最多一个当前正式归并目标。模型建议可以有多个，但不得进入正式统计。
- 人工改变归并时关闭旧链接并新建链接；保留方法、理由和版本，不删除原始问题。
- `I(question_workspace_id,question_id,status,workspace_id)`、`I(workspace_id,occurrence_id,valid_from DESC)`。

## 9. 参考答案与证据引用

### 9.1 `answer_sets`：一种上下文下的答案系列

基类 `W + M + D`。字段：`owner_user_id:uuid?`、`question_workspace_id:uuid`、`question_id:uuid`、`target_profile_version_id:uuid?`、`locale:text`、`audience_kind:text`、`context_key:text`、`current_version_id:uuid?`。

- audience_kind：general、personalized。私人目标参与生成时答案保留在私人空间，即使题目来自公共库。
- context_key 由规范化的目标版本、语言和答案用途生成，不包含完整密钥或用户原文；普通答案固定可读的 general 键。
- `U(workspace_id,question_workspace_id,question_id,locale,context_key)`，只对有效系列成立。用此键避免 NULL 导致“默认答案”重复创建。
- 一个标准题可以拥有通用答案、针对不同职级的答案及私人答案，而不是在题目表里反复覆盖一列。

### 9.2 `answer_versions`：生成与复核版本

基类 `V`，所属 `answer_set_id`。字段：`question_workspace_id:uuid`、`question_id:uuid`、`question_version_id:uuid`、`generation_run_id:uuid? FK(ai_runs)`、`review_state:text`、`reviewed_by:uuid?`、`reviewed_at:timestamptz?`、`applicable_tech_versions:jsonb`、`limitations:text?`、`withdrawn_at:timestamptz?`。

- 发布后的正文不可覆盖；重生成建立新版本并在审核后切换 current 指针。
- 正文版本必须与 answer_set 的题目一致，跨空间题目引用遵循授权规则。
- 生成状态放任务/ai_runs，复核状态放此表，不混用“生成成功=正确”。
- 旧版本可被历史问答或面试评估引用；其依据删除后应标为 withdrawn/stale，不继续展示为可靠答案。

### 9.3 `answer_sections`：可折叠答案内容

基类 `W`。字段：`answer_version_id:uuid`、`section_key:text`、`section_kind:text`、`ordinal:int`、`title:text?`、`body:text`、`content_format:text`、`code_language:text?`。

- section_kind 初始 summary、explanation、key_points、pitfall、follow_up、code、limitations；内容格式 plain/markdown/code。
- `U(workspace_id,answer_version_id,section_key)`、`U(workspace_id,answer_version_id,ordinal)`、`U(workspace_id,answer_version_id,id)`。
- 列表页读取 summary，展开后按需获取其余段落；允许增加段落种类，不要求前端每次加载整份答案。
- 新增“面试口述版/深入版”可增加 answer_set 上下文或段落分类，不改变 questions 身份。

### 9.4 `answer_citations`：技术答案的实际依据

基类 `W`。字段：`answer_version_id:uuid`、`answer_section_id:uuid`、`claim_start:int?`、`claim_end:int?`、`evidence_workspace_id:uuid`、`evidence_chunk_id:uuid FK(retrieval_chunks)`、`support_kind:text`、`verification_state:text`、`verified_by:uuid?`。

- section 必须属于该 answer_version，字符范围需在对应 section body 内，位置规则同第 7.4 节。
- support_kind：supports、contradicts、background；背景相关不等于支持具体论断。
- FK 保留实际 chunk 及其来源链；只存 URL 或无约束 `[1]` 文本不构成可追溯引用。
- 不额外复制长原文进每一条 citation，优先从授权片段解析；必要的精简快照也纳入删除范围。
- `I(workspace_id,answer_version_id)`、`I(evidence_workspace_id,evidence_chunk_id)`，后一索引支持撤回来源后的反向失效。

### 9.5 `content_publications`：受控公开发布

基类 `W`，workspace 为源私人空间。字段：`source_document_id:uuid?`、`source_question_id:uuid?`、`destination_workspace_id:uuid`、`destination_document_id:uuid?`、`destination_question_id:uuid?`、`permission_record:text`、`approved_by:uuid`、`published_at:timestamptz?`、`revoked_at:timestamptz?`、`state:text`。

- 文档发布与题目发布两种形状恰选一种，源/目标对应类型 FK 成对存在；目标必须是受控目录空间。
- 此表仅供发布管理角色读取，普通公共读取不得由其追溯出私人空间和上传者。
- 公开答案只能使用已经可以公开的技术依据；私人面试输出不因标准题公开而自动公开。
- 当前先设计显式发布/撤回能力，不实现社交转发、外部分享链接或任意对象 ACL 平台。

## 10. RAG、向量空间与检索日志

### 10.1 `retrieval_chunks`：统一检索候选片段

基类 `W`。字段：`source_kind:text`、`document_segment_id:uuid?`、`question_version_id:uuid?`、`answer_section_id:uuid?`、`answer_version_id:uuid?`、`chunking_profile:text`、`ordinal:int`、`body:text`、`content_hash:text`、`token_count:int?`、`source_char_start:int?`、`source_char_end:int?`、`search_terms:tsvector?`、`tokenizer_version:text?`、`invalidated_at:timestamptz?`。

- document_segment、question_version、answer_section 三种 source FK 恰有一个非空，并与 source_kind 匹配；来源始终同空间。answer_version 是答案来源时必填的所属信息，通过复合 FK 保证 section 属于该版本，其他来源时为空。
- 分别对三类来源建立 `U(workspace_id,source_id,chunking_profile,ordinal)` 的部分唯一索引，不使用一个包含多个 NULL 的复合唯一约束假装完成去重。
- body 是必要的派生文本缓存，不是替代原始证据。源版本或许可失效后此片段立即不可检索，再异步物理清除。
- source_char 区间相对于所属 segment.text_content、answer_section.body，或 question_version 的规范文本。题目规范文本定义为原始 title + 两个 LF 换行 + body_markdown（NULL 视为空串），不含渲染后 HTML；序列化规则属于 chunking_profile 版本，变更需新 profile。区间成对、有序且不越界，沿用 code point 约定；前处理改变文本时不得把处理后下标冒充原文位置。
- 答案类型片段默认仅用于学习检索，不自动进入“技术权威依据”集合，避免模型循环引用自身生成内容。
- search_terms 可被分词/检索引擎重新生成，不做原始内容的唯一副本。中文关键词方案应有独立召回基线。

### 10.2 `embedding_spaces`：不可混用的向量空间定义

基类 `B`。字段：`provider_code:text`、`model_identifier:text`、`provider_revision:text?`、`dimensions:int`、`distance_metric:text`、`normalization:text`、`preprocessing_version:text`、`configuration_hash:text`、`status:text`。

- distance_metric：cosine、inner_product、l2；normalization 显式记录是否单位化。`U(configuration_hash)`、`U(id,dimensions)`。
- 不能仅凭模型名或维度相同判断可兼容。模型权重、分词/前处理或归一化变化均可能需要新 space。
- 提供商只有可变别名而没有固定版本时，记录这项不可复现风险；使用漂移检查和受控重建策略，不能虚构权重版本。
- 此表不保存用户凭据。多个空间/用户可以使用同一种数学向量定义，但实际文本及向量仍按 workspace 隔离。

### 10.3 `chunk_embeddings`：片段向量

字段：`workspace_id:uuid`、`chunk_id:uuid`、`embedding_space_id:uuid`、`dimensions:int`、`embedding:vector`、`source_content_hash:text`、`created_at:timestamptz`、`ai_invocation_id:uuid?`。

- 主键 `(workspace_id,chunk_id,embedding_space_id)`；chunk 为同空间 FK。
- `(embedding_space_id,dimensions)` FK 到 embedding_spaces 的复合唯一键，CHECK `vector_dims(embedding)=dimensions`。需要数据库函数支持的具体写法在迁移阶段验证。
- 同一个片段可以并存旧/新模型向量，用于无停机切换。内容 hash 必须等于对应不可变 chunk 的 hash，通过受控写入校验。
- 逻辑字段用可变维度 vector 便于并存；首版只启用一个经测试的维度/space。ANN 索引采用该空间的固定维度表达式与部分条件，不能对混合维度直接建一个通用 HNSW 索引。
- 对每个启用 space，选择匹配距离算子的 HNSW 表达式索引。查询须使用同一维度转换、距离算子与可被规划器识别的空间条件，使用 EXPLAIN 验证命中；参数化通用执行计划不一定使用部分索引。
- 向量类型和维度的可索引上限由实际 pgvector 版本验证；大维度不能默认可用，需评估 halfvec、降维或其他物理布局，并形成新索引配置。
- NULL、零向量和异常维度应在入库时拒绝或标为处理失败，不能静默参与余弦排序。

### 10.4 `retrieval_indexes` 与 `retrieval_index_items`：可切换索引代次

`retrieval_indexes` 基类 `W + M`。字段：`corpus_key:text`、`purpose:text`、`embedding_space_id:uuid`、`chunking_profile:text`、`tokenizer_version:text?`、`generation_no:int`、`state:text`、`source_watermark:bigint`、`validated_at:timestamptz?`、`activated_at:timestamptz?`。

`retrieval_index_items` 字段：`workspace_id:uuid`、`index_id:uuid`、`chunk_id:uuid`，主键为三字段，两个 FK 同空间；`I(workspace_id,chunk_id,index_id)`。

- corpus_key 例如 interview_sources、technical_references、questions；purpose 和源类型共同限制可进入的材料。
- `U(workspace_id,corpus_key,generation_no)`；对 `state='active'` 建 `U(workspace_id,corpus_key)` 部分唯一索引。
- state：building、validating、active、retired、failed。只有覆盖校验和评测通过的代次才能 active。
- membership 负责 corpus 归属，向量仍可按 chunk/space 复用，不重复存相同向量。
- ANN 后的权限/集合过滤可能造成召回不足；需过采样、迭代扫描或小集合精确检索。不能先取全库 top-K 再过滤后就宣称具备足够召回。

### 10.5 `retrieval_runs`、`retrieval_run_indexes` 与 `retrieval_hits`

`retrieval_runs` 基类 `W`。字段：`owner_user_id:uuid`、`ai_run_id:uuid?`、`query_text:text?`、`query_hash:text`、`filter_snapshot:jsonb`、`filter_schema_version:int`、`strategy_version:text`、`access_snapshot:jsonb`、`top_k:int`、`status:text`、`latency_ms:bigint?`。

`retrieval_run_indexes` 字段：`workspace_id:uuid`、`retrieval_run_id:uuid`、`index_workspace_id:uuid`、`index_id:uuid`；主键包含 run 和 index 的完整身份。

`retrieval_hits` 基类 `W`。字段：`retrieval_run_id:uuid`、`chunk_workspace_id:uuid`、`chunk_id:uuid`、`stage:text`、`rank:int`、`score:double precision?`、`score_kind:text`、`selected_for_context:boolean` 默认 false。

- stage：keyword、vector、fused、reranked。score 必须带 score_kind，不能直接比较 BM25 分数和余弦相似度。
- `U(workspace_id,retrieval_run_id,stage,rank)`、`U(workspace_id,retrieval_run_id,stage,chunk_workspace_id,chunk_id)`。
- 私有查询日志放用户空间，引用命中可以来自可读公共目录。日志访问权限不随命中材料的公开属性而放宽。
- access_snapshot 仅保留参与空间的 access_revision 等非敏感信息；不是永久授权凭证。结果交给模型/用户前再次核对当前权限。
- 只记录最终入选或必要 top-K，不持久化无限召回候选。query_text 按保留策略可清除，hash 本身也不视为绝对匿名。

### 10.6 向量模型换代流程

1. 创建新的 embedding_space 与 building 索引代次，不修改旧行中的模型含义。
2. 以固定水位回填新 chunks/embeddings，并补偿水位之后的增量、更新与删除。
3. 对比有效片段覆盖、权限过滤、Recall@K、延迟与成本；未完成不能切换。
4. 同一事务先将旧代次 retired，再将新代次 active；保留短期可回退的旧数据。
5. 运行中的检索记录其实际使用的代次；新的读取采用 active 代次。
6. 回退前检查旧代次是否同步了期间的新增和删除。旧索引仍必须经过当前权限/撤回过滤，不能因回退复活已删除材料。

以上不承诺所有切块/模型变更都零成本。迁移成本可见、可回退，比“字段上能放任意维度”更重要。

## 11. 收藏、笔记、复习与选词问答

### 11.1 `user_question_states`：个人对题目的当前状态

字段：`workspace_id:uuid`、`owner_user_id:uuid`、`question_workspace_id:uuid`、`question_id:uuid`、`is_favorite:boolean` 默认 false、`self_assessment:text` 默认 unstudied、`last_studied_at:timestamptz?`、`last_answer_version_id:uuid?`、`last_answer_workspace_id:uuid?`、`created_at:timestamptz`、`updated_at:timestamptz`、`row_version:bigint`。

- 主键 `(workspace_id,owner_user_id,question_workspace_id,question_id)`；题目和答案均为实际复合 FK，答案所属题目要一致。
- self_assessment：unstudied、review_needed、basic_mastery。它是用户判断，不是 AI 评估分数。
- `I(workspace_id,owner_user_id,updated_at DESC,question_id) WHERE is_favorite=true`；待复习使用相应部分索引。
- 展开答案不自动更改 self_assessment。状态修改与相应 study_events 在同一事务中完成。
- 当前接口中的单个 note 字段不放在此表；独立笔记可以多条、有各自定位和生命周期。

### 11.2 `study_events`：学习行为与实际回忆结果

基类 `W`。字段：`owner_user_id:uuid`、`question_workspace_id:uuid`、`question_id:uuid`、`answer_workspace_id:uuid?`、`answer_version_id:uuid?`、`event_kind:text`、`self_assessment_after:text?`、`recall_grade:text?`、`used_hint:boolean?`、`occurred_at:timestamptz`、`received_at:timestamptz`、`client_event_id:text`、`payload_schema_version:int`、`details:jsonb`。

- event_kind 初始 favorite_added、favorite_removed、self_assessment_changed、review_completed；需要分析打开行为时另设低保留期事件，不能将其视为掌握证据。
- recall_grade：not_recalled、partial、independent；仅在实际复习提交时填写。提示未记录用 NULL，而不是伪装为未使用提示。
- `U(workspace_id,owner_user_id,client_event_id)`。同键不同内容需要冲突检测，防止离线重放导致重复学习次数。
- received_at 由服务器生成；客户端时间可偏差，统计保留来源并限制异常时间，不能用客户端时间决定权限或并发顺序。
- 此表支持追溯与画像重算，但不要求整个系统采用事件溯源。

### 11.3 `learning_notes`：多条个人笔记

基类 `W + M + D`。字段：`owner_user_id:uuid`、`question_workspace_id:uuid`、`question_id:uuid`、`answer_workspace_id:uuid?`、`answer_version_id:uuid?`、`answer_section_id:uuid?`、`selected_text:text?`、`selection_start:int?`、`selection_end:int?`、`body_markdown:text`。

- 一题多笔记，不设“每用户每题唯一”限制。需要兼容旧 DTO 时投影为最新笔记或显式 designated_note，不能随机返回一条。
- 选段定位绑定具体答案版本和段落，字符规则同第 7.4 节；重新生成答案不移动旧笔记到错误位置。
- 正文用乐观锁保护；首版不实现多人协作编辑和笔记完整版本史。如后续需要，增加 note_versions，而不改变 note ID。
- `I(workspace_id,owner_user_id,question_workspace_id,question_id,updated_at DESC)`。

### 11.4 `review_tasks`：复习计划

基类 `W + M`。字段：`owner_user_id:uuid`、`question_workspace_id:uuid`、`question_id:uuid`、`origin:text`、`source_study_event_id:uuid?`、`source_assessment_id:uuid?`、`due_at:timestamptz`、`status:text`、`scheduler_version:text`、`scheduling_state:jsonb`、`completed_event_id:uuid? FK(study_events)`。

- 同一用户同题仅允许一个活动任务，使用 status=pending 的部分唯一索引；历史完成记录不删除。
- origin：manual、spaced_review、interview_recommendation。关联事件/评分需校验所有者和题目，不接受另一用户的证据。
- 计划是可重建结果，实际复习事实在 study_events；修改排期不改写过去发生的学习。
- `I(workspace_id,owner_user_id,due_at,id) WHERE status='pending'`，支持工作台今日待复习。

### 11.5 `saved_views`：可扩展筛选配置

基类 `W + M + D`。字段：`owner_user_id:uuid`、`name:text`、`view_kind:text`、`filter_schema_version:int`、`filters:jsonb`、`sort_config:jsonb`、`is_default:boolean` 默认 false。

- filters 保存带语义的 ID/区间，不保存任意 SQL。加载时验证公司、词条和引用仍存在且可读。
- 这里使用 JSONB 是合理的查询配置扩展；不是用 JSONB 代替真实岗位、薪资和面试事实。
- 可按 owner/view_kind 设置一条默认视图的部分唯一索引；筛选版本升级使用显式转换器，旧字段失效时提示，而非悄悄变成全库查询。

### 11.6 `chat_threads` 与 `chat_contexts`

`chat_threads` 基类 `W + M + D`。字段：`owner_user_id:uuid`、`purpose:text`、`title:text?`、`status:text`、`next_message_seq:bigint` 默认 1。

`chat_contexts` 基类 `W`。字段：`thread_id:uuid`、`source_workspace_id:uuid`、`question_version_id:uuid?`、`answer_section_id:uuid?`、`document_segment_id:uuid?`、`selected_text:text?`、`selection_start:int?`、`selection_end:int?`、`context_schema_version:int`。

- 三种来源恰选一种；answer_section 可沿 FK 找到答案版本与题目，document_segment 可定位原文。避免无 FK 的 `target_type,target_id` 万能选段对象。
- 线程可以有多个上下文，消息明确引用当时的 context_id；切换题目不能让历史回答看起来属于新题目。
- selected_text 是有限选段，纳入个人内容保留与删除策略。源失效时显示状态，不伪造新的引用位置。
- thread 的 seq 通过锁定更新分配，不使用并发下不安全的 `MAX(seq)+1`。

### 11.7 `chat_messages` 与 `chat_citations`

`chat_messages` 基类 `W`。字段：`thread_id:uuid`、`context_id:uuid?`、`sequence_no:bigint`、`parent_message_id:uuid?`、`role:text`、`body:text?`、`status:text`、`client_message_id:text?`、`generation_run_id:uuid?`、`redacted_at:timestamptz?`。

`chat_citations` 基类 `W`。字段：`message_id:uuid`、`evidence_workspace_id:uuid`、`evidence_chunk_id:uuid`、`claim_start:int?`、`claim_end:int?`、`support_kind:text`。

- `U(workspace_id,thread_id,sequence_no)`；client_message_id 非空时对线程设置部分唯一约束。父消息、上下文与当前消息必须属于同线程。
- role：user、assistant、system_notice；工具的原始执行记录在 tool_calls，不直接把不可信工具内容作为系统消息展示。
- status：pending、streaming、completed、failed、cancelled、redacted。生成中可更新缓冲正文，完成后内容冻结；重新生成创建新消息并保留父消息关系。
- 不把每个 Token 建成永久消息行。流事件可以短期保存，但正式消息按完整或明确标记的部分正文存储。
- chat_citations 同答案引用一样校验来源可读性并建立反向 chunk 索引，便于失效。

## 12. 模型配置、凭据与调用追踪

### 12.1 `model_configs` 与 `model_config_versions`

`model_configs` 基类 `W + M + D`。字段：`owner_user_id:uuid`、`name:text`、`status:text`、`current_version_id:uuid?`。

`model_config_versions` 基类 `V`，所属 `model_config_id`。字段：`provider_code:text`、`adapter_version:text`、`base_url:text`、`model_identifier:text`、`credential_id:uuid? FK(model_credentials)`、`parameters:jsonb`、`capabilities_snapshot:jsonb`、`capabilities_checked_at:timestamptz?`、`endpoint_policy_version:text`。

- U 规则同 V；每次模型、端点、关键参数变化生成新配置版本。历史模型调用引用当时的版本，而不是读取今天的配置。
- provider_code 允许受支持的自定义适配器标识；parameters 限定温度、输出上限等白名单字段，不允许覆盖认证头或任意内部参数。
- capabilities 是检查时的快照，不是永远可靠的保证；工具调用、结构化输出等能力仍应在调用时处理失败。
- base_url 不含用户名、密码、Key 或签名；HTTP 只在明确批准的可信环境允许，SSRF/DNS/重定向校验发生在服务端请求层，数据库 URL CHECK 无法替代。
- 同空间配置不代表团队可读取它的密钥，另按 owner 授权。未来共享配置需要显式功能，不默认开放。

### 12.2 `model_credentials`：独立密钥记录

基类 `W + M`。字段：`owner_user_id:uuid`、`secret_backend:text`、`secret_ref:text?`、`ciphertext:bytea?`、`nonce:bytea?`、`auth_tag:bytea?`、`encryption_key_version:text?`、`display_suffix:text?`、`status:text`、`supersedes_id:uuid?`、`revoked_at:timestamptz?`、`erased_at:timestamptz?`。

- secret_backend 选择外部密钥管理或信封加密二者之一；相应字段组合以 CHECK 校验。主密钥不能与密文放同库表内。
- 配置版本所引 credential 必须属于同一空间和 owner，使用复合 FK/授权检查。
- Key 轮换创建新 credential，更新配置版本；旧记录可保留无秘密的元数据墓碑，不能为“历史可复现”永久保留已撤销明文或可解密密文。
- API 只返回脱敏后缀/是否配置。日常读取账号配置不应 SELECT 出密文字段。
- 删除敏感内容后记录 state 与时间，不让原始凭据通过日志、任务 payload、检查点或快照继续存活。

### 12.3 `model_purpose_bindings`

字段：`workspace_id:uuid`、`owner_user_id:uuid`、`purpose:text`、`model_config_id:uuid`、`updated_at:timestamptz`、`row_version:bigint`。

- 主键 `(workspace_id,owner_user_id,purpose)`。purpose 例如 learning_chat、answer_generation、interview、extraction。
- 运行开始时解析 current_version 并冻结到实际调用。用户之后换模型不应改变已经开始执行的请求含义。
- Embedding 受第 10 节索引代次管理，不与聊天用途绑定自动一起切换。

### 12.4 `prompt_versions` 与 `workflow_versions`

`prompt_versions` 基类 `W`。字段：`prompt_key:text`、`version_no:int`、`template_text:text?`、`repository_ref:text?`、`content_hash:text`、`input_schema_version:int`、`output_schema_version:int`、`status:text`。

`workflow_versions` 基类 `W`。字段：`workflow_key:text`、`version_no:int`、`code_ref:text`、`configuration:jsonb`、`state_schema_version:int`、`content_hash:text`、`status:text`。

- 各自 `U(workspace_id,key,version_no)`；至少有可取得的受控模板正文或固定仓库引用，不引用随时变化的分支名假装不可变版本。
- 系统模板可在目录空间，个人配置只保存有权限引用；运行保存版本 FK 及 workspace，不暴露不应公开的内部提示模板。
- 不将用户上传内容提升为模板指令，也不保存模型隐藏思维链。

### 12.5 `ai_runs`：逻辑任务运行

基类 `W + M`。字段：`owner_user_id:uuid?`、`parent_run_id:uuid?`、`purpose:text`、`workflow_workspace_id:uuid?`、`workflow_version_id:uuid?`、`status:text`、`input_schema_version:int`、`input_hash:text`、`budget_snapshot:jsonb`、`checkpoint_thread_id:text?`、`checkpoint_namespace:text?`、`started_at:timestamptz?`、`finished_at:timestamptz?`、`error_code:text?`。

- 逻辑 run 与每次模型请求分开。一轮答案生成可能包含检索、若干模型请求和校验，失败重试不会变成多份正式答案。
- 业务表从 extraction_runs、answer_versions、chat_messages、evaluation_runs 等显式引用 ai_runs；不靠一个泛型 subject_id 推测业务归属。
- 状态：queued、running、waiting_user、succeeded、failed、cancelled。父运行同空间，防循环。
- checkpoint_thread_id 为服务端生成的受控映射，不直接接受客户端任意线程 ID；同空间 thread/namespace 对有效运行保持唯一或明确的复用策略。
- 错误消息脱敏，预算有 Schema，未记录实际用量不当作零用量。

### 12.6 `ai_invocations`：一次外部模型请求尝试

基类 `W`。字段：`run_id:uuid`、`model_config_version_id:uuid`、`prompt_workspace_id:uuid?`、`prompt_version_id:uuid?`、`attempt_no:int`、`provider_request_id:text?`、`invocation_kind:text`、`status:text`、`started_at:timestamptz`、`finished_at:timestamptz?`、`input_tokens:bigint?`、`cached_input_tokens:bigint?`、`output_tokens:bigint?`、`latency_ms:bigint?`、`currency:char(3)?`、`estimated_cost:numeric(20,8)?`、`billed_cost:numeric(20,8)?`、`pricing_snapshot:jsonb?`、`error_code:text?`。

- invocation_kind：chat、embedding、rerank、vision。非模型工具的成本单独在工具记录或未来成本项扩展，不伪装成 Token。
- `U(workspace_id,run_id,attempt_no)`，attempt_no 为该 run 内唯一调用序号，不仅是重试次数；请求重试需要新 invocation 行。
- status 包含 outcome_unknown：网络超时不等于服务端未执行。已知用量可先入库、后补供应商结果，不重复累计同一 invocation。
- 缓存输入通常是 input_tokens 的子集，不能两次加到总输入；实际计费规则按 pricing_snapshot 解释。
- 估计金额与账单金额分开；没有可靠账单就不填写 billed_cost。NULL 表示未知，不把所有失败请求都算免费。
- provider_request_id 是否可做唯一约束取决于提供商承诺的作用域，未核实前只建普通索引，不假设全局唯一。
- `I(workspace_id,created_at DESC,id DESC)`、`I(workspace_id,run_id)`；正文与密钥不放此表。

### 12.7 `tool_calls`：受控工具执行

基类 `W + M`。字段：`run_id:uuid`、`tool_key:text`、`tool_version:text`、`call_index:int`、`idempotency_key:text?`、`arguments_redacted:jsonb`、`arguments_hash:text`、`result_redacted:jsonb?`、`status:text`、`started_at:timestamptz?`、`finished_at:timestamptz?`、`error_code:text?`。

- `U(workspace_id,run_id,call_index)`；需要幂等的外部副作用按 tool/owner/业务范围定义幂等键，不能只在每次尝试内唯一。
- schema_version 可由 tool_version 对应工具 Schema；结果限制大小，敏感长内容放领域表或受控文件。
- 工具成功、模型成功、业务事务成功是不同事实。外部副作用结果未知时进入确认/人工处理，不自动无限重放。

## 13. 模拟面试的可恢复数据结构

### 13.1 `interview_sessions`：会话主状态

基类 `W + M + D`。字段如下：

| 字段 | 类型 | 含义/约束 |
| --- | --- | --- |
| owner_user_id | uuid FK(app_users) | 始终属于具体用户 |
| target_profile_version_id | uuid | 同空间的冻结目标版本 |
| active_run_id | uuid? FK(ai_runs) | 当前 Graph 运行，完成后仍可追溯 |
| mode | text | text_mock、text_live；演示和真实模型不能混算 |
| status | text | preparing、active、waiting_user、paused、ending、completed、cancelled、failed |
| question_limit / followup_limit | int / int | 主问题和追问预算分别限制 |
| planned_duration_seconds | int? | 目标时长，不等于真实已用时 |
| active_elapsed_ms | bigint | 已累计有效运行时长，默认 0 |
| active_since | timestamptz? | 正在计时区间起点，暂停后清空 |
| end_reason | text? | user_finished、time_limit、question_limit、cancelled、failure |
| next_item_seq / next_event_seq | bigint / bigint | 事务内锁定分配，均从 1 开始 |
| started_at / finished_at | timestamptz? / timestamptz? | 服务端真实会话时间 |
| client_request_id / payload_hash | text / text | 创建幂等与冲突检测 |

- `U(workspace_id,owner_user_id,client_request_id)`；时间和次数非负，已完成的 finished_at 必须存在。
- 不在主表内存 `question_ids[]` 或整个对话 JSON。候选计划与真正问过的问题在子表区分。
- 断线是否暂停是产品政策，需在 mode/policy 中明确；数据库保存服务器计时段，不能由客户端重新倒计时改变预算。
- `I(workspace_id,owner_user_id,created_at DESC,id DESC)`；进行中会话使用 status 部分索引。

### 13.2 `interview_plan_items`：计划与覆盖

基类 `W + M`。字段：`session_id:uuid`、`topic_id:uuid?`、`question_workspace_id:uuid?`、`question_id:uuid?`、`priority:int`、`target_difficulty:smallint?`、`state:text`、`selection_reason:text?`。

- state：candidate、selected、covered、skipped。计划项可以只有知识点，没有具体题目，供动态选题。
- 问题空间与 ID 成对出现；至少有 topic 或 question，不允许完全空计划项。
- 计划调整可以更新此表，但“已经问过什么”只看 interview_items，不能由计划倒推。
- selection_reason 只存简短可展示依据，不存内部思维链。`I(workspace_id,session_id,priority,id)`。

### 13.3 `interview_items`：真正提出的问题与追问

基类 `W`。字段：`session_id:uuid`、`sequence_no:bigint`、`item_kind:text`、`parent_item_id:uuid?`、`plan_item_id:uuid?`、`question_workspace_id:uuid?`、`question_id:uuid?`、`question_version_id:uuid?`、`prompt_text:text`、`difficulty_snapshot:smallint?`、`generation_run_id:uuid?`、`asked_at:timestamptz?`、`status:text`。

- item_kind：main、follow_up、clarification。main 无 parent；follow_up/clarification 必须指向本会话更早的 item，并防循环。
- `U(workspace_id,session_id,sequence_no)`、`U(workspace_id,session_id,id)`。
- 动态生成的追问可以没有标准题 ID，但必须有实际 prompt_text；引用标准题时冻结 question_version，不随题库改动。
- 未问候选题不能作为 asked。发送成功与客户端是否确认看到可分别在事件中表达。
- 主问题、追问和澄清分别统计，不能按聊天消息总数计算完成题量。

### 13.4 `interview_answers` 与 `interview_answer_versions`

`interview_answers` 基类 `W + M`。字段：`session_id:uuid`、`item_id:uuid`、`owner_user_id:uuid`、`current_version_id:uuid?`、`status:text`。

`interview_answer_versions` 基类 `V`，所属 `answer_id`。字段：`body:text`、`input_kind:text`、`submitted_at:timestamptz`、`client_submission_id:text`、`payload_hash:text`、`used_hint:boolean`、`source_asset_id:uuid?`、`transcript_version:text?`。

- `U(workspace_id,item_id)` 表示一问对应一个正式作答对象；修改答案生成新版本，不建立多个互相竞争的“当前回答”。如需练第二遍，创建新会话或新的独立 item。
- item 与 answer 的 session 必须一致，owner 必须是会话 owner。提交前校验会话状态与允许的当前 item。
- `U(workspace_id,answer_id,version_no)`；client_submission_id 按会话作用域唯一，可冗余 session_id 并使用所属关系复合 FK 实现。
- 相同 client_submission_id+相同 payload_hash 返回旧结果；相同键不同正文返回冲突，不能吞掉修改。
- input_kind 初始 text，未来 audio_transcript；语音扩展只新增文件/转写处理，不重建会话主体。
- 正式回答不包含输入中的草稿。需要跨设备草稿时另设短期草稿表和过期策略，不能把自动保存草稿当作正式评分输入。

### 13.5 `interview_hints`：提示使用证据

基类 `W`。字段：`session_id:uuid`、`item_id:uuid`、`hint_text:text`、`generation_run_id:uuid?`、`requested_at:timestamptz`、`delivered_at:timestamptz?`、`status:text`。

- item 同会话 FK。只有实际提供的提示计入使用情况，生成失败不能算“用户已得到提示”。
- 评分时冻结实际使用的提示信息到输入证据；不能只读取后来可能改变的界面开关。
- `I(workspace_id,session_id,item_id,requested_at)`。

### 13.6 检查点与业务事务的关系

- LangGraph 内部检查点、写入片段和序列化格式由对应版本的官方持久化组件管理。本设计只规定隔离、版本、关联 ID 和删除责任。
- 记录 workflow_version/state_schema_version，升级前验证旧检查点能否恢复；不能直接拿新 Graph 解释未知旧状态。
- 业务表与框架检查点即使使用同一个 PostgreSQL，也不代表默认处于同一事务。通过稳定业务幂等键、已提交事件与恢复核对保证副作用不重复。
- 节点重放先确认 item、answer、report 是否已按业务键写入，再决定是否继续；不要仅凭“检查点没有这一状态”重复收费请求。
- 检查点禁止存明文凭据，尽量保存领域对象 ID；存在私有文本时同样受访问控制、删除和保留期约束。
- 这套设计保证本地写入可幂等，不承诺外部模型或任意第三方工具恰好执行一次。

## 14. 评分、单次报告与长期画像

### 14.1 `rubric_versions` 与 `rubric_dimensions`

`rubric_versions` 基类 `W`。字段：`rubric_key:text`、`version_no:int`、`name:text`、`description:text?`、`question_kind:text?`、`content_hash:text`、`status:text`。

`rubric_dimensions` 基类 `W`。字段：`rubric_version_id:uuid`、`dimension_key:text`、`name:text`、`score_min:numeric(8,3)`、`score_max:numeric(8,3)`、`weight:numeric(8,4)`、`criteria:jsonb`、`ordinal:int`。

- `U(workspace_id,rubric_key,version_no)`、`U(workspace_id,rubric_version_id,dimension_key)`。
- score_min < score_max，weight 非负。量表正文与维度一同冻结，criteria 保存有 Schema 的分档锚点与“不适用/证据不足”的规则。
- 不将正确性、表达、工程权衡写成用户表的固定列。以后增加维度只新增量表版本与维度行。
- 原始维度分数与权重保留；若产生总分，记录 aggregation_version 和缺失维度处理，不能直接对不同量表分数做时间趋势比较。

### 14.2 `evaluation_runs` 与 `evaluation_input_answers`

`evaluation_runs` 基类 `W`。字段：`session_id:uuid`、`owner_user_id:uuid`、`scope:text`、`rubric_workspace_id:uuid`、`rubric_version_id:uuid`、`ai_run_id:uuid?`、`evaluator_kind:text`、`human_evaluator_id:uuid?`、`input_hash:text`、`input_cutoff_at:timestamptz`、`status:text`、`completed_at:timestamptz?`、`aggregation_version:text?`。

`evaluation_input_answers` 字段：`workspace_id:uuid`、`evaluation_run_id:uuid`、`answer_id:uuid`、`answer_version_id:uuid`、`used_hint_snapshot:boolean`，主键 `(workspace_id,evaluation_run_id,answer_id)`。

- scope：answer、session。answer 范围恰好一个输入回答，session 范围明确保存本次采用的回答集合；集合约束通过事务或约束触发器保证。
- 输入回答必须属于该 session/owner，版本必须属于该 answer。生成后新的回答修订不会悄悄替换历史输入。
- evaluator_kind：model、human、rule、demo。演示结果与真实模型评估必须可过滤。
- 同一回答可以用不同模型/量表重新评价，产生新的 run，不能覆盖旧分数；按输入哈希和配置做幂等复用须同时考虑权限与版本。

### 14.3 `evaluation_reference_answers`

字段：`workspace_id:uuid`、`evaluation_run_id:uuid`、`answer_workspace_id:uuid`、`reference_answer_version_id:uuid`，主键由完整 run 与答案身份构成。

- 显式区分用户作答版本和题库参考答案版本。参考答案可来自公共目录，但必须当时可读且符合评测策略。
- AI 参考答案仍可能错误；状态不合格或被撤回的版本不能无提示地用于评分。重新审核参考答案后可标记依赖评分需要复核。

### 14.4 `dimension_assessments` 与 `assessment_evidence`

`dimension_assessments` 基类 `W`。字段：`evaluation_run_id:uuid`、`rubric_workspace_id:uuid`、`rubric_dimension_id:uuid`、`score:numeric(8,3)?`、`assessment_state:text`、`rationale:text`、`uncertainty_level:text`、`human_review_state:text`。

`assessment_evidence` 基类 `W`。字段：`assessment_id:uuid`、`answer_version_id:uuid`、`char_start:int?`、`char_end:int?`、`evidence_kind:text`、`explanation:text?`。

- `U(workspace_id,evaluation_run_id,rubric_dimension_id)`；dimension 必须属于该 run 的 rubric_version，不允许跨量表乱引用。
- assessment_state：scored、insufficient_evidence、not_applicable、failed。非 scored 时 score 必须 NULL；scored 必须在实际维度范围内。范围来自另一行，需由约束触发器或受控事务校验，不谎称单行 CHECK 可跨表保证。
- uncertainty_level：low、medium、high、unknown，是解释性信号，不是未经校准的概率。
- 证据引用必须落在 evaluation_input_answers 的版本集合中，片段不得越界。指出“未提及关键点”时可以使用 omission 类型和对应完整回答，不捏造一段不存在的引文。
- 模型评语可不可靠；人工复核、重新评分和错误标注另形成记录，不能把 AI 单次判断直接当成长期能力真值。
- `I(workspace_id,answer_version_id)` 为删除/修订影响分析提供反向访问。

### 14.5 `interview_reports`、`interview_report_versions` 与 `report_evaluation_links`

`interview_reports` 基类 `W + M + D`。字段：`session_id:uuid`、`owner_user_id:uuid`、`current_version_id:uuid?`、`status:text`；`U(workspace_id,session_id)`。

`interview_report_versions` 基类 `V`，所属 `report_id`。字段：`generation_run_id:uuid?`、`summary:jsonb`、`body_markdown:text`、`session_snapshot:jsonb`、`aggregation_version:text`、`status:text`、`invalidated_at:timestamptz?`。

`report_evaluation_links` 字段：`workspace_id:uuid`、`report_version_id:uuid`、`evaluation_run_id:uuid`，主键为三字段。

- 报告输入评分必须属于同一会话/owner，版本冻结后其输入集合不可变。
- summary 保存有 Schema 的展示快照，不是新的评分事实；维度分数与回答原文仍可沿关系追溯。
- 会话 completed 与报告 ready 分开：结束面试不能因为报告生成失败而丢失问答；支持报告局部失败与再生成。
- 部分维度证据不足可形成完整但有限制的报告，不为了填满图表而写入零分。
- 旧报告受保留政策限制；原文清除后可以保留最小非敏感摘要，但不得继续显示被要求删除的引文。

### 14.6 `knowledge_evidence`：跨任务的知识点证据

基类 `W`。字段：`owner_user_id:uuid`、`topic_id:uuid`、`study_event_id:uuid?`、`assessment_id:uuid?`、`observed_at:timestamptz`、`signal_kind:text`、`normalized_signal:numeric(8,5)?`、`calibration_version:text?`、`invalidated_at:timestamptz?`。

- study_event 与 assessment 恰选一个且是同一用户的有效事实。对相应来源+topic 分别做部分唯一，防止同一评分重试重复增加证据次数。
- 用户自评与实际面试评估通过 signal_kind 分开，不能把二者当作同等客观证据。
- normalized_signal 只有定义了校准方法时才填写；简单将 3/5 与 60/100 都变成 0.6 不代表它们可比较。
- 删除/撤回来源或重评分后旧证据可以失效，不物理覆写为新分数。`I(workspace_id,owner_user_id,topic_id,observed_at DESC,id DESC)`。

### 14.7 `user_knowledge_states` 与 `knowledge_state_evidence`

`user_knowledge_states` 基类 `W`。字段：`owner_user_id:uuid`、`topic_id:uuid`、`version_no:int`、`state_label:text`、`evidence_count:int`、`uncertainty_level:text`、`algorithm_version:text`、`parameters_snapshot:jsonb`、`evidence_cutoff_at:timestamptz`、`last_practiced_at:timestamptz?`、`is_current:boolean`、`invalidated_at:timestamptz?`。

`knowledge_state_evidence` 字段：`workspace_id:uuid`、`knowledge_state_id:uuid`、`knowledge_evidence_id:uuid`、`contribution_role:text`、`weight:numeric(10,6)?`，主键为三字段。

- `U(workspace_id,owner_user_id,topic_id,version_no)`；对 is_current=true 建 `(workspace_id,owner_user_id,topic_id)` 部分唯一。
- 状态是可重建的版本化投影。新增算法生成新版本，不覆盖旧解释；切换 current 在同一事务内完成。
- evidence_count 必须对应实际有效输入，不能把同题重复曝光、同一回答多次重评分无条件当作独立证据。相关性/衰减处理由 algorithm_version 定义。
- 失去证据时先失效当前状态，界面显示待重算/证据不足，再异步重建；不能在删除后继续展示“证据充足”的旧结论。

### 14.8 `learning_summaries` 与 `learning_summary_inputs`

`learning_summaries` 基类 `W`。字段：`owner_user_id:uuid`、`period_from:timestamptz?`、`period_to:timestamptz?`、`generation_run_id:uuid?`、`input_watermark:jsonb`、`summary_schema_version:int`、`statistics_snapshot:jsonb`、`body_markdown:text`、`status:text`、`invalidated_at:timestamptz?`。

`learning_summary_inputs` 基类 `W`。字段：`summary_id:uuid`、`session_report_version_id:uuid?`、`knowledge_state_id:uuid?`、`study_event_id:uuid?`，三个输入恰选一个，分别建立防重复的部分唯一。

- 用于用户多次面试和学习记录的综合建议。模型读取统计、状态和选择的证据，不读取无差别的全部历史聊天。
- 每个输入必须属于同一 owner；输入快照的时间范围与实际选择一致。生成后新增证据不改写旧报告，可生成新总结。
- 若输入是私有内容，输出默认私有。总结正文、摘要快照、引用和画像都纳入个人删除范围。

## 15. 后台任务、事件与幂等

### 15.1 `background_jobs` 与 `job_attempts`

`background_jobs` 基类 `W + M`。字段：`owner_user_id:uuid?`、`job_type:text`、`status:text`、`priority:int`、`payload_schema_version:int`、`input_payload:jsonb`、`input_hash:text`、`dedup_key:text`、`available_at:timestamptz`、`lease_owner:text?`、`lease_until:timestamptz?`、`fencing_token:bigint`、`attempt_count:int`、`max_attempts:int`、`cancel_requested_at:timestamptz?`、`finished_at:timestamptz?`。

`job_attempts` 基类 `W`。字段：`job_id:uuid`、`attempt_no:int`、`worker_id:text`、`fencing_token:bigint`、`started_at:timestamptz`、`finished_at:timestamptz?`、`status:text`、`error_code:text?`、`error_summary:text?`。

- `U(workspace_id,job_type,dedup_key)`；同键不同 input_hash 冲突。重跑新版本使用新的业务键，不能删旧任务规避约束。
- status：queued、running、waiting_user、succeeded、failed、cancelled。取消是显式请求，执行器确认后才 cancelled，不保证外部调用随点击立即撤销。
- `U(workspace_id,job_id,attempt_no)`；租约重领时递增 fencing_token。旧 Worker 写结果前必须检查 token，防止租约过期后两个 Worker 都发布结果。
- `I(status,available_at,priority,id)` 对可领任务建部分索引；Worker 使用短事务领取，不在锁事务中等待模型返回。
- input_payload 是有 Schema 的命令，不是业务实体替代。里面的 ID 必须经过服务端权限与存在性校验，执行结果写回有 FK 的领域表。

### 15.2 `domain_events`、`event_outbox` 与 `event_consumptions`

`domain_events` 基类 `W`。字段：`owner_user_id:uuid?`、`aggregate_kind:text`、`aggregate_id:uuid`、`aggregate_seq:bigint`、`event_type:text`、`schema_version:int`、`payload:jsonb`、`correlation_id:uuid`、`expires_at:timestamptz?`。

`event_outbox` 字段：`event_id:uuid PK/FK(domain_events)`、`available_at:timestamptz`、`published_at:timestamptz?`、`attempt_count:int`、`lease_until:timestamptz?`、`last_error_code:text?`。

`event_consumptions` 字段：`consumer_key:text`、`event_id:uuid FK(domain_events)`、`processed_at:timestamptz`，主键 `(consumer_key,event_id)`。

- 业务写入、domain_event 和 outbox 行同事务提交，解决“数据库已成功但任务通知丢失”。队列投递按至少一次设计。
- `(aggregate_kind,aggregate_id)` 是事件路由元数据，而非替代领域 FK 的万能实体关系；只允许已注册类型，消费者通过已授权领域服务加载目标，不能拼接表名执行任意操作。
- `U(workspace_id,aggregate_kind,aggregate_id,aggregate_seq)`。序号在聚合根锁定分配，不靠时间戳排序或 `MAX+1`。
- 下游副作用与消费去重记录尽可能同事务提交；存在外部副作用时仍需业务幂等或结果确认，不能靠 inbox 行保证外部恰好一次。
- SSE 从已提交事件读取，事件绑定 owner 和空间；事件过期后返回重新同步完整快照的指示，不能默默漏掉状态。
- 不把每个模型 Token 永久存一行；流增量可合并短期保存，正式正文在消息/答案表中。
- event_outbox 属于受限基础设施表，普通用户不直接查询；其空间授权由 FK 的 domain_event 和受控服务保证。

### 15.3 `request_deduplications`：API 幂等结果

基类 `W + M`。字段：`owner_user_id:uuid`、`operation:text`、`idempotency_key:text`、`request_hash:text`、`status:text`、`response_code:int?`、`result_reference:jsonb?`、`expires_at:timestamptz`。

- `U(workspace_id,owner_user_id,operation,idempotency_key)`。result_reference 仅保存受控的资源 ID/结果摘要，不缓存完整密钥或无限正文。
- API 层幂等缓存有 TTL，领域表的会话、提交、任务业务唯一键仍需保留；缓存过期不能意味着允许重复收费副作用。
- 资源已删除时返回相应失效状态，不因为还缓存旧响应就重新暴露已删除内容。

### 15.4 `audit_events`：安全与关键操作审计

基类 `W`。字段：`actor_user_id:uuid?`、`action:text`、`target_kind:text`、`target_id:uuid?`、`request_id:uuid?`、`result:text`、`details_redacted:jsonb`、`retention_until:timestamptz?`。

- 审计目标允许失去实体，仅用于历史记录，不参与正式业务 JOIN/完整性判断；这是使用 type/id 的有限例外。
- 记录权限变更、公开发布、密钥更换、删除请求等，不保留完整 API Key、聊天或来源正文。
- 应用普通角色只可追加，管理员删除仍受保留政策控制；所谓“不可变审计”不意味着可以无限保留个人敏感数据。

## 16. 统计与分析设计

### 16.1 先定义分母

默认“题目在面试中出现频次”的统计单元为：可读范围内、审核通过、可识别的去重真实面试轮次，不是帖子数、原始提问行数或模拟面试次数。

- 某题覆盖率分子：筛选范围中至少一次直接提到该规范题的规范轮次去重数。
- 分母：同一范围全部合格规范轮次。主问题文本搜索、收藏过滤、当前列表分页默认不缩小分母；界面必须标注此口径。
- 岗位、公司、经验、实习属性、时间等面试条件先限定轮次集合；主题钻取是否重新定义分母由 metric_version 明确，不能前后页随意变动。
- 一轮提及两次同一题只记一次覆盖；两篇转载映射同一规范轮次也只算一次；author_suggestion/hearsay 默认不计。
- 只有流程级材料、轮次不明时，可以另提供“按应聘流程”的统计视图，但不能混进轮次分母。
- 岗位条件来自当前已审核的 case/target 版本，轮次时间来自 round 当前版本。回答版本、资料导入日期和模拟会话日期都不能替代真实面试发生日期。

### 16.2 查询逻辑顺序

1. 根据用户身份形成有权读取的来源集合，排除删除、许可撤回和未发布目录内容。
2. 通过有效 round_source_links 找到仍有合法依据的规范轮次，执行公司、岗位、经验、日期筛选。
3. 处理 merged_into 得到规范根，剔除 unspecified 和未审核轮次。
4. 通过有效 occurrences 和当前 accepted 映射，得到 `(canonical_round_id,canonical_question_id)` 去重集合。
5. 执行按题目/主题聚合；列表搜索与分页作用于输出题目，不先截断事实集合。
6. 同时返回 numerator、denominator、sample_unit、metric_version、时间范围、缺失率和来源范围。

跨私有与公共空间的同一经历不能仅靠文本相似就自动全局合并。第一版明确：公共分析只使用目录样本；私人分析按私人空间统计；混合视图若无受控的共同发布身份映射，不发布“跨空间全局去重”的精确总量。

### 16.3 `analysis_snapshots` 与 `analysis_summaries`

`analysis_snapshots` 基类 `W`。字段：`owner_user_id:uuid?`、`filter_schema_version:int`、`filters:jsonb`、`metric_version:text`、`sample_unit:text`、`source_watermarks:jsonb`、`sample_count:bigint`、`statistics:jsonb`、`computed_at:timestamptz`、`expires_at:timestamptz?`、`invalidated_at:timestamptz?`。

`analysis_summaries` 基类 `W`。字段：`snapshot_id:uuid`、`generation_run_id:uuid`、`body_markdown:text`、`status:text`、`invalidated_at:timestamptz?`。

- 首版小数据可直接用 SQL 得到统计，只有需要 AI 解读留痕或昂贵查询缓存时才持久化 snapshot。
- snapshot 是可失效的派生结果，源事实仍在正规表中；数字由确定性代码计算，模型只解释 snapshot。
- 多表统计在一致性快照事务中读取，必要时用 REPEATABLE READ。单独保存一个 MAX(updated_at) 不等于获得了全库一致快照。
- 如果承诺历史可复算，需要记录实际来源版本集合/固定数据集，而不只保存水位。本版快照保证保存当时结果与口径，不承诺仅凭水位恢复已删除历史数据。
- 数据或权限改变时使受影响快照失效；禁止把一名用户的私有统计缓存复用于另一用户。

### 16.4 日期、薪资与采样偏差

- 未知日期不参与默认时间趋势，单独报告缺失数。月份精度材料可以参与月度统计，不能分配给某一天制造尖峰。
- 真实发生日期区间与筛选区间采用明确的 overlap 或 fully_contained 规则，响应返回规则；不混用。
- 薪资只在同 kind、component、currency、period、tax_basis 的可比集合内统计；区间上下界分别保留，不能把区间中点当实际 offer。
- 如未来需要年化/换汇，增加汇率日期、来源与 normalization_version；归一化金额是派生数据，原始值不能覆盖。
- 所有分析只描述收录样本，样本来源变化、转载、缺失字段和非随机分享都会影响结论。

## 17. 索引、并发与一致性

### 17.1 索引是查询设计的一部分

| 访问路径 | 建议索引/执行方式 | 注意事项 |
| --- | --- | --- |
| 我的资料列表 | documents(workspace_id,created_at DESC,id DESC) 有效记录部分索引 | 关键词搜索另用经测试的全文/模糊索引 |
| 文档版本与证据 | versions(workspace_id,parent_id,version_no)，segments(workspace_id,document_version_id) | 使用版本唯一键，不扫描所有历史正文 |
| 面试条件筛选 | target_profile_versions(company_id,role_id,employment_kind) 结合 workspace 与真实查询 | 不建立包含全部筛选维度的超宽索引 |
| 轮次和提问聚合 | rounds(workspace_id,case_id)，occurrences(workspace_id,round_id)，active links 双向索引 | JOIN 前先限定有权访问范围并处理有效状态 |
| 个人收藏/复习 | user_question_states 的 owner+状态部分索引，review_tasks 的 owner+due_at | 查询须包含一致的部分条件 |
| 面试历史/消息 | sessions(workspace_id,owner_user_id,created_at DESC,id DESC)，items(session_id,sequence_no) | 使用稳定排序和游标分页 |
| 引用反向失效 | citations(evidence_workspace_id,evidence_chunk_id) | 删除不能靠全库扫描正文找引用 |
| 向量召回 | 每个有效 space 的固定维度、匹配算子 HNSW | 过滤后不足要补召回，权限定性由 RLS/服务端保证 |
| 待执行任务 | jobs 的 queued/available_at 部分索引 | 短事务领取、租约、fencing token |
| AI 用量与审计 | workspace+时间 B-tree，数据足够大且时间相关时评估 BRIN | 不提前为每个 JSON 键建立 GIN |

- PostgreSQL 不会自动为每个 FK 的引用端建立索引。对经常 JOIN、删除检查和反向追踪的 FK 明确建索引。
- 高选择性字段、数据规模与查询排序决定列顺序；必须用真实/代表性数据做 EXPLAIN ANALYZE，不能凭表设计保证性能。
- 大字段、JSONB 和向量不要盲目 INCLUDE 进 B-tree，避免索引膨胀。
- 前端可继续显示页码，但数据增长后采用 `(created_at,id)` 或 `(frequency,question_id)` 稳定游标；动态频次排序需要绑定统计快照，避免翻页漂移。

### 17.2 关键事务边界

| 事务 | 必须一起成功的写入 | 竞争处理 |
| --- | --- | --- |
| 首次导入 | document/version、import_request、job、event/outbox | 请求幂等键 + payload_hash |
| 人工确认 | 审核决定、面试/轮次/occurrence/link、当前版本、失效事件 | 锁/row_version 检查；与模型重跑竞争时拒绝覆盖 |
| 归并或拆分 | 旧链接关闭、新链接/规范指向、审核记录、统计/索引失效 | 按固定 ID 顺序锁定，检查无循环和范围 |
| 生成答案发布 | 完整版本/段落/引用、状态、current 指针 | 引用可见性终检；同上下文唯一系列 |
| 提交面试回答 | 幂等记录、答案版本、会话状态/序号、后续事件 | 锁定 session，校验当前 item 与客户端版本 |
| 结束面试 | 会话终止时间/原因、报告任务、事件/outbox | 与提交回答串行化，明确哪个先提交 |
| 画像更新 | 新状态/证据关联、旧 current 关闭 | owner+topic 锁或版本 CAS，防双 current |
| 发布撤回/删除 | 立即封禁读取、权限水位、清理任务/outbox | 先拒绝访问，再异步删除，不等待清理才撤权 |

事务不能跨越漫长 OCR 或模型网络调用。先登记运行，在事务外执行外部请求，最后以版本/幂等条件短事务落地结果。

### 17.3 数据库保证与服务端保证

数据库优先保证：主键、同空间所属关系、真实 FK、唯一活动记录、合法非空组合、数值区间、枚举状态集合。

服务端事务/必要约束触发器保证：跨空间读权限、状态转移、同一会话成员关系、图防循环、字段/引用文本范围、审批权限、量表所属及动态分数范围。

对象存储/基础设施保证：文件扫描、下载授权、KMS 主密钥、网络 SSRF 防护、模型请求超时与实际外部计费。不要声称一条 SQL CHECK 能覆盖这些边界。

### 17.4 分区和扩容策略

- 初期普通表 + 正确索引 + 受控连接池，不预先按用户或月份拆所有表。
- 增长最快的 ai_invocations、domain_events、audit_events 可以在数据与保留需求明确后按时间分区。迁移前量化写入速率、存储、查询窗口与清理成本。
- PostgreSQL 分区表的唯一键通常需要包含分区键；不能设计“按月分区却只以 id 全局唯一”然后仍假设原 FK/幂等约束有效。
- 需要跨分区稳定身份时可保留小型非分区身份/幂等登记表，或改为带时间键的复合 FK。采用哪种要在实施迁移前决定，不静默改变 API ID 语义。
- 向量规模增长优先调整索引、过滤和冷热分离；迁出独立向量服务时保留 chunk_id/space_id 与授权校验，业务模型不随引擎更换。
- 只读副本存在复制延迟，提交回答后的恢复与权限撤回不能随意读取落后副本；关键路径读取主库或明确的一致性水位。

## 18. 数据保留、删除与撤回

### 18.1 `deletion_requests` 与 `deletion_items`

`deletion_requests` 基类 `W + M`。字段：`requested_by:uuid`、`request_kind:text`、`status:text`、`reason:text?`、`requested_at:timestamptz`、`access_revoked_at:timestamptz?`、`live_data_completed_at:timestamptz?`、`backup_expiry_expected_at:timestamptz?`、`completed_at:timestamptz?`。

`deletion_items` 基类 `W + M`。字段：`deletion_request_id:uuid`、`item_kind:text`、`target_reference:jsonb`、`stage:text`、`status:text`、`attempt_count:int`、`last_error_code:text?`、`completed_at:timestamptz?`。

- request_kind：document、session、account、credential、license_revocation。执行前由授权服务解析成明确目标清单。
- target_reference 是删除作业的已校验定位，目标物理删除后仍需保留完成状态，因此不将它视为业务实体 FK 的替代。不得接受客户端提供的任意表名、文件路径或对象前缀。
- 目标必须位于所授权空间/存储范围。公共发布副本和其他受影响空间由独立发布撤回权限处理，不能沿私人链接直接删除公共整库。
- 核心对象的 deletion_request_id 在落地时建立 FK；这一治理模块启用前可先只使用 deleted_at，不能假装完整擦除已经实现。

### 18.2 生命周期矩阵

| 数据 | 默认生命周期方向 | 删除/撤回行为 |
| --- | --- | --- |
| 原始面经/技术材料/文件 | 仅在许可与用户保留范围内 | 立即撤权，清理内容与文件，保留必要无内容墓碑 |
| OCR、字幕、检索片段、向量 | 随源内容，属于派生数据 | 先不可检索，再清除，不能因可重建而忽略删除 |
| 标准题 | 有独立合法依据时可继续存在 | 解除失效来源；无依据且受撤回影响时标为待复核/撤回 |
| 答案、问答引用、分析快照 | 受输入权限与保留策略约束 | 反向标记失效/清除敏感派生内容，停止公共展示 |
| 用户笔记和真实回答 | 用户独立输入，默认私有 | 来源撤回不自动删除独立创作内容，但被复制的受限引文需单独处理 |
| 评分、报告、画像与综合建议 | 随其有效证据和用户保留策略 | 来源失效后作废或脱敏，画像重新计算 |
| 模型调用元数据 | 有限审计/成本分析窗口 | 清理可能识别用户的字段，不持久保留原始请求正文 |
| SSE 增量与调试日志 | 短期窗口 | 过期可清理；正式结果仍保存在领域表 |
| 审计/幂等/墓碑 | 最小必要窗口 | 保留非敏感事实，不能借此绕过个人内容删除 |
| 备份和 WAL | 备份策略规定的窗口 | 非即时擦除，记录预计过期并防止恢复后重新暴露 |

保留天数应作为部署配置/合规决策确定，而非在数据库设计阶段对用户承诺永久保留或立即完全清除。上线前必须决定并在产品中说明。

### 18.3 撤回传播顺序

1. 在事务中标记源对象不可读、递增访问水位并发布撤回事件，优先阻断新读取和新生成。
2. 沿真实 FK/引用索引找到片段、向量、答案引用、问答引用、评估输入、报告和画像。
3. 先让依赖结果不可用或明确失效，再执行异步重算、去引用、脱敏或物理清理。
4. 清理检查点、对象存储、缓存、任务 payload、错误日志和包含原文的快照，不只删除主表一行。
5. 记录各项完成/失败，有限重试并对无法完成的删除给出真实状态。
6. 恢复备份后重放最新撤回清单或按保留规则重新执行删除，避免已删除数据复活。

已经发送到外部模型或下载到客户端的内容不能靠数据库删除回收；需要在发送前确认数据边界，并依外部提供商政策处理后续保留问题。

### 18.4 发布/读取与撤回竞争

- 权限检查不仅发生在任务开始。模型调用前、答案发布前和向用户返回前都核对当前输入是否仍可读。
- 发布事务需要与相关权限/许可状态更新串行化，例如按固定顺序锁定所涉及的授权/源对象行；仅比较一个旧 snapshot 后继续写入不足以消除竞争窗口。
- 已经发出的网络请求可能无法撤回。数据库保证此后不继续新发布，并把失效结果隔离，不宣称可以消除已外发数据。
- 原始内容哈希也可能被字典攻击识别。私人文本 hash 不向公共接口公开，删除时根据用途清除或采用空间级受控 HMAC，而不是默认匿名可永久保留。

## 19. 典型需求扩展如何落地

| 未来变化 | 可复用的核心 | 推荐增量 | 避免的做法 |
| --- | --- | --- | --- |
| 增加 B 站视频来源 | documents/assets/segments/import jobs | 转写任务、字幕时间定位、许可记录 | 将视频塞进 document.raw_text 或模拟一个无来源答案 |
| 增加语音模拟面试 | sessions/items/answer versions/assets | 转写资产/任务、语音输入状态与时长字段 | 新造一套完全隔离的 audio_sessions 业务 |
| 增加岗位/知识标签 | classification_terms、版本化关联 | 新词条；确需多父关系时加边表 | 修改每张表添加 agent_tag/backend_tag 列 |
| 增加企业团队 | workspaces/memberships、owner 隔离 | 团队入口、角色策略、显式共享授权 | 默认将团队成员私人面试全部公开 |
| 用户一题多套答案 | answer_sets/versions/sections | 新 context_key/目标版本 | 用 answer1/answer2/answer3 列 |
| 更换 Embedding 模型 | spaces/chunks/index generations | 并存索引、回填、评测、切换 | 原地覆盖向量并沿用旧维度/模型标签 |
| 增加算法题判题 | question_kind=coding、会话作答版本 | test_cases、code_submissions、execution_runs（未来模块） | 在普通 API 进程中执行用户代码 |
| 新增评分维度/评分模型 | rubric/evaluation 版本 | 新量表、新运行及可比性校准 | 覆盖旧成绩或给用户表增加固定评分列 |
| 引入个性化学习计划 | review_tasks/knowledge_evidence | 计划系列与计划版本、排期策略版本 | 只保存 AI 一段文字而无关联题目/证据 |
| 加入简历或项目背景 | 目标与权限模型、资料版本机制 | 专门的 resume/profile 模块与许可边界 | 把整份简历塞入 users 或公共面经字段 |
| 支持真正的外部共享 | 目录发布和空间隔离 | 受限分享链接、有效期、撤销和访问审计 | 将私有对象的 scope 简单改成 public |
| 移到独立向量服务/分析仓库 | 稳定实体 ID 与内容版本 | 索引适配器、增量事件/CDC 与一致性检查 | 让远端向量 ID 成为题目/来源主键 |

上述未来模块只定义接入点，未承诺表结构已经定稿，不应为未知需求立即创建空表。

### 19.1 扩展字段的使用规则

- 核心业务字段满足任一条件就优先建列/关系表：频繁过滤、需要 FK、需要数值约束、参与统计、影响权限或事务。
- 使用 JSONB 的适当场景：版本化模型参数、Graph 配置、提取候选、筛选配置、评分量表描述、低频供应商额外元信息。
- 扩展以命名空间组织，例如 `extensions.vendor.example`，每个命名空间有 Schema 版本和大小限制。
- 当扩展字段进入高频查询，按“加正式列 -> 回填 -> 双写校验 -> 切换读取 -> 停止旧写入”迁移，不无限添加表达式索引掩盖模型问题。
- 不采用全局 `attributes(entity_type,entity_id,key,value)` 来承载全部薪资、经验和面试事实。

## 20. 与当前前端 DTO 的映射与演进

| 当前前端字段/行为 | 后端真实数据来源 | 兼容策略 |
| --- | --- | --- |
| Question.id | questions.id + display_code | UUID 为 API 身份；Q-101 仅显示/导入映射 |
| Question.title/topic/tags/difficulty | question_versions + question_topics + terms | 输出当前可读版本；单 topic 可作为 primary_topic 投影 |
| Question.summary/sections/pitfall/code | answer_sets + answer_versions + answer_sections | 列表取摘要，展开按需加载，返回答案版本/复核状态 |
| SourceDocument.text | document_versions + segments/assets | 返回授权正文或失效状态，不读取全部文件 |
| SourceDocument.company/role/experience | case/target 版本 | 一帖多轮时返回经历/轮次集合，旧摘要需明确是第一项或概览 |
| SourceDocument.questionIds | source links -> occurrences -> accepted canonical links | 作为去重标准题投影，不再是唯一真实关系 |
| SourceDocument.date | round version 中的真实面试日期 | 与发布/导入时间分开；不能简单映射为 created_at |
| SourceDocument.status | import/extraction/review/publication 的组合状态 | 可保留简洁 UI 标签，但响应提供细分处理状态 |
| StudyRecord.favorite/mastery/note | user_question_states + learning_notes | 自评不映射成画像分数；多笔记提供单独 API |
| AskRequest.selection | chat_contexts 的版本与选段位置 | 增加 context/source version，不只传一段脱离来源的文字 |
| InterviewSession.questionIds | interview_plan_items / interview_items | 已计划与已提问分别返回，动态追问不假装来自固定数组 |
| InterviewTurn.prompt/answer | interview_items + interview_answer_versions | 增加 item_kind、parent、answer_version 与 idempotency key |
| ModelConfig.name/model/baseUrl | model_configs + versions | 后续独立凭据写入接口；读取配置不返回 Key |
| load()/bootstrap | 当前用户概览 + 分页列表 | 不全库灌入浏览器，不依赖客户端过滤实现权限 |

API 变更应版本化或保留过渡 DTO，数据库不需要镜像每个组件结构。数据库 `snake_case` 与前端 `camelCase` 由序列化层明确映射。

### 20.1 前端演示数据迁移

- Mock 数据默认不自动进入生产库。用户明确选择导入本机记录时才执行导入流程，并显式标注 demo/用户内容。
- 旧 ID 为 `Q-101`、`DOC-001`、`LOCAL-...` 的记录使用一次导入批次内的映射表/受控暂存映射，不把它们当可信全局 UUID。
- 将一条 SourceDocument 转为 document/version；面试事实是否足够构成 case/round 需审核，不能为了兼容直接把每帖记为一场。
- 将固定数组 turns 转为 main item + answer version；没有追问证据不能补造追问，没有真实 AI 评分不能补造评价。
- 原有收藏、笔记和自评按明确映射迁移，失去关联的旧 ID 留待用户确认，不静默丢弃。
- 演示模型配置只能作为未验证草稿，不能迁移成“连接成功”或已有有效凭据。

## 21. 分阶段建表范围

以下是依赖顺序，不是要求一次创建本文全部表。核心一致性优先，可靠 AI 与画像模块随功能逐步接入。

### A：先实现手工数据与学习的骨架

- 身份/隔离：app_users、选定认证方式所需身份表、workspaces、workspace_memberships。
- 分类/目标：companies、company_aliases、classification_terms、target_profiles、target_profile_versions、compensation_items；target_profile_topics 随目标主题选择接入。
- 来源/证据：documents、document_versions、document_segments、real_interview_cases、real_interview_case_versions、real_interview_rounds、real_interview_round_versions、round_source_links。
- 标准题/审核：questions、question_versions、question_topics、question_occurrences、occurrence_question_links、review_decisions。
- 基础学习：user_question_states、learning_notes、study_events；答案可先人工录入，但仍使用 answer_sets、answer_versions、answer_sections 的版本模型。
- 上传文件启用时增加 assets/document_asset_links；纯文本最小切片可先不启用文件存储。

先实现一条纵向闭环，不意味着必须在第一天部署以上全部模块。迁移中只创建当前切片需要的表和外键；文档中指向后续模块的可空 FK 在相应模块落地时新增，不能引用尚未创建的表。

### B：可靠异步导入与 RAG 学习

- import_requests、extraction_runs、background_jobs、job_attempts、domain_events、event_outbox、必要的消费去重/幂等与审计。
- model_configs、model_config_versions、model_credentials、model_purpose_bindings、prompt_versions、workflow_versions、ai_runs、ai_invocations、按需 tool_calls。
- retrieval_chunks、embedding_spaces、chunk_embeddings、retrieval_indexes、retrieval_index_items。
- answer_citations、chat_threads、chat_contexts、chat_messages、chat_citations；检索评测时补齐 retrieval_runs/run_indexes/hits。
- 公开数据启用时必须落地 content_publications 和许可撤回路径；私人原型可以先不开放公开发布。

### C：模拟面试与可解释复盘

- interview_sessions、interview_plan_items、interview_items、interview_answers、interview_answer_versions、interview_hints 与受控检查点。
- rubric_versions、rubric_dimensions、evaluation_runs、evaluation_input_answers、evaluation_reference_answers、dimension_assessments、assessment_evidence。
- interview_reports、interview_report_versions、report_evaluation_links。
- review_tasks、knowledge_evidence、user_knowledge_states、knowledge_state_evidence；跨会话 AI 总结需要时再加入 learning_summaries/inputs。

### D：分析缓存、治理强化与新功能

- saved_views、question_relations、analysis_snapshots、analysis_summaries，按相应前端功能启用。
- deletion_requests/deletion_items 用于完整治理；真实用户资料对外上线前至少要具备已启用模块的有效删除和撤回，不可拖到规模变大才处理。
- 根据真实容量引入日志时间分区、只读副本、向量冷热分离和查询投影；不凭“未来可能很大”预先分库。

阶段命名与 `codex.md` 的产品阶段相关但不等同。这里描述数据库依赖，不改变用户“设计 -> 前端驱动接口 -> 后端实现”的开发顺序。

## 22. 迁移与需求变更规范

### 22.1 正式字段变更

1. 写明旧字段含义、目标含义、影响的 API/筛选/统计/版本和隐私范围。
2. 优先可加法迁移：新列先可空，或新关系表并存，不立即重命名/删除旧列。
3. 分批回填，记录失败和进度；校验空值、重复、外键与跨空间数据，不把 NULL 统一填成 0。
4. 必要时短期双写，比较新旧读取结果；为停止和回退准备明确的兼容窗口。
5. 完成 API 切换及数据验收后，再收紧 NOT NULL/CHECK/唯一约束和下线旧字段。
6. 删除字段、改主键、改变对象含义属于破坏性变化，需要确认、备份及经过演练的恢复方案。

Alembic 管理结构版本，数据回填可以是可恢复作业。并发创建索引和部分约束验证可能不适合放在普通事务迁移内，实施时明确锁影响和数据库限制。

### 22.2 状态与事件版本

- 新增状态先让读取端能容忍未知值并显示安全降级，再切换写入；不能让旧客户端把新状态默认为成功。
- domain_events、task payload、筛选、提示词、评分量表、检查点分别维护 schema_version，不能仅靠 Alembic 版本解释所有运行数据。
- 事件消费者升级要考虑在途旧事件；需要转换时有显式适配器和失败队列，不在解析异常时静默丢弃。
- 版本号表达内容/Schema 的不同维度，不能混用“第几次重试”“答案第几版”“数据库迁移号”。

### 22.3 数据库替换与模块外移

API、领域服务和数据访问层保持边界。迁出全文检索、对象存储或向量存储时，稳定业务 ID 与权威关系仍在 PostgreSQL，使用事件/CDC 同步可重建投影。

只有当实际负载证明单体无法满足时，才评估独立服务。跨服务事务、权限传播和删除补偿不是免费获得的扩展性。

## 23. 实施前待确认项

设计已给出保守默认值，以下事项在进入对应实现阶段时确认，不影响本次设计文件成立：

| 项目 | 当前建议 | 为什么需要确认 |
| --- | --- | --- |
| PostgreSQL / pgvector 具体版本 | 受维护版本、固定依赖、验证实际扩展能力 | 决定向量索引维度、扫描和迁移细节 |
| 登录方式 | 可替换身份表，个人空间先行 | 不提前假设短信、邮箱或第三方账号供应商 |
| 公共资料的上线范围 | 私有默认，目录发布显式审核 | 涉及采集、使用许可和撤回责任 |
| 中文全文检索 | 从小规模基线验证分词，再定方案 | 默认 tsvector 不等于高质量中文 BM25 |
| Embedding 模型与尺寸 | 单一固定 space 起步 | 影响向量成本、存储与 ANN 策略 |
| 面试断线/暂停/计时政策 | 服务端状态与计时，恢复需核对 | 影响会话状态转移和时间预算 |
| 模型凭据存储 | KMS 或信封加密，主密钥在数据库外 | 需要部署能力与密钥轮换策略 |
| 内容与日志保留期 | 分数据类型配置 | 不能以设计文档替代用户许可与法律判断 |
| 评分量表与算法 | 人工可解释基线先行 | 需要标注校验，不能把模型数字当真值 |
| 首次后端切片 | 私有文本导入、审核、标准题与手工答案 | 避免首次迁移启用全部扩展模块 |

## 24. 设计验收与未来测试清单

以下均为实现后的验收要求，不是本次已经执行的数据库测试。

### 24.1 结构与权限

- 尝试向 A 用户的会话写入 B 用户回答，FK/授权必须拒绝。
- 私人题引用公开答案和公开题引用私人答案分别验证权限；公共输出不得泄露私人证据。
- 将某个版本挂到错误父对象必须失败；将 NULL 的未知薪资/经验当作 0 的查询必须被测试捕获。
- 连接池复用同一连接服务不同用户时，不能继承上次的事务上下文。
- 非管理员不得修改 catalog 成员身份、直接读取凭据密文或通过引用关系枚举私人来源。

### 24.2 数据事实与统计

- 一帖三轮面试产生一份 document、一个 case、三个 identified rounds，分母为三轮，而不是一帖或六条问题。
- 两篇同轮转载归并到同一规范轮次后，某题覆盖只增加一次。
- 同一段文本提及两道不同意图问题可拆分，不因片段相同触发误去重。
- author_suggestion、uncertain 和 unspecified 不进入默认直接提问覆盖率。
- 修改当前岗位版本、词条标签或题干后，旧面试作答与评分仍可定位到原版本。
- 先分页再统计、按来源计数代替去重轮次等错误，必须有反例测试。

### 24.3 并发与恢复

- 同一导入/回答提交重复 10 次，只产生一个业务结果；同键不同正文返回冲突。
- 回答提交和结束会话并发，结果符合明确串行顺序，不出现已结束后追加未知回答。
- Worker 在外部调用后、业务提交前崩溃，恢复能确认已有结果，不宣称能够取消已发生的第三方计费。
- 旧租约 Worker 回写被 fencing token 拒绝；outbox 重复投递不重复创建报告。
- 两个重评任务并发不覆盖历史评估，两个画像重算只有一个 current 状态。

### 24.4 引用、删除与索引

- 字符选段包含中文与非 BMP 字符时，浏览器选段与后端定位一致。
- 同一解析器主动重跑生成新 parse_revision；同一任务重试不重复生成片段，旧答案引用仍指向原解析批次的证据。
- 换模型后新旧向量空间不混查；索引激活前覆盖校验失败会阻止切换。
- 用户撤回来源后，正在生成的答案不能再以旧权限发布；缓存和旧向量索引同样不可返回该内容。
- 删除一条作为唯一证据的评分后，画像能标为失效并重算为证据不足。
- 备份恢复后重新应用撤回/删除清单，不将旧数据无条件重新上线。

### 24.5 本次文档交付边界

已完成的是需求到实体、关系、版本、权限、索引和演进方案的设计整理。未执行 PostgreSQL 安装、建库、SQL/迁移、数据库性能测试或 RLS 实测。

以上为设计文档首次交付时的边界。用户随后授权建库后的实施状态见下节；不要从本文自动生成并执行全部未来模块。

### 24.6 2026-09-07 首版数据库实施状态

- 已在本机 PostgreSQL 18.3 的 `localhost:5432` 创建 UTF-8 数据库 `InterviewFlow`，启用 pgvector 0.8.5。
- `backend/migrations/versions/0001_foundation.py` 建立第 21 节 A 阶段的基础表（含文件资产，共 33 表）；`0002_retrieval.py` 增加 6 张检索/答案引用表；`0003_integrity.py` 增加类型/证据/不可变更新约束与外键查询索引。
- 当前 head 为 `0003_integrity`；共 39 张 app 业务表、116 个外键、146 个 CHECK、194 个索引。另有迁移版本表，`agent_runtime` 仅预留 Schema。
- 保留原设计目标但明确本次物理细化：occurrence 增加 document_version_id 以复合 FK 强制证据同源；未实现模块的 job/run/deletion 等关联字段暂不创建，后续随对应真实 FK 迁移增加。普通 FK 使用默认 NO ACTION，current-version FK 可延迟检查。
- 全部业务表启用并强制 RLS，当前不创建普通运行角色和授权策略，默认拒绝访问。超级用户仅用于迁移/验证，不能作为后续业务 API 身份；跨空间共享与成员授权尚未实现。
- 未选择生产 Embedding 模型/维度，不预建特定维度 HNSW；已验证 vector 存储、维度、来源哈希和距离运算，不等于检索召回/性能验收。
- 已运行 18 项真实 PostgreSQL 集成测试并全部通过，重复建库/upgrade 不覆盖已有结构，测试数据与临时角色均回滚。未执行业务接口、模型调用、完整删除治理、生产负载或恢复演练。
- 模拟面试、评分画像、后台任务、模型凭据、聊天、公开发布等后续模块尚未建表；按后续功能要求继续新增迁移，不能将本节理解为全量目标设计已实现。
- 操作命令、安全边界、依赖版本和具体实施限制集中于 [backend/DATABASE.md](backend/DATABASE.md)。无密码写入本文件或代码。

### 24.7 2026-09-16 私有文本资料切片（代码已实现，迁移待执行）

24.6 为历史快照。后续数据库历史记录已到0005、40张表；本轮新增0006，执行后为41张。尚未在真实实例执行0006，不将代码 head 当作实际数据库版本。

- `documents.is_demo boolean NOT NULL DEFAULT false`：演示/自编来源显式标记；旧数据默认false不代表经过真实性认证，未来统计仍需审核门槛。
- `documents.authorization_ack_at timestamptz NULL`：记录本轮用户授权确认；历史来源可为空，不能补造历史许可。
- `request_deduplications`：UUID主键、创建时间、workspace_id、owner_user_id、operation、client_request_id、payload_hash、document_id。唯一键为 `(workspace_id,owner_user_id,operation,client_request_id)`，文档使用复合FK确保同空间；operation目前限source.create/source.update。幂等不等于相同正文全局去重，也不会跨用户泄漏命中情况。
- 事务顺序为锁定个人空间、核对幂等记录、锁定文档/校验row_version、追加不可变版本、更新current_version与水位、记录幂等结果、提交。每次写入不包含外部模型请求；空间锁先换取清晰一致性，扩大并发前再测量和拆分。
- 认证通过随机会话token的摘要与数据库有效性查询确定身份。RLS不接受客户端user_id；运行角色与认证函数角色均非超级用户、不绕过RLS。认证函数拥有者不可登录、不向运行角色授予成员关系，固定search_path并撤销PUBLIC执行权限。
- 运行角色仅有本切片需要的表/列权限，不能直接读取身份凭据表或修改成员关系。窄函数仍信任后端做密码校验，不承诺应用凭据完全泄漏或SQL注入后的安全；SQL统一绑定参数。
- 逻辑删除后原文历史RLS不可读，文档墓碑元信息只对所属用户保留以支持重复删除；API不返回已删除资料。完整物理删除、派生清理、记录保留/清理任务仍未实现。
- 下一切片为抽取与人工审核，应新增经过评审的最小表权限，不恢复0004的宽泛成员写策略。真实多连接并发、连接池复用、RLS执行和升级迁移仍需验收。

### 24.8 2026-09-18 抽取与人工审核切片

0006已由用户报告本机执行成功。新增0007仅在隔离测试集群执行，本机用户库待升级；迁移后43张app表。0001—0006保持不变。

| 新实体/变更 | 物理职责与约束 |
| --- | --- |
| `model_configs` | 空间/所有者、模型标识、加密API Key/脱敏hint、启用/默认/软删除、row_version；每用户空间最多一个有效默认配置 |
| `extraction_jobs` | 绑定document与不可变version的复合FK、配置ID+版本/模型快照、请求UUID/hash、同意时间、提示词/Schema版本、状态/lease/attempts、模型原始结果/审核草稿/批准快照、usage与脱敏error |
| 13个领域表的 `extraction_job_id` | 可空同空间复合FK，不改历史记录；新发布保留来源，范围含岗位版本、经历/轮次、来源链接、片段、提问、标准题与审核 |
| 窄函数与受限Worker角色 | claim使用行锁/租约，finish核对状态/token/当前来源和配置；budget聚合包括已删除来源，避免额度逃逸 |

RLS来源链与领域发布策略见0007及 `docs/iteration-2-extraction.md`。审核草稿不是标准题；批准动作单事务生成既有领域表及不可变内容版本。原文改版后旧题隐藏，逻辑删除后原文/任务/本轮派生对象不可读，物理保留/备份清理仍未实现。

本轮未自动归并标准题、规范化公司词条、薪资范围或经验月数；分类原文及证据存在 `target_profile_versions.extensions`，原始面试时间在round版本notes。后续规范化应追加版本/迁移并保留证据，不将这些JSON字段误报为已可组合SQL筛选或可计算统计分母。

采用数据库持久化队列+Redis唤醒/轮询对账，不新增通用outbox或Celery表。每任务至多一次外部调用尝试，无自动重试；结果未知不承诺无重复计费，用户新任务才重试。并发/性能与真实远端效果仍需专项验收。

### 24.9 2026-09-19 目标化题库与多来源标准题

新增0008/0009前向迁移，head为0009，46张app表；用户库未由本轮升级，0001—0007不改写。

- `library_terms`：空间内公司/岗位词表，kind+去首尾空格名称唯一；不自动推断别名、不共享私人词表。唯一 `(workspace_id,kind,id)` 支持分类类型复合FK。
- `occurrence_classifications`：原始提问ID、version_no、company_id/role_id、employment/recruitment、理由/操作者/时间；追加版本，不覆盖原文。按提问存储，归并后不同来源仍能有不同公司/岗位/招聘属性。
- `question_changes`：题目、操作者、操作类型、UUID请求键、payload_hash、理由、前后快照；同空间请求键唯一，编辑/分类/归并持久化幂等。仅有效来源支持的当前题可访问历史。
- `question_versions.topic_labels text[]`：最多20个个人知识点标签，服务端单标签最多60字符，GIN索引；仍是用户标注，不等于全局知识图谱。
- 标准题/版本可见性从首次extraction_job绑定改为至少一条当前有效、已审核来源。原始提问、片段和领域原文版本继续按各自任务/原文控制。首个来源删除不隐藏仍有其他来源的归并题；最后一个来源失效才隐藏。
- 归并保留原始提问：撤销旧accepted关联并追加关联到目标标准题，标记旧标准题merged，事务内保存目标审计与水位；只人工确认相同题干，不自动语义归并，不声称场次去重。目标题干/知识点保留，暂不提供归并一键撤销。
- `extraction_jobs` 状态增加withdrawn和withdrawal_reason，撤回时追加review_decisions并提升访问/内容水位。原文保留，撤回不等于删除；来源可重新抽取。
- 筛选用同一条来源同时匹配分类条件；标准题去重后分页，计数/列表共享单条SQL快照。返回来源条数而非面试场次/问频。
- 0009把旧图片关联查询放入独立PL/pgSQL IF分支，避免通用查询计划在纯文本批次检查无关图片表权限，不扩大运行角色权限。

隔离升级测试包含0007已发布/原文改版/逻辑删除的合成旧数据，验证分类回填、可见性不复活、原文哈希不变和重复upgrade。细节见 `docs/iteration-3-library.md`。数值薪资/经验/日期规范化、跨来源场次归并、独立多连接并发性能仍未验收。

### 24.10 2026-09-19 技术参考资料与答案任务

新增0010—0012前向迁移，head为0012，49张app表。用户库不由本轮升级；0001—0009保持不变。

- `document_versions.reference_metadata`：来源说明/URL、格式、授权说明、技术及版本快照，JSON对象且随版本不可变；不是全局可信度认证。
- `document_segments`/`retrieval_chunks`：新增只适用于私人technical_reference的权限路径，要求片段无extraction_job_id；不扩大面经片段权限。检索仅当前有效文档版本，历史引用允许旧版本。
- `answer_generation_jobs`：空间/所有者/题目及版本、配置及版本、提示词/检索版本、请求键/hash/预览hash、同意时间、状态/租约/一次尝试、用量/脱敏错误。活动题目唯一索引，用户请求键唯一；API仅可取消，成功由受限Worker函数完成。
- `answer_job_sources`：任务允许的固定参考版本，三列复合FK指向实际document版本，插入时限定技术资料。
- `answer_job_evidence`：任务实际证据chunk/hash/ordinal/E1—E8标识/得分；复合FK绑定sources及chunk内容hash，触发器核对片段来源版本。
- `answer_versions`：增加generation_job_id、parent_version_id、revision_reason、coverage、client_request_id/request_hash；精确复合FK把生成任务与同一题目/版本绑定。原始生成版本按job唯一；修订请求键唯一。父版本同集合，正文和来源不可原地更新。
- `answer_citations`：复用段落与真实chunk关联；触发器拒绝任务证据范围外的引用，核验状态默认pending。人工采用不是verified；修订全部保守重置pending。
- 答案集合当前指针只由用户明确采用更新；生成草稿不自动替换当前答案。版本号包括已撤回/不可读版本，避免RLS隐藏历史造成编号重用。
- 来源更新标记历史答案过期但保留旧引用；任一固定参考文档移除、题目无有效来源或被归并时，答案正文及引用不再可读。任务不含原文/答案自由文本副本，元数据可供诊断。
- Worker无直接业务表权限；claim行锁/租约，finish空间锁→任务锁、令牌/依赖检查与原子发布。无付费自动重试；Redis唤醒可丢失。

验证：隔离集群空库迁移、含0009合成旧数据升级/原文与数量保留/重复upgrade；独立两个Worker连接竞争只有一次领取，重复finish拒绝。技术资料与答案生命周期/RLS在真实SQL测试覆盖。正式人工质量评测、向量检索、生产负载/恢复仍未完成。

### 24.11 2026-09-20 外部Embedding与固定检索预览

新增0013—0015，当前55张app表；0001—0012不变，未升级用户5432库。完整运行/API/生命周期说明见 `docs/iteration-4b-retrieval.md`，具体DDL以迁移为准。

- `embedding_configs`：UUID主键、workspace/owner、provider/model/embedding_space复合FK、密文和脱敏提示、enabled/deleted_at、row_version。与聊天配置分表；模型/空间不可通过普通配置编辑跨空间改写。
- `embedding_jobs`：UUID任务、文档/原文版本、配置ID/版本、空间/index代次、用户请求键及payload_hash、consent_at、状态/租约、用量/错误/时间与row_version。同文档最多一个活动任务；复合FK确保index与文档版本/空间一致。
- `embedding_job_items`：任务/文档版本/chunk/hash/ordinal/status/attempts；chunk正文由不可变检索片段引用，不写入任务快照。每个片段本任务最多一次模型尝试，只有已成功入库的同空间向量可复用。
- `retrieval_indexes`新增文档ID/版本复合FK，corpus_key为稳定文档ID。使用现有generation/state/space字段；分批完成后验证全量，再原子retire旧代次/activate新代次。当前以私有文档作用域精确cosine扫描，不引入ANN。
- `retrieval_previews`：题目/版本、用户幂等键/hash、requested/effective策略与降级原因、配置版本/空间、技术约束、查询词项、租约/一次尝试、期限、证据hash和字符数。关键词无配置/无外发同意；远程策略要求完整配置和同意时间，不能半空。
- `retrieval_preview_sources`：固定参考版本及可空index代次；触发器约束索引属于对应资料版本/空间；只允许技术参考资料。`retrieval_preview_evidence`：chunk/hash、资料版本、E1—E8标签/顺序/得分，不存全文副本。
- `answer_generation_jobs.retrieval_preview_id`可空，四列FK固定同空间同题同版本。生成前验证未过期、依赖可见、hash与model配置版本；来源和证据触发器拒绝与预览不一致的清单。旧答案任务不回填虚假预览。
- API角色不能直接写向量/激活索引；Worker通过窄函数读取领取输入与写结果。新增6表全部FORCE RLS；删除或撤销依赖后证据不可读，任务元数据用于诊断，不向API返回向量数值。
- 过期预览不能用于新生成，但不是自动物理删除；已绑定答案的快照保留。无自动清理/物理向量删除任务，清理设计与保留限制见4B文档。凭据删除清空密文，已成功建立的向量并非凭据子资源，不自动删除。

验证：134后端测试（含77真实SQL）、42前端测试、空库迁移、带0012合成数据前向升级与重复upgrade、独立双连接领取/重复完成拒绝。默认评测跑真实关键词SQL；没有真实提供商向量或答案质量指标。云端模型别名没有可固定权重revision，后续版本漂移需新建空间，不承诺自动检测。

### 24.12 2026-09-29 用户自定义 OpenAI 兼容端点

0016在不改已执行迁移的前提下为`model_configs`和`embedding_configs`增加`base_url`，为Embedding配置增加实际`dimensions`和`request_dimensions`；历史固定端点记录通过迁移默认值保留。聊天配置可改名称/地址/模型/Key，版本号使既有待执行任务失效；Embedding配置的地址、模型、维度、请求方式在创建后不可原地改变，需新建配置和重新索引。`embedding_spaces`按规范化端点、模型、维度和参数方式生成独立标识，同维数的其他模型也不能混用；数据库复合外键约束配置与空间的模型及维度匹配。目录按所属用户过滤新空间。

Worker窄领取函数附加对应URL/维度/请求方式；检索向量维度由空间元数据校验，不再固定1024。URL仅允许公网HTTPS标准端口和有限路径；实际请求解析全部DNS结果并固定到已校验IP，同时保留原域名用于Host/SNI/证书验证、禁用代理和跳转。客户端仍须明确同意每次外发/费用，模型Key以既有密文存储。服务别名指向不同权重无法自动检测；Embedding资料与查询可能在提供商权重漂移时不兼容，须人为新建空间并重建。尚未实际调用第三方或升级用户5432数据库；参见`backend/README.md`第12节。

### 24.13 2026-10-01 实施补充：0017 图片面经导入

以下是实际0017迁移增量，不代表其他规划实体已经建表。共58张app表；详细流程与边界见 `docs/iteration-5-image-imports.md`。

| 实体 | 实际增量与约束 |
| --- | --- |
| model_configs | purpose=chat/vision、json_mode能力；默认唯一键按空间/所有者/用途，已有配置默认chat；用途不可原地转换 |
| assets | display_key、client_request_id、storage_cleared_at；原图/重编码副本本地私有存储，上传幂等唯一空间/所有者/请求ID；哈希去重仅当前个人范围 |
| image_imports | 来源标题/补充文字/模式/演示/两种配置及row_version快照/同意时间/请求哈希/状态/资料和抽取任务关联/警告/删除/CAS |
| image_import_items | 同空间外键连接导入与资产，有序0—9；图ID和ordinal各自在任务内唯一；状态/尝试次数0—3/租约/错误 |
| image_recognition_results | 不可变追加批次，图ID+attempt唯一；正文/警告/usage/error/model/prompt/schema/时间；不覆盖成功批次 |
| document_asset_links / document_segments | 复用原表保存图片顺序及转录Unicode区间/page_no；证据可回到原图，不编造bbox；更正转录产生版本并保留图片关联 |
| extraction_jobs | review_origin=manual/automatic、automatic_at；自动发布不创建伪人工审计；用户显式核对追加review_decisions后改变展示标记 |

API/Worker运行角色不变。新表全部ENABLE/FORCE RLS；Worker只执行领取/完成/发布/清理等窄函数，无业务表/凭据直接读取权限。NOLOGIN执行者持所需表列授权。自动发布事务与模型尝试分开，失败保留模型结果；删除关闭读取并清理文件，清理失败由Worker对账重试。自动发布只供个人题库，未来统计必须显式处理人工核对来源。

### 24.14 2026-10-02 实施补充：0018 文字模拟面试

实际新增24张app表，总82表；复用target_profiles/session_target及不可变target_profile_versions，不建长期画像。框架版本与流程/保留规则见 `docs/iteration-6-interview-agent.md`。

| 表组 | 内容与约束 |
| --- | --- |
| interview_sessions | owner/workspace、目标版本、受控settings、训练/模拟、状态/CAS、workflow/rubric/policy版本、线程、当前item、计数器、配置版本、同意、费用调用上限/重试、完成截止与报告独立状态；私人幂等唯一；当前题同session FK |
| interview_candidates / interview_candidate_sources | 冻结标准题/题干版本、顺序，同来源occurrence/document/version/classification/review_origin；题目不重复；真实复合FK；通过动态依赖函数检查可用性 |
| interview_reference_sources | 冻结所选技术资料版本与可空同空间index；修改资料不把新正文混入旧会话 |
| interview_plan_items / interview_items | 限定候选、ordinal/depth/reason/覆盖状态；已问主问题/追问、parent/root、plan/question/version、prompt/hash、状态与step_key；同会话关系、单步骤唯一 |
| interview_answers / interview_answer_versions / interview_answer_drafts | 正式容器+不可变正文/submission_key/hash/version；current_version复合FK延迟检查；item唯一正式回答；短期草稿7天及独立CAS，正式提交原子清草稿 |
| interview_commands / interview_runs | 固定动作、会话seq/请求key/hash/接受回答；interview/report各一个run，队列/租约/epoch，running的session部分唯一；所有写者session先锁 |
| interview_invocations | step/inputhash/attempt/retry_revision、kind/model快照、execution_token、started/succeeded/failed/outcome_unknown、usage/result；外部调用结果先于领域发布，未知不自动重发 |
| interview_evidence_bundles / interview_evidence_chunks | 每item唯一检索快照、实际策略/降级原因/version/hash；≤8片/12000字符，chunk/version/label/ordinal/score；固定后不重召回，向量维度与空间检查 |
| interview_evaluations / interview_assessments | item/回答版本/调用/bundle/rubric关联，唯一item评价，有限动作/追问；五维状态/0–4/理由/不确定性；非scored分数必须NULL |
| interview_assessment_evidence / interview_assessment_references | 回答Unicode code point左闭右开引文或omission；quote与冻结正文再次SQL核验；独立固定chunk依据与唯一引用 |
| interview_reports / interview_report_evaluations | 不可变报告版本、session截止/事实摘要/模型建议/调用/hash；固定评价集合；事实报告可无模型结果，失败与session完成分离 |
| interview_events / interview_tool_calls | 单调seq事实事件；工具名/操作/inputhash/run审计，不复制提示、回答或明文Key |
| interview_checkpoints / interview_checkpoint_writes | 官方saver契约的typed全snapshot、parent/namespace/checkpoint、metadata与task/channel/index/pending writes；单记录≤256KiB，thread/workspace唯一与租约限定，禁止pickle |

新表全部ENABLE/FORCE RLS。API身份来自有效Cookie摘要；模拟模式的评价/参考片段在结束前受数据库策略隐藏，训练按主问题组完成开放。Worker无直接新表SELECT，通过NOLOGIN执行者的窄函数领取、读取、检索、保存调用、执行有限转换与检查点；不授予任意SQL、通用Graph线程或DDL权。

租约3分钟、generation/report epoch和token共同限制发布，暂停/结束/新命令会撤销旧执行。late invocation仅原token归档；恢复复用成功结果，不重收费。终态检查点/释放失败可重新领取，但终态只能done/read/checkpoint。报告领取、外发和发布前重核评价题目与资料依赖。仅当前item允许检索、Embedding和评价步骤。

删除先墓碑，后台按FK顺序清除关联正文/证据/报告/checkpoint和本会话专用目标版本；session目标FK可空仅用于已删除墓碑。保留最小run/调用用量/工具哈希，不承诺备份或供应商数据即时擦除。正常草稿7天、已结束Graph数据30天；清理依赖现有答案Worker。

### 24.15 2026-10-03 实施补充：0019/0020 学习中心7A

代码与本机用户InterviewFlow均为0020、86张app表。新增4表，复用3张学习基础表；不建长期知识画像或聊天表。流程、测试与备份恢复事实见 `docs/iteration-7-learning.md`，具体DDL以已部署迁移为准，禁止原地改写0019/0020。

| 实体 | 实际字段、关系与约束 |
| --- | --- |
| workspaces | learning_revision、next_learning_event_seq；写学习事实在空间锁内递增；0019回填触发现有row_version/updated_at更新，不改变旧业务字段 |
| user_question_states | 增self_assessment_question_version_id及同题版本FK；现有收藏、自评、最后学习时间保持独立语义，首次无行时API投影row_version=0 |
| learning_notes | 增question_version_id、note_kind=question/answer、同题版本FK与owner复合唯一；正文最多8000字符，每题50条/每用户2000条；答案锚点绑定实际可读版本，删除清正文/墓碑 |
| study_events | 增题干版本、单调event_sequence、review_task/attempt/note ID及复合FK；旧事件按received_at/id确定性排序，不补造旧题干版本；事件不存笔记或回忆正文副本 |
| review_tasks | owner/空间/题目版本、status、due_at、auto_continue、origin、scheduler_version、independent_streak/interval、timezone/local_date/reason、source/completed_event及parent_task；同题pending/paused部分唯一，parent唯一，状态与完成/取消时间一致 |
| review_attempts | 同owner同题任务复合FK、task_row_version、冻结题目/答案版本、首次展示时间、active/completed/abandoned、24小时expires_at、完成事件；每任务一个活动attempt；答案同题同空间FK，写函数验证同题干版本；0020补充任务parent同题FK |
| learning_commands | 固定operation、UUID请求键、输入hash、题目/note/task/attempt/event ID；同owner请求键唯一，回执不复制正文；0020增加整批interview_reviews回执，改输入复用同键拒绝 |
| learning_interview_links | 同owner任务、session/item/可空assessment的真实复合FK；NULLS NOT DISTINCT唯一来源；每任务最多10条，删除面试在墓碑事务解除链接 |

API只有受RLS控制的读取与固定学习函数执行权；七张学习表ENABLE/FORCE RLS，Worker无新表直接读写权。NOLOGIN执行者检查有效Cookie身份、空间、所有者、当前题目/答案可读性与版本。完成、事件和唯一续排在一个事务；暂停/改期/重新安排使旧attempt不可提交。0019→0020前向修复空值、来源ID、完成约束与服务器时区排期，不增加表。

题目归并预览包含学习revision，归并同事务迁移通用笔记/状态/活动任务与追加事件；保留目标题已有自评/暂停状态，旧答案锚点需明确确认。最后来源失效后隐藏正文，专用函数仍能清除不可读关联；有其他有效来源时保持独立学习。

排期生产实现为事务内SQL，Python规则作为测试基线。自报独立且明确无提示连续次数对应1/3/7/14/30天，其他结果归零安排1天；用户时区当地09:00，服务端时间判定。回忆文本仅页面内存，数据库只保存结果/提示/是否展示参考等事实，不能据此推断技术正确率。

助手先备份完整解码后升级用户库。0019仅workspace版本/更新时间变化，已独立恢复真实归档并核验82表业务内容；0019→0020全部86表原列摘要一致。独立空库迁移/重复、203后端全套、29定向及双连接验证通过。完整账号擦除、笔记修订正文历史、通知与7B—7D仍是规划。

### 24.16 2026-10-04 实施补充：0021选词学习助手

新增study_threads/messages/previews/evidence/jobs/message_citations/commands七表，共93表；learning_notes新增source_study_message_id及linked/independent来源模式。线程固定题目/答案版本、段落、Unicode码点和原文hash；有限历史与固定证据由服务端构建，用户逐次确认外发。

同owner/空间/题目复合FK、命令键唯一、每线程活动任务唯一、正式助手消息/初始导出笔记唯一；API只窄写函数，Worker只任务函数，全表ENABLE/FORCE RLS。模型结果先持久化再发布，未知不自动收费重发；撤回/删除清正文及linked笔记，独立笔记保留。保守失效范围与限额见[实际实现](docs/iteration-7b-study-assistant.md)。

0021已备份核验后部署到5432，原86表原列摘要不变；以后修复追加revision，不改已部署迁移。真正流式、全站聊天及长期画像继续后置。

### 24.17 2026-10-15 实施补充：0022录入模型设置

model_configs用途约束扩展为chat/vision/answer，已有按owner、空间、purpose的默认唯一索引继续适用。新增recognition_mode，默认multimodal；仅vision允许paddleocr/mistral_ocr。API仅增加该列UPDATE权；Worker仍通过窄函数领取配置和记录结果，不新增凭据表直接读权。识别结果prompt_version显式区分三种协议，旧记录不改写。总表数93。

参考答案页面自动采用默认answer配置；旧chat API与任务兼容。统一录入复用sources/image_imports，文字为必需数据与可选附件的组合，不另造平行实体。模拟面试经验单位为前端输入方式，数据仍存整月0—600，空值与0保持区别。

隔离0021→0022备份完整解码、旧93表原列内容核验和SQL测试通过；**2026-10-16助手已先备份完整解码核验再升级业务5432至0022并重复验证**，原93表原列内容不变、RLS/约束/窄Worker权限与原API/Worker账号及实际应用启动健康检查通过。0022已部署，后续不得改写该revision。具体协议、输入限制及未验证供应商边界见[实施说明](docs/iteration-8-import-model-experience.md)。


### 24.18 2026-10-16 实施补充：0023供应商无关通用OCR

新增 `recognition_mode=openai_ocr` 和 `ocr_prompt`。通用OCR使用OpenAI兼容的 `/chat/completions` 图片输入，供应商基础URL、模型ID、Key和识别指令由用户配置；不读取供应商域名、模型名称或平台专属字段，不为硅基流动建立特殊分支。响应按纯文本/Markdown接收，再进入既有人工核对和聊天整理流程。0022保留的精确协议继续兼容已有配置，通用新配置优先使用该协议。

0023不新增表，保留RLS、窄Worker函数和密钥边界；`claim_image_recognition`冻结识别指令，`finish_image_recognition`记录 `openai-ocr-v1`。业务库已于2026-10-16先备份完整解码核验后从0022升级并重复执行到0023，93张表原有列内容一致，API/Worker和健康检查通过。

### 24.19 2026-10-29 实施补充：0024学习流式进度与0025默认Embedding

0024为 `study_jobs` 增加有界临时输出列、Worker租约限定的进度写函数、owner受限读取函数及终态清理触发器；不新增表、不授予Worker学习消息正文直读权。前端使用SSE订阅活动任务，断开连接不取消模型任务。

0025为 `embedding_configs` 增加默认标记、默认必须启用的约束、空间/owner唯一默认索引及最小列更新授权。两次迁移均不新增业务表，业务库仍为93表。

2026-10-29业务库已从0023升级至0025并重复执行。迁移前归档 `.local-backups/InterviewFlow-before-0025-20261029-231744.dump`，SHA-256 `bee62364b39405e6fe84a3c19309c239257bbac800ec9e0572c08d6e3d3e347b`；前后93表原有列行数及内容摘要一致，RLS全部ENABLE/FORCE、未验证约束为0。未恢复演练；迁移后API/Worker未由该轮重启或健康检查。
