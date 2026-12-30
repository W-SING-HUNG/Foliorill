"""Exercise the user-facing local launcher from a fresh disposable source directory."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

from container_smoke import LocalService, initial, verify

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def launched(project, data, port, log, env):
    origin = f'http://127.0.0.1:{port}'
    args = [sys.executable, str(project / 'scripts' / 'start.py'), '--port', str(port), '--data-dir', str(data)]
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == 'nt' else 0
    with log.open('w', encoding='utf-8') as output:
        proc = subprocess.Popen(args, cwd=project, env=env, stdout=output, stderr=subprocess.STDOUT, creationflags=flags)
        try:
            client = LocalService(origin)
            until = time.monotonic() + 180
            while time.monotonic() < until:
                if proc.poll() is not None:
                    raise RuntimeError('Local setup or server exited before readiness.')
                try:
                    if client.call('/api/health') == {'status': 'ok'}:
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(.3)
            else:
                raise RuntimeError('Local launcher did not become ready.')
            yield client
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.CTRL_BREAK_EVENT if os.name == 'nt' else signal.SIGINT)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=10)
            until = time.monotonic() + 5
            while time.monotonic() < until:
                with socket.socket() as sock:
                    sock.settimeout(.3)
                    if sock.connect_ex(('127.0.0.1', port)) != 0:
                        break
                time.sleep(.2)
            else:
                raise RuntimeError('The local server did not stop.')


def main():
    # All files and user data in this test are newly created synthetic fixtures.
    with tempfile.TemporaryDirectory(prefix='Foliorill install ') as folder:
        scratch = Path(folder)
        project = scratch / '新建 软件目录'
        project.mkdir()
        for name in ('app', 'web'):
            shutil.copytree(ROOT / name, project / name, ignore=shutil.ignore_patterns('__pycache__'))
        (project / 'scripts').mkdir()
        for name in ('start.py', 'doctor.py'):
            shutil.copyfile(ROOT / 'scripts' / name, project / 'scripts' / name)
        for name in ('requirements.txt', 'constraints.txt'):
            shutil.copyfile(ROOT / name, project / name)
        data = scratch / '个人 数据'
        state = scratch / 'synthetic-receipt.json'
        clean = {k: v for k, v in os.environ.items() if not k.startswith('FOLIORILL_')}
        subprocess.run([sys.executable, str(project/'scripts/doctor.py'), '--data-dir', str(data)], cwd=project, env=clean, check=True)
        assert not data.exists()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        # Unrelated pip install destinations are common on shared development
        # machines. Foliorill must keep the package mirror, not the destination.
        outside = scratch / 'unrelated pip install'
        first_env = {**clean, 'PIP_TARGET': str(outside), 'PIP_USER': '1',
                     'PIP_ROOT': str(outside), 'PIP_PREFIX': str(outside),
                     'PIP_PYTHON': str(outside/'not-an-interpreter')}
        first = scratch / 'initial.log'
        second = scratch / 'second.log'
        try:
            with launched(project, data, port, first, first_env) as client:
                initial(client, state)
            assert not outside.exists(), 'Dependencies were installed outside the project'
            assert (project / '.foliorill-venv' / 'dependencies.sha256').is_file()
            assert 'Installing Foliorill dependencies' in first.read_text(encoding='utf-8', errors='replace')
            # Restart without access to any dependency source; an already prepared environment must be reused.
            offline = {**clean, 'PIP_NO_INDEX': '1', 'PIP_FIND_LINKS': str(scratch/'unavailable-wheelhouse')}
            with launched(project, data, port, second, offline) as client:
                verify(client, state)
            assert 'Project environment is ready.' in second.read_text(encoding='utf-8', errors='replace')
            assert 'Installing Foliorill dependencies' not in second.read_text(encoding='utf-8', errors='replace')
            assert not state.exists()
        except BaseException:
            for file in (first, second):
                if file.exists():
                    print(file.read_text(encoding='utf-8', errors='replace'), file=sys.stderr)
            raise
    print('First launch, private venv setup, receipt upload, normal shutdown and offline restart verified.')


if __name__ == '__main__':
    main()
