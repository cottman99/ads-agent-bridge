<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="150" alt="ADS Agent Bridge logo">
</p>

<p align="center"><strong>从明确选中的 ADS 对象或空白电路，到经过检查的数据和可编辑 DDS 结果。</strong></p>

![射频工程师从空白电路出发，经过仿真得到经过检查的原生结果](docs/assets/readme/ads-engineer-workflow-v3.png)

## vNext 新特性（`0.3.0a1`）

- **“指哪打哪”短句柄弹窗（`[@eda:Sn ...]`）**：在 ADS 原理图、版图或 DDS 中选定目标后，支持 `Enter` 复制本条 / `+ 暂存` / `Ctrl+Enter` 整批复制，无缝衔接 **DeepSeek Harness**、**Codex**、**Antigravity** 与 **Pi**。
- **vNext 执行模式与工程清单**：支持只读 `inspect`（自动暴露 `open_cellviews` 与解码后的 OpenAccess `design_manifest`）、可撤回 `live_patch`（事务/撤销/分支回滚 + `helpers.py` 符号索引）以及隔离 `copy_solve` 电路与 Momentum 仿真。
- 依赖 `eda-bridge-runtime>=0.3.0a1,<0.4`。

## 运行官方 ADS Python，并核对保存后的结果

ADS Bridge 0.3.0a1 在精确绑定的现场会话或后台暂存工作区执行普通官方 Python。10 月验收在 Windows/Linux 保存并重新打开读回 75 Ohm；Linux 现场修改在同一会话读回 90 Ohm。

[10 月版本验收](https://github.com/cottman99/eda-bridge-runtime/blob/v0.2.0a1/docs/VALIDATION_2026-10-23_NATIVE_CORE.md) · [执行方式与迁移](docs/NATIVE_EXECUTION.md)。下方电路、求解和耗时示例保留各自标注日期的历史验收结果。

## 一段对话完成“电路到结果”

> “从空白工作区开始，搭建这个测试平台，运行仿真，导出数据，并把响应曲线
> 留在 DDS 中供我继续编辑。”

| ADS 中搭建的电路 | DDS 中留下的可编辑结果 |
| --- | --- |
| ![公开验收中搭建的原生 ADS 原理图](docs/assets/readme/ads-native-schematic.png) | ![由验收数据集创建并可继续编辑的原生 ADS Data Display 页面](docs/assets/readme/ads-native-dds.png) |

公开的 ADS 2026 Update 2.1 验收完整执行了这条需求：

- 从空白工作区建立6实例 AC 电路；
- 运行电路仿真并返回31行有限数据；
- 导出 CSV，创建包含矩形图和极坐标图的两个原生 DDS 页面；
- 保存、关闭并全新重开可编辑结果；
- 另一轮维护中的 Bridge 验收里，四阶段 Runtime 计划耗时 **4.312 秒**。

两张图都是真实 ADS 应用窗口，DDS 曲线保持原生、可编辑。相同维护路径也能
从 **Copy ADS Context** 复制的明确原理图、版图、Library 树或 DDS 选择继续
工作，并能在受保护兄弟副本上运行已经生成的 Momentum 输入。

ADS Agent Bridge 把 Codex 或 Pi Agent 连接到你真正选中的 ADS 安装和对象。
版本匹配的本地文档、DE/DDS Context 插件、受控实时会话和类型化自动化都留在
EDA 主机；重复远程工作复用 EDA Bridge Runtime，不为每个动作重新拼 SSH 命令。

新增 ADS 能力不需要再为每个官方 API 写一个 Bridge wrapper。Agent 先查询
版本匹配的官方文档和随包提供的小型启动经验库，再通过受控 workspace 事务
执行官方 ADS Python。`design.apply`、`dds.create` 等保留为与经验资产绑定的
编译快捷方式，用来省 token、减少拼写和转义错误，但不定义 ADS 能力边界。

成功的受控原生执行会返回不透明的 continuation Context。后续 batch 可复用其
仅保存在 ADS 主机私有记录中的精确目标和内容指纹；程序、effect、写入范围、
purpose、idempotency key 和验证仍需重新明确声明，内容过期或身份冲突会直接
拒绝。详见[续接 Context 合约](docs/CONTINUATION_CONTEXT.md)。

## 小修改直接出现在你正在看的 ADS 窗口里

![ADS 与 AEDT 受监督实时编辑的观测耗时](docs/assets/readme/supervised-live-edit-latency.png)

ADS 2026 Update 2.1 验收复用了同一个已打开图形进程。一个类型化 Patch
创建电阻和带标签连线并立即回读；保存或放弃仍由用户明确决定。对象事务观测
耗时为 **253 ms**；完全相同的回放用时 **3 ms**，重复对象为 0；仅回滚该
Patch 用时 **21 ms**，且只删除这次创建的对象。暖态参数修改端到端完成于
**93–187 ms**。

这些是 2026-08-31 在可丢弃工程中对 `0.1.0a48` 的受控观察，不是普遍延迟
保证。Codex 与 Pi Agent 均独立通过相同的创建、回放和回滚合同。详见
[脱敏实时编辑证据](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)。

## 三步开始

需要一套已授权的 ADS、Windows 或 Linux，以及 Python 3.10 以上环境。

```console
pipx install ads-agent-bridge
ads-agent setup
ads-agent quickstart
```

安装本包时，会自动安装兼容的 `eda-bridge-runtime` Python 依赖，
用户不需要再手工装第二个 Python 包。如果 Agent 在另一台电脑上运行，
在 Agent 主机启用
[EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime)
MCP/插件；只运行 ADS 的主机不需要 Agent 侧插件。

`setup` 会发现多个 ADS 版本、要求明确选择，并安装可恢复的 Context
插件和两个协同 Skill。`quickstart` 只有在文档查询、插件注册、临时
工作区创建、最小电路仿真和数据集回读分别通过后才会成功。

如果机器上还没有 `pipx` 或合适的 Python，可使用版本化的
[Linux 安装器](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.sh)
或 [Windows PowerShell 安装器](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.ps1)。
它会创建隔离环境，不替换外部管理的系统 Python。

之后再打开真实工作区：

```console
ads-agent --pretty launch --workspace /path/to/MyWorkspace_wrk
ads-agent --pretty status
ads-agent disconnect
```

`disconnect` 不关闭 ADS；`shutdown` 只会请求关闭身份匹配且由 Agent
启动的会话。

## 你可以怎样对 Agent 说

| 自然语言任务 | Bridge 会检查什么 |
| --- | --- |
| “这里有哪些 ADS 版本？这个版本能做什么？” | 发现多个安装，明确选择，并探测真实能力。 |
| “查一下这个 ADS 版本正确的 API。” | 查询私有、版本隔离的本地索引，返回聚焦的来源证据。 |
| “先证明自动化能工作，不要碰我的工程。” | 新建临时工作区，运行最小 AC 仿真，并分阶段回读数据。 |
| “就用我在原理图、版图、树或 DDS 里选中的对象。” | 解析复制的 `ADS_CONTEXT`，不猜前台窗口。 |
| “打开这个工作区，告诉我 ADS 现在是什么状态。” | 核对工作区、进程、版本、Display、所有权、窗口和阻塞对话框。 |
| “就在我正看着的设计里加这个元件并连线。” | 在精确匹配的活动 ADS 设计内执行幂等类型化 Patch，立即回读创建对象，并可在不保存的情况下只回滚该 Patch。 |
| “安全地修改这些原理图对象。” | 只改非覆盖副本，保存关闭后全新重开，并逐项断言。 |
| “仿真这个电路，把数据给我，并搭好 DDS 曲线。” | 生成网表、运行电路仿真、检查数值数据列、导出 CSV，并全新重开包含矩形图或极坐标图的原生多页面 DDS 报告。 |
| “运行这份已经生成的 Momentum 输入。” | 保护源文件，只求解兄弟副本，并验证完整有限 N 端口结果。 |
| “断开连接，但不要关闭 ADS。” | 把客户端断开与身份校验后的原生退出严格分开。 |

完整证据和停止规则见[能力矩阵](docs/CAPABILITY_MATRIX.md)。

## 用户只需要选择、复制、描述

ADS 重启后，支持的 DE 原理图、版图、符号、Folder/Library 树和 DDS
对象上会出现 **Copy ADS Context**。复制文本会带上软件类型、本机来源、
工作区、对象类型、选择和新鲜度信息，但不包含密码、实时端口或修改权限。

正常交互只有四步：

1. 在 ADS 中选中目标。
2. 点击 **Copy ADS Context**。
3. 粘贴到对话，并用自然语言说明任务。
4. 查看 Agent 返回的目标确认与证据。

精确选择范围见 [Context 交互契约](docs/CONTEXT_INTERACTION.md)。

## 公开证据

维护中的验收路径使用真实 Windows 与 Linux ADS，分别检查文档、Context
捕获、实时会话身份、对话框监督、类型化原理图搭建、电路仿真、数据集与
CSV 回读、原生 DDS 方程与曲线创建、已生成 Momentum 输入的执行，以及
已打开设计中的可逆实时对象 Patch。

另一轮维护中的 Bridge 验收里，“空白工作区 → 原理图 → 仿真 → 原生 DDS”
路径已作为一个四阶段 Runtime 计划通过：总耗时 **4.312 秒**，得到 31 个
有限数值点、确定命名的
原生数据集、CSV，以及全新重开确认、包含矩形图和极坐标图的两页 DDS 报告。见
[脱敏工作流证据](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md)。

修正后的 ADS 2027 对比使用当前 EDA Runtime MCP + Runtime/ADS Skills，
不再使用历史产品 CLI，并与官方 MCP 分别交给 Codex 和 Pi Agent。对于
完全相同的无 GUI AC 任务，Runtime 完成 **4/6**，官方 MCP 完成 **6/6**，
且官方路径更快。成功的 Runtime 原生执行本身中位数为 **2.379 秒**；更大的
Agent 总耗时差距来自能力发现、计划构造和重试。
[方法与数据](docs/BENCHMARK_ADS2027_HEADLESS_AC.md)

![Codex 与 Pi Agent 下的 ADS 2027 无 GUI AC 执行耗时](docs/assets/readme/ads2027-headless-ac-benchmark.svg)

知识结果则相反：Runtime 完成 **18/18**，官方 MCP 完成 **12/18**。
ADS 2027 确实记录了 Python DRC 自动化；之前的否定答案基准是错的，修正后
两条路径的 K6 合计 **12/12**。官方剩余失败来自 K1 路径描述不完整和 K3
使用了非当前版本的几何调用。
[方法与数据](docs/BENCHMARK_ADS2027_KNOWLEDGE.md)

![按任务、产品入口与 Agent 展示的 ADS 2027 知识可靠性](docs/assets/readme/ads2027-knowledge-benchmark.svg)

这些是小型工程回归集，不是完整产品对比，也不代表所有场景的产品排名。
审计后的聚合数据以
[JSON](docs/benchmarks/ads2027-v3-public-summary.json) 形式公开；v1/v2
文件继续作为历史基线保留，但不再代表当前架构对比。

## 本机与远程使用同一条路径

远程 ADS 主机运行：

```console
ads-agent runtime serve
```

Runtime 复用一条 SSH 标准输入输出通道，记录每次操作的动机与耗时，
不会把 ADS 内部 Bridge 端口暴露到网络。Agent 与 ADS 同机时注册本机
连接，同样经过 Runtime，避免形成两套不同的重试、审计和证据逻辑。

## 安全与隐私

- 文档、索引、工作区、令牌和结果默认留在 EDA 主机。
- 实时端点只监听本机回环，并使用随机会话令牌。
- 复用会话必须匹配明确选择的 ADS 安装和工作区。
- Context 只定位目标，不授权修改或仿真。
- 受监督实时修改会立即回读，绝不隐式保存或放弃。
- 结构化修改保护源工程，并要求全新重开断言。
- 对话框操作绑定新鲜的进程/窗口指纹，不依赖固定坐标。
- 不强杀 ADS，不关闭无法确认身份或属于用户的会话。
- 默认禁用任意嵌入式 Python 与动态 AEL。

## 支持范围

| ADS 版本 | 支持等级 |
| --- | --- |
| ADS 2025 及以后 | 稳定目标，由实时能力探测决定 |
| ADS 2024 Update 2 | 预览 |
| ADS 2023 Update 2 至 ADS 2024 Update 1 | 实验性 |
| 更早版本 | 可发现本地文档时仅支持文档查询 |

## 下一步

- 受治理地调用版本匹配的官方 Python/AEL，避免每增加一个元件、图形或
  求解选项就新增一个 Bridge wrapper；
- 通过这条通用路径完成更丰富的 RF testbench、参数化单元、原生 DDS、
  版图和 EM 任务，并只把高价值、高复用流程提升为认证 workflow。

## 更多信息

- [安装与命令参考](docs/CLI_REFERENCE.md)
- [五个公开示例](docs/EXAMPLES.md)
- [能力与证据矩阵](docs/CAPABILITY_MATRIX.md)
- [架构与能力扩展原则](docs/ARCHITECTURE.md)
- [Operation 分类与迁移判断](docs/OPERATION_CLASSIFICATION.md)
- [会话与对话框行为](docs/DIALOG_AUTOMATION.md)
- [执行上下文契约](docs/EXECUTION_CONTEXT_CONTRACT.md)
- [版本契约](docs/RELEASE_CONTRACT.md)
- [更新记录](CHANGELOG.md)

## 截图操作说明

查看[复制上下文与 Agent 粘贴用法](docs/CONTEXT_GUIDE.md)，或[下载 PDF](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf)。
