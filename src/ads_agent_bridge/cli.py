from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .addon_installer import addon_status, install_addon, uninstall_addon
from .bridge_client import list_sessions
from .config import (
    configured_instances,
    load_config,
    select_instance,
    set_default,
    update_instances,
)
from .discovery import discover
from .docs_kb import (
    build_full_index,
    ensure_fast_index,
    get_document,
    query,
    start_background_build,
    status,
)
from .doctor import diagnose
from .onboarding import setup
from .skill_installer import install_skills, skill_status, uninstall_skills


def _emit(payload: Any, pretty: bool) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, indent=2 if pretty else None) + "\n"
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(serialized.encode("utf-8"))
        buffer.flush()
    else:
        print(serialized, end="")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ads-agent", description="Unofficial local-first ADS Agent Bridge."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--pretty", action="store_true", help="Pretty-print JSON output.")
    commands = parser.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser("doctor")
    doctor.add_argument("--ads-root", action="append", type=Path, default=[])
    doctor.add_argument("--search-root", action="append", type=Path, default=[])
    doctor.add_argument("--config-dir", type=Path, help="Explicit ADS hpeesof/config directory.")
    doctor.add_argument(
        "--no-ping",
        action="store_true",
        help="List bridge session files without contacting them.",
    )

    instances = commands.add_parser("instances")
    instances_commands = instances.add_subparsers(dest="instances_command", required=True)
    scan = instances_commands.add_parser("scan")
    scan.add_argument("--ads-root", action="append", type=Path, default=[])
    scan.add_argument("--search-root", action="append", type=Path, default=[])
    scan.add_argument(
        "--no-save",
        action="store_true",
        help="Inspect installations without updating the local instance registry.",
    )
    instances_commands.add_parser("list")
    use = instances_commands.add_parser("use")
    use.add_argument("instance_id")

    profiles = commands.add_parser(
        "profiles", help="Inspect supported ADS DE/DDS profiles and live sessions."
    )
    profiles.add_argument("--config-dir", type=Path, help="Explicit ADS hpeesof/config directory.")

    docs = commands.add_parser("docs")
    docs_commands = docs.add_subparsers(dest="docs_command", required=True)
    symbol = docs_commands.add_parser("symbol")
    symbol.add_argument("query")
    symbol.add_argument("--ads")
    symbol.add_argument("--limit", type=int, default=6)
    ensure = docs_commands.add_parser("ensure")
    ensure.add_argument("--ads")
    ensure.add_argument("--force", action="store_true")
    docs_build = docs_commands.add_parser("build")
    docs_build.add_argument("--ads")
    docs_build.add_argument("--force", action="store_true")
    docs_build.add_argument("--background", action="store_true")
    docs_status = docs_commands.add_parser("status")
    docs_status.add_argument("--ads")
    docs_query = docs_commands.add_parser("query")
    docs_query.add_argument("query")
    docs_query.add_argument("--ads")
    docs_query.add_argument("--limit", type=int, default=10, help="Return 1-20 bounded results.")
    docs_query.add_argument(
        "--domain",
        action="append",
        choices=("ads", "ael", "python", "dds"),
        default=[],
        help="Restrict lookup to one or more documentation domains.",
    )
    docs_get = docs_commands.add_parser("get")
    docs_get.add_argument("source_ref")
    docs_get.add_argument("--ads")
    docs_get.add_argument(
        "--focus", help="Return bounded sections centered on these symbols or terms."
    )
    docs_get.add_argument(
        "--max-chars",
        type=int,
        default=4000,
        help="Total focus budget, from 200 to 12000 characters.",
    )

    setup_parser = commands.add_parser("setup")
    setup_parser.add_argument("--ads-root", action="append", type=Path, default=[])
    setup_parser.add_argument("--search-root", action="append", type=Path, default=[])
    setup_parser.add_argument("--non-interactive", action="store_true")
    setup_parser.add_argument(
        "--config-dir", type=Path, help="Explicit ADS hpeesof/config directory."
    )
    setup_parser.add_argument(
        "--skip-skill",
        action="store_true",
        help="Do not install the public Bridge and Docs Skills for Codex.",
    )
    setup_parser.add_argument(
        "--no-background-docs",
        action="store_true",
        help="Do not enrich local docs in the background.",
    )

    skill = commands.add_parser("skill")
    skill_commands = skill.add_subparsers(dest="skill_command", required=True)
    for name in ("status", "install", "uninstall"):
        item = skill_commands.add_parser(name)
        item.add_argument(
            "selection",
            nargs="?",
            default="all",
            choices=("all", "bridge", "docs"),
        )
        item.add_argument("--target", choices=("codex", "agents"), default="codex")
        item.add_argument(
            "--root", type=Path, help="Explicit parent directory for installed skills."
        )
        if name == "install":
            item.add_argument("--force", action="store_true")

    addon = commands.add_parser("addon")
    addon_commands = addon.add_subparsers(dest="addon_command", required=True)
    addon_install = addon_commands.add_parser("install")
    addon_install.add_argument("--config-dir", type=Path)
    addon_install.add_argument("--profile", choices=("de", "dds", "both"), default="both")
    addon_status_parser = addon_commands.add_parser("status")
    addon_status_parser.add_argument("--config-dir", type=Path)
    addon_uninstall = addon_commands.add_parser("uninstall")
    addon_uninstall.add_argument("--config-dir", type=Path)
    addon_uninstall.add_argument("--profile", choices=("de", "dds", "both"), default="both")

    runtime = commands.add_parser(
        "runtime",
        help="Serve the EDA Bridge Protocol v2 over one persistent stdio channel.",
    )
    runtime_commands = runtime.add_subparsers(dest="runtime_command", required=True)
    runtime_serve = runtime_commands.add_parser(
        "serve",
        help="Serve ADS requests for local or persistent SSH transport.",
    )
    runtime_serve.add_argument(
        "--ledger",
        type=Path,
        help="Execution ledger path. Defaults to the private ADS Agent runtime directory.",
    )
    runtime_worker = runtime_commands.add_parser("worker", help="Run one claimed durable job.")
    runtime_worker.add_argument("--jobs", type=Path, required=True)
    runtime_worker.add_argument("--ledger", type=Path, required=True)
    runtime_worker.add_argument("--job-id", required=True)
    runtime_execute = runtime_commands.add_parser(
        "execute", help="Execute one Protocol v2 Runtime request JSON file."
    )
    runtime_execute.add_argument("--request", type=Path, required=True)
    runtime_execute.add_argument("--ledger", type=Path)
    return parser


def run(args: argparse.Namespace) -> tuple[Any, int]:
    if args.command == "runtime":
        if args.runtime_command == "worker":
            from .runtime_adapter import run_worker

            result = run_worker(args.jobs, args.ledger, args.job_id)
            return result.to_dict(), 0 if result.ok else 2
        if args.runtime_command == "execute":
            from eda_bridge_runtime.protocol import RequestEnvelope

            from .runtime_adapter import build_runtime, default_ledger_path

            envelope = RequestEnvelope.from_dict(
                json.loads(args.request.read_text(encoding="utf-8"))
            )
            result = build_runtime(args.ledger or default_ledger_path()).execute(envelope)
            return result.to_dict(), 0 if result.ok else 2
        if args.runtime_command == "serve":
            from .runtime_adapter import default_ledger_path, serve

            serve(args.ledger or default_ledger_path(), sys.stdin, sys.stdout)
            return {"status": "stopped"}, 0
    if args.command == "doctor":
        return diagnose(args.ads_root, args.search_root, args.config_dir, ping=not args.no_ping)
    if args.command == "instances":
        if args.instances_command == "scan":
            found = discover(args.ads_root, args.search_root)
            config = None if args.no_save else update_instances(found)
            return {
                "default_instance_id": None
                if config is None
                else config.get("default_instance_id"),
                "saved": config is not None,
                "instances": [item.to_dict() for item in found],
            }, 0
        if args.instances_command == "list":
            config = load_config()
            return {
                "default_instance_id": config.get("default_instance_id"),
                "instances": [item.to_dict() for item in configured_instances(config)],
            }, 0
        if args.instances_command == "use":
            return set_default(args.instance_id), 0
    if args.command == "profiles":
        return {
            "profiles": ("de", "dds"),
            "addon": addon_status(args.config_dir),
            "sessions": list_sessions(),
        }, 0
    if args.command == "docs":
        instance = select_instance(args.ads)
        if args.docs_command == "symbol":
            from .sdk_docs import describe

            return describe(instance, args.query, args.limit), 0
        if args.docs_command == "ensure":
            return ensure_fast_index(instance, force=args.force), 0
        if args.docs_command == "build":
            if args.background:
                return start_background_build(instance, force=args.force), 0
            payload = build_full_index(instance, force=args.force)
            return payload, 0 if payload.get("status") == "ready" else 2
        if args.docs_command == "status":
            return status(instance), 0
        if args.docs_command == "query":
            return query(instance, args.query, args.limit, domains=args.domain), 0
        if args.docs_command == "get":
            return get_document(
                instance, args.source_ref, focus=args.focus, max_chars=args.max_chars
            ), 0
    if args.command == "setup":
        payload = setup(
            roots=args.ads_root,
            search_roots=args.search_root,
            non_interactive=args.non_interactive,
            config_dir=args.config_dir,
            install_skill=not args.skip_skill,
            start_docs_build=not args.no_background_docs,
        )
        return payload, 0 if payload.get("status") == "ready" else 2
    if args.command == "skill":
        if args.skill_command == "status":
            return skill_status(args.selection, target=args.target, root=args.root), 0
        if args.skill_command == "install":
            payload = install_skills(
                args.selection,
                target=args.target,
                root=args.root,
                force=args.force,
            )
            return payload, 0 if payload.get("status") == "ready" else 2
        if args.skill_command == "uninstall":
            return uninstall_skills(args.selection, target=args.target, root=args.root), 0
    if args.command == "addon":
        profiles = ("de", "dds") if getattr(args, "profile", "both") == "both" else (args.profile,)
        if args.addon_command == "install":
            return install_addon(args.config_dir, profiles), 0
        if args.addon_command == "status":
            return addon_status(args.config_dir), 0
        if args.addon_command == "uninstall":
            return uninstall_addon(args.config_dir, profiles), 0
    raise ValueError("Unhandled command")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        payload, code = run(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        _emit({"status": "error", "error": str(exc)}, args.pretty)
        return 1
    _emit(payload, args.pretty)
    return code


if __name__ == "__main__":
    sys.exit(main())
