"""A small credit default swap pricer built on hazard rates.

Sample data only. A learning model, not a trading tool.
"""

from .model import Contract, HazardCurve, InputError, SpreadCurve
from .pricing import (
    Price,
    bootstrap_hazard_curve,
    implied_hazard,
    par_spread_bps,
    price_contract,
)

__all__ = [
    "Contract",
    "HazardCurve",
    "InputError",
    "Price",
    "SpreadCurve",
    "bootstrap_hazard_curve",
    "implied_hazard",
    "par_spread_bps",
    "price_contract",
]

__version__ = "1.0.0"
