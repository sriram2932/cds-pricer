# cds-pricer

I built this to understand how a credit default swap premium actually comes
out of a default probability and a recovery rate, instead of treating the
spread as a number a screen hands you. It prices single-name CDS contracts
with the standard reduced-form model: default arrives at a hazard rate,
survival to time t is exp(-lambda t), and both legs are valued period by
period.

Sample data only. The eight entities are made up, the hazard rates are made
up, and there are no live prices anywhere in here. It is a learning model
with simplified assumptions, not financial advice and not a trading tool.
Standard library only, no dependencies.

## The maths, step by step

Two legs, valued quarterly:

- **Protection leg.** If default happens, the buyer receives
  (1 - recovery) of notional. Each quarter contributes
  (1 - R) x P(default in that quarter), discounted from the middle of the
  quarter, because default can land on any day in it.
- **Premium leg.** The buyer pays the running spread each quarter while
  the entity survives, plus half a quarter of accrued premium if default
  happens mid-quarter. The present value of 1.00 of running spread is the
  risky annuity. It is shorter than a plain annuity because the payments
  stop at default.

Then:

- **Par spread** = protection leg / risky annuity. That is the running
  spread that makes the contract worth zero at the start.
- **Upfront** = (par spread - coupon) x risky annuity x notional. Standard
  contracts trade at a fixed 100bp or 500bp coupon, so the difference is
  settled in cash up front. The buyer pays when par is above the coupon
  and receives when it is below.
- **CS01** = risky annuity x notional x 1bp. What the buyer gains if the
  spread widens by one basis point.
- **Jump to default** = (1 - R) x notional minus the current value. What
  changes hands if it defaults today.
- The **credit triangle** shortcut, par spread is about hazard rate times
  loss given default, falls out as a check. On the sample data the full
  price sits within about half a basis point of the shortcut at tight
  spreads and a few basis points at wide ones, because discounting and
  accrual are small corrections. The tests hold the two against each
  other.

It also runs the model backwards. Given a market par spread, bisection
finds the hazard rate that reprices it. Given par spreads at several
tenors, it bootstraps a piecewise hazard curve, solving one segment at a
time from the shortest tenor up, and checks itself by repricing every
input spread.

## Run it

```bash
python3 -m cds_pricer summary
python3 -m cds_pricer price Kranji
python3 -m cds_pricer bootstrap
python3 -m cds_pricer implied --spread-bps 130 --recovery 0.35
python3 -m cds_pricer shock Jurong --shock-bps 200
python3 -m cds_pricer sensitivity Jurong
python3 -m cds_pricer curve Harbourline
python3 -m cds_pricer validate
python3 scripts/demo.py
```

Most commands take `--format text|markdown|csv|json` and `--file` for your
own contracts file in the same shape as `data/sample_entities.json` or
`data/sample_entities.csv`. Exit codes are 0 for success, 1 for a failed
validate check and 2 for bad input.

## What the sample data shows

Eight made up entities, SGD 10 million notional each, hazard rates from
0.15% a year (a very safe name) to 15% a year (properly distressed):

| Entity | Tenor | Coupon | Par spread | Upfront (buyer pays +) | CS01 | P(default) |
| --- | --- | --- | --- | --- | --- | --- |
| Meridian Port Services | 5y | 100bp | 9.0bp | -SGD 419,245.79 | SGD 4,608.81 | 0.75% |
| Tuas Precision Components | 5y | 100bp | 24.1bp | -SGD 347,733.93 | SGD 4,580.88 | 1.98% |
| Harbourline Retail Group | 5y | 100bp | 60.2bp | -SGD 179,085.15 | SGD 4,503.32 | 4.88% |
| Kranji Building Materials | 5y | 100bp | 130.5bp | SGD 134,369.62 | SGD 4,407.45 | 9.52% |
| Sentosa Leisure Holdings | 7y | 100bp | 246.0bp | SGD 812,419.34 | SGD 5,565.43 | 21.73% |
| Jurong Offshore Fabrication | 5y | 500bp | 451.7bp | -SGD 193,874.27 | SGD 4,011.42 | 25.92% |
| Pandan Freight Lines | 3y | 500bp | 722.5bp | SGD 560,128.69 | SGD 2,517.82 | 23.66% |
| Northpoint Property Trust | 10y | 500bp | 1,280.2bp | SGD 3,552,165.02 | SGD 4,553.02 | 77.69% |

Things worth noticing:

- The safe names trade at a 100bp coupon that is far above par, so the
  protection buyer receives a large upfront. That looks odd the first
  time you see it. It just means the standard coupon overpays for the
  risk, so the seller hands cash back at the start to even it up.
- Northpoint is the distressed end: a 77.69% chance of default inside 10
  years at a 15% hazard rate, par at 1,280.2bp, and an upfront of
  SGD 3,552,165.02, about 35.5% of notional. At that point the contract is
  mostly a bet on recovery, which is why real distressed CDS are quoted
  in upfront points rather than spread.
- CS01 does not grow with spread. Northpoint has a wider spread than
  Kranji but a similar CS01, because its risky annuity is eaten away by
  the high chance the payments stop early.
- A flat hazard rate gives an almost flat spread curve. Harbourline
  prices at 60.23bp at 1, 3, 5, 7 and 10 years. A real upward-sloping
  curve means the market expects the hazard rate itself to rise, which is
  what the bootstrap shows.

The bootstrap sample is a made up curve for one entity, 45bp at 1 year
rising to 122bp at 10 years, 40% recovery:

| Segment | Input spread | Repriced | Hazard rate | Survival | P(default) |
| --- | --- | --- | --- | --- | --- |
| 0 to 1 years | 45bp | 45.00bp | 0.747% | 99.26% | 0.74% |
| 1 to 2 years | 58bp | 58.00bp | 1.188% | 98.08% | 1.92% |
| 2 to 3 years | 72bp | 72.00bp | 1.691% | 96.44% | 3.56% |
| 3 to 5 years | 95bp | 95.00bp | 2.223% | 92.25% | 7.75% |
| 5 to 7 years | 108bp | 108.00bp | 2.439% | 87.85% | 12.15% |
| 7 to 10 years | 122bp | 122.00bp | 2.737% | 80.93% | 19.07% |

The hazard rate more than triples across the curve. That is the market
saying default risk is back-loaded, and it is invisible if you only look
at the 5 year spread.

One more check I like: shocking Jurong wider by 200bp through the implied
hazard rate gives the buyer SGD 766,448.93. CS01 times 200 would say
SGD 802,284.91. The gap is the risky annuity shrinking as default gets
likelier, which the linear shortcut misses. For big moves, reprice, do
not scale.

## Honest limits

- Flat risk-free rate, no discount curve, no day-count conventions beyond
  equal quarters, and no standard CDS dates or accrued-to-next-coupon
  adjustments. A real pricer (the ISDA model) handles all of that.
- Recovery is a fixed input, not a random variable, and it does not move
  with the hazard rate. In a real default both tend to disappoint at once.
- Hazard rates here are risk-neutral style inputs that I made up. They
  are not forecasts of real default, and the gap between the two is
  exactly where credit risk premia live.
- No restructuring clauses, no deliverable obligation options, no
  counterparty risk, no funding or margin. Single name only, no index or
  tranche maths.

## Tests

61 tests, standard library unittest, also pytest compatible:

```bash
python3 -m unittest discover -s tests -v
```

They cover survival maths, the credit triangle check, upfront sign and
scaling, implied hazard round trips, bootstrap repricing on upward, flat
and inverted curves, an impossible curve being rejected, shock P&L
against CS01, sensitivity directions, input validation, JSON and CSV
agreement, and every CLI command.

## Layout

- `cds_pricer/model.py` - contract and curve types, hazard curve, loading
- `cds_pricer/pricing.py` - leg values, par spread, implied hazard,
  bootstrap, sensitivities, shock P&L
- `cds_pricer/report.py` - text, Markdown, CSV and JSON reports
- `cds_pricer/cli.py` - the commands above
- `data/` - sample entities (JSON and CSV, checked to agree) and the
  sample spread curve
- `examples/` - generated sample outputs
- `scripts/demo.py` - runs the main commands end to end

MIT licence. Written by Sriram Balasubramanian.
