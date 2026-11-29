# Real retail feature workload and rights

Primary source: https://archive.ics.uci.edu/dataset/352/online%2Bretail
CSV: https://archive.ics.uci.edu/static/public/352/data.csv
Attribution: Chen, D. (2015). Online Retail [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5BW33.
Primary page License section declares CC BY 4.0: https://creativecommons.org/licenses/by/4.0/legalcode . Source pin is in `retail.py`; code MIT does not replace data attribution. Raw source, customer IDs, feature rows and pseudo-IDs are not committed; evidence is aggregate counts and hashes only. Hashed customer IDs are linkable pseudonyms, **not anonymization**.

This adds a realistic end-to-end feature pipeline, not another synthetic-only toy, but availability is still an explicit scenario:

1. Read all 541,909 source lines. Quarantine missing customer first, invalid quantities/prices/dates next. Retain negative quantities as returns in signed net value. Unused missing descriptions do not discard customer activity.
2. Aggregate customer-day decimal quantity × price, then accumulate customer history. Round cumulative value to pennies half-even; also count cumulative accepted lines. These are filtered merchandise proxies, not payment or accounting balances.
3. Map naive invoice wall dates into a **UTC-day modeling convention**, not a claim that source times were UTC. Event time is next day 00:00, after each day closes.
4. Model serving availability at +1h, or +72h for about 10% of days chosen by deterministic hash. These delays are invented for the experiment, not observed original system latency.
5. Persist 38,588 observations from 19,294 customer-days for 4,371 customers. Build 2,000 labels chosen by lowest label-ID hash. As-of is +12h, TTL 7 days; independent Python history lookup verifies 4,000 feature cells. An event-only lookup differs on 430 cells under this scenario. This is **not measured real-world leakage prevalence**.
6. Reproduce a pinned build, test 20 individual online/offline same-resolver requests, rerun ingestion (zero new revisions), and record actual local build-size timings.

Observed quarantine: 135,120 rows, including 135,080 missing customers and 40 invalid prices, leaving 406,789 lines. This differs from CDC's invoice workload intentionally: customer features cannot join missing customer identifiers. Do not compare aggregates as if both used the same population. No trained model or outcome label is attached, so feature correctness is not predictive performance.

```bash
# Obtain the exact primary CSV and verify the SHA-256 in retail.py.
python -m nile_features.retail --csv /tmp/retail.csv --db /tmp/features.db \
  --label-limit 2000 --report /tmp/features-report.json
# Same command/DB repeats idempotently; choose fresh DB for a changed source.
python -m nile_features.artifact /tmp/training.json
```

CLI imports one revision per transaction, so interrupted imports retain a valid prefix; stable request keys make reruns safe. Only the exact source hash/workload is allowed in that DB. Whole aggregation/history structures live in memory. Build resource limits remain the original 10,000 labels/100 features, not a scalability claim. Full real-data run is committed evidence, not a download hidden in CI. Tests use authored fixtures; raw historical customer data should stay in a protected local directory.
