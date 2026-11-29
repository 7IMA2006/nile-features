"""Training artifact structure, local replay and no-clobber publication.

Checksums are not signatures. Replay uses the same resolver, not an independent
implementation; independent resolver tests cover that separate concern.
"""
import json
import math
import os
from pathlib import Path
import re
import tempfile
from .store import ContractError, encode, sha, identifier, timestamp

MANIFEST_FIELDS = {'schema', 'snapshot', 'ttl_seconds', 'features',
                   'input_sha256', 'labels_sha256', 'output_sha256', 'rows'}
PROVENANCE = {'observation_id', 'revision', 'sequence', 'event_time', 'available_time'}


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def verify(build):
    if not isinstance(build, dict) or set(build) != {'manifest', 'rows'}:
        raise ContractError('artifact schema mismatch')
    m, rows = build['manifest'], build['rows']
    if not isinstance(m, dict) or set(m) != MANIFEST_FIELDS:
        raise ContractError('manifest fields mismatch')
    if type(m['schema']) is not int or m['schema'] != 1:
        raise ContractError('unsupported artifact schema')
    if not integer(m['snapshot'], 0, 2**63-1) or not integer(m['ttl_seconds'], 0, 315360000):
        raise ContractError('invalid snapshot or TTL')
    if not isinstance(rows, list) or not integer(m['rows'], 1, 10000) or m['rows'] != len(rows):
        raise ContractError('artifact row count mismatch')
    features = m['features']
    if not isinstance(features, list) or not 1 <= len(features) <= 100:
        raise ContractError('invalid feature list')
    for feature in features:
        identifier(feature)
    if len(set(features)) != len(features):
        raise ContractError('duplicate features')
    for field in ('input_sha256', 'labels_sha256', 'output_sha256'):
        if not isinstance(m[field], str) or not re.fullmatch('[0-9a-f]{64}', m[field]):
            raise ContractError('invalid manifest digest')
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'id', 'entity', 'as_of', 'known_at', 'features'}:
            raise ContractError('invalid output row')
        identifier(row['id']); identifier(row['entity'])
        if row['id'] in ids:
            raise ContractError('duplicate output label')
        ids.add(row['id'])
        asof, known = timestamp(row['as_of']), timestamp(row['known_at'])
        if known > asof:
            raise ContractError('output availability leaks beyond prediction')
        cells = row['features']
        if not isinstance(cells, dict) or set(cells) != set(features):
            raise ContractError('output feature set mismatch')
        for cell in cells.values():
            if not isinstance(cell, dict) or not isinstance(cell.get('reason'), str) or cell.get('reason') not in {'found', 'expired', 'not_available'}:
                raise ContractError('invalid output cell')
            reason = cell['reason']
            expected = {'value', 'reason'} | (PROVENANCE if reason != 'not_available' else set())
            if set(cell) != expected:
                raise ContractError('output provenance fields mismatch')
            value = cell['value']
            if reason == 'found':
                if type(value) not in (int, float) or abs(value) > 1e15 or not math.isfinite(value):
                    raise ContractError('invalid output numeric value')
            elif value is not None:
                raise ContractError('missing/expired cell cannot carry value')
            if reason != 'not_available':
                identifier(cell['observation_id'])
                if not integer(cell['sequence'], 1, m['snapshot']) or not integer(cell['revision'], 1, 2**63-1):
                    raise ContractError('output provenance exceeds snapshot')
                event, available = timestamp(cell['event_time']), timestamp(cell['available_time'])
                if not event <= available <= known or event > asof:
                    raise ContractError('output temporal provenance mismatch')
                expired = asof - event > m['ttl_seconds'] * 1000000
                if expired != (reason == 'expired'):
                    raise ContractError('output TTL reason mismatch')
    try:
        actual = sha(encode(rows))
    except (ValueError, TypeError, OverflowError) as exc:
        raise ContractError('noncanonical artifact content') from exc
    if m['output_sha256'] != actual:
        raise ContractError('artifact output checksum mismatch')
    return dict(rows=len(rows), snapshot=m['snapshot'], output_sha256=actual,
                scope='structure and internal checksum only, not authenticated provenance or source replay')


def replay(build, store, labels):
    """Compare full original build to DB at pinned snapshot and original labels.

    Later appends are allowed; rewritten historical input is not. This does not
    authenticate either supplied source. Keep original evidence independently.
    """
    verify(build)
    m = build['manifest']
    regenerated = store.materialize(labels, m['features'], ttl_seconds=m['ttl_seconds'], snapshot=m['snapshot'])
    if regenerated != build:
        raise ContractError('source/labels replay differs from original artifact')
    return dict(snapshot=m['snapshot'], rows=len(build['rows']),
                input_sha256=m['input_sha256'], output_sha256=m['output_sha256'],
                replay_equal=True, scope='same-resolver replay, not authenticated historical truth')


def publish(build, path):
    verify(build)
    dest = Path(path); dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.features-', dir=dest.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(json.dumps(build, indent=2, allow_nan=False)+'\n'); f.flush(); os.fsync(f.fileno())
        os.link(tmp, dest)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return dest


if __name__ == '__main__':
    import argparse
    from .store import Store
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('artifact'); p.add_argument('--db'); p.add_argument('--labels')
    a = p.parse_args()
    if bool(a.db) != bool(a.labels):
        p.error('--db and --labels are required together for replay')
    build = json.loads(Path(a.artifact).read_text())
    # Avoid creating a typo source as an empty store during verification.
    if a.db and not Path(a.db).is_file():
        p.error('replay DB must already exist')
    result = replay(build, Store(a.db), json.loads(Path(a.labels).read_text())) if a.db else verify(build)
    print(json.dumps(result, indent=2))
