---
name: ads-agent-bridge
description: Operate an exact Keysight ADS DE or DDS session through official Python using EDA Bridge Runtime (Protocol v2); use for Copy for AI context resolution, live inspection, single-Ctrl+Z live edits, isolated copy_solve circuit/Momentum simulations, setup and diagnosis.
---

# ADS Agent Bridge

Use the unified EDA Runtime MCP surface (`eda.context`, `eda.docs`, `eda.inspect`, `eda.run`, `eda.job`) and MCP resources (`eda://c/<id>`) as the primary Agent execution path. The `ads-agent` CLI supplies setup, installation discovery, add-on installation, and read-only diagnostics (`doctor`, `setup`, `addon`, `docs`, `skill`, `runtime`, `profiles`, `instances`).

Use `$ads-kb-docs` for documentation-only questions without launching or touching ADS.

Preserve the exact ADS installation/version, workspace, and slot + profile. DE and DDS are distinct runtimes; launching a DE workspace neither launches nor proves a DDS runtime.

## Single-Action `Copy for AI` Context Workflow

In Keysight ADS DE (schematic, layout, symbol, or workspace tree) and DDS, right-click or open the menu and click **`Copy for AI`**. The add-on atomically persists an `eda.context-ref/v1` record under `<ads_data_dir>/contexts/<id>.json` and places a compact Markdown link on the clipboard:

- Local DE: `[ADS · LNA_Stage1 · R1,C2](eda://c/7f3a9c)` (or `[ADS · LNA_Stage1](eda://c/7f3a9c)` with no selection)
- Local DDS: `[DDS · report.dds#Page1](eda://c/7f3a9c)`
- Remote SSH: `[ADS@host · LNA_Stage1 · R1,C2](eda://c/7f3a9c)`

Whenever the user pastes an `eda://c/<id>` link (or asks about their current selection), call `eda.context(action="resolve", refs=["eda://c/<id>"])` (or read the `eda://c/<id>` MCP resource) **first** to inspect the exact workspace, cellview, editor, selection items, bounding box, session pid/port, and `cellview_fingerprint` before acting. Never guess design names or active windows.

## Execution Lanes

| Tool / Mode | Target and Safety Contract |
| --- | --- |
| `eda.inspect` | Read-only official ADS Python (`def run(api, context): ...` or snippet setting `result`) on the live GUI session; zero transactions, zero undo entries. |
| `eda.run(mode="live")` (alias `"live_patch"`) | Default mode: operate directly on the currently open workspace/GUI session (open a workspace/schematic in GUI via `de.open_workspace(path)` + `de.open_design(...)` + `ael.call.de_bring_context_to_top_or_open_new_window(...)`, apply single-`Ctrl+Z` `db_uu.Transaction` edits without implicit save). Only pass `branch_name` when explicitly asked by the user. |
| `eda.run(mode="background")` | Detached zero-copy background simulation directly on the current workspace (no workspace cloning; exported artifacts written under `<ads_data_dir>/runs/<patch_id>/artifacts`; native ADS netlisting/simulation saves/writes datasets per ADS behavior). Supports circuit simulation (`context["helpers"].run_schematic_sim(cellview)`) and Momentum EM (`context["helpers"].run_momentum(work_dir, project)` / `context["helpers"].inspect_citi(path)`). |
| `eda.run(mode="copy_solve")` | Explicit opt-in isolated sandbox copy in `<ads_data_dir>/isolated_runs/<patch_id>/` (auto-pruned, max 3 kept) **only** when the user explicitly requests isolation or parallel destructive sweeps. Never auto-guess EDA hierarchy branching—backup/copy decisions belong to the user. |
| `eda.job` | Poll (`status`), wait (`wait`), cancel (`cancel`) a detached job. |

## Save policy and native Undo

In-place programmatic rollback is retired. DE edits remain grouped in a single
`db_uu.Transaction`; press native **Ctrl+Z** in ADS to undo. Use explicit
`branch_name` or `copy_solve` for isolation. Existing branch cells cause a conflict.
Validation failures preserve the scene and report `partial_mutation_possible=True`.

| `save_policy` | Wrapper behavior |
| --- | --- |
| `user_approval` (default) | No automatic save, except a newly created branch after validation. |
| `agent_decided` | Same wrapper behavior; the Agent decides whether to save explicitly. |
| `auto_save` | Save the DE target cellview after code and validation succeed. DDS returns `not_saved` with a warning. |

Receipts separately report `source_disk_state` (`changed`, `unchanged`, `unknown`),
`target_dirty` (boolean or null), and `save_result` (`saved`, `not_saved`, `failed`,
`unknown`). Unavailable observations remain unknown. A save failure never reruns code.
These fields describe wrapper saving and observed state; native code may itself write files.

## Documentation & SDK Symbols

Use `eda.docs` (`status`, `query`, `get`, `symbol`) for version-locked official Keysight ADS documentation and static SDK signatures (including `ads_agent_bridge.helpers`). Never guess constructors or argument orders from memory.

For setup, installation discovery, and add-on upgrade hygiene see
[administration-and-live-sessions.md](references/administration-and-live-sessions.md).
For isolated `copy_solve` circuit and Momentum workflows see
[background-native-workflows.md](references/background-native-workflows.md).
