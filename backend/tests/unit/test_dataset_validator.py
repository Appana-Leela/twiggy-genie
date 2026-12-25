"""Unit tests verifying dataset validator reports errors instead of dropping records."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from scripts.validate_dataset import DEFAULT_SOURCE_DIR, validate_dataset


def _copy_dataset(tmp_path: Path) -> Path:
    dest = tmp_path / "source"
    shutil.copytree(DEFAULT_SOURCE_DIR, dest)
    return dest


def test_validator_reports_checksum_tampering(tmp_path: Path) -> None:
    ds = _copy_dataset(tmp_path)
    readme = ds / "README.md"
    readme.write_text(readme.read_text(encoding="utf-8") + "\ntampered", encoding="utf-8")

    report = validate_dataset(ds)
    assert not report.is_valid
    assert any("SHA-256 mismatch for README.md" in err for err in report.errors)


def test_validator_reports_csv_json_mismatch_and_invalid_jain(tmp_path: Path) -> None:
    ds = _copy_dataset(tmp_path)
    dishes_path = ds / "dishes.json"
    dishes = json.loads(dishes_path.read_text(encoding="utf-8"))
    dishes[0]["price"] = 9999  # mismatch vs CSV
    dishes[1]["veg_type"] = "nonveg"
    dishes[1]["jain_friendly"] = True  # invalid domain rule
    dishes_path.write_text(json.dumps(dishes), encoding="utf-8")

    report = validate_dataset(ds)
    assert not report.is_valid
    assert any("D0001.price mismatch" in err for err in report.errors)
    assert any("D0002: jain_friendly=true requires veg_type='veg'" in err for err in report.errors)
