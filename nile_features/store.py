"""Bitemporal numeric-feature laboratory backed by append-only SQLite records."""
from contextlib import contextmanager, closing
from datetime import datetime,timezone,timedelta
import hashlib
import json
import math
from pathlib import Path
import sqlite3

EPOCH=datetime(1970,1,1,tzinfo=timezone.utc)

class ContractError(ValueError):pass


def timestamp(value):
    if not isinstance(value,str):raise ContractError('timestamp must be ISO8601 with explicit timezone')
    try:dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError as exc:raise ContractError('invalid timestamp') from exc
    if dt.tzinfo is None or dt.utcoffset() is None:raise ContractError('timezone required')
    try:delta=dt.astimezone(timezone.utc)-EPOCH
    except (OverflowError,ValueError) as exc:raise ContractError('timestamp outside supported UTC range') from exc
    return delta.days*86400000000+delta.seconds*1000000+delta.microseconds


def time_text(us):return (EPOCH+timedelta(microseconds=us)).isoformat()


def identifier(value):
    if not isinstance(value,str) or not value.strip() or len(value)>200:raise ContractError('identifier must have 1..200 nonblank characters')
    return value


def encode(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)
def sha(value):return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def db(path,write=False):
    c=sqlite3.connect(str(path),timeout=5,isolation_level=None)
    c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA synchronous=FULL')
    try:
        c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield c
        c.execute('COMMIT')
    except BaseException:
        if c.in_transaction:c.execute('ROLLBACK')
        raise
    finally:c.close()


class Store:
    def __init__(self,path):
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
        with db(path,True) as c:
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables and 'feature_metadata' not in tables:raise ContractError('refusing unrelated database')
            c.execute('CREATE TABLE IF NOT EXISTS feature_metadata(schema_version INTEGER NOT NULL)')
            row=c.execute('SELECT schema_version FROM feature_metadata').fetchone()
            if row and row[0]!=1:raise ContractError('unsupported database schema')
            if not row:c.execute('INSERT INTO feature_metadata VALUES(1)')
            c.execute('CREATE TABLE IF NOT EXISTS observations(id TEXT PRIMARY KEY,entity TEXT NOT NULL,feature TEXT NOT NULL,event_us INTEGER NOT NULL,UNIQUE(entity,feature,event_us))')
            c.execute('''CREATE TABLE IF NOT EXISTS revisions(seq INTEGER PRIMARY KEY AUTOINCREMENT,observation_id TEXT NOT NULL REFERENCES observations(id),revision INTEGER NOT NULL,available_us INTEGER NOT NULL,value REAL,deleted INTEGER NOT NULL,request_key TEXT UNIQUE NOT NULL,intent_sha256 TEXT NOT NULL,UNIQUE(observation_id,revision))''')
            c.execute('CREATE INDEX IF NOT EXISTS lookup_entity ON observations(entity,feature,event_us)')

    def append(self,observation_id,entity,feature,event_time,available_time,*,value=None,deleted=False,key,hook=lambda:None):
        for x in [observation_id,entity,feature,key]:identifier(x)
        event=timestamp(event_time);available=timestamp(available_time)
        if available<event:raise ContractError('available_time cannot precede event_time')
        if type(deleted) is not bool:raise ContractError('deleted must be bool')
        if deleted:
            if value is not None:raise ContractError('tombstone cannot carry value')
        elif type(value) not in (int,float) or abs(value)>1e15 or not math.isfinite(value):
            raise ContractError('value must be finite numeric scalar with absolute value <=10^15')
        intent=sha(encode([observation_id,entity,feature,event,available,value,deleted]))
        with db(self.path,True) as c:
            request=c.execute('SELECT seq,intent_sha256 FROM revisions WHERE request_key=?',(key,)).fetchone()
            if request:
                if request['intent_sha256']!=intent:raise ContractError('request key conflict')
                return request['seq']
            old=c.execute('SELECT * FROM observations WHERE id=?',(observation_id,)).fetchone()
            if old and tuple(old)!=(observation_id,entity,feature,event):raise ContractError('observation identity/event time is immutable')
            if not old:
                try:c.execute('INSERT INTO observations VALUES(?,?,?,?)',(observation_id,entity,feature,event))
                except sqlite3.IntegrityError as exc:raise ContractError('ambiguous same-time observation: revise existing ID') from exc
            previous=c.execute('SELECT revision,available_us FROM revisions WHERE observation_id=? ORDER BY revision DESC LIMIT 1',(observation_id,)).fetchone()
            if previous and available<=previous['available_us']:raise ContractError('correction availability must strictly increase')
            revision=previous['revision']+1 if previous else 1
            seq=c.execute('INSERT INTO revisions(observation_id,revision,available_us,value,deleted,request_key,intent_sha256) VALUES(?,?,?,?,?,?,?)',(observation_id,revision,available,value,int(deleted),key,intent)).lastrowid
            hook()
            return seq

    @staticmethod
    def _resolve(c,entity,feature,asof,known,ttl_us,snapshot):
        row=c.execute('''WITH eligible AS (
            SELECT o.id,o.event_us,r.value,r.deleted,r.available_us,r.seq,r.revision,
              row_number() OVER(PARTITION BY o.id ORDER BY r.revision DESC) revision_rank
            FROM observations o JOIN revisions r ON r.observation_id=o.id
            WHERE o.entity=? AND o.feature=? AND o.event_us<=? AND r.available_us<=? AND r.seq<=?
        ) SELECT * FROM eligible WHERE revision_rank=1 AND deleted=0
          ORDER BY event_us DESC LIMIT 1''',(entity,feature,asof,known,snapshot)).fetchone()
        if row is None:return {'value':None,'reason':'not_available'}
        provenance=dict(observation_id=row['id'],revision=row['revision'],sequence=row['seq'],event_time=time_text(row['event_us']),available_time=time_text(row['available_us']))
        if asof-row['event_us']>ttl_us:return dict(value=None,reason='expired',**provenance)
        return dict(value=row['value'],reason='found',**provenance)

    def materialize(self,labels,features,*,ttl_seconds,snapshot=None):
        if type(ttl_seconds) is not int or not 0<=ttl_seconds<=315360000:raise ContractError('TTL must be integer seconds 0..315360000')
        if not isinstance(labels,list) or not labels or len(labels)>10000:raise ContractError('labels must contain 1..10000 rows')
        if not isinstance(features,list) or not 1<=len(features)<=100:raise ContractError('features must have 1..100 unique names')
        for f in features:identifier(f)
        if len(set(features))!=len(features):raise ContractError('features must be unique')
        parsed=[];ids=set()
        for label in labels:
            if not isinstance(label,dict) or not {'id','entity','as_of'}<=set(label) or set(label)-{'id','entity','as_of','known_at'}:raise ContractError('label requires id/entity/as_of, optional known_at only; outcomes belong outside feature input')
            lid=identifier(label['id']);entity=identifier(label['entity'])
            if lid in ids:raise ContractError('duplicate label ID')
            ids.add(lid);asof=timestamp(label['as_of']);known=timestamp(label.get('known_at',label['as_of']))
            if known>asof:raise ContractError('known_at after prediction time would leak future availability')
            parsed.append((lid,entity,asof,known))
        with db(self.path) as c:
            high=c.execute('SELECT coalesce(max(seq),0) FROM revisions').fetchone()[0]
            if snapshot is None:snapshot=high
            if type(snapshot) is not int or not 0<=snapshot<=high:raise ContractError('snapshot must be a valid ingestion highwater')
            rows=[{'id':lid,'entity':entity,'as_of':time_text(asof),'known_at':time_text(known),'features':{f:self._resolve(c,entity,f,asof,known,ttl_seconds*1000000,snapshot) for f in features}} for lid,entity,asof,known in parsed]
            # Canonical input snapshot digest is O(n), deliberately not a scalable catalog.
            records=[list(r) for r in c.execute('SELECT o.id,o.entity,o.feature,o.event_us,r.seq,r.revision,r.available_us,r.value,r.deleted,r.request_key,r.intent_sha256 FROM observations o JOIN revisions r ON r.observation_id=o.id WHERE r.seq<=? ORDER BY r.seq',(snapshot,))]
            manifest=dict(schema=1,snapshot=snapshot,ttl_seconds=ttl_seconds,features=features,input_sha256=sha(encode(records)),labels_sha256=sha(encode(parsed)),output_sha256=sha(encode(rows)),rows=len(rows))
        return {'manifest':manifest,'rows':rows}

    def online(self,entity,features,*,at,ttl_seconds):
        # Explicit request time, not wall clock; same policy/resolver as training.
        return self.materialize([{'id':'online','entity':entity,'as_of':at}],features,ttl_seconds=ttl_seconds)
