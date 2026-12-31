#!/usr/bin/env python3
"""Import applicable Ather service credentials without changing Frontier infrastructure.

Prints variable names only. Requires python-dotenv (included in backend dependencies).
"""
import argparse
import os
import re
from pathlib import Path

from dotenv import dotenv_values, set_key

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('source', type=Path)
args = parser.parse_args()
root = Path(__file__).resolve().parent.parent
source = dotenv_values(args.source)
target = root / '.env'
# Derive supported names from actual backend environment readers.
used = set()
for path in (root / 'backend').rglob('*.py'):
    if '.venv' in path.parts:
        continue
    code = path.read_text()
    used.update(re.findall(r'(?:getenv|environ.get|_env)\(\s*["\x27]([A-Z][A-Z0-9_]+)', code))
    used.update(re.findall(r'environ\[\s*["\x27]([A-Z][A-Z0-9_]+)', code))
# These belong to the Frontier deployment or encrypt existing Frontier data.
local = {'DATABASE_URL', 'ALEMBIC_DATABASE_URL', 'JOBS_DATABASE_URL', 'REDIS_URL',
         'JWT_SECRET_KEY', 'CONNECTOR_SECRETS_KEY', 'CORS_ORIGINS', 'GOOGLE_REDIRECT_URI',
         'PUBLIC_BASE_URL', 'LLM_MODE', 'DATA_ROOT', 'BLOB_DIR', 'PATH', 'TEST_DATABASE_URL',
         'PLATFORM_TEST_DATABASE_URL', 'BOOTSTRAP_ON_START'}
values = {k: v for k, v in source.items() if k in used - local and v}
for original, renamed in {'SMTP_HOST':'AUTH_SMTP_HOST', 'SMTP_PORT':'AUTH_SMTP_PORT',
    'SMTP_USER':'AUTH_SMTP_USER', 'SMTP_PASSWORD':'AUTH_SMTP_PASSWORD',
    'SMTP_USE_TLS':'AUTH_SMTP_USE_TLS', 'EMAIL_FROM':'AUTH_SMTP_FROM'}.items():
    if source.get(original):
        values[renamed] = source[original]
if not values.get('AUTH_SMTP_FROM') and values.get('AUTH_SMTP_USER'):
    values['AUTH_SMTP_FROM'] = values['AUTH_SMTP_USER']
# Reusing Ather's callback would send users into Ather instead of Frontier.
values['GOOGLE_REDIRECT_URI'] = 'http://localhost:4173/api/auth/google/callback'
values['PUBLIC_BASE_URL'] = 'http://localhost:4173'
values['CORS_ORIGINS'] = 'http://localhost:4173,http://127.0.0.1:4173,http://localhost:5173'
values['AUTH_COOKIE_SECURE'] = '0'
if source.get('ADMIN_EMAILS'):
    values['ADMIN_EMAILS'] = source['ADMIN_EMAILS']
if not target.exists():
    target.touch(mode=0o600)
os.chmod(target, 0o600)
for key, value in sorted(values.items()):
    set_key(target, key, value, quote_mode='always')
print('Imported settings (values hidden): ' + ', '.join(sorted(values)))
print('Kept Frontier database, encryption and service addresses independent.')
print('Google OAuth requires the Frontier callback to be registered with the existing client.')
