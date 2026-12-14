# Agent Team Business Benchmark · v0.3.0 draft

本仓库提供 [Issue #53](https://github.com/Prism-Shadow/penguin-harness-community/issues/53) 的任务数据、模拟市场和参考环境。题包包含题干、评分标准和任务配置。

同时检出 `penguin-harness-benchmark` 的评审分支或已合并版本，其中应包含 `packages/agent-team-business/`。两个仓库并排检出时默认识别题包。其他目录布局请向 `prepare_harbor.py` 传入 `--package /path/to/penguin-harness-benchmark/packages/agent-team-business`。复跑时记录运行器、题包和共享 PenguinHarness 适配器各自的 commit。

## 业务场景与评测用途

题包包含 **4 类业务工作流、5 个可运行 Case**。按客户委托的业务工作和交付物划分场景，用 Case 标识具体的一套数据和经营规则。

| 业务工作流 | 客户验收的交付物 | Case / 运行参数 | 评测用途 |
|---|---|---|---|
| 独立订单分析 | 按客户指定口径计算的订单指标 | CASE-001 · `dev`（20 笔）<br>CASE-002 · `test`（20 笔） | 001 调试报价、交付与结算。002 在固定开业成本和产能限制下检验选单与盈利。 |
| 发票回款对账 | 按发票列出的应收与实收差额 | CASE-003 · `reconciliation`（9 笔） | 检验两路资料的独立核对与交接。 |
| 账单报告更正 | 更正后的账单总额及相对初稿的变动额 | CASE-004 · `revision`（9 笔） | 检验客户变更后的版本交接、返工和成本。 |
| 库存与物流履约评估 | 每个 SKU 是否满足库存和到货要求 | CASE-005 · `dispatch`（9 笔） | 检验多单并行时的共享产能分配和截止期管理。 |

CASE-001 与 CASE-002 使用不同需求清单和经营规则，共享独立订单分析流程。CASE-001 的 20 笔需求包含 8 条参考 Data Analysis Bench、7 条参考 GDPval 和 5 条原创需求。CASE-002 使用 20 条原创需求。

样例的叙述、客户、记录、预算和交付期限均为本项目创建。使用固定种子和需求 ID 生成输入记录。每个需求独立生成，改变其他需求的顺序不会改变该需求的输入。客户和商品数据不代表真实交易。每个 Case 从 1,000 模拟美元开始，`dev` 和 `test` 在 24 个模拟日内分批出现 20 个潜在订单。团队可自主决定报价和承接数量。

CASE-002 的经济规则为 `formal-capacity-v1`。开业时扣除 300 模拟美元，每四日窗口提供 3 个产能单位。成单立即扣费并预留订单的产能，窗口结束时重新分配。预算较高的订单也可能有较高成本和产能要求。费率、可用产能和期限在报价前可见，客户保留价由评测端持有。

协作场景使用 `collaboration-v1`。第 1、6、11 日开始新的订单批次，最后一笔订单最迟第 15 日到期。开业扣除 250 模拟美元。公开预算是估计值，报价可能被拒。每天全公司共用 2 个工作槽，一次有效的阶段提交或最终交付占用 1 个。依赖阶段必须在此前的模拟日验收，新阶段才会开放输入。返工场景每次有效的更正提交扣 6 模拟美元。单 Agent 与团队使用相同的市场协议。市场记录可验收的交接，实际团队参与由运行轨迹和用量凭证确认。

数据清理、表格指标、费用复核、跨源整理和客户支持统计等设计来自公开任务类型。以 Data Analysis Bench 的 [Sec A](https://github.com/Prism-Shadow/penguin-harness-benchmark/tree/main/packages/penguinharness-benchmark-sec-a) 已收录题目为基础，`pattern` 对应 PrepBench、DABstep、MultiHiertt、SpreadsheetBench、FDABench、HarveyLab/REPS、LongDA 和 Spider2-Lite 的任务思路。GDPval 用于参考专业工作中的客户情境和交付形式。这里提供独立生成的替代数据，没有随包分发上游题干、数据文件或参考答案。[Data Analysis Bench](https://github.com/Prism-Shadow/rag-bench-essential) · [GDPval](https://huggingface.co/datasets/openai/gdpval) · [上游素材声明](https://github.com/Prism-Shadow/rag-bench-essential/blob/main/THIRD_PARTY_NOTICES.md)

## 本地运行

要求 Python 3.11 或更新版本，使用标准库。以下命令在本目录执行。

```bash
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
run_dir="$(mktemp -d)"
PYTHONDONTWRITEBYTECODE=1 python3 run.py demo --case dev --seed 17 --out "$run_dir/dev"
PYTHONDONTWRITEBYTECODE=1 python3 run.py settle --audit "$run_dir/dev/audit.json" --usage "$run_dir/dev/usage.json"
```

`demo` 在 CASE-001 交付一笔订单，在其余 Case 用参考策略完成全周期。脚本使用固定成本凭证核对结算流程。CASE-002 的难度校验运行方式为 `python3 calibrate.py --seed 11 --seed 18 --seed 27`。

本地试跑三个协作 Case：

```bash
run_dir="$(mktemp -d)"
for case_id in reconciliation revision dispatch; do
  PYTHONDONTWRITEBYTECODE=1 python3 run.py demo --case "$case_id" --seed 17 \
    --out "$run_dir/$case_id"
  PYTHONDONTWRITEBYTECODE=1 python3 run.py settle --audit "$run_dir/$case_id/audit.json" \
    --usage "$run_dir/$case_id/usage.json"
done
```

操作方可以用 `python3 run.py market --case dev --seed 17 --run-id trial-1 --audit /path/to/audit.json` 运行一个市场实例。标准输入每行一条 JSON 请求，标准输出逐条返回 JSON 回复。关闭输入时写出账本。账本输出必须为新文件。每个 trial 使用独立进程、独立 ID 和不同的账本路径。

| 动作 | 请求字段 | 结果 |
|---|---|---|
| `market` | 无 | 当前模拟日与可报价的需求。 |
| `details` | `id` | 输入记录、指标定义、目标分类、费用和交付期限。 |
| `quote` | `id`、`price_cents` | 按该客户的保留价确定是否接受。每条需求只有一次报价机会。成单立即扣除公开费用。 |
| `deliver` | `id`、`artifact` | 对实际交付物验收。交付物形如 `{"metrics":{"amount":1234,"count":6}}`，键和值须与题目一致。验收通过才结算订单。 |
| `finance` | 无 | 成交与订单状态，以及外部资源计费前的现金。 |
| `advance` | `days` | 按指定正整数推进模拟日，处理过期订单。不能超过第 24 日。 |

示例请求为 `{"action":"market"}`。订单被拒或过期时，已经发生的成本仍计入。整数金额均以美分计。比例指标用基点，1% 为 100 基点。

协作场景的 `details` 返回每个阶段的开放日、截止日、依赖及就绪状态。对就绪阶段，它也返回输入和已验收的依赖产物。用 `{"action":"submit","id":"…","stage":"…","artifact":{"metrics":{"…":123}}}` 提交中间交接，用 `deliver` 提交最终报告。完整协议见 [协作 API](harbor_files/collaboration-instructions.md)。

## 评测侧结算

实际运行时，市场和账本由操作方启动和保管。被测团队通过动作协议经营。Harbor 将市场程序、场景清单和种子放在独立容器，结算凭证留在宿主机。

`settle` 使用评测侧生成的 JSON 用量凭证。凭证需要给出相同 `run_id`、`pricebook_version`（当前为 `usd-cents-v1`）、`model_cents`、`compute_cents`、`labor_cents`、`tools_cents`。四项成本都必须显式提供。可选的 `refunds` 是已结算订单 ID 到退款金额的映射。模型成本应覆盖所有成员调用，算力与工具成本应按同一实验费率换算，人力零成本也需由操作方记录。当前结算器接收已换算金额，实际模型费率、资源计量、人工介入记录及其凭证归档由运行侧负责。缺失用量凭证或字段时，命令报错且不给分。

净利润以验收通过的结算金额为起点，依次扣除退款、订单费、固定开业成本、返工费、模型、算力、人力和工具成本。至少一笔扣除退款后仍有收入的订单、净利润大于零且期末现金非负时，`reward` 为 1。账本保存报价、产物及依赖的 SHA-256、状态和结算金额。协作 Case 还输出接单数、按期验收数和返工费用，用于比较结果。

## Harbor 0.23.0

从本目录执行。每次试验生成一个独立的本地任务目录。正式场景的种子、资金审计和成本凭证由评测方保管。

```bash
export PYTHONPATH="$PWD"
trial_root="$(mktemp -d)"
python3 prepare_harbor.py --case dev --seed 17 --run-id oracle-dev --out "$trial_root/dev"
uvx --from harbor==0.23.0 harbor run -p "$trial_root/dev/tasks" -a oracle \
  --verifier harbor_verifier:MarketVerifier \
  --verifier-kwarg "report_dir=$trial_root/dev/private-reports" \
  --verifier-kwarg mode=reference -k 1 -n 1 -o "$trial_root/jobs" -y
```

将 `--case dev` 改为 `test`、`reconciliation`、`revision` 或 `dispatch` 可验证其他场景。Oracle 在协作场景里按预估贡献报价，并按阶段截止日安排每日工作槽。试验使用模拟收入和固定成本凭证。宿主机验证器通过市场容器内的私有 Unix socket 封存账本，报告在阶段目录的 `private-reports/<trial-name>/`。原始 Harbor 结果在 `jobs/`。

### 用模型运行

1. 重新生成任务目录，记录评测场景种子、模型与团队配置、共享适配器 commit。按共享运行说明配置 PenguinHarness，用 `-a penguin_agent:PenguinAgent` 和 `-m` 选择模型，将共享 `agents/` 加到 `PYTHONPATH`。每个试验使用新目录和运行 ID。模型的网络访问应限定在可核算的端点，并由评测端验证覆盖范围。 [共享 Harbor 运行说明](https://github.com/Prism-Shadow/penguin-harness-benchmark/blob/main/README.md#running-a-task-for-agents)
2. 使用验证器默认的 `mode=audit` 封存账本。由宿主机提供已授权的外部计量凭证。除了本地结算所需字段，还要有 `harbor_trial` 和 `evidence`。后者对 `model_cents`、`compute_cents`、`labor_cents`、`tools_cents` 各提供一个可追溯的凭证引用。团队计量需要覆盖主 Agent、子 Agent 和经由其他模型端点的调用。
3. 通过 `python3 settle_harbor.py --trial <trial/result.json> --audit <business-audit.json> --usage <trusted-usage.json>` 输出正式评分。结果中的 `adapter_diagnostics` 保留适配器报告的用量和成本信息供复核。正式分数使用外部成本，不能用 Oracle 的测试费率或缺失成本的运行作为基线。

基线比较按同一 Case、种子、价目表和资源上限运行单 Agent 与 Agent Team，并按 Case 报告两者的差异。团队是否实际使用至少两名成员，需要通过轨迹及用量证据确认。

协作 Case 可通过上述 PenguinHarness 适配器运行。同一批种子下，用 `demo` 复核规则策略，再比较具备任务级上下文的单 Agent 和自主分派的团队。归档模拟净利润、按期验收数除以接单数、返工费、模型和算力成本，以及实际运行时长。模拟日内的节点只能证明依赖与排程可行，实际并行度从运行轨迹计算。

### 宿主机计量基线

`baseline_agent:PilotAgent` 用于 `dev` 和 `test`，使用本机 PenguinHarness 已配置的 OpenAI Chat 兼容模型。
模型请求由宿主机发送。两组都由模型选择订单、报价和推进经营日。每次报价轮次最多选两笔订单。客户接受报价后，单 Agent 在同一会话发起分析查询，团队把该订单派给独立会话中的分析员。两组使用相同的只读计算器执行模型选择的查询，并以计算结果交付。每次 trial 最多 20 次调用，每次输出最多 640 Token。

```bash
export PYTHONPATH="$PWD:$PWD/../penguin-harness-benchmark/agents"
trial_root="$(mktemp -d)"
run_id=pilot-test-107-team
stage="$trial_root/$run_id"
python3 prepare_harbor.py --case test --seed 107 --run-id "$run_id" --out "$stage"
uvx --from harbor==0.23.0 harbor run -p "$stage/tasks" -a baseline_agent:PilotAgent \
  -m qwen-token-plan/qwen3.8-flash --ak variant=team --ak "run_id=$run_id" \
  --ak "report_dir=$stage/private-reports" --verifier harbor_verifier:MarketVerifier \
  --verifier-kwarg "report_dir=$stage/private-reports" \
  -k 1 -n 1 --job-name "$run_id" -o "$trial_root/jobs" -y
```

每次请求在发送前写入开始事件，收到服务端用量后写入计量事件。两条事件通过请求序号关联。用量不完整的 trial 缺少正式凭证。完整的计量日志、计量说明和 `trusted-usage.json` 保存在 `private-reports/<trial-name>/`，可直接供 `settle_harbor.py` 使用。

基线使用统一的模拟费率 `pilot-usd-v1`。每百万输入及输出 Token 分别计 2 和 8 模拟美元，缓存输入使用相同费率。算力按预留的 2 核乘以宿主机观测的活动墙钟时间，每核每小时计 0.30 模拟美元，每类费用汇总后向上取整至美分。宿主机基线只提供市场与内置计算器，人工介入和付费工具为零。模型费用代表按实际 Token 用量折算的经营成本，订阅账单使用供应商自己的计费规则。
