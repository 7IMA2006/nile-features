# Security scope and remaining work

Runtime has no third-party Python packages. Local DBs and artifacts can contain customer-linked features. Pseudonymous IDs are not anonymous. Protect local folders and outputs; do not publish raw rows, customer IDs, labels or DB backups. No network authentication, tenant isolation or encryption is implemented. Operators and filesystem paths are trusted.

Malformed artifact structure is rejected even when its row hash is recomputed, but the verifier is not a hostile-input resource sandbox: JSON parsing and full-row hashing happen in memory. A malicious actor who can coherently replace source, labels and manifest can fabricate a consistent replay. No digital signatures or independent historical-availability evidence exists. Caller-provided time is not an authenticated clock.

CI uses read-only repository permissions and action commit pins. Container demo runs as nonroot with network disabled and read-only root filesystem. Mutable Python base image, build tools and test extras remain supply-chain maintenance obligations. The separate CDC scanner-environment audit found unresolved toolchain advisories; it is not a clean security audit of this repository. Runtime stdlib/SQLite/OS vulnerabilities and deployment security require separate review. No production-safety certification is implied.

Report defects with a minimal synthetic reproducer, never private source records or credentials.
