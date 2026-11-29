"""Synthetic leakage diagnostic, not a model accuracy benchmark."""
import argparse
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path
import tempfile
from .store import Store


def run():
    base=datetime(2026,1,1,tzinfo=timezone.utc)
    def t(minutes):return (base+timedelta(minutes=minutes)).isoformat()
    with tempfile.TemporaryDirectory() as root:
        s=Store(Path(root)/'features.db');labels=[];known_good={};naive_values={}
        for i in range(100):
            entity='synthetic-'+str(i)
            s.append('initial-'+str(i),entity,'spend_cents',t(0),t(1),value=i,key='i'+str(i))
            # Future information is imported, but was not available at prediction.
            s.append('late-'+str(i),entity,'spend_cents',t(9),t(15),value=1000+i,key='l'+str(i))
            # Naive event-time-only joins would expose this late feature at t10.
            naive_values[entity]=1000+i
            known_good[entity]=i
            labels.append(dict(id=str(i),entity=entity,as_of=t(10)))
        first=s.materialize(labels,['spend_cents'],ttl_seconds=3600)
        correct=sum(row['features']['spend_cents']['value']==known_good[row['entity']] for row in first['rows'])
        naive_leaks=sum(naive_values[row['entity']]!=row['features']['spend_cents']['value'] for row in first['rows'])
        # Import a historical correction after freezing snapshot; snapshot pins it out.
        s.append('backfill','synthetic-0','spend_cents',t(8),t(8),value=9999,key='b')
        frozen=s.materialize(labels,['spend_cents'],ttl_seconds=3600,snapshot=first['manifest']['snapshot'])
        live=s.materialize(labels,['spend_cents'],ttl_seconds=3600)
        parity=all(s.online(row['entity'],['spend_cents'],at=t(10),ttl_seconds=3600)['rows'][0]['features']==row['features'] for row in live['rows'])
        return dict(scope='100 intentionally adversarial synthetic labels, not observed prevalence or predictive evaluation',labels=100,point_in_time_expected_matches=correct,naive_event_only_leaks=naive_leaks,late_record_available_minute=15,prediction_minute=10,frozen_snapshot_reproduced=frozen==first,backfill_changes_live_result=live['rows'][0]!=first['rows'][0],online_offline_parity=parity,initial_manifest=first['manifest'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output');a=p.parse_args()
    result=run();text=json.dumps(result,indent=2)
    if a.output:Path(a.output).write_text(text+'\n')
    print(text)
    if result['point_in_time_expected_matches']!=100 or result['naive_event_only_leaks']!=100 or not all(result[k] for k in ['frozen_snapshot_reproduced','backfill_changes_live_result','online_offline_parity']):raise SystemExit(1)
