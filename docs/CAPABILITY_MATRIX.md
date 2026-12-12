# ADS Agent Bridge — Capability, Version & Boundary Matrix (`v0.6.0a5`)

This document is the single source of truth for **Keysight ADS** capabilities, version/OS coverage, `Copy for AI` surface precision, and confirmed vendor API boundaries. It is updated as ADS versions and bridge capabilities evolve.

## Status Legend

- **`✅ Verified`**: Exercised and confirmed against a real ADS installation on the listed version and OS (**Validated**).
- **`🟡 Partial / Degraded`**: Works with an explicit, honest degradation or narrower scope (**Available (bounded)**).
- **`🧪 Day-0 / Unverified`**: Implemented against official SDK/API specs, pending live verification on that target version/OS.
- **`⛔ Vendor Limit`**: Confirmed upstream Keysight ADS API / UI boundary (with exact technical evidence below).
- **`➖ N/A`**: Not applicable to this version or platform.

*(Historical isolated comparison notes remain archived separately in [`BENCHMARK_ADS2027_HEADLESS_AC.md`](BENCHMARK_ADS2027_HEADLESS_AC.md) and [`BENCHMARK_ADS2027_KNOWLEDGE.md`](BENCHMARK_ADS2027_KNOWLEDGE.md); those historical **Compared** lanes are not universal product rankings.)*

---

## 1. ADS Version × OS Support

| ADS Generation | Windows | Linux | Notes |
| :--- | :---: | :---: | :--- |
| **ADS 2026+ (2026 U1/U2, 2027)** | ✅ Verified | ✅ Verified | Full DE + DDS + Workspace Tree multi-select right-click (`add_main_popup_callback` + `selected_workspace_items`) |
| **ADS 2025 Update 2** | ✅ Verified | 🟡 Partial / Degraded | DE design windows & DDS supported; Workspace Tree right-click degrades to `unavailable` (see Vendor Limits) |
| **ADS 2024 Update 2** | 🟡 Partial / Degraded | 🟡 Partial / Degraded | Preview tier; capability-probed at runtime |
| **ADS 2023 U2 – 2024 U1** | 🟡 Partial / Degraded | 🟡 Partial / Degraded | Experimental tier |
| **Older ADS versions** | 🟡 Partial / Degraded | 🟡 Partial / Degraded | Local documentation search only (if local docs are discoverable) |

---

## 2. `Copy for AI` Surface, Entry Point & Selection Precision

| ADS Window / Surface | Supported Entry Points | Extracted Elements & Precision | ADS 2026+ | ADS 2025 U2 |
| :--- | :--- | :--- | :---: | :---: |
| **DE Schematic / Symbol Canvas** | Canvas right-click, `Tools > ADS Agent` | Selected instances (`master_lcv_name`), `InstPin`, wires, labels, nets, `bbox_uu`, `cellview_fingerprint` | ✅ Verified | ✅ Verified |
| **DE Layout Canvas** | Canvas right-click, `Tools > ADS Agent` | Selected shapes, instances, pins, nets, resolved layer names, `bbox_uu` | ✅ Verified | ✅ Verified |
| **DE Workspace / Folder / Library Tree** | Tree right-click (native multi-select) | Selected `WorkspaceItem` (`lib_name`, `cell_name`, `view_name`, `item_type`, `full_path_name`) | ✅ Verified | ⛔ Vendor Limit |
| **DDS (Data Display Server)** | Page right-click, `ADS Agent` menu | `.dds` path, `page`, `default_dataset`, `dataset_aliases`, `data_path`, plus rich **Plot** (`title`, child `traces`/`markers`), **Trace** (`expression`, `trace_type`, axes, `markers`), **TraceMarker** (`indep_value`, `dep_value`, `mode`, `index`), **LineMarker**, **Equation** (`expression`, `status`) | ✅ Verified | ✅ Verified |

---

## 3. Execution, `save_policy`, Solvers & Docs (`Protocol v2`)

| Capability | Mechanism | Status | Boundary / Contract |
| :--- | :--- | :---: | :--- |
| **Read-Only Inspect (`eda.inspect`)** | Official ADS Python via Qt `postEvent` UI dispatch (`<1 ms` dispatch) | ✅ Verified | Strictly read-only (zero transactions, zero undo entries). In DDS profile, populates `dds_file`, `dds_path`, `page`, `default_dataset`, `selected_objects`. A copied DDS target fails with `target_changed` when its session, file, page or selection no longer matches. Resolve the snapshot to read the original selection. |
| **Live Edit (`eda.run mode="live"`)** | Single `db_uu.Transaction` (one `Ctrl+Z`) + optional `branch_name` conflict-guarded copy | ✅ Verified | Governed by persistent 3-mode `save_policy`: `user_approval` (default, never auto-saves), `agent_decided`, or `auto_save` (single-cellview save after verified success). |
| **Programmatic Rollback (`eda.rollback`)** | Retired | ⛔ Vendor Limit | Explicitly returns `unsupported_operation`; engineers use native ADS `Ctrl+Z` or explicit `branch_name` / `copy_solve`. |
| **Background / Isolated Solve (`eda.run`)** | `hpeesofsim` (`run_schematic_sim`) & Momentum EM (`adsMomWrapper` / `run_momentum` + `inspect_citi`) | ✅ Verified | Zero-copy `mode="background"` or opt-in bounded `mode="copy_solve"` (max 3 auto-pruned copies). Cancellable via `eda.job(action="cancel")`. |
| **Local Version-Matched Docs (`eda.docs`)** | Hot-cached local HTML/Markdown index + AST Python SDK signatures | ✅ Verified | Private docs stay strictly on the ADS host. Retrieval evidence is not runtime execution proof. |

---

## 4. Confirmed Vendor Hard Limits

| Boundary | Status | Official Evidence |
| :--- | :---: | :--- |
| **ADS 2025 U2 Workspace Tree Right-Click** | ⛔ Vendor Limit | ADS 2025 U2 lacks both `keysight.ads.de.app.Application.add_main_popup_callback` and `de.app.experimental.selected_workspace_items()`. Raw Qt `QTreeView` hooking is intentionally avoided for stability; gracefully degrades to `unavailable`. |
| **Blank-Layout Momentum / RFPro / FEM / SIPro / PIPro Authoring** | 🟡 Partial / Degraded | `adsMomWrapper` solves generated Momentum inputs; blank-layout EM/RFPro/FEM/SIPro/PIPro authoring is not claimed as a turnkey bridge capability. |

*Note: Higher-level workflow orchestration, engineering memory, and project governance live in the Keysight ADS Agent Kit—those are not Bridge capabilities and are intentionally excluded from this matrix.*
