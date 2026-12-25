"""Data model and input loading for the CDS pricer.

A contract here is a single-name credit default swap described by a flat
hazard rate (or, for the bootstrap, a curve of par spreads), a recovery
rate, a flat risk-free rate and a standard running coupon. Everything is
sample data. There are no live prices anywhere in this project.
"""

from __future__ import annotations

import csv
import json
import math
from dataclasses import dataclass
from pathlib import Path


class InputError(ValueError):
    """Raised when an input file or a contract fails validation."""


@dataclass(frozen=True)
class Contract:
    entity: str
    sector: str
    notional: float
    tenor_years: float
    coupon_bps: float
    recovery_rate: float
    hazard_rate: float
    risk_free_rate: float
    payments_per_year: int = 4
    currency: str = "SGD"

    def validate(self) -> None:
        if not self.entity.strip():
            raise InputError("entity name is empty")
        if self.notional <= 0:
            raise InputError(f"{self.entity}: notional must be positive")
        if self.tenor_years <= 0:
            raise InputError(f"{self.entity}: tenor must be positive")
        if self.coupon_bps < 0:
            raise InputError(f"{self.entity}: coupon cannot be negative")
        if not 0.0 <= self.recovery_rate < 1.0:
            raise InputError(
                f"{self.entity}: recovery rate must be in [0, 1), "
                f"got {self.recovery_rate}"
            )
        if self.hazard_rate < 0:
            raise InputError(f"{self.entity}: hazard rate cannot be negative")
        if self.risk_free_rate <= -1.0:
            raise InputError(f"{self.entity}: risk-free rate looks wrong")
        if self.payments_per_year not in (1, 2, 4, 12):
            raise InputError(
                f"{self.entity}: payments per year must be 1, 2, 4 or 12"
            )
        periods = self.tenor_years * self.payments_per_year
        if abs(periods - round(periods)) > 1e-9:
            raise InputError(
                f"{self.entity}: tenor {self.tenor_years} years does not "
                f"split into whole periods at {self.payments_per_year} "
                "payments a year"
            )

    @property
    def periods(self) -> int:
        return int(round(self.tenor_years * self.payments_per_year))


@dataclass(frozen=True)
class SpreadCurve:
    """Par spreads at several tenors for one reference entity."""

    entity: str
    recovery_rate: float
    risk_free_rate: float
    tenors_years: tuple[float, ...]
    spreads_bps: tuple[float, ...]
    payments_per_year: int = 4

    def validate(self) -> None:
        if len(self.tenors_years) != len(self.spreads_bps):
            raise InputError("curve tenors and spreads differ in length")
        if not self.tenors_years:
            raise InputError("curve is empty")
        if any(t <= 0 for t in self.tenors_years):
            raise InputError("curve tenors must be positive")
        if list(self.tenors_years) != sorted(self.tenors_years):
            raise InputError("curve tenors must be increasing")
        if len(set(self.tenors_years)) != len(self.tenors_years):
            raise InputError("curve tenors must be distinct")
        if any(s < 0 for s in self.spreads_bps):
            raise InputError("curve spreads cannot be negative")
        if not 0.0 <= self.recovery_rate < 1.0:
            raise InputError("curve recovery rate must be in [0, 1)")


class HazardCurve:
    """Piecewise constant hazard rate.

    segments is a list of (end_time_years, hazard_rate). The last segment
    runs to infinity, so survival can be asked for at any time.
    """

    def __init__(self, segments: list[tuple[float, float]]):
        if not segments:
            raise InputError("hazard curve needs at least one segment")
        cleaned: list[tuple[float, float]] = []
        previous_end = 0.0
        for end, hazard in segments:
            if hazard < 0:
                raise InputError("hazard rate cannot be negative")
            if end <= previous_end:
                raise InputError("hazard segments must end in increasing order")
            cleaned.append((float(end), float(hazard)))
            previous_end = float(end)
        if cleaned[-1][0] != math.inf:
            cleaned.append((math.inf, cleaned[-1][1]))
        self.segments = tuple(cleaned)

    @classmethod
    def flat(cls, hazard_rate: float) -> "HazardCurve":
        return cls([(math.inf, hazard_rate)])

    def survival(self, t: float) -> float:
        """Probability of no default up to time t (years)."""
        if t <= 0:
            return 1.0
        cumulative_hazard = 0.0
        start = 0.0
        for end, hazard in self.segments:
            if t <= end:
                cumulative_hazard += hazard * (t - start)
                break
            cumulative_hazard += hazard * (end - start)
            start = end
        return math.exp(-cumulative_hazard)

    def default_probability(self, t: float) -> float:
        return 1.0 - self.survival(t)

    def hazard_at(self, t: float) -> float:
        for end, hazard in self.segments:
            if t <= end:
                return hazard
        return self.segments[-1][1]


def _contract_from_row(row: dict, source: str) -> Contract:
    try:
        contract = Contract(
            entity=str(row["entity"]).strip(),
            sector=str(row.get("sector", "")).strip(),
            notional=float(row["notional"]),
            tenor_years=float(row["tenor_years"]),
            coupon_bps=float(row["coupon_bps"]),
            recovery_rate=float(row["recovery_rate"]),
            hazard_rate=float(row["hazard_rate"]),
            risk_free_rate=float(row["risk_free_rate"]),
            payments_per_year=int(row.get("payments_per_year", 4)),
            currency=str(row.get("currency", "SGD")).strip() or "SGD",
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise InputError(f"{source}: bad contract row {row!r} ({exc})") from exc
    contract.validate()
    return contract


def load_contracts(path: str | Path) -> list[Contract]:
    path = Path(path)
    if not path.exists():
        raise InputError(f"file not found: {path}")
    if path.suffix.lower() == ".json":
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise InputError(f"{path}: not valid JSON ({exc})") from exc
        rows = raw["contracts"] if isinstance(raw, dict) else raw
        if not isinstance(rows, list) or not rows:
            raise InputError(f"{path}: expected a non-empty list of contracts")
        contracts = [_contract_from_row(r, str(path)) for r in rows]
    elif path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        if not rows:
            raise InputError(f"{path}: no contract rows found")
        contracts = [_contract_from_row(r, str(path)) for r in rows]
    else:
        raise InputError(f"{path}: use a .json or .csv file")
    names = [c.entity for c in contracts]
    if len(set(names)) != len(names):
        raise InputError(f"{path}: duplicate entity names")
    return contracts


def load_curve(path: str | Path) -> SpreadCurve:
    path = Path(path)
    if not path.exists():
        raise InputError(f"file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: not valid JSON ({exc})") from exc
    try:
        points = raw["points"]
        curve = SpreadCurve(
            entity=str(raw["entity"]).strip(),
            recovery_rate=float(raw["recovery_rate"]),
            risk_free_rate=float(raw["risk_free_rate"]),
            tenors_years=tuple(float(p["tenor_years"]) for p in points),
            spreads_bps=tuple(float(p["spread_bps"]) for p in points),
            payments_per_year=int(raw.get("payments_per_year", 4)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise InputError(f"{path}: bad curve file ({exc})") from exc
    curve.validate()
    return curve
