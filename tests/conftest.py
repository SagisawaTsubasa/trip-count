"""Pytest configuration for the trip_count integration tests."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE = REPO_ROOT / "custom_components" / "trip_count"
sys.path.insert(0, str(PACKAGE))
# For tests that import the integration as a package (test_manager.py).
sys.path.insert(0, str(REPO_ROOT))
