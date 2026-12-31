# Backend B evaluation: before and after calibration (31 December 2026)

"Before" is engine `rules-1.0.0`; "after" is `rules-1.1.0`. A payment is
positive when its score is 30 or more. All data is synthetic.

**Read this first:** the new rules were designed after inspecting the labelled
data and the generator script, so these results are optimistic. They say
nothing about real-world fraud.

## Two stages

- `pre_payment`: only what can be known before sending.
- `monitoring`: adds bank lines and settlement times, after sending.

The old engine saw the bank lines but had no settlement rule; its two stages
give identical counts.

## Demo dataset (500 payments, 14 planted)

| Version | TP | FP | FN | TN | Precision | Recall | F1 | Review rate |
|---|---|---|---|---|---|---|---|---|
| Before | 14 | 94 | 0 | 392 | 0.130 | 1.00 | 0.230 | 21.6% |
| After, both stages | 14 | 1 | 0 | 485 | 0.933 | 1.00 | 0.966 | 3.0% |

## Larger dataset (5000 payments, 400 planted)

| Version | TP | FP | FN | TN | Precision | Recall | F1 | Review rate |
|---|---|---|---|---|---|---|---|---|
| Before | 132 | 329 | 268 | 4271 | 0.286 | 0.330 | 0.307 | 9.2% |
| After, pre_payment | 188 | 52 | 212 | 4548 | 0.783 | 0.470 | 0.587 | 4.8% |
| After, monitoring | 300 | 52 | 100 | 4548 | 0.852 | 0.750 | 0.798 | 7.0% |

| Category | Before | After, pre_payment | After, monitoring |
|---|---|---|---|
| Changed account | 57/57 | 57/57 | 57/57 |
| Unusual amount | 46/57 | 43/57 | 43/57 |
| Duplicate | 16/58 | 31/58 | 31/58 |
| Delayed settlement | 4/57 | 0/57 | 55/57 |
| Fee outlier | 3/57 | 56/57 | 56/57 |
| Reference mismatch | 3/57 | 0/57 | 57/57 |
| New country | 3/57 | 1/57 | 1/57 |

## Fresh data check

Same generator, new seeds, not inspected while designing the rules.

| Seed | Version | Precision | Recall | F1 |
|---|---|---|---|---|
| 7 | Before | 0.283 | 0.330 | 0.304 |
| 7 | After, monitoring | 0.845 | 0.725 | 0.781 |
| 1234 | Before | 0.270 | 0.315 | 0.291 |
| 1234 | After, monitoring | 0.861 | 0.745 | 0.799 |

This shows the rules are not fitted to particular rows. It does **not** show
they work on data built differently.

## The history trade-off

Setting `history_gaps_raise_score=True` restores the old behaviour:

| Larger, monitoring | Recall | Precision | Planted caught | Unplanted reviews |
|---|---|---|---|---|
| Default (off) | 0.750 | 0.852 | 300 | 52 |
| On | 0.780 | 0.472 | 312 | 349 |

On the demo set it adds 94 unplanted reviews and catches nothing extra. The
price of "off": a new supplier with no other evidence now scores LOW. Look at
`data_confidence` and `insufficient_history`, not only the score.

## Why cases are still missed

- **Duplicates (27 of 58):** the copy labelled as planted was sent before its
  twin, so no earlier payment existed. A twin was flagged in 55 of 56 pairs.
- **Unusual amounts:** mostly not above 3 x the supplier's median, or under 5
  past payments. The multiplier was not lowered to chase these.
- **New country:** see below.

## The new_country data issue

- Expected: the payment goes to a country not used before for this supplier.
- Actual: `generate_priority3_data.py` has no branch for `new_country`. All 57
  rows match the supplier record's account and currency, have earlier
  payments, and differ from normal rows only by their label.
- Detection: not possible from these files. The one "catch" is chance.
- Data team to fix: change something observable (for example the beneficiary
  country) and add that field, such as `beneficiary_country`, to payments.

## Bank matching (demo answer key)

| Expected | Result |
|---|---|
| matched (88) | 88 matched (reference, or a suggestion) |
| needs_review (8) | 8 needs_review |
| unmatched (6) | 6 unmatched |

The right payment was chosen for 96 of 96. **Not independent:** the 2% and 7%
tolerances were chosen after reading the key's explanation column.

## Reproduce

```bash
python -m backend.risk_evaluate /path/to/crossborder-iq-data
```

This takes a few minutes; every payment is assessed in both stages.
