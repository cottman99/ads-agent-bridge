# ADS Agent Bridge

<p align="center">
  <img src="docs/assets/readme/logo.png" width="136" alt="ADS Agent Bridge logo">
</p>

<p align="center">
  <strong>Right-click <em>Copy for AI</em> inside Keysight ADS, paste one short <code>eda://c/…</code> link, and finish with direct single-<code>Ctrl+Z</code> live edits, zero-copy in-place solves, or opt-in isolated circuit &amp; Momentum EM runs.</strong>
</p>

<p align="center">
  <strong>English</strong> · <a href="README.zh-CN.md">简体中文</a> ·
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="PyPI" src="https://img.shields.io/pypi/v/ads-agent-bridge"></a>
  <a href="https://pypi.org/project/ads-agent-bridge/"><img alt="Python" src="https://img.shields.io/pypi/pyversions/ads-agent-bridge"></a>
  <a href="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/cottman99/ads-agent-bridge/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License" src="https://img.shields.io/github/license/cottman99/ads-agent-bridge"></a>
</p>

<p align="center">
  <img src="docs/assets/readme/v05-dsh-inline-chips.png" alt="DeepSeek Harness composer mixing local Keysight ADS and remote SSH HFSS as native inline chips" width="820">
</p>

**ADS Agent Bridge (`v0.6.0a1`)** is an open-source **MCP automation bridge for Keysight ADS**—covering **DE schematic/layout/symbol**, **Data Display Server (`DDS`)**, and **Momentum EM** on **Windows and Linux** ADS hosts.

Paired with [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime) (`>=0.5.0a5,<0.7`, Protocol v2), it connects **11 verified AI clients** (including **Codex Desktop & VS Code**, **DeepSeek Harness**, **Claude Desktop / Code**, **Gemini CLI**, **OpenCode**, and **VS Code Chat**) on **Windows, macOS, or Linux** controllers directly to your open ADS workspace and selected components via zero-popup **`Copy for AI`** links and native `@` mentions.

---

## How It Works in 10 Seconds

```mermaid
flowchart LR
    A["1. Select in ADS DE or DDS\nRight-click: Copy for AI (<=50 ms)"] -->|"Atomic ~/.ads-agent/contexts/id.json\n+ [ADS · Cell · R1,C2](eda://c/7f3a9c)"| B["2. Paste or @ in Any AI Client\nMix multiple windows or SSH HFSS"]
    B -->|"Protocol v2\nFast Lane + Exec Lane"| C["3. Governed ADS Execution\neda.inspect / eda.live_patch / eda.copy_solve"]
    C --> D["Single-Ctrl+Z db_uu.Transaction\nIn-Place or Isolated hpeesofsim & Momentum EM\nLocal Version-Matched ADS Docs"]
```

- **One in-EDA command (`Copy for AI`)**: Available in ADS DE canvas right-click, DE workspace tree right-click (native multi-select supported), **Tools > ADS Agent**, and DDS right-click / menu. Zero popovers, zero staging queues.
- **Self-contained `eda.context-ref/v1` record**: Persists `cellview_fingerprint`, parsed ADS version (`eda_version`), active session PID/port, and selected objects atomically under `~/.ads-agent/contexts/<id>.json` (lazy 200-entry ring buffer) and copies a native capsule-ready link (`[ADS · LNA_Stage1 · R1,C2](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)`, configurable via `EDA_COPY_LINK_FORMAT=mcp-resource|eda|at`).
- **Works cleanly across all 11 AI clients (zero-daemon dual clipboard)**: Writes UTF-8 `text/plain` plus a fallback-preserving companion HTML span via Qt `QMimeData` (opt-out via `EDA_COPY_HTML=0`). **Codex Desktop & VS Code** turn local ADS/`/ui` `Ctrl+V` and **`@` → `EDA Bridge Runtime`** into clickable native cards; **DeepSeek Harness** turns both **`@`** and **`Ctrl+V` paste** into blue inline chips everywhere; **Claude / Gemini / OpenCode / VS Code Chat** discover live **MCP Resources** automatically.

---

## Visual Showcase

### 1. Real Native ADS 2026 Outputs (5.8 GHz 3rd-Order Chebyshev BPF)

| Native ADS Schematic (`rf_demo_lib:BPF_5p8GHz`) | Editable Native ADS Data Display (`S21`/`S11` + Smith Chart) |
| :---: | :---: |
| ![Native Keysight ADS 2026 schematic of a 5.8 GHz 3rd-order Chebyshev bandpass filter](docs/assets/readme/ads-native-schematic.png) | ![Native Keysight ADS 2026 Data Display window with ADS Agent menu, 5.8 GHz markers, S21/S11 traces, and Smith chart](docs/assets/readme/ads-native-dds.png) |

> **Example engineering turn:**
> ```text
> You:   Tune L1 and C1 in [ADS · BPF_5p8GHz · L1,C1](eda://c/7f3a9c) without saving,
>        then run a 2–10 GHz S-parameter verification (or Momentum EM via adsMomWrapper)
>        and leave an editable DDS with S21/S11 + Smith chart in the workspace.
> Agent: Resolves eda://c/7f3a9c → inspects schematic read-only (eda.inspect) →
>        applies single-Ctrl+Z db_uu.Transaction edit (eda.run mode="live") →
>        runs detached solve (mode="background", or opt-in mode="copy_solve") & reports verified metrics.
> ```

### 2. Native Cards, `@` Pickers & `/ui` Console

<p align="center">
  <img src="docs/assets/readme/v05-codex-paste-cards.png" alt="Codex Desktop composer turning pasted Copy for AI links into native clickable resourceMention cards with zero client plugin" width="800">
</p>

| Codex Desktop App — Two-Step `@` (`@` → `EDA Bridge Runtime`) | DeepSeek Harness (`DSH`) — One-Step `@` + Paste-to-Chip |
| :---: | :---: |
| ![Codex Desktop App two-step @ picker showing red EDA Bridge Runtime scope chip with recent ADS/HFSS captures and live sessions](docs/assets/readme/v05-codex-at-picker.png) | ![DeepSeek Harness @ picker listing recent ADS and remote SSH HFSS captures with live sessions and green EDA console button](docs/assets/readme/v05-dsh-at-picker.png) |
| *Local ADS / `/ui` `Ctrl+V` and `@` → `EDA Bridge Runtime` both insert clickable native cards.* | *Type `@` directly for the top `EDA` section, or `Ctrl+V` paste anywhere (local or RDP/VNC) to auto-collapse into blue inline chips.* |

> **2-line daily rule (Windows, macOS & Linux controllers):**
> - **DeepSeek Harness (`DSH`)**: `Ctrl+V` or `@` works identically everywhere (local or over `mstsc`/VNC) and always renders blue inline chips.
> - **Codex Desktop / Codex VS Code**: local ADS or `/ui` `Ctrl+V` turns straight into a clickable card; over remote desktop (`mstsc`/VNC), plain `Ctrl+V` still resolves cleanly via `eda.context`, or type **`@` → `EDA Bridge Runtime`** (newest capture is always on top) for a card. Full 5-scenario card table, link decoding & 11-client matrix: [EDA Bridge Runtime README](https://github.com/cottman99/eda-bridge-runtime#visual-showcase--how-to-read-cards-links--ui).

<p align="center">
  <img src="docs/assets/readme/v05-runtime-console.png" alt="EDA Bridge Runtime /ui management web console showing Connections, Active Jobs and Patches, and Recent Copies" width="760">
</p>

> **Reading links & `/ui` at a glance:** `[ADS · LNA_Stage1 · R1,C2](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)` encodes `<Tool> · <Cell> · <Selection>` + canonical `eda://c/<id>` (`eda://live/<conn>` binds the active window directly without clicking `Copy for AI`). In `eda-runtime serve` → `/ui` (or the green **`● EDA`** button in DSH), manage **`CONNECTIONS`** (`COPY LIVE` / `TEST`), track **`ACTIVE JOBS & PATCHES`** (`CANCEL` / `ROLLBACK`), and re-copy **`RECENT COPIES`**.

---

## 3-Minute Quick Start

Prerequisites: licensed **Keysight ADS** (**ADS 2025+** stable; **ADS 2024 Update 2** preview), Windows or Linux ADS host (and Windows, macOS, or Linux controller), Python `>=3.10`.

### Option A — Single PC (AI Client + ADS on One Machine)

```console
# 1. Install ads-agent-bridge + eda-runtime CLI together (Protocol v2)
pipx install --include-deps "ads-agent-bridge==0.6.0a1"

# 2. Discover your ADS installation, install DE/DDS Copy for AI addons & Skills
ads-agent setup

# 3. Register local ADS with EDA Bridge Runtime and verify Protocol v2
eda-runtime connect --local
eda-runtime doctor --probe
```

Expected green check from `eda-runtime doctor --probe`:

```text
[OK] ads-local     local · ads_agent_bridge 0.6.0a1 · eda-bridge.protocol/v2 (13 ops)
```

### Option B — Laptop AI Client (Windows / macOS / Linux) + Remote Linux ADS Server (SSH)

1. **On the remote Linux ADS server**: `pipx install "ads-agent-bridge==0.6.0a1"` and run `ads-agent setup`.
2. **On your laptop**: install `eda-bridge-runtime` and `ads-agent-bridge` in the same Python environment (so `connect` can bundle the SSH Worker Kernel) and provision in one command:

```console
python -m pip install "eda-bridge-runtime" "ads-agent-bridge"
eda-runtime connect --ssh user@ads-host
# Optional: start loopback /ui console, Streamable HTTP /mcp, or opt-in remote clipboard mirror
eda-runtime serve --mirror-remote-clipboard
```

No `pipx` or suitable Python yet? Use the versioned `v0.6.0a1` bootstrap installer for [Linux](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.6.0a3/install.sh) or [Windows PowerShell](https://github.com/cottman99/ads-agent-bridge/releases/download/v0.6.0a3/install.ps1).

### Connect Any MCP Client

Add to **Claude Code**, **VS Code Copilot**, **Codex**, **Cursor**, **Antigravity**, or any MCP host:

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

### Clean Upgrades & CLI Utilities

`ads-agent addon install` automatically prunes stale `.py`/`.pyc` files from previous installs and vendors strictly the 5 stdlib-only `execution_kernel` modules (`admission.py`, `errors.py`, `lease.py`, `native_program.py`, `python_execution.py`):

```console
ads-agent --pretty doctor
ads-agent --pretty instances list
ads-agent --pretty profiles
ads-agent addon install
ads-agent addon uninstall
```

---

## Protocol v2 Operations & Safety Model

ADS Agent Bridge implements all 13 canonical **Protocol v2** operations behind the 5 unified MCP tools (`eda.context`, `eda.docs`, `eda.inspect`, `eda.run`, `eda.job`):

- **Fast Lane (zero live GUI interruption)**: `bridge.info`, `context.list`, `context.get`, `docs.status`, `docs.query`, `docs.get`, `docs.symbol`, `job.status`, `job.cancel`.
- **Exec Lane (governed official ADS Python)**: `eda.inspect`, `eda.live_patch`, `eda.copy_solve`, `eda.rollback`.

| Execution Mode | What Happens in ADS | File Safety & Rollback Contract |
| :--- | :--- | :--- |
| **`eda.inspect`** | Read-only official ADS Python on the bound live session (cellviews, instances, nets, parameters) | **Strictly read-only** (zero transactions, zero undo entries) |
| **`eda.live_patch`** | Wraps live DE edits in a single `db_uu.Transaction` (one `Ctrl+Z` in ADS) with optional `branch_name` copy isolation | **Honest rollback modes**: `revert_unsaved` (verifies restored `cellview_fingerprint`), `delete_branch` (deletes branch cell), or `manual_undo` (reported honestly when prior unsaved edits exist—never calls destructive `revert_design()`) |
| **`eda.copy_solve`** | Detached worker runs circuit (`run_schematic_sim` / `hpeesofsim`) or **Momentum EM** (`adsMomWrapper` / `run_momentum` + `inspect_citi`) either **zero-copy in-place** (`mode="background"`, `isolate_copy=False`, artifacts isolated under `~/.ads-agent/runs/<patch_id>/artifacts`) or on an opt-in **bounded isolated copy** (`mode="copy_solve"`, `isolate_copy=True`, auto-pruned max 3 copies under `~/.ads-agent/isolated_runs/`) | **Zero workspace litter** (tracked & cancellable via `job.status` / `job.cancel`; no redundant double cold start when `validate_code` is omitted) |
| **`eda.rollback`** | Executes verified `revert_unsaved` or `delete_branch` recovery by `patch_id` | Refuses destructive discard whenever `rollback_mode == "manual_undo"` |

### ADS Version Support & Boundaries

| ADS Generation | Support Level |
| :--- | :--- |
| **ADS 2025 and later** | Stable target (verified by runtime capability probes) |
| **ADS 2024 Update 2** | Preview |
| **ADS 2023 Update 2 – ADS 2024 Update 1** | Experimental |
| **Older installations** | Documentation search only (if local docs are discoverable) |

- Private PDKs, OpenAccess workspaces, local vendor docs, and persisted context files (`0o600` on POSIX) stay strictly on the ADS host (`127.0.0.1` loopback only).

---

## Real ADS Evidence & Observed Performance

> **Scope note:** All numbers below are bounded engineering observations on disposable synthetic testbenches, **not a full-product comparison** or universal latency guarantee.

### Sub-Second Supervised Live Edits (ADS 2026 Update 2.1)

![Observed supervised live-edit latency in ADS and AEDT](docs/assets/readme/supervised-live-edit-latency.png)

| Supervised Live Operation | Observed Time | Guarantee |
| :--- | ---: | :--- |
| Warm parameter edit | **93–187 ms** | Immediate readback inside bound session |
| Create resistor + labeled wire + readback | **253 ms** | Native `db_uu.Transaction` |
| Exact idempotent replay | **3 ms** | Zero duplicate objects |
| Patch-local rollback (no implicit save) | **21 ms** | Undoes only that patch |

<details>
<summary><strong>End-to-End Circuit-to-DDS &amp; ADS 2027 Audited Comparisons</strong></summary>

- **Circuit → Simulation → Native DDS (4.312 s)**: Built a 6-instance AC circuit from an empty ADS 2026 Update 2.1 workspace, returned **31** finite dataset rows, exported CSV, and freshly reopened two editable DDS pages (rectangular & polar) in **4.312 seconds** ([sanitized workflow evidence](docs/VALIDATION_2026-08-30_CIRCUIT_TO_DDS.md) · [live-edit evidence](docs/VALIDATION_2026-08-31_LIVE_EDIT.md)).

| ADS 2027 Audited Regression Suite | EDA Runtime MCP + Skills | Official ADS MCP | Details |
| :--- | ---: | ---: | :--- |
| Headless AC Execution | 4/6 (`2.379 s` governed native median) | **6/6** (faster Agent turn) | [Method & data](docs/BENCHMARK_ADS2027_HEADLESS_AC.md) |
| Audited Knowledge (`K1`/`K3`/`K6`) | **18/18** | 12/18 | [Method & data](docs/BENCHMARK_ADS2027_KNOWLEDGE.md) |

![ADS 2027 headless AC execution timing](docs/assets/readme/ads2027-headless-ac-benchmark.svg)
![ADS 2027 knowledge reliability by task and surface](docs/assets/readme/ads2027-knowledge-benchmark.svg)

Machine-readable summary: [ads2027-v3-public-summary.json](docs/benchmarks/ads2027-v3-public-summary.json).

</details>

---

## FAQ & Documentation Index

<details>
<summary><strong>1. Can AI edits overwrite or corrupt my open ADS schematic?</strong></summary>
<p>Pure live edits (<code>eda.run(mode="live")</code> / <code>eda.live_patch</code>) run inside one native <code>db_uu.Transaction</code> (single <code>Ctrl+Z</code>) without the bridge calling <code>save()</code>, and report honest rollback modes (<code>revert_unsaved</code>, <code>delete_branch</code>, or <code>manual_undo</code> when prior unsaved edits exist). Default background solves (<code>mode="background"</code>) run in-place without cloning the workspace and follow native ADS netlisting/simulation disk-save behavior. Because ADS hierarchies (cellviews, cells, testbenches, substrates) have no universal automatic branch rule, the bridge never guesses—to protect valuable results, copy/switch in ADS and click <code>Copy for AI</code>, or explicitly request <code>branch_name</code> / <code>mode="copy_solve"</code>.</p>
</details>

<details>
<summary><strong>2. How do I upgrade cleanly from an earlier release to <code>v0.6.0a1</code>?</strong></summary>
<p>Run <code>pipx install --include-deps --force "ads-agent-bridge==0.6.0a1"</code> followed by <code>ads-agent addon install</code> (which automatically prunes obsolete pre-v0.5 addon files) and restart ADS.</p>
</details>

<details>
<summary><strong>3. Where are Momentum EM helpers located in <code>v0.6.0a1</code>?</strong></summary>
<p><code>adsMomWrapper</code>, <code>run_momentum</code>, and <code>inspect_citi</code> are integrated directly into <code>ads_agent_bridge/helpers.py</code> and automatically exposed inside <code>eda.copy_solve</code> programs and AST SDK docs (<code>eda.docs</code>).</p>
</details>

- **Guides**: [ADS Context Guide (`Copy for AI`)](docs/CONTEXT_GUIDE.md) · [CLI Reference](docs/CLI_REFERENCE.md) · [Capability Matrix](docs/CAPABILITY_MATRIX.md) · [Architecture](docs/ARCHITECTURE.md) · [Changelog](CHANGELOG.md)
- **Ecosystem**: [EDA Bridge Runtime](https://github.com/cottman99/eda-bridge-runtime) · [Virtuoso Agent Bridge](https://github.com/cottman99/virtuoso-agent-bridge) · [AnsysEM Agent Bridge](https://github.com/cottman99/ansysem-agent-bridge)
