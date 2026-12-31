"""Import a verified recorded AI pilot into its explicitly selected workspace."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from db.base import SessionLocal
from services.auth.service import workspace_service
from services.evals.frozen_pilot import import_bundle, load_bundle, load_engineering_receipts, import_related_records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=ROOT / 'eval')
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--source-workspace', required=True)
    parser.add_argument('--owner', default='admin')
    args = parser.parse_args()
    payload = load_bundle(args.directory, source_workspace=args.source_workspace)
    receipts = load_engineering_receipts(args.directory)
    with workspace_service(args.workspace), SessionLocal() as db:
        row, created = import_bundle(db, payload, owner_id=args.owner)
        related = import_related_records(db, payload, receipts, owner_id=args.owner)
        db.commit()
        print(json.dumps({'id': row.id, 'created': created, 'workspace': args.workspace, 'items': len(payload['items']), 'fingerprint': row.fingerprint, **related}))


if __name__ == '__main__':
    main()
