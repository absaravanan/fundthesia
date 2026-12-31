#!/usr/bin/env python3
"""Check or run the explicitly selected local investment pilot (no migrations)."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError

ROOT = Path(__file__).resolve().parent.parent


def configuration(expected):
    raw = os.environ.get('DATABASE_URL')
    if not raw:
        raise ValueError('DATABASE_URL must explicitly select the local pilot database')
    url = make_url(raw)
    if url.get_backend_name() != 'postgresql' or url.host not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('A local PostgreSQL database is required')
    if not expected or url.database != expected or expected == 'frontier' or url.query:
        raise ValueError('The expected pilot database must match DATABASE_URL and differ from the default database')
    stores = []
    for name in ('BLOB_DIR', 'DATA_ROOT'):
        value = os.environ.get(name)
        if not value or not Path(value).is_absolute() or not Path(value).is_dir():
            raise ValueError(f'{name} must explicitly select an existing absolute local directory')
        stores.append(Path(value).resolve())
    if stores[0] == stores[1] or any(str(p) in ('/', str(ROOT), str(ROOT / 'data')) for p in stores):
        raise ValueError('Select separate pilot storage directories')
    if os.environ.get('BLOB_BACKEND', 'local') != 'local' or os.environ.get('S3_ENDPOINT'):
        raise ValueError('This launcher supports local pilot storage only')
    if os.environ.get('JOBS_DATABASE_URL') and make_url(os.environ['JOBS_DATABASE_URL']) != url:
        raise ValueError('A separate job database is unsupported by this launcher')
    queue = os.environ.get('INVESTMENT_LOCAL_QUEUE', 'investment-local-' + hashlib.sha256(expected.encode()).hexdigest()[:12])
    if not re.fullmatch(r'investment-local-[a-z0-9_-]{1,60}', queue):
        raise ValueError('INVESTMENT_LOCAL_QUEUE must use the investment-local- prefix and a simple identifier')
    if not (ROOT / 'ui/node_modules/.bin/vite').exists():
        raise ValueError('Install the existing UI dependencies before starting the pilot')
    llm_mode = os.environ.get('LLM_MODE', 'cache_only')
    if llm_mode not in ('cache_only', 'live'):
        raise ValueError('LLM_MODE must be cache_only or live')
    if llm_mode == 'live' and not os.environ.get('OPENROUTER_API_KEY'):
        raise ValueError('Live agent execution requires the configured model provider credential')
    env = dict(os.environ)
    env.update(DATABASE_URL=raw, JOBS_DATABASE_URL=raw, JOBS_IN_MEMORY='0', INTERACTIVE_QUEUE=queue,
        LLM_MODE=llm_mode, BLOB_BACKEND='local', BOOTSTRAP_ON_START='0', WORKER_MIGRATE='0')
    return url, env, queue


def check_database(url):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    config = Config(str(ROOT / 'backend/alembic.ini'))
    config.set_main_option('script_location', str(ROOT / 'backend/alembic'))
    expected_heads = set(ScriptDirectory.from_config(config).get_heads())
    if url.drivername == 'postgresql':
        url = url.set(drivername='postgresql+psycopg')
    engine = create_engine(url, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as db:
            if db.scalar(text('select current_database()')) != url.database:
                raise ValueError('Connected database identity differs from the selected pilot')
            heads = set(db.scalars(text('select version_num from alembic_version')))
            if heads != expected_heads:
                raise ValueError('Pilot migrations do not match this checkout; back up and migrate explicitly first')
            if not db.scalar(text("select to_regclass('public.procrastinate_jobs') is not null")):
                raise ValueError('The selected database has no PostgreSQL job queue schema')
    finally:
        engine.dispose()
    return ', '.join(sorted(heads))


def available(port):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(('127.0.0.1', port))
        except OSError:
            raise ValueError(f'Local port {port} is already occupied; this launcher never replaces an existing process') from None


async def worker(queue):
    # Register native background and explicitly requested schedule executions.
    # The periodic scheduler module is deliberately not loaded.
    sys.path.insert(0, str(ROOT / 'backend'))
    import db.all_models  # noqa: F401
    from infra.jobs.app import app
    app.import_paths = []
    import infra.scheduler.tasks  # noqa: F401
    from services.background import runner  # noqa: F401
    if app.periodic_registry.periodic_tasks:
        raise RuntimeError('The pilot worker unexpectedly registered periodic tasks')
    async with app.open_async():
        await app.run_worker_async(queues=[queue], concurrency=2, name='investment-local',
            install_signal_handlers=True, shutdown_graceful_timeout=30)


def healthy(url):
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return response.status == 200
    except OSError:
        return False


def serve(args, env, queue):
    available(args.api_port)
    available(args.ui_port)
    env['API_URL'] = f'http://127.0.0.1:{args.api_port}'
    env['CORS_ORIGINS'] = f'http://127.0.0.1:{args.ui_port},http://localhost:{args.ui_port}'
    children = []
    stopping = False

    def stop(_sig=None, _frame=None):
        nonlocal stopping
        stopping = True

    previous = {s: signal.signal(s, stop) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        commands = [
            ('API', [sys.executable, '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', str(args.api_port)], ROOT / 'backend'),
            ('worker', [sys.executable, str(Path(__file__).resolve()), '--expected-database', args.expected_database, 'worker'], ROOT),
            ('UI', ['npm', 'run', 'dev', '--', '--host', '127.0.0.1', '--port', str(args.ui_port), '--strictPort'], ROOT / 'ui'),
        ]
        for name, command, cwd in commands:
            children.append((name, subprocess.Popen(command, cwd=cwd, env=env, start_new_session=True)))
        deadline = time.monotonic() + 45
        announced = False
        while not stopping:
            for name, process in children:
                if process.poll() is not None:
                    raise RuntimeError(f'{name} exited; stopping this launcher’s remaining processes')
            if not announced:
                if healthy(f'http://127.0.0.1:{args.api_port}/health') and healthy(f'http://127.0.0.1:{args.ui_port}'):
                    print(f'Pilot ready: http://127.0.0.1:{args.ui_port}/w/frontier/intel', flush=True)
                    print(f'Durable interactive queue: {queue}. Scheduled ingestion/delivery is not started.', flush=True)
                    announced = True
                elif time.monotonic() >= deadline:
                    raise RuntimeError('Pilot startup health checks did not pass')
            time.sleep(.25)
    finally:
        for _, process in reversed(children):
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 35
        for _, process in children:
            try:
                process.wait(timeout=max(.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                # Only the new process group created by this launcher is stopped.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def port(value):
    number = int(value)
    if not 1024 <= number <= 65535:
        raise argparse.ArgumentTypeError("Use a local port from 1024 to 65535")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-database', required=True)
    parser.add_argument('--api-port', type=port, default=8010, metavar='PORT')
    parser.add_argument('--ui-port', type=port, default=5186, metavar='PORT')
    parser.add_argument('action', choices=['check', 'start', 'worker'])
    args = parser.parse_args()
    try:
        url, env, queue = configuration(args.expected_database)
        head = check_database(url)
        if args.action == 'check':
            print(f'Pilot preflight passed: database={args.expected_database}; migration={head}; queue={queue}')
            return
        if args.api_port == args.ui_port:
            raise ValueError('API and UI ports must differ')
        if args.action == 'worker':
            os.environ.update(env)
            asyncio.run(worker(queue))
        else:
            serve(args, env, queue)
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1) from None
    except (SQLAlchemyError, OSError):
        # Connection failures can contain credentials or private database details.
        print('Pilot startup failed; no migration or data cleanup was attempted.', file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
