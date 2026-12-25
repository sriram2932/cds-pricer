import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from cds_pricer.cli import main
from cds_pricer.model import InputError, load_contracts, load_curve
from cds_pricer.pricing import price_contract
from cds_pricer.report import summary_rows, summary_text

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestLoading(unittest.TestCase):
    def test_sample_json_loads(self):
        contracts = load_contracts(DATA / "sample_entities.json")
        self.assertEqual(len(contracts), 8)

    def test_json_and_csv_agree(self):
        self.assertEqual(
            load_contracts(DATA / "sample_entities.json"),
            load_contracts(DATA / "sample_entities.csv"),
        )

    def test_sample_curve_loads(self):
        curve = load_curve(DATA / "sample_curve.json")
        self.assertEqual(len(curve.tenors_years), 6)
        self.assertEqual(curve.spreads_bps[-1], 122.0)

    def test_missing_file_rejected(self):
        with self.assertRaises(InputError):
            load_contracts(DATA / "does_not_exist.json")

    def test_wrong_suffix_rejected(self):
        with self.assertRaises(InputError):
            load_contracts(ROOT / "README.md")

    def test_every_sample_contract_prices(self):
        for contract in load_contracts(DATA / "sample_entities.json"):
            price = price_contract(contract)
            self.assertGreater(price.par_spread_bps, 0)
            self.assertGreater(price.cs01, 0)


class TestReports(unittest.TestCase):
    def setUp(self):
        self.prices = [
            price_contract(c)
            for c in load_contracts(DATA / "sample_entities.json")
        ]

    def test_summary_sorted_tightest_first(self):
        rows = summary_rows(sorted(self.prices, key=lambda p: p.par_spread_bps))
        spreads = [r["par_spread_bps"] for r in rows]
        self.assertEqual(spreads, sorted(spreads))
        self.assertEqual(rows[0]["entity"], "Meridian Port Services")
        self.assertEqual(rows[-1]["entity"], "Northpoint Property Trust")

    def test_summary_json_parses(self):
        data = json.loads(summary_text(self.prices, "json"))
        self.assertEqual(len(data), 8)
        self.assertIn("upfront_pct_of_notional", data[0])

    def test_summary_csv_has_header_and_rows(self):
        lines = summary_text(self.prices, "csv").splitlines()
        self.assertEqual(len(lines), 9)
        self.assertTrue(lines[0].startswith("entity,"))

    def test_summary_markdown(self):
        text = summary_text(self.prices, "markdown")
        self.assertTrue(text.startswith("# CDS summary"))
        self.assertIn("Sample data only", text)

    def test_no_long_dashes_in_reports(self):
        for fmt in ("text", "markdown", "csv", "json"):
            text = summary_text(self.prices, fmt)
            for dash in ("\u2014", "\u2013", "\u2015", "\u2212"):
                self.assertNotIn(dash, text)


class TestCli(unittest.TestCase):
    def test_summary_command(self):
        code, out, _ = run_cli(["summary"])
        self.assertEqual(code, 0)
        self.assertIn("Meridian Port Services", out)

    def test_price_partial_name(self):
        code, out, _ = run_cli(["price", "kranji"])
        self.assertEqual(code, 0)
        self.assertIn("Par spread", out)
        self.assertIn("130.49bp", out)

    def test_price_unknown_entity_is_input_error(self):
        code, _, err = run_cli(["price", "No Such Company"])
        self.assertEqual(code, 2)
        self.assertIn("no entity matching", err)

    def test_bootstrap_command(self):
        code, out, _ = run_cli(["bootstrap"])
        self.assertEqual(code, 0)
        self.assertIn("122.00bp", out)

    def test_implied_command(self):
        code, out, _ = run_cli(
            ["implied", "--spread-bps", "130", "--recovery", "0.35"]
        )
        self.assertEqual(code, 0)
        self.assertIn("1.993%", out)

    def test_shock_command(self):
        code, out, _ = run_cli(["shock", "Jurong", "--shock-bps", "200"])
        self.assertEqual(code, 0)
        self.assertIn("SGD 766,448.93", out)

    def test_sensitivity_and_curve_commands(self):
        for argv in (["sensitivity", "Jurong"], ["curve", "Harbourline"]):
            code, out, _ = run_cli(argv)
            self.assertEqual(code, 0, argv)
            self.assertIn("Sample data only", out)

    def test_validate_command(self):
        code, out, _ = run_cli(["validate"])
        self.assertEqual(code, 0)
        self.assertIn("OK: 8 contracts", out)

    def test_json_format(self):
        code, out, _ = run_cli(["summary", "--format", "json"])
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 8)


if __name__ == "__main__":
    unittest.main()
