"""Pytest configuration for the trip_count integration tests."""

import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "custom_components" / "trip_count"
sys.path.insert(0, str(PACKAGE))
