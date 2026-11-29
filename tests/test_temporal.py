from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import random
import sqlite3
import subprocess
import sys
import pytest
from nile_features.store import Store,ContractError,timestamp,db

@pytest.fixture
def store(tmp_path):return Store(tmp_path/'features.db')

def t(hour):return f'2026-01-01T{hour:02d}:00:00Z'
def add(s,oid='a',event=1,available=2,value=10,key='a',deleted=False):
    return s.append(oid,'user-1','balance',t(event),t(available),value=value,key=key,deleted=deleted)
def get(s,at=5,known=None,ttl=86400,snapshot=None):
    label={'id':'label','entity':'user-1','as_of':t(at)}
    if known is not None:label['known_at']=t(known)
    return s.materialize([label],['balance'],ttl_seconds=ttl,snapshot=snapshot)
def cell(result):return result['rows'][0]['features']['balance']


def test_future_event_and_late_arrival_do_not_leak(store):
    add(store)
    add(store,'future',event=6,available=6,value=900,key='future')
    add(store,'late',event=3,available=7,value=999,key='late')
    assert cell(get(store,at=5))['value']==10
    assert cell(get(store,at=7))['value']==900


def test_correction_visible_only_after_available_time(store):
    add(store);add(store,value=50,available=4,key='corrected')
    assert cell(get(store,at=3))['value']==10
    assert cell(get(store,at=5))['value']==50
    assert cell(get(store,at=5,known=3))['value']==10


def test_old_observation_correction_not_latest_event(store):
    add(store)
    add(store,'b',event=3,available=3,value=20,key='b')
    add(store,available=4,value=100,key='correction')
    assert cell(get(store,at=5))['value']==20


def test_tombstone_removes_observation_then_falls_back(store):
    add(store)
    add(store,'b',event=3,available=3,value=20,key='b')
    add(store,'b',event=3,available=4,value=None,deleted=True,key='delete')
    assert cell(get(store,at=3))['value']==20
    assert cell(get(store,at=5))['value']==10
    add(store,available=5,value=None,deleted=True,key='delete-a')
    assert cell(get(store,at=6))['reason']=='not_available'


def test_ttl_boundary_and_timezone_equivalence(store):
    add(store)
    assert cell(get(store,at=3,ttl=7200))['reason']=='found'
    assert cell(get(store,at=3,ttl=7199))['reason']=='expired'
    assert timestamp('2026-01-01T03:00:00+02:00')==timestamp(t(1))


def test_snapshot_reproduces_after_backfilled_import(store):
    add(store);first=get(store)
    add(store,'backfill',event=4,available=4,value=99,key='backfill')
    assert cell(get(store))['value']==99
    again=get(store,snapshot=first['manifest']['snapshot'])
    assert again==first


def test_idempotent_retry_and_conflict(store):
    assert add(store)==add(store)
    with pytest.raises(ContractError):add(store,value=999)
    assert get(store)['manifest']['snapshot']==1

@pytest.mark.parametrize('change',[{'value':float('nan')},{'value':float('inf')},{'value':True},{'available':0},{'value':None},{'value':'10'}])
def test_bad_values_and_causal_time_rejected(store,change):
    with pytest.raises(ContractError):add(store,**change)


def test_same_timestamp_requires_explicit_revision(store):
    add(store)
    with pytest.raises(ContractError):add(store,oid='other',key='other')
    with pytest.raises(ContractError):add(store,event=2,key='changed-event')
    with pytest.raises(ContractError):add(store,available=2,key='same-availability')

@pytest.mark.parametrize('value',['2026-01-01','2026-01-01T00:00:00','nonsense',123])
def test_naive_timestamp_rejected(value):
    with pytest.raises(ContractError):timestamp(value)


def test_label_leakage_and_outcome_columns_rejected(store):
    for label in [dict(id='x',entity='e',as_of=t(2),known_at=t(3)),dict(id='x',entity='e',as_of=t(3),target=1)]:
        with pytest.raises(ContractError):store.materialize([label],['balance'],ttl_seconds=1)


def test_source_write_failure_atomic(store):
    def fail():raise RuntimeError('injected')
    with pytest.raises(RuntimeError):store.append('a','e','f',t(1),t(2),value=1,key='a',hook=fail)
    with db(store.path) as c:
        assert c.execute('SELECT count(*) FROM observations').fetchone()[0]==0
        assert c.execute('SELECT count(*) FROM revisions').fetchone()[0]==0


def test_process_death_rolls_back_observation_and_revision(store):
    code='''import sys,os
from nile_features.store import Store
s=Store(sys.argv[1])
s.append('a','e','f','2026-01-01T01:00:00Z','2026-01-01T02:00:00Z',value=1,key='a',hook=lambda:os._exit(37))
'''
    result=subprocess.run([sys.executable,'-c',code,str(store.path)],timeout=10)
    assert result.returncode==37
    assert Store(store.path).materialize([{'id':'l','entity':'e','as_of':t(5)}],['f'],ttl_seconds=86400)['manifest']['snapshot']==0


def test_concurrent_idempotency(store):
    with ThreadPoolExecutor(8) as pool:results=list(pool.map(lambda _:add(store),range(20)))
    assert set(results)=={1}


def test_online_offline_same_resolver(store):
    add(store)
    online=store.online('user-1',['balance'],at=t(5),ttl_seconds=86400)
    assert cell(online)==cell(get(store))

@pytest.mark.parametrize('seed',range(5))
def test_sql_resolver_matches_independent_python_reference(store,seed):
    rng=random.Random(seed);records=[]
    for i,event in enumerate(range(1,10)):
        available=event+rng.randrange(3)
        add(store,str(i),event=event,available=available,value=i,key=str(i))
        records.append(dict(id=str(i),event=event,available=available,value=i,deleted=False,revision=1))
        if available<12 and rng.random()<.6:
            corrected=available+1;deleted=rng.random()<.3
            add(store,str(i),event=event,available=corrected,value=None if deleted else i+100,key='c'+str(i),deleted=deleted)
            records.append(dict(id=str(i),event=event,available=corrected,value=None if deleted else i+100,deleted=deleted,revision=2))
    for at in range(1,15):
        visible={}
        for row in records:
            if row['event']<=at and row['available']<=at:visible[row['id']]=row
        eligible=[r for r in visible.values() if not r['deleted']]
        best=max(eligible,key=lambda r:r['event']) if eligible else None
        actual=cell(get(store,at=at,ttl=7200))
        expected=best['value'] if best and at-best['event']<=2 else None
        assert actual['value']==expected
