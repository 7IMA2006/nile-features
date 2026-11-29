"""Training artifact integrity and no-clobber atomic local publication."""
import json
import os
from pathlib import Path
import tempfile
from .store import ContractError,encode,sha


def verify(build):
    if not isinstance(build,dict) or set(build)!={'manifest','rows'}:raise ContractError('artifact schema mismatch')
    manifest=build['manifest'];rows=build['rows']
    if not isinstance(manifest,dict) or manifest.get('schema')!=1 or not isinstance(rows,list):raise ContractError('artifact schema mismatch')
    if manifest.get('rows')!=len(rows) or manifest.get('output_sha256')!=sha(encode(rows)):raise ContractError('artifact output checksum/count mismatch')
    return dict(rows=len(rows),snapshot=manifest['snapshot'],output_sha256=manifest['output_sha256'],scope='internal checksum only, not authenticated provenance or source replay')


def publish(build,path):
    verify(build);dest=Path(path);dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.features-',dir=dest.parent)
    try:
        with os.fdopen(fd,'w') as f:
            f.write(json.dumps(build,indent=2,allow_nan=False)+'\n');f.flush();os.fsync(f.fileno())
        # No overwrite race; same-filesystem link publishes complete bytes.
        os.link(tmp,dest)
    finally:Path(tmp).unlink(missing_ok=True)
    return dest

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('artifact');a=p.parse_args()
    print(json.dumps(verify(json.loads(Path(a.artifact).read_text())),indent=2))
