#!/usr/bin/env python3
"""Prepare a project-local Python environment and run Foliorill on loopback."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parents[1]
MANAGED_NAME = '.foliorill-venv'
MARKER = 'Foliorill-managed-environment/1\n'


def required_python():
    if sys.version_info[:2] != (3, 12):
        raise ValueError('Foliorill requires Python 3.12. Run this script with that version.')


def env_python(home):
    return home / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def digest(root):
    h = hashlib.sha256()
    for name in ('requirements.txt', 'constraints.txt'):
        h.update(name.encode('ascii') + b'\0' + (root / name).read_bytes() + b'\0')
    return h.hexdigest()


def clean_python_env():
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH") and not k.startswith("UVICORN_")}
    env["PYTHONNOUSERSITE"] = "1"
    return env


def pip_env(python):
    """Keep package sources, but install only in this project's interpreter."""
    env = clean_python_env()
    redirects = {"PIP_TARGET", "PIP_ROOT", "PIP_PREFIX", "PIP_USER", "PIP_PYTHON"}
    env = {key: value for key, value in env.items() if key.upper() not in redirects}
    env.update(PIP_USER="0", PIP_PYTHON=str(python))
    return env


def check_install_destination(python, root, env):
    # pip resolves global, user, site and PIP_CONFIG_FILE formats; use its public
    # command rather than duplicating that logic. Never show configuration values.
    listing = subprocess.run([str(python), "-m", "pip", "config", "list"], cwd=root, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    for line in listing.stdout.splitlines():
        key, _, value = line.partition(b"=")
        if key in {b"global.target", b"install.target", b"global.prefix", b"install.prefix",
                   b"global.root", b"install.root"} and value.strip() not in (b"", b"''", b'""'):
            raise ValueError("A pip configuration file sets an installation target, prefix or root. "
                             "Use a package-source-only config for this launch (see README). "
                             "No project dependencies were installed by this run.")


def ensure_project_pip(python, root):
    """Recover an interrupted bootstrap with the interpreter's own bundled wheels."""
    env = clean_python_env()
    probe = subprocess.run([str(python), '-I', '-m', 'pip', '--version'], cwd=root, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if probe.returncode == 0:
        return
    print("Preparing the project's package installer...", flush=True)
    bootstrap = subprocess.run([str(python), '-I', '-m', 'ensurepip', '--upgrade', '--default-pip'],
                               cwd=root, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if bootstrap.returncode:
        raise ValueError("This Python 3.12 installation could not initialize pip in the project environment. "
                         "Install Python's venv/ensurepip support, then run the same command again.")


def requirements_match(python, root):
    pins = {}
    for name in ('requirements.txt', 'constraints.txt'):
        for line in (root / name).read_text(encoding='utf-8').splitlines():
            m = re.fullmatch(r'([A-Za-z0-9_.-]+)==([^\s]+)', line)
            if m:
                pins[m[1].lower().replace('_', '-')] = m[2]
    code = ('import importlib.metadata as m,json,sys; '
            'pins=json.loads(sys.argv[1]); '
            'actual={d.metadata["Name"].lower().replace("_","-"):d.version for d in m.distributions()}; '
            'needed=json.loads(sys.argv[2]); '
            'sys.exit(not(all(actual.get(k)==pins[k] for k in needed) and '
            'all(actual.get(k)==v for k,v in pins.items() if k in actual)))')
    direct = [line.split('==', 1)[0].lower() for line in (root / 'requirements.txt').read_text(encoding='utf-8').splitlines() if '==' in line and not line.startswith('#')]
    result = subprocess.run([str(python), '-c', code, json.dumps(pins), json.dumps(direct)], cwd=root, env=clean_python_env())
    if result.returncode:
        return False
    return subprocess.run([str(python), '-m', 'pip', 'check'], cwd=root, env=pip_env(python), stdout=subprocess.DEVNULL).returncode == 0


def prepare(root):
    """Never modify an unrelated virtual environment or install global packages."""
    home = root / MANAGED_NAME
    marker = home / 'managed-by-foliorill'
    if home.is_symlink() or marker.is_symlink():
        raise ValueError('Choose a source directory without a linked managed environment.')
    if home.exists():
        if not home.is_dir() or not marker.is_file() or marker.read_text(encoding='ascii') != MARKER:
            raise ValueError(f'{MANAGED_NAME} already exists and is not managed by Foliorill. Choose another source directory.')
    else:
        home.mkdir(mode=0o700)
        with marker.open('x', encoding='ascii') as out:
            out.write(MARKER)
    lock = home / 'setup.lock'
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise ValueError(f'An environment preparation is already in progress. If it ended unexpectedly, remove {MANAGED_NAME}/setup.lock only after it has stopped.') from None
    os.close(fd)
    try:
        python = env_python(home)
        if not python.is_file():
            print('Preparing a private Python environment...', flush=True)
            venv.EnvBuilder(with_pip=False, clear=False, symlinks=False).create(home)
        version = subprocess.run([str(python), '-I', '-c',
                                  'import pathlib,sys; sys.exit(sys.version_info[:2] != (3, 12) or '
                                  'sys.prefix == sys.base_prefix or '
                                  'pathlib.Path(sys.prefix).resolve() != pathlib.Path(sys.argv[1]).resolve())',
                                  str(home)], cwd=root, env=clean_python_env())
        if version.returncode:
            raise ValueError(f'{MANAGED_NAME} uses an incompatible interpreter. Choose a fresh source directory.')
        ensure_project_pip(python, root)
        stamp = home / 'dependencies.sha256'
        fresh = stamp.is_file() and not stamp.is_symlink() and stamp.read_text(encoding='ascii').strip() == digest(root)
        if not fresh or not requirements_match(python, root):
            install_env = pip_env(python)
            check_install_destination(python, root, install_env)
            print('Installing Foliorill dependencies into the project environment...', flush=True)
            subprocess.run([str(python), '-m', 'pip', 'install', '--disable-pip-version-check', '-r', 'requirements.txt'], cwd=root, env=install_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            if not requirements_match(python, root):
                raise ValueError('Installed dependencies do not match the release requirements.')
            # Do not follow a pre-existing link when recording dependency preparation.
            if stamp.is_symlink():
                raise ValueError('The environment dependency marker is not a regular file.')
            stamp.write_text(digest(root) + '\n', encoding='ascii')
        else:
            print('Project environment is ready.', flush=True)
        return python
    finally:
        lock.unlink(missing_ok=True)


def local_settings():
    if (os.environ.get('FOLIORILL_PUBLIC_ORIGIN', '').strip()
            or any(os.environ.get(k, '').strip().lower() not in ('', '0', 'false', 'off', 'no') for k in
                   ('FOLIORILL_SECURE_COOKIES', 'FOLIORILL_VERIFY_EMAIL', 'FOLIORILL_CALENDAR_SUBSCRIPTIONS'))):
        raise ValueError('The local launcher found external-service settings. Use the deployment guide for that configuration.')


def check_port(port):
    if not 1024 <= port <= 65535:
        raise ValueError('Choose a local port between 1024 and 65535.')
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(.4)
            if sock.connect_ex(('127.0.0.1', port)) == 0:
                raise OSError('existing listener')
    except OSError:
        raise ValueError('The chosen port is unavailable. Start with --port 8001 or another free port.') from None


def serve(python, port, data):
    env = clean_python_env()
    env['FOLIORILL_DATA'] = str(data)
    # Ignore ambient Uvicorn forwarding settings; the application is loopback-only here.
    args = [str(python), '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port),
            '--workers', '1', '--no-access-log', '--no-server-header', '--no-proxy-headers']
    print(f'Open http://127.0.0.1:{port} when the application startup completes. Press Ctrl+C to stop.', flush=True)
    sys.stdout.flush()
    if os.name != 'nt':
        os.chdir(ROOT)
        os.execve(python, args, env)
    with subprocess.Popen(args, cwd=ROOT, env=env) as proc:
        try:
            return proc.wait()
        except KeyboardInterrupt:
            # The console signal also reaches the server process. Let it close normally.
            try:
                return proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.terminate()
                return proc.wait(timeout=8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8000, help='Local HTTP port (default: 8000)')
    parser.add_argument('--data-dir', type=Path, help='Data storage directory (default: data/ or FOLIORILL_DATA)')
    parser.add_argument('--prepare-only', action='store_true', help='Install or verify dependencies without starting the server')
    args = parser.parse_args()
    try:
        required_python()
        if not args.prepare_only:
            local_settings()
            check_port(args.port)
        data = (args.data_dir or Path(os.environ.get('FOLIORILL_DATA') or ROOT / 'data')).expanduser().resolve()
        if data.exists() and not data.is_dir():
            raise ValueError('The data path must be a directory.')
        python = prepare(ROOT)
        if args.prepare_only:
            print('Dependencies verified. Run the launcher again to start Foliorill.')
            return 0
        return serve(python, args.port, data)
    except KeyboardInterrupt:
        return 130
    except subprocess.CalledProcessError:
        parser.exit(1, 'Foliorill: Dependency installation did not complete. Check the configured package source or connection and retry.\n')
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Foliorill: {exc}\n')


if __name__ == '__main__':
    if os.name == 'nt' and hasattr(signal, 'SIGBREAK'):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    sys.exit(main())
