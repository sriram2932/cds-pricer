import unittest

from cds_pricer.model import InputError, SpreadCurve
from cds_pricer.pricing import bootstrap_hazard_curve, par_spread_bps

SAMPLE = SpreadCurve(
    entity="Sample",
    recovery_rate=0.40,
    risk_free_rate=0.03,
    tenors_years=(1.0, 2.0, 3.0, 5.0, 7.0, 10.0),
    spreads_bps=(45.0, 58.0, 72.0, 95.0, 108.0, 122.0),
)


class TestBootstrap(unittest.TestCase):
    def test_reprices_every_input_spread(self):
        hazard = bootstrap_hazard_curve(SAMPLE)
        for tenor, spread in zip(SAMPLE.tenors_years, SAMPLE.spreads_bps):
            repriced = par_spread_bps(
                hazard, SAMPLE.recovery_rate, SAMPLE.risk_free_rate, tenor, 4
            )
            self.assertAlmostEqual(repriced, spread, places=6)

    def test_upward_spread_curve_means_rising_hazard(self):
        hazard = bootstrap_hazard_curve(SAMPLE)
        rates = [hazard.hazard_at(t) for t in SAMPLE.tenors_years]
        self.assertEqual(rates, sorted(rates))
        self.assertLess(rates[0], 0.01)
        self.assertGreater(rates[-1], 0.02)

    def test_survival_falls_with_tenor(self):
        hazard = bootstrap_hazard_curve(SAMPLE)
        survivals = [hazard.survival(t) for t in SAMPLE.tenors_years]
        self.assertEqual(survivals, sorted(survivals, reverse=True))
        self.assertGreater(survivals[-1], 0.75)
        self.assertLess(survivals[-1], 0.85)

    def test_flat_spread_curve_bootstraps_flat(self):
        flat = SpreadCurve(
            entity="Flat",
            recovery_rate=0.40,
            risk_free_rate=0.03,
            tenors_years=(1.0, 3.0, 5.0, 10.0),
            spreads_bps=(120.0, 120.0, 120.0, 120.0),
        )
        hazard = bootstrap_hazard_curve(flat)
        rates = [hazard.hazard_at(t) for t in flat.tenors_years]
        self.assertLess(max(rates) - min(rates), 0.0005)
        # Credit triangle: 120bp / 0.6 = 2.00% hazard.
        self.assertAlmostEqual(rates[0], 0.02, delta=0.0005)

    def test_inverted_curve_still_bootstraps(self):
        inverted = SpreadCurve(
            entity="Inverted",
            recovery_rate=0.40,
            risk_free_rate=0.03,
            tenors_years=(1.0, 3.0, 5.0),
            spreads_bps=(300.0, 220.0, 180.0),
        )
        hazard = bootstrap_hazard_curve(inverted)
        rates = [hazard.hazard_at(t) for t in inverted.tenors_years]
        self.assertGreater(rates[0], rates[-1])
        for tenor, spread in zip(inverted.tenors_years, inverted.spreads_bps):
            repriced = par_spread_bps(hazard, 0.40, 0.03, tenor, 4)
            self.assertAlmostEqual(repriced, spread, places=6)

    def test_impossible_curve_rejected(self):
        # A 1 year spread of 5000bp already forces so much early default
        # that a 10bp 5 year spread cannot be reached with any hazard.
        bad = SpreadCurve(
            entity="Bad",
            recovery_rate=0.40,
            risk_free_rate=0.03,
            tenors_years=(1.0, 5.0),
            spreads_bps=(5000.0, 10.0),
        )
        with self.assertRaises(InputError):
            bootstrap_hazard_curve(bad)

    def test_curve_validation(self):
        with self.assertRaises(InputError):
            SpreadCurve("X", 0.4, 0.03, (5.0, 1.0), (100.0, 50.0)).validate()
        with self.assertRaises(InputError):
            SpreadCurve("X", 0.4, 0.03, (1.0,), (100.0, 50.0)).validate()
        with self.assertRaises(InputError):
            SpreadCurve("X", 1.0, 0.03, (1.0,), (100.0,)).validate()


if __name__ == "__main__":
    unittest.main()
