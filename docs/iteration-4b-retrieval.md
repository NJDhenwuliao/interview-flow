# 4B：外部Embedding、固定预览与混合检索

日期：2026-09-20。启动入口统一在 `backend/README.md` 第11节。本轮不升级用户5432库、不调用付费模型、不提交或推送Git。图片上传/OCR不是本轮已实现功能。

## 1. 本轮取舍

用户明确可以使用硅基流动或其他供应商；不要求部署本地模型或安装torch。首个适配器选择固定官方端点与 `Qwen/Qwen3-Embedding-0.6B`，1024维；未来供应商通过服务端注册能力扩展，不开放任意模型URL。

于本日通过公开文档HTTP读取核对：

- 官方文档：`https://docs.siliconflow.cn/docs/api/embeddings-post`
- 端点：`https://api.siliconflow.cn/v1/embeddings`
- 文档列出Qwen3-Embedding-0.6B支持1024维，输入上限32768 tokens；经典文本数组最大32项。
- 项目更保守：每批最多4项，每项UTF-8最多12000字节。字节数不是token计费估算；不静默截断。资料切块仍为reference_blocks_v1、单片1800字符。
- 旧 `/cn/api-reference/embeddings/create-embeddings` 地址返回404，因此没有将旧文档当作验证依据。没有验证当前账号模型权限、余额或模型实际效果。

聊天配置与Embedding配置分表、分用途。保存密钥不调用模型；上传资料不自动向量化；建立索引和题干向量化分别需要明确同意。Embedding错误不自动改用其他供应商。

供应商只返回模型别名，未提供可固定的权重版本：`provider_revision`为空。不能承诺云端同名模型永不变更；发现服务版本变化时须新增空间并重建，不能只因维度相同混用。

## 2. 数据与权限

新增0013—0015，旧0001—0012不变。55张app表，新增6张：

| 表 | 职责 |
| --- | --- |
| embedding_configs | 每用户独立加密凭据、空间、启停、乐观锁版本 |
| embedding_jobs | 绑定文档版本/配置版本/索引代次、幂等、授权时间、租约、状态和用量 |
| embedding_job_items | chunk+hash+原文版本、持久进度；单片最多一次本任务模型尝试 |
| retrieval_previews | 题目版本、策略/实际降级、空间/配置、元数据约束、哈希、期限和任务状态 |
| retrieval_preview_sources | 本次固定资料版本及检索索引代次 |
| retrieval_preview_evidence | chunk+hash+版本+序号+分数；不冗余保存完整正文 |

复用embedding_spaces/chunk_embeddings/retrieval_indexes/retrieval_index_items/retrieval_chunks。索引代次以文档为corpus，一份文档同一时刻一个active代次。更新资料使旧代次“不再是当前版本”；旧向量不会冒充最新内容。向量与正文哈希复合FK关联，不同空间不能混用。

RLS所有新增表ENABLE/FORCE；API可管理自己的凭据/任务，不能写向量或把索引标为active。Worker仍非超级用户、不可直接读业务表；只拥有claim/候选检索/finish窄函数。函数所有者沿用NOLOGIN且无BYPASSRLS的认证执行角色。

生成答案支持严格互斥的旧关键词请求和新固定预览请求，禁止混传字段。新请求必须给出preview_id/hash、model_config_id/version、严格布尔consent。固定预览FK精确绑定空间、题目及版本；数据库触发器检查哈希/有效期和逐条来源证据一致性。旧历史任务preview_id为空，不伪造回填。

## 3. 任务语义

索引：创建持久任务 → 领取最多4个未完成片段 → 提交领取事务 → 外部调用 → 新事务验证租约/文档/配置 → 保存向量和进度 → 下一批 → 完整检查后原子切换active代次。

同任务没有自动付费重试。HTTP超时、连接断开、进程领取后崩溃及租约过期均按结果可能未知处理。用户主动创建新任务，才可复用相同chunk/hash/空间下成功入库的向量；未提交的远端结果不能视为免费。全部片段已复用时无需再调用供应商。

检索Worker先领取预览，再处理一个索引批次。每个预览最多一次题干Embedding请求，最多3分钟租约；过期结果拒绝。任务状态与幂等在PG，Redis retrieval命名空间只存TTL60秒唤醒提示，无密钥或正文。

取消不保证撤回已发送的数据或费用。配置修改、资料更新、权限撤销后，运行任务finish重查并拒绝失效结果。新索引代次本身不使旧固定预览失效，只要原文版本及空间仍有效。

## 4. 检索与答案

关键词：现有中文双字词/技术词+英文词，PG ts_rank_cd，最多40候选。

纯向量：仅限所选当前版本、同一空间且全部索引就绪的资料，PG cosine精确检索最多40候选，未引入ANN。排序前已限定权限、版本和元数据。

混合：每路40候选，`1/(60+rank)` RRF等权融合，稳定tie-break；按chunk再正文hash去重，最多8片/12000字符，不截断片段。题干用于向量化，关键词另含已审核主题标签。

仅混合模式且用户允许时，缺少索引会**整次**退回关键词并记录INDEX_NOT_READY；不从部分索引默默拼出不完整混合结果。提供商失败不会偷偷降级或再次付费。

预览保存证据排序/哈希/来源版本，正文通过受保护不可变chunk恢复。生成事务只验证并复制固定清单，不重新召回或调用网络；幂等重放先于期限检查，因此已成功提交可在预览过期后找回原任务，但撤销依赖仍拒绝访问。

检索分数不是相关性校准概率。所有候选显式标为unverified_candidates，空结果为no_evidence；不把“有候选”描述为资料充分。生成模型仍需输出partial/insufficient并受引用验证，当前没有可靠的自动事实核验器或已校准的语义拒答阈值。

## 5. API

所有写接口沿用同源Origin、自定义请求头、认证和速率限制；任务创建带UUID Idempotency-Key。

| 接口 | 用途 |
| --- | --- |
| GET /retrieval/capabilities | 策略和已注册模型能力 |
| GET/POST /embedding-configs | 列表/保存密钥，无外部调用 |
| PATCH/DELETE /embedding-configs/{id} | CAS修改/软删除密钥 |
| POST /references/{id}/embedding-jobs | consent+资料row_version+Embedding配置版本 |
| GET /references/{id}/index-status | 当前版本索引、最近任务ID |
| GET /embedding-jobs/{id} | 片段进度及脱敏错误 |
| POST /embedding-jobs/{id}/cancel | CAS取消 |
| POST /questions/{id}/retrieval-previews | 202预览ID、请求策略和外发确认 |
| GET /questions/{id}/retrieval-previews | 最近20条任务元信息，供断线恢复 |
| GET /retrieval-previews/{id} | 固定证据、有效期及策略降级 |
| POST /questions/{id}/answer-jobs | 新固定预览请求；旧关键词请求仍兼容 |

无任意URL、向量内容下载、自动连接测试或批量自动外发接口。

## 6. 评测与保留期

`python -m backend.evaluation.retrieval --export-dataset --split all` 导出30条自编草案，human_verified=false。16dev/14test，按主题分组；两组使用相同的固定提示注入干扰片段，因此不是严格独立真实分布基准。

在明确的合成测试库55441设置PG变量后，`--run-sql --split all` 使用实际权限/参考资料/切块/claim/SQL候选和共享排序代码，每条夹具回滚。默认只跑关键词，不联网，不把标签当预测：

- 本轮关键词正例15条Recall@5=1、MRR@5=1。
- 15条要求资料没有的生产性能数据的问题仍全部召回候选，说明检索命中不证明能够回答；该结果不是答案正确率或充分性成绩。
- 纯向量/混合只有工程替身测试，**没有真实模型质量分数**，没有自动生成假向量来填指标。

可选`--vectors FILE`输入已单独授权生成的真实向量，由确切输入UTF-8 SHA256定位，同时提供provider/model/preprocessing/dimensions/provenance；在同一SQL路径比较三种策略。工具不会联网补向量；来源描述来自文件提供者、不会伪装成已独立验证。JSON格式：

```json
{"provider":"siliconflow","model":"Qwen/Qwen3-Embedding-0.6B","preprocessing":"reference_raw_v1",
 "dimensions":1024,"provenance":"描述授权、实际模型与生成日期","vectors":{"输入文本的SHA256":[1024个有限非零向量分量]}}
```

上例为格式说明而非可解析JSON样本。正式评测需人工检查标签、增加同义改写/多段/冲突版本/长文本材料，再校准阈值；不要把此30例写成简历里的生产准确率。

30分钟是预览**用于新答案的有效期**，不是物理删除期限。本版没有自动清理任务：保留固定证据供已生成答案追溯。后续清理只能删除未被答案任务引用、已终结且超保留期的预览，并在一个事务中依次删除evidence/sources/preview；活跃租约、正在提交和答案引用要通过同空间锁/FK保护。真正的清理命令/调度、向量物理清除及完整审计保留策略尚未实现。

## 7. 后续图片输入（明确需求，不是已实现功能）

用户提供的截图包含：宇树科技Java技术轮的17个编号项；匿名合肥小厂Java实习面试、HR与技术描述的13个编号项。单个编号可能包含多道子问题，工具栏不属于面经。公司名是作者声称，匿名公司保持未知；“准大三”不能当岗位经验要求，“很简单”不能当校准难度。

后续独立切片：多图片安全上传 → 私有资产/页序 → OCR原始块（坐标/顺序） → 人工校正的转录版本 → 既有抽取/人工审核/题库。OCR原始结果不可覆盖；校正文应保留块映射，支持跨页和重复文字。

当前publication采用首个`source.index(evidence)`定位，图片链路需改为明确字符区间/块锚点，防止重复文字误定位。JSON请求上限不能直接全局放大，需路由级流式multipart上限、实际图片解码/像素配额、私有下载与删除关联。视觉模型属于另行同意的可选路径，不默认将截图发送云端。

## 8. 验证与未验证

运行记录汇总见codex.md第16节。已执行隔离SQL、离线模型替身、前端组件和构建检查；另提供`verify_retrieval_concurrency`与`verify_retrieval_upgrade`脚本，分别限定55441与55440合成测试实例，防止误操作用户库。

未执行用户5432迁移、真实Embedding/聊天调用、浏览器E2E/视觉验收、实际Redis故障、生产规模/ANN性能、备份恢复。保存密钥或测试通过不代表供应商服务已实机可用。现有FastAPI测试工具与Vite导入路径有上游兼容性警告，未为本轮无关升级依赖。
