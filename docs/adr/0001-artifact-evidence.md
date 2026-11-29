# ADR 0001: three different kinds of verification

Status: accepted for the local laboratory.

1. Structural verification checks exact fields, finite numeric values, causal provenance, snapshot sequence bounds, TTL reason, IDs and row checksum. A coherently rewritten file can still pass.
2. Source replay uses retained DB, original labels and pinned snapshot. It compares the whole rebuilt artifact including input, label and output hashes. Later append-only backfills do not alter the pinned result. Historical rewrites or changed labels must fail. It uses the same SQL resolver, so is not an independent correctness oracle.
3. Separate tests and the real-retail pipeline compare the SQL resolver with a Python reference. This tests resolver semantics, not honesty of supplied availability or original event truth.

Rejected alternative: calling a row checksum provenance verification. A digest cannot authenticate its own author. Keep original manifests/labels/source separately under appropriate access controls. Tombstones are historical visibility, not privacy erasure. Immutable object storage, signed provenance, tenant security and scalable catalog/diff remain absent.

Local output uses fsync + no-clobber hardlink; this is not distributed publication or proof against power loss. Input/row hashing materializes data in memory. Container pins actions but not the base-image digest or pip toolchain; reproducibility is operational, not hermetic.
