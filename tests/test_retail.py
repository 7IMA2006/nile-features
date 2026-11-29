import csv
import pytest
from nile_features.retail import prepare,run
from nile_features.store import ContractError


def fixture(path):
    with path.open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['InvoiceNo','StockCode','Description','Quantity','InvoiceDate','UnitPrice','CustomerID','Country'])
        w.writerows([['1','x','demo',2,'12/1/2010 8:26','1.25','1','UK'],['C2','x','demo',-1,'12/2/2010 8:26','1.25','1','UK'],['3','x','demo',1,'12/2/2010 8:26','NaN','2','UK'],['4','x','demo',1,'12/2/2010 8:26','1.25','','UK']])


def test_retail_features_keep_returns_and_quarantine_missing(tmp_path):
    path=tmp_path/'r.csv';fixture(path);obs,labels,ref,q=prepare(path,None)
    assert q['raw_lines']==4 and q['accepted_lines']==2 and q['quarantined_lines']==2
    assert q['customer_days']==2
    values=[o['value'] for o in obs if o['feature']=='cumulative_net_pence']
    assert values==[250,125]
    assert all(o['available_time']>=o['event_time'] for o in obs)
    with pytest.raises(ContractError):prepare(path,'bad')


def test_full_small_retail_restart_and_reference(tmp_path):
    path=tmp_path/'r.csv';fixture(path)
    first,report=run(path,tmp_path/'f.db',expected_sha=None)
    again,restart=run(path,tmp_path/'f.db',expected_sha=None)
    assert report['new_revisions']==4 and restart['new_revisions']==0
    assert first==again and report['independent_reference_matches']==4
