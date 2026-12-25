"""CDS pricing maths.

The model is the standard reduced-form one. Default arrives with a hazard
rate lambda, so survival to time t is exp(-lambda * t) for a flat curve.
Two legs are valued:

- Protection leg: pays (1 - recovery) of notional if default happens.
  Each period contributes (1 - R) * P(default in period), discounted from
  the middle of the period, since default can happen on any day in it.
- Premium leg: the buyer pays the running spread each period while the
  entity survives, plus half a period of accrued premium if default
  happens mid-period. The present value of 1.00 of running spread is the
  risky annuity, also called RPV01 when scaled to 1bp.

Par spread = protection leg / risky annuity. That is the running spread
that makes the contract worth zero at inception. Standard contracts trade
at a fixed coupon (usually 100bp or 500bp) plus an upfront payment of
(par - coupon) * risky annuity * notional, paid by the protection buyer
when par is above the coupon.

The credit triangle shortcut, par spread is about lambda * (1 - R), falls
out of this as a check. The tests hold the full price against it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from .model import Contract, HazardCurve, InputError, SpreadCurve

BPS = 1e-4


@dataclass(frozen=True)
class LegValues:
    """Leg present values per unit of notional, plus the risky annuity."""

    protection_pv: float
    risky_annuity: float  # PV of 1.00 running spread, in years


@dataclass(frozen=True)
class Price:
    contract: Contract
    par_spread_bps: float
    protection_pv: float  # currency, to the protection buyer
    premium_pv_at_coupon: float  # currency, paid by the protection buyer
    pv_to_buyer: float  # protection minus premium at the contract coupon
    upfront_to_buyer: float  # positive means the buyer pays upfront
    risky_annuity: float
    cs01: float  # buyer PV change for a 1bp wider par spread, currency
    survival_probability: float
    default_probability: float
    expected_loss: float  # undiscounted (1 - R) * P(default) * notional
    jump_to_default_buyer: float  # buyer gain if default happens now
    credit_triangle_bps: float  # lambda * (1 - R) shortcut, for comparison


def leg_values(
    curve: HazardCurve,
    recovery_rate: float,
    risk_free_rate: float,
    tenor_years: float,
    payments_per_year: int = 4,
) -> LegValues:
    periods = int(round(tenor_years * payments_per_year))
    if periods <= 0 or abs(periods - tenor_years * payments_per_year) > 1e-9:
        raise InputError("tenor does not split into whole payment periods")
    dt = 1.0 / payments_per_year
    protection = 0.0
    annuity = 0.0
    survival_prev = 1.0
    for i in range(1, periods + 1):
        t = i * dt
        survival = curve.survival(t)
        discount = math.exp(-risk_free_rate * t)
        discount_mid = math.exp(-risk_free_rate * (t - dt / 2.0))
        default_in_period = survival_prev - survival
        protection += (1.0 - recovery_rate) * default_in_period * discount_mid
        # Scheduled premium if still alive at the payment date, plus half
        # a period of accrual if default happens during the period.
        annuity += dt * survival * discount
        annuity += (dt / 2.0) * default_in_period * discount_mid
        survival_prev = survival
    return LegValues(protection_pv=protection, risky_annuity=annuity)


def par_spread_bps(
    curve: HazardCurve,
    recovery_rate: float,
    risk_free_rate: float,
    tenor_years: float,
    payments_per_year: int = 4,
) -> float:
    legs = leg_values(
        curve, recovery_rate, risk_free_rate, tenor_years, payments_per_year
    )
    if legs.risky_annuity <= 0:
        raise InputError("risky annuity is zero, cannot form a par spread")
    return legs.protection_pv / legs.risky_annuity / BPS


def price_contract(contract: Contract) -> Price:
    contract.validate()
    curve = HazardCurve.flat(contract.hazard_rate)
    legs = leg_values(
        curve,
        contract.recovery_rate,
        contract.risk_free_rate,
        contract.tenor_years,
        contract.payments_per_year,
    )
    par_bps = legs.protection_pv / legs.risky_annuity / BPS
    coupon = contract.coupon_bps * BPS
    protection_pv = legs.protection_pv * contract.notional
    premium_pv = coupon * legs.risky_annuity * contract.notional
    pv_to_buyer = protection_pv - premium_pv
    survival = curve.survival(contract.tenor_years)
    default_prob = 1.0 - survival
    return Price(
        contract=contract,
        par_spread_bps=par_bps,
        protection_pv=protection_pv,
        premium_pv_at_coupon=premium_pv,
        pv_to_buyer=pv_to_buyer,
        upfront_to_buyer=pv_to_buyer,
        risky_annuity=legs.risky_annuity,
        cs01=legs.risky_annuity * contract.notional * BPS,
        survival_probability=survival,
        default_probability=default_prob,
        expected_loss=(1.0 - contract.recovery_rate)
        * default_prob
        * contract.notional,
        jump_to_default_buyer=(1.0 - contract.recovery_rate)
        * contract.notional
        - pv_to_buyer,
        credit_triangle_bps=contract.hazard_rate
        * (1.0 - contract.recovery_rate)
        / BPS,
    )


def implied_hazard(
    spread_bps: float,
    recovery_rate: float,
    risk_free_rate: float,
    tenor_years: float,
    payments_per_year: int = 4,
) -> float:
    """Flat hazard rate that reprices a given par spread, by bisection."""
    if spread_bps < 0:
        raise InputError("spread cannot be negative")
    if spread_bps == 0:
        return 0.0
    low, high = 0.0, 5.0
    top = par_spread_bps(
        HazardCurve.flat(high),
        recovery_rate,
        risk_free_rate,
        tenor_years,
        payments_per_year,
    )
    if spread_bps > top:
        raise InputError(
            f"spread {spread_bps}bp is too wide to imply with this model "
            f"(max about {top:,.0f}bp at a 500% hazard rate)"
        )
    for _ in range(200):
        mid = (low + high) / 2.0
        value = par_spread_bps(
            HazardCurve.flat(mid),
            recovery_rate,
            risk_free_rate,
            tenor_years,
            payments_per_year,
        )
        if value < spread_bps:
            low = mid
        else:
            high = mid
        if high - low < 1e-12:
            break
    return (low + high) / 2.0


def bootstrap_hazard_curve(curve: SpreadCurve) -> HazardCurve:
    """Piecewise constant hazard curve that reprices every par spread.

    Tenors are solved shortest first. When solving tenor k, the hazard
    rates for earlier segments are already fixed, so only the hazard in
    the new segment is unknown and bisection finds it.
    """
    curve.validate()
    segments: list[tuple[float, float]] = []
    start = 0.0
    for tenor, spread in zip(curve.tenors_years, curve.spreads_bps):
        if spread == 0:
            segments.append((tenor, 0.0))
            start = tenor
            continue

        def par_for(hazard: float, tenor: float = tenor) -> float:
            trial = HazardCurve(segments + [(tenor, hazard)])
            return par_spread_bps(
                trial,
                curve.recovery_rate,
                curve.risk_free_rate,
                tenor,
                curve.payments_per_year,
            )

        low, high = 0.0, 5.0
        if par_for(high) < spread:
            raise InputError(
                f"cannot bootstrap the {tenor:g} year point at {spread}bp"
            )
        if par_for(low) > spread:
            raise InputError(
                f"the {tenor:g} year spread {spread}bp is below what the "
                "earlier curve points already imply; check the inputs"
            )
        for _ in range(200):
            mid = (low + high) / 2.0
            if par_for(mid) < spread:
                low = mid
            else:
                high = mid
            if high - low < 1e-12:
                break
        segments.append((tenor, (low + high) / 2.0))
        start = tenor
    _ = start
    return HazardCurve(segments)


def tenor_curve(contract: Contract, tenors: tuple[float, ...]) -> list[dict]:
    """Par spread at other tenors, holding the flat hazard rate fixed."""
    rows = []
    for tenor in tenors:
        variant = replace(contract, tenor_years=tenor)
        price = price_contract(variant)
        rows.append(
            {
                "tenor_years": tenor,
                "par_spread_bps": price.par_spread_bps,
                "risky_annuity": price.risky_annuity,
                "default_probability": price.default_probability,
                "cs01": price.cs01,
            }
        )
    return rows


def sensitivities(contract: Contract) -> list[dict]:
    """Par spread and buyer PV under simple one-factor bumps."""
    base = price_contract(contract)
    variants: list[tuple[str, Contract]] = [
        (
            "Hazard rate halved",
            replace(contract, hazard_rate=contract.hazard_rate / 2.0),
        ),
        (
            "Hazard rate doubled",
            replace(contract, hazard_rate=contract.hazard_rate * 2.0),
        ),
        (
            "Recovery 10 points lower",
            replace(
                contract,
                recovery_rate=max(0.0, contract.recovery_rate - 0.10),
            ),
        ),
        (
            "Recovery 10 points higher",
            replace(
                contract,
                recovery_rate=min(0.95, contract.recovery_rate + 0.10),
            ),
        ),
        (
            "Risk-free rate 100bp higher",
            replace(contract, risk_free_rate=contract.risk_free_rate + 0.01),
        ),
        (
            "Risk-free rate 100bp lower",
            replace(contract, risk_free_rate=contract.risk_free_rate - 0.01),
        ),
    ]
    rows = [
        {
            "scenario": "Base",
            "par_spread_bps": base.par_spread_bps,
            "pv_to_buyer": base.pv_to_buyer,
            "pv_change": 0.0,
        }
    ]
    for label, variant in variants:
        price = price_contract(variant)
        rows.append(
            {
                "scenario": label,
                "par_spread_bps": price.par_spread_bps,
                "pv_to_buyer": price.pv_to_buyer,
                "pv_change": price.pv_to_buyer - base.pv_to_buyer,
            }
        )
    return rows


def spread_shock_pnl(contract: Contract, shock_bps: float) -> float:
    """Buyer P&L if the par spread moves by shock_bps, via implied hazard.

    The new hazard rate is the one that reprices the shocked spread, then
    the existing contract (fixed coupon) is revalued at that hazard rate.
    This is more honest than CS01 times the shock for large moves, because
    the risky annuity shrinks as default gets likelier.
    """
    base = price_contract(contract)
    new_spread = base.par_spread_bps + shock_bps
    if new_spread < 0:
        raise InputError("shock would take the spread below zero")
    new_hazard = implied_hazard(
        new_spread,
        contract.recovery_rate,
        contract.risk_free_rate,
        contract.tenor_years,
        contract.payments_per_year,
    )
    shocked = price_contract(replace(contract, hazard_rate=new_hazard))
    return shocked.pv_to_buyer - base.pv_to_buyer
