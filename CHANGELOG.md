# Changelog

## 0.6.0a8.post2 - 2026-12-17

- Update the optional Pi benchmark adapter to MCP SDK 1.32.2 and refresh six vulnerable transitive dependencies. Run `npm ci --ignore-scripts` in `scripts/benchmark_support/pi-ads-mcp` after updating the source. The Python runtime dependencies are unchanged.

## 0.6.0a8.post1 - 2026-12-17

- Install the optional `rich` extra with Pillow 13 on Python 3.11+ or MSS on Python 3.10. This removes the old Pillow dependency from the 3.10 path and keeps targeted PNG capture and enhanced documentation conversion available.
- Use Selectolax for rich HTML extraction across supported Python versions, removing the Beautiful Soup / Soup Sieve dependency chain.
- Use a fresh environment to avoid retaining unused packages from a previous install, especially Pillow on Python 3.10. The default install and Runtime 0.6.0a8 are unchanged.

## 0.6.0a8 - 2026-12-17

- Copy a schematic selection or DDS trace into your question. The local and remote setup guides now install Runtime 0.6.0a8.

## 0.6.0a7 - 2026-12-15

- Use the updated Runtime for remote Copy for AI and reconnects. Check the trace name after switching plots and copy again when the selection changes.

## 0.6.0a6 - 2026-12-12

- Ship the verified Windows pipx setup instructions with DDS trace identity checks and the matching runtime.

## 0.6.0a5 - 2026-12-12

- Copy a DDS trace or marker and resolve its expression, axes and values when available. A live inspection or patch now stops if the original session, file, page or selection has changed.

## 0.6.0a4 - 2026-12-10

- **Bilingual README alignment & stale benchmark removal**: Align `README.md` and `README.zh-CN.md` with `v0.6.0a4` (`save_policy`, retired programmatic `eda.rollback`, Qt `postEvent` UI dispatch, streamlined `/ui`), remove outdated pre-v0.6.0a4 latency and ADS 2027 official MCP comparisons pending re-benchmarking, and bump `eda-bridge-runtime>=0.6.0a4,<0.7`.

## 0.6.0a3 - 2026-12-10

- **Event-driven Qt `postEvent` dispatcher**: Replace fixed 40 ms `QTimer` polling in `_Dispatcher` with Qt `postEvent` wakeup (zero idle firing, `<1 ms` dispatch) while preserving mock fallback.
- **Hot docs query optimization & security hardening**: Skip full-directory HTML `fingerprint()` walks on warm queries, clamp `max_chars` safely, tighten Linux `0o700`/`O_CREAT|O_EXCL 0o600` session token writes, and align SKILL/README docs with `eda-bridge-runtime>=0.6.0a3,<0.7`.

## 0.6.0a2 - 2026-12-09

- **Retire fragile in-place programmatic rollback**: Return explicit `unsupported_operation` on `eda.rollback` while preserving `db_uu.Transaction` for native single-`Ctrl+Z`; on validation failure, preserve the live state with `partial_mutation_possible=True`.
- **3-mode `save_policy` & honest post-execution observations**: Support `user_approval`, `agent_decided`, and DE `auto_save` (single-cellview save after success/validation, never re-running on save failure), reporting `source_disk_state`, `target_dirty`, and `save_result`.
- **Safer `branch_name` contract**: Conflict-fail if the target branch cell already exists rather than silently reusing/overwriting; depend on `eda-bridge-runtime>=0.6.0a2,<0.7`.

## 0.6.0a1 - 2026-12-06

- **Compatible with `eda-bridge-runtime` v0.6 (`>=0.5.0a5,<0.7`)**: Relax upper dependency bound from `<0.6` to `<0.7` so `ads-agent-bridge`, `ansysem-agent-bridge`, and `virtuoso-agent-bridge` co-install cleanly in one environment alongside `eda-bridge-runtime==0.6.0a1`.
- **Ecosystem cross-links**: Added [Virtuoso Agent Bridge](https://github.com/cottman99/virtuoso-agent-bridge) across bilingual `README.md` / `README.zh-CN.md`.

## 0.5.0a6 - 2026-12-06

- **Honest execution & user-owned isolation across `README.md`, `README.zh-CN.md`, `docs/CONTEXT_GUIDE.md`, and `ads-agent-bridge` Skill**:
  - Fix stale FAQ #1 and hero tagline to accurately state that default execution is direct in-place (`mode="live"` pure edits never auto-save; `mode="background"` runs in-place and follows native ADS netlisting/simulation disk-save behavior).
  - Clarify that the bridge never auto-guesses EDA hierarchy branching (cellviews, cells, testbenches, substrates)—users decide when/how to copy in ADS and click `Copy for AI`, or explicitly request `branch_name` / `mode="copy_solve"`.
- **Single-source-of-truth README & decoupled runtime baseline**: Deduplicate the full 5-scenario Codex matrix into a concise 2-line daily rule linking to `eda-bridge-runtime`, and keep the Protocol v2 dependency at `eda-bridge-runtime>=0.5.0a5,<0.6` so future runtime updates no longer force lockstep bridge releases.

## 0.5.0a5 - 2026-12-06

- Clarify bilingual `README.md`, `README.zh-CN.md`, and `docs/CONTEXT_GUIDE.md` with the 5-scenario Codex card table, 2-line daily rule (local vs `/ui` vs remote desktop `mstsc`/RDP/VNC plain-text forwarding), and Windows / macOS / Linux controller support.
- Require `eda-bridge-runtime>=0.5.0a5,<0.6` (which adds Linux Wayland `wl-copy` support alongside Windows, macOS `pbcopy`, and Linux X11 `xclip`/`xsel`).

## 0.5.0a4 - 2026-12-06

- **Dual-format fallback-preserving clipboard in ADS `Copy for AI` (`context.py` + `context_ui.py`)**: Write both `text/plain` and companion `<span resource-mention-resource-uri="eda://c/<id>" resource-mention-server="..." resource-mention-title="...">[Label](mcp-resource://…)</span>` `text/html` via Qt `QMimeData` (works natively on Windows & Linux DE/DDS; opt-out via `EDA_COPY_HTML=0`).
  - `Ctrl+V` pasting into **Codex Desktop App & Codex VS Code** now collapses directly into native clickable `resourceMention` cards, with zero side effects on DeepSeek Harness (`DSH`), Claude Desktop, ZCode, WorkBuddy, or CLIs.
- Require `eda-bridge-runtime>=0.5.0a4,<0.6`.

## 0.5.0a3 - 2026-12-06

- Fix read-only live ADS probing (`bridge.info` / `session_info`) and `eda.inspect` failing with `ValueError: Native execution requires a Worker admission ticket`: skip admission ticket validation and propagation when `leases` is empty.
- Eliminate unbounded sibling `*_patch_*` workspace cloning and redundant 4x SHA-256 directory scans + empty validation cold starts:
  - Support zero-copy `in_place` background execution (`eda.run(mode="background")`, `isolate_copy=False`) directly against the active workspace with artifacts isolated under `<ads_data_dir>/runs/<patch_id>/artifacts`.
  - Keep opt-in `eda.run(mode="copy_solve")` (`isolate_copy=True`) bounded inside `<ads_data_dir>/isolated_runs/<patch_id>/` (auto-pruned to at most 3 runs unless explicit `stage_dir` is supplied), skipping unnecessary SHA-256 hashing and skipping the 2nd ADS Python launch when `validate_code` is omitted.
- Accept non-failing `validate_code` return dicts in live patches and native programs without requiring a magic `"status": "passed"` key.
- Document the official live GUI open-workspace/open-design pattern (`de.open_workspace`, `de.open_design`, `ael.call.de_bring_context_to_top_or_open_new_window`) in ADS prompt hints and `ads-agent-bridge` skill.
- Require `eda-bridge-runtime>=0.5.0a3,<0.6`.

## 0.5.0a2 - 2026-12-05

- Emit native capsule-ready copy links by default from **`Copy for AI`** (`[ADS · <Design> · <Selection>](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F<id>)`, configurable via `EDA_COPY_LINK_FORMAT=mcp-resource|eda|at` and `EDA_MCP_SERVER_NAME`) while preserving canonical `eda.context-ref/v1` JSON (`uri: "eda://c/<id>"`).
- Extend `extract_context_id()` in the stdlib-only ADS addon to parse `mcp-resource://<server>/eda%3A%2F%2Fc%2F<id>` and `@<server>:eda://c/<id>` alongside `eda://c/<id>` and bare IDs.
- Require `eda-bridge-runtime>=0.5.0a2,<0.6` for native Codex `openai/mentions`, live `eda://live/<connection>` resources, and real-time `notifications/resources/list_changed` push.

## 0.5.0a1 - 2026-12-05

- Adopt EDA Bridge Protocol v2 (`eda-runtime.handshake/v2`, `eda-runtime.request/v2`, `eda-runtime.response/v2`) with flat response `data` and the 13 canonical bridge operations (`bridge.info`, `context.list`, `context.get`, `docs.status`, `docs.query`, `docs.get`, `docs.symbol`, `eda.inspect`, `eda.live_patch`, `eda.copy_solve`, `eda.rollback`, `job.status`, `job.cancel`).
- Replace popovers, staging queues, and legacy `EDA_CONTEXT`/`ADS_CONTEXT` handles with a single **`Copy for AI`** action in DE and DDS that atomically persists `eda.context-ref/v1` JSON under `<ads_data_dir>/contexts/<id>.json` (lazy 200-entry ring retention) and copies `[ADS · <Design> · <Selection>](eda://c/<id>)` to the clipboard.
- Preserve `db_uu.Transaction` single-`Ctrl+Z` wrapping for `eda.live_patch` with honest rollback modes (`revert_unsaved`, `delete_branch`, and `manual_undo` when prior unsaved edits exist).
- Port Momentum `adsMomWrapper` and `inspect_citi` helpers into `ads_agent_bridge.helpers` for first-class Momentum EM execution inside `eda.copy_solve`.
- Prune stale `.py` files from the installed addon and `execution_kernel` directories during `addon install` upgrades.
- Delete legacy popover UIs, staging queue, and superseded structured workflow/experience modules.
- Require `eda-bridge-runtime>=0.5.0a1,<0.6`; upgrade Runtime and Bridge packages together.

## 0.3.0a1 - 2026-12-04

- Add vNext `inspect`, `live_patch`, and `copy_solve` execution paths supporting transaction/branch rollback, isolated schematic/Momentum simulation, and LIFO patch superseding.
- Expose decoded OpenAccess workspace manifests (`design_manifest`) and `open_cellviews` in `eda.context`, and index `helpers.py` inside `sdk_docs`.
- Emit immutable `[@eda:Sn ...]` handles and explicit `single` / `batch` / `none` (`Enter` / `Ctrl+Enter` / `+ Stage`) copy intents from the ADS selection popover.
- Fix `nonlocal design` scoping in `_cleanup_on_failure` so validation-failure rollback invokes `undo` / `revert_design` reliably.
- Require `eda-bridge-runtime>=0.3.0a1,<0.4`; upgrade Runtime and Bridge packages together.

## 0.2.0a2 - 2026-10-23

- Copy readable Context JSON from the ADS selection plugin and accept older Base64 Contexts.
- Require Runtime 0.2.0a2 for the readable format; refresh the addon and reconnect Agent clients together.

## 0.2.0a1 - 2026-10-23

- Use official Python through one `native.execute` contract with independent live/background/offline modes and observe/mutate effects.
- Share Worker resource admission, idempotency, cancellation, structured errors and durable evidence across retained entry points.
- Prepare private versioned knowledge automatically; missing Markdown or experience does not disable execution.
- Remove the old native protocol and raw unsafe execution paths. Upgrade selected Bridges and Runtime together.


- Route engineering operations through the closest applicable experience before
  querying official documentation, while retaining documentation as the fallback
  for uncovered behavior, version drift, and contradictory execution evidence.
- Complete the ADS 2027 native AC experience with the exact greenfield workspace
  payload, scalar parameter assignment, design save, simulator import/return,
  timeout, and fresh-read mechanics established by controlled Codex and Pi
  calibration.

## 0.1.0a49 - 2026-09-01

- Publish the complete Runtime MCP native-batch contract, compact continuation
  references, and a validated ADS 2027 AC simulation experience with exact
  topology, wiring, dataset naming, and fresh-process validation evidence.
- Improve corpus-wide and multi-topic ADS documentation retrieval while
  keeping domain filters explicit, including corrected ADS 2027 Python DRC
  guidance.
- Add and audit the current-architecture comparison against the official ADS
  MCP across Codex and Pi Agent: Runtime passed 22/24 overall and 18/18
  knowledge runs; the official MCP passed 18/24 overall and all 6 focused
  execution runs, with its direct execution path remaining faster.

## 0.1.0a48 - 2026-08-31

- Extend the supervised live-design lane with bounded component and wire
  creation in the already-open ADS process, using one native transaction,
  immediate object readback, and exact-name preconditions.
- Add idempotent patch identifiers and patch-local rollback so a repeated Agent
  request creates no duplicate objects and recovery removes only objects owned
  by that patch.
- Adopt the shared Runtime `eda.live-edit/v1` envelope and validate the complete
  create, replay, and rollback journey independently through Codex and Pi Agent.

## 0.1.0a47 - 2026-08-31

- Add a real-time ADS design lane that captures the exact active design and
  applies bounded, typed instance-parameter patches inside the open GUI
  session with exact preconditions, one native transaction, and readback.
- Add explicit `keep_unsaved`, `save`, and `discard_unsaved` finalization so a
  supervised edit session does not create a project copy or permanent version
  for every small change.
- Validate Context-driven live editing and discard recovery through both Codex
  and Pi Agent against a disposable ADS design.

## 0.1.0a46 - 2026-08-31

- Match continuation Context versions against the selected ADS installation's
  equivalent year and product-update spellings while retaining the exact
  installation identity and fail-closed mismatch behavior.

## 0.1.0a45 - 2026-08-31

- Resolve content-bound continuation Contexts before lifecycle Context
  expansion, so an opaque exact-workspace handoff cannot be misread as a
  session record.

## 0.1.0a44 - 2026-08-31

- Let `workspace.create` return a separate content-bound continuation Context
  so the first governed `native.batch` can reuse the exact ADS version,
  workspace path, and source fingerprint without Agent rediscovery.

## 0.1.0a43 - 2026-08-31

- Add opaque, host-private, content-bound continuation Contexts for governed
  `native.batch`, including fail-closed target conflict and source-state checks.

## 0.1.0a42 - 2026-08-31

- Add governed official ADS Python batch execution for exact workspaces with
  declared effects, staging, timeout, fresh-process validation, artifact
  checks, source preservation, and non-overwrite promotion.
- Ship an advisory Bootstrap Experience Library for the existing certified
  workflows. Each compiled shortcut is bound to the current asset hash and ADS
  applicability; drift disables the shortcut without disabling native execution.
- Classify Bridge infrastructure, generic native execution, certified workflows,
  and acceptance probes separately so wrapper count is no longer treated as ADS
  capability coverage.

## 0.1.0a41 - 2026-08-31

- Extend the bounded native DDS contract with `ads.dds-report/v2`: one accepted
  dataset can produce up to 16 named pages containing rectangular or polar
  plots, while the existing single-page v1 contract remains compatible.
- Reject unknown plot kinds, duplicate page names, unbounded content, raw
  scripts, path escapes, and overwrite; save the editable `.dds` and verify the
  exact page sequence after a fresh reopen.
- Validate one blank-workspace-to-results Runtime plan on ADS 2026 Update 2.1 /
  Linux / `DISPLAY=:4.0`: six-instance circuit, 31 finite rows, two native DDS
  pages, rectangular and polar plots, all four stages passed in 4.312 seconds.

## 0.1.0a40 - 2026-08-30

- Project each newly launched agent-owned ADS session as a common
  `eda-runtime.resource/v1` resource with its managed-session id and typed
  `session.shutdown` release payload.
- Keep the existing nonce, slot, workspace, modal-dialog, and process ownership
  gates as the authority for shutdown; reused or user-owned ADS processes are
  never claimed by the common resource view.
- Validate one isolated ADS 2026 Update 2.1 launch and native bounded shutdown
  on Linux `DISPLAY=:4.0` without touching existing sessions or simulating.

## 0.1.0a39 - 2026-08-30

- Let a typed circuit-simulation plan request one safe deterministic `.ds`
  filename inside its output directory, while rejecting traversal, nested paths,
  non-dataset extensions, and overwrite.
- Make simulation output directly composable with `dds.create`, allowing the
  maintained blank-workspace → schematic → simulation → native DDS workflow to
  run as one validated Runtime plan without an Agent round trip between dataset
  discovery and report creation.
- Validate the four-stage plan on ADS 2026 Update 2.1 / Linux / `DISPLAY=:4.0`
  in 4.469 seconds of client-visible Runtime transport time.

## 0.1.0a38 - 2026-08-30

- Add composable typed `circuit.simulate` and `dds.create` Runtime operations,
  completing the first schematic-to-simulation-to-dataset-to-native-DDS path
  without accepting Agent-authored Python or AEL.
- Require explicit dataset row, column, and finite-value assertions; export the
  accepted variable block to CSV alongside the native dataset and generated
  netlist.
- Create bounded DDS equations and rectangular plots, save without overwrite,
  and fresh-reopen the native DDS file before acceptance.
- Accept `session.shutdown` slot selection from the advertised payload field,
  while rejecting conflicting target and payload slots before touching ADS.

## 0.1.0a37 - 2026-08-30

- Build one platform-aware ADS bundled-Python environment for quickstart,
  workspace creation, and structured design transactions instead of maintaining
  three divergent loader-path lists.
- Include the installed PDE core plug-in directory on Linux so the public
  Python route can import DE, DDS, and `emtools` without hard-coded user paths;
  this remains an API readiness gate and does not claim Momentum completion.
- Add a typed `momentum.run_generated` Runtime operation for an existing
  Momentum simulation-input bundle. It preserves the source, solves a staging
  sibling with the selected ADS installation, validates finite complete
  S-parameters, commits only verified output, and stops the solver process tree
  on timeout.

## 0.1.0a36 - 2026-08-29

- Add a generic typed `design.apply` Runtime operation for registered ADS
  schematic instance, parameter, and wire edits without accepting raw code.
- Preserve the source workspace, execute against a staging copy, freshly reopen
  and assert the saved design, then atomically promote the verified output.
- Publish the `ads.design-plan/v1` schema and reject unknown fields, stale
  expected state, unsafe path topology, overwrite, and unverified output.

## 0.1.0a35 - 2026-08-29

- Return `result_count` from documentation queries and `returned_chars` from
  focused retrieval so Agents can copy deterministic metadata instead of
  counting candidates or evidence text themselves.

## 0.1.0a34 - 2026-08-29

- Bound each documentation-query candidate to a compact snippet and one shared
  per-term evidence budget, reducing top-level Agent context before a focused
  `docs.get` without removing source identity or matched-term evidence.
- Preserve the existing bounded document expansion path for the one selected
  source instead of returning large overlapping excerpts for every candidate.

## 0.1.0a33 - 2026-08-29

- Require EDA Bridge Runtime `0.1.0a9` and route capability-proven ADS and
  documentation reads through its statically safe `eda.read` lane.
- Keep mutations on `eda.submit` and avoid repeated capability discovery after
  one MCP process has cached the typed operation metadata.

## 0.1.0a32 - 2026-08-28

- Add the automatically installed `eda-bridge-runtime` adapter and a persistent
  JSON-lines stdio service suitable for one long-lived local or SSH connection.
- Record ADS capability resolution and bridge round-trip timing in the unified
  execution ledger without exposing the embedded Bridge token.
- Copy rich bounded `EDA_CONTEXT/v2` snapshots with origin, session, target,
  selection, capabilities, and freshness while continuing to accept legacy
  `EDA_CONTEXT/v1` and `ADS_CONTEXT/v1` handles.
- Expose documentation status, query, and bounded get as Runtime typed
  operations without launching or probing live ADS.
- Make both public ADS Skills depend directly on the Runtime MCP so one user
  Skill selection reaches the normal local or SSH execution path.

All notable public changes are documented here.

## 0.1.0a31 - 2026-08-12

- Add a small public `ads-agent-bridge` operator Skill that teaches an Agent to
  preserve exact ADS instance, workspace, slot, and profile identity; use
  bounded context and evidence; and stop before unsafe or ambiguous actions.
- Keep `ads-kb-docs` as a separate documentation Skill and add symmetric routing
  between the two Skills so documentation-only work does not launch ADS and
  runtime work does not guess APIs from memory.
- Install, inspect, and remove both Skills together by default while retaining
  explicit `bridge` and `docs` selections, recoverable per-Skill backups, and
  exact-digest ownership markers.
- Preserve a complete unmanaged `ads-kb-docs` during the default install so the
  full ADS Agent Kit can coexist, while treating an unmanaged Bridge operator
  Skill as a conflict unless the user explicitly requests backed-up replacement.
- Make `setup` return `attention_required` with a nonzero exit when a Skill
  conflict remains instead of reporting the whole setup as ready.

## 0.1.0a30 - 2026-08-11

- Reframe the bilingual README around concrete Agent tasks and make the
  packaged DE/DDS plug-in, its separate lifecycle, and its bounded
  `ADS_CONTEXT` interaction model first-class product capabilities.
- Add a capability–mechanism–evidence matrix that separates validated,
  narrowly compared, bounded, and deliberately unclaimed behavior while
  keeping Kit-level memory and governance outside the Bridge product surface.
- Publish a controlled ADS 2027 headless AC execution microbenchmark: both the
  Bridge and official MCP completed all three formal repetitions on the first
  attempt; for this one task, Bridge used 43.4% fewer total tokens and had
  21.5% lower median wall time.
- Disclose the benchmark's execution-surface isolation, deterministic runtime
  and dataset gates, excluded environment-calibration run, sanitized per-run
  telemetry, and one-task interpretation boundary instead of presenting it as
  a general product ranking.

## 0.1.0a29 - 2026-08-11

- Replace filesystem-path-driven documentation lookup with version-bound
  opaque source references, typed source quality, bounded per-term evidence,
  explicit domain filtering, and controlled `docs get` expansion.
- Make the bootstrap index search API, AEL, and DDS page prefixes before full
  enrichment, keep private HTML out of the normal Agent path, and emit CLI JSON
  as UTF-8 on Windows and Linux.
- Keep a bounded reference/example quota in multi-term search results so a broad
  guide cannot completely hide higher-authority API or AEL evidence.
- Tighten the packaged Docs Skill around a three-route Python/AEL/UI decision
  policy, a three-round retrieval budget with a reserved fallback-route check,
  stable policy references, and an explicit no-raw-HTML stop rule.
- Prefer the most specific exact API-symbol title when generic and dependent
  symbols both match, and require full dependency signatures before runnable
  code is emitted instead of guessing constructors or argument order.
- Define one bounded retrieval round as a query plus at most one focused get,
  so dependent signatures can be verified without making the call budget
  ambiguous or unbounded.

## 0.1.0a28 - 2026-08-11

- Redesign the public README as a concise bilingual product entry point, add a
  light editorial hero and generated architecture illustration that distinguishes
  bidirectional local documentation retrieval, the packaged DE/DDS plug-in,
  bounded live control, and separate no-GUI automation; document SSH command
  execution as the current remote path and move the full command surface into a
  dedicated reference page.
- Preserve the real Linux ADS user profile during isolated Bridge acceptance,
  document `ADS_AGENT_HOME` as the isolation boundary, and add a non-blocking
  doctor warning when the usual ADS per-user preference file is not visible.
- Remove private development paths and infrastructure addresses from the
  maintained validation records.
- Pin every GitHub Actions dependency to an immutable commit and add regression
  checks for action pins, release references, and changelog version alignment.
- Accurately describe the accepted manual-publish release tag without claiming
  that lightweight tags are signed.

## 0.1.0a27 - 2026-08-10

- Fix the Windows bootstrap installer when the selected Python does not already
  provide pipx: treat the failed module probe as the expected signal to create
  the isolated pipx bootstrap environment instead of terminating under
  PowerShell's strict error policy.
- Prefer pipx's explicit `pip` backend when supported on Windows and Linux so an
  unrelated, incompatible `uv` executable on the user's PATH cannot break the
  one-package installation path; retain compatibility with older pipx versions
  that do not expose backend selection.
- Add a Windows integration gate that starts from a clean Python environment
  without pipx, installs the local package through the public installer, and
  verifies the resulting `ads-agent` CLI.

## 0.1.0a26 - 2026-08-10

- Reduce private documentation token cost by extracting the maintained page
  body, removing navigation/build chrome and private-use glyphs, preferring the
  visible H1 over browser-title branding, and eliminating duplicate headings.
- Rebuild version-scoped documentation indexes under schema 3 and expose live,
  committed enrichment progress while a background build is still running.
- Improve documentation retrieval by treating explicit ADS/Python/AEL/DDS
  terms as domain filters, ranking API reference and runnable examples ahead of
  generic pages, and centering bounded snippets on the best matching signature
  without destroying Python indentation.
- Return a structured nonzero Quickstart result when ADS automation exceeds its
  timeout, retaining bounded output and any partial-workspace path without
  accepting a late success record from the terminated process.
- Isolate runtime snapshot tests from a host's global ADS installation variable
  so the same wheel suite runs unchanged on developer machines and EDA servers.
- Validate the six-gate Quickstart with licensed ADS 2026 Update 2 on Windows,
  complete a 9,422-page private documentation rebuild with zero conversion
  errors, and pass clean package checks on Windows Python 3.10/3.12 and Linux
  Python 3.11/3.13.

## 0.1.0a25 - 2026-08-07

- Add the first `bridge-runtime-snapshot/v1` and
  `bridge-capability-descriptor/v1` contracts for compact Agent preflight.
- Expose a revision-aware `bridge runtime-snapshot` command that avoids copying
  the full context registry or returning full window inventories by default.
- Preserve the Kit/bridge boundary: the bridge reports live runtime facts while
  higher-level systems own task intent, authorization, routing, and evidence.
- Preserve nested descriptor and snapshot arrays across the authenticated wire
  serializer; live ADS validation caught and now covers the prior depth cutoff.
- Add a cross-platform pre-bridge Host UI contract with nonce/PID-bound window
  inventory, targeted PNG capture, fingerprint-bound client-relative clicks,
  native close, and explicit risk/authorization decisions.
- Package Pillow and Linux Xlib support so host-image handling works after the
  normal one-package install without a separate user dependency step.
- Keep product selection policy outside the package: no vendor title, license
  row, bundle id, or fixed-coordinate rules are embedded; ADS retains its own
  remembered selection after the verified first-run action.
- Keep Windows capture and actuation in physical client pixels by entering a
  per-monitor DPI-aware context before User32 geometry, Pillow capture, or
  client-relative input.

## 0.1.0a24 - 2026-08-07

- Add bounded `ADS_CONTEXT:v1` handles for exact DE design-window,
  Folder/Library tree, and live DDS window targets and selections.
- Validate each handle's encoded slot and profile before resolving its
  process-local id, and bound generic selection traversal as well as output.
- Keep live-object ownership inside a 64-entry process-local registry while
  exposing only bounded, token-free envelopes with freshness generations and
  explicit authorization requirements.
- Add safe bridge and CLI operations to list, inspect, refresh, and drop
  contexts without silently opening or mutating an ADS object.
- Split DE and DDS add-on entrypoints so DDS never exports the DE
  `generate_menu` hook, and unregister every callback through its documented
  profile-specific lifecycle.
- Add non-modal **Copy ADS Context** actions to supported right-click menus,
  DE's **Tools > ADS Context** menu, and a DDS-owned top-level menu, including
  empty-selection DDS pages and multi-item workspace context sets.

## 0.1.0a23 - 2026-08-06

- Adopt Linux `hpeesofde` and `hpeesofemx` processes only when both the exact
  managed-session nonce and slot match, so a short-lived `ads` wrapper cannot
  make a live ADS session appear orphaned or allow a duplicate launch.
- Report `waiting-for-host-ui` when a nonce-bound ADS process is alive but its
  embedded bridge is not reachable, with a bounded display, workspace, primary
  process, and observation-only candidate-process handoff.
- Include nonce-bound separate-process UI helpers in the host observation
  inventory without treating them as ADS ownership evidence.
- Add Linux and Windows bootstrap installers that find Python 3.10+, support an
  explicit interpreter or offline wheel, and provide a no-change preflight.
- Bootstrap missing `pipx` inside a dedicated virtual environment instead of
  modifying PEP 668 externally managed Python installations.
- Revalidate setup, six-gate quickstart, pre-bridge product selection,
  workspace readiness, bounded live examples, and native safe exit on Linux
  `DISPLAY=:4` without disturbing existing ADS sessions.

## 0.1.0a22 - 2026-08-06

- Add a cross-platform ADS Session Manager with workspace-bound launch,
  verified agent ownership, status, stateless disconnect, and native safe exit.
- Pass the workspace as both the ADS launch argument and process working
  directory, then verify the active workspace through the authenticated bridge.
- Refuse implicit slot reuse, different-workspace switching, user-owned
  shutdown, ownership mismatches, and shutdown while a modal dialog is active.
- Add bounded bridge commands for opening an empty workspace context and for
  prompting to save modified files before scheduling the native ADS exit.
- Prefer the supported `ads` launcher during installation discovery while
  retaining older executable-name fallbacks.
- Detach GUI ADS standard input from SSH and route stdout/stderr to a
  per-session local log so a successful remote launch returns promptly.
- Remove dead DE/DDS bridge records for a completed owned slot after native
  exit, while retaining live or identity-mismatched records.
- Refuse partially occupied slots and report exit only after every live bridge
  profile in the managed slot has stopped.
- Preserve a recoverable `starting` record and launch log when license,
  first-run, or add-on startup delays prevent the DE bridge from appearing.
- Serialize lifecycle mutations per slot across local client processes and fix
  identity-checked managed-record removal after a completed exit.
- Report bounded top-level window and modal state without title-specific rules
  or automatic clicks; surface launch as `blocked` when ADS needs user action.
- Make native modified-file prompting asynchronous and expose shutdown states,
  including `cancelled` and `awaiting-user-action`, instead of leaving a remote
  client request apparently hung.
- Add Agent-supervised dialog automation: independent watching, structured Qt
  labels/buttons/roles, optional targeted PNG capture for vision, and exact
  fingerprint-bound button actions with enforced risk and authorization floors.
- Revalidate the active modal fingerprint and target button inside the Qt
  actuation callback, expose its terminal state, and classify `No`, `NoToAll`,
  and `NoRole` at no lower than medium risk.
- Reacquire and raw-identity-check native ADS buttons after semantic inspection
  so dialogs that rebuild PySide wrappers remain safely actionable.
- Refuse existing-session reuse unless the bridge-reported ADS installation
  root matches the explicitly selected instance, before any workspace action.

## 0.1.0a21 - 2026-08-05

- Keep first-use documentation queries bounded: multi-term misses relax inside
  the local bootstrap index before a one-second, 200-file source fallback.
- Normalize client slot names exactly like the embedded bridge, so names such
  as `Windows-A21-Live` select the `windows_a21_live` session.
- Hide session records whose ADS process has exited, using a read-only Windows
  process probe instead of sending process signals.
- Return documentation enrichment state with every query so clients can
  distinguish bootstrap results from the completed private Markdown corpus.

## 0.1.0a20 - 2026-08-05

- Add a five-example public catalog with machine-readable prerequisites,
  state-change boundaries, acceptance evidence, and `examples list/show/run`.
- Add bounded live DE context, DDS dataset readback, and fixed read-only AEL
  workspace examples without enabling arbitrary embedded execution.
- Package a portable `ads-kb-docs` Codex skill with conflict-safe,
  recoverable install/status/uninstall commands.
- Keep fast documentation bootstrap immediately available while an optional
  background job converts installed HTML into private per-instance Markdown
  and enriches the local SQLite index.
- Keep version selection explicit and capability-driven across supported ADS
  installations; no example or skill is tied to the newest installed version.
- Include ADS's bundled Python libraries in the Linux headless runtime search
  path so the packaged quickstart does not depend on an interactive shell.

## 0.1.0a19 — 2026-08-05

- Add a read-only `ads-agent doctor` covering discovery, selected version,
  local docs, ADS Python, add-on registration, and live bridge sessions.
- Keep diagnostic reads from creating empty configuration, cache, data, or
  runtime directories.
- Record and enforce the external ADS automation context in the headless
  quickstart result.
- Build release distributions once, publish the exact artifacts to GitHub and
  PyPI, and verify their SHA256 values after upload.
- Update maintained GitHub Actions to Node 24-capable major versions.

## 0.1.0a18 — 2026-08-05

- Discover non-default Windows ADS installations from registered installer
  locations, including side-by-side versions on other drives.
- Publish through token-free PyPI Trusted Publishing with separate build and
  upload permission boundaries.
- Update the public installation path now that the package is available from
  PyPI.

## 0.1.0a17 — 2026-08-05

Initial limited public alpha.

- Discover and explicitly select local ADS installations on Windows and Linux.
- Classify stable, preview, experimental, and unsupported ADS generations.
- Build a private per-installation search index from locally installed HTML
  documentation without redistributing Keysight content.
- Install, inspect, upgrade, and uninstall the DE/DDS user add-on with backups.
- Connect to authenticated localhost-only DE and DDS bridge sessions.
- Keep arbitrary Python and AEL execution behind explicit two-sided unsafe
  opt-in.
- Run a disposable headless minimal-AC workspace and validate its ADS dataset.
- Locate Windows ADS user configuration through Keysight `eeenv/HOME` registry
  values, with an explicit config-directory override.
- Redact session bearer tokens from public CLI output.

Momentum, RFPro, FEM, SIPro, and PIPro are not part of this alpha's supported
workflow claim.
