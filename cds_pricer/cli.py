"""Command line interface.

Exit codes: 0 success, 1 a check failed (validate mismatch), 2 bad input.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .model import InputError, load_contracts, load_curve
from .pricing import (
    bootstrap_hazard_curve,
    implied_hazard,
    price_contract,
    sensitivities,
    spread_shock_pnl,
    tenor_curve,
)
from .report import bootstrap_text, generic_rows_text, money, price_text, summary_text

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_CONTRACTS = DATA_DIR / "sample_entities.json"
DEFAULT_CURVE = DATA_DIR / "sample_curve.json"


def _find(prices, name: str):
    lowered = name.lower()
    matches = [p for p in prices if lowered in p.contract.entity.lower()]
    if not matches:
        raise InputError(f"no entity matching {name!r}")
    if len(matches) > 1:
        names = ", ".join(p.contract.entity for p in matches)
        raise InputError(f"{name!r} matches more than one entity: {names}")
    return matches[0]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cds-pricer",
        description=(
            "Price single-name credit default swaps from a hazard rate "
            "and a recovery rate. Sample data only."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p, with_entity=False):
        p.add_argument(
            "--file",
            default=str(DEFAULT_CONTRACTS),
            help="contracts file, JSON or CSV (default: sample data)",
        )
        p.add_argument(
            "--format",
            choices=("text", "markdown", "csv", "json"),
            default="text",
        )
        if with_entity:
            p.add_argument("entity", help="entity name, partial match is fine")

    common(sub.add_parser("summary", help="price every contract, tightest first"))
    common(sub.add_parser("price", help="full price detail for one entity"), True)
    common(
        sub.add_parser("sensitivity", help="one-factor bumps for one entity"),
        True,
    )
    common(
        sub.add_parser("curve", help="par spread by tenor at a flat hazard"),
        True,
    )

    implied = sub.add_parser(
        "implied", help="hazard rate implied by a market par spread"
    )
    implied.add_argument("--spread-bps", type=float, required=True)
    implied.add_argument("--recovery", type=float, default=0.40)
    implied.add_argument("--risk-free-rate", type=float, default=0.03)
    implied.add_argument("--tenor", type=float, default=5.0)
    implied.add_argument("--payments-per-year", type=int, default=4)

    shock = sub.add_parser(
        "shock", help="buyer P&L if the par spread moves by a set amount"
    )
    common(shock, True)
    shock.add_argument("--shock-bps", type=float, required=True)

    boot = sub.add_parser(
        "bootstrap", help="piecewise hazard curve from par spreads"
    )
    boot.add_argument("--file", default=str(DEFAULT_CURVE))
    boot.add_argument(
        "--format", choices=("text", "markdown", "csv", "json"), default="text"
    )

    validate = sub.add_parser(
        "validate", help="check the JSON and CSV sample files agree"
    )
    validate.add_argument("--json-file", default=str(DEFAULT_CONTRACTS))
    validate.add_argument(
        "--csv-file", default=str(DATA_DIR / "sample_entities.csv")
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "implied":
            hazard = implied_hazard(
                args.spread_bps,
                args.recovery,
                args.risk_free_rate,
                args.tenor,
                args.payments_per_year,
            )
            triangle = args.spread_bps * 1e-4 / (1.0 - args.recovery)
            print(
                f"A {args.spread_bps:g}bp par spread at "
                f"{100.0 * args.recovery:.0f}% recovery over "
                f"{args.tenor:g} years implies a hazard rate of "
                f"{100.0 * hazard:.3f}% a year."
            )
            print(
                f"The credit triangle shortcut gives {100.0 * triangle:.3f}% "
                "a year. Close, because discounting and accrual are small "
                "corrections at this spread."
            )
            return 0

        if args.command == "bootstrap":
            curve = load_curve(args.file)
            hazard = bootstrap_hazard_curve(curve)
            print(bootstrap_text(curve, hazard, args.format))
            return 0

        if args.command == "validate":
            from_json = load_contracts(args.json_file)
            from_csv = load_contracts(args.csv_file)
            if from_json != from_csv:
                print("JSON and CSV contract files disagree.", file=sys.stderr)
                return 1
            for contract in from_json:
                price_contract(contract)
            print(
                f"OK: {len(from_json)} contracts, JSON and CSV agree, "
                "all price cleanly."
            )
            return 0

        contracts = load_contracts(args.file)
        prices = [price_contract(c) for c in contracts]

        if args.command == "summary":
            print(summary_text(prices, args.format))
        elif args.command == "price":
            fmt = "text" if args.format == "csv" else args.format
            print(price_text(_find(prices, args.entity), fmt))
        elif args.command == "sensitivity":
            price = _find(prices, args.entity)
            rows = [
                {
                    "scenario": r["scenario"],
                    "par_spread_bps": round(r["par_spread_bps"], 2),
                    "pv_to_buyer": round(r["pv_to_buyer"], 2),
                    "pv_change": round(r["pv_change"], 2),
                }
                for r in sensitivities(price.contract)
            ]
            print(
                generic_rows_text(
                    f"Sensitivities for {price.contract.entity} "
                    f"({price.contract.currency})",
                    rows,
                    args.format,
                )
            )
        elif args.command == "curve":
            price = _find(prices, args.entity)
            rows = [
                {
                    "tenor_years": r["tenor_years"],
                    "par_spread_bps": round(r["par_spread_bps"], 2),
                    "risky_annuity": round(r["risky_annuity"], 4),
                    "default_probability_pct": round(
                        100.0 * r["default_probability"], 2
                    ),
                    "cs01": round(r["cs01"], 2),
                }
                for r in tenor_curve(
                    price.contract, (1.0, 3.0, 5.0, 7.0, 10.0)
                )
            ]
            print(
                generic_rows_text(
                    f"Par spread by tenor for {price.contract.entity}, "
                    "flat hazard rate held fixed",
                    rows,
                    args.format,
                )
            )
        elif args.command == "shock":
            price = _find(prices, args.entity)
            pnl = spread_shock_pnl(price.contract, args.shock_bps)
            approx = price.cs01 * args.shock_bps
            print(
                f"{price.contract.entity}: par spread "
                f"{price.par_spread_bps:,.1f}bp moving "
                f"{args.shock_bps:+g}bp gives the protection buyer "
                f"{money(pnl, price.contract.currency)}."
            )
            print(
                f"CS01 times the shock would say "
                f"{money(approx, price.contract.currency)}. The gap is "
                "the risky annuity shrinking as default gets likelier, "
                "which the linear shortcut misses."
            )
        return 0
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
