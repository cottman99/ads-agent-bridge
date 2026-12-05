# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="150" alt="ADS Agent Bridge logo">
</p>

<p align="center"><strong>From an exact Keysight ADS selection or blank circuit to checked data and an editable DDS result.</strong></p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

**ADS Agent Bridge** is an open-source **MCP-ready Python automation bridge for Keysight ADS** (Design Environment schematic/layout, Data Display Server `DDS`, and Momentum) on **Windows and Linux**. It connects **Codex**, **Antigravity**, **Claude Code**, **Cursor**, **Pi**, and **DeepSeek Harness** via [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime) (`>=0.3.0a1,<0.4`), providing Point-and-Ask `[@eda:Sn ...]` handles, OpenAccess `design_manifest` inspection, reversible native `Transaction` edits, and isolated sibling simulations without exposing private PDKs or workspaces outside the ADS host.

![An RF engineer goes from a blank circuit through simulation to checked native results](docs/assets/readme/ads-engineer-workflow-v3.png)

---

## vNext Execution Architecture (`0.3.0a1`)

ADS Agent Bridge `0.3.0a1` partitions AI operations into three explicit risk tiers backed by official version-matched ADS Python and local documentation:

![ADS Agent Bridge v0.3.0a1 three execution modes inspect, live_patch, and copy_solve](docs/assets/readme/ads-vnext-execution-modes.png)

| Mode | What Happens in ADS | Mutability & Rollback |
| --- | --- | --- |
| **`inspect`** | Surfaces `open_cellviews` and decoded OpenAccess `design_manifest` in `eda.context`, plus `helpers.py` symbol lookup in `sdk_docs` | **Read-only** (zero writes) |
| **`live_patch`** | Executes inside the bound live DE/DDS session using native `Transaction`, `_cleanup_on_failure` (`undo` / `revert_design` / branch rollback), and LIFO patch superseding | **Reversible in-place** (never saves implicitly) |
| **`copy_solve`** | Clones target workspaces or Momentum EM inputs to a sibling directory, simulates, checks finite rows, exports CSV, and reopens editable native DDS plots | **Isolated copy** (original files untouched) |

---

## Point-and-Ask Selection Popover & Context Plugin

Select schematic instances, layout shapes, library tree nodes, or DDS items inside ADS, add a concise note in the DE/DDS selection popover, and paste the generated `[@eda:Sn ...]` handle straight into your Agent conversation.

![Four-step Point-and-Ask workflow from ADS selection to verified execution](docs/assets/readme/vnext-point-and-ask-flow.png)

- **Keyboard shortcuts**: Press `Enter` (`single` copy), `+ Stage` (`none`, queue silently in the 50-item ring buffer), or `Ctrl+Enter` (`batch` copy across tools and hosts).
- **Decoded OpenAccess & legacy compatibility**: `eda.context` automatically enriches bound targets with `open_cellviews` and `design_manifest`. Classic right-click **Copy ADS Context** (`ADS_CONTEXT` / `EDA_CONTEXT:v2:` readable JSON + checksum and Base64 contexts) remains 100% supported.
- **Native DE/DDS workflow**:
  1. Select the target object in ADS schematic, layout, library tree, or DDS.
  2. Trigger the selection popover (or click **Copy ADS Context**).
  3. Paste the `[@eda:Sn ...]` handle (or `EDA_CONTEXT:v2:` text) into Codex, Antigravity, Claude Code, Cursor, or DeepSeek Harness and describe your goal.
  4. Review readback values, rollback status, or freshly reopened DDS results.

See the [context interaction contract](docs/CONTEXT_INTERACTION.md), [illustrated guide](docs/CONTEXT_GUIDE.md), or [download ADS-Context-Guide.pdf](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/ADS-Context-Guide.pdf).

---

## 10-Second Quick Start

Prerequisites: a licensed **Keysight ADS** installation (**ADS 2025+** stable; **ADS 2024 Update 2** preview), Windows or Linux, and Python `>=3.10`.

```console
pipx install ads-agent-bridge
ads-agent setup
ads-agent quickstart
```

- Installing `ads-agent-bridge` automatically pulls compatible `eda-bridge-runtime>=0.3.0a1,<0.4`—no separate manual package install is needed.
- `ads-agent setup` discovers installed ADS roots explicitly, installs the DE/DDS context addon (`ads-agent addon install --profile both`), and configures cooperating Skills.
- `ads-agent quickstart` gates documentation lookup, addon registration, disposable workspace creation, minimal AC simulation, and dataset readback.

If `pipx` or Python `>=3.10` is not yet installed, use the versioned bootstrap installer for [Linux](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.sh) or [Windows PowerShell](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.3.0a1/install.ps1).

### Connect Any MCP Client (Codex, Antigravity, Claude Code, Cursor, DeepSeek Harness)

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

Or on a dedicated local/SSH ADS host, expose the Bridge to Runtime via:

```console
ads-agent runtime serve
```

Common direct CLI commands:

```console
ads-agent --pretty launch --workspace /path/to/MyWorkspace_wrk
ads-agent --pretty status
ads-agent disconnect
ads-agent addon uninstall
```

---

## Native ADS Results & Performance Benchmarks

> **Scope note:** All performance measurements below are bounded engineering observations on disposable synthetic workspaces, **not a full-product comparison** or universal vendor guarantee.

### End-to-End Circuit-to-DDS Acceptance (Real ADS Windows)

| Built in ADS Schematic | Result left editable in Native DDS |
| --- | --- |
| ![Native ADS schematic built in the public acceptance workspace](docs/assets/readme/ads-native-schematic.png) | ![Editable native ADS Data Display page created from the accepted dataset](docs/assets/readme/ads-native-dds.png) |

The public ADS 2026 Update 2.1 acceptance completed the request end to end:

- Built a 6-instance AC circuit from an empty workspace (`Demo_Amp` / testbench style), ran simulation, and returned **31** finite rows;
- Exported CSV and created two native DDS pages (rectangular & polar plots), then saved, closed, and freshly reopened the editable DDS file;
- Completed the 4-stage maintained Runtime plan in **4.312 seconds**;
- Supports continuing directly from **Copy ADS Context** / `[@eda:Sn ...]` selections and running Momentum inputs safely on sibling copies ([sanitized workflow evidence](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md)).

### Sub-Second Supervised Live-Edit Latency (`0.1.0a48` Baseline)

![Observed supervised live-edit latency in ADS and AEDT](docs/assets/readme/supervised-live-edit-latency.png)

| Supervised live operation (ADS 2026 Update 2.1) | Observed time | Guarantee |
| --- | ---: | --- |
| Warm parameter edit | **93–187 ms** | Immediate readback inside bound session |
| Create resistor + labeled wire + readback | **253 ms** | Native ADS transaction |
| Exact idempotent replay | **3 ms** | Zero duplicate objects |
| Patch-local rollback (no implicit save) | **21 ms** | Unwinds only created/edited items |

Both Codex and Pi independently passed the create, replay, and rollback contract ([live-edit evidence](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)).

### ADS 2027 Audited Headless AC & Knowledge Comparison

| Benchmark | EDA Runtime MCP + Skills | Official ADS MCP | Link & Data |
| --- | ---: | ---: | --- |
| Headless AC Execution (`Codex` + `Pi`) | 4/6 (`2.379 s` native median) | **6/6** (faster Agent turn) | [Method & data](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| Audited Knowledge (`K1`/`K3`/`K6`) | **18/18** | 12/18 | [Method & data](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 headless AC execution timing across Codex and Pi Agent](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 knowledge reliability by task, product surface, and Agent](docs/assets/readme/ads2027-knowledge-benchmark.svg)

Audited public dataset: [ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json). Notice this suite is a small isolated regression check (it does not benchmark installation, the DE/DDS context plugin, GUI session supervision, or every EM solver workflow; **not a full-product comparison**).

---

## What You Can Ask Your Agent

| Natural-language request | What ADS Agent Bridge verifies |
| --- | --- |
| *"Which ADS versions are installed here?"* | Discovers explicit ADS roots and probes live Python/DE capabilities |
| *"Find the Python API for this installed ADS release."* | Queries private local version-scoped documentation + indexed `helpers.py` |
| *"Inspect `[@eda:S1 R1]` before changing anything."* | Reads OpenAccess `design_manifest`, `open_cellviews`, and instance parameters read-only |
| *"Tune R1 / add a part in the open schematic without saving."* | Runs `live_patch` inside a native transaction with instant readback and rollback |
| *"Sweep parameters or run Momentum without risking my original."* | Uses `copy_solve` on a sibling copy, validates numeric data, and reopens DDS plots |
| *"Keep ADS open after finishing."* | Separates `disconnect` from identity-checked session `shutdown` |

See the [capability matrix](docs/CAPABILITY_MATRIX.md) for every maintained stop rule.

---

## ADS Version Support & Safety Boundaries

| ADS Generation | Support Level |
| --- | --- |
| **ADS 2025 and later** | Stable target (verified by runtime capability probes) |
| **ADS 2024 Update 2** | Preview |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | Experimental |
| **Older installations** | Documentation search only (if local docs are discoverable) |

- Local docs, PDKs, OA databases, tokens, and datasets stay on the ADS host; endpoints bind to loopback with random session tokens.
- Reused sessions verify exact ADS root, workspace path, process ID, and display identity.
- Arbitrary embedded Python execution and unguarded dynamic AEL stay disabled by default.
- Official Python executes inside governed contracts ([continuation contract](docs/CONTINUATION_CONTEXT.md)).

---

## FAQ

<details>
<summary><strong>1. Can ADS Agent Bridge corrupt my existing OpenAccess workspace or schematic?</strong></summary>
<p>No by default. Read-only queries use <code>inspect</code>, live UI tweaks wrap inside native ADS transactions with <code>_cleanup_on_failure</code> rollback and zero implicit save, and simulations run in isolated <code>copy_solve</code> sibling directories.</p>
</details>

<details>
<summary><strong>2. Does it support Keysight Momentum EM workflows?</strong></summary>
<p>Yes. Pre-generated or configured Momentum inputs solve on a protected sibling copy while keeping the source intact and checking finite N-port outputs before promotion.</p>
</details>

<details>
<summary><strong>3. What is the difference between <code>[@eda:Sn ...]</code> and <code>Copy ADS Context</code>?</strong></summary>
<p>In <code>0.3.0a1</code>, the selection popover emits lightweight <code>[@eda:Sn ...]</code> handles with <code>Enter</code> / <code>+ Stage</code> / <code>Ctrl+Enter</code> queue controls and live OpenAccess <code>design_manifest</code> resolution. Classic right-click <strong>Copy ADS Context</strong> (<code>ADS_CONTEXT</code> / <code>EDA_CONTEXT:v2:</code>) also works interchangeably.</p>
</details>

<details>
<summary><strong>4. Why does installing <code>ads-agent-bridge</code> pull <code>eda-bridge-runtime</code>?</strong></summary>
<p><code>eda-bridge-runtime</code> provides the shared 5-tool MCP server, <code>StagingStore</code>, SSH transport, and Web UI. Installing <code>ads-agent-bridge 0.3.0a1</code> enforces <code>eda-bridge-runtime&gt;=0.3.0a1,&lt;0.4</code> so Runtime and the ADS addon stay protocol-aligned.</p>
</details>

---

## Documentation Index

- [CLI & installation reference](docs/CLI_REFERENCE.md) · [Five public examples](docs/EXAMPLES.md)
- [Capability & evidence matrix](docs/CAPABILITY_MATRIX.md) · [Architecture](docs/ARCHITECTURE.md)
- [Native execution architecture](docs/NATIVE_EXECUTION.md) · [Continuation context contract](docs/CONTINUATION_CONTEXT.md)
- [Context interaction contract](docs/CONTEXT_INTERACTION.md) · [Illustrated context guide](docs/CONTEXT_GUIDE.md)
- [Operation classification](docs/OPERATION_CLASSIFICATION.md) · [Dialog automation](docs/DIALOG_AUTOMATION.md)
- [Execution context contract](docs/EXECUTION_CONTEXT_CONTRACT.md) · [Release contract](docs/RELEASE_CONTRACT.md) · [Changelog](CHANGELOG.md)
