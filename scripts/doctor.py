#!/usr/bin/env python3
"""Inspect a Foliorill deployment configuration without starting it or sending traffic."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from email.headerregistry import Address
from email.errors import HeaderParseError
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
# This preflight runs before dependencies have been installed.
sys.path.insert(0, str(ROOT))
from app.public_origin import normalize as normalize_origin
KEYS = frozenset(('FOLIORILL_PORT', 'FOLIORILL_PUBLIC_ORIGIN', 'FOLIORILL_SECURE_COOKIES',
                  'FOLIORILL_TRUSTED_PROXY_IPS', 'FORWARDED_ALLOW_IPS', 'FOLIORILL_VERIFY_EMAIL',
                  'FOLIORILL_SMTP_HOST', 'FOLIORILL_SMTP_PORT', 'FOLIORILL_SMTP_MODE',
                  'FOLIORILL_SMTP_FROM', 'FOLIORILL_SMTP_USER', 'FOLIORILL_SMTP_PASSWORD',
                  'FOLIORILL_CALENDAR_SUBSCRIPTIONS', 'FOLIORILL_DATA'))
SECRET = 'FOLIORILL_SMTP_PASSWORD'
TRUE = ('1', 'true', 'yes', 'on')
FALSE = ('', '0', 'false', 'no', 'off')


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    message: str


def parse_value(raw, line, key):
    raw = raw.strip()
    if not raw:
        return ''
    if raw[0] in ('"', "'"):
        quote = raw[0]
        m = re.fullmatch(r'(["\'])(.*?)\1\s*(?:#.*)?', raw)
        if not m or '\\' in m.group(2) or (quote == '"' and '$' in m.group(2)):
            raise ValueError(f'{key}, line {line}: check complex quoting or interpolation with Docker Compose, or provide the resolved setting in the current process environment.')
        return m.group(2)
    value = re.split(r'\s+#', raw, maxsplit=1)[0].strip()
    if '$' in value or '\\' in value or value.startswith('#'):
        raise ValueError(f'{key}, line {line}: check complex quoting or interpolation with Docker Compose, or provide the resolved setting in the current process environment.')
    return value


def configuration(path=None, environment=None):
    """Resolve the common plain settings. Credentials are represented only by presence."""
    environment = os.environ if environment is None else environment
    values = {}
    if path is not None:
        with path.expanduser().open(encoding='utf-8-sig') as f:
            for line_number, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                m = re.fullmatch(r'(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)', line)
                if not m:
                    raise ValueError(f'Environment file line {line_number} is not a supported assignment. Consult Docker Compose configuration for complex syntax.')
                key, raw = m.groups()
                if key not in KEYS or key in environment:
                    continue
                value = parse_value(raw, line_number, key)
                values[key] = ('configured' if value else '') if key == SECRET else value
    for key in KEYS:
        if key in environment:
            values[key] = ('configured' if environment[key] else '') if key == SECRET else environment[key]
    return values


def check_config(values, production=False, compose=False, data_dir=None):
    checks = []
    def result(name, status, message):
        checks.append(Check(name, status, message))
    def flag(key):
        val = values.get(key, '').strip().lower()
        if val not in TRUE + FALSE:
            result(key, 'error', 'Use 1 or 0 for this setting.')
            return False
        return val in TRUE
    def port(key, default):
        try:
            number = int(values.get(key, '') or default)
            if not 1 <= number <= 65535:
                raise ValueError
            result(key, 'pass', 'Port is in the valid range; availability was not tested.')
        except (ValueError, TypeError):
            result(key, 'error', 'Specify a port from 1 to 65535.')
    if not compose and sys.version_info[:2] != (3, 12):
        result('python', 'error', 'Run the self-hosted service with Python 3.12.')
    else:
        result('python', 'pass' if not compose else 'info', 'Python 3.12 available.' if not compose else 'The Docker image specifies Python 3.12; the container has not been started.')
    port('FOLIORILL_PORT', 8000)
    secure = flag('FOLIORILL_SECURE_COOKIES')
    verify_mail = flag('FOLIORILL_VERIFY_EMAIL')
    raw_calendar = values.get('FOLIORILL_CALENDAR_SUBSCRIPTIONS', '').strip()
    if raw_calendar not in ('', '0', '1'):
        result('FOLIORILL_CALENDAR_SUBSCRIPTIONS', 'error', 'Use the numeric value 1 or 0.')
    calendar = raw_calendar == '1'
    origin = values.get('FOLIORILL_PUBLIC_ORIGIN', '')
    good_origin = False
    scheme = ''
    if origin:
        try:
            normalized = normalize_origin(origin)
            good_origin = bool(normalized)
            scheme = normalized.partition("://")[0]
        except ValueError:
            good_origin = False
        if not good_origin:
            result('origin', 'error', 'Use a complete HTTP or HTTPS origin, with an ASCII hostname (xn-- form for international domains), optional port and no path except /. No query, fragment or credentials.')
    if production and (not good_origin or scheme != 'https'):
        result('https', 'error', 'Production requires an explicit HTTPS origin.')
    elif not production and not origin:
        result('origin', 'pass', 'Default local origin; local launcher binds to loopback.')
    elif good_origin:
        result('origin', 'pass', 'Configured origin has a valid format and will use the browser-compatible canonical form.')
    if production and not secure and scheme == 'https':
        result('cookies', 'warning', 'HTTPS origin enables secure cookies; explicitly set FOLIORILL_SECURE_COOKIES=1 for clarity.')
    elif secure and scheme != 'https':
        result('cookies', 'error', 'Secure cookies require access through HTTPS.')
    proxy = values.get('FOLIORILL_TRUSTED_PROXY_IPS' if compose else 'FORWARDED_ALLOW_IPS', '') or values.get('FOLIORILL_TRUSTED_PROXY_IPS', '') or '127.0.0.1'
    try:
        peers = [x.strip() for x in proxy.split(',')]
        if not peers or any(not x or x == '*' for x in peers):
            raise ValueError
        for peer in peers:
            if ipaddress.ip_network(peer, strict=False).prefixlen == 0:
                raise ValueError
        result('trusted_proxy', 'pass', 'Trusted proxy ranges have valid IP syntax; verify they match the real proxy connection.')
        if compose and production and proxy.strip() == '127.0.0.1':
            result('compose_proxy', 'warning', 'A host reverse proxy may appear as a Docker bridge address; verify the actual peer before exposing the service.')
    except ValueError:
        result('trusted_proxy', 'error', 'Configure explicit trusted proxy IP addresses or networks instead of a wildcard.')
    if verify_mail:
        host = values.get('FOLIORILL_SMTP_HOST', '').strip()
        mode = values.get('FOLIORILL_SMTP_MODE', 'starttls').strip().lower()
        sender = values.get('FOLIORILL_SMTP_FROM', '').strip()
        username = bool(values.get('FOLIORILL_SMTP_USER', ''))
        password = bool(values.get(SECRET, ''))
        port('FOLIORILL_SMTP_PORT', 465 if mode == 'tls' else 587)
        try:
            Address(addr_spec=sender)
            valid_sender = bool(sender and '@' in sender and not any(c in sender for c in '\r\n'))
        except (ValueError, HeaderParseError):
            valid_sender = False
        if not host or any(c.isspace() or c == '/' for c in host) or not valid_sender or username != password or mode not in ('starttls', 'tls', 'loopback'):
            result('smtp', 'error', 'Complete the mail host, sender, transport, and paired credentials if authentication is used.')
        elif mode == 'loopback':
            try:
                safe_local = ipaddress.ip_address(host).is_loopback and not username and not password and not production
            except ValueError:
                safe_local = False
            result('smtp', 'pass' if safe_local else 'error', 'Loopback mail is only for unauthenticated local development.' if safe_local else 'Use TLS or STARTTLS for production mail; local loopback requires an explicit loopback IP and no credentials.')
        else:
            result('smtp', 'pass', 'Mail configuration has the required fields. Message delivery has not been tested.')
    else:
        result('smtp', 'info', 'Email ownership verification is off; login identifiers are not verified mailboxes.')
    if calendar and scheme != 'https':
        result('calendar', 'warning', 'Dynamic calendar subscriptions require the intended clients to reach an HTTPS deployment; local calendar files remain available.')
    elif calendar:
        result('calendar', 'pass', 'Subscription configuration uses an HTTPS origin; remote access and refresh are not tested.')
    else:
        result('calendar', 'info', 'Dynamic calendar subscriptions are off; calendar-file export is available.')
    if compose:
        result('storage', 'info', 'Docker-managed volumes must be checked in the running container; no storage writes were attempted.')
    else:
        data = Path(data_dir or values.get('FOLIORILL_DATA') or ROOT / 'data').expanduser().resolve()
        if data.exists() and not data.is_dir():
            result('storage', 'error', 'The configured data location is not a directory.')
        else:
            ancestor = data
            while not ancestor.exists() and ancestor != ancestor.parent:
                ancestor = ancestor.parent
            if not ancestor.is_dir() or not os.access(ancestor, os.R_OK | os.W_OK):
                result('storage', 'error', 'The data directory or nearest existing parent is not writable by the current user.')
            else:
                result('storage', 'pass', 'The current process has read/write access to the directory or nearest existing parent; no writes were attempted.')
                if os.name != 'nt' and data.exists() and stat.S_IMODE(data.stat().st_mode) & 0o077:
                    result('storage_permissions', 'warning', 'The data directory grants group or other access. Restrict access to the service identity.')
                if shutil.disk_usage(ancestor).free < 1024**3:
                    result('storage_capacity', 'warning', 'Less than 1 GiB of space remains on the data filesystem; size storage for expected imports, exports and backups.')
    result('boundary', 'info', 'Configuration-only inspection: no DNS, TLS, SMTP, container, database or backup was accessed or verified.')
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path, help='Read common KEY=value configuration; the process environment takes precedence')
    parser.add_argument('--production', action='store_true', help='Require an HTTPS deployment configuration')
    parser.add_argument('--compose', action='store_true', help='Inspect Compose settings rather than local disk and Python')
    parser.add_argument('--data-dir', type=Path, help='Override the local data directory for permission checks')
    parser.add_argument('--json', action='store_true', help='Output machine-readable check results')
    args = parser.parse_args()
    try:
        checks = check_config(configuration(args.env_file), args.production, args.compose, args.data_dir)
    except (OSError, UnicodeError, ValueError) as exc:
        checks = [Check('configuration', 'error', str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError) else 'The settings file is unreadable or not UTF-8.')]
    if args.json:
        print(json.dumps([asdict(c) for c in checks], ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f'[{c.status.upper():7}] {c.name}: {c.message}')
    return 1 if any(c.status == 'error' for c in checks) else 0


if __name__ == '__main__':
    sys.exit(main())
