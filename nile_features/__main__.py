"""Local CLI: explicit inputs, no remote service or model required."""
import argparse
import json
from pathlib import Path
from .store import Store


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--db',required=True)
    sub=p.add_subparsers(dest='command',required=True)
    append=sub.add_parser('append');append.add_argument('input',help='JSON array of complete revision requests; each row commits independently')
    build=sub.add_parser('build');build.add_argument('labels');build.add_argument('--features',nargs='+',required=True);build.add_argument('--ttl-seconds',type=int,required=True);build.add_argument('--snapshot',type=int);build.add_argument('--output',required=True)
    args=p.parse_args();s=Store(args.db)
    if args.command=='append':
        rows=json.loads(Path(args.input).read_text())
        if not isinstance(rows,list) or len(rows)>10000:p.error('input must be an array with <=10000 rows')
        for row in rows:print(json.dumps({'sequence':s.append(**row)}))
    else:
        result=s.materialize(json.loads(Path(args.labels).read_text()),args.features,ttl_seconds=args.ttl_seconds,snapshot=args.snapshot)
        path=Path(args.output)
        # Refuse overwrite of a prior training artifact. A complete output is
        # only valid after successful exit and JSON/hash verification.
        with path.open('x') as f:json.dump(result,f,indent=2,allow_nan=False)
        print(json.dumps(result['manifest'],sort_keys=True))

if __name__=='__main__':main()
