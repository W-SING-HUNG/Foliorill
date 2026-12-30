"""Read-only configuration checks and local launcher safeguards."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import doctor, start

ROOT = Path(__file__).resolve().parents[1]


class DeploymentTools(unittest.TestCase):
    def test_production_settings_and_invalid_cases(self):
        config = {'FOLIORILL_PUBLIC_ORIGIN': 'https://items.example.test', 'FOLIORILL_SECURE_COOKIES': '1',
                  'FOLIORILL_TRUSTED_PROXY_IPS': '172.17.0.1,::1', 'FOLIORILL_VERIFY_EMAIL': '1',
                  'FOLIORILL_SMTP_HOST': 'mail.example.test', 'FOLIORILL_SMTP_FROM': 'accounts@example.test',
                  'FOLIORILL_SMTP_USER': 'operator', 'FOLIORILL_SMTP_PASSWORD': 'configured',
                  'FOLIORILL_CALENDAR_SUBSCRIPTIONS': '1'}
        self.assertFalse(any(c.status == 'error' for c in doctor.check_config(config, production=True, compose=True)))
        for key, value in [('FOLIORILL_PUBLIC_ORIGIN', 'https://user:secret@example.test'),
                           ('FOLIORILL_PUBLIC_ORIGIN', 'https://@example.test'),
                           ('FOLIORILL_PUBLIC_ORIGIN', 'http://items.example.test'),
                           ('FOLIORILL_TRUSTED_PROXY_IPS', '*'), ('FOLIORILL_TRUSTED_PROXY_IPS', '0.0.0.0/0'),
                           ('FOLIORILL_SMTP_PASSWORD', ''), ('FOLIORILL_SMTP_FROM', 'invalid@@domain'),
                           ('FOLIORILL_SMTP_MODE', 'loopback'), ('FOLIORILL_CALENDAR_SUBSCRIPTIONS', 'true'),
                           ('FOLIORILL_PORT', '70000')]:
            with self.subTest(key=key, value=value):
                checks = doctor.check_config({**config, key: value}, production=True, compose=True)
                self.assertTrue(any(c.status == 'error' for c in checks))

    def test_env_file_masks_credentials_and_never_starts_or_creates_data(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            settings = base / 'settings.env'
            settings.write_text("FOLIORILL_PORT=8123\nFOLIORILL_PUBLIC_ORIGIN='https://example.test'\nFOLIORILL_SMTP_PASSWORD='opaque-private-setting#42'\nFOLIORILL_VERIFY_EMAIL=0\n", encoding='utf-8')
            out = doctor.configuration(settings, {'FOLIORILL_PORT': '8333'})
            self.assertEqual(out['FOLIORILL_PORT'], '8333')
            self.assertEqual(out['FOLIORILL_SMTP_PASSWORD'], 'configured')
            dest = base / 'unused-data'
            env = {k: v for k, v in os.environ.items() if k not in doctor.KEYS}
            proc = subprocess.run([sys.executable, str(ROOT/'scripts/doctor.py'), '--env-file', str(settings), '--data-dir', str(dest), '--json'], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertNotIn('opaque-private-setting#42', proc.stdout + proc.stderr)
            self.assertTrue(any(c['name'] == 'boundary' for c in json.loads(proc.stdout)))
            self.assertFalse(dest.exists())
            settings.write_text('FOLIORILL_SMTP_PASSWORD=${SECRET_VALUE}\n', encoding='utf-8')
            proc = subprocess.run([sys.executable, str(ROOT/'scripts/doctor.py'), '--env-file', str(settings)], cwd=ROOT, env=env, capture_output=True, text=True, encoding='utf-8')
            self.assertEqual(proc.returncode, 1)
            self.assertNotIn('SECRET_VALUE', proc.stdout + proc.stderr)

    def test_install_config_checked_without_writing_to_other_destinations(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            outside = root / 'unrelated'
            config = root / 'pip.ini'
            with patch.dict(os.environ, {'PIP_CONFIG_FILE': str(config), 'PIP_USER': '1',
                                        'PIP_TARGET': str(outside), 'PIP_NO_INDEX': '1'}):
                env = start.pip_env(Path(sys.executable))
                self.assertEqual(env['PIP_NO_INDEX'], '1')
                self.assertEqual(env['PIP_USER'], '0')
                self.assertNotIn('PIP_TARGET', env)
                for section, key in [('global', 'target'), ('install', 'root'), ('install', 'prefix')]:
                    with self.subTest(key=key):
                        config.write_text(f'[{section}]\n{key} = {outside}\n', encoding='utf-8')
                        with self.assertRaisesRegex(ValueError, 'package-source-only') as error:
                            start.check_install_destination(Path(sys.executable), root, env)
                        self.assertNotIn(str(outside), str(error.exception))
                config.write_text('[global]\nno-index = true\n', encoding='utf-8')
                start.check_install_destination(Path(sys.executable), root, env)
                self.assertFalse(outside.exists())

    def test_launcher_refuses_external_settings_busy_port_and_unmanaged_environment(self):
        with patch.dict(os.environ, {'FOLIORILL_PUBLIC_ORIGIN': 'https://example.test'}):
            with self.assertRaises(ValueError):
                start.local_settings()
        with socket.socket() as existing:
            existing.bind(('127.0.0.1', 0)); existing.listen(1)
            with self.assertRaises(ValueError):
                start.check_port(existing.getsockname()[1])
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            home = root / start.MANAGED_NAME
            home.mkdir()
            sentinel = home / 'unrelated.txt'
            sentinel.write_text('remain', encoding='ascii')
            with self.assertRaises(ValueError):
                start.prepare(root)
            self.assertEqual(sentinel.read_text(encoding='ascii'), 'remain')
            self.assertFalse((home / 'setup.lock').exists())


if __name__ == '__main__':
    unittest.main()
