# Reproducible local builds and recovery

Keep the exact source bytes, store DB and original manifest. The ingestion highwater controls which revisions exist in a frozen training snapshot; historical availability controls when serving could have known them. Neither timestamp nor a hash authenticates historical truth.

## Artifact publication

CLI `build` now validates output count/hash and writes a complete temporary file, flushes it, then uses a same-filesystem hard link to publish without overwriting an existing output. Failed publication cleans temporary bytes and leaves no partial final artifact. Existing output is preserved. This is local no-clobber publication, not a distributed object-store commit or power-loss durability guarantee. An error after the link could still mean publication happened; inspect/verify before retrying. Hard-link support is required.

`python -m nile_features.artifact training.json` checks output checksum/count and reports snapshot. It does not recompute the input DB or prove a manifest wasn't replaced alongside its rows. Compare against a separately kept original manifest for provenance; it is not a digital signature.

## Recovery

- Interrupted append: rerun exact requests/keys; committed prefix remains and repeated intents return their sequences.
- Failed transaction: observation creation and revision roll back together, including process death (tested).
- Later backfill: unfrozen historical query can change. Reuse original snapshot plus compare original input/output hashes for a reproducible build.
- Corrupted or restored source DB: preserve evidence, compare hashes, and replay into a new store from retained original requests. There is no magic catalog reconstruction, automatic migration or managed backup system.
- Tombstone: retracts one observation for future visible lookups but retains historical values in DB and earlier artifacts. This is not privacy erasure. Restrict artifact audiences separately.

## Benchmarks and packaging

`evidence/uci-build-sizes.json` records one local observation each for 100/500/2,000 labels from the retained 38,588-observation store, including full input-manifest hashing cost. Cache/order were not controlled and runs were not repeated statistically. Do not infer QPS, p99 or capacity. Restart evidence separately records zero appended revisions and identical frozen output.

CI builds the wheel, runs unit/fault-injection/CLI tests and the synthetic diagnostic on Python 3.10/3.12/3.13. Optional real-data pipeline has no extra runtime dependency. Original API and CLI still share the same resolver; this is not a deployed independent online/offline infrastructure pair.
