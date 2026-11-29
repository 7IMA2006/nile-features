# Nile Features

A local ML data-engineering laboratory for **point-in-time feature retrieval**: event time, historical availability time, late corrections, deletion revisions, TTL and reproducible training snapshots. Python + SQLite only at runtime. No model, cloud service or paid API; real public retail data is opt-in with privacy/rights limits.

The problem is different from change replication: a perfectly replicated value can still leak the future into a training row. Joining only `feature.event_time <= prediction_time` is insufficient when that feature arrived or was corrected later.

## Temporal contract

```text
Append feature observation / revision
  event_time: when the measured fact belongs
  available_time: when it was historically available to serving
  sequence: when this local store imported the revision
        |
        v
One read transaction, bounded ingestion snapshot
        |
        v
For each entity + feature + prediction time:
  event_time <= as_of
  available_time <= known_at <= as_of
  sequence <= frozen_snapshot
  latest visible revision per observation
  remove tombstoned observations
  latest event_time among remaining observations
  check age against TTL measured from as_of
        |
        v
Value or explicit missing reason + provenance + hashed build manifest
```

Tombstones retract **one observation**, not the entire feature/entity; retrieval falls back to an older non-deleted observation if still within TTL. A later correction to an older event never outranks a newer event merely because its correction is recent. Equal entity/feature/event timestamps must revise the same observation ID, not create an ambiguous tie. Correction availability strictly increases. Datetimes require explicit offsets and normalize to integer UTC microseconds, avoiding floating-time comparison.

## Run

Python 3.10+. Test dependency only: pytest. No training or network download needed after installation.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
python -m pytest tests -q
python -m nile_features.demo --output /tmp/temporal-evidence.json
```

Python interface:

```python
from nile_features.store import Store
s = Store('/tmp/features.db')
s.append('balance-1', 'customer-demo', 'balance_cents',
         '2026-01-01T09:00:00Z', '2026-01-01T09:02:00Z',
         value=1200, key='ingest-1')
build = s.materialize(
    [{'id': 'prediction-1', 'entity': 'customer-demo',
      'as_of': '2026-01-01T09:30:00Z'}],
    ['balance_cents'], ttl_seconds=3600)
print(build['rows'])
# Reproduce against the same imported revision set after later backfills:
frozen = s.materialize(
    [{'id': 'prediction-1', 'entity': 'customer-demo',
      'as_of': '2026-01-01T09:30:00Z'}],
    ['balance_cents'], ttl_seconds=3600,
    snapshot=build['manifest']['snapshot'])
assert frozen == build
```

Revisions use the same observation ID/entity/feature/event timestamp, a new idempotency key and later availability timestamp. Delete by passing `deleted=True, value=None`. Request key replay returns the original sequence; conflicting reuse fails. Each append is transactional, including first observation creation.

CLI supports JSON revision arrays and training-row files:

```bash
python -m nile_features --db /tmp/features.db append revisions.json
python -m nile_features --db /tmp/features.db build labels.json \
  --features balance_cents --ttl-seconds 3600 --output training.json
# Optional: --snapshot INTEGER_FROM_ORIGINAL_MANIFEST
```

`revisions.json` is an array of the keyword fields accepted by `append`; `labels.json` contains only `id`, `entity`, `as_of` and optional `known_at`. Outcomes/targets stay outside feature input. Input arrays have a 10,000-row limit; CLI imports commit per row, so an error can leave a valid prefix. Rerun with the same keys to continue safely. Output publication writes/flushed temporary bytes then links a complete final file without overwriting; use successful exit plus JSON/hash checks as completion. Inspect an ambiguous publication before retrying. No file-upload service or automatic scheduling exists.

## Reproducibility and leakage diagnostic

`evidence/temporal-diagnostic.json` records **100 intentionally adversarial synthetic prediction rows**, not leakage prevalence or model accuracy. Every late feature has event minute 9 but historical availability minute 15, after prediction minute 10. The deliberately naive event-only choice leaks in 100/100; the temporal resolver matches all 100 hand-constructed expected values. The run also imports a backfill, proves frozen-snapshot output unchanged, and checks same-policy online/offline resolver parity.

Manifests include ingestion highwater, TTL, feature order, canonical label/input/output SHA-256 digests and row count. Values retain observation ID, revision, sequence, event/availability timestamps and a `found`, `expired` or `not_available` reason. Snapshot highwater alone is not identity: the input hash can detect a same-highwater manual content rewrite when compared to an earlier manifest. Hashes are not signatures. Store the original manifest/output and preserve the DB; there is no authenticated immutable catalog or automatic replay service.

## What tests actually establish

- No future-event or late-availability leak in explicit fixtures.
- Correct correction/deletion visibility, older-observation fallback and TTL boundary.
- Offline and request-time APIs share the same resolver and policy.
- SQL results agree with a separate Python reference on five fixed-seed revision scenarios.
- Transaction rollback on exceptions and actual subprocess death, plus concurrent idempotent ingestion.
- Frozen snapshot reproduction after backfill; digest changes on direct DB tampering.
- Invalid timestamps, numeric values, request conflicts, ambiguous ties, label outcome columns and future `known_at` fail closed.
- CLI end-to-end output and overwrite refusal.

GitHub Actions runs tests and the synthetic demo on Python 3.10, 3.12 and 3.13. Check the Actions tab for actual status, not an invented passing badge.

## Limits that matter

- `available_time` is **caller-supplied historical serving availability**, not authenticated by this local importer. A false/backdated availability value can leak information. Ingestion sequence records import order, not historic online knowledge. The snapshot pin makes an earlier build reproducible; it cannot certify input truth.
- `online()` is an explicit-time lookup over this same local history, not a separate low-latency online store. Parity proves shared code/policy, not a measured production training-serving deployment. Backdated imports can change unfrozen historical results.
- Numeric scalar features only; integer values are stored as SQLite REAL, limited to absolute 10^15. No vectors, transformations, join graph, target generation or prediction model.
- SQLite transactions serialize local writes; no network API/auth, multi-host serving, distributed consistency, cache, monitoring system or automated migrations. Busy timeout is 5 seconds; a long read can delay later commits.
- Up to 10,000 labels and 100 features is an input contract, not a capacity claim. Retrieval issues one query per label/feature; manifest hashing scans the full retained snapshot and holds data in memory. No scale/performance SLA.
- All revision history and keys are retained. No pruning, privacy erasure, backup/restore policy or schema-upgrade path. A logical tombstone does not erase historical payloads.
- No third-party data is redistributed. No certification, employer/client work, production readiness or predictive-quality claim.

## References

- Point-in-time joins and availability filtering: https://docs.feast.dev/getting-started/concepts/point-in-time-joins
- SQLite snapshot/transaction semantics: https://www.sqlite.org/isolation.html

This is an independent small implementation, not Feast, not an integration or endorsement. Its two-clock policy is explicit rather than relying on a product default.


## Real workload, reproducible artifacts and measured depth

The [UCI retail feature pipeline](docs/RETAIL.md) processes all 541,909 licensed public lines into 38,588 observations and a 2,000-label training build, with 4,000 cells checked by an independent reference. Serving delays are **explicitly simulated**, not measured original availability. Negative returns and missing-customer selection are documented. Restart appends zero revisions; pinned output reproduces. Actual local build-size evidence and no-clobber artifact verification/publication are documented in [operations](docs/OPERATIONS.md). No raw customer IDs or pseudo-IDs are committed. These checks broaden realistic data/operations coverage, not predictive-quality or production-readiness claims.

## Artifact/recovery release 0.2

Strict artifact structure and temporal provenance checks now reject malformed manifests/rows even if the row checksum is recomputed. Source/label replay at a pinned snapshot verifies full input, label and output hashes, including after later backfills. An actual retained 2,000-label retail artifact reproduced from a fresh SQLite backup copy; only aggregate evidence is committed. Same-resolver replay is **not** independent semantic validation or authenticated historical truth. The independent Python-reference tests remain separate.

See [operations](docs/OPERATIONS.md), [evidence decisions](docs/adr/0001-artifact-evidence.md) and [security scope](SECURITY.md). `make check` runs local tests/demo after installing test extras; a nonroot, network-disabled container demo is a separate CI job. No security certification, hermetic build, production-scale or actual serving-delay claim is made.
