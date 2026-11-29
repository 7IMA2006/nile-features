import json
import subprocess
import sys
import pytest
from nile_features.store import Store,ContractError,db


def test_cli_build_and_no_overwrite(tmp_path):
    source=tmp_path/'rows.json';labels=tmp_path/'labels.json';output=tmp_path/'training.json'
    source.write_text(json.dumps([dict(observation_id='o',entity='e',feature='f',event_time='2026-01-01T00:00:00Z',available_time='2026-01-01T00:01:00Z',value=1,key='r')]))
    labels.write_text(json.dumps([dict(id='l',entity='e',as_of='2026-01-01T01:00:00Z')]))
    base=[sys.executable,'-m','nile_features','--db',str(tmp_path/'f.db')]
    assert subprocess.run(base+['append',str(source)],capture_output=True,timeout=10).returncode==0
    command=base+['build',str(labels),'--features','f','--ttl-seconds','86400','--output',str(output)]
    assert subprocess.run(command,capture_output=True,timeout=10).returncode==0
    before=output.read_bytes()
    assert json.loads(before)['rows'][0]['features']['f']['value']==1
    assert subprocess.run(command,capture_output=True,timeout=10).returncode!=0
    assert output.read_bytes()==before


def test_manifest_detects_same_highwater_content_change(tmp_path):
    s=Store(tmp_path/'f.db');s.append('o','e','f','2026-01-01T00:00:00Z','2026-01-01T00:00:00Z',value=1,key='a')
    labels=[dict(id='l',entity='e',as_of='2026-01-01T01:00:00Z')]
    before=s.materialize(labels,['f'],ttl_seconds=86400)
    with db(s.path,True) as c:c.execute('UPDATE revisions SET value=99')
    after=s.materialize(labels,['f'],ttl_seconds=86400)
    assert before['manifest']['snapshot']==after['manifest']['snapshot']
    assert before['manifest']['input_sha256']!=after['manifest']['input_sha256']
    assert before['manifest']['output_sha256']!=after['manifest']['output_sha256']


def test_unknown_schema_and_unrelated_database_rejected(tmp_path):
    path=tmp_path/'f.db';s=Store(path)
    with db(path,True) as c:c.execute('UPDATE feature_metadata SET schema_version=2')
    with pytest.raises(ContractError):Store(path)
    other=tmp_path/'other.db'
    with db(other,True) as c:c.execute('CREATE TABLE unrelated(x)')
    with pytest.raises(ContractError):Store(other)
