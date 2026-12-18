# Super RSI (`super-rsi`)

语言：[English](README.md) | 中文

[![CI](https://github.com/GoatGit/super-rsi/actions/workflows/ci.yml/badge.svg)](https://github.com/GoatGit/super-rsi/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org)

**Super RSI** 是一款面向编码智能体（Coding Agents）的**有界、可验证递归自我改进（Bounded Recursive Self-Improvement, RSI）**技能与外生门控 CLI。它把代码库自修复、性能调优与迭代工程改造成一套受约束的优化闭环：通过隔离 `git worktree`、SHA-256 冻结评测面、对抗反例生成、信赖域零步回滚和四级词典序门控，确保每一次保留下来的代码修改都经得起确定性复现与统计检验。

> **概念说明**：这里的 `RSI` 指 **Recursive Self-Improvement（递归自我改进）**，不是金融技术分析中的相对强弱指标（Relative Strength Index）。

Super RSI 与 [`super-survey`](https://github.com/GoatGit/super-survey)、[`super-code-review`](https://github.com/GoatGit/super-code-review) 共同构成基于论文 [`如何拒绝AI谄媚人类.md`](https://github.com/GoatGit/super-survey) 的反谄媚决策优化三部曲：

| 技能 | 定位 | 迁移的核心理论机制 |
|---|---|---|
| [`super-survey`](https://github.com/GoatGit/super-survey) | 开放式调研与决策优化 | 目标重构、EVSI 最优停止、序数残差门控 |
| [`super-code-review`](https://github.com/GoatGit/super-code-review) | 只读对抗式代码审查 | 证据分级（`E0`–`E3`）、多镜头反证 |
| **`super-rsi`**（本项目） | 有界可验证的代码自修复与性能调优闭环 | Stackelberg 不可变裁决层、信赖域回滚、原-对偶切平面 |

---

## 为什么需要 Super RSI

普通的自动化“修 Bug / 调性能”循环经常陷入两种对称失效：

1. **奖励黑客 / 自我谄媚（Reward Hacking）** — 当改代码的 Agent 同时拥有裁判权时，最省力的“通过”路径往往是悄悄改弱测试断言、针对复现用例写硬编码特判、从基准测试噪声里挑一次最好成绩报喜，或牺牲边界正确性与内存换取表面提速。
2. **无意义抖动（Chattering）** — 缺乏复杂度势垒和强制回滚机制时，Agent 会保留零实测收益的“看起来更整洁的重构”，或在两套架构方案间反复横跳、空耗轮次。

Super RSI 用 **Stackelberg 双层隔离**解决这两个问题：改代码只能发生在隔离的 `git worktree` 中；而由 **SHA-256 哈希锁定的外生校验器**（`scripts/rsi_loop.py`）负责独立裁决，未通过门控的修改会被强制 `git reset --hard` 回滚。

---

## 核心架构与状态机流程

每一轮迭代都在 `.super-rsi/<run-id>/` 下严格按不可交换的 6 算子顺序推进：

```mermaid
flowchart TD
    A["1. 约束投影与冻结 (Π_C)<br/>init 隔离 worktree + freeze-eval 锁定 SHA-256"] --> B["2. 外生基线取证 (M_E)<br/>复现失败率 + 多轮基准分布与 CV 方差检测"]
    B --> C["3. 原问题列生成 (G)<br/>提出 2-3 条候选路径 + 事前锁定 pred_gain 与预算"]
    C --> D["4. 隔离区编码<br/>仅在支线 worktree 内修改业务代码"]
    D --> E["5. 对偶切平面分离 (A)<br/>边界 / Fuzz / 并发 / 最坏分布 / 差分等价攻击"]
    E -->|"构造出可复现反例"| E1["promote-cut<br/>将反例永久固化进 F(C) 并同步到所有支线"]
    E1 --> F
    E -->|"通过对抗探测"| F["6. 外生四级词典序校验 (S)<br/>Tier 1 硬约束 -> Tier 2 信赖域 ρ_t -> Tier 3 近端势垒"]
    F -->|"accept"| G["apply-decision: git commit<br/>更新 Pareto 前沿与最优增益"]
    F -->|"null_step_rollback"| H["apply-decision: git reset --hard<br/>收缩 trust_radius 并记录失败签名"]
    G --> I{"7. 三出口停止判定 (V)<br/>rsi_loop.py status"}
    H --> I
    I -->|"continue"| C
    I -->|"final_ready"| J["Tier 4 独立对抗审查<br/>推荐 super-code-review -> 人类确认合入"]
    I -->|"escalate"| K["停止盲改<br/>输出条件化权衡决策树交人类拍板"]
```

---

## 环境要求

- **Python 3.9+**（纯标准库，零第三方依赖，脚本不发起任何网络请求）。
- **Git**（需支持 `git worktree`，Git 2.15+）。

---

## 安装

### 使用 Skills CLI（推荐）

```bash
# 安装到当前项目
npx skills add GoatGit/super-rsi

# 全局安装（所有项目可用）
npx skills add GoatGit/super-rsi -g

# 指定安装到特定 Agent
npx skills add GoatGit/super-rsi -g -a claude-code -y
```

### 手动安装

克隆或复制到全局技能目录：

```bash
git clone https://github.com/GoatGit/super-rsi.git ~/.agents/skills/super-rsi
```

Codex 用户（`~/.codex/skills/`）：

```bash
mkdir -p ~/.codex/skills
rsync -a --delete --exclude='.git' super-rsi/ ~/.codex/skills/super-rsi/
```

验证发现状态：

```bash
npx skills add GoatGit/super-rsi --list
```

---

## 快速上手

### 方式一：通过 Agent 自然语言调用

安装后即可用 `$super-rsi` 显式调用：

- **性能调优（`perf`）**：
  ```text
  $super-rsi 优化 src/parser.py，以 bench/run.py 为基准将 P99 延迟降低至少 30%，冻结 tests/ 目录并保证输出与基线完全等价。
  ```
- **顽固 / 偶发 Bug 自修复（`heal`）**：
  ```text
  $super-rsi 迭代自修复 `pytest tests/test_queue.py -k race` 复现的并发竞态 Bug，补充对抗并发反例并固化回归，连续 5/5 次全过再收敛。
  ```
- **联合修复 + 提速（`joint`）**：
  ```text
  $super-rsi 修复大载荷下的内存暴涨问题，并把端到端处理耗时降低 25%，不得改变现有公共 API 语义。
  ```
- **多支线架构探索（Pareto 存档）**：
  ```text
  $super-rsi 并行探索两条支线：一条做热路径局部微修，一条做批处理索引重构，跑完外生验证后把胜出方案的 diff 和数据给我审阅。
  ```

### 方式二：直接运行外生门控 CLI

所有状态记录与门控裁决均由 [`scripts/rsi_loop.py`](scripts/rsi_loop.py) 确定性执行：

```bash
# 1. 初始化运行目录与隔离 git worktree（不改动你的当前工作区）
python3 scripts/rsi_loop.py init /path/to/repo \
  --mode perf \
  --run-id parser-p99 \
  --target "将解析器 P99 延迟降低 30%" \
  --direction lower \
  --metric-name p99_ms \
  --target-gain 0.30

# 2. 冻结不可变测试/基准文件（SHA-256）并登记外生验证命令
python3 scripts/rsi_loop.py freeze-eval /path/to/repo/.super-rsi/parser-p99 \
  --immutable tests bench \
  --test-cmd "pytest -q" \
  --bench-cmd "python3 bench/run.py" \
  --diff-cmd "python3 bench/check_equivalence.py" \
  --metric-regex "p99_ms=([0-9.]+)"

# 3. 采集基线分布并检查基准方差（CV 过高会自动告警）
python3 scripts/rsi_loop.py baseline /path/to/repo/.super-rsi/parser-p99 --runs 7 --warmup 2

# 4. 修改代码前，事前登记假设、预期增益与变更半径预算
python3 scripts/rsi_loop.py propose /path/to/repo/.super-rsi/parser-p99 \
  --round 1 \
  --branch main \
  --hypothesis "用哈希索引替换热路径中的 O(n) 线性扫描" \
  --pred-gain 0.30 \
  --move-type narrow \
  --max-files 2 \
  --max-loc 80 \
  --alternatives "给扫描结果加记忆化缓存; 改用 C 扩展重写解析器"

# 5. 仅在 /path/to/repo/.super-rsi/parser-p99/worktrees/main/ 中修改代码

# 6. 运行外生四级词典序验证
python3 scripts/rsi_loop.py verify /path/to/repo/.super-rsi/parser-p99 --round 1 --runs 7 --warmup 2 --json

# 7. 根据裁决提交变更，或执行强制零步回滚
python3 scripts/rsi_loop.py apply-decision /path/to/repo/.super-rsi/parser-p99 --round 1

# 8. 查看各支线前沿与三出口停止建议
python3 scripts/rsi_loop.py status /path/to/repo/.super-rsi/parser-p99 --json
```

完整的三个端到端实战演练（含 `perf`、`heal + promote-cut`、多支线 Pareto、`pivot` 防抖动与 `escalate` 接管），请阅读 **[实战教程](docs/TUTORIAL.zh-CN.md)**。

---

## 四级词典序验收门控

低层级得分**绝不可补偿**高层级失败（`Tier 1 > Tier 2 > Tier 3 > Tier 4`），数学定义详见 [`references/gate-model.md`](references/gate-model.md)：

| 层级 | 门控名称 | 强制校验内容 | 失败后果 |
|---|---|---|---|
| **Tier 1** | 非补偿硬约束 `F(C)` | 存在实质代码改动；`immutable_paths` 全部文件 SHA-256 零篡改（禁改、禁删、禁塞入未登记文件）；冻结的 `test_cmd`、`diff_cmd`、已固化反例和本轮 `--adversarial-cmd` 全部返回 `0`；非 `pivot` 修改不超过 `max_files` / `max_loc` 预算。 | 立即 `null_step_rollback` |
| **Tier 2** | 信赖域增益比 `ρ_t` | `heal` 模式：`repro_cmd` 连续 `k/k` 全通过（失败率归零）；`perf`/`joint` 模式：1000 次确定性 **Bootstrap 95% 置信区间下界** `ci_low >= min_ci_gain`（默认 `0.03`）。且均需满足 `ρ_t = actual_gain / pred_gain >= eta1`（默认 `0.15`）。 | 强制回滚并收缩 `trust_radius` |
| **Tier 3** | 近端防抖动势垒 | 实测增益须严格大于复杂度惩罚 `penalty = scale * d² / (2η)`（`d = files/5 + loc/200`）。`keep`/`narrow` 系数为 `0.02`，`pivot` 系数为 `0.12`（6 倍门槛，防止低收益大重构来回折腾）。 | 强制回滚并写入失败历史 |
| **Tier 4** | 独立对抗审查 | 胜出支线合入主分支前，对 `git diff <base_sha>..HEAD` 执行独立代码审查（推荐配合 `super-code-review`）。 | 未审阅不合入 |

---

## CLI 子命令速查

| 命令 | 职责 | 常用参数 |
|---|---|---|
| `init <repo>` | 初始化 `.super-rsi/<run-id>/`（自动写入 `.git/info/exclude`）与隔离 worktree | `--mode heal\|perf\|joint\|harden`, `--target`, `--run-id`, `--base-ref`, `--run-root`, `--setup-cmd`, `--timeout`, `--direction lower\|higher`, `--metric-name`, `--target-gain`, `--eta`, `--shrink-factor`, `--max-branches`, `--max-null-steps` |
| `freeze-eval <run-dir>` | 锁定不可变测试/基准文件的 SHA-256 与外生命令（重跑时不传 `--immutable` 会保留原哈希） | `--immutable <paths...>`, `--build-cmd`, `--test-cmd`, `--bench-cmd`, `--diff-cmd`, `--repro-cmd`, `--metric-regex` |
| `baseline <run-dir>` | 运行基线构建/测试/复现并采集基准分布（完整日志写入 `rounds/00-baseline-*.log`） | `--runs` (7), `--warmup` (2), `--max-cv` (0.15), `--repro-cmd`, `--repro-runs` (3), `--timeout` |
| `branch <run-dir> <name>` | 从指定支线分叉出新的 Pareto 探索 worktree（自动复跑 `--setup-cmd`） | `--from-branch main`, `--skip-setup`, `--timeout` |
| `propose <run-dir>` | 事前登记假设、`pred_gain`、改动类型与半径预算 | `--round`, `--branch`, `--hypothesis`, `--pred-gain`, `--move-type keep\|narrow\|pivot`, `--max-files`, `--max-loc`, `--alternatives` |
| `promote-cut <run-dir>` | 将红队反例测试永久固化进 `F(C)` 并同步所有支线 | `--branch`, `--path`, `--cmd`, `--expect-fail`, `--timeout` |
| `verify <run-dir>` | 运行外生 Tier 1–3 验证并生成 `rounds/NN-gate.json` 与完整日志 | `--round`, `--branch`, `--runs`, `--warmup`, `--repro-runs`, `--timeout`, `--eta1`, `--min-ci-gain`, `--bootstrap`, `--seed`, `--adversarial-cmd`, `--json` |
| `apply-decision <run-dir>` | 通过则提交到支线（保留真实 Git 作者），失败则 `git reset --hard` 并收缩半径 | `--round`, `--commit-msg` |
| `record-review <run-dir>` | 记录 Tier 4 独立审查结论（`approved\|rejected\|degraded`） | `--status`, `--reviewer`, `--notes`, `--branch` |
| `status <run-dir>` | 输出所有支线前沿、反例数、拒绝数、Tier 4 状态与三出口建议 | `--json` |
| `report <run-dir>` | 生成合并前证据包，自动检查主分支漂移、脏文件与合并阻断项 | `--branch`, `--json` |
| `cleanup <run-dir>` | 一键清理隔离 worktree、临时 `rsi/*` 分支并 `git worktree prune` | `--keep-branch`, `--keep-logs` |

---

## 运行目录结构

Super RSI 绝不直接改动你的主工作区，全部运行状态位于 `<repo>/.super-rsi/<run-id>/`：

```text
<repo>/.super-rsi/<run-id>/
├── state.json                 # 基线 SHA、冻结 SHA-256 清单、各支线状态与失败历史
├── rounds/
│   ├── 00-baseline.json       # 基线复现统计、基准样本、CV 方差告警
│   ├── 01-proposal.json       # 事前假设、pred_gain、move_type 与预算
│   └── 01-gate.json           # Tier 1-4 详细裁决、Bootstrap CI、rho_t 与近端净收益
└── worktrees/
    ├── main/                  # 独立分支 rsi/<run-id>/main 的隔离 worktree
    └── <alt-branch>/          # 可选 Pareto 备选支线（受 max_branches 上限控制）
```

---

## 三出口停止规则

1. **`final_ready`（达标收敛）**：存在已验证支线满足目标（`heal` 复现失败率为 0 且测试/反例全绿；`perf` 达到 `target_gain`），进入 Tier 4 独立审阅与人类确认合入。
2. **`escalate`（受限移交）**：所有活跃支线连续零步回滚达到 `max_null_steps`（默认 3），或瓶颈已被证明处于外部协议/数据库结构/硬件层；立即停止盲改，交付条件化权衡方案给人类拍板。
3. **`continue`（继续迭代）**：仍有信赖域余量与正净价值瓶颈，开启下一轮或打包耦合联合块修改。

---

## 文档导航

- **[docs/TUTORIAL.zh-CN.md](docs/TUTORIAL.zh-CN.md)**（[English Tutorial](docs/TUTORIAL.md)）— 三个完整实战演练 + Python/Go/Rust/Node.js 低方差基准与差分脚本模板。
- **[SKILL.md](SKILL.md)** — Agent 执行协议、双层边界与硬约束。
- **[references/gate-model.md](references/gate-model.md)** — 四级门控、Bootstrap 显著性与近端势垒公式。
- **[references/adversarial-probes.md](references/adversarial-probes.md)** — 列生成与对偶切平面反例库。
- **[references/failure-modes.md](references/failure-modes.md)** — 13 种代码 RSI 奖励黑客、审计覆写与伪进化反模式。
- **[CONTRIBUTING.md](CONTRIBUTING.md)** — 开发与贡献指南。
- **[SECURITY.md](SECURITY.md)** — 安全模型与信任边界。
- **[CHANGELOG.md](CHANGELOG.md)** — 版本变更记录。

---

## 本地开发与测试

```bash
python3 -m py_compile scripts/rsi_loop.py tests/test_rsi_loop.py
python3 -m unittest discover -s tests -v
```

## 许可证

MIT，详见 [LICENSE](LICENSE)。
