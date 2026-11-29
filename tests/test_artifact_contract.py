from copy import deepcopy
import pytest
from nile_features.artifact import verify, replay
from nile_features.store import Store, ContractError, sha, encode, db

T = '2026-01-01T00:00:00Z'
L = [dict(id='l', entity='e', as_of=T)]


def create(tmp_path):
    s = Store(tmp_path/'s.db')
    s.append('o', 'e', 'f', T, T, value=1, key='k')
    return s, s.materialize(L, ['f'], ttl_seconds=1)


def test_replay_frozen_after_new_revision(tmp_path):
    s, build = create(tmp_path)
    s.append('o', 'e', 'f', T, '2026-01-01T01:00:00Z', value=9, key='later')
    assert replay(build, s, L)['replay_equal']
    with pytest.raises(ContractError):
        replay(build, s, [dict(id='l', entity='different', as_of=T)])
    with db(s.path, True) as c:
        c.execute('UPDATE revisions SET value=99 WHERE seq=1')
    with pytest.raises(ContractError):
        replay(build, s, L)


@pytest.mark.parametrize('field,value', [
    ('schema', True), ('schema', 2), ('snapshot', True), ('snapshot', -1),
    ('ttl_seconds', False), ('ttl_seconds', -1), ('rows', True),
    ('features', ['f', 'f']), ('features', [{}]), ('input_sha256', None),
    ('labels_sha256', 'not-a-hash'), ('rows', 0),
])
def test_manifest_rejected(tmp_path, field, value):
    _, build = create(tmp_path); build['manifest'][field] = value
    with pytest.raises(ContractError): verify(build)


@pytest.mark.parametrize('field,value', [
    ('reason', []), ('value', 10**1000), ('value', True), ('value', float('nan')), ('value', float('inf')),
    ('sequence', 2), ('revision', False), ('reason', 'invented'),
    ('available_time', '2026-01-02T00:00:00Z'), ('event_time', 'bad'),
])
def test_self_consistent_hash_does_not_bypass_cell_contract(tmp_path, field, value):
    _, build = create(tmp_path)
    build['rows'][0]['features']['f'][field] = value
    # Nonfinite values cannot even receive a canonical digest; other malformed
    # cells deliberately have their checksum recomputed to test the contract.
    try: build['manifest']['output_sha256'] = sha(encode(build['rows']))
    except ValueError: pass
    with pytest.raises(ContractError): verify(build)


def test_fields_duplicate_rows_and_expired_reason(tmp_path):
    _, base = create(tmp_path)
    for mutate in [lambda b: b['manifest'].update(extra=1),
                   lambda b: b['rows'][0].update(extra=1),
                   lambda b: b['rows'][0]['features'].update(extra={}),
                   lambda b: b['rows'][0]['features']['f'].update(reason='expired', value=None)]:
        build = deepcopy(base); mutate(build)
        build['manifest']['output_sha256'] = sha(encode(build['rows']))
        with pytest.raises(ContractError): verify(build)
    base['rows'] *= 2; base['manifest']['rows'] = 2
    base['manifest']['output_sha256'] = sha(encode(base['rows']))
    with pytest.raises(ContractError): verify(base)


def test_timezone_range_rejected():
    from nile_features.store import timestamp
    with pytest.raises(ContractError): timestamp('0001-01-01T00:00:00+01:00')
