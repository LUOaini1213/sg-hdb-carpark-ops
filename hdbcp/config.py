"""Paths and settings shared by the pipeline, the scripts and the tests."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
INPUTS = ROOT / "inputs"
CONTRACTS = ROOT / "contracts"
REFERENCE = ROOT / "data" / "reference"
DERIVED = ROOT / "data" / "derived"
RESULTS = ROOT / "results"
DASHBOARD = ROOT / "dashboard"


def raw_dir() -> Path:
    """Raw cache outside the repository (override with HDBCP_RAW_DIR)."""
    return Path(os.environ.get("HDBCP_RAW_DIR", Path.home() / ".cache" / "sg-hdb-carpark-ops"))


def load_yaml(path: Path) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def analysis() -> dict:
    return load_yaml(INPUTS / "analysis.yaml")


def contract() -> dict:
    return load_yaml(CONTRACTS / "carpark_availability.yaml")


def rules() -> dict:
    return contract()["quality_rules"]


def published() -> dict:
    return load_yaml(INPUTS / "hdb_published.yaml")


def window(cfg: dict | None = None) -> tuple[datetime, datetime, int]:
    w = (cfg or analysis())["window"]
    return datetime.fromisoformat(w["start"]), datetime.fromisoformat(w["end"]), int(w["step_min"])
