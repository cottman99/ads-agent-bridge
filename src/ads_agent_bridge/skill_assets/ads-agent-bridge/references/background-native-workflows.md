# Background workflows (Circuit & Momentum EM)

Use `eda.run(mode="background")` for detached, zero-copy execution on the current workspace without blocking the live ADS GUI. Native ADS netlisting and simulation can save designs and write datasets in that workspace; coordinate workspace writes with the live session.

Use `eda.run(mode="copy_solve")` only when the user requests an isolated workspace copy or parallel destructive sweeps. Avoiding GUI blocking alone does not require a copy.

| Mode | Workspace | Exported artifacts |
| --- | --- | --- |
| `background` | Current workspace, in place; no cloning | `<ads_data_dir>/runs/<patch_id>/artifacts` |
| `copy_solve` | Isolated copy under `<ads_data_dir>/isolated_runs/<patch_id>/` | Isolated run artifacts; at most 3 runs retained |

## Isolated `copy_solve` Execution Model

1. The bridge worker copies the source workspace to an isolated sibling staging directory, computes and verifies its SHA-256 `workspace_fingerprint`, and executes `def run(api, context)` in a fresh ADS Python subprocess.
2. `api` exposes `api.de`, `api.db` (`keysight.ads.de.db_uu`), `api.ael`, and `api.dds` (for DDS profile).
3. `context` exposes `context["workspace"]`, `context["artifact_root"]`, `context["helpers"]`, and `context["emit_progress"]`.
4. Optional `validate_code` runs `def validate(api, context)` in a fresh process returning `{"status": "passed"}` before atomic promotion of the output workspace and artifact directory.

## First-Class Helpers (`context["helpers"]`)

- **Circuit simulation**:
  `summary = context["helpers"].run_schematic_sim("lib:cell:schematic")`
  Generates the netlist, invokes `hpeesofsim`, summarizes dataset blocks into JSON, writes a `.csv` preview, and saves `sim_summary.json` under `context["artifact_root"]`.
- **Momentum EM (`adsMomWrapper` + CITI inspection)**:
  `mom = context["helpers"].run_momentum(work_dir, project="proj")`
  Invokes `adsMomWrapper -O -3D`, enforces process-tree timeout cleanup, validates `.cti`/`.afs`/`.sta` outputs, parses finite S-parameters with `inspect_citi`, and writes `momentum_summary.json` under `context["artifact_root"]`.
- **Progress reporting**:
  Call `context["emit_progress"]("simulating", "Running sweep point 3/10")` so `eda.job(action="status")` reports live progress.
