"""Inspect or explicitly generate one retained fund implication using the active pack.

Reads are model-free. --generate uses the configured gateway mode and budgets.
"""
import argparse
import asyncio
import json

from db.auth_models import User
from db.base import SessionLocal
from db.types import now
from infra.workspace import WorkspaceAuthority, workspace_scope
from services.auth import Principal, workspace_principal
from services.investments import fund_relevance, llm_relevance


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', default='frontier')
    parser.add_argument('--user', required=True)
    parser.add_argument('--fund', required=True)
    parser.add_argument('--finding', required=True)
    parser.add_argument('--snapshot')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--inspect', action='store_true', help='Print exact eligible model context without a model call')
    mode.add_argument('--generate', action='store_true', help='Explicitly call the configured model and retain its assessment')
    args = parser.parse_args()
    with workspace_scope(args.workspace, args.user):
        with SessionLocal() as db:
            user = db.get(User, args.user)
            if user is None:
                raise ValueError('User does not exist')
            principal = workspace_principal(db, Principal(user.user_id, user.role, tuple(user.audiences), user.read_only), args.workspace)
        with workspace_scope(args.workspace, args.user, authority=WorkspaceAuthority.for_principal(principal)):
            if args.generate:
                result = asyncio.run(llm_relevance.generate(args.fund, args.finding, principal, snapshot_id=args.snapshot))
            else:
                with SessionLocal() as db:
                    ctx = fund_relevance.context(db, args.fund, now(), snapshot_id=args.snapshot, shared=True)
                    if args.inspect:
                        result = llm_relevance.inputs(db, args.finding, ctx)[0]
                    else:
                        result = llm_relevance.retained(db, args.finding, ctx)
    print(json.dumps(result, indent=2, default=str))


if __name__ == '__main__':
    main()
