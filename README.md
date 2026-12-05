# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="150" alt="ADS Agent Bridge logo">
</p>

<p align="center"><strong>Select any component in Keysight ADS, type what you want, and leave with verified data and an editable DDS plot.</strong></p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

**ADS Agent Bridge** is an open-source **MCP-ready Python automation bridge for Keysight ADS** (DE schematic/layout, Data Display Server `DDS`, and Momentum) on **Windows and Linux**. Paired with [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime) (`>=0.3.0a1,<0.4`), it connects **Codex**, **Antigravity**, **Claude Code**, **Cursor**, **Pi**, and **DeepSeek Harness** directly to the exact ADS workspace and object you selected via Point-and-Ask `[@eda:Sn ...]` handles, reversible live transactions, and isolated sibling simulations.

![An RF engineer goes from a blank circuit through simulation to checked native results](docs/assets/readme/ads-engineer-workflow-v3.png)

---

## Live Showcase: Point-and-Ask & Real Native ADS Windows

### 1. Pop Up Point-and-Ask Right Inside ADS Schematic, Layout & DDS

Select components, nets, or library items inside Keysight ADS, write a short note, and press `Enter` (copy handle `[@eda:S2 ...]`), `+ 暂存 / Stage` (queue silently), or `Ctrl+Enter` (copy all queued groups together):

![Real ADS schematic with the Point-and-Ask selection popover queuing S1 and S2](docs/assets/readme/showcase-ads-popover.png)

> **Real conversation turn:**
> ```text
> You:  Set R1 = 50 Ohm in [@eda:S2 RuntimeEval_lib:Main:schematic] without saving,
>       then check AC sweep over 1 Hz – 1 MHz on a sibling copy and plot in DDS.
> Agent: Reads open ADS design structure → tunes R1 inside a native undoable transaction →
>        clones workspace to run AC simulation → verifies 31 finite rows & opens editable DDS.
> ```

### 2. Native ADS Schematic, Editable DDS Results & Tree/Canvas Menus

| Native ADS Schematic (Real Window Capture) | Editable Native DDS Plot Left in Project |
| --- | --- |
| ![Native ADS schematic built in the public acceptance workspace](docs/assets/readme/ads-native-schematic.png) | ![Editable native ADS Data Display page created from the accepted dataset](docs/assets/readme/ads-native-dds.png) |

You can also still trigger **Copy ADS Context** (`ADS_CONTEXT` / `EDA_CONTEXT:v2:` readable JSON) from either the ADS project tree or canvas right-click menu—upgraded Clients accept both formats seamlessly:

![ADS tree and canvas Copy ADS Context right-click menu](docs/images/context-actions.png)

See the updated [Context & Point-and-Ask Guide](docs/CONTEXT_GUIDE.md), or download the legacy [illustrated PDF](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf).

---

## 3-Minute Quick Start

Prerequisites: a licensed **Keysight ADS** installation (**ADS 2025+** stable; **ADS 2024 Update 2** preview), Windows or Linux, and Python `>=3.10`.

### Scenario A — Single PC (AI Client + ADS on One Machine)

```console
# 1. Install ads-agent-bridge + eda-runtime CLI together
pipx install --include-deps ads-agent-bridge

# 2. Discover your ADS installation and install DE/DDS addons + Skills
ads-agent setup
ads-agent quickstart

# 3. Register local ADS cleanly with EDA Bridge Runtime
eda-runtime connect --local
```

### Scenario B — Laptop AI Client + Remote Linux ADS Server (SSH)

1. **On the remote Linux ADS server**: `pipx install ads-agent-bridge` and run `ads-agent setup`.
2. **On your laptop**: install `eda-bridge-runtime==0.3.0a1` and register the SSH server in one command: `eda-runtime connect --ssh user@ads-server` (`eda-runtime ui` keeps SSH clipboard sync active).

No `pipx` or suitable Python yet? Use the versioned bootstrap installer for [Linux](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.sh) or [Windows PowerShell](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.ps1).

### Connect Any MCP Client

Add to **Antigravity**, **Claude Code**, **Cursor**, or any MCP client (`mcpServers` — your client launches stdio MCP automatically):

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

Or install the isolated Codex vNext profile via `eda-runtime agent-profile codex install --surface vnext`. Common direct CLI utilities:

```console
ads-agent --pretty launch --workspace /path/to/MyWorkspace_wrk
ads-agent --pretty status
ads-agent disconnect
ads-agent addon uninstall
```

---

## How Operations Stay Safe (3 Execution Tiers)

| Mode | What Happens in ADS | File Safety |
| --- | --- | --- |
| **`inspect`** | Reads open cellviews, decoded OpenAccess design structure, and local version-matched ADS Python/AEL APIs | **Read-only** (zero writes) |
| **`live_patch`** | Executes inside the exact bound live ADS GUI session using native ADS transactions and one-click undo/branch rollback | **Reversible in-place** (never saves implicitly) |
| **`copy_solve`** | Clones your workspace or Momentum input to a sibling directory, runs simulation, verifies finite rows, and reopens DDS plots | **Isolated copy** (original project untouched) |

---

## Real ADS Evidence & Observed Performance

> **Scope note:** All numbers below are bounded engineering observations on disposable synthetic testbenches, **not a full-product comparison** or universal latency guarantee.

### End-to-End Circuit → Simulation → Native DDS (4.312 s)

- Built a 6-instance AC circuit from an empty ADS 2026 Update 2.1 workspace, returned **31** finite dataset rows, exported CSV, and freshly reopened two editable DDS pages (rectangular & polar plots) in **4.312 seconds** for the 4-stage Bridge plan ([sanitized workflow evidence](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md)).

### Sub-Second Supervised Live Edits (`0.1.0a48` Baseline)

![Observed supervised live-edit latency in ADS and AEDT](docs/assets/readme/supervised-live-edit-latency.png)

| Supervised live operation (ADS 2026 Update 2.1) | Observed time | Guarantee |
| --- | ---: | --- |
| Warm parameter edit | **93–187 ms** | Immediate readback inside bound session |
| Create resistor + labeled wire + readback | **253 ms** | Native ADS transaction |
| Exact idempotent replay | **3 ms** | Zero duplicate objects |
| Patch-local rollback (no implicit save) | **21 ms** | Undoes only that patch |

Both Codex and Pi independently passed the create, replay, and rollback contract ([live-edit evidence](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)).

### ADS 2027 Audited Headless AC & Knowledge Comparison

| Suite | EDA Runtime MCP + Skills | Official ADS MCP | Details |
| --- | ---: | ---: | --- |
| Headless AC Execution (`Codex` + `Pi`) | 4/6 (`2.379 s` governed native median) | **6/6** (faster Agent turn) | [Method & data](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| Audited Knowledge (`K1`/`K3`/`K6`) | **18/18** | 12/18 | [Method & data](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 headless AC execution timing across Codex and Pi Agent](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 knowledge reliability by task, product surface, and Agent](docs/assets/readme/ads2027-knowledge-benchmark.svg)

Machine-readable summary: [ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json). Notice this suite is a small isolated regression check (it does not benchmark installation, the DE/DDS context plugin, GUI session supervision, or Momentum solves; **not a full-product comparison**).

---

## ADS Version Support & Boundaries

| ADS Generation | Support Level |
| --- | --- |
| **ADS 2025 and later** | Stable target (verified by runtime capability probes) |
| **ADS 2024 Update 2** | Preview |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | Experimental |
| **Older installations** | Documentation search only (if local docs are discoverable) |

- Private PDKs, OpenAccess workspaces, local vendor docs, and session tokens stay on the ADS host (`127.0.0.1` loopback only).
- Arbitrary unguarded embedded Python and dynamic AEL remain disabled; official Python runs inside governed [continuation contracts](docs/CONTINUATION_CONTEXT.md).

---

## FAQ & Documentation Index

<details>
<summary><strong>1. Can AI edits overwrite or corrupt my open ADS schematic?</strong></summary>
<p>No by default. Live GUI adjustments run inside native ADS transactions with instant rollback and zero implicit save, while parameter sweeps and Momentum solves clone into protected sibling directories.</p>
</details>

<details>
<summary><strong>2. Both <code>[@eda:Sn ...]</code> and <code>Copy ADS Context</code> exist—which should I use?</strong></summary>
<p>Use the Point-and-Ask popover (<code>Enter</code> / <code>+ Stage</code> / <code>Ctrl+Enter</code>) to paste ultra-short <code>[@eda:Sn ...]</code> handles that also mix ADS and AEDT items. Classic right-click <strong>Copy ADS Context</strong> (<code>ADS_CONTEXT</code> / <code>EDA_CONTEXT:v2:</code>) works interchangeably.</p>
</details>

<details>
<summary><strong>3. What if I run <code>pipx install ads-agent-bridge</code> without <code>--include-deps</code>?</strong></summary>
<p><code>eda-runtime</code> won't be exposed on your <code>PATH</code>. Reinstall with <code>pipx install --include-deps --force ads-agent-bridge</code> or <code>python -m pip install "eda-bridge-runtime==0.3.0a1"</code>.</p>
</details>

- [CLI & installation reference](docs/CLI_REFERENCE.md) · [Capability & evidence matrix](docs/CAPABILITY_MATRIX.md) · [Five public examples](docs/EXAMPLES.md)
- [Architecture](docs/ARCHITECTURE.md) · [Native execution](docs/NATIVE_EXECUTION.md) · [Continuation context contract](docs/CONTINUATION_CONTEXT.md)
- [Context guide](docs/CONTEXT_GUIDE.md) · [Context interaction contract](docs/CONTEXT_INTERACTION.md) · [Operation classification](docs/OPERATION_CLASSIFICATION.md)
- [Dialog automation](docs/DIALOG_AUTOMATION.md) · [Execution context contract](docs/EXECUTION_CONTEXT_CONTRACT.md) · [Release contract](docs/RELEASE_CONTRACT.md) · [Changelog](CHANGELOG.md)
