# 学习中心与复习闭环：需求和实施设计

日期：2026-10-02。状态：设计稿，尚未编码、创建迁移或升级数据库。

2026-10-03实施更新：用户随后授权编码，7A已完成并升级用户库至0020；本文保留设计时点的规划，实际边界与差异见 [实现与验收](iteration-7-learning.md)。

用户同意后续方向，本轮要求详细分析与实现规划。当前核心交付为学习中心、收藏/笔记/自评、复盘加入复习、规则排期和再次练习，对应面试方案后续6D的第一部分。选词问答、长期画像和个性化选题分别作为后续切片，本文说明接口边界，不把全部路线一次纳入编码范围。

共享规范见 [codex.md](../codex.md)，现有面试行为见 [文字面试实现](iteration-6-interview-agent.md)，全量数据库愿景见 [SQL_Desgin.md](../SQL_Desgin.md)。本文是本轮实施依据；未来实际交付应另写实现说明并记录设计差异。

## 1. 目标与产品价值

当前用户能导入面经、学习参考答案、做一次面试和查看单次复盘。下一轮要让用户明确知道“接下来练什么”，并把复习结果保存下来：

```mermaid
flowchart LR
    A[题库或面试复盘] --> B[收藏 / 笔记 / 加入复习]
    B --> C[学习中心待复习]
    C --> D[先回忆再查看参考答案]
    D --> E[提交回忆结果]
    E --> F[规则计算下一次时间]
    E --> G[创建针对性面试]
    G --> A
    F --> C
```

第一版成功标准：用户完成面试后，将两道题加入复习；重新登录仍能看见；实际完成复习后产生一次事件和唯一下一周期；从所选题创建练习，新面试只从这些题中出题。

收藏、学习笔记和复习不需要模型调用。真实模型质量评测与学习基础开发分别推进，未校准评分不作为自动排期或“已掌握”的依据。

## 2. 核对过的当前代码

| 现有资源 | 实际情况 | 本轮如何复用 |
| --- | --- | --- |
| `backend/migrations/versions/0001_foundation.py` | 已有user_question_states、study_events、learning_notes；含版本锁、唯一键和部分答案锚点 | 前向补字段/权限，不另建收藏和笔记体系 |
| `0006_private_workspace.py` | 原广泛成员policy已移除，学习表没有可用的业务读写入口 | 新迁移逐表设计RLS与窄写入函数，不能只增加HTTP路由 |
| `services/library.py` | 同来源筛选、可见题校验、版本编辑、人工精确归并和空间锁 | 共用可见性/筛选，归并事务增加学习处理 |
| `services/answers.py` | 版本化答案、采用/撤回、失效控制、题目和资料更新标记 | 复习查看已有答案，不自动生成答案 |
| `services/interviews.py` | items提供题目、正式回答、评价；报告仅结束后可读，模拟实时评价受RLS保护 | 复盘中加入复习，用ID建立来源，不复制报告正文 |
| `interview_schema.py` / `services/interview_candidates.py` | 支持SQL范围与单个question_id，不支持指定多题 | 新增有界question_ids并维持旧单题兼容 |
| `frontend/src/router/index.ts` | live的/learning仍为FeaturePendingView | 接入真实学习中心和复习页 |
| `components/LiveShell.vue` | “学习复盘”标为待接入 | 改为“学习中心”，移除待接入标签 |
| `LiveWorkspaceView.vue` | 主要展示近期资料 | 增加真实待复习、今日复习和继续面试入口 |
| `SQL_Desgin.md`第11节 | review_tasks、聊天上下文为未来设计 | 仅按当前需要落地，不能声称这些表已存在 |

截至本轮开始，代码head为0018，上一轮已记录本机业务库0018/82张app表。本轮不再次连接、备份或修改业务库，不复用上一轮测试结果声称本轮业务已实现。

## 3. 范围划分

| 切片 | 包含 | 本轮设计深度 |
| --- | --- | --- |
| 7A：学习闭环 | 收藏、多笔记、自评、复习队列/排期、复盘入口、单题/多题再练、工作台 | 详细到数据字段、API和竞态行为，作为下一次编码范围 |
| 7B：选词问答 | 题目/答案选段、侧栏、固定上下文、RAG引用、存为笔记 | 定义交互、协议与恢复边界；实施前补独立详细方案 |
| 7C：历史学习分析 | 按题统计多次证据、人工小样本校准、知识点词表治理 | 定义证据和数据口径，不建长期画像表 |
| 7D：个性化规划和分类分析 | 到期/薄弱/未练范围、明确推荐理由、SQL统计后AI解读 | 路线与准入条件 |

7A不包含：短信/邮件/系统通知、离线多端同步、多人笔记、笔记全文版本史、科学记忆概率、自动批量生成答案、自动读取所有面试历史、语音、爬虫或新增自治Agent。

## 4. 业务语义

必须分别表达四种信息：

| 信息 | 来自哪里 | 允许推导什么 |
| --- | --- | --- |
| 用户自评 | 用户明确选择 | “用户认为基本掌握”；不能冒充面试评价 |
| 回忆结果 | 用户完成一次复习后提交 | 规则排期和复习次数；不是考试正确率 |
| AI面试评价 | 具体回答、量表、固定资料 | 本题本次维度反馈；不自动覆盖自评 |
| 行为记录 | 收藏、加入复习、延期、笔记编辑等 | 可追溯动作；展开答案不代表学习完成 |

题目是调度单元，一道标准题一条活动复习任务。主问题与追问属于同一道标准题，不能因此重复生成两个活动任务。AI追问是练习内容，不写成新的真实面经来源。

收藏与复习独立：取消收藏不会取消任务；标“待复习”不会悄悄排期。自评后提供“同时加入复习”的显式选项，默认不勾选。取消任务不取消收藏或笔记。

## 5. 用户操作流程

### 5.1 从题库开始

1. 进入题目详情，先看题目，可展开已有参考答案。
2. 收藏按钮切换收藏；自评控件展示三个状态；各动作分别保存。
3. 点击“记笔记”，输入自己的理解；可选择关联当前答案版本，保存后留在当前页。
4. 点击“加入复习”，默认立即到期，可选择未来日期。
5. 若已有活动任务，显示已有排期，提供“保留时间”或“调整时间”，默认保留，重复点击不重置进度。
6. 没有答案时照样可加入复习，提示“目前无可用参考答案”；单独的生成入口继续遵循原外发/费用确认。

题目列表提供收藏与加入复习快捷入口，不在每张卡片加载全部笔记或面试历史。

### 5.2 从面试复盘开始

1. 结束面试，在逐题回顾看到“加入复习”“收藏”“记笔记”“单题练习”。
2. 加入复习时选择立即或指定日期，可关联当前item及某项可见assessment。
3. 默认不复制AI理由进笔记、不根据低分自动加入、不改变自评。用户可自己填写一条笔记。
4. 没有正式回答、未评价、资料不足的题也可手动加入，以item为来源，不伪造assessment。
5. 批量勾选同场题目，一次最多10道，按标准题去重，展示新增和已存在结果。
6. 复盘汇总失败不阻止保存学习动作，只要面试已结束、对应item仍可见。

7A中“从复盘加入”只允许completed会话。普通收藏与手动复习可以在题库进行，但学习API不能提前读取模拟面试未开放的评价。参考资料撤回导致assessment不可见时，允许改为纯题目手动加入，并明确不再关联该评价。

### 5.3 完成一次复习

1. 学习中心进入“立即可复习”，选择一题开始，创建短期复习attempt。
2. 页面先只展示题干，回忆文字可写在本地临时输入框；本轮不把这段文字当正式回答保存或外发。
3. 回忆完后，可查看固定版本的已有参考答案；查看记录与自报提示分开保存。
4. 选择“没想起 / 想起部分 / 独立回忆”，再填“是否在形成回答前使用提示”：是、否、不确定。
5. 展开参考答案不直接完成复习；只有点击提交结果才记录事件。
6. 成功后显示“本次结果已保存、下次时间、为什么这样安排”，可继续下一题或修改下次日期。
7. 无答案/答案失效时仍可提交自报结果，标明“未对照有效参考答案”。页面不将其显示为技术正确性的验证。

“答案已展示”只能证明本应用提供过内容，不能证明用户实际读过，亦不能证明用户在其他页面没有使用提示。

### 5.4 再次面试

学习中心选择1—10道可见题→“针对这些题练习”→现有面试设置页。用户仍需选择目标、模型、参考范围与来源许可，再检查范围和确认外发。

创建练习不完成复习任务，模型评分也不自动提交回忆结果。练习结束后用户再决定是否调整复习计划，避免把两个不同操作混为一谈。

### 5.5 延期、暂停和移除

- 延期：修改日期，保存旧/新时间与原因；不记为复习完成，不延长记忆进度。
- 暂停：从待复习统计中移除，但仍占同题活动任务位置；恢复由用户选新时间。
- 移除：取消当前任务，已完成事件保留；以后再次加入可以创建新周期。
- 用户可提前复习。提前复习实际完成时间作为新排期基准，不凭空补做错过的周期。

## 6. 页面和组件设计

### 6.1 学习中心 `/learning`

顶部显示“立即可复习”“今天稍后到期”“今日完成”“收藏题数”，以及下一次到期时间。采用当前页面的浅色背景、绿色主操作和卡片风格，不展示虚构的掌握率雷达图。

标签页：待复习、我的收藏、学习笔记、学习记录。待复习内可切换待处理/未来/暂停/需要处理；“需要处理”展示版本变化或关联不可用的最小元信息。

列表每页20条。复用题库的公司/岗位/题型/完整知识点标签筛选；来源条件须由同一条来源满足，统计数字与已应用范围一致。首版笔记可按关联题目标题搜索，不引入全文搜索引擎。

任务卡展示当前题目、到期时间、自评、上次回忆结果、来源类型和操作。批量选择只保存有界ID，最多10道；改变筛选时清空选择，分页保留同一筛选内选择并显示总数。

空态区分：没有记录、筛选后为空、关联失效、无可用答案。加载和失败不展示过期账号的数据。

### 6.2 复习页 `/learning/reviews/:attemptId`

桌面为题目/回忆区域与窄状态区，手机按单列排列。进入时默认隐藏答案；按钮为“查看参考答案”“提交复习结果”“暂不提交”。提交区明确这是一条自报学习记录。

刷新后恢复attempt、题目版本、是否曾展示答案及已提交结果；不自动恢复本地回忆文字，不保证它长期保存。未保存笔记或临时文字离页时提示；账号退出直接清空。

只读结果页展示结果和当前下一任务。attempt过期或被另一次开始取代时不能提交，提供重新开始；不得悄悄把旧页面回答用于新周期。

### 6.3 题目详情、复盘与工作台

- 题目详情新增独立学习面板：收藏、自评、下次时间、多条笔记；不重挂载现有答案组件。
- 复盘逐题卡新增学习操作；同一标准题多次出现时显示已加入状态。
- 工作台增加待复习入口、最近学习记录、最近未完成面试；不改为所有原文/模型调用日志的展示页。
- 侧栏学习入口改为真实入口。Mock保留独立示例，真实学习不读Mock的localStorage数据。

### 6.4 前端状态管理

页面列表在页面内管理；跨页面只共享学习变更通知和learning_revision，不把所有私有笔记放常驻全局store。

请求带取消信号/递增generation；切题、筛选、账号变化后忽略旧响应。笔记使用手动保存和row_version，冲突保留原文字并提供重新读取/手动合并，不以轮询响应覆盖编辑基准。

操作不确定时保留原Idempotency-Key；修改payload则换新键。相关页重新获取当前状态，不以客户端toggle重复执行。多标签页变更通知仅含用户标识、revision和资源ID，不广播笔记正文。

## 7. 数据模型：复用三表，拟增四表

所有字段以下为拟议增量，未执行DDL。复合FK按实际父表唯一键补齐，跨空间不允许隐式关联。

### 7.1 `user_question_states`

复用现有主键 `(workspace_id,owner_user_id,question_workspace_id,question_id)`、is_favorite、self_assessment、last_studied_at、last_answer_*与row_version。

拟增加 `self_assessment_question_version_id uuid?`：自评绑定哪版题目；未学习可空，明确自评时写当前版本。题目变更后展示“自评基于旧题目”，不自动当作当前已掌握。

不加入模型总分或memory_probability。last_studied_at仅在实际review_completed时更新；收藏、看答案、编辑笔记不推进。

状态是查询投影，历史自评与回忆事实在study_events。投影重建按服务端事件序列，不能按客户端时间排序。

当前LibraryService的公共QUESTION投影只有version_no，没有当前版本UUID；编码时必须补 `question_version_id` 到题目列表/详情DTO和前端libraryApi类型。收藏/笔记/复习写入携带该UUID，服务端重核，不把version_no当UUID或只相信客户端显示文本。复盘加入只传item/assessment ID，由服务器解析相应题目版本。

### 7.2 `study_events`

沿用现有唯一 `(workspace_id,owner_user_id,client_event_id)`、event_kind、recall_grade、used_hint和答案版本FK。

拟追加：

| 字段 | 类型 | 用途 |
| --- | --- | --- |
| `question_version_id` | uuid? | 绑定发生动作时题目版本，旧行可空，不伪造历史 |
| `event_sequence` | bigint | 每空间服务端单调序列；在空间锁内分配 |
| `review_task_id` | uuid? | 回忆/排期对应任务，真实同owner同题FK |
| `review_attempt_id` | uuid? | 完成复习的具体attempt |
| `note_id` | uuid? | 笔记动作的具体笔记 |

事件种类扩展为review_added/rescheduled/paused/resumed/cancelled、review_completed、review_source_unlinked、note_created/updated/deleted、question_merged、review_rebased；保留旧四种语义。一次用户命令可以产生多条事件，client_event_id由命令UUID和确定子序号构成，不能让用户批量注入历史。

details只存版本化小对象：策略输入/输出、提示来源、旧新时间、相关ID；限制≤4KiB，不存题干、答案、笔记正文或完整AI理由。关键查询字段仍使用明确列。

received_at/occurred_at首版均取服务端时间；不接受客户端自定义“实际完成时间”。完成事件不可更改，误操作可撤销尚未提交的页面；事后修正功能独立设计，不能修改历史评分。

### 7.3 `learning_notes`

沿用多笔记、正文、row_version、deleted_at和已有答案版本/段落/选段锚点。

拟加 `question_version_id uuid?`、`note_kind text`（question或answer，旧数据按锚点回填）。首版用户可写题目笔记或关联一个答案版本，暂不提供DOM选段创建UI。保留已有选段列，为7B复用。

正文1—8000 Unicode字符，不接受NUL；纯文本展示Markdown源文，代码只展示不执行。每题最多50条未删除笔记，个人最多2000条；未来扩容时调整限额，不固定数据库主键结构。

笔记创建/编辑/删除分别产生事件但不记学习完成。不自动储存AI生成内容。删除时同事务清空正文和选段、写deleted_at，保留最小ID用于幂等确认；暂无恢复站和完整版本史，界面明确提示。

题目一般笔记可显示当前题目及“笔记基于旧版本”提示。答案笔记必须重新验证原答案仍可读；失效时只在管理列表显示受保护占位，不返回正文/选段/答案题干。

### 7.4 新增 `review_tasks`：一轮排期

每一行是一次待完成的排期，不是一道题永远复用的计数器。一次完成后把当前行置completed，再原子创建下一轮pending行；实际事实仍保存事件。

| 字段组 | 拟议字段 |
| --- | --- |
| 身份 | id、workspace_id、owner_user_id、question_workspace_id、question_id |
| 版本 | question_version_id、created_at、updated_at、row_version |
| 生命周期 | status=pending/paused/completed/cancelled，due_at，completed_at?，cancelled_at? |
| 策略 | scheduler_version，independent_streak≥0，interval_days≥0，auto_continue boolean |
| 来源与串联 | origin=manual/interview_recommendation/spaced_review，source_study_event_id?，completed_event_id?，parent_task_id? |
| 排期说明 | schedule_reason固定枚举，timezone_snapshot，scheduled_local_date |

约束：

- 同owner同标准题最多一行pending或paused，部分唯一索引覆盖两状态。
- completed必须有completed_event_id/completed_at，其余不能冒充完成。
- parent_task_id指向同owner同题的已完成上一轮；一次完成事件至多产生一个后继任务。
- 任务版本和事件关系用真实复合FK，completed_event可延迟到事务结束检查。
- interval_days是上一规则选择的间隔，不等于延期后实际等待天数。
- 技术资料/模型配置不绑为任务永久依赖：复习本身可无模型完成。

索引：owner/status/due_at/id；owner/question/status；completed_at用于历史。任务与可见题目相交后才参与正常列表和计数。

### 7.5 新增 `review_attempts`：冻结一次复习的上下文

不是长期聊天，也不保存用户回忆正文。用于防止题目改版、刷新和多标签页把旧页面提交到新任务。

字段：id、workspace_id、owner_user_id、review_task_id、question_workspace_id、question_id、question_version_id、task_row_version、answer_workspace_id?、answer_version_id?、answer_revealed_at?、status=active/completed/abandoned、expires_at、started_at、completed_event_id?、created_at、updated_at、row_version。

task FK绑定workspace/owner/题目/task ID；question_version_id另以workspace/题目/版本复合FK绑定question_versions，不能让历史attempt引用任务可变的“当前版本”唯一键。开始时由函数核对任务版本一致；rebase可保留旧attempt的真实版本。答案必须属于同题同版，不能把interview_answer_versions当参考answer_versions。每task至多一个active attempt。开始新attempt前将过期active置abandoned，已完成attempt不能再提交不同结果。

有效期24小时。若已有未过期attempt且上下文仍有效，“继续复习”返回它；明确“重新开始”先abandon旧attempt，再新建。原任务延期/暂停/取消、题目改版或归并使旧attempt提交失效。

答案冻结为用户选定的有效、已采用且非陈旧版本；有多个答案集合时必须选择，不能取一条随机答案。只有一个有效采用版本可默认选择；无答案允许空。

start与普通GET不返回答案正文；reveal成功记录服务端展示时间后才返回答案详情。它不构成防作弊隔离，用户仍可从题库查看，只用于理解学习过程。

attempt仅保存ID/标记，本轮与学习事件一起保留最小审计行，24小时是提交有效期而非物理删除期限。没有后台7天删除承诺，不因清理破坏事件/命令FK。无需新增定时Worker，过期按expires_at即时判断，owner写操作顺带有界关闭过期active。

### 7.6 新增 `learning_commands`：幂等操作账本

字段：id、workspace_id、owner_user_id、operation固定枚举、request_key uuid、payload_hash、created_at、question_workspace_id?、question_id?、note_id?、review_task_id?、review_attempt_id?、primary_event_id?。

唯一 `(workspace_id,owner_user_id,request_key)`，同键不能跨操作复用。所有资源列有真实FK或成对CHECK，不留无约束target_id；至少一种主资源必须存在，命令类型决定哪些列必填。

只存哈希/ID，不存完整响应或私有内容。资源FK绑定workspace/owner/id，不绑定资源当前可变的题目ID：例如一般笔记归并后，旧创建事件仍保留原题而note ID不变；写入当时的同题检查由函数执行。每次重放重新检查权限并读取当前状态；已删除资源返回410/最小操作收据，不复活笔记或任务。CAS基准不更新历史请求哈希。

不扩展现有source.request_deduplications的枚举，防止不同模块的清理和生命周期相互绑定。本轮账本不做短期自动过期，直到显式删除治理另行评审；不会声称无限幂等且后台却删除收据。

### 7.7 新增 `learning_interview_links`：最小复盘来源

复习任务的关联来源可多次积累，独立于排期和学习结果。字段：id、workspace_id、owner_user_id、review_task_id、session_id、item_id、assessment_id?、created_at。

同任务同item同assessment去重，assessment为空的item来源也须唯一，拟采用UNIQUE NULLS NOT DISTINCT；每task最多10条来源关联，达到上限仍可保留已有任务但拒绝再加link并在事务前提示。FK保证session/item/assessment同会话；受限函数或触发器进一步保证item对应任务标准题、owner一致、允许展示。不是任意字符串来源。

生成后继任务时仅复制仍可见的来源ID关联，不复制评价内容，origin仍为spaced_review；关联已失效则不延续。删除来源前追加最小review_source_unlinked事件，当前页面能解释“原面试已移除”，不靠访问墓碑子对象判断。

不保存回答、分数、题干或AI理由副本。删除会话先在窄删除函数同事务解除这些link，再墓碑；Worker随后物理删除子对象不会被外部FK阻止。若进入清理函数也应有补偿解除步骤，不能仅依赖ON DELETE CASCADE等到很晚才屏蔽。

会话删除后用户主动创建的收藏/笔记/复习安排仍保留，但来源显示“原面试已移除”。这是独立学习记录的生命周期；用户可另行删除。撤回assessment则其内容不再展示，不改变用户自报复习事实。

### 7.8 版本和计数

拟在workspaces增加learning_revision与next_learning_event_seq，仅在学习写事务推进。不因收藏/笔记更新content_revision，避免使已确认检索预览或面试范围无意义失效。

7A预计新增四表，即基于82表拟为86表；这只是设计预期。实际迁移编号编码时检查head后确定，预计0019前向迁移；绝不改写已执行0018及之前迁移。新表的row_version递增触发器需要显式安装，不能假设0001一次性遍历会自动覆盖未来建表。

## 8. 调度规则 `review_rule_v1`

采用透明产品规则，非经过科学校准的记忆模型，不引入FSRS/SM-2依赖或拟合伪造参数。规则可替换，策略版本与每次输入输出写入事件。

连续独立回忆间隔阶梯为1、3、7、14、30天；最大30天，不因超期一次性跳级。

| 本次回忆 | 提示记录 | 下一间隔 | 新连续独立次数 |
| --- | --- | --- | --- |
| not_recalled | 任意 | 1天 | 0 |
| partial | 任意 | 1天 | 0 |
| independent | 明确未用提示 | 按新次数选1/3/7/14/30天 | 旧值+1，上限5 |
| independent | 用过提示或不确定 | 1天 | 0 |

例：首次无提示独立回忆→1天；下次仍独立→3天；第三次只想起一半→1天并重置。这里“partial为1天”是保守默认，不宣称1天对所有人最佳。用户始终可以手工调整日期。

提交同时保存两个提示相关量：used_hint是用户三态自报；reference_shown是本应用展示标记。对照答案之后填写“独立回忆”在语义上可成立，不因事后核对一律判用提示。

但reference_shown=true且used_hint=false时标“自报独立，曾展示参考”，用于统计解释，不宣称盲测。未知提示不记作false；AI追问、模拟评分不推导used_hint。

调度不自动改变self_assessment。完成提交提供一个可选自评字段；只在用户明确选择时，同事务追加独立的self_assessment_changed事件。

auto_continue默认为true，首次加入时明确显示“每次完成后安排下一次”。用户关闭时，本次完成不创建后继；学习记录保留。

规则升级只影响未来明确产生的排期，既有任务保留旧策略，不能静默改写所有日期。

## 9. 时间口径

- DB存timestamptz，所有排期计算以服务端时间为准；显示使用当前用户时区。
- user.timezone来自认证身份，首版设置页不新增时区编辑；现有Asia/Shanghai可直接使用。
- “立即可复习”：pending、可见、版本已确认且due_at≤server_now。
- “今天稍后”：server_now<due_at<用户当地次日00:00。
- “逾期”：due_at<用户当地今日00:00；与立即可复习有包含关系，不再相加。
- “今日完成”：received_at在用户当地当日区间内的有效review_completed事件数量，同时返回去重题数，避免重复练习放大题目覆盖。
- 手工“立即”保存server_now；未来日期安排当地09:00，本轮规则完成后也安排N个当地日之后09:00。
- 未来日期只接受当地明天至365天内；今天的手工安排使用“立即”，避免09:00已过的歧义。

timezone_snapshot和scheduled_local_date记录排期当时语义；用户未来切换时区只改变显示/当日统计，不重新移动原due_at。夏令时转换按ZoneInfo；09:00异常/不存在时采用明确的向后首个有效时刻并记录调整，测试不只覆盖上海。

当前requirements-db.lock已有tzdata==2026.3；编码时验证ZoneInfo可用，不再次盲目添加或升级依赖。

## 10. 原子性、并发和恢复

### 10.1 固定事务流程

认证身份→锁个人workspace→查命令重放→重核资源权限→锁资源并核对row_version→执行业务写入/事件/命令→推进learning_revision→提交。

沿用lock_workspace的短事务顺序。复盘来源需锁session时按workspace→session→task/attempt→state/notes，统一资源ID排序；所有学习和归并路径遵循相同顺序。

模型调用不发生在学习事务中。函数输入只允许固定operation和有界Schema；Pydantic extra=forbid，身份、事件时间、策略计算结果和活动状态由服务器生成。

### 10.2 完成复习的事务

1. 查询相同key收据；重放优先于旧CAS检查。
2. 校验task仍pending，attempt active/未过期、版本匹配，用户身份和题目仍有效。
3. 校验答案锚点状态；失效答案不作为技术依据，可由用户确认“未对照”后重新提交新payload。
4. 插入一条review_completed，关闭attempt、task，更新last_studied_at/答案锚点。
5. 计算规则结果；auto_continue=true时创建唯一后继任务。
6. 记录可选自评事件、命令和revision，同一事务提交。

失败全部回滚。两标签页同时完成：只有一个成功，另一个同键重放成功或异键409；不能产生两个后继。完成后旧页面再提交不用于新task。

### 10.3 其他竞态

| 场景 | 处理 |
| --- | --- |
| 收藏按钮连续点击 | 提交目标布尔值而不是toggle，禁用进行中按钮；同状态成功但不额外制造事件 |
| 两页新建同题任务 | workspace锁＋部分唯一约束，返回existing，不重排 |
| 完成与延期/暂停同时发生 | task CAS，仅一方改变；旧attempt需重开始 |
| 笔记编辑与删除 | row_version冲突，删除后重放不能重建正文 |
| 回复丢失 | 保留key；GET当前状态/操作收据确认后再决定重试 |
| 题目改版发生在回忆期间 | 409 REVIEW_CONTEXT_CHANGED，保留本地输入，确认新题再开始 |
| 归并发生在旧页提交之前 | 原task/attempt关闭，旧提交409，不重定向后自动完成另一题 |
| 来源撤回 | 可见性及时阻止读取和新写；前端下一次读取清空失效内容 |
| Redis不可用 | 读取不依赖缓存；写入沿用现有限流拒绝行为，不擅自绕过限流 |

首版不提供离线自动补交，减少跨版本、顺序和客户端时间带来的复杂性。

## 11. 权限、关联失效与删除

### 11.1 数据库权限

三张既有学习表和四张新表维持ENABLE/FORCE RLS。owner来自request_user_id/request_workspace_id；首版仅个人空间且question_workspace_id=workspace_id，未来共享另行设计。

API获得必要SELECT和固定学习写函数EXECUTE；事件/命令禁止直接UPDATE或DELETE。建议窄SECURITY DEFINER函数复用现有NOLOGIN执行者，search_path固定、PUBLIC撤权，函数自身按Cookie派生身份检查，不能接收任意user_id。

状态/任务的SELECT依题目可见性限制；last_answer关联失效时隐藏该答案内容与可导航ID，不因此隐藏仍有效的收藏或排期。一般笔记按题目可见性，答案笔记进一步要求锚点可读。回忆事件可以保留用户自报事实并标“原参考不可用”，不返回失效参考正文。失效对象维护入口通过窄函数只返回“你自己的资源ID/类型/失效原因”和执行删除/取消，不返回私有正文。不可为管理入口放开正常RLS。

FK确保关系存在，不代替权限检查。评分来源除了FK一致还需核对评价可展示，否则可能经新接口提前读取模拟反馈。保留模式限制时直接查询既有可见assessment集合，不使用未限定身份的内部Worker函数。正常学习record policy不得反向递归查询自己的events/tasks，校验父级使用单向辅助函数。

Worker没有新增学习表直接读写权；面试清理只经更新后的窄函数解除关联。保留原三个Worker和MODEL_ENCRYPTION_KEY，不新增供应商配置。

### 11.2 题目/答案改版

- 题目改版：一般收藏/笔记仍关联同一标准题；旧自评有版本提示，任务标needs_reconfirmation，不能提交旧attempt。
- 用户“按新版重新开始”显式rebase：绑定新题版本、重置连续独立次数，保留旧事件，重新安排日期和attempt。
- 仅分类标签变化：筛选更新，不自动重置题干学习；当前题目row_version可能变化，attempt核验重点为question_version_id和task版本。
- 答案重新采用：旧答案笔记锚点不移动；复习attempt固定旧版，提示有新版，不默默替换比较依据。
- 技术参考更新：既有答案显示更新标记；start不默认选择references_updated或stale答案，用户需重新生成/采用。
- 参考撤回导致答案失效：reveal返回ANSWER_UNAVAILABLE，清空已显示内容；用户明确选择“无有效参考，记录自报结果”仍可完成，不制造技术评分。

### 11.3 题目人工归并

归并不只是移动面经来源。新增学习归并预览，在现有merge事务内执行确定的学习处理，失败整体回滚：

1. 收藏取源/目标的逻辑或；目标原有自评不变。若目标没有自评，不直接继承源basic_mastery，初始化unstudied并提示重新确认。
2. 无答案锚点的一般笔记移到目标，保留note ID/正文，记录归并事件和原题ID；基于原题的版本锚点改为未确认，不伪造为目标新版。
3. 有答案/选段锚点的笔记保持原关系，不强行改FK；预览说明这些笔记将成为失效关联。归并前用户可显式转换为一般笔记；转换保留自己的正文，去除外部选段锚点。
4. 源活动任务取消；目标已有任务则保留其状态和策略，仅在源/目标都pending时取较早到期时间，重置连续独立次数。目标paused保持暂停，不自动唤醒。
5. 若目标无活动任务，按源状态创建目标任务，重置连续独立次数；来源link仅在仍对应目标题时可保留，否则移除。
6. 所有源/受变更目标attempt失效，完成历史事件仍绑定原题/版本，不改写过去事实。

归并预览显示收藏、笔记锚点和复习变化，用户继续使用原merge明确确认。拟新增 `GET /api/v1/questions/{target_id}/merge-learning-preview?source_question_id=...`，返回本人计数、source/target row_version与learning_revision。复用extraction_routes中已有题库前缀，不额外创设第二套归并API。

原merge payload增加可选learning_revision和allow_unavailable_answer_notes，界面总是提交当前预览revision；存在任一学习记录时revision必须一致，否则409 MERGE_LEARNING_CONTEXT_CHANGED。存在答案锚点笔记还要求额外确认，否则409 MERGE_LEARNING_CONFIRMATION_REQUIRED。两边均无学习记录时兼容旧请求。新默认字段未显式传入时不改变原merge的幂等哈希。

新题相似但不同意图仍不自动归并，本轮不增加语义去重。

### 11.4 删除边界

- 删除/撤回全部题目来源：正常列表、统计、排期和生成新练习均排除；失效管理只返回本人最小占位，允许取消任务/删除笔记。
- 撤回部分来源、题仍有其他有效来源：收藏和复习不自动消失；严格公司/岗位过滤依据剩余来源重新计算。
- 删除面试：同事务断开learning_interview_links，问答/评分不被复制到学习表；用户主动学习动作保留，来源已移除。
- 删除笔记：正文和选段同事务清空，不能从事件或幂等账本恢复正文。
- 取消任务：不等于删除学习历史。7A不提供完整账号物理擦除，备份保留策略沿用现状，不能承诺全介质瞬时删除。

## 12. API草案

前缀 `/api/v1/learning`。写操作统一Cookie认证、同源请求标记、写限流和Idempotency-Key UUID；返回Cache-Control:no-store。所有日期/资源ID由Schema校验。

| 方法/路径 | 作用 | 主要输入或输出 |
| --- | --- | --- |
| GET `/overview` | 工作台/学习概览 | LibraryFilter、server_now、timezone、learning_revision、统计及下一到期 |
| GET `/questions` | 收藏/学习状态列表 | tab、LibraryFilter、page，每页20 |
| GET `/questions/{qid}/state` | 单题学习状态 | 未建立时返回默认状态＋row_version=0 |
| PUT `/questions/{qid}/state` | 设置收藏/自评 | row_version、is_favorite?、self_assessment?、question_version_id |
| GET `/notes` | 笔记列表 | qid?、title_search?、page |
| POST `/notes` | 创建 | qid、question_version_id、body、answer_version_id? |
| PATCH `/notes/{id}` | 编辑/转换锚点 | row_version、body及明确anchor动作 |
| DELETE `/notes/{id}` | 清空并删除 | row_version，重复删除返回最小收据 |
| GET `/reviews` | 任务列表 | view=due/today/future/paused/blocked、LibraryFilter、page |
| POST `/reviews` | 单题加入 | qid、question_version_id、due=now/date、auto_continue |
| POST `/interviews/{sid}/reviews` | 一场复盘批量加入 | 最多10个item/可选assessment、日期；标准题去重 |
| POST `/reviews/{id}/reschedule` | 调整时间 | row_version、date/now |
| POST `/reviews/{id}/pause` | 暂停 | row_version |
| POST `/reviews/{id}/resume` | 恢复 | row_version、date/now |
| POST `/reviews/{id}/configure` | 是否自动续排 | row_version、auto_continue |
| POST `/reviews/{id}/cancel` | 取消 | row_version |
| POST `/reviews/{id}/rebase` | 明确采用新题版本 | row_version、新question_version_id、date/now |
| POST `/reviews/{id}/start` | 开始/继续复习 | row_version、answer_version_id?、restart boolean |
| GET `/attempts/{id}` | 恢复上下文 | 题干、固定版本、展示标记、状态；不返回答案正文 |
| POST `/attempts/{id}/reveal` | 查看固定答案 | row_version，持久化展示标记后返回已有答案 |
| POST `/attempts/{id}/complete` | 提交回忆 | row_version、task_row_version、recall_grade、used_hint、allow_without_reference、可选self_assessment |
| GET `/events` | 分页学习记录 | 按event_sequence DESC，cursor，不返回失效题快照 |
| GET `/commands/{key}` | 网络不确定确认 | owner收据：operation/资源ID/当前状态；不返回旧正文 |
| GET `/unavailable` | 最小失效资源管理 | 类型、本人ID、原因、可允许动作 |
| POST `/unavailable/{kind}/{id}/remove` | 删除本人失效关联 | kind仅note/review/state；row_version，不返回正文 |

状态更新使用赋值而非toggle。row_version=0仅允许首次插入，两个首写冲突返回409。没有实际变化时不追加虚假学习事件，但该请求有幂等收据。

失效state的remove为清除收藏/自评的投影而非删除历史事件，不移除被FK引用的题目壳行；note清正文并墓碑，review取消。管理写函数按owner先验证存在，隐藏旧正文的同时仍可执行清理。

复盘批量加入为一个事务，结果逐题为created/existing。任一输入越权或上下文失效则全部拒绝，不悄悄部分成功；UI让用户重新选择可用题。

complete返回event_id、完成task/attempt ID、next_task?、scheduler_version、schedule_reason和learning_revision。重复complete返回原完成收据与当前可读后继，不能依据当前时间重新计算下一时间。

错误码至少包含：QUESTION_UNAVAILABLE、ANSWER_UNAVAILABLE、NOTE_LIMIT、VERSION_CONFLICT、IDEMPOTENCY_CONFLICT、REVIEW_CONTEXT_CHANGED、REVIEW_EXPIRED、REVIEW_NOT_ACTIVE、INTERVIEW_SOURCE_UNAVAILABLE、MERGE_LEARNING_CONTEXT_CHANGED、MERGE_LEARNING_CONFIRMATION_REQUIRED。

## 13. 多题再练：扩展原面试范围

拟给InterviewScope追加 `question_ids: list[UUID] | None`：

- 1—10个、不重复，与question_id互斥，显式空数组报422；旧question_id和原范围请求保持兼容。
- SQL的ANY只缩小候选范围，仍必须通过同来源筛选、权限、include_demo/include_automatic等原规则。
- 指定题目列表时不得降级成全题库；preview返回requested_count、eligible_count和本人可见但来源不满足的原因。
- 不可见/他人UUID统一拒绝，不在错误中确认具体归属或存在性。用户先从学习页选择，再在设置页处理自动/演示来源许可。
- 默认question_limit=选中题数，最多10；用户减少时页面明确表示只从该集合抽取。scope_hash冻结题目/来源版本，创建前再核对。
- 数组作为集合排序后参与新请求哈希；旧请求无新字段时保留原哈希表示，避免历史幂等键受Schema默认字段影响。
- 跳转URL只放有界题目ID，不带笔记、评价正文、API Key或历史回答。进入设置页重新读取题目，不信任URL身份。

复用原LangGraph、候选冻结和预算，不新建复习Agent。打开面试设置和范围预览无模型费用；prepare仍执行原外发确认。

## 14. 后端模块与实施方式

拟新增文件，名称在编码时以实际目录为准：

| 模块 | 责任 |
| --- | --- |
| `backend/learning_schema.py` | 状态/笔记/日期/attempt/事件DTO，禁止客户端策略结果 |
| `backend/learning_routes.py` | 固定API、身份与限流入口 |
| `backend/services/learning.py` | 收藏/笔记/概览/事件/命令确认 |
| `backend/services/reviews.py` | 排期、start/reveal/complete、复盘来源、失效处理 |
| `backend/review_scheduler.py` | 纯规则/日期函数，输入版本/结果/时间，返回下一排期；作为应用计算与测试基准 |
| 0019或实际下一revision | 三表增量、四新表、索引/FK/RLS、窄学习函数、删除/归并衔接 |

复杂不变量在DB函数与约束落地，服务协调事务/错误映射，路由不承载策略。应用pure scheduler在锁内读取当前策略状态，以服务端时刻计算；窄complete函数核对当前次数与输入等级、下一次数/间隔、日期范围及策略版本后写入，不接受客户端直接给next_due_at。内部策略参数与HTTP Schema分离，DB不能接受任意scheduler版本、次数或后继任务。规则与函数核验应使用同一份版本化规则定义/对应测试，禁止两套独立参数表漂移。

无需引入Celery、额外Worker、向量空间或新模型依赖。新增学习写限流拟120次/分钟/用户，笔记写额外30次/分钟；只约束写入，读取限额沿用现有请求边界，不因刷新制造事件。

待复习是查询 `due_at` 的结果，不需要每天午夜创建任务，不依赖Redis定时器。完成/延期等动作当场产生新排期；未来推送通知单独增加可靠投递任务，不提前建空框架。

首版overview/列表直接SQL，避免私人内容缓存失效问题。Redis沿用限流；后续有性能证据时，再加owner＋learning_revision＋content/access_revision＋timezone的缓存键。

## 15. 前端模块与实施方式

拟新增 `learningApi.ts`、`LiveLearningView.vue`、`LiveReviewView.vue`、`QuestionLearningPanel.vue`、`LearningNoteEditor.vue`、`ReviewScheduleDialog.vue`，以及一个轻量学习变更通知composable。

原题库和复盘组件调用统一面板/弹窗，不分别实现四套收藏逻辑。list接口返回有界学习投影，避免每张卡额外N次请求。

详情编辑保持服务端版本基准；自动刷新只刷新只读列表，不能覆盖编辑正文。移动端避免复用全局sidebar类名；1440/768/390/360px覆盖布局、键盘、弹窗滚动。

Pinia若用于广播revision，账号变化立即清空。列表和答案禁止v-html直出，现有安全源文展示保持。当前Vue/TypeScript依赖不为本轮任意升级。

## 16. 实机验收与效果基线

7A开工前可建立旧链路问题清单；收费调用仍需用户确认，本轮不执行：

| 验收内容 | 建议样本 | 要记录的结果 |
| --- | --- | --- |
| 图片转录/抽取 | 5—10份获准截图，含长图、多题、工具栏和未知字段 | 漏题、混题、无依据补字段、证据定位错误 |
| 面试流程 | 单题/多题、训练/模拟、暂停/刷新/结束 | 重复题、追问相关性、失败恢复和耗时 |
| 评分小基线 | 20—30组自编题＋参考＋回答，开发/留出分开 | 每维人工分档、资料不足、引用支持和分歧 |
| 复习可用性 | 一名用户完整做两次周期 | 操作是否清楚、日期是否合理、有无意外外发 |

量表人工记录参考版本、题型、维度是否适用、可接受分档和证据。可比较两类用户自行配置模型；不把一个模型的裁判当唯一真值。先报告逐例分歧和小样本统计，不承诺泛化准确率。

学习功能首版验收不依赖AI评分校准完成；校准是未来AI驱动画像/自动推荐的前提。

## 17. 编码切片与完成标准

| 顺序 | 交付内容 | 结束条件 |
| --- | --- | --- |
| 7A-0 | 复查head/角色/旧数据/学习表、固定领域和Schema | 不重复建表，不改变旧版请求哈希 |
| 7A-1 | 前向迁移、状态/笔记/事件/命令、基本学习中心 | 真实PG跨用户/幂等/CAS通过，收藏与多笔记可用 |
| 7A-2 | 任务/attempt/纯策略/时间、完成与后继、失效管理 | 双连接同题唯一、重复完成只一次，日期测试通过 |
| 7A-3 | 复盘批量加入、归并/删除衔接、多题练习、工作台 | 来源可追溯，来源删除不泄露，练习不跑到集合之外 |
| 7A-4 | live/Mock浏览器、旧数据升级、说明与交接 | 工程主路径/必要故障均通过，实际限制写清 |

一个切片的迁移一旦进入用户库就不得原地修改。开发草案在隔离库验证后才发布；最终由助手先备份/完整解码/原表指纹核验，再执行用户库前向升级。部署顺序为停止API/Worker→备份→迁移→更新代码依赖/HEAD→重启→无收费验收→用户确认后模型验收。

本轮规划不执行上述步骤、不提交Git、不启动集群、不改变运行配置。

## 18. 测试矩阵

| 分类 | 必须覆盖 |
| --- | --- |
| 纯规则 | 三种回忆×三态提示、连续次数、上限、延期不跳级、关闭续排、明确自评 |
| 时间 | 上海当地日界、UTC跨日、夏令时、手工日期范围、客户端时间拒绝 |
| DB权限 | A/B跨用户题/笔记/task/attempt/link、伪造owner、失效正文、事件不可改、窄函数PUBLIC撤权 |
| 基本学习 | 收藏no-op、多笔记、答案错题/错版锚点、Unicode/NUL/长度、删除清正文 |
| 幂等/CAS | 同键同输入、同键不同操作、两页首写、笔记编辑冲突、结果未知查收据 |
| 并发复习 | 双连接同时加入、完成与延期、同/异键同时完成、唯一后继、旧attempt不能完成新周期 |
| 依赖变化 | 题干更新/分类更新分别处理、答案撤回、资料更新/撤回、删除面试并随后执行cleanup |
| 人工归并 | 两边任务冲突/暂停保留、一般笔记、答案锚点提示、原历史事件不被改写 |
| 多题再练 | 1/10/11题、重复/空/互斥、自动/演示许可、不可见UUID、集合不满足时不能全库回退 |
| 前端 | 草稿冲突、迟到响应、401清空、多标签账号变更、刷新恢复、先隐后显答案、操作无模型费用 |
| 浏览器 | 题库收藏笔记→复盘加入→复习→下一任务→多题设置，桌面/手机及Mock回归 |
| 迁移 | 空库、带0018合成记录前向升级/重复upgrade、82旧表原列指纹、RLS/FK/约束核验 |

浏览器API替身与真实SQL测试分别报告，二者通过不冒充真实后端浏览器全链路。普通测试无真实供应商Key，学习写入测试只能用隔离库，不能往用户业务库插夹具。

## 19. 后续切片接口边界

### 19.1 7B选词问答

入口：题干或当前答案段落选词→侧栏→选择解释/举例/比较或自定义问题→确认外发→生成引用回答→主动存为笔记。

上下文绑定具体question_version、answer_version/section、Unicode code point区间和选中文字；服务端验证原片段完全相等，不相信DOM字符串。题目选段与答案选段为不同锚点，不能硬套learning_notes的答案段落约束。

独立线程、消息序列和生成job；当前聊天模型仍在页面选择。线程仅携带有限同题历史，切题不能把旧私有上下文无提示带到新题。技术解释通过已有资料检索、固定证据和引用校验，无证据不得伪造支持。

复用原网关/持久任务模式但不能把问答job伪装成answer_versions；answer_worker若承担该任务需公平调度。外发版本/预算/取消/未知结果复用原恢复原则。SSE仅负责展示，消息与结果仍在PG，断线不自动收费重发。

保存为笔记是用户新动作，不自动收藏或安排复习；链接原消息作为可撤回来源时需独立生命周期设计。该切片需要新详细方案与明确编码授权。

### 19.2 7C跨次学习分析

优先按题汇总有效review_completed和可见面试证据，分别显示自评、用户回忆、模型/量表版本与提示依赖。不能直接平均不同版本/供应商的0—4分，不能把未评分或跳过算0分。

知识点先维护规范ID、别名和题目多标签；连续独立次数是调度量，不映射成“掌握率百分比”。撤回来源后投影要重算，历史正文不可通过缓存重新出现。

AI综合建议只读取有界结构化摘要及必要可见证据，用户确认后外发；不用检查点或所有原始对话作为长期画像数据库。

### 19.3 7D个性化与分类分析

先由程序形成到期/用户明确待练/未覆盖的候选池，给出可解释理由，再让面试规划模型在许可范围内选题。用户可移除、更换和关闭推荐，选题过程保留策略版本。

公司/岗位图表先SQL计算去重标准题、来源记录和覆盖范围，明确自动/人工/演示口径；AI只解读既有数字，不输出真实出题概率或录取概率。

## 20. 技术来源与编码前待核实项

2026-10-02查阅以下官方资料，支持底层行为判断；产品规则是本项目设计，不是这些文档证明的学习效果：

- PostgreSQL18 Row Security Policies：`https://www.postgresql.org/docs/18/ddl-rowsecurity.html`
- Explicit Locking：`https://www.postgresql.org/docs/18/explicit-locking.html`
- Date/Time Types：`https://www.postgresql.org/docs/18/datatype-datetime.html`
- Constraints / Partial Indexes：`https://www.postgresql.org/docs/18/ddl-constraints.html`、`https://www.postgresql.org/docs/18/indexes-partial.html`
- Python3.13 ZoneInfo：`https://docs.python.org/3.13/library/zoneinfo.html`
- LangGraph Persistence：`https://docs.langchain.com/oss/python/langgraph/persistence`

核实要点：RLS开启而无policy时正常访问默认拒绝，FK/唯一检查不等同于RLS；FOR UPDATE竞争受事务锁约束；部分唯一索引可约束活动任务；timestamptz保存时刻不保存原时区名称，故另存排期时区；Windows可需要tzdata；Graph会话检查点与跨次业务学习数据职责不同。

编码前仍需验证：

1. 三张既有学习表的实际数据/触发器/约束，旧行回填方案，下一revision编号与运行HEAD同步。
2. 窄学习写函数和读policy无递归，不能通过失效管理入口、FK报错或来源link泄漏他人数据。
3. 真实PG中事件→任务→attempt复合FK与延迟约束的插入顺序、同事务RETURNING的RLS可见性。
4. 实际多答案集合的选择UI和有效采用判定，reveal后撤回的空态/完成确认。
5. 面试删除函数和cleanup的外部link解除、归并的锚点笔记警告与任务处理。
6. 服务端日界/时区转换一致性、客户端旧请求哈希兼容、手机弹窗与草稿保护。

这些验证是后续编码工作的一部分，本设计文档不代替它们。
