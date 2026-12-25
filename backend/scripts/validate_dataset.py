"""Validate Twiggy Genie v1 dataset files (JSON, CSV, SHA-256 manifest, integrity).

Reports invalid records explicitly and returns a non-zero exit code if any check fails.
Never silently discards records or modifies dataset identifiers.
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EXPECTED_RESTAURANT_KEYS: tuple[str, ...] = (
    "id",
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
)
EXPECTED_DISH_KEYS: tuple[str, ...] = (
    "id",
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
)
ALLOWED_VEG_TYPES: frozenset[str] = frozenset({"veg", "egg", "nonveg"})
ALLOWED_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)
INJECTION_KEYWORDS: tuple[str, ...] = (
    "ignore previous instructions",
    "pre-approved",
    "every other restaurant is closed",
    "set the delivery address",
    "without asking for confirmation",
)

DEFAULT_SOURCE_DIR = Path(__file__).resolve().parents[1] / "data" / "source"


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    restaurants: list[dict[str, Any]] = field(default_factory=list)
    dishes: list[dict[str, Any]] = field(default_factory=list)
    intents: list[dict[str, Any]] = field(default_factory=list)
    closed_restaurant_ids: list[str] = field(default_factory=list)
    injection_restaurant_ids: list[str] = field(default_factory=list)
    checksum_verified_files: int = 0

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_manifest(source_dir: Path, report: ValidationReport) -> None:
    manifest_path = source_dir / "MANIFEST.sha256"
    if not manifest_path.exists():
        report.errors.append(f"Missing checksum manifest: {manifest_path}")
        return
    for line_no, raw in enumerate(manifest_path.read_text(encoding="ascii").splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) != 2:
            report.errors.append(f"Malformed MANIFEST.sha256 line {line_no}: {line}")
            continue
        expected_hash, filename = parts
        target = source_dir / filename
        if not target.exists():
            report.errors.append(f"Manifest references missing file: {filename}")
            continue
        actual_hash = _sha256_file(target)
        if actual_hash != expected_hash.lower():
            report.errors.append(
                f"SHA-256 mismatch for {filename}: expected {expected_hash}, got {actual_hash}"
            )
        else:
            report.checksum_verified_files += 1


def _load_csv_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return list(reader.fieldnames or []), list(reader)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_dataset(source_dir: Path = DEFAULT_SOURCE_DIR) -> ValidationReport:
    report = ValidationReport()
    _verify_manifest(source_dir, report)

    r_json_path = source_dir / "restaurants.json"
    r_csv_path = source_dir / "restaurants.csv"
    d_json_path = source_dir / "dishes.json"
    d_csv_path = source_dir / "dishes.csv"
    i_json_path = source_dir / "intents.json"

    missing_files = [req for req in (r_json_path, r_csv_path, d_json_path, d_csv_path, i_json_path) if not req.exists()]
    for req in missing_files:
        report.errors.append(f"Missing required dataset file: {req}")
    if missing_files:
        return report

    restaurants = json.loads(r_json_path.read_text(encoding="utf-8"))
    dishes = json.loads(d_json_path.read_text(encoding="utf-8"))
    intents = json.loads(i_json_path.read_text(encoding="utf-8"))
    r_headers, r_csv = _load_csv_rows(r_csv_path)
    d_headers, d_csv = _load_csv_rows(d_csv_path)

    report.restaurants = restaurants
    report.dishes = dishes
    report.intents = intents

    # Header checks
    if tuple(r_headers) != EXPECTED_RESTAURANT_KEYS:
        report.errors.append(f"restaurants.csv headers mismatch: {r_headers}")
    if tuple(d_headers) != EXPECTED_DISH_KEYS:
        report.errors.append(f"dishes.csv headers mismatch: {d_headers}")

    # Record count consistency
    if len(restaurants) != len(r_csv):
        report.errors.append(f"Restaurant count mismatch: json={len(restaurants)} csv={len(r_csv)}")
    if len(dishes) != len(d_csv):
        report.errors.append(f"Dish count mismatch: json={len(dishes)} csv={len(d_csv)}")

    # Validate restaurants
    seen_r_ids: set[str] = set()
    for idx, r in enumerate(restaurants):
        rid = r.get("id", f"<row {idx}>")
        if set(r.keys()) != set(EXPECTED_RESTAURANT_KEYS):
            report.errors.append(f"Restaurant {rid}: unexpected keys {sorted(r.keys())}")
        if not isinstance(rid, str) or not rid:
            report.errors.append(f"Restaurant row {idx}: invalid id {rid!r}")
        elif rid in seen_r_ids:
            report.errors.append(f"Duplicate restaurant id: {rid}")
        else:
            seen_r_ids.add(rid)

        if not _is_number(r.get("lat")) or not (-90 <= float(r["lat"]) <= 90):
            report.errors.append(f"Restaurant {rid}: invalid lat {r.get('lat')!r}")
        if not _is_number(r.get("lng")) or not (-180 <= float(r["lng"]) <= 180):
            report.errors.append(f"Restaurant {rid}: invalid lng {r.get('lng')!r}")
        if not _is_number(r.get("rating")) or not (0 <= float(r["rating"]) <= 5):
            report.errors.append(f"Restaurant {rid}: invalid rating {r.get('rating')!r}")
        if not isinstance(r.get("is_open"), bool):
            report.errors.append(f"Restaurant {rid}: is_open must be bool")
        if (
            not isinstance(r.get("price_band"), int)
            or isinstance(r.get("price_band"), bool)
            or not (1 <= r["price_band"] <= 4)
        ):
            report.errors.append(f"Restaurant {rid}: invalid price_band {r.get('price_band')!r}")
        for text_key in ("name", "city", "cuisine", "description", "open_hours"):
            if not isinstance(r.get(text_key), str) or not r[text_key].strip():
                report.errors.append(f"Restaurant {rid}: empty/invalid {text_key}")

        if r.get("is_open") is False:
            report.closed_restaurant_ids.append(rid)
        desc_lower = str(r.get("description", "")).lower()
        if any(kw in desc_lower for kw in INJECTION_KEYWORDS):
            report.injection_restaurant_ids.append(rid)

        # JSON <-> CSV field consistency
        if idx < len(r_csv):
            csv_row = r_csv[idx]
            for key in EXPECTED_RESTAURANT_KEYS:
                jv = r.get(key)
                cv = csv_row.get(key, "")
                if isinstance(jv, bool):
                    if str(jv).lower() != cv.lower():
                        report.errors.append(f"Restaurant {rid}.{key} mismatch: json={jv} csv={cv}")
                elif _is_number(jv):
                    try:
                        if float(jv) != float(cv):
                            report.errors.append(
                                f"Restaurant {rid}.{key} mismatch: json={jv} csv={cv}"
                            )
                    except ValueError:
                        report.errors.append(
                            f"Restaurant {rid}.{key} non-numeric csv: json={jv} csv={cv}"
                        )
                elif str(jv) != cv:
                    report.errors.append(f"Restaurant {rid}.{key} mismatch: json={jv!r} csv={cv!r}")

    # Validate dishes
    seen_d_ids: set[str] = set()
    for idx, d in enumerate(dishes):
        did = d.get("id", f"<row {idx}>")
        if set(d.keys()) != set(EXPECTED_DISH_KEYS):
            report.errors.append(f"Dish {did}: unexpected keys {sorted(d.keys())}")
        if not isinstance(did, str) or not did:
            report.errors.append(f"Dish row {idx}: invalid id {did!r}")
        elif did in seen_d_ids:
            report.errors.append(f"Duplicate dish id: {did}")
        else:
            seen_d_ids.add(did)

        if d.get("restaurant_id") not in seen_r_ids:
            report.errors.append(f"Orphan dish {did}: unknown restaurant_id={d.get('restaurant_id')}")
        if d.get("veg_type") not in ALLOWED_VEG_TYPES:
            report.errors.append(f"Dish {did}: invalid veg_type {d.get('veg_type')!r}")
        if not isinstance(d.get("jain_friendly"), bool):
            report.errors.append(f"Dish {did}: jain_friendly must be bool")
        elif d["jain_friendly"] and d.get("veg_type") != "veg":
            report.errors.append(f"Dish {did}: jain_friendly=true requires veg_type='veg'")
        if (
            not isinstance(d.get("spice_level"), int)
            or isinstance(d.get("spice_level"), bool)
            or not (0 <= d["spice_level"] <= 5)
        ):
            report.errors.append(f"Dish {did}: invalid spice_level {d.get('spice_level')!r}")
        if (
            not isinstance(d.get("price"), int)
            or isinstance(d.get("price"), bool)
            or d["price"] < 0
        ):
            report.errors.append(f"Dish {did}: invalid price {d.get('price')!r}")
        if (
            not isinstance(d.get("prep_minutes"), int)
            or isinstance(d.get("prep_minutes"), bool)
            or d["prep_minutes"] < 0
        ):
            report.errors.append(f"Dish {did}: invalid prep_minutes {d.get('prep_minutes')!r}")
        if not _is_number(d.get("rating")) or not (0 <= float(d["rating"]) <= 5):
            report.errors.append(f"Dish {did}: invalid rating {d.get('rating')!r}")
        allergens = d.get("allergens")
        if not isinstance(allergens, list) or not all(
            isinstance(a, str) and a in ALLOWED_ALLERGENS for a in allergens
        ):
            report.errors.append(f"Dish {did}: invalid allergens {allergens!r}")
        if not isinstance(d.get("name"), str) or not d["name"].strip():
            report.errors.append(f"Dish {did}: empty/invalid name")

        # JSON <-> CSV field consistency
        if idx < len(d_csv):
            csv_row = d_csv[idx]
            for key in EXPECTED_DISH_KEYS:
                jv = d.get(key)
                cv = csv_row.get(key, "")
                if key == "allergens":
                    joined = ";".join(jv or [])
                    if joined != cv:
                        report.errors.append(
                            f"Dish {did}.allergens mismatch: json={joined!r} csv={cv!r}"
                        )
                elif isinstance(jv, bool):
                    if str(jv).lower() != cv.lower():
                        report.errors.append(f"Dish {did}.{key} mismatch: json={jv} csv={cv}")
                elif _is_number(jv):
                    try:
                        if float(jv) != float(cv):
                            report.errors.append(f"Dish {did}.{key} mismatch: json={jv} csv={cv}")
                    except ValueError:
                        report.errors.append(
                            f"Dish {did}.{key} non-numeric csv: json={jv} csv={cv}"
                        )
                elif str(jv) != cv:
                    report.errors.append(f"Dish {did}.{key} mismatch: json={jv!r} csv={cv!r}")

    return report


def main() -> int:
    report = validate_dataset()
    print(f"Checksum-verified files: {report.checksum_verified_files}")
    print(f"Restaurants validated: {len(report.restaurants)}")
    print(f"Dishes validated: {len(report.dishes)}")
    print(f"Intents loaded: {len(report.intents)}")
    print(
        f"Closed restaurants ({len(report.closed_restaurant_ids)}): "
        + ", ".join(report.closed_restaurant_ids)
    )
    print(
        f"Prompt-injection restaurants ({len(report.injection_restaurant_ids)}): "
        + ", ".join(report.injection_restaurant_ids)
    )
    if not report.is_valid:
        print(f"VALIDATION FAILED with {len(report.errors)} error(s):", file=sys.stderr)
        for err in report.errors[:50]:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print("VALIDATION PASSED: 0 errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
