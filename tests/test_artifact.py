import json
import pytest
from nile_features.artifact import publish,verify
from nile_features.store import Store,ContractError


def artifact(tmp_path):
    s=Store(tmp_path/'f.db')
    return s.materialize([dict(id='l',entity='e',as_of='2026-01-01T00:00:00Z')],['f'],ttl_seconds=1)


def test_publish_complete_verify_and_refuse_overwrite(tmp_path):
    build=artifact(tmp_path);dest=tmp_path/'training.json'
    publish(build,dest)
    assert verify(json.loads(dest.read_text()))['rows']==1
    before=dest.read_bytes()
    with pytest.raises(FileExistsError):publish(build,dest)
    assert dest.read_bytes()==before
    assert not list(tmp_path.glob('.features-*'))


def test_failed_publication_no_partial_or_leftover(tmp_path,monkeypatch):
    import nile_features.artifact as mod
    build=artifact(tmp_path)
    def fail(*a):raise OSError('injected link failure')
    monkeypatch.setattr(mod.os,'link',fail)
    with pytest.raises(OSError):publish(build,tmp_path/'out.json')
    assert not (tmp_path/'out.json').exists()
    assert not list(tmp_path.glob('.features-*'))


def test_tampered_output_detected(tmp_path):
    build=artifact(tmp_path);build['rows'][0]['entity']='changed'
    with pytest.raises(ContractError):verify(build)
