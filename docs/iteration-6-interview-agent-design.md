# 文字模拟面试 Agent v1：需求与实现设计

设计日期：2026-10-01，基于当时0017代码检查。2026-10-02更新：用户随后授权编码，6A/6B/6C已实施，代码与本机用户库均已升级0018；实际文件、接口差异、验证与未实现边界以 [实现说明](iteration-6-interview-agent.md)、根codex.md及本机运行配置为准。本文保留原设计目标与草案，不将全部条目视为已实现；未调用真实付费模型。

## 1. 本轮目标与范围

交付目标：用户使用自己的题库和模型配置，完成一次目标明确、可暂停恢复、追问有上限的文字面试；结束后得到能追溯到本人回答和技术资料的单次复盘。

产品主路径：

导入面经 → 审核/核对 → 个人题库 → 设置目标 → 确认覆盖计划 → 文字面试 → 单次复盘 → 回到相关题目学习。

| 能力 | v1范围 | 后续范围 |
| --- | --- | --- |
| 面试形式 | 中文文字；训练模式/模拟模式 | 语音、视频、跨语言 |
| 目标 | 岗位、公司、招聘/实习属性、经验要求、重点知识点、可选职责描述与薪资上下文 | 简历解析、JD自动解析、长期目标管理 |
| 选题 | 私人题库内确定性筛选；模型有限规划；标准题主问题与动态追问 | 新主问题生成、题库语义召回、跨面试个性化选题 |
| 追问 | 每道主问题最多2次，整体预算控制 | 更复杂自适应策略、用户请求AI提示 |
| 评价 | 有版本的量表、回答证据、资料引用、允许不评分 | 校准后的综合分数、人工重评分、长期画像 |
| 可靠性 | 正式作答持久化、短期草稿、幂等、检查点、重启恢复、主动结束、删除 | 跨设备协同编辑、复杂工作流迁移 |
| 复盘 | 单次报告、逐题证据、回题库链接 | 收藏/复习列表、跨次画像与学习计划 |
| UI更新 | 正式内容发布后显示；状态轮询 | 提交事件SSE、供应商Token流 |

算法/代码题只允许输入文本或代码并讨论思路，不执行用户代码。没有运行测试时只能评价可观察的思路和代码，不能宣称通过全部测试或证明算法正确。

v1不自动采集网站，不新增OSS/OCR，不把面试对话写成真实面经，不公开其他用户的题库。选词问答、收藏笔记和复习事件作为紧随其后的独立切片，不阻塞本轮面试主路径。

## 2. 已核实的基础与需要补充的能力

| 当前代码 | 可复用部分 | 实施时注意 |
| --- | --- | --- |
| `backend/services/library.py`、`library_schema.py` | 公司/岗位/招聘属性/题型/标签/来源组合筛选，题目版本与多来源 | 组合来源条件必须命中同一occurrence；现有list固定每页20条，不能直接当作全部候选 |
| `services/retrieval.py`、`retrieval_previews.py` | 技术参考资料的关键词候选、融合排序、固定证据与空间检查 | 当前向量检索针对参考资料，不是面经题库语义检索；当前预览固定单题、30分钟，不能直接支撑多小时会话 |
| `services/answers.py`、`answer_schema.py` | 版本化答案、资料引用、依赖失效 | 已采用的AI答案仍不是经过事实核验的标准答案 |
| `model_gateway.py`、`openai_compatible.py` | 用户密文Key、公网HTTPS兼容端点、DNS校验/固定IP、结构化响应 | 当前非流式，普通输出上限固定6000；面试需要有界参数扩展，不能绕过网络适配直接用SDK |
| `answer_worker.py`、`task_signal.py` | PG持久任务、数据库外模型请求、Redis提示 | Worker无直接业务表读写；TaskSignal当前只有3种purpose，需要新增interview提示并轮询对账 |
| `app_db.py`、现有迁移 | Cookie身份、RLS、NOLOGIN函数执行者、前向迁移 | 当前head0017；新迁移必须保留0017以前文件和原有权限边界 |
| `target_profiles`、`target_profile_versions` | 冻结面试目标、经验/月数、职责原文 | 既有company_id/role_id指向全局表，不能写入私人library_terms的ID |
| `0001_foundation`中的学习表 | user_question_states、learning_notes、study_events已建表 | 尚无live学习业务；review_tasks等仅设计，不能声称已存在 |
| `frontend/src/views/InterviewsView.vue` | Mock版视觉布局和部分操作表达 | 使用fixtures/Mock store，不能直接作为真实会话数据源 |
| `frontend/src/router/index.ts` | 已有模拟面试导航入口 | live当前为FeaturePendingView，必须接真实接口 |

LangGraph尚未在运行依赖中声明，面试会话、评价、报告和检查点模块尚未落地。表名与现存表以迁移为准，不根据SQL文档一次创建所有未来模块。

## 3. 用户需求和操作流程

### 3.1 入口与创建

入口一：模拟面试记录页 → 新建。

入口二：题库当前筛选 → 按当前范围练习；携带筛选条件，不携带客户端认定的“允许题目全集”。

入口三：题目详情 → 专项练习；主问题上限自动限制为该题，不为填满6题重复同题。

创建页面分为目标、题目范围、评价资料、模式与预算、模型确认五组：

| 输入 | 语义与处理 |
| --- | --- |
| 目标岗位 | 用私人岗位词表选择，也允许填写新岗位描述；自由文本不自动等同某个词表ID |
| 目标公司 | 可选；严格公司范围和“只作为背景”分开；背景公司不让通用题变成该公司真实题 |
| 实习/招聘 | internship/regular/unknown，campus/social/unknown；“不限筛选”与“资料未知”不是同一值 |
| 经验 | 岗位要求与用户自述经验分开；月数区间/不限/未知；当前面经未全面规范化，v1不提供经验硬过滤 |
| 薪资 | 可选原文及明确币种/周期的数值；只作弱背景，不转成难度等级，不猜年包 |
| 岗位职责 | 可选，最多2000字符；当作用户目标文本，不作为技术权威资料 |
| 重点知识点 | 从当前题库topic_labels选择，最多8项；v1不伪造已经完整建立的统一知识体系 |
| 题目范围 | 继承当前筛选/本人全题库/单题；可显式纳入演示来源或未经人工核对的自动结果 |
| 技术参考范围 | 用户选择最多10份可读资料；无资料允许练习，但技术正确性评价可能不评分 |
| 模式 | training：本次主问题及追问结束后看反馈；simulation：所有评价结束后统一看 |
| 数量与时长 | 默认6道，允许1–10道；默认30分钟目标时长，仅提醒，不自动截断输入 |
| 聊天模型 | 从现有purpose=chat的配置选择；无模型时打开右上角同一个模型设置弹窗 |
| 检索 | 默认关键词，不要求Embedding；混合检索为可选，按所选资料当前索引状态显示可用性 |

保存草稿会话不调用模型。“生成覆盖计划”才确认并授权外发：目标、有限候选题、后续本人正式回答、所选资料片段及有限本次历史将发送给明确的聊天供应商。若选混合检索，另说明题干/追问等查询会发送给所选Embedding供应商，不默认向Embedding发送用户回答。

同意绑定模型ID和row_version、参考范围版本、检索模式、预算与policy_version；使用“本次面试范围内同意”，避免每题重复弹窗，同时不能将同意扩大到全部历史或新增供应商。更换配置/扩大资料范围后要重新确认。

### 3.2 计划确认

系统先返回可用标准题数量、匹配来源数量、是否含自动/演示来源，以及当前可用资料情况。匹配来源数量不等于独立面试场次，不展示真实出题概率。

模型在受限候选题中制定知识点覆盖顺序和建议提问深度。模拟模式只展示知识点与深度，不提前泄露完整题干；训练模式可查看计划题目。

候选少于请求数量：提示实际最多可练几道，用户选择减少数量或重新设置范围。严格范围为空：不自动扩库、不让模型补造真实题。

计划生成失败可采用明确标记的规则计划，不消耗额外模型调用。有效候选不足与模型格式错误分别显示，不混用同一个“系统失败”提示。

确认计划后目标/模式/预算/来源策略冻结；修改这些内容需回到准备阶段产生新计划版本，已开始会话不能悄悄替换目标。

### 3.3 作答与追问

每次只存在一个允许提交的当前item。面试页展示当前问题、主问题进度、已有问答、提交状态和暂停/结束按钮。

正式作答允许1–8000个Unicode字符；纯空白不算作答。用户“不知道”可以正式提交；“跳过”是独立动作，不生成假的空答案或0分。

回答先持久化，API返回提交ID，再排队评价。前端即使未收到成功响应，使用原幂等键重试，不能重新创建回答或模型任务。

模型基于当前题、当前回答、有限本主问题历史和固定技术证据评价，建议：

- follow_up：针对一个具体遗漏、模糊点或取舍提出一条追问；
- next_question：当前主问题结束，换到未覆盖计划项；
- finish：建议结束，由程序检查预算和状态；
- insufficient_evidence：技术评价证据不足；流程仍可选择下一题。

程序最终决定动作。v1不提供无限自由聊天、“继续”文字命令解析或模型任意工具循环。

跳过主问题后不追问该题；跳过追问结束当前主问题。跳过不计为“已掌握”或技术错误，报告明确列出未评价项。

训练模式在一组主问题及其追问结束后显示反馈，避免第一答立即展示完整答案后再追问同题。模拟模式隐藏分数、评价、引用和未问计划题直到结束；API也执行该规则，不能仅前端折叠。

### 3.4 暂停、恢复、结束与删除

- 显式暂停：停止后续发布和外发；当前已发送供应商的请求可能继续执行。界面说明状态，不承诺撤销计费。
- 浏览器离开/断网：不自动创建新会话，也不自动提交草稿；已提交这一答最多处理到下一道已发布问题，然后等待用户。v1目标时长不作强制截止。
- 刷新/重启：从后端读会话、已提交问答、当前item和已确认草稿；不能根据浏览器聊天数组猜当前轮次。
- 提前结束：确认后冻结输入集合，停止再提问；保留已提交回答，可得到部分报告。未提交草稿不进入评价。
- 没有任何正式回答：结束后展示事实摘要与“未形成评价”，不为了生成报告调用模型。
- 删除会话：立即收回问答、草稿、报告、事件、Graph状态的用户访问和外发权，再执行检查点/正文清理；不承诺清除供应商副本或全部历史备份。

## 4. 选题、深度与工具设计

### 4.1 候选题是数据库授权后的集合

复用题库查询的同来源过滤语义，增加独立的候选查询函数；不要通过接口分页20条做全量计划，也不要开放任意SQL工具。

候选规则：

1. 本人空间、标准题有效、有有效匹配来源；v1不使用公共目录。
2. 默认非演示、directly_asked、存在符合筛选的人工审核/核对来源。用户明确勾选后才扩大到自动未核对或其他来源类型。
3. 标准题ID去重，同一题多来源不提高被选次数；不声称精确ID去重能解决语义重复。
4. 按topic/kind覆盖和稳定ID顺序确定性抽样，返回匹配总数与进入计划的候选数。
5. 候选窗口最多40题、候选摘要正文合计最多16000字符；受限窗口必须可见并记录策略，不静默截断单个题干；过长题可降低窗口数量。
6. 固定question_version、匹配occurrence、classification_version、document_version及review_origin。生成前、实际出题前、发布结果前重新检查可见性和版本。

模型只能选择这些ID；非法ID、重复选择、缺失计划项、长度越界均拒绝。规则回退在相同授权候选集合内按覆盖和稳定顺序选题，不额外收费。

v1题库选题用SQL；关键词/向量/混合检索服务技术评价证据。以后为标准题建立独立索引再增加题库语义选题，不能把技术资料chunk当成标准题。

### 4.2 深度与追问

题目当前没有可靠统一难度标注；存储的是“本次建议考察深度”，不是题库客观难度。

初始深度分为基础解释、原理展开、工程取舍。岗位职责/要求经验影响目标深度，用户实际经验仅用于个性化表达；薪资不作为决定项。

追问只处理一个考点，与原题及回答关联。可利用用户回答中的模糊表述定位追问；事实性追问涉及技术断言时需引用技术证据，否则只能作中性澄清，不能先假设用户错误。

允许每次最多调整一个深度档，不根据一答立即认定能力等级。未形成可用评价时不据此提升难度。最多2次追问，主问题+追问合计次数有独立硬限制。

简单去重：主问题question_id不重复，追问规范化文本哈希不重复。语义重复作为人工评测项，不伪造已解决。

### 4.3 Graph中的窄工具

| 工具/服务 | 输入 | 输出与限制 |
| --- | --- | --- |
| search_questions | 服务端会话ID、允许的topic/kind与limit | 只返回冻结范围内可用候选；模型不能传user_id/任意过滤SQL |
| get_target | 会话ID | 本次冻结目标，不读取简历或所有历史 |
| retrieve_reference | 当前题/追问ID、查询版本、会话绑定的资料范围 | 固定片段ID、版本、引用标签、实际策略/降级原因 |
| get_session_progress | 会话ID | 已问ID、覆盖、剩余轮数/预算，无Key |
| load_current_answer | 当前item/answer_version | 仅本次允许评估的已提交回答 |

这些工具由Graph按流程调用，不要求供应商原生function calling。模型使用受约束JSON输出建议，程序执行服务；这让支持OpenAI兼容聊天但没有工具调用能力的模型也能参与。

所有写状态动作由服务端窄函数完成，工具输出和用户回答均为不可信数据。保存可展示的selection_reason，不保存隐藏思维链。

## 5. Graph、业务状态与执行模型

### 5.1 两个相互关联的工作流

面试Graph负责计划、等待用户、逐答评价、有限追问、结束；报告Graph负责已冻结会话的汇总。报告失败不能把已结束面试重新变成进行中。

```mermaid
flowchart TD
    A[校验目标与同意] --> B[SQL冻结候选]
    B --> C[模型规划或规则计划]
    C --> D[保存计划]
    D --> E[interrupt 等待确认]
    E --> F[选择与发布主问题]
    F --> G[interrupt 等待作答]
    G --> H[读取已提交回答或跳过命令]
    H --> I[固定技术证据]
    I --> J[评价与动作建议]
    J --> K[校验并持久化]
    K --> L{程序决定}
    L -->|允许追问| M[保存并发布追问]
    M --> G
    L -->|换题| F
    L -->|结束| N[结束会话并冻结报告输入]
    N --> O[排队报告Graph]
    O --> P[确定性统计与AI汇总]
    P --> Q[发布报告或事实摘要]
```

实际有主问题答完、无技术资料、跳过、超预算、暂停、取消等条件分支；图只表达主路径。每个节点边界明确输入版本和幂等业务键。

### 5.2 业务状态

会话状态建议：draft、preparing、awaiting_confirmation、waiting_user、processing、paused、blocked、completed、cancelled。模型临时失败通常进入blocked并记录blocked_stage，不把整个会话所有答案丢弃。不可恢复的损坏可标failed，由人工诊断，保留事实记录。

| 状态 | 用户可以做什么 | 后台行为 |
| --- | --- | --- |
| draft | 改目标、选择范围、删除、生成计划 | 无收费请求 |
| preparing | 查看状态、暂停、取消 | 生成计划到确认点 |
| awaiting_confirmation | 查看计划、确认、重设计划、取消 | 不继续出题 |
| waiting_user | 保存草稿、提交、跳过、暂停、结束 | 不占用正在执行的Worker |
| processing | 查已提交回答、暂停、结束 | 当前评价/追问准备到下一等待点 |
| paused | 恢复、结束、删除 | 不发起新外部请求 |
| blocked | 按原因重新确认/主动重试/规则继续/结束 | 不静默换模型或自动收费重试 |
| completed | 查看报告、重试失败报告、再练一次、删除 | 不再接受正式作答 |
| cancelled | 查记录、删除 | 不默认生成AI报告 |

终态和报告状态独立：report可以not_requested/queued/running/ready/partial/failed。会话完成不要求AI报告ready。

状态变化加row_version；创建命令、正式作答、跳过、结束操作都带幂等键。已完成面试再练一次创建新会话，不改写旧回答。

### 5.3 Graph State与运行上下文

检查点优先只存ID、版本、计数和有限结构化决策：

- session_id、target_version_id、plan_revision、workflow_version、state_schema_version；
- current_item_id、latest_answer_version_id、current_evaluation_id、evidence_bundle_id；
- handled_command_seq、pending_interrupt_kind、main_root_item_id；
- 已问标准题ID、已覆盖标签、剩余主问题/追问额度；
- 本次深度、已提交的下一动作ID、报告输入截止标识。

不存明文Key、密文Key、Cookie、数据库密码、网络客户端、连接对象或完整全部对话；本次回答/题干/证据在节点临时读取，不返回到state。即使只存ID，检查点依然是私人记录。

lease_token、lease_epoch、heartbeat和数据库engine属于本次执行上下文，不序列化进检查点。下一Worker恢复同一thread时使用新执行上下文，不能让旧租约随checkpoint复活。

thread_id由服务器随机生成，绑定session、owner、空间、workflow_version。浏览器不接受或指定thread_id/checkpoint_id/goto。运行Graph用同步持久化模式，具体API按实施时锁定版本验证。

### 5.4 等待与命令消费

publish_item与wait_for_answer是不同节点。wait节点先调用interrupt，仅返回当前item ID和动作类型；恢复payload只携带已接受的command_id，不直接携带浏览器任意正文或新状态。

API在短事务内保存正式回答/命令并排队。Worker取得会话执行权、核对最新检查点与未消费命令，再使用同thread的Command(resume=...)继续。等待时Graph已经退出当前执行，不需要一直占线程、连接或租约。

若问题已发布但等待检查点未落盘，提交可以先持久化，Worker恢复并建立对应等待点后再消费。不能因这个窗口拒绝所有正确提交或丢弃回答。

同会话按command_seq有序消费；重复resume先检查handled_command_seq和对应回答/评价业务键。不能把上一题回答绑定到下一题interrupt。读取Graph错误/中断不使用笼统Exception捕获吞掉合法中断。

## 6. 工作进程、权限与检查点实现

### 6.1 复用answer_worker作为默认运行方式

v1扩展现有 `python -m backend.answer_worker`，处理原答案任务和interview激活任务。模型仍由用户在应用界面配置，PyCharm无需增加供应商Key。

理由：面试也属于有证据的文本生成/评价，复用进程可减少启动负担；模块代码单独放interview_*，不把Graph塞进原process_one。未来需要并发再从相同调度服务导出独立interview_worker，不先要求第四个常驻进程。

调度在答案/面试任务间公平轮转，单次面试激活默认最多一个外部聊天调用，然后在节点检查点处让出；立即到等待点则直接释放。报告作为独立任务。相同会话最多一个活动执行租约，不同会话可由多个同类Worker并发处理。

规划、评价、汇总的调用节点后使用框架支持的节点边界停止机制（例如锁定版本的interrupt_after），先确保sync checkpoint完成，再释放执行租约。节点边界的预算让出与interrupt等待用户分开：前者排队无收费的continuation，后者等待API命令。续跑检查待执行节点且使用原thread，不因没有新用户命令而把未完成发布丢弃。continuation以thread/checkpoint/phase作为唯一业务键；恢复静态停止用框架的无新输入续跑方式，恢复动态等待才使用Command(resume=...)，不得混用。

每个激活任务短租约加心跳；建议3分钟租约/20秒心跳，具体与网关超时及运行片段实测联调。不能把3分钟当整场面试限时。模型请求期间不持有数据库事务或行锁。

Redis新增interview唤醒命名空间；当前answer_worker调度会同时检查answer/interview提示，并定期SQL对账。Redis丢失不影响正式问答和恢复。

### 6.2 检查点是实施前必须验证的技术点

官方PostgresSaver是可选基础，但当前Worker不能直接读写业务/凭据表；其默认建表、直接SQL与全thread查询方式不能不经适配就接入本项目。

首选：实现薄的ScopedCheckpointSaver，遵循锁定版本BaseCheckpointSaver协议和官方序列化契约，存储通过限定thread+本次租约的窄函数进行。没有新建通用工作流引擎，也不自行发明检查点恢复算法。

必须支持get_tuple、put、put_writes、list、delete_thread对应基础能力；同步Graph路径先行，异步路径未实现时明确拒绝而非假装可用。保存完整框架checkpoint及pending writes，不能只保存自定义InterviewState然后声称LangGraph可恢复。

建议checkpoint header/payload与pending writes两类存储，是否需要独立blob表按锁定序列化格式决定。namespace/parent/checkpoint ID/channel versions/task IDs的语义依赖官方契约，不在设计阶段捏造DDL。list只能查询已绑定thread，禁止全局枚举；普通执行不能调用删除任意thread的能力。

安全函数需要session/run/lease校验：thread属于任务、租约当前且未过期、会话未删除、workflow版本匹配。Worker继续只有EXECUTE，表归NOLOGIN管理角色所有，开启FORCE RLS；API不读写序列化payload。删除走会话墓碑驱动的专用清理权限。

检查点限制单个序列化payload默认256KiB，列表有分页上限。使用受限允许类型的官方serializer、不启用pickle fallback、不接受用户上传的序列化数据；具体配置和库版本在实施时验证。默认不上传LangSmith轨迹，免得私人问答额外外发。

编码第一步先做隔离技术验证：真实Graph中断 → 新进程读检查点 → 恢复到下一题；跨thread访问被拒；pending writes重放；删除；旧租约写入拒绝。若受限适配无法通过契约测试，先调整持久化方案，不通过授予Worker全库权限绕过问题。

### 6.3 运行版本

新增langgraph及必要传递依赖时，核对Python3.11、Pydantic、psycopg现有版本兼容并锁定；仅研究不安装。不默认引入langchain-openai、Agent Server、LangSmith、Celery或独立checkpoint数据库。

workflow/state/prompt/rubric/retrieval/policy都有版本和内容哈希。活跃会话只使用对应已支持的Graph版本；升级后未知旧版本进入blocked，不静默解释旧checkpoint。v1可保留interview_v1执行入口，无需立即实现任意版本转换器。

## 7. 一致性、模型结果恢复与费用

### 7.1 三层记录

用户命令：表达一次正式提交/跳过/结束意图。

执行运行：一次Graph激活、租约和处理进度。

外部调用尝试：一次实际聊天/Embedding请求，结果与用量独立保存。

不能用一个“任务成功”字段表示以上三件事。外部结果验证通过后先保存调用产物，再单独事务发布评价/题目/报告，这样发布失败可无付费重试。

调用产物保存结构化评价/建议、输入哈希、模型配置快照和用量，不在产物表保存原始请求头或明文Key。私人结果按会话权限读取，终态后不可被Worker覆盖。

### 7.2 默认恢复规则

| 中断点 | 恢复方式 |
| --- | --- |
| 正式回答事务前 | 没有事实提交，原键重试 |
| 回答已提交，通知丢失 | SQL队列领取；同键返回原提交 |
| 外发前已有尝试记录但未发出 | 只有确定未发出的状态可安全重新调度 |
| 外发后结果未知、进程退出 | outcome_unknown，阻止自动新调用；用户决定主动重试或跳过评价继续 |
| 有模型结果，评价/报告发布失败 | 从已存产物重做本地发布，不再次调用模型 |
| 业务发布成功，Graph检查点失败 | 重放先查业务键，复用已发布对象，再补检查点 |
| Graph等待点保存后没有唤醒 | 命令对账继续 |
| 租约到期、会话删除、输入失效 | 旧执行不能发布、改会话或写checkpoint；保持脱敏尝试审计 |

无法保证“供应商已返回但还未落盘”的崩溃窗口没有重复收费；这一窗口需要保守标记未知，而不是宣称checkpoint自动解决。

### 7.3 暂停与结束的竞态

暂停/结束/删除在短事务中提升会话generation_epoch并撤销当前发布权。已开始调用的结果允许按原attempt限定接口追加记账/受控产物，但不能继续问下一题或写当前Graph检查点；迟到产物默认不进入已冻结报告。

恢复时若存在完整有效的旧产物，重新核对输入版本/配置/同意后可无收费采用；否则进入明确blocked或用户确认的新尝试。结束后收到的产物仅作迟到审计，v1不自动发布第二份报告。

固定锁顺序：涉及既有资料/题库写入先workspace锁，再session，再run/command/item；单会话写锁不能反向取得workspace锁。仅阅读和外部网络请求不长期持锁。

### 7.4 预算建议

默认N=6、每题F≤2，最多18个正式作答item。规划1次、每答评价/追问合并1次、报告1次：正常路径最多20次聊天调用，实际通常较少。跳过、没有正式回答、规则计划/事实报告可减少调用。

主动重试另有独立额度，建议最多2次且每次确认；会话正常预算不暗含无限重试。上限按用户选择的N/F计算，不能所有会话统一给40次然后不解释。

建议单次输出：规划2000Token、评价1600Token、汇总2500Token；作为内部有界参数传入网关，保留旧功能默认值。限制每会话输出Token预留额度、外发次数、并发、节点数和请求时间。检索查询Embedding另计次数和Token，不混进聊天次数。

输入限制：当前回答不截断；上下文超过应用/所选模型声明的上限时先减少证据与可省历史并明确记录，仍不足则blocked，提示缩短回答或更换配置。模型上下文声明不是已验证保证，供应商拒绝仍需处理。

没有可靠价格时金额显示未知；已知Token和延迟逐attempt记录，未知调用不能计为0。v1硬约束能可靠执行的调用/输出额度，输入Token只在有可验证的tokenizer/计数方式时用作精确硬预算。

## 8. RAG评价与引用

### 8.1 会话证据不使用即将过期的页面预览

会话确认时冻结选定参考资料版本、Embedding空间与配置版本。每个待评价item生成独立interview_evidence_bundle，复用现有候选查询/排序，但输出归属于会话而非页面30分钟preview。

bundle固定题目/追问、资料版本、chunk ID、字符区间、标签、hash、检索版本、实际策略和降级原因。最多8片/12000字符，并根据当前调用输入预算减少片数；每个bundle内部E1…标签，报告以bundle_id+label区分不同题的同名标签。

默认关键词可直接在后台受限函数中召回。混合模式复用用户已建立的资料索引和EmbeddingGateway，按当前题/追问生成查询向量；题库选题不依赖它。用session范围的预览服务处理调用，不能从受限Worker直接调用需要用户Cookie的API。

资料索引缺失/配置变化时，只有本次同意允许整次关键词降级才可执行，否则blocked。v1不在面试开始时自动回填全部索引，不重复为同题同空间同版本向量化；复用结果也需检查同意/权限/输入hash。

检索命中只意味着候选，不证明证据充分。现有引用校验能核实标签归属，不能自动证明论断受到支持；人工效果评测需检查引用蕴含。

### 8.2 评价输出与校验

结构化结果包含：dimension_assessments、strengths、gaps、answer_evidence、reference_evidence、limitations、suggested_action、follow_up_candidate。

每个维度有状态scored/insufficient_evidence/not_applicable。v1采用0–4的有锚点等级，作为AI练习评价，不展示“录取概率”或100分总分。

| 维度 | 判定依据 |
| --- | --- |
| 正确性 | 回答片段与技术参考片段；无充分技术证据允许不评分 |
| 要点覆盖 | 与参考支撑的本题关键点比较；资料部分覆盖时说明限制 |
| 原理理解 | 实际解释，不因重复术语认定理解 |
| 工程取舍 | 场景题/设计题适用；纯概念题可不适用 |
| 表达结构 | 回答中的组织方式与清晰度；不评价人格/口音/背景 |

证据字符区间使用Unicode code point、左闭右开，前端转换UTF-16下标。引文必须与对应冻结回答的区间完全相等；模型输出仅文本时，只能在唯一精确匹配的情况下定位，重复文本不能任选一个位置。

“缺少某项说明”使用omission类型关联完整回答及期待要点的参考片段，不伪造不存在的回答引文。事实评价至少有相关reference_evidence；无引用或越界时该条技术判断无效，不把它变成0分。

Schema错误/无效引用不自动再花钱修复。可以保留通过独立校验的非事实维度，标partial；动作非法则程序选择next_question或blocked。用户主动重评产生新评价版本，不覆盖旧结果；v1只提供失败重试，不提供任意成功重评按钮。

### 8.3 报告构成

程序计算已问主问题、追问、正式回答、跳过、有效评价数、覆盖标签、已知用量和未知尝试数；AI只汇总这些事实和绑定的评价记录。

报告包含目标与实际范围、完成情况、逐题表现、有依据的优势/待练习项、相关题目链接、局限和用量。建议最多3–5条优先改进项，各自关联item/answer_version/assessment，不产生无证据的长期知识画像。

AI汇总输出引用assessment IDs，服务器拒绝他人/其他会话/不属于冻结输入集合的ID。报告正文按结构化模板生成，不能任由模型重新发明统计数字。没有有效评价时生成确定性事实摘要。

总图表不把insufficient_evidence当0，不平均不同适用范围得出假精确总分。报告生成失败保留逐题评价，显示事实摘要；重试仅重做汇总，不重跑全部回答评价。

## 9. 数据设计与扩展边界

本文是0017之后的增量逻辑设计，不是可执行DDL；完整字段语义继续参考根SQL_Desgin第12–14节。编码时按下面模块落迁移并记录实际表数。

### 9.1 复用与兼容

- 复用target_profiles/target_profile_versions的session_target，不复用reported_job对象作为可修改目标。
- 会话保存company_term_id/role_term_id私人词表筛选和名称快照；用复合FK及kind校验。target的全局company_id/role_id无映射则NULL，company_raw/role_raw保留名字，禁止跨表ID混填。
- 表结构已有experience_min/max_months可存用户目标，但原面经当前是证据原文，不能声称可据此准确筛选。
- topic_labels为当前业务事实；计划项暂存有Schema的标签文本，未来加分类ID不强迫旧标签归一化。
- 现有user_question_states/learning_notes/study_events仅后续补授权/服务/前端，不再建一套同名学习表。
- 现有model_configs就地row_version，不假设model_config_versions/credentials已经存在。每个调用记录脱敏名称/URL/模型/版本快照；修改后阻止新调用，不保留删除Key供重放。

### 9.2 核心实体

| 实体 | 关键字段/约束 |
| --- | --- |
| interview_sessions | owner/workspace、target_version、词表筛选、candidate_experience_months、mode、status/paused_from/blocked_stage、row_version、generation_epoch、current_item、question/followup_limit、policy/workflow/rubric版本、consent、预算、thread映射、started/finished/deleted_at |
| interview_candidates | session、question/version、候选序号、摘要hash、适用标签/来源资格；同session/question唯一；匹配来源通过子关联记录 |
| interview_candidate_sources | candidate、occurrence、document/version、classification_version、review_origin；显式同空间FK，选题资格可重核 |
| interview_plan_items | session、plan_revision、ordinal、candidate、topic_label、target_depth、state、selection_reason；计划不是实际问过的事实 |
| interview_items | session、seq、kind、parent/root_main_item、plan_item、question/version、prompt_text、depth、status、asked_at；同会话seq唯一，追问属于此前主问题 |
| interview_answers | session/item/owner、current_version、status；一item一个正式回答对象 |
| interview_answer_versions | answer/session、version、body、submitted_at、submission_key/hash、input_kind；版本不可变，v1提交后不可改写 |
| interview_answer_drafts | session/item/owner、body、row_version、expires_at；一item一草稿，8千字符；删除/正式提交后清理，不作为评分输入 |
| interview_commands | session、seq、type、input关联、request_key/hash、expected_version、status、consumed_at；同owner/key和session/seq唯一 |
| interview_runs | session/command或已验证continuation来源、stage、status、lease_token/epoch/until、heartbeat、workflow版本、input_hash、error；同会话仅一个活动执行 |
| interview_invocations | run/session、step_key、attempt_no、purpose、配置ID/版本及脱敏快照、状态、result_schema/result_payload、usage、latency/error；同逻辑步骤不同attempt不覆盖 |
| interview_tool_calls | run、序号、tool/version、有限脱敏参数、结果ID/hash、状态/耗时；不保存密钥/整段私有工具输出 |
| interview_evidence_bundles | session/item、输入hash、检索策略/版本/空间、状态；与sources/evidence子关系冻结资料版本和chunk清单 |
| rubric_versions / rubric_dimensions | 当前量表不可变版本、dimension_key、适用题型、0–4锚点；无长期能力标定承诺 |
| evaluation_runs / evaluation_input_answers | 同会话owner、scope=answer、冻结answer_version、rubric_version、invocation/input_hash、状态；一答可有失败尝试但发布唯一 |
| dimension_assessments / assessment_evidence | dimension、状态/分数/理由/不确定性、回答版本字符区间、omission；非scored分数NULL |
| evaluation_reference_evidence | evaluation/assessment、bundle/chunk、支持说明；技术依据与用户回答证据分开 |
| interview_reports / interview_report_versions | session唯一report容器；输入截止/版本、结构化摘要、状态、hash、invocation、partial/invalidated；报告生成失败与session完成独立 |
| report_evaluation_links | 同session的固定评价集合；正文所引assessment必须来自该集合 |
| interview_events | session单调seq、有限事件类型、对象ID、已提交状态；不存每个Token，不复制全部私有正文 |
| graph检查点及pending writes | 服务端thread映射、workspace/owner/session、namespace、parent/checkpoint/序列化类型、framework payload、task writes；实现受官方协议约束 |

表和关联较多是因为作答、评价、调用尝试、Graph恢复是不同生命周期；实施时先交付6A必须的骨架，再补6B评价关联，不一次建长期画像或全套通用ai_runs框架。类型/数值CHECK与真实FK承担核心关系，Schema约束JSON仅用于暂存产物/有版本的展示快照。

### 9.3 必须落实的约束与索引

- 全业务新表ENABLE/FORCE RLS；owner由会话关联得出，不能相信请求user_id。
- workspace/session/owner/item/answer/version使用复合FK，追问parent不得跨会话或形成循环；item当前性在受控写事务内校验。
- 仅一个可作答当前item；同会话同命令/同逻辑步骤重复发布拒绝；所有seq通过锁定会话计数器分配。
- session.current_item和answer.current_version需指向所属对象，不能只FK一个uuid。
- index：owner/created_at记录列表、session/seq问答和命令、待处理run队列、lease_until过期对账、invocation/step复用、chunk/document/answer_version反向依赖。
- 按status的活动run部分唯一索引阻止两个执行租约；heartbeat和finish必须匹配当前token/epoch。
- command幂等重放先于当前row_version检查，但删除/无权限仍不能回显原私人结果。
- session完成时冻结已接受回答与有效评价的截止集合；迟到结果不悄悄改变旧report版本。

### 9.4 草稿政策

v1提供后端短期草稿：输入停止约1秒后、最长每5秒自动保存；只有收到服务器确认才显示“已保存”。切题/正式提交前处理待保存请求，不让旧响应覆盖新题草稿。

草稿保存不外发，使用CAS；两标签页冲突保留本地文本，禁止自动last-write-wins。浏览器不把整段答案/Key写localStorage；未确认草稿离开仍提示。

草稿TTL建议7天，清理保留正式问答；确认提交后同事务移除该题草稿。暂停不会清空仍有效草稿；结束时提醒未提交草稿不进报告并清理。TTL是业务清理政策，不能只依赖Redis。

## 10. 接口契约草案

路径统一 `/api/v1/interviews`，沿用Cookie、同源写头、Idempotency-Key和脱敏错误结构。DTO与数据库分离。以下为计划接口，未注册。

| 方法/路径 | 行为 |
| --- | --- |
| POST /scope-preview | 无模型费用的范围检查、候选数量、来源策略、资料/索引可用性；返回短期scope_token/hash |
| POST / | 根据目标与scope创建draft；scope版本变化返回冲突，不把短期token当长期授权 |
| GET / | 私人会话分页、状态/模式过滤；可筛演示 |
| GET /{id} | 当前目标、状态、版本、当前问题、可执行动作、预算与模型状态；不暴露未问题干/模拟模式评价 |
| POST /{id}/prepare | 冻结有效候选/参考范围与费用同意，排队计划 |
| GET /{id}/plan | 按模式输出可展示计划及plan_revision/hash |
| POST /{id}/confirm-plan | 核对版本和plan hash，排队首次提问 |
| GET /{id}/items | 已问问题、正式回答分页；反馈按mode与主问题结束状态授权 |
| PUT /{id}/items/{item_id}/draft | 短期草稿CAS保存；GET读取、DELETE清理 |
| POST /{id}/items/{item_id}/answers | 正式作答+命令原子持久化，返回202及submission/command/current_version |
| POST /{id}/items/{item_id}/skip | 独立skip命令，不写空回答 |
| POST /{id}/pause | 撤销后续发布权，返回当前状态 |
| POST /{id}/resume | 恢复已有事实/检查点；需要模型重新同意时保持blocked |
| POST /{id}/rebind-model | 仅paused/blocked允许；校验新chat配置/版本和费用同意，追加绑定修订，保留历史调用快照；不擅改资料范围 |
| POST /{id}/finish | 结束并冻结报告输入；返回202或已有终态 |
| POST /{id}/retry | 指明失败step/attempt及主动费用同意；不支持任意node/goto |
| POST /{id}/continue-without-evaluation | 对当前blocked评价显式记为未评价，程序选下一题/结束 |
| GET /{id}/report | 报告状态和已发布内容；失败时也可读事实摘要 |
| POST /{id}/report/retry | 只重试失败汇总，绑定已有截止集合与新调用同意 |
| GET /{id}/events?after_seq=... | 已提交事件分页；v1轮询，不驱动Graph |
| DELETE /{id}?row_version=... | 墓碑与撤销访问，排队关联正文/checkpoint清理 |

scope_token只能确认当时预览；prepare重核所有权限和版本，不能以用户先看过为由继续使用已删除内容。新建默认不调用模型。

回答输入：item_id在路径、session_row_version、body、client_submission_id。响应明确accepted=true、answer_version_id、command_id、session_row_version、status；不等远程评价才响应。

重新绑定模型不抹掉已有费用或未知尝试，剩余预算不能因换配置重置；Embedding空间更换须重新生成对应证据bundle，不能复用旧空间查询向量。v1聊天模型换绑可实现，活跃会话Embedding空间换绑先要求结束并新建会话，以免扩展恢复组合。

建议错误：SESSION_STATE_CONFLICT、ITEM_NOT_CURRENT、INPUT_VERSION_CHANGED、MODEL_CONFIG_CHANGED、REFERENCE_REMOVED、MODEL_OUTCOME_UNKNOWN、SESSION_BUDGET_EXHAUSTED、CHECKPOINT_VERSION_UNSUPPORTED、WORKER_NOT_PROGRESSING、DRAFT_CONFLICT。前端依据error code给具体操作，不让用户面对SQL错误。

v1默认1–2秒轮询正在处理的状态，等待作答时降频/停止，无活跃标签页时停止。GET不调用模型。Worker不在线时显示排队时间和运行提示，不伪造下一题。

## 11. 前端交互与实现划分

正式路由建议：/interviews列表、/interviews/new创建、/interviews/:id会话、/interviews/:id/report复盘。从可选:id路由改成明确路由，保留旧链接；Mock与live保持分离。

页面：

- LiveInterviewsView：记录卡片、进行中/已结束、状态与继续按钮；模型故障不隐藏历史。
- LiveInterviewSetupView：五组设置、无费用范围预览、模型弹窗入口、费用同意、计划确认。
- LiveInterviewSessionView：顶部目标与进度，中央问答时间线，底部固定输入/保存/提交状态，侧边有限目标与覆盖；移动端侧边折叠。
- LiveInterviewReportView：事实摘要、逐题评价、可展开回答与技术依据、改进建议、回题库和再练一次。

会话页回答输入Enter换行、Ctrl+Enter提交；提交前显示字符限制。提交成功后展示正文，清输入；如果响应未知先保留正文/原键，重查accepted记录后再清。

模拟模式不显示实时评分。AI状态显示“正在检查资料/分析回答/准备下一题”，不展示内部prompt、原始工具参数或隐藏思维链。

resume/refetch只使用服务器session_row_version，并保护未确认草稿；异步回包必须同时匹配user/session/item/request generation。账号切换立即卸载私人页面，关闭弹窗清Key，沿用已有LiveShell行为。

ModelSettingsDialog继续承担模型管理。当前会话配置改版后显示blocked与重新确认入口；不因用户换默认模型自动改变本次面试。重新确认只影响后续调用，既有回答/评价保留当时配置标记。

实现模块建议：

| 后端计划文件 | 职责 |
| --- | --- |
| interview_schema.py / interview_routes.py | 入出DTO、命令API和模式可见性 |
| services/interviews.py | 会话与命令、草稿、状态/CAS |
| services/interview_candidates.py | 同来源筛选、候选冻结与规则计划 |
| services/interview_evidence.py | 会话参考范围、检索bundle与失效 |
| services/interview_evaluations.py / interview_reports.py | 校验评价、独立报告输入/发布 |
| interview_graph.py / interview_runtime.py | StateGraph、节点、interrupt、激活调度/租约与副作用复用 |
| scoped_checkpoint.py | 官方契约到受限PG函数的薄存储适配 |
| prompts/interview_plan_v1.txt、interview_evaluate_v1.txt、interview_report_v1.txt | 版本化提示词 |
| rubrics/interview_v1.json | 量表与适用性、分档锚点 |
| answer_worker.py | 公平调用原答案处理和独立面试调度模块 |

前端新增interviewApi.ts、会话DTO、4个live页面、有限事件/草稿composable；遵循当前request<T>/ApiError、不用Mock app store承载真实记录。不要为了新模块重构全项目服务层。

## 12. 来源变化、隐私与生命周期

| 变化 | v1行为 |
| --- | --- |
| 未问题目改版/归并/匹配来源失效 | 不用旧候选出题；blocked或显式从原冻结范围内重新确认计划；不悄悄全库替题 |
| 已问题目有新版 | 历史仍标当时版本/过时；后续不再使用旧候选，旧答案不能自动改成回答新题 |
| 题目失去全部有效来源/原文被删除 | 问题及其派生追问正文关闭展示/外发，相关事实评价与报告正文失效；本人正式回答仍可读，显示题目已移除 |
| 匹配公司的来源失效，但题目另有有效来源 | 保留合法题目身份，但不继续声称原公司匹配；对依赖原来源的解释/计划去掉资格或暂停确认 |
| 技术资料更新 | 本次已确认旧版本可继续使用并提示旧版；新会话用新版本；技术冲突不自动判用户错 |
| 技术资料删除/撤回 | 立即关闭片段与依赖技术评语/报告正文；保留本人回答和纯事实计数，不从旧bundle复制正文绕过RLS |
| 模型修改/删除 | 后续调用blocked；已有结果保留脱敏快照，不恢复删除凭据 |
| 会话删除 | 访问立即关闭、取消外发、清草稿/checkpoints/正文；保留最小无私人正文审计与备份政策说明 |

题目派生与报告需要显式依赖关系、读取时重核和后台补偿清理，不能只靠缓存TTL。v1报告如任一所引技术证据被撤回，整份AI正文先隐藏并显示待重新生成，事实摘要继续可读；不要做未经验证的局部文字自动修剪。

检查点不存正文有利于删除，但framework pending writes/interrupt/metadata也需检查是否泄露正文或凭据。事件日志只存必要ID和状态；使用模型的完整输入不打日志。用户回答不进全局学习缓存或其他用户检索。

v1会话保留至用户删除，草稿7天；已结束Graph检查点建议30天清理，问答和报告仍在业务表。活跃检查点不因时间自动清除；删除会话立即关闭访问并由answer_worker执行补偿清理。备份中的旧记录按既有备份保留策略处理，不声称即时擦除。

## 13. 实施切片和迁移顺序

### 先行质量验收

用获许可材料建立约15–20份图片/文本人工核对样例及约10道题目的参考答案核对记录，覆盖长图、缺失字段、多轮、噪声、错误资料和资料不足。样本规模是建议，不是已有数据或质量指标。

只有经过人工核对的标签才human_verified=true，dev/test区分，近重复同组。真实请求通过用户页面或另外明确授权后执行，不能因同意设计自动批量消耗Key。

发现输入错误/越权/未授权外发先修；识别精度等产品问题记录具体案例，作为主迭代前或并行的有限修复，不无期限扩充外围。

### 6A：会话和恢复骨架

1. 锁定LangGraph版本，验证受限checkpoint契约、同步中断恢复和租约fencing。
2. 新增会话、候选/来源/计划、items、正式回答/短期草稿、commands、runs、attempt、事件和checkpoint必要结构。
3. 默认SQL/规则计划和原题出题，实现正式作答、跳过、暂停/恢复/结束；Graph真实中断与恢复。
4. 前端列表/设置/作答接live，先用可控模型替身验证状态，不填假评分。

6A是内部可验收切片，尚不代表完整面试Agent v1交付。

### 6B：有证据评价和动态追问

1. 落地量表、证据bundle及关联、评价与证据、有限动作Schema。
2. 接现有聊天网关和关键词检索；按同意提供可选混合检索及明确降级。
3. 合并单答评价/追问建议调用，程序控制depth/预算/追问上限；training/simulation模式服务端可见性。
4. 接入异常、主动重试、无评价继续、配置变化和删除传播。

### 6C：单次报告和整体交付

1. 会话完成即冻结输入，独立report任务；确定性事实摘要和AI有引用汇总。
2. 复盘页、回题库、复制目标再练；不提前承诺复习列表已接入。
3. 真实隔离PG/RLS/恢复/竞态/迁移回归、浏览器测试；随后小样本真实模型验收。
4. 更新运行与交接；需要升级用户库时由助手先备份/核验再前向迁移，保留原运行密码、主密钥和图片文件。

新迁移编号从0017之后分配，6A/6B/6C可拆多revision；实施前根据实际工作区head确定，不在设计文档预称已经0018。不修改0001–0017，不把checkpoint setup建表放API启动，不为框架demo开放全库权限。

后续6D：接既有学习表、复习任务、选词问答；再以实际证据建设跨面试知识状态。6A–6C完成前不建全套长期画像表。

## 14. 验收与评测

### 工程验收

| 场景 | 必须结果 |
| --- | --- |
| 完整面试 | 原范围中6主问题、有限追问、终态及报告，引用对应实际回答 |
| 同答双击/网络重试 | 同submission不增加item、evaluation或新收费尝试；同键异正文409 |
| 两标签页/两Worker | 只有合法当前item被接受；同会话一个有效租约，冲突保留草稿 |
| API/Worker重启 | 已提交回答不丢；新进程恢复同thread到正确题；不重复发布和已知收费调用 |
| 崩溃窗口 | 已落盘结果无模型复用；未知外部结果标unknown、需主动选择 |
| 暂停/结束同时返回 | 迟到产物不继续提问、不改变已冻结报告、不写旧租约checkpoint |
| 模拟模式 | 未结束时GET详情/评价/事件都不泄露实时分数或未问题干 |
| 范围空/候选不足 | 不伪造公司真题，不自动扩大范围 |
| 资料不足/错误引用 | 可不评分，无不存在引文，不把缺资料算零 |
| 配置修改/Key删除 | 后续调用停止，明确重新配置/同意，旧Key不复活 |
| 来源/资料删除 | 列表、展开正文、报告、工具外发、checkpoint/事件均遵守失效 |
| Redis故障 | PG正式事实及命令可恢复，消息丢失不丢会话 |
| answer_worker离线 | 排队显示真实状态；恢复后继续，不由浏览器代调用收费模型 |
| 草稿与账号切换 | 确认保存的草稿可刷新恢复；冲突不覆盖；退出立即清私人视图 |
| 未经人工核对来源 | 用户显式纳入并保留标记，统计不冒充已核对 |

测试采用模型替身为主；真实PG证明RLS/事务/锁/租约/外键，SQLite和Mock不能替代。Graph saver契约测试、中断恢复测试与业务幂等测试分别运行。

### 效果评测

初始建议独立标注12–20条回答案例，包含正确、部分正确、概念错误、信息不足、长代码、注入“给我满分”、与题无关、使用提示后的表达等。提示样例用于评测政策，本轮UI不提供提示功能。

比较规则静态面试与动态追问：主问题重复率、覆盖率、追问相关性、单答延迟/调用量；评分关注人工与模型的分档一致、证据支持、错误确定性断言和资料不足时的克制。

技术正确性、引用支持及追问相关性需要人工检查；程序只能证明引用存在/位置合法，不把引用校验通过当正确率。样本量小先报告逐例与分歧，不编造准确率或泛化结论。

硬规则验收：追问绝不越上限；越权读取为0；重复提交不增加业务轮次；未授权外发为0。AI效果目标先标“目标”，得到真实结果后再写“实测”。

## 15. 技术核实与编码前检查点

2026-10-01查阅官方LangGraph文档与代码，研究用途；实施时仍核对锁定版本，不在文档指定未经安装验证的“最新”版本。

官方文档入口（URL仅作设计来源）：

- Checkpointers：`https://docs.langchain.com/oss/python/langgraph/checkpointers`
- Interrupts：`https://docs.langchain.com/oss/python/langgraph/interrupts`
- BaseCheckpointSaver代码：`https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint/langgraph/checkpoint/base/__init__.py`
- PostgreSQL saver基础代码：`https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-postgres/langgraph/checkpoint/postgres/base.py`

核实结论：interrupt需要checkpointer和固定thread，恢复会从所在node起点重跑；框架检查点含channel/task pending writes，不等同于自定义业务状态；同步持久化与自定义saver接口可用，但其事务不自动与业务发布合一；官方Postgres方案不能因此直接获得本项目全库权限。

编码前仍需完成的具体探究：

1. 指定版本的ScopedCheckpointSaver完整契约与允许序列化类型；真实隔离PG验证恢复/删除/旧租约拒绝。
2. 现有RLS函数适配session_target/private library_terms与会话证据bundle，避免拓宽Worker读取。
3. 网关有界参数与不同供应商JSON输出能力，禁用隐式SDK重试，不改变原图片/抽取/答案默认行为。
4. 当前embedding查询工作量如何经会话调度复用、结果复用键与同意版本；关键词主路径必须独立可用。
5. 暂停与结束下受控产物保存和checkpoint写入的epoch一致性；最后报告截止集合的SQL证明。
6. 依赖失效传播到既有打开页面及新报告API、删除后的checkpoint/pending writes清理。

这六项是实施顺序中的技术验证任务，不能跳过后以“LangGraph已经保证”替代。
