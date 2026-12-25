"""Plain text, Markdown, CSV and JSON reports."""

from __future__ import annotations

import csv
import io
import json

from .model import HazardCurve, SpreadCurve
from .pricing import Price, par_spread_bps

FOOTER = (
    "Sample data only. Made up entities, made up hazard rates, no live "
    "prices. A learning model with simplified assumptions, not financial "
    "advice and not a trading tool."
)


def money(value: float, currency: str = "SGD") -> str:
    sign = "-" if value < 0 else ""
    return f"{sign}{currency} {abs(value):,.2f}"


def summary_rows(prices: list[Price]) -> list[dict]:
    rows = []
    for p in prices:
        c = p.contract
        rows.append(
            {
                "entity": c.entity,
                "sector": c.sector,
                "tenor_years": c.tenor_years,
                "coupon_bps": c.coupon_bps,
                "recovery_rate": c.recovery_rate,
                "hazard_rate": c.hazard_rate,
                "par_spread_bps": round(p.par_spread_bps, 2),
                "credit_triangle_bps": round(p.credit_triangle_bps, 2),
                "upfront_to_buyer": round(p.upfront_to_buyer, 2),
                "upfront_pct_of_notional": round(
                    100.0 * p.upfront_to_buyer / c.notional, 4
                ),
                "cs01": round(p.cs01, 2),
                "default_probability_pct": round(
                    100.0 * p.default_probability, 2
                ),
                "jump_to_default_buyer": round(p.jump_to_default_buyer, 2),
                "currency": c.currency,
                "notional": c.notional,
            }
        )
    return rows


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    lines = [
        "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)),
        "  ".join("-" * widths[i] for i in range(len(headers))),
    ]
    for row in rows:
        lines.append(
            "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row))
        )
    return "\n".join(lines)


def summary_text(prices: list[Price], fmt: str = "text") -> str:
    ordered = sorted(prices, key=lambda p: p.par_spread_bps)
    if fmt == "json":
        return json.dumps(summary_rows(ordered), indent=2)
    if fmt == "csv":
        rows = summary_rows(ordered)
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue().rstrip("\n")
    headers = [
        "Entity",
        "Tenor",
        "Coupon",
        "Par spread",
        "Upfront (buyer pays +)",
        "CS01",
        "P(default)",
    ]
    rows = []
    for p in ordered:
        c = p.contract
        rows.append(
            [
                c.entity,
                f"{c.tenor_years:g}y",
                f"{c.coupon_bps:g}bp",
                f"{p.par_spread_bps:,.1f}bp",
                money(p.upfront_to_buyer, c.currency),
                money(p.cs01, c.currency),
                f"{100.0 * p.default_probability:.2f}%",
            ]
        )
    title = "CDS summary, tightest par spread first"
    if fmt == "markdown":
        lines = [f"# {title}", ""]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("|" + "---|" * len(headers))
        for row in rows:
            lines.append("| " + " | ".join(row) + " |")
        lines += ["", FOOTER]
        return "\n".join(lines)
    return f"{title}\n\n{_table(headers, rows)}\n\n{FOOTER}"


def price_text(price: Price, fmt: str = "text") -> str:
    c = price.contract
    if fmt == "json":
        data = summary_rows([price])[0]
        data.update(
            {
                "protection_pv": round(price.protection_pv, 2),
                "premium_pv_at_coupon": round(price.premium_pv_at_coupon, 2),
                "pv_to_buyer": round(price.pv_to_buyer, 2),
                "risky_annuity_years": round(price.risky_annuity, 6),
                "survival_probability_pct": round(
                    100.0 * price.survival_probability, 2
                ),
                "expected_loss_undiscounted": round(price.expected_loss, 2),
                "risk_free_rate": c.risk_free_rate,
            }
        )
        return json.dumps(data, indent=2)
    upfront_word = (
        "the protection buyer pays"
        if price.upfront_to_buyer >= 0
        else "the protection buyer receives"
    )
    lines = [
        f"{c.entity} ({c.sector})",
        f"Notional {money(c.notional, c.currency)}, tenor "
        f"{c.tenor_years:g} years, coupon {c.coupon_bps:g}bp, "
        f"{c.payments_per_year} payments a year.",
        f"Hazard rate {100.0 * c.hazard_rate:.2f}% a year, recovery "
        f"{100.0 * c.recovery_rate:.0f}%, risk-free rate "
        f"{100.0 * c.risk_free_rate:.2f}%.",
        "",
        f"Survival to maturity: {100.0 * price.survival_probability:.2f}%. "
        f"Default before maturity: "
        f"{100.0 * price.default_probability:.2f}%.",
        f"Protection leg PV: {money(price.protection_pv, c.currency)}.",
        f"Risky annuity: {price.risky_annuity:.4f} years. Premium leg PV "
        f"at the {c.coupon_bps:g}bp coupon: "
        f"{money(price.premium_pv_at_coupon, c.currency)}.",
        f"Par spread: {price.par_spread_bps:,.2f}bp. The credit triangle "
        f"shortcut, hazard times loss given default, gives "
        f"{price.credit_triangle_bps:,.2f}bp.",
        f"Upfront: {upfront_word} "
        f"{money(abs(price.upfront_to_buyer), c.currency)} "
        f"({100.0 * price.upfront_to_buyer / c.notional:+.3f}% of "
        "notional). That is the contract value to the buyer at the "
        "standard coupon.",
        f"CS01: {money(price.cs01, c.currency)} per 1bp of spread "
        "widening, to the buyer.",
        f"Jump to default: if it defaulted today the buyer gains "
        f"{money(price.jump_to_default_buyer, c.currency)} against the "
        "current value. The seller loses the same.",
        f"Expected loss, undiscounted: "
        f"{money(price.expected_loss, c.currency)}.",
        "",
        FOOTER,
    ]
    if fmt == "markdown":
        lines[0] = f"# {lines[0]}"
    return "\n".join(lines)


def bootstrap_text(
    curve: SpreadCurve, hazard: HazardCurve, fmt: str = "text"
) -> str:
    rows = []
    start = 0.0
    for tenor, spread in zip(curve.tenors_years, curve.spreads_bps):
        segment_hazard = hazard.hazard_at(tenor)
        repriced = par_spread_bps(
            hazard,
            curve.recovery_rate,
            curve.risk_free_rate,
            tenor,
            curve.payments_per_year,
        )
        rows.append(
            {
                "segment": f"{start:g} to {tenor:g} years",
                "tenor_years": tenor,
                "input_spread_bps": spread,
                "repriced_spread_bps": round(repriced, 4),
                "hazard_rate_pct": round(100.0 * segment_hazard, 4),
                "survival_pct": round(100.0 * hazard.survival(tenor), 2),
                "default_probability_pct": round(
                    100.0 * hazard.default_probability(tenor), 2
                ),
            }
        )
        start = tenor
    if fmt == "json":
        return json.dumps(
            {"entity": curve.entity, "segments": rows}, indent=2
        )
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue().rstrip("\n")
    headers = [
        "Segment",
        "Input spread",
        "Repriced",
        "Hazard rate",
        "Survival",
        "P(default)",
    ]
    table_rows = [
        [
            r["segment"],
            f"{r['input_spread_bps']:g}bp",
            f"{r['repriced_spread_bps']:.2f}bp",
            f"{r['hazard_rate_pct']:.3f}%",
            f"{r['survival_pct']:.2f}%",
            f"{r['default_probability_pct']:.2f}%",
        ]
        for r in rows
    ]
    title = (
        f"Bootstrapped hazard curve for {curve.entity} "
        f"(recovery {100.0 * curve.recovery_rate:.0f}%, risk-free "
        f"{100.0 * curve.risk_free_rate:.2f}%)"
    )
    note = (
        "Each segment hazard rate is solved so the par spread at that "
        "tenor reprices the input. Repricing matches to the cent of a "
        "basis point, which is the check that the bootstrap worked."
    )
    if fmt == "markdown":
        lines = [f"# {title}", ""]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("|" + "---|" * len(headers))
        for row in table_rows:
            lines.append("| " + " | ".join(row) + " |")
        lines += ["", note, "", FOOTER]
        return "\n".join(lines)
    return f"{title}\n\n{_table(headers, table_rows)}\n\n{note}\n\n{FOOTER}"


def generic_rows_text(
    title: str, rows: list[dict], fmt: str, currency: str = "SGD"
) -> str:
    if fmt == "json":
        return json.dumps(rows, indent=2)
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
        return buffer.getvalue().rstrip("\n")
    headers = list(rows[0].keys())
    table_rows = []
    for row in rows:
        cells = []
        for key in headers:
            value = row[key]
            if isinstance(value, float):
                cells.append(f"{value:,.2f}")
            else:
                cells.append(str(value))
        table_rows.append(cells)
    if fmt == "markdown":
        lines = [f"# {title}", ""]
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("|" + "---|" * len(headers))
        for row in table_rows:
            lines.append("| " + " | ".join(row) + " |")
        lines += ["", FOOTER]
        return "\n".join(lines)
    return f"{title}\n\n{_table(headers, table_rows)}\n\n{FOOTER}"
