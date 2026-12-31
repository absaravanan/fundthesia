#!/usr/bin/env python3
"""Explicit local PostgreSQL + file-store backup and isolated restore rehearsal.

Requires SQLAlchemy and the database driver from the backend environment. URLs
are read only from DATABASE_URL (create) / RESTORE_DATABASE_URL (restore). This
command never creates/drops databases, cleans a target, or starts application jobs.
Only local file stores are supported; S3 needs a separate versioned-object backup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

FORMAT = 'investment-backup/v1'
RELATIONS = """SELECT n.nspname, c.relname, c.relkind FROM pg_class c
JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname NOT IN ('pg_catalog','information_schema')
AND n.nspname NOT LIKE 'pg_toast%' AND n.nspname NOT LIKE 'pg_temp_%'
AND c.relkind IN ('r','p','m','S','v','f') ORDER BY 1,2"""


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')


def database(env_name):
    value = os.environ.get(env_name)
    if not value:
        raise ValueError(f'{env_name} must explicitly name a database')
    url = make_url(value)
    if url.get_backend_name() != 'postgresql' or not url.database or not url.host or not url.username:
        raise ValueError('Explicit PostgreSQL host, user and database are required')
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,62}', url.database):
        raise ValueError('Use a simple database name; connection-string database names are unsupported')
    if url.query:
        raise ValueError('URL query options are unsupported; use PostgreSQL environment settings')
    if url.drivername == 'postgresql':
        url = url.set(drivername='postgresql+psycopg')
    return url, create_engine(url, connect_args={'options': '-c timezone=UTC'})


def pg_env(url):
    env = dict(os.environ)
    # Do not inherit service/connection selectors that could redirect the target.
    for key in ('PGSERVICE', 'PGSERVICEFILE', 'PGDATABASE', 'PGHOST', 'PGHOSTADDR', 'PGPORT', 'PGUSER', 'PGPASSWORD', 'PGOPTIONS'):
        env.pop(key, None)
    for name, value in (('PGHOST', url.host), ('PGPORT', url.port), ('PGUSER', url.username),
                        ('PGPASSWORD', url.password), ('PGDATABASE', url.database)):
        if value is not None:
            env[name] = str(value)
    return env


def pg(command, url):
    result = subprocess.run(command, env=pg_env(url), capture_output=True, check=False)
    if result.returncode:
        # Database errors may include private row contents. Never emit raw stderr.
        raise RuntimeError(f'{Path(command[0]).name} failed (exit {result.returncode}); no successful manifest written')


def tool_major(executable):
    result = subprocess.run([executable, '--version'], capture_output=True, text=True, check=True)
    match = re.search(r'PostgreSQL\) (\d+)\.', result.stdout)
    if not match:
        raise ValueError('Cannot identify PostgreSQL tool version')
    return int(match[1])


def assert_database(connection, expected):
    actual = connection.execute(text('select current_database()')).scalar_one()
    if actual != expected:
        raise ValueError('Connected database does not match --expected-database')
    return actual


def fingerprints(connection):
    quote = connection.dialect.identifier_preparer.quote_identifier
    result = {}
    for schema, name, kind in connection.execute(text(RELATIONS)).all():
        identifier = f'{quote(schema)}.{quote(name)}'
        if kind == 'f':
            raise ValueError('Foreign tables need an independent upstream backup')
        entry = {'schema': schema, 'name': name, 'kind': kind}
        if kind in ('r', 'p', 'm', 'S'):
            # log_cnt is PostgreSQL WAL bookkeeping, deliberately reset by
            # pg_restore/setval. Only logical sequence state must match.
            projection = 'last_value, is_called' if kind == 'S' else '*'
            h = hashlib.sha256()
            count = 0
            with connection.execute(text(
                f'SELECT to_jsonb(t)::text FROM (SELECT {projection} FROM {identifier}) t ORDER BY 1'
            ).execution_options(stream_results=True)) as rows:
                for row in rows:
                    h.update(row[0].encode())
                    h.update(b'\n')
                    count += 1
            entry.update(rows=count, sha256=h.hexdigest())
        if kind in ('v', 'm'):
            entry['definition'] = connection.execute(text('select pg_get_viewdef(cast(:name as regclass), true)'), {'name': identifier}).scalar_one()
        result[identifier] = entry
    return result


def safe_name(value):
    path = PurePosixPath(value)
    if not value or path.is_absolute() or '\\' in value or any(x in ('', '.', '..') for x in value.split('/')):
        raise ValueError('Unsafe archive path')
    return path


def archive(root, target):
    if root.is_symlink() or not root.is_dir():
        raise ValueError('File-store roots must be existing real directories')
    entries = {}
    with tarfile.open(target, 'w:gz') as output:
        for path in sorted(root.rglob('*')):
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise ValueError('Symlinks and special files are unsupported in file stores')
            name = path.relative_to(root).as_posix()
            safe_name(name)
            entries[name] = {'bytes': path.stat().st_size, 'sha256': digest(path)}
            info = tarfile.TarInfo(name)
            info.size = entries[name]['bytes']
            info.mode = 0o600
            with path.open('rb') as source:
                output.addfile(info, source)
    return {'archive': target.name, 'sha256': digest(target), 'files': entries}


def check_archive(path, entries, destination=None):
    seen = set()
    with tarfile.open(path, 'r:gz') as source:
        for member in source:
            name = member.name
            safe_name(name)
            if not member.isfile() or name in seen or name not in entries:
                raise ValueError('Unexpected, duplicate or non-regular archive member')
            expected = entries[name]
            if member.size != expected['bytes']:
                raise ValueError('Archived file size mismatch')
            seen.add(name)
            target = None
            if destination is not None:
                path_out = destination.joinpath(*PurePosixPath(name).parts)
                path_out.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                target = path_out.open('xb')
            h = hashlib.sha256()
            try:
                with source.extractfile(member) as content:
                    for chunk in iter(lambda: content.read(1024 * 1024), b''):
                        h.update(chunk)
                        if target:
                            target.write(chunk)
            finally:
                if target:
                    target.close()
            if h.hexdigest() != expected['sha256']:
                raise ValueError('Archived file checksum mismatch')
    if seen != entries.keys():
        raise ValueError('Missing archived file')


def verify(directory):
    manifest = json.loads((directory / 'manifest.json').read_text())
    if manifest.get('schema') != FORMAT or manifest.get('status') != 'complete':
        raise ValueError('Not a completed investment backup')
    if digest(directory / 'database.dump') != manifest['database_dump_sha256']:
        raise ValueError('Database dump checksum mismatch')
    if set(manifest['stores']) != {'blobs', 'files'}:
        raise ValueError('Expected both file stores')
    for name, store in manifest['stores'].items():
        if store['archive'] != f'{name}.tar.gz':
            raise ValueError('Unexpected archive name')
        path = directory / store['archive']
        if digest(path) != store['sha256']:
            raise ValueError('Archive checksum mismatch')
        check_archive(path, store['files'])
    return manifest


def create(args):
    if os.environ.get('BLOB_BACKEND', 'local') != 'local' or os.environ.get('S3_ENDPOINT'):
        raise ValueError('This command supports explicitly local file stores only')
    if not os.environ.get('BLOB_DIR') or not os.environ.get('DATA_ROOT'):
        raise ValueError('Explicit BLOB_DIR and DATA_ROOT are required')
    roots = {key: Path(os.environ[env]) for key, env in (('blobs', 'BLOB_DIR'), ('files', 'DATA_ROOT'))}
    if any(not root.is_absolute() for root in roots.values()):
        raise ValueError('Absolute BLOB_DIR and DATA_ROOT are required')
    for root in roots.values():
        if args.directory.resolve().is_relative_to(root.resolve()):
            raise ValueError('Backup output cannot be inside a source file store')
    url, engine = database('DATABASE_URL')
    with engine.connect().execution_options(isolation_level='REPEATABLE READ') as connection:
        connection.execute(text('SET TRANSACTION READ ONLY'))
        actual = assert_database(connection, args.expected_database)
        major = int(connection.execute(text('show server_version_num')).scalar_one()) // 10000
        if tool_major(args.pg_dump) != major:
            raise ValueError('Use pg_dump from the same major version as the source server')
        args.directory.mkdir(mode=0o700, parents=False, exist_ok=False)
        snapshot = connection.execute(text('select pg_export_snapshot()')).scalar_one()
        manifest = {'schema': FORMAT, 'status': 'complete', 'created_at': datetime.now(UTC).isoformat(),
                    'source_database': actual, 'dump_tool_major': major,
                    'server_version': connection.execute(text('show server_version')).scalar_one(),
                    'consistency': 'Database MVCC snapshot; filesystem and sequences require coordinated writer/retention quiescence',
                    'relations': fingerprints(connection)}
        pg([args.pg_dump, '--format=custom', '--no-owner', '--no-acl', f'--snapshot={snapshot}',
            '--file', str(args.directory / 'database.dump')], url)
        # Sequence values are not MVCC. Detect movement during the dump.
        after = fingerprints(connection)
        if after != manifest['relations']:
            raise ValueError('Relations/sequences changed during backup; retry with writers paused')
        manifest['database_dump_sha256'] = digest(args.directory / 'database.dump')
        manifest['stores'] = {name: archive(root, args.directory / f'{name}.tar.gz') for name, root in roots.items()}
        for store in manifest['stores'].values():
            check_archive(args.directory / store['archive'], store['files'])
        write_json(args.directory / 'manifest.json', manifest)
    print(json.dumps({'status': 'complete', 'directory': str(args.directory), 'relations': len(manifest['relations'])}))


def restore(args):
    manifest = verify(args.directory)
    url, engine = database('RESTORE_DATABASE_URL')
    if args.expected_database == manifest['source_database']:
        raise ValueError('Restore must use a different database name from the source')
    with engine.connect() as connection:
        assert_database(connection, args.expected_database)
        major = int(connection.execute(text('show server_version_num')).scalar_one()) // 10000
        if manifest['dump_tool_major'] != major or tool_major(args.pg_restore) != major:
            raise ValueError('Rehearsals require source, target and restore tool at the same major version')
        if connection.execute(text(RELATIONS)).first():
            raise ValueError('Restore target contains relations; refusing to overwrite')
    args.assets.mkdir(mode=0o700, parents=False, exist_ok=False)
    # Exactly one transaction, no --clean, no --create, no worker startup.
    pg([args.pg_restore, '--no-owner', '--no-acl', '--exit-on-error', '--single-transaction',
        '--dbname', url.database, str(args.directory / 'database.dump')], url)
    with engine.connect() as connection:
        assert_database(connection, args.expected_database)
        actual = fingerprints(connection)
        if actual != manifest['relations']:
            raise ValueError('Restored relation fingerprints differ; do not start the application')
        head = connection.execute(text('select version_num from alembic_version order by version_num')).scalars().all()
    for name, store in manifest['stores'].items():
        destination = args.assets / name
        destination.mkdir(mode=0o700)
        check_archive(args.directory / store['archive'], store['files'], destination)
    proof = {'schema': 'investment-restore/v1', 'status': 'verified', 'verified_at': datetime.now(UTC).isoformat(),
             'source_database': manifest['source_database'], 'target_database': args.expected_database,
             'backup_manifest_sha256': digest(args.directory / 'manifest.json'), 'migration_heads': head,
             'relations_checked': len(actual), 'rows_checked': sum(x.get('rows', 0) for x in actual.values()),
             'stores': {name: {'files': len(store['files']), 'bytes': sum(x['bytes'] for x in store['files'].values())}
                        for name, store in manifest['stores'].items()}, 'application_started': False}
    write_json(args.assets / 'restore-verification.json', proof)
    print(json.dumps(proof))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('create', 'verify', 'restore'):
        command = commands.add_parser(action)
        command.add_argument('--directory', type=Path, required=True)
        if action != 'verify':
            command.add_argument('--expected-database', required=True)
        if action == 'create':
            command.add_argument('--pg-dump', default='pg_dump')
        if action == 'restore':
            command.add_argument('--pg-restore', default='pg_restore')
            command.add_argument('--assets', type=Path, required=True)
    args = parser.parse_args()
    if not args.directory.is_absolute() or (args.action == 'restore' and not args.assets.is_absolute()):
        parser.error('Use absolute output paths')
    if args.action == 'create':
        create(args)
    elif args.action == 'restore':
        restore(args)
    else:
        result = verify(args.directory)
        print(json.dumps({'status': 'verified', 'relations': len(result['relations'])}))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, RuntimeError) as exc:
        raise SystemExit(str(exc)) from None
