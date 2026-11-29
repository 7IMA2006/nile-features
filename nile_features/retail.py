"""Licensed real retail events, explicitly MODELED availability timestamps."""
import argparse
from collections import Counter,defaultdict
import csv
from datetime import datetime,timedelta,timezone
from decimal import Decimal,InvalidOperation,ROUND_HALF_EVEN
import hashlib
import json
from pathlib import Path
import platform
import time
from .store import Store,ContractError,timestamp,encode,sha

SOURCE_SHA256='a2f79bbdd4463df6db8a3f5a50b9c980ae8f645a370bf5e2c0d6097f9e817b05'
SOURCE_URL='https://archive.ics.uci.edu/static/public/352/data.csv'
FEATURES=['cumulative_net_pence','cumulative_lines']
FIELDS={'InvoiceNo','StockCode','Description','Quantity','InvoiceDate','UnitPrice','CustomerID','Country'}


def file_sha(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1<<20),b''):h.update(block)
    return h.hexdigest()


def prepare(path,expected_sha=SOURCE_SHA256):
    digest=file_sha(path)
    if expected_sha is not None and digest!=expected_sha:raise ContractError('retail source checksum mismatch')
    daily=defaultdict(lambda:[Decimal(0),0]);reasons=Counter();raw=0
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        if set(reader.fieldnames or [])!=FIELDS:raise ContractError('unexpected source columns')
        for row in reader:
            raw+=1;reason=None
            try:
                customer=row['CustomerID'].strip();q=Decimal(row['Quantity']);p=Decimal(row['UnitPrice'])
                date=datetime.strptime(row['InvoiceDate'],'%m/%d/%Y %H:%M')
                if not customer:reason='missing_customer'
                elif not q.is_finite() or q!=q.to_integral_value() or q==0 or abs(q)>1_000_000:reason='invalid_quantity'
                elif not p.is_finite() or p<=0 or p>1_000_000:reason='invalid_price'
            except (InvalidOperation,ValueError,TypeError):reason='invalid_numeric_or_date'
            if reason:reasons[reason]+=1;continue
            # Pseudonymization for local joins, not irreversible anonymization.
            entity=hashlib.sha256(('uci352:'+customer).encode()).hexdigest()[:24]
            key=(entity,date.date().isoformat());daily[key][0]+=q*p;daily[key][1]+=1
    by_customer=defaultdict(list)
    for (entity,day),(net,lines) in daily.items():by_customer[entity].append((day,net,lines))
    observations=[];labels=[];reference=defaultdict(list);delayed=0
    for entity,days in sorted(by_customer.items()):
        running=Decimal(0);line_total=0
        for day,net,lines in sorted(days):
            running+=net;line_total+=lines
            # Source has naive wall times. UTC is a MODELING CONVENTION, not
            # a claim about UK timestamps or historical serving availability.
            end=datetime.fromisoformat(day).replace(tzinfo=timezone.utc)+timedelta(days=1)
            oid=entity+':'+day
            delay_hours=72 if int(sha(oid)[:8],16)%10==0 else 1
            delayed+=delay_hours==72
            available=end+timedelta(hours=delay_hours)
            values={'cumulative_net_pence':int((running*100).quantize(Decimal(1),rounding=ROUND_HALF_EVEN)),'cumulative_lines':line_total}
            for feature,value in values.items():
                obs=dict(observation_id=oid+':'+feature,entity=entity,feature=feature,event_time=end.isoformat(),available_time=available.isoformat(),value=value,key='retail:'+digest+':'+oid+':'+feature)
                observations.append(obs);reference[entity,feature].append((timestamp(obs['event_time']),timestamp(obs['available_time']),value))
            # Prediction midday after the day closed. No future outcome attached.
            labels.append(dict(id=oid,entity=entity,as_of=(end+timedelta(hours=12)).isoformat()))
    quality=dict(source_sha256=digest,raw_lines=raw,accepted_lines=raw-sum(reasons.values()),quarantined_lines=sum(reasons.values()),quarantine_reasons=dict(reasons),customers=len(by_customer),customer_days=len(daily),modeled_72h_delay_days=delayed,observations=len(observations))
    return observations,labels,reference,quality


def run(path,db_path,*,label_limit=2000,expected_sha=SOURCE_SHA256,report_path=None):
    if type(label_limit) is not int or not 1<=label_limit<=10000:raise ContractError('label_limit must be 1..10000')
    started=time.monotonic();observations,labels,reference,quality=prepare(path,expected_sha)
    prepare_seconds=time.monotonic()-started
    # Stable hash selection, not chronological first-N cherry picking.
    labels=sorted(sorted(labels,key=lambda row:sha(row['id']))[:label_limit],key=lambda row:row['id'])
    if not labels:raise ContractError('no eligible labels')
    s=Store(db_path)
    from .store import db
    with db(s.path) as c:
        old=c.execute('SELECT request_key FROM revisions').fetchall()
        prefix='retail:'+quality['source_sha256']+':'
        if any(not r[0].startswith(prefix) for r in old):raise ContractError('database contains another workload; use fresh path')
        before=c.execute('SELECT coalesce(max(seq),0) FROM revisions').fetchone()[0]
    start=time.monotonic()
    for obs in observations:s.append(**obs)
    ingest_seconds=time.monotonic()-start
    start=time.monotonic();build=s.materialize(labels,FEATURES,ttl_seconds=7*86400);build_seconds=time.monotonic()-start
    ttl=7*86400*1000000;matches=0;naive_differences=0;parity=0
    for row in build['rows']:
        asof=timestamp(row['as_of'])
        for feature in FEATURES:
            history=reference[row['entity'],feature]
            eligible=[r for r in history if r[0]<=asof and r[1]<=asof]
            best=max(eligible,key=lambda r:r[0]) if eligible else None
            expected=best[2] if best and asof-best[0]<=ttl else None
            if row['features'][feature]['value']!=expected:raise RuntimeError('independent reference mismatch')
            matches+=1
            naive=max((r for r in history if r[0]<=asof),default=None,key=lambda r:r[0])
            naive_value=naive[2] if naive and asof-naive[0]<=ttl else None
            naive_differences+=naive_value!=expected
    # Single-request parity on a deterministic 20-row subset, not all online rows.
    for label,row in zip(labels[:20],build['rows'][:20]):
        online=s.online(label['entity'],FEATURES,at=label['as_of'],ttl_seconds=7*86400)
        if online['rows'][0]['features']!=row['features']:raise RuntimeError('online/offline mismatch')
        parity+=1
    frozen=s.materialize(labels,FEATURES,ttl_seconds=7*86400,snapshot=build['manifest']['snapshot'])
    if frozen!=build:raise RuntimeError('frozen build changed')
    report=dict(scope='real public retail events with explicitly simulated serving delays; no observed online availability or predictive accuracy',dataset=quality,label_selection='lowest SHA256(label ID), then canonical ID order',labels=len(labels),feature_cells=matches,independent_reference_matches=matches,naive_event_only_differences=naive_differences,parity_requests=parity,frozen_build_equal=True,new_revisions=build['manifest']['snapshot']-before,manifest=build['manifest'],timing_seconds=dict(prepare=round(prepare_seconds,3),ingest=round(ingest_seconds,3),materialize=round(build_seconds,3),total=round(time.monotonic()-started,3)),environment=dict(python=platform.python_version(),sqlite=__import__('sqlite3').sqlite_version),attribution='Chen, D. (2015). Online Retail. UCI. DOI10.24432/C5BW33. CC BY4.0; customer-day cumulative features and modeled delays adapted here.')
    if report_path:Path(report_path).write_text(json.dumps(report,indent=2)+'\n')
    return build,report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--csv',required=True);p.add_argument('--db',required=True);p.add_argument('--report',required=True);p.add_argument('--label-limit',type=int,default=2000)
    a=p.parse_args();_,report=run(a.csv,a.db,label_limit=a.label_limit,report_path=a.report);print(json.dumps(report,indent=2))
