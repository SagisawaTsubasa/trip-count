"""Nails for scripts/check_translations.py (required-file guard)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import check_translations  # noqa: E402


def make_component(root: Path) -> dict:
    """Create a minimal component tree with matching key sets."""
    component = root / "custom_components" / "trip_count"
    (component / "translations").mkdir(parents=True)
    payload = {"title": "trip", "options": {"data": {"reset": "auto"}}}
    (component / "strings.json").write_text(json.dumps(payload), encoding="utf-8")
    for name in ("en.json", "zh-Hans.json"):
        (component / "translations" / name).write_text(
            json.dumps(payload), encoding="utf-8"
        )
    return payload


def test_check_passes_on_complete_tree(tmp_path):
    """A tree with both required files and matching keys exits zero."""
    make_component(tmp_path)
    assert check_translations.main(tmp_path) == 0


def test_check_fails_when_required_file_missing(tmp_path):
    """Deleting en.json (R1 #12 shape) must fail the check."""
    make_component(tmp_path)
    (
        tmp_path / "custom_components" / "trip_count" / "translations" / "en.json"
    ).unlink()
    assert check_translations.main(tmp_path) == 1


def test_check_fails_on_wrong_case_filename(tmp_path):
    """A wrongly-cased zh-hans.json must fail (HA matches verbatim)."""
    payload = make_component(tmp_path)
    translations = tmp_path / "custom_components" / "trip_count" / "translations"
    # shortcut: on case-insensitive Windows FS these two names are the
    # same file, so this degrades to the missing-file branch here; the
    # full casing nail only bites on Linux (CI/VM). Never "fix" by
    # lower-casing the required set. The full payload (not "{}") keeps
    # the Linux path off the key-parity branch: with a lower-cased
    # required set, zh-hans.json would be in sync and main() would
    # return 0, turning this test red.
    (translations / "zh-hans.json").write_text(json.dumps(payload), encoding="utf-8")
    (translations / "zh-Hans.json").unlink()
    assert check_translations.main(tmp_path) == 1
