# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="136" alt="ADS Agent Bridge logo">
</p>

<p align="center">
  <strong>在 Keysight ADS 中右键点击 <em>Copy for AI</em>，粘贴一条紧凑 <code>eda://c/…</code> 短链接，即可直连原工程完成单步 <code>Ctrl+Z</code> 实时修改、零复制原位求解，或按需隔离电路 / Momentum EM 仿真。</strong>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

<p align="center">
  <img src="docs/assets/readme/v05-dsh-inline-chips.png" alt="DeepSeek Harness 对话框中混用本地 Keysight ADS 与远程 SSH HFSS 原生行内胶囊" width="820">
</p>

**ADS Agent Bridge（`v0.6.0a1`）** 是面向 **Keysight ADS** 的开源 **MCP 自动化桥接器**，覆盖 **Windows 与 Linux** 宿主机上的 **DE 原理图/版图/符号**、**Data Display Server（`DDS`）** 与 **Momentum EM**。

搭配 [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime)（`>=0.5.0a5,<0.7`，Protocol v2），可将运行在 **Windows、macOS 或 Linux** 主控端上的 **11 款实机核验 AI 客户端**（涵盖 **Codex Desktop & VS Code**、**DeepSeek Harness**、**Claude Desktop / Code**、**Gemini CLI**、**OpenCode**、**VS Code Chat** 等）精准对接至当前打开的 ADS 工程与框选器件。

---

## 10 秒看懂核心工作流

```mermaid
flowchart LR
    A["1. 在 ADS DE / DDS 中框选对象\n右键点击 Copy for AI (<=50 ms)"] -->|"原子落盘 ~/.ads-agent/contexts/id.json\n+ [ADS · Cell · R1,C2](eda://c/7f3a9c)"| B["2. 在任意 AI 对话框粘贴或 @\n自由混排多窗口或远程 HFSS"]
    B -->|"Protocol v2\n快通道 + 执行通道"| C["3. 受监管官方 ADS 执行\neda.inspect / eda.live_patch / eda.copy_solve"]
    C --> D["单步 Ctrl+Z db_uu.Transaction\n原位或隔离 hpeesofsim 与 Momentum EM\n宿主机本地同版本 ADS 文档"]
```

- **EDA 内唯一动作（`Copy for AI`）**：覆盖 ADS DE 画布右键、工程树右键（支持原生多选）、**Tools > ADS Agent** 以及 DDS 右键/菜单；彻底告别旧弹窗与暂存队列。
- **自包含 `eda.context-ref/v1` 记录**：原子落盘 `cellview_fingerprint`、解析后的 ADS 版本（`eda_version`）、会话 PID/端口与所选对象至 `~/.ads-agent/contexts/<id>.json`（保留最近 200 条环形队列），默认复制原生胶囊链接 `[ADS · LNA_Stage1 · R1,C2](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)`（可通过 `EDA_COPY_LINK_FORMAT=mcp-resource|eda|at` 切换）。
- **全客户端丝滑兼容（零后台双格式剪贴板）**：通过 Qt `QMimeData` 同步写入 UTF-8 纯文本与安全回退伴随 HTML（可用 `EDA_COPY_HTML=0` 关闭）。**Codex Desktop & VS Code** 将本机 ADS/`/ui` `Ctrl+V` 与 **`@` → `EDA Bridge Runtime`** 直接转为可点击原生卡片；**DeepSeek Harness** 将 **`@`** 与 **`Ctrl+V` 粘贴**全场景秒变蓝色胶囊；**Claude / Gemini / OpenCode / VS Code Chat** 自动发现实时 **MCP Resources**。

---

## 实景效果 Showcase

### 1. 原生 ADS 2026 成果实拍（5.8 GHz 三阶切比雪夫带通滤波器）

| 原生 ADS 原理图（`rf_demo_lib:BPF_5p8GHz`） | 留在工程内可继续编辑的原生 DDS（`S21`/`S11` + 史密斯圆图） |
| :---: | :---: |
| ![Keysight ADS 2026 原生 5.8 GHz 三阶切比雪夫带通滤波器原理图](docs/assets/readme/ads-native-schematic.png) | ![Keysight ADS 2026 原生 DDS 窗口展示 ADS Agent 菜单、5.8 GHz 标记点、S21/S11 曲线与史密斯圆图](docs/assets/readme/ads-native-dds.png) |

> **典型工程对话：**
> ```text
> 你：   在不保存原工程的前提下微调 [ADS · BPF_5p8GHz · L1,C1](eda://c/7f3a9c) 的 L1/C1，
>        跑 2–10 GHz S 参数验证（或通过 adsMomWrapper 跑 Momentum EM），
>        并在工程内留下包含 S21/S11 与史密斯圆图的可编辑 DDS。
> Agent：解析 eda://c/7f3a9c → 只读检查原理图 (eda.inspect) →
>        单步 Ctrl+Z db_uu.Transaction 实时修改 (eda.run mode="live") →
>        后台求解 (mode="background"，或按需 mode="copy_solve") 并返回验收指标。
> ```

### 2. 原生粘贴卡片、`@` 选择器与 `/ui` 管理网页

<p align="center">
  <img src="docs/assets/readme/v05-codex-paste-cards.png" alt="Codex Desktop 输入框内 Ctrl+V 粘贴 Copy for AI 链接零插件直出可点击红色 resourceMention 卡片" width="800">
</p>

| Codex Desktop App — 两步 `@`（`@` → `EDA Bridge Runtime`） | DeepSeek Harness（`DSH`）— 一步 `@` + 粘贴即变胶囊 |
| :---: | :---: |
| ![Codex Desktop App 两步 @ 选择器展示红色 EDA Bridge Runtime 范围徽章、近期捕获与在线会话](docs/assets/readme/v05-codex-at-picker.png) | ![DeepSeek Harness @ 选择器置顶展示最近 ADS 与远程 SSH HFSS 捕获记录、在线会话与绿色 EDA 控制台按钮](docs/assets/readme/v05-dsh-at-picker.png) |
| *本机 ADS / `/ui` 的 `Ctrl+V` 与 `@` → `EDA Bridge Runtime` 均直出可点击原生卡片。* | *直接输入 `@` 弹出顶部 `EDA` 分组，或任意场景 `Ctrl+V` 粘贴（含远程桌面）立即折叠为蓝色行内胶囊。* |

> **日常使用记住这 2 句（Windows / macOS / Linux 主控全适用）：**
> - **在 DeepSeek Harness（`DSH`）里**：无论本机还是远程桌面，随便 **`Ctrl+V`** 或 **`@`**，全部自动变蓝色胶囊。
> - **在 Codex Desktop / Codex VS Code 里**：本机 ADS 或 `/ui` 复制直接 **`Ctrl+V`** 变卡片；连远程桌面（`mstsc`/VNC）时直接 **`Ctrl+V`** 也能正常解析，想要卡片就打 **`@` → `EDA Bridge Runtime`** 选第一条。完整 5 场景速查表、链接解剖与 11 客户端实测矩阵见 [EDA Bridge Runtime 中文文档](https://github.com/cottman99/eda-bridge-runtime/blob/main/README.zh-CN.md#实景效果与卡片--链接--ui-解读指南)。

<p align="center">
  <img src="docs/assets/readme/v05-runtime-console.png" alt="EDA Bridge Runtime /ui 管理网页展示 Connections 连接管理、Active Jobs & Patches 活跃任务与 Recent Copies 最近复制" width="760">
</p>

> **链接与 `/ui` 速读：** `[ADS · LNA_Stage1 · R1,C2](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)` 表示 `<工具> · <Cell> · <选区>` 与规范快照 `eda://c/<id>`（`eda://live/<conn>` 则无需先点 `Copy for AI`，直接绑定当前在线窗口）。运行 `eda-runtime serve` 打开 `/ui`（或点 DSH 绿色 **`● EDA`** 按钮）即可管理 **`CONNECTIONS`**（`COPY LIVE` / `TEST`）、实时查看 **`ACTIVE JOBS & PATCHES`**（`CANCEL` / `ROLLBACK`）并一键重复制 **`RECENT COPIES`**。

---

## 3 分钟快速上手

环境要求：正版 **Keysight ADS**（**ADS 2025+** 稳定支持；**ADS 2024 Update 2** 预览），Windows 或 Linux ADS 宿主机（主控端支持 Windows / macOS / Linux），Python `>=3.10`。

### 场景 A — 本机单机模式（AI 客户端与 ADS 在同一台电脑）

```console
# 1. 连带依赖安装 ads-agent-bridge 与 eda-runtime（Protocol v2）
pipx install --include-deps "ads-agent-bridge==0.6.0a1"

# 2. 自动发现 ADS、安装 DE/DDS 双端 Copy for AI 插件与 Skills
ads-agent setup

# 3. 注册本机 ADS 至 EDA Bridge Runtime 并探测 Protocol v2
eda-runtime connect --local
eda-runtime doctor --probe
```

正常就绪时 `eda-runtime doctor --probe` 输出如下：

```text
[OK] ads-local     local · ads_agent_bridge 0.6.0a1 · eda-bridge.protocol/v2 (13 ops)
```

### 场景 B — 本地主控端（Windows / macOS / Linux）+ 远程 Linux ADS 服务器（SSH）

1. **在远程 Linux ADS 服务器上**：`pipx install "ads-agent-bridge==0.6.0a1"` 并执行 `ads-agent setup`。
2. **在本地主控电脑上**：安装 `eda-bridge-runtime==0.6.0a1`，一条命令完成 SSH Worker Kernel 分发与注册：

```console
python -m pip install "eda-bridge-runtime==0.6.0a1"
eda-runtime connect --ssh user@ads-host
# 可选：启动本机 /ui 控制台、Streamable HTTP /mcp 或按需开启远程剪贴板镜像
eda-runtime serve --mirror-remote-clipboard
```

尚未配置 `pipx` 或合适 Python？可直接使用对应版本的 `v0.6.0a1` 一键引导脚本：[Linux](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.6.0a3/install.sh) / [Windows PowerShell](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.6.0a3/install.ps1)。

### 接入任意 MCP 客户端

添加到 **Claude Code**、**VS Code Copilot**、**Codex**、**Cursor**、**Antigravity** 或任意 MCP 宿主：

```json
{
  "mcpServers": {
    "eda-bridge-runtime": {
      "command": "eda-runtime",
      "args": ["mcp", "serve"]
    }
  }
}
```

### 干净升级与常用宿主机 CLI

`ads-agent addon install` 升级时会自动剪除旧版本遗留的 `.py`/`.pyc` 文件，并严格仅拷贝 5 个纯标准库 `execution_kernel` 模块（`admission.py`、`errors.py`、`lease.py`、`native_program.py`、`python_execution.py`）：

```console
ads-agent --pretty doctor
ads-agent --pretty instances list
ads-agent --pretty profiles
ads-agent addon install
ads-agent addon uninstall
```

---

## Protocol v2 操作与安全模型

ADS Agent Bridge 在 5 个统一 MCP 工具（`eda.context`、`eda.docs`、`eda.inspect`、`eda.run`、`eda.job`）之下完整实现 **Protocol v2** 全部 13 个规范操作：

- **快通道（零打断实时 GUI）**：`bridge.info`、`context.list`、`context.get`、`docs.status`、`docs.query`、`docs.get`、`docs.symbol`、`job.status`、`job.cancel`。
- **执行通道（受监管官方 ADS Python）**：`eda.inspect`、`eda.live_patch`、`eda.copy_solve`、`eda.rollback`。

| 执行模式 | ADS 内实际行为 | 文件安全与回滚契约 |
| :--- | :--- | :--- |
| **`eda.inspect`** | 在绑定实时会话上执行严格只读官方 ADS Python（检查 cellview、器件、网络、参数） | **严格只读**（零事务、零撤销栈记录） |
| **`eda.live_patch`** | 将实时 DE 修改包裹在单次 `db_uu.Transaction`（对应一次 `Ctrl+Z`），可选 `branch_name` 分支隔离 | **诚实回滚模式**：`revert_unsaved`（校验恢复后的 `cellview_fingerprint`）、`delete_branch`（删除分支 cell）、或 `manual_undo`（已有未保存修改时如实报告，绝不暴力调用 `revert_design()`） |
| **`eda.copy_solve`** | 独立后台 worker 运行 `helpers.py` 电路仿真（`run_schematic_sim`/`hpeesofsim`）或 **Momentum EM**（`adsMomWrapper`/`run_momentum` + `inspect_citi`）：支持**零复制原位后台运行**（`mode="background"`、`isolate_copy=False`，产物隔离在 `~/.ads-agent/runs/<patch_id>/artifacts`）与按需**有界隔离副本**（`mode="copy_solve"`、`isolate_copy=True`，自动保留最多 3 份于 `~/.ads-agent/isolated_runs/`） | **零工程目录垃圾**（支持 `job.status`/`job.cancel` 实时跟踪与取消，未传 `validate_code` 时不再二次冷启动） |
| **`eda.rollback`** | 按 `patch_id` 执行经校验的 `revert_unsaved` 或 `delete_branch` 恢复 | 当 `rollback_mode == "manual_undo"` 时明确拒绝破坏性丢弃 |

### ADS 版本支持矩阵与安全边界

| ADS 代际 | 支持等级 |
| :--- | :--- |
| **ADS 2025 及以上** | 稳定支持（经运行时能力探针校验） |
| **ADS 2024 Update 2** | 预览支持 |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | 实验性支持 |
| **更早版本** | 仅本地文档检索（需本地文档可发现） |

- 私有 PDK、OpenAccess 工程、本地厂商文档与上下文记录（POSIX `0o600`）始终仅保留在 ADS 宿主机本地（仅监听 `127.0.0.1` 环回地址）。

---

## 真实 ADS 验证与实测性能

> **范围说明：** 以下数据均为公开一次性合成测试工程的有界实测，**不是完整产品对比**或通用速度承诺。

### 亚秒级受监管实时修改（ADS 2026 Update 2.1）

![ADS 与 AEDT 受监管实时修改延迟实测](docs/assets/readme/supervised-live-edit-latency.png)

| 受监管实时操作 | 实测耗时 | 安全保障 |
| :--- | ---: | :--- |
| 热态参数修改 | **93–187 ms** | 绑定会话内立即回读确认 |
| 新建电阻 + 标注连线 + 回读 | **253 ms** | 原生 `db_uu.Transaction` |
| 精确幂等重放 | **3 ms** | 零重复器件 |
| 局部补丁回滚（零隐式保存） | **21 ms** | 仅撤销该次补丁 |

<details>
<summary><strong>完整建电路到 DDS 验收 &amp; ADS 2027 审计对比</strong></summary>

- **电路 → 仿真 → 原生 DDS（4.312 s）**：从空白 ADS 2026 Update 2.1 工程构建 6 器件 AC 电路，返回 **31** 条有限结果行、导出 CSV 并重新打开两页可编辑 DDS（直角坐标 + 极坐标）共耗时 **4.312 秒**（[脱敏流程记录](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md) · [实时修改证据](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)）。

| ADS 2027 审计回归测试 | EDA Runtime MCP + Skills | 官方 ADS MCP | 详情 |
| :--- | ---: | ---: | :--- |
| 无头 AC 执行 | 4/6（受监管原生中位 `2.379 s`） | **6/6**（单轮更快） | [方法与数据](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| 审计知识检索（`K1`/`K3`/`K6`） | **18/18** | 12/18 | [方法与数据](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 无头 AC 执行耗时对比](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 知识检索可靠性对比](docs/assets/readme/ads2027-knowledge-benchmark.svg)

机器可读汇总：[ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json)。

</details>

---

## 常见问题（FAQ）与文档索引

<details>
<summary><strong>1. AI 修改会覆盖或损坏我当前打开的 ADS 原理图吗？</strong></summary>
<p>纯编辑修改（<code>eda.run(mode="live")</code> / <code>eda.live_patch</code>）包裹在单次原生 <code>db_uu.Transaction</code>（一次 <code>Ctrl+Z</code>）内且桥接层绝不隐式保存，并诚实返回 <code>revert_unsaved</code>、<code>delete_branch</code> 或 <code>manual_undo</code>（已有未保存改动时绝不误删）。默认后台求解（<code>mode="background"</code>）直接在原工程上运行而不拷贝工程目录，并遵循 ADS 原生生成网表/仿真的落盘行为。由于 ADS 层次化工程（cellview、cell、testbench、衬底）不存在统一自动分支规则，桥接层绝不替你乱猜——需要留底时请在 ADS 内自行切好副本再点 <code>Copy for AI</code>，或明确指定 <code>branch_name</code> / <code>mode="copy_solve"</code>。</p>
</details>

<details>
<summary><strong>2. 如何从早期版本干净升级到 <code>v0.6.0a1</code>？</strong></summary>
<p>执行 <code>pipx install --include-deps --force "ads-agent-bridge==0.6.0a1"</code> 与 <code>ads-agent addon install</code>（自动剪除旧弹窗等过时插件文件），然后重启 ADS 即可。</p>
</details>

<details>
<summary><strong>3. <code>v0.6.0a1</code> 中的 Momentum EM 辅助接口在哪里？</strong></summary>
<p><code>adsMomWrapper</code>、<code>run_momentum</code> 与 <code>inspect_citi</code> 已完整合入 <code>ads_agent_bridge/helpers.py</code>，在 <code>eda.copy_solve</code> 脚本及本地 AST SDK 文档（<code>eda.docs</code>）中均可直接使用与检索。</p>
</details>

- **文档**：[ADS 上下文指南（`Copy for AI`）](docs/CONTEXT_GUIDE.md) · [CLI 命令参考](docs/CLI_REFERENCE.md) · [能力边界矩阵](docs/CAPABILITY_MATRIX.md) · [架构设计](docs/ARCHITECTURE.md) · [更新日志](CHANGELOG.md)
- **生态仓库**：[EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime) · [Virtuoso Agent Bridge](https://github.com/cottman99/virtuoso-agent-bridge) · [AnsysEM Agent Bridge](https://github.com/cottman99/ansysem-agent-bridge)
