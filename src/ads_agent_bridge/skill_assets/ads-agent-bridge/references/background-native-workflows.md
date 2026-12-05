# Background `copy_solve` workflows (Circuit & Momentum EM)

Use `eda.run(mode="copy_solve")` whenever a simulation, parametric sweep, or heavy layout/EM flow should run without blocking the live ADS GUI or mutating the user's open workspace.

## Execution Model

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
