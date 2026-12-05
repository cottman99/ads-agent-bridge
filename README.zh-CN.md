# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="150" alt="ADS Agent Bridge logo">
</p>

<p align="center"><strong>从明确选中的 Keysight ADS 对象或空白电路出发，直达经过检查的数据与可继续编辑的 DDS 结果。</strong></p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

**ADS Agent Bridge** 是专为 **Keysight ADS**（Design Environment 原理图 / 版图、Data Display Server `DDS` 与 Momentum）打造的开源 **MCP 自动化执行桥接器**（支持 **Windows 与 Linux**）。通过配合 [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime)（`>=0.3.0a1,<0.4`），支持 **Codex**、**Antigravity**、**Claude Code**、**Cursor**、**Pi** 与 **DeepSeek Harness** 使用“指哪打哪” `[@eda:Sn ...]` 短句柄、解码后的 OpenAccess 工程清单（`design_manifest`）、原生 ADS `Transaction` 可撤回修改以及隔离副本仿真，同时确保私有 PDK 与客户工程始终不出 ADS 宿主机。

![射频工程师从空白电路出发，经过仿真得到经过检查的原生结果](docs/assets/readme/ads-engineer-workflow-v3.png)

---

## vNext 执行架构（`0.3.0a1`）

`0.3.0a1` 将 AI 对 ADS 的所有操作明确切分为三种安全边界，全部基于匹配版本的官方 ADS Python 与本地文档执行：

![ADS Agent Bridge v0.3.0a1 三种执行模式 inspect、live_patch 与 copy_solve 架构图](docs/assets/readme/ads-vnext-execution-modes.png)

| 执行模式 | ADS 内部行为 | 可变性与回滚保证 |
| --- | --- | --- |
| **`inspect`** | 在 `eda.context` 自动暴露 `open_cellviews` 与解码后的 OpenAccess `design_manifest`，并在 `sdk_docs` 中索引 `helpers.py` | **严格只读**（零磁盘写入） |
| **`live_patch`** | 绑定实时 DE/DDS 窗口进程，在原生 `Transaction` 内执行修改，配合修复作用域后的 `_cleanup_on_failure`（`undo` / `revert_design` / 分支回滚）与 LIFO 逆序撤销 | **现场可撤回**（绝不隐式保存） |
| **`copy_solve`** | 将目标工作区或 Momentum 输入克隆到受保护兄弟目录运行电路/EM 仿真，校验有限数据行、导出 CSV 并重开原生可编辑 DDS 图表 | **隔离副本**（原工程零污染） |

---

## “指哪打哪”选择弹窗与 Context 插件

在 ADS 原理图、版图、Library 树或 DDS 窗口中选中目标，在弹窗内输入一句话备注后，即可将极简 `[@eda:Sn ...]` 短句柄贴入任意 AI 对话窗口。

![从 ADS 点选、弹窗分流到跨端粘贴并验证执行的四步工作流](docs/assets/readme/vnext-point-and-ask-flow.png)

- **三键分流交互**：`Enter`（复制本条 `single`）、`+ 暂存`（静默加入 50 条环形队列 `none`）、`Ctrl+Enter`（整批合并复制 `batch`）。
- **OpenAccess 清单与旧版兼容**：绑定后自动加载工程结构清单，同时也 100% 兼容经典右键菜单 **Copy ADS Context**（`ADS_CONTEXT` / `EDA_CONTEXT:v2:` 可读 JSON + 校验和与 Base64 格式）。
- **标准交互步骤**：
  1. 在 ADS 原理图、版图、Library 树或 DDS 中选中目标。
  2. 唤起选择弹窗（或右键点击 **Copy ADS Context**）。
  3. 将 `[@eda:Sn ...]` 或 `EDA_CONTEXT:v2:` 文本贴入 Codex、Antigravity、Claude Code、Cursor 或 DeepSeek Harness 并说明需求。
  4. 核对 Agent 回读的器件参数、回滚状态或新生成的原生 DDS 图表。

详细规则请见 [上下文交互契约](docs/CONTEXT_INTERACTION.md)、[截图操作指南](docs/CONTEXT_GUIDE.md)，或[下载 ADS-Context-Guide.pdf](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf)。

---

## 10 秒快速安装与接入

前置条件：已授权的 **Keysight ADS**（**ADS 2025+** 稳定支持，**ADS 2024 Update 2** 预览支持）、Windows 或 Linux、Python `>=3.10`。

```console
pipx install ads-agent-bridge
ads-agent setup
ads-agent quickstart
```

- 安装 `ads-agent-bridge` 会自动拉取兼容版本 `eda-bridge-runtime>=0.3.0a1,<0.4`，无需手动另装第二个 Python 包。
- `ads-agent setup` 会显式列举本机 ADS 安装路径供确认，安装 DE/DDS 双端插件（`ads-agent addon install --profile both`）与配套 Skills。
- `ads-agent quickstart` 会依次校验本地文档检索、插件注册、临时工作区创建、最小 AC 仿真与数据集回读。

如机器未预装 `pipx` 或适用版本 Python，可直接使用版本化引导脚本（自动创建隔离环境，不覆盖系统 Python）：[Linux 安装脚本](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.sh) · [Windows PowerShell 脚本](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.ps1)。

### 接入 AI 客户端（Codex / Antigravity / Claude Code / Cursor / DeepSeek Harness）

```json
{
  "mcpServers": {
    "eda-bridge-runtime": {
      "command": "eda-runtime",
      "args": ["mcp", "serve", "--surface", "vnext"]
    }
  }
}
```

若 ADS 运行在远程 Linux 服务器上，在 ADS 宿主机注册后由 Runtime 托管拉起即可（也可显式运行 `ads-agent runtime serve`）；常用直接操控命令：

```console
ads-agent --pretty launch --workspace /path/to/MyWorkspace_wrk
ads-agent --pretty status
ads-agent disconnect
ads-agent addon uninstall
```

---

## 原生 ADS 实测证据与性能基准

> **对比口径说明：** 下方数据均为可丢失合成测试工作区中的受限工程观察值，**不是完整产品对比**，也不代表通用性能保证。

### “空白电路 → 仿真 → 双页原生 DDS” 完整闭环

| ADS 中搭建的电路 | DDS 中留下的可编辑结果 |
| --- | --- |
| ![公开验收中搭建的原生 ADS 原理图](docs/assets/readme/ads-native-schematic.png) | ![由验收数据集创建并可继续编辑的原生 ADS Data Display 页面](docs/assets/readme/ads-native-dds.png) |

公开的 ADS 2026 Update 2.1 验收完整跑通了以下流程：

- 从空白工作区新建 6 实例 AC 电路并完成仿真，返回 **31** 行有限数据集结果；
- 导出 CSV 并创建包含矩形图与极坐标图的双页原生 DDS 报告，保存关闭后全新重开校验通过；
- 四阶段受管 Runtime 计划总耗时 **4.312 秒**；
- 支持从 **Copy ADS Context** / `[@eda:Sn ...]` 选中的既有电路或 Momentum 输入出发，在受保护兄弟副本上运行仿真（[脱敏验收记录](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md)）。

### 毫秒级现场可控修改与局部回滚（`0.1.0a48` 实测基线）

![ADS 和 AEDT 中现场可控微调延迟对比图](docs/assets/readme/supervised-live-edit-latency.png)

| ADS 2026 Update 2.1 实时现场操作 | 实测耗时 | 行为保证 |
| --- | ---: | --- |
| 热态参数修改 | **93–187 ms** | 在当前已绑定窗口内即时回读验证 |
| 创建电阻 + 带标号连线 + 回读 | **253 ms** | 使用 ADS 原生事务包装 |
| 精确幂等重放 | **3 ms** | 零重复器件创建 |
| 局部补丁回滚（不隐式保存） | **21 ms** | 仅移除该补丁创建/修改的对象 |

Codex 与 Pi Agent 均独立通过了创建、重放与局部回滚契约验证（[现场编辑脱敏证据](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)）。

### ADS 2027 无界面 AC 与知识可靠性对照

| 基准测试集 | EDA Runtime MCP + Skills | 官方 ADS MCP | 详情与数据 |
| --- | ---: | ---: | --- |
| 无界面 AC 执行（`Codex` + `Pi`） | 4/6（受管原生执行中位 **2.379 s**） | **6/6**（Agent 轮次更短） | [方法与数据](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| 知识检索与路线可靠性（`K1`/`K3`/`K6`） | **18/18** | 12/18 | [方法与数据](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 无界面 AC 基准测试耗时对比](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 按任务、产品入口与 Agent 区分的知识可靠性对比](docs/assets/readme/ads2027-knowledge-benchmark.svg)

完整机读摘要文件：[ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json)。需注意，该组实验属于小规模隔离回归检查，未覆盖安装流程、DE/DDS 插件体验、GUI 会话控制与全部 EM 求解场景，因此**不是完整产品对比**。

---

## 你可以直接向 Agent 提出的工程任务

| 自然语言请求示例 | ADS Agent Bridge 执行核验项 |
| --- | --- |
| “本机装了哪些 ADS 版本，各自支持什么？” | 枚举所有 ADS 安装路径、显式确认版本并探查实装能力 |
| “查一下当前 ADS 版本的官方 Python API。” | 在版本隔离的本地私有索引及 `helpers.py` 中检索权威源码片段 |
| “先只读检查我选中的 `[@eda:S1 R1]`。” | 读取解码后的 OpenAccess `design_manifest`、`open_cellviews` 与器件参数 |
| “在当前打开的原理图里先加一段电路，先别保存。” | 在精确会话指纹内通过原生事务执行 `live_patch`，立即回读并保留撤销权 |
| “在不改动原工程的前提下做扫参或跑 Momentum。” | 克隆到隔离兄弟目录运行 `copy_solve`，核验数值行后重开原生 DDS |
| “断开控制连接但保留 ADS 窗口继续运行。” | 区分客户端 `disconnect` 与带身份核验的 `shutdown` |

详见完整 [能力与证据矩阵](docs/CAPABILITY_MATRIX.md)。

---

## 版本兼容与安全边界

| ADS 代际 | 支持状态 |
| --- | --- |
| **ADS 2025 及更高版本** | 稳定支持（由运行时探针决定具体可用能力） |
| **ADS 2024 Update 2** | 预览支持 |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | 实验性支持 |
| **更早版本** | 仅支持在可发现本地帮助文档时检索文档 |

- 本地文档、PDK、OpenAccess 数据库、令牌与仿真结果均留在 ADS 宿主机；端口仅绑定环回地址并要求随机令牌。
- 复用已有窗口必须严格匹配 ADS 版本、工作区路径、进程号与 Display 身份。
- 默认关闭任意内嵌 Python 与动态 AEL 执行，所有官方 Python 均运行在受管契约与 [接续上下文契约](docs/CONTINUATION_CONTEXT.md) 之内。

---

## 常见问题（FAQ）

<details>
<summary><strong>1. 会不会直接改坏我正在打开的 ADS 工程？</strong></summary>
<p>默认不会。查询走只读 <code>inspect</code>；现场微调走带 <code>_cleanup_on_failure</code> 失败回滚的原生事务且绝不隐式保存；扫参和 Momentum 求解走隔离 <code>copy_solve</code> 兄弟副本。</p>
</details>

<details>
<summary><strong>2. 是否支持 Momentum 电磁仿真？</strong></summary>
<p>支持。可在受保护的兄弟副本目录中运行配置好的 Momentum 输入，保留原始输入不变并在校验有限 N 端口网络参数后返回结果。</p>
</details>

<details>
<summary><strong>3. <code>[@eda:Sn ...]</code> 短句柄和右键菜单 <code>Copy ADS Context</code> 有什么关系？</strong></summary>
<p><code>0.3.0a1</code> 的选择弹窗会生成轻量的 <code>[@eda:Sn ...]</code> 短句柄并支持 <code>Enter</code> / <code>+ 暂存</code> / <code>Ctrl+Enter</code> 队列与 <code>design_manifest</code> 解码；经典右键菜单 <strong>Copy ADS Context</strong>（<code>ADS_CONTEXT</code> / <code>EDA_CONTEXT:v2:</code>）同样继续可用。</p>
</details>

<details>
<summary><strong>4. 升级 <code>ads-agent-bridge</code> 后需要重新安装插件吗？</strong></summary>
<p>建议在升级后执行一次 <code>ads-agent addon install --profile both</code> 并重启 ADS，确保 DE 与 DDS 加载最新 <code>0.3.0a1</code> 弹窗与回滚修复。</p>
</details>

---

## 更多文档与参考

- [安装与 CLI 命令参考](docs/CLI_REFERENCE.md) · [五个公开示例](docs/EXAMPLES.md)
- [能力与证据矩阵](docs/CAPABILITY_MATRIX.md) · [架构与能力演进](docs/ARCHITECTURE.md)
- [原生执行架构与迁移](docs/NATIVE_EXECUTION.md) · [接续上下文契约](docs/CONTINUATION_CONTEXT.md)
- [上下文交互契约](docs/CONTEXT_INTERACTION.md) · [截图操作指南](docs/CONTEXT_GUIDE.md)
- [Operation 分类与判断](docs/OPERATION_CLASSIFICATION.md) · [会话与对话框行为](docs/DIALOG_AUTOMATION.md)
- [执行上下文契约](docs/EXECUTION_CONTEXT_CONTRACT.md) · [版本契约](docs/RELEASE_CONTRACT.md) · [更新记录](CHANGELOG.md)
