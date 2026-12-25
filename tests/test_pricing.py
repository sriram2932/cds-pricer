import math
import unittest
from dataclasses import replace

from cds_pricer.model import Contract, HazardCurve, InputError
from cds_pricer.pricing import (
    implied_hazard,
    leg_values,
    par_spread_bps,
    price_contract,
    sensitivities,
    spread_shock_pnl,
    tenor_curve,
)


def make(**overrides):
    base = dict(
        entity="Test Entity",
        sector="Testing",
        notional=10_000_000.0,
        tenor_years=5.0,
        coupon_bps=100.0,
        recovery_rate=0.40,
        hazard_rate=0.02,
        risk_free_rate=0.03,
    )
    base.update(overrides)
    return Contract(**base)


class TestSurvival(unittest.TestCase):
    def test_flat_survival_is_exponential(self):
        curve = HazardCurve.flat(0.02)
        self.assertAlmostEqual(curve.survival(5.0), math.exp(-0.10), places=12)

    def test_survival_at_zero_is_one(self):
        self.assertEqual(HazardCurve.flat(0.5).survival(0.0), 1.0)

    def test_zero_hazard_never_defaults(self):
        curve = HazardCurve.flat(0.0)
        self.assertEqual(curve.default_probability(30.0), 0.0)

    def test_piecewise_survival(self):
        curve = HazardCurve([(1.0, 0.01), (3.0, 0.03)])
        expected = math.exp(-(0.01 * 1.0 + 0.03 * 2.0))
        self.assertAlmostEqual(curve.survival(3.0), expected, places=12)

    def test_last_segment_extends(self):
        curve = HazardCurve([(1.0, 0.01), (3.0, 0.03)])
        self.assertEqual(curve.hazard_at(20.0), 0.03)
        self.assertLess(curve.survival(20.0), curve.survival(3.0))

    def test_negative_hazard_rejected(self):
        with self.assertRaises(InputError):
            HazardCurve.flat(-0.01)

    def test_out_of_order_segments_rejected(self):
        with self.assertRaises(InputError):
            HazardCurve([(3.0, 0.01), (1.0, 0.02)])


class TestParSpread(unittest.TestCase):
    def test_credit_triangle_is_close(self):
        price = price_contract(make())
        # lambda * (1 - R) = 0.02 * 0.6 = 120bp. The full price should
        # land within a couple of basis points of the shortcut.
        self.assertAlmostEqual(price.credit_triangle_bps, 120.0, places=9)
        self.assertLess(abs(price.par_spread_bps - 120.0), 2.0)

    def test_zero_hazard_zero_spread(self):
        price = price_contract(make(hazard_rate=0.0))
        self.assertEqual(price.par_spread_bps, 0.0)
        self.assertEqual(price.protection_pv, 0.0)
        self.assertEqual(price.default_probability, 0.0)

    def test_spread_rises_with_hazard(self):
        low = price_contract(make(hazard_rate=0.01)).par_spread_bps
        high = price_contract(make(hazard_rate=0.04)).par_spread_bps
        self.assertLess(low, high)

    def test_spread_falls_with_recovery(self):
        low_rec = price_contract(make(recovery_rate=0.10)).par_spread_bps
        high_rec = price_contract(make(recovery_rate=0.70)).par_spread_bps
        self.assertGreater(low_rec, high_rec)

    def test_full_recovery_would_be_worthless(self):
        # Recovery is capped below 1 by validation, but 99% recovery
        # should leave only a sliver of spread.
        price = price_contract(make(recovery_rate=0.99))
        self.assertLess(price.par_spread_bps, 3.0)

    def test_flat_hazard_gives_flat_spread_curve(self):
        rows = tenor_curve(make(), (1.0, 3.0, 5.0, 7.0, 10.0))
        spreads = [r["par_spread_bps"] for r in rows]
        self.assertLess(max(spreads) - min(spreads), 1.0)

    def test_risky_annuity_below_plain_annuity(self):
        legs = leg_values(HazardCurve.flat(0.02), 0.40, 0.03, 5.0, 4)
        plain = sum(0.25 * math.exp(-0.03 * (i + 1) * 0.25) for i in range(20))
        self.assertLess(legs.risky_annuity, plain)
        self.assertGreater(legs.risky_annuity, 4.0)

    def test_more_frequent_payments_change_little(self):
        quarterly = par_spread_bps(HazardCurve.flat(0.02), 0.4, 0.03, 5.0, 4)
        monthly = par_spread_bps(HazardCurve.flat(0.02), 0.4, 0.03, 5.0, 12)
        self.assertLess(abs(quarterly - monthly), 1.0)


class TestUpfrontAndValue(unittest.TestCase):
    def test_coupon_at_par_means_zero_value(self):
        price = price_contract(make())
        at_par = price_contract(make(coupon_bps=price.par_spread_bps))
        self.assertAlmostEqual(at_par.pv_to_buyer, 0.0, places=6)

    def test_upfront_sign_follows_par_minus_coupon(self):
        # Par about 120bp against a 100bp coupon: buyer pays upfront.
        self.assertGreater(price_contract(make()).upfront_to_buyer, 0)
        # Against a 500bp coupon the buyer receives upfront instead.
        self.assertLess(
            price_contract(make(coupon_bps=500.0)).upfront_to_buyer, 0
        )

    def test_pv_is_protection_minus_premium(self):
        price = price_contract(make())
        self.assertAlmostEqual(
            price.pv_to_buyer,
            price.protection_pv - price.premium_pv_at_coupon,
            places=6,
        )

    def test_upfront_scales_with_notional(self):
        small = price_contract(make(notional=1_000_000.0)).upfront_to_buyer
        big = price_contract(make(notional=10_000_000.0)).upfront_to_buyer
        self.assertAlmostEqual(big, 10.0 * small, places=6)

    def test_jump_to_default(self):
        price = price_contract(make())
        expected = 0.60 * 10_000_000.0 - price.pv_to_buyer
        self.assertAlmostEqual(price.jump_to_default_buyer, expected, places=6)

    def test_expected_loss_undiscounted(self):
        price = price_contract(make())
        expected = 0.60 * (1.0 - math.exp(-0.10)) * 10_000_000.0
        self.assertAlmostEqual(price.expected_loss, expected, places=6)
        # Discounted protection leg must be worth less than that.
        self.assertLess(price.protection_pv, price.expected_loss)


class TestImpliedAndShock(unittest.TestCase):
    def test_implied_hazard_round_trip(self):
        for hazard in (0.001, 0.01, 0.05, 0.20):
            spread = par_spread_bps(
                HazardCurve.flat(hazard), 0.40, 0.03, 5.0, 4
            )
            recovered = implied_hazard(spread, 0.40, 0.03, 5.0, 4)
            self.assertAlmostEqual(recovered, hazard, places=8)

    def test_implied_zero_spread(self):
        self.assertEqual(implied_hazard(0.0, 0.40, 0.03, 5.0), 0.0)

    def test_implied_negative_spread_rejected(self):
        with self.assertRaises(InputError):
            implied_hazard(-10.0, 0.40, 0.03, 5.0)

    def test_small_shock_matches_cs01(self):
        contract = make()
        price = price_contract(contract)
        pnl = spread_shock_pnl(contract, 1.0)
        self.assertAlmostEqual(pnl, price.cs01, delta=price.cs01 * 0.01)

    def test_large_widening_pays_less_than_linear(self):
        contract = make(hazard_rate=0.06, recovery_rate=0.25, coupon_bps=500.0)
        price = price_contract(contract)
        pnl = spread_shock_pnl(contract, 200.0)
        self.assertGreater(pnl, 0)
        self.assertLess(pnl, price.cs01 * 200.0)

    def test_tightening_hurts_buyer(self):
        self.assertLess(spread_shock_pnl(make(), -50.0), 0)

    def test_shock_below_zero_rejected(self):
        with self.assertRaises(InputError):
            spread_shock_pnl(make(hazard_rate=0.001), -100.0)


class TestSensitivities(unittest.TestCase):
    def test_directions(self):
        rows = {r["scenario"]: r for r in sensitivities(make())}
        base = rows["Base"]["par_spread_bps"]
        self.assertLess(rows["Hazard rate halved"]["par_spread_bps"], base)
        self.assertGreater(rows["Hazard rate doubled"]["par_spread_bps"], base)
        self.assertGreater(
            rows["Recovery 10 points lower"]["par_spread_bps"], base
        )
        self.assertLess(
            rows["Recovery 10 points higher"]["par_spread_bps"], base
        )

    def test_rates_barely_move_the_spread(self):
        rows = {r["scenario"]: r for r in sensitivities(make())}
        base = rows["Base"]["par_spread_bps"]
        moved = rows["Risk-free rate 100bp higher"]["par_spread_bps"]
        self.assertLess(abs(moved - base), 2.0)


class TestValidation(unittest.TestCase):
    def test_recovery_of_one_rejected(self):
        with self.assertRaises(InputError):
            price_contract(make(recovery_rate=1.0))

    def test_negative_notional_rejected(self):
        with self.assertRaises(InputError):
            price_contract(make(notional=-5.0))

    def test_ragged_tenor_rejected(self):
        with self.assertRaises(InputError):
            price_contract(make(tenor_years=5.1))

    def test_replace_keeps_contract_valid(self):
        price = price_contract(replace(make(), tenor_years=3.0))
        self.assertGreater(price.par_spread_bps, 0)


if __name__ == "__main__":
    unittest.main()
