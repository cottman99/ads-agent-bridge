# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="150" alt="ADS Agent Bridge logo">
</p>

<p align="center"><strong>在 Keysight ADS 中随手点选器件、下达自然语言指令，得到经过数值校验的数据与可继续编辑的 DDS 结果。</strong></p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

**ADS Agent Bridge** 是面向 **Keysight ADS**（DE 原理图 / 版图、Data Display Server `DDS` 与 Momentum）的开源 **MCP 自动化桥接器**（支持 **Windows 与 Linux**）。配合 [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime)（`>=0.3.0a1,<0.4`），可让 **Codex**、**Antigravity**、**Claude Code**、**Cursor**、**Pi** 与 **DeepSeek Harness** 通过“指哪打哪” `[@eda:Sn ...]` 短句柄精准理解你选中的 ADS 器件、安全执行原生事务级可撤回微调及隔离兄弟副本仿真，同时确保私有 PDK 与客户工程绝不出域。

![射频工程师从空白电路出发，经过仿真得到经过检查的原生结果](docs/assets/readme/ads-engineer-workflow-v3.png)

---

## 实景效果 Showcase：弹窗点选与原生 ADS 成果

### 1. 在 ADS 原理图 / 版图 / DDS 中即时弹出 Point-and-Ask 悬浮窗

选中任意器件、走线或 Library 节点，写一句要求即可：`Enter` 复制单条短句柄 `[@eda:S2 ...]`、`+ 暂存` 静默加入队列、`Ctrl+Enter` 整批合并发送：

![ADS 原理图实时弹出 Point-and-Ask 悬浮窗，队列包含 S1 与当前选中的 S2](docs/assets/readme/showcase-ads-popover.png)

> **真实对话流示例：**
> ```text
> 你：  先把 [@eda:S2 RuntimeEval_lib:Main:schematic] 的 R1 改成 50 Ohm（先别保存），
>       再克隆到隔离副本跑 1 Hz – 1 MHz AC 扫频并在 DDS 画出来。
> AI：  只读读取当前打开的 Cellview → 原生事务微调 R1 并即时回读 →
>       兄弟副本跑通 AC 仿真 → 校验 31 行有限数值并重开可编辑 DDS 图表。
> ```

### 2. 原生 ADS 原理图、可继续编辑的 DDS 结果与右键菜单

| 原生 ADS 原理图窗口实拍 | 留存在工程中的可编辑 DDS 页面 |
| --- | --- |
| ![公开验收中搭建的原生 ADS 原理图](docs/assets/readme/ads-native-schematic.png) | ![由验收数据集创建并可继续编辑的原生 ADS Data Display 页面](docs/assets/readme/ads-native-dds.png) |

经典右键菜单 **Copy ADS Context**（`ADS_CONTEXT` / `EDA_CONTEXT:v2:` 可读 JSON）同样保持 100% 兼容，新版与旧版上下文可无缝混用：

![ADS 项目树与画布 Copy ADS Context 右键菜单实拍](docs/images/context-actions.png)

查看更新后的[上下文与指哪打哪使用指南](docs/CONTEXT_GUIDE.md)，或下载历史[图文说明 PDF](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf)。

---

## 3 分钟快速上手

前置要求：已授权的 **Keysight ADS**（**ADS 2025+** 稳定支持，**ADS 2024 Update 2** 预览支持）、Windows 或 Linux、Python `>=3.10`。

### 场景 A — 单机使用（AI 客户端与 ADS 在同一台电脑）

```console
# 1. 连带依赖一起暴露 eda-runtime 命令（避免只装主包导致找不到 eda-runtime）
pipx install --include-deps ads-agent-bridge

# 2. 绑定 ADS 安装目录并安装 DE/DDS 双端插件与配套 Skills
ads-agent setup
ads-agent quickstart

# 3. 将本机 ADS 自动注册到 EDA Bridge Runtime
eda-runtime connect --local
```

### 场景 B — 笔记本 AI + 远程 Linux ADS 服务器（SSH）

1. **在远程 Linux ADS 服务器**：`pipx install ads-agent-bridge` 并运行 `ads-agent setup`。
2. **在本机笔记本**：安装 `eda-bridge-runtime==0.3.0a1`，执行 `eda-runtime connect --ssh user@ads-server` 一键托管拉起远程服务（启动 `eda-runtime ui` 即可开启选区自动同步到本机剪贴板）。

如环境尚未就绪，可运行版本化引导脚本（不覆盖系统 Python）：[Linux 安装脚本](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.sh) · [Windows PowerShell 脚本](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.ps1)。

### 接入 MCP 客户端

添加到 **Antigravity**、**Claude Code**、**Cursor** 或任意 MCP 客户端的 `mcpServers`（客户端会自动拉起 stdio MCP）：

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

使用 **Codex** 可直接运行 `eda-runtime agent-profile codex install --surface vnext`。常用直接控制命令：

```console
ads-agent --pretty launch --workspace /path/to/MyWorkspace_wrk
ads-agent --pretty status
ads-agent disconnect
ads-agent addon uninstall
```

---

## 三级安全执行模式（如何保护你的工程）

| 执行模式 | ADS 中的真实行为 | 文件安全性 |
| --- | --- | --- |
| **`inspect`** | 读取当前打开的 Cellview、解码后的 OpenAccess 工程结构及本机匹配版本官方 API | **严格只读**（零写入） |
| **`live_patch`** | 绑定当前 ADS GUI 窗口在原生事务内改参，随时一键撤销或分支回滚 | **现场可撤回**（绝不隐式保存） |
| **`copy_solve`** | 自动克隆到兄弟目录跑电路/Momentum 仿真，核验有限数值行并重开原生 DDS | **隔离副本**（原工程不受任何影响） |

---

## 实测证据与性能基准

> **对比范围说明：** 以下指标均来自可丢弃合成工作区中的受限测试，**不是完整产品对比**，也不构成通用延迟承诺。

### 从零搭建电路 → 仿真 → 双页原生 DDS（4.312 秒）

- 在 ADS 2026 Update 2.1 中从空白工作区搭建 6 实例 AC 电路，返回 **31** 行有限数据，导出 CSV 并全新重开包含矩形图与极坐标图的双页原生 DDS，四阶段 Bridge 计划共耗时 **4.312 秒**（[脱敏流程验收记录](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md)）。

### 亚秒级现场微调与局部回滚（`0.1.0a48` 实测基线）

![ADS 和 AEDT 中现场可控微调延迟对比图](docs/assets/readme/supervised-live-edit-latency.png)

| ADS 2026 Update 2.1 现场操作 | 实测耗时 | 行为保证 |
| --- | ---: | --- |
| 热态参数修改 | **93–187 ms** | 在绑定会话内即时回读确认 |
| 新建电阻 + 带标号连线 + 回读 | **253 ms** | 原生 ADS 事务包装 |
| 精确幂等重放 | **3 ms** | 零重复器件创建 |
| 局部补丁回滚（不隐式保存） | **21 ms** | 仅撤销本次补丁修改/创建的对象 |

Codex 与 Pi 均已独立通过创建、重放与局部回滚验证（[现场编辑证据](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)）。

### ADS 2027 无界面 AC 与知识可靠性对照

| 对照测试项 | EDA Runtime MCP + Skills | 官方 ADS MCP | 说明 |
| --- | ---: | ---: | --- |
| 无界面 AC 执行（`Codex` + `Pi`） | 4/6（受管原生执行中位 **2.379 s**） | **6/6**（Agent 轮次更短） | [方法与数据](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| 知识检索与路线可靠性（`K1`/`K3`/`K6`） | **18/18** | 12/18 | [方法与数据](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 无界面 AC 基准测试耗时对比](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 按任务、产品入口与 Agent 区分的知识可靠性对比](docs/assets/readme/ads2027-knowledge-benchmark.svg)

公开机读摘要：[ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json)。该组测试为小规模隔离回归对照（未覆盖安装体验、DE/DDS 插件、现场监督修改及 Momentum 求解场景），因此**不是完整产品对比**。

---

## ADS 版本兼容与安全边界

| ADS 代际 | 支持级别 |
| --- | --- |
| **ADS 2025 及更高版本** | 稳定支持（由运行时探针确认可用能力） |
| **ADS 2024 Update 2** | 预览支持 |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | 实验性支持 |
| **更早版本** | 仅支持本地帮助文档检索（需本地存在文档） |

- 私有 PDK、OpenAccess 数据库、本地文档与会话令牌仅留在 ADS 宿主机（仅绑定 `127.0.0.1` 环回端口）。
- 默认禁用任意内嵌 Python 与不受控动态 AEL，官方 Python 全部在[接续上下文契约](docs/CONTINUATION_CONTEXT.md)监管下运行。

---

## 常见问题（FAQ）与文档目录

<details>
<summary><strong>1. 会误改并覆盖我当前打开的 ADS 原理图吗？</strong></summary>
<p>默认不会。实时调试走原生可撤回事务且绝不隐式保存；扫参和 Momentum 求解强制先克隆到兄弟副本目录执行。</p>
</details>

<details>
<summary><strong>2. 弹窗 <code>[@eda:Sn ...]</code> 和右键 <code>Copy ADS Context</code> 该用哪个？</strong></summary>
<p>日常推荐直接用 Point-and-Ask 悬浮窗（<code>Enter</code> / <code>+ 暂存</code> / <code>Ctrl+Enter</code>），生成短句柄且可跨 ADS/AEDT 混采；经典右键 <strong>Copy ADS Context</strong>（<code>ADS_CONTEXT</code> / <code>EDA_CONTEXT:v2:</code>）也继续兼容。</p>
</details>

<details>
<summary><strong>3. 为什么安装了 <code>ads-agent-bridge</code> 后提示找不到 <code>eda-runtime</code>？</strong></summary>
<p><code>pipx install ads-agent-bridge</code> 默认不暴露依赖包命令，请改用 <code>pipx install --include-deps --force ads-agent-bridge</code> 或单独安装 <code>eda-bridge-runtime==0.3.0a1</code>。</p>
</details>

- [CLI 与安装参考](docs/CLI_REFERENCE.md) · [能力与证据矩阵](docs/CAPABILITY_MATRIX.md) · [五个公开示例](docs/EXAMPLES.md)
- [架构说明](docs/ARCHITECTURE.md) · [原生执行与迁移](docs/NATIVE_EXECUTION.md) · [接续上下文契约](docs/CONTINUATION_CONTEXT.md)
- [上下文指南](docs/CONTEXT_GUIDE.md) · [上下文交互契约](docs/CONTEXT_INTERACTION.md) · [Operation 分类](docs/OPERATION_CLASSIFICATION.md)
- [会话与对话框行为](docs/DIALOG_AUTOMATION.md) · [执行上下文契约](docs/EXECUTION_CONTEXT_CONTRACT.md) · [版本契约](docs/RELEASE_CONTRACT.md) · [更新记录](CHANGELOG.md)
