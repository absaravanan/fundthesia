"""Import a hash-bound AI proxy study or code audit without altering human studies."""
import argparse
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
from db.base import SessionLocal
from services.auth.service import workspace_service
from services.evals.supplemental import import_study, load_study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--file', required=True, type=Path)
    parser.add_argument('--workspace', required=True)
    parser.add_argument('--source-workspace', required=True)
    args = parser.parse_args()
    payload = load_study(args.file, root=ROOT, source_workspace=args.source_workspace)
    with workspace_service(args.workspace), SessionLocal() as db:
        row, created = import_study(db, payload)
        db.commit()
        print(json.dumps({'id': row.id, 'created': created, 'kind': row.level, 'workspace': args.workspace}))


if __name__ == '__main__':
    main()
