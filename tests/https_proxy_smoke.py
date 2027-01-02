"""Optional real HTTPS reverse-proxy smoke using the distributed Caddy example."""
from contextlib import contextmanager
import gzip
import http.cookiejar
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from container_smoke import PDF

ROOT = Path(__file__).resolve().parents[1]


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@contextmanager
def app_server(data, port, origin, logs):
    env = {k: v for k, v in os.environ.items() if not k.startswith('FOLIORILL_')}
    env.update(FOLIORILL_DATA=str(data), FOLIORILL_PUBLIC_ORIGIN=origin, FOLIORILL_SECURE_COOKIES='1')
    with logs.open('w', encoding='utf-8') as log:
        proc = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port),
                                 '--forwarded-allow-ips', '127.0.0.1', '--no-access-log', '--log-level', 'warning'], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            until = time.monotonic() + 45
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            while time.monotonic() < until:
                if proc.poll() is not None:
                    raise RuntimeError('Application exited during startup.')
                try:
                    with opener.open(f'http://127.0.0.1:{port}/api/health', timeout=.5) as r:
                        if json.loads(r.read()) == {'status': 'ok'}:
                            break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError('Application not ready.')
            yield
        finally:
            stop(proc)


@contextmanager
def proxy(binary, scratch, port, upstream):
    scratch.mkdir(mode=0o700)
    # Private, disposable CA; never installs trust into the operating system.
    conf = scratch / 'Caddyfile'
    example = (ROOT/'deploy/Caddyfile.example').read_text(encoding='utf-8')
    example = example.replace('\n{\n', '\n{\n\tadmin off\n\tlocal_certs\n\tskip_install_trust\n\tauto_https disable_redirects\n\tdefault_bind 127.0.0.1\n', 1)
    conf.write_text(example, encoding='utf-8')
    origin = f'https://127.0.0.1:{port}'
    env = {**os.environ, 'FOLIORILL_DOMAIN': origin, 'FOLIORILL_PORT': str(upstream),
           'XDG_DATA_HOME': str(scratch / 'data'), 'XDG_CONFIG_HOME': str(scratch / 'config')}
    with (scratch/'proxy.log').open('w', encoding='utf-8') as log:
        validation = subprocess.run([str(binary), 'validate', '--config', str(conf), '--adapter', 'caddyfile'], env=env, cwd=scratch, stdout=log, stderr=subprocess.STDOUT)
        if validation.returncode != 0:
            raise RuntimeError('Caddy example configuration failed validation.')
        proc = subprocess.Popen([str(binary), 'run', '--config', str(conf), '--adapter', 'caddyfile'], env=env, cwd=scratch, stdout=log, stderr=subprocess.STDOUT)
        try:
            ca = scratch/'data/caddy/pki/authorities/local/root.crt'
            until = time.monotonic() + 25
            while time.monotonic() < until:
                if proc.poll() is not None:
                    raise RuntimeError('Caddy exited during startup.')
                if ca.is_file():
                    try:
                        context = ssl.create_default_context(cafile=str(ca))
                        with socket.create_connection(('127.0.0.1', port), timeout=.5) as tcp:
                            with context.wrap_socket(tcp, server_hostname='127.0.0.1'):
                                break
                    except (OSError, ssl.SSLError):
                        pass
                time.sleep(.2)
            else:
                raise RuntimeError('Disposable loopback TLS not ready.')
            yield origin, context
        finally:
            stop(proc)


def opener(context):
    jar = http.cookiejar.CookieJar()
    handler = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context), urllib.request.HTTPCookieProcessor(jar))
    return handler, jar


def request(client, origin, method, path, body=None, content_type=None, want=200, raw=False, extra=None, expected_origin=None):
    headers = {'Origin': expected_origin if expected_origin is not None else origin, **(extra or {})}
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        content_type = 'application/json'
    if content_type:
        headers['Content-Type'] = content_type
    req = urllib.request.Request(origin+path, data=body, method=method, headers=headers)
    try:
        response = client.open(req, timeout=15)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        if response.status != want:
            raise RuntimeError(f'HTTP {method} {path} returned {response.status}, expected {want}')
        value = response.read()
        return value if raw else json.loads(value)


def static_transfers(client, url, item_path, receipt_path):
    def wire(path, encoding, condition=None, byte_range=None):
        headers={'Accept-Encoding':encoding}
        if condition: headers['If-None-Match']=condition
        if byte_range: headers['Range']=byte_range
        try:
            reply=client.open(urllib.request.Request(url+path,headers=headers),timeout=15)
        except urllib.error.HTTPError as exc:
            reply=exc
        with reply:
            return reply.status,reply.headers,reply.read()
    for path in ('/assets/app.js','/assets/app.css','/assets/locales/messages.js'):
        status,original,plain=wire(path,'identity')
        assert status==200 and not original.get('Content-Encoding')
        status,compressed,packed=wire(path,'gzip')
        assert status==200 and compressed.get('Content-Encoding')=='gzip', (path,status,compressed)
        assert gzip.decompress(packed)==plain and len(packed)<len(plain)*.65
        assert 'accept-encoding' in compressed.get('Vary','').lower()
        assert compressed['ETag'] and compressed['ETag']!=original['ETag']
        status,validated,body=wire(path,'gzip',compressed['ETag'])
        assert status==304 and not body, (path,status)
        status,_,changed=wire(path,'gzip','"other-version"')
        assert status==200 and gzip.decompress(changed)==plain
        status,partial,segment=wire(path,'gzip',byte_range='bytes=8-39')
        assert status==206 and not partial.get('Content-Encoding') and segment==plain[8:40]
        assert partial.get('Content-Range')==f'bytes 8-39/{len(plain)}'
        print(f'Public HTTPS asset: {path} · {len(plain)} to {len(packed)} bytes, same content and conditional reuse.')
    for path in ('/app','/account','/api/items',item_path,receipt_path):
        status,headers,body=wire(path,'gzip')
        assert status==200 and not headers.get('Content-Encoding'),(path,status,headers)
        if path==receipt_path: assert body==PDF


class Echo(BaseHTTPRequestHandler):
    def do_GET(self):
        value = json.dumps({k: self.headers.get(k) for k in ('X-Forwarded-For', 'X-Forwarded-Proto', 'X-Forwarded-Host')}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(value)))
        self.end_headers()
        self.wfile.write(value)
    def log_message(self, *args):
        pass


def main():
    binary = Path(os.environ['CADDY_EXECUTABLE']).expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix='foliorill-tls-check-') as directory:
        root = Path(directory)
        try:
            upstream, port = free_port(), free_port()
            if port == upstream:
                port = free_port()
            # An operator may enter an equivalent origin with uppercase scheme,
            # leading zero in the port and a trailing slash. The real proxy and
            # client use the browser's canonical form.
            configured_origin = f'HTTPS://127.0.0.1:0{port}/'
            with app_server(root/'app-data', upstream, configured_origin, root/'app.log'), proxy(binary, root/'app-proxy', port, upstream) as (url, context):
                client, jar = opener(context)
                assert request(client, url, 'GET', '/api/health') == {'status':'ok'}
                account = {'name':'TLS fixture','email':'tls-fixture@example.test','password':'Temporary fixture phrase 42!'}
                request(client, url, 'POST', '/api/auth/register', account, want=403, expected_origin='https://unrelated.example.test')
                request(client, url, 'POST', '/api/auth/register', account, want=201)
                assert any(cookie.name=='__Host-foliorill_session' and cookie.secure for cookie in jar)
                item = request(client, url, 'POST', '/api/items', {'name':'TLS fixture item'}, want=201)['item']
                path = '/api/items/'+item['id']
                boundary = 'foliorill-'+secrets.token_hex(8)
                form = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="receipt.pdf"\r\nContent-Type: application/pdf\r\n\r\n'.encode()+PDF+f'\r\n--{boundary}--\r\n'.encode())
                detail = request(client, url, 'POST', path+'/attachments', form, f'multipart/form-data; boundary={boundary}', 201)['item']
                assert request(client, url, 'GET', path+'/attachments/'+detail['attachments'][0]['id'], raw=True) == PDF
                request(client, url, 'GET', '/app', raw=True)
                request(client, url, 'GET', '/backup', raw=True)
                static_transfers(client,url,path,path+'/attachments/'+detail['attachments'][0]['id'])
                # A declared oversized JSON body is rejected by the application through TLS.
                request(client, url, 'POST', '/api/items', b'x' * (128*1024+1), 'application/json', want=413, raw=True)
            print('TLS proxy: private CA verified, canonical origin, Secure account cookie, origin rejection, authenticated receipt round-trip.')
            echo = HTTPServer(('127.0.0.1', 0), Echo)
            thread = threading.Thread(target=echo.serve_forever, daemon=True); thread.start()
            try:
                with proxy(binary, root/'echo-proxy', free_port(), echo.server_port) as (url, context):
                    client, _ = opener(context)
                    headers = request(client, url, 'GET', '/', extra={'X-Forwarded-For':'203.0.113.7','X-Forwarded-Proto':'http','X-Forwarded-Host':'unrelated.example.test'})
                    assert headers['X-Forwarded-For']=='127.0.0.1' and headers['X-Forwarded-Proto']=='https' and headers['X-Forwarded-Host']==url.split('://',1)[1], headers
                    echo.shutdown(); echo.server_close(); thread.join(timeout=5)
                    request(client, url, 'GET', '/p/synthetic-secret-path-marker', want=502, raw=True, extra={'X-Secret-Test':'synthetic-secret-header-marker'})
                proxy_log = (root/'echo-proxy/proxy.log').read_text(encoding='utf-8')
                assert 'synthetic-secret-path-marker' not in proxy_log and 'synthetic-secret-header-marker' not in proxy_log
                assert '"status":502' in proxy_log
            finally:
                if thread.is_alive(): echo.shutdown(); echo.server_close(); thread.join(timeout=5)
            print('Proxy boundary: incoming forwarded headers overwritten; error logs omitted sensitive path and request headers.')
        except BaseException:
            for log in root.rglob('*.log'):
                print(log.read_text(encoding='utf-8', errors='replace')[-4000:], file=sys.stderr)
            raise


if __name__ == '__main__':
    main()
