"""Source-only descriptions from the selected ADS installation."""

from pathlib import Path

from eda_bridge_runtime.source_symbols import describe_symbols


def describe(instance, query, limit=6):
    base = Path(instance.install_root) / "tools" / "python"
    roots = [base / "packages" / "keysight", base / "Lib" / "site-packages" / "keysight"]
    roots.extend(base.glob("lib/python*/site-packages/keysight"))
    helpers_file = Path(__file__).resolve().parent / "helpers.py"
    if helpers_file.is_file():
        roots.append(helpers_file)
    return describe_symbols(roots, query, version=instance.product_version, limit=limit)
