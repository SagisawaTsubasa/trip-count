"""Check that strings.json and translations/*.json share the same key set."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def key_paths(obj: dict, prefix: str = "") -> set[str]:
    """Collect the dotted path of every leaf key in a translation tree."""
    keys: set[str] = set()
    for name, value in obj.items():
        path = f"{prefix}.{name}" if prefix else name
        if isinstance(value, dict):
            keys.update(key_paths(value, path))
        else:
            keys.add(path)
    return keys


def main(root: Path | None = None) -> int:
    """Report missing files and key-set mismatches; non-zero when out of sync."""
    component = (root or ROOT) / "custom_components" / "trip_count"
    strings = json.loads((component / "strings.json").read_text(encoding="utf-8"))
    reference = key_paths(strings)
    failures = 0
    # HA loads translations/<language>.json verbatim (no lower-casing), so
    # a missing or wrongly-cased file silently yields no translations.
    required = {"en.json", "zh-Hans.json"}
    actual = {path.name for path in (component / "translations").glob("*.json")}
    missing_files = sorted(required - actual)
    if missing_files:
        failures += 1
        print(f"translations: missing required files {missing_files}")
    for path in sorted((component / "translations").glob("*.json")):
        keys = key_paths(json.loads(path.read_text(encoding="utf-8")))
        missing = sorted(reference - keys)
        extra = sorted(keys - reference)
        if missing or extra:
            failures += 1
            print(f"{path.name}: missing={missing} extra={extra}")
        else:
            print(f"{path.name}: {len(keys)} leaf keys, in sync with strings.json")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
