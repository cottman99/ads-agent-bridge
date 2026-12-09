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
| `eda.job` | Poll (`status`), wait (`wait`), cancel (`cancel`), or roll back (`rollback`) a patch or detached job. |

**Ask before saving**: a step that writes the person's open workspace to disk (`mode="background"`, or live code that saves or solves in place) returns `needs_approval` from `eda-bridge-runtime`. Say what will be saved and why, wait for their yes, then call again with `save_approved=true`; a saved edit leaves the no-prompt rollback path, so say that too. Offer `mode="copy_solve"` when they want their files untouched.

## Honest Rollback Modes (`eda.live_patch` & `eda.rollback`)

- **`revert_unsaved`**: Used when the target design had no prior unsaved modifications (`pre_modified=False`). `eda.rollback` reloads from disk and verifies the pre-patch `cellview_fingerprint` is restored.
- **`delete_branch`**: Used when `branch_name` was requested. `eda.rollback` closes any open branch windows and deletes the branch cell atomically.
- **`manual_undo`**: Reported honestly whenever the design already had prior unsaved edits (`pre_modified=True`). Programmatic `revert_design()` is never called so prior user edits are protected; press `Ctrl+Z` once in ADS to undo the single `db_uu.Transaction`.

## Documentation & SDK Symbols

Use `eda.docs` (`status`, `query`, `get`, `symbol`) for version-locked official Keysight ADS documentation and static SDK signatures (including `ads_agent_bridge.helpers`). Never guess constructors or argument orders from memory.

For setup, installation discovery, and add-on upgrade hygiene see
[administration-and-live-sessions.md](references/administration-and-live-sessions.md).
For isolated `copy_solve` circuit and Momentum workflows see
[background-native-workflows.md](references/background-native-workflows.md).
