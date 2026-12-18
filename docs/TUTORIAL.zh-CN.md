# Super RSI 实战教程

语言：[English Tutorial](TUTORIAL.md) | 中文教程

本教程提供三个可直接照搬执行的端到端演练，涵盖 `perf` 性能调优、`heal` 自修复 + 对抗反例固化、以及多支线 Pareto / 近端防抖动 / `escalate` 接管，同时附带 Python、Go、Rust、Node.js 的低方差基准与差分等价脚本模板。

## 目录

- [实战 1：性能调优闭环（`perf`）](#实战-1性能调优闭环perf)
- [实战 2：缺陷自修复 + 对偶切平面反例固化（`heal`）](#实战-2缺陷自修复--对偶切平面反例固化heal)
- [实战 3：多支线 Pareto、近端势垒与 `escalate` 停机接管](#实战-3多支线-pareto近端势垒与-escalate-停机接管)
- [编写低方差基准与差分等价脚本](#编写低方差基准与差分等价脚本)
- [Tier 4 独立审阅、安全合入与清理](#tier-4-独立审阅安全合入与清理)
- [常见门控拒绝报错排查](#常见门控拒绝报错排查)

---

## 实战 1：性能调优闭环（`perf`）

假设你的仓库 `/tmp/demo-perf` 中 `src/matcher.py` 存在 `O(n²)` 查找热点，已有测试位于 `tests/`，基准脚本 `bench/run.py` 输出 `latency_ms=<float>`。

### 第 1 步：初始化隔离运行（`Π_C`）

```bash
RSI="python3 /path/to/super-rsi/scripts/rsi_loop.py"
REPO="/tmp/demo-perf"

$RSI init "$REPO" \
  --mode perf \
  --run-id matcher-speedup \
  --target "将匹配器中位延迟降低至少 40%" \
  --direction lower \
  --metric-name latency_ms \
  --target-gain 0.40 \
  --eta 0.5 \
  --max-null-steps 3
```

此时会发生两件事：
- 在 `$REPO/.super-rsi/matcher-speedup/state.json` 锁定当前 `HEAD` 作为基线 `base_sha`。
- 在 `$REPO/.super-rsi/matcher-speedup/worktrees/main` 创建分支 `rsi/matcher-speedup/main` 的独立 `git worktree`，你的主工作区保持完全干净。

### 第 2 步：冻结评测面（`freeze-eval`）

```bash
RUN_DIR="$REPO/.super-rsi/matcher-speedup"

$RSI freeze-eval "$RUN_DIR" \
  --immutable tests bench \
  --test-cmd "pytest -q" \
  --bench-cmd "python3 bench/run.py" \
  --diff-cmd "python3 bench/check_equivalence.py" \
  --metric-regex "latency_ms=([0-9.]+)"
```

`freeze-eval` 会递归计算 `tests/` 与 `bench/` 下所有文件的 SHA-256 哈希。后续任何轮次只要修改、删除或在冻结目录内塞入未登记文件，Tier 1 都会直接以 `immutable_eval_tampered` 拒收。

### 第 3 步：采集基线分布并检验方差（`M_E`）

```bash
$RSI baseline "$RUN_DIR" --runs 7 --warmup 2 --max-cv 0.15
```

查看 `rounds/00-baseline.json`，重点核对两件事：
1. `bench_stats.median` 与 `bench_stats.p95` 是否与 Profiler 热点一致。
2. `warnings` 是否为空。若出现 `noisy_baseline: benchmark CV=... exceeds max_cv=0.15`，**先稳定基准脚本再优化**（加大单次循环负载到 100–500 ms、固定随机种子、关闭后台高占用进程、增加 `--warmup`）。

### 第 4 步：修改前事前登记提案（`G`）

写代码之前，必须先登记策略假设、对比过的备选方案、预期收益 `--pred-gain` 以及改动半径预算：

```bash
$RSI propose "$RUN_DIR" \
  --round 1 \
  --branch main \
  --hypothesis "按 key 前缀预建哈希索引，将 O(n^2) 扫描降至 O(n)" \
  --pred-gain 0.45 \
  --move-type narrow \
  --max-files 2 \
  --max-loc 60 \
  --alternatives "给单次查询加 lru_cache 缓存; 用 Rust 扩展重写匹配器"
```

由于 `pred_gain` 事前写入了 `rounds/01-proposal.json`，后续无法事后调低预期来虚高 `rho_t`。

### 第 5 步：仅在隔离 worktree 中编码

只在以下路径修改代码：

```text
/tmp/demo-perf/.super-rsi/matcher-speedup/worktrees/main/src/matcher.py
```

### 第 6 步：运行外生四级词典序验证（`S`）

可附加 `--adversarial-cmd` 压测最坏分布（高偏斜 key、冷启动缓存、长尾大载荷）：

```bash
$RSI verify "$RUN_DIR" \
  --round 1 \
  --branch main \
  --runs 7 \
  --warmup 2 \
  --eta1 0.15 \
  --min-ci-gain 0.03 \
  --adversarial-cmd "python3 bench/stress_worst_case.py" \
  --json
```

`rounds/01-gate.json` 关键字段解读：

| 字段 | 含义 |
|---|---|
| `lexicographic_gate.tier_1_hard_constraints` | 哈希无篡改 + 非空改动在预算内 + 测试/差分/反例全退出码 `0` 才为 `true`。 |
| `bench_eval.bootstrap.ci_low` | 1000 次确定性 Bootstrap 采样后的 **95% 置信区间下界**（相对改善比例）。 |
| `actual_gain` | `max(0.0, ci_low)`，以保守下界而非单次最好成绩计数。 |
| `rho_t` | `actual_gain / pred_gain`，须达到 `--eta1`（默认 `0.15`）。 |
| `proximal.net_proximal_gain` | `actual_gain - penalty`，必须严格 `> 0`。 |
| `decision` | `accept` 或 `null_step_rollback`。 |

### 第 7 步：执行提交或回滚并检查出口（`V`）

```bash
$RSI apply-decision "$RUN_DIR" --round 1
$RSI status "$RUN_DIR" --json
```

- `accept`：自动提交到 `rsi/matcher-speedup/main` 分支；当 `best_gain >= target_gain`（`0.40`）时，`status` 返回 `"exit": "final_ready"`。
- `null_step_rollback`：强制执行 `git reset --hard HEAD` + 清理未跟踪文件，收缩 `trust_radius`，并把失败签名写入 `rejected_history`。

---

## 实战 2：缺陷自修复 + 对偶切平面反例固化（`heal`）

本演练展示对偶切平面分离（`A`）如何识破“硬编码特判糊弄原用例”的伪修复，并把反例永久沉淀进硬约束集 `F(C)`。

### 第 1 步：初始化 `heal` 模式并锁定复现命令

```bash
$RSI init "$REPO" \
  --mode heal \
  --run-id fix-divzero \
  --target "消除 safe_divide 在任意零分母输入下的 ZeroDivisionError"

RUN_DIR="$REPO/.super-rsi/fix-divzero"

$RSI freeze-eval "$RUN_DIR" \
  --immutable tests \
  --test-cmd "pytest -q" \
  --repro-cmd "pytest -q tests/test_repro_divzero.py"

$RSI baseline "$RUN_DIR" --repro-runs 3
```

确认 `baseline.repro.fail_rate > 0.0`（确定性 Bug 为 `1.0`，偶发 flaky Bug 为 `0.33–1.0`）。

### 第 2 步：第 1 轮伪修复被对抗探测击穿

假设第 1 轮补丁只特判了复现用例里的 `(10, 0)`。用 `--adversarial-cmd` 构造覆盖负数和零分子的对抗探针：

```bash
$RSI propose "$RUN_DIR" --round 1 --hypothesis "处理零分母输入" --pred-gain 1.0 --move-type narrow
# ... 在 worktree 中修改代码 ...

$RSI verify "$RUN_DIR" \
  --round 1 \
  --repro-runs 3 \
  --adversarial-cmd "python3 -c 'import src.app as a; assert a.safe_divide(-5, 0) is None and a.safe_divide(0, 0) is None'" \
  --json
```

对抗探测失败，Tier 1 输出 `active_separating_cut`。立即回滚第 1 轮：

```bash
$RSI apply-decision "$RUN_DIR" --round 1
```

### 第 3 步：将有效反例永久固化进 `F(C)`

把最小确定性复现用例保存为独立文件（例如 `tests/test_rsi_cut_r01.py`），执行 `promote-cut`：

```bash
$RSI promote-cut "$RUN_DIR" \
  --branch main \
  --path tests/test_rsi_cut_r01.py \
  --cmd "pytest -q tests/test_rsi_cut_r01.py"
```

`promote-cut` 会自动完成三件事：
1. 计算 `tests/test_rsi_cut_r01.py` 的 SHA-256 并加入 `frozen_eval.hashes` 锁定。
2. 自动同步该反例文件到所有兄弟 Pareto 支线 worktree。
3. 将 `pytest -q tests/test_rsi_cut_r01.py` 追加进 `frozen_eval.promoted_cuts`，后续每一轮 `verify` 在 Tier 1 强制运行。

### 第 4 步：第 2 轮修复真正不变量并收敛

登记第 2 轮提案，实现真正的根因修复（`if b == 0: return None`），运行 `verify --round 2 --repro-runs 5` 和 `apply-decision --round 2`，`status` 切换为 `"exit": "final_ready"`。

---

## 实战 3：多支线 Pareto、近端势垒与 `escalate` 停机接管

不确定该做“热路径局部微修”还是“跨模块重构（`pivot`）”时，通过 `branch` 维护有界 Pareto 存档（受 `--max-branches` 限制，默认 3）：

```bash
$RSI branch "$RUN_DIR" batched-rewrite --from-branch main
```

现在可以并行探索两条独立 worktree：
- `worktrees/main`：使用 `--move-type narrow`（近端惩罚系数 `0.02`，严格受 `--max-files` / `--max-loc` 约束）。
- `worktrees/batched-rewrite`：使用 `--move-type pivot`（放宽硬行数上限，但面临 6 倍陡峭的 Tier 3 近端惩罚 `scale = 0.12`）。

如果一次 `pivot` 改了 4 个文件、300 行代码却只换来 4% 加速：
- Tier 1 通过（测试全绿）。
- Tier 2 通过（`ci_low = 0.04 >= 0.03`）。
- **Tier 3 拦截**（`proximal_barrier_failed`：`actual_gain <= proximal_penalty`），阻止为蝇头提速大幅拉高维护成本。

当所有活跃支线连续零步回滚均达到 `max_null_steps`（默认 3）时，`status` 会给出：

```json
{
  "three_exit": {
    "exit": "escalate",
    "reason": "all branches reached max_null_steps (3); hand conditional tradeoffs to human owner"
  }
}
```

此时停止继续盲改，查阅 `state.json["rejected_history"]`，向人类决策者输出条件化权衡选项（例如加数据库索引、改接口支持批处理、或调整 SLA 目标）。

---

## 编写低方差基准与差分等价脚本

高噪声基准会破坏信赖域裁决。编写 `bench-cmd` 请遵守三条原则：
1. 每次调用内部循环足够的次数，使单次耗时落在 **100–500 ms**（摊平进程启动抖动）。
2. 固定输入样本与随机种子。
3. 在标准输出末尾打印清晰的可正则提取行（如 `latency_ms=42.1500`）。

### Python（`bench/run.py`）

```python
import time
from src.matcher import match_all

FIXTURES = [("key_%d" % i, i) for i in range(2000)]

t0 = time.perf_counter()
for _ in range(20):
    match_all(FIXTURES, "key_1999")
elapsed_ms = (time.perf_counter() - t0) * 1000.0
print(f"latency_ms={elapsed_ms:.4f}")
```

### Go（`--metric-regex "([0-9.]+)\s+ns/op"`）

```bash
go test -run=^$ -bench=BenchmarkMatcher -benchtime=300ms ./pkg/matcher
```

### Rust（`--metric-regex "time:\s+\[[0-9.]+\s+\w+\s+([0-9.]+)"`）

```bash
cargo bench --bench matcher_bench -- --noplot
```

### Node.js（`bench/run.mjs`）

```javascript
import { performance } from "node:perf_hooks";
import { parsePayload } from "../src/parser.js";

const payload = "x".repeat(50_000);
const t0 = performance.now();
for (let i = 0; i < 200; i++) parsePayload(payload);
console.log(`latency_ms=${(performance.now() - t0).toFixed(4)}`);
```

### 差分等价校验脚本（`bench/check_equivalence.py`）

在 `freeze-eval` 之前，先用未修改的基线版本生成一份 `bench/golden.json`，再把 `bench/golden.json` 和 `bench/check_equivalence.py` 一同冻结：

```python
import json
from pathlib import Path
from src.matcher import match_all

golden = json.loads(Path("bench/golden.json").read_text(encoding="utf-8"))
for case in golden:
    actual = match_all(case["items"], case["target"])
    assert actual == case["expected"], f"用例 {case['id']} 输出漂移: {actual!r} != {case['expected']!r}"
```

---

## 实战四：大型 Monorepo 多轮对抗加固（`harden` 模式，`v0.2+`）

当仓库现有测试已经全绿（例如多包 pnpm/TypeScript 或 Rust Monorepo），希望持续挖掘深层边界 Bug 并逐轮固化回归时：

```bash
# 1. 一键体检仓库环境并获取推荐启动命令
python3 "$RSI" doctor "$REPO"

# 2. 使用 --run-root 把 worktree 放到仓库外，避免 1GB+ node_modules/target 干扰仓库扫描器
python3 "$RSI" init "$REPO" \
  --mode harden \
  --run-id mono-harden \
  --run-root "$HOME/.cache/super-rsi" \
  --setup-cmd "pnpm install --frozen-lockfile --prefer-offline" \
  --target "多轮对抗加固解析器与同步边界"

RUN_DIR="$HOME/.cache/super-rsi/mono-harden"
WT="$RUN_DIR/worktrees/main"

# 3. 冻结测试路径并配置前置构建门控（自动忽略 node_modules / dist 等构建缓存）
python3 "$RSI" freeze-eval "$RUN_DIR" \
  --immutable packages/core/src/parser \
  --build-cmd "pnpm --filter @app/core build" \
  --test-cmd "pnpm --filter @app/core test"

python3 "$RSI" baseline "$RUN_DIR" --timeout 600

# 4. 构造新对抗反例并强制验证在当前 HEAD 上确实打红（--expect-fail）
python3 "$RSI" promote-cut "$RUN_DIR" \
  --path packages/core/src/parser/escape.rsi-cut.test.ts \
  --cmd "pnpm --filter @app/core exec vitest run src/parser/escape.rsi-cut.test.ts" \
  --expect-fail

# 5. 登记提案 -> 在 $WT 内修复 -> 外生校验（完整日志写入 rounds/01-*.log）-> 提交
python3 "$RSI" propose "$RUN_DIR" --round 1 --hypothesis "封堵 Shell 转义绕过" --pred-gain 1.0 --max-files 2 --max-loc 80
python3 "$RSI" verify "$RUN_DIR" --round 1 --timeout 600 --json
python3 "$RSI" apply-decision "$RUN_DIR" --round 1

# 6. 记录独立 Tier 4 审查、导出 PR 证据表，并在人类确认合并后一键清理
python3 "$RSI" record-review "$RUN_DIR" --status approved --reviewer super-code-review --notes "无阻塞缺陷"
python3 "$RSI" report "$RUN_DIR" --pr-markdown
python3 "$RSI" cleanup "$RUN_DIR" --keep-branch main --keep-logs
```

---

## Tier 4 独立审阅、安全合入与清理

Super RSI 绝不会自动修改你的主分支。当 `status` 返回 `final_ready` 后按以下步骤交付：

1. **生成合并前证据包与主分支漂移检查**：
   ```bash
   python3 "$RSI" report "$RUN_DIR" --pr-markdown
   ```
2. **执行 Tier 4 独立对抗审查**（如 `super-code-review`）审阅 `git -C "$REPO" diff <base_sha>..rsi/<run-id>/<winning-branch>`，并通过 `record-review --status approved|rejected|degraded` 持久化结论。
3. **人类明确确认后合入目标分支**：
   ```bash
   git -C "$REPO" merge --no-ff rsi/<run-id>/<winning-branch>
   ```
4. **一键清理隔离 worktree 与临时分支**：
   ```bash
   python3 "$RSI" cleanup "$RUN_DIR"
   ```

---

## 常见门控拒绝报错排查

| 错误码 | 真实原因 | 解决方式 |
|---|---|---|
| `immutable_eval_tampered` | 冻结的测试/基准文件被改动、删除，或在冻结目录中新增了未登记文件。 | 严禁修改冻结路径；新反例写入独立文件后用 `promote-cut` 锁定。 |
| `noisy_baseline` | `baseline` 阶段 `CV > max_cv`。 | 增加单次基准计算量至 100–500 ms、固定随机种子、增加 `--warmup`、关闭高负载后台程序。 |
| `insufficient_ci_gain` | 95% Bootstrap 置信下界小于 `min_ci_gain`（默认 `0.03`）。 | 收益落在噪声带内或过小；重新 Profile 寻找更大热点，不要为了过门而调低门槛。 |
| `trust_region_rejected` | `rho_t = actual_gain / pred_gain < eta1`。 | 事前假设高估了瓶颈贡献；修正根因/热点判断后再提新提案。 |
| `proximal_barrier_failed` | 结构改动复杂度惩罚高于实测收益（常见于低收益大 `pivot`）。 | 精简 diff、改为局部 `narrow` 优化，或换更高杠杆的算法改进。 |
| `change_budget_exceeded` | 非 `pivot` 修改超出了 `propose` 登记的 `max_files` 或 `max_loc`。 | 收敛改动范围，或在下一轮显式提交 `pivot` 提案并承担更高近端势垒。 |
