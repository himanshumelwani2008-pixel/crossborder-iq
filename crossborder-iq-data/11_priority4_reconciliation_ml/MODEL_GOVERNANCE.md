# Model governance and safe use

- Synthetic labels are planted scenarios, not verified fraud outcomes.
- Scores prioritize human review; they do not establish misconduct.
- Never auto-block, reject, freeze, or accuse a customer/supplier based only on this score.
- Keep training labels separate from features and preserve a time-based holdout.
- Do not train on settlement status, credited date, settlement duration, statement fields, or anomaly labels for payment-initiation scoring.
- Record model version, feature schema, threshold, input row ID, score, reviewer decision, and override reason.
- Before real use: obtain lawful authorization, minimize and protect data, assess bias by relevant operational segments, calibrate thresholds, evaluate false positives, monitor drift, and obtain compliance/security review.
