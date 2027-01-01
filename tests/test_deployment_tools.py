"""Read-only configuration checks and local launcher safeguards."""
from pathlib import Path
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import doctor, start
from app import public_origin

ROOT = Path(__file__).resolve().parents[1]


class DeploymentTools(unittest.TestCase):
    def test_docker_context_contains_explicit_runtime_resources(self):
        # Keep this guard intentionally narrower than Docker's full glob engine:
        # the actual Compose job remains the authoritative build/restore check.
        rules=[line.strip() for line in (ROOT/".dockerignore").read_text("utf-8").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
        self.assertEqual(rules[0],"*")
        allowed={
            "!requirements.txt","!constraints.txt","!LICENSE","!THIRD_PARTY.md",
            "!app","!app/*.py","!app/api_error_codes.json","!app/item_report_layout.json",
            "!app/service_kit_layout.json","!web","!web/**",
            "!locales","!locales/*.json","!scripts","!scripts/backup.py",
        }
        # Source directories have explicit, reviewable exceptions. No rule
        # re-includes root credentials, local databases, backups or originals.
        self.assertEqual({r for r in rules if r.startswith("!")},allowed)
        self.assertLess(rules.index("!locales"),rules.index("locales/**"))
        self.assertLess(rules.index("locales/**"),rules.index("!locales/*.json"))
        for pattern in ("**/__pycache__/","**/*.pyc"):
            self.assertIn(pattern,rules)
        excluded_roots={".env",".env.example",".git","data","item-files","spool","backups","private","node_modules"}
        allowed_roots={r[1:].split("/",1)[0] for r in allowed}
        self.assertFalse(excluded_roots & allowed_roots)
        self.assertIn("COPY --chown=foliorill:foliorill locales ./locales",(ROOT/"Dockerfile").read_text("utf-8"))
        required=[
            "requirements.txt","constraints.txt","LICENSE","THIRD_PARTY.md",
            "app/api_error_codes.json","app/item_report_layout.json","app/service_kit_layout.json",
            "web/record-kinds.json","web/currencies.json","web/portable-filename-ranges.json","web/locales/messages.js","scripts/backup.py",
            *["web/localized/en/"+name+".html" for name in ["index","auth","app","backup","demo","guide","import","pass","not-found"]],
        ]
        for path in required:self.assertTrue((ROOT/path).is_file(),path)
        # Exercise the minimum declared runtime files without relying on a parent
        # directory exception to accidentally include additional files.
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            paths=set(required)
            paths.update(x.relative_to(ROOT).as_posix() for x in (ROOT/"app").glob("*.py"))
            paths.update(x.relative_to(ROOT).as_posix() for x in (ROOT/"locales").glob("*.json"))
            for path in paths:
                target=root/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/path,target)
            script=(
                "from app.main import app; from app.i18n import translate,record_kind_label; "
                "assert translate('api.error.ITEM_NOT_FOUND','en')=='Item not found.'; "
                "assert translate('documents.sheet.name','en')=='Item name'; "
                "assert record_kind_label('Repair','zh-CN')=='维修'; "
                "assert translate('service.document.title','en')=='Service packet'"
            )
            env={**os.environ,"PYTHONPATH":str(root),"PYTHONDONTWRITEBYTECODE":"1"}
            result=subprocess.run([sys.executable,"-c",script],cwd=root,env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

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

    def test_browser_origin_canonicalization_and_preflight(self):
        examples = {
            "HTTPS://ITEMS.EXAMPLE.TEST:443/": "https://items.example.test",
            "http://localhost:80": "http://localhost",
            "https://items.example.test:8443/": "https://items.example.test:8443",
            "https://[2001:0DB8:0:0:0:0:0:1]:443/": "https://[2001:db8::1]",
            "https://[::1]:8443": "https://[::1]:8443",
            "https://[::ffff:192.0.2.1]:443": "https://[::ffff:c000:201]",
            "https://XN--BCHER-KVA.EXAMPLE:443": "https://xn--bcher-kva.example",
            "http://127.0.0.1:080": "http://127.0.0.1",
            "https://items.example.test./": "https://items.example.test.",
        }
        for supplied, browser in examples.items():
            with self.subTest(supplied=supplied):
                self.assertEqual(public_origin.normalize(supplied), browser)
                self.assertEqual(public_origin.normalize(browser), browser)
                self.assertFalse(any(c.status == "error" for c in doctor.check_config(
                    {"FOLIORILL_PUBLIC_ORIGIN": supplied}, production=browser.startswith("https:"))))
        invalid = ("https://example.test/path", "https://example.test?", "https://example.test#",
                   "https://user@example.test", "https://example.test:0", "https://example.test:65536",
                   "https://example.test:", "https://example..test", "http://127.1",
                   "http://0177.0.0.1", "https://bücher.example", "https://example.test/%20",
                   "https://example.test\\", " https://example.test", "https://[fe80::1%25eth0]",
                   "ftp://example.test")
        for supplied in invalid:
            with self.subTest(invalid=supplied):
                with self.assertRaises(ValueError):
                    public_origin.normalize(supplied)
                self.assertTrue(any(c.status == "error" for c in doctor.check_config(
                    {"FOLIORILL_PUBLIC_ORIGIN": supplied}, production=True)))
        self.assertEqual(public_origin.for_host("http","LOCALHOST:80"), "http://localhost")
        with self.assertRaises(ValueError):
            public_origin.for_host("http","localhost/")

    def test_normalized_origin_is_used_by_accounts_and_calendar(self):
        import asyncio
        import httpx
        from app.main import app

        examples = (
            ("HTTPS://ITEMS.EXAMPLE.TEST:443/", "https://items.example.test"),
            ("https://ITEMS.EXAMPLE.TEST:8443", "https://items.example.test:8443"),
            ("https://[2001:0DB8:0:0:0:0:0:1]:443", "https://[2001:db8::1]"),
            ("https://XN--BCHER-KVA.EXAMPLE:443", "https://xn--bcher-kva.example"),
            ("http://localhost:80", "http://localhost"),
        )
        async def run_examples():
            for supplied, browser in examples:
                with self.subTest(supplied=supplied), tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {
                    "FOLIORILL_DATA":d, "FOLIORILL_PUBLIC_ORIGIN":supplied,
                    "FOLIORILL_VERIFY_EMAIL":"0", "FOLIORILL_SECURE_COOKIES":"0",
                    "FOLIORILL_CALENDAR_SUBSCRIPTIONS":"1",
                }):
                    async with app.router.lifespan_context(app), httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app), base_url=browser) as c:
                        payload = {"name":"Test account", "email":"origin-check@example.test",
                                   "password":"An independent sample installation"}
                        # Incorrect origin/port must still be rejected, even though
                        # the configured site is now normalized before comparison.
                        for origin, site in (("https://other.example.test","same-origin"),
                                             (browser,"cross-site")):
                            denied = await c.post("/api/auth/register", json=payload,
                                            headers={"Origin":origin,"Sec-Fetch-Site":site})
                            self.assertEqual(denied.status_code,403)
                        headers = {"Origin":browser,"Sec-Fetch-Site":"same-origin"}
                        accepted = await c.post("/api/auth/register", json=payload, headers=headers)
                        self.assertEqual(accepted.status_code,201)
                        if browser.startswith("https:"):
                            cookie = accepted.headers["set-cookie"].lower()
                            self.assertIn("__host-foliorill_session=",cookie)
                            self.assertIn("secure",cookie)
                            result = await c.post("/api/calendar/subscription", json={"tz_offset":480}, headers=headers)
                            self.assertEqual(result.status_code,201)
                            self.assertTrue(result.json()["url"].startswith(browser+"/calendar/"))
                            # An existing link remains usable with the equivalent
                            # canonical configuration. Do not generate a new token.
                            with patch.dict(os.environ, {"FOLIORILL_PUBLIC_ORIGIN": browser}):
                                feed = await c.get(result.json()["url"])
                                self.assertEqual(feed.status_code,200)
                                self.assertIn("BEGIN:VCALENDAR",feed.text)
                        else:
                            self.assertNotIn("secure",accepted.headers["set-cookie"].lower())
                            state = await c.get("/api/calendar/subscription")
                            self.assertEqual(state.status_code,200)
                            self.assertFalse(state.json()["available"])

        asyncio.run(run_examples())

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
