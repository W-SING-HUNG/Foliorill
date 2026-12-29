"""Acceptance checks for one complete household item lifecycle.

Run from a source checkout: python -m unittest discover -s tests -p 'test_lifecycle.py' -v
All accounts, receipts, and the database are created inside a temporary directory.
"""
import base64
import datetime as dt
import http.cookiejar
import io
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zipfile


class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.open = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar)
        ).open

    def request(self, path, method='GET', data=None, content_type=None, headers=None):
        h = dict(headers or {})
        if method not in ['GET','HEAD']:
            h['Origin'] = self.base
        if isinstance(data, (list, dict)):
            data = json.dumps(data, ensure_ascii=False).encode()
            content_type = 'application/json'
        if content_type is not None:
            h['Content-Type'] = content_type
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            response = self.open(req, timeout=12)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, dict(response.headers), response.read()

    def json(self, path, method='GET', data=None):
        status, _, body = self.request(path, method, data)
        if status >= 400:
            raise AssertionError(f'{method} {path.split("?")[0]}: HTTP {status}, {body[:220]!r}')
        return json.loads(body) if body else {}


ROOT=Path(__file__).resolve().parents[1]


class ReleaseContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            cls.port=sock.getsockname()[1]
        cls.base=f'http://127.0.0.1:{cls.port}'
        env=dict(os.environ, FOLIORILL_DATA=cls.temp.name, FOLIORILL_SECURE_COOKIES='0', PYTHONDONTWRITEBYTECODE='1')
        env['FOLIORILL_VERIFY_EMAIL']='0'
        env.pop('FOLIORILL_PUBLIC_ORIGIN', None)
        env.pop('FOLIORILL_ORIGINS', None)
        cls.proc=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(cls.port),'--log-level','warning'],
                                  cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
        def close():
            cls.proc.terminate()
            try: cls.proc.wait(timeout=5)
            except subprocess.TimeoutExpired: cls.proc.kill(); cls.proc.wait()
        cls.addClassCleanup(close)
        client=Client(cls.base)
        end=time.monotonic()+45
        while time.monotonic()<end:
            if cls.proc.poll() is not None: raise RuntimeError('Server exited while starting')
            try:
                if client.request('/api/health')[0]==200: return
            except (urllib.error.URLError, TimeoutError): pass
            time.sleep(.1)
        raise RuntimeError('Service did not become ready')

    def test_public_pages(self):
        client=Client(self.base)
        for path in ('/', '/demo', '/guide', '/login', '/register'):
            status, headers, body=client.request(path)
            with self.subTest(path=path):
                self.assertEqual(status,200)
                self.assertIn('html',headers.get('content-type',''))
                self.assertGreater(len(body),250)
        self.assertEqual(client.request('/api/auth/me')[0],401)

    def test_account_recovery(self):
        first=Client(self.base); other=Client(self.base); fresh=Client(self.base)
        email='account.'+secrets.token_hex(4)+'@example.org'
        pwd='Personal_'+secrets.token_urlsafe(16); new='Updated_'+secrets.token_urlsafe(16)
        key=first.json('/api/auth/register','POST',{'email':email,'name':'南音','password':pwd})['recovery_code']
        other.json('/api/auth/login','POST',{'email':email,'password':pwd})
        sessions=first.json('/api/auth/sessions')['sessions']
        self.assertEqual(len(sessions),2); self.assertEqual(sum(bool(s['current']) for s in sessions),1)
        updated=fresh.json('/api/auth/recover','POST',{'email':email,'recovery_code':key,'new_password':new})
        self.assertNotEqual(updated['recovery_code'],key)
        self.assertEqual(first.request('/api/auth/me')[0],401)
        self.assertEqual(other.request('/api/auth/me')[0],401)
        self.assertEqual(fresh.request('/api/auth/me')[0],401)
        fresh.json('/api/auth/login','POST',{'email':email,'password':new})
        self.assertEqual(fresh.json('/api/auth/me')['user']['name'],'南音')
        fresh.json('/api/auth/profile','PATCH',{'name':'秋含'})
        self.assertEqual(fresh.json('/api/auth/me')['user']['name'],'秋含')

    def test_complete_lifecycle(self):
        owner=Client(self.base)
        addr='household.'+secrets.token_hex(4)+'@example.org'
        pwd='Household_'+secrets.token_urlsafe(16)
        owner.json('/api/auth/register','POST',{'email':addr,'name':'周禾','password':pwd})
        self.assertEqual(owner.json('/api/auth/me')['user']['email'],addr)
        tomorrow=(dt.date.today()+dt.timedelta(days=3)).isoformat()
        item=owner.json('/api/items','POST',{'name':'手冲咖啡壶','category':'厨房','brand':'山房','model':'Arc 2','serial':'PRIVATE-DEMO-SERIAL',
                       'notes':'PRIVATE-DEMO-NOTE','merchant':'私人购入渠道','return_until':tomorrow,
                       'warranty_until':tomorrow,'purchased_on':dt.date.today().isoformat(),'price':'429.50','currency':'CNY'})['item']
        path='/api/items/'+str(item['id'])
        self.assertEqual(item['name'],'手冲咖啡壶')
        self.assertIn(item['id'],[i['id'] for i in owner.json('/api/items')['items']])
        owner.json(path,'PATCH',{'model':'Arc 2S'})
        owner.json(path+'/events','POST',{'kind':'维修','title':'更换壶柄','date':dt.date.today().isoformat(),'notes':'首次更换'})
        event=owner.json(path)['item']['events'][0]
        self.assertEqual(event['title'],'更换壶柄')
        boundary='foliorill'+secrets.token_hex(12)
        # Genuine 1x1 transparent PNG, generated for this test.
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGMQz4j4DwADSAHXCbrOYgAAAABJRU5ErkJggg==')
        body=(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="receipt.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
              +png+f'\r\n--{boundary}--\r\n'.encode())
        status,_,uploaded=owner.request(path+'/attachments','POST',body,f'multipart/form-data; boundary={boundary}')
        self.assertIn(status,(200,201),uploaded[:200])
        attachment=owner.json(path)['item']['attachments'][0]
        a_path=path+'/attachments/'+str(attachment['id'])
        self.assertIn('image/',owner.request(a_path)[1].get('content-type',''))
        p=owner.json(path+'/passes','POST',{'fields':['brand','model'],'expires_days':3})['pass']
        public_path=urllib.parse.urlsplit(p['url']).path
        visitor=Client(self.base)
        neighbor=Client(self.base)
        neighbor.json('/api/auth/register','POST',{'email':'neighbor.'+secrets.token_hex(4)+'@example.org','name':'邻居','password':'New_'+secrets.token_urlsafe(14)})
        self.assertFalse(neighbor.json('/api/items')['items'])
        for private_path in (path,a_path,path+'/export.zip',path+'/passes'):
            with self.subTest(private=private_path.rsplit('/',1)[-1]):
                self.assertEqual(neighbor.request(private_path)[0],404)
        self.assertEqual(visitor.request(public_path)[0],200)
        public_api='/api/public/'+public_path.rstrip('/').split('/')[-1]
        snapshot=visitor.json(public_api)
        serialized=json.dumps(snapshot,ensure_ascii=False)
        for forbidden in ('PRIVATE-DEMO-SERIAL','PRIVATE-DEMO-NOTE','私人购入渠道',addr,'receipt.png'):
            self.assertNotIn(forbidden,serialized)
        self.assertIn('Arc 2S',serialized)
        owner.json(path,'PATCH',{'model':'Arc 3'})
        self.assertIn('Arc 2S',json.dumps(visitor.json(public_api),ensure_ascii=False))
        _,_,ics=owner.request('/api/calendar.ics')
        self.assertIn(b'BEGIN:VCALENDAR',ics)
        self.assertIn(b'BEGIN:VEVENT',ics)
        status,_,z=owner.request(path+'/export.zip')
        self.assertEqual(status,200)
        with zipfile.ZipFile(io.BytesIO(z)) as archive:
            names=archive.namelist()
            self.assertIsNone(archive.testzip())
            for suffix in ('.html','.json','.csv','.png'):
                self.assertTrue(any(x.endswith(suffix) for x in names),suffix)
        owner.json(path+'/passes/'+str(p['id']),'DELETE')
        self.assertIn(visitor.request(public_api)[0],(404,410))
        owner.json(a_path,'DELETE')
        owner.json(path+'/events/'+str(event['id']),'DELETE')
        self.assertFalse(owner.json(path)['item']['events'])
        self.assertFalse(owner.json(path)['item']['attachments'])
        owner.json('/api/auth/logout','POST',{})
        self.assertEqual(owner.request('/api/auth/me')[0],401)
        owner.json('/api/auth/login','POST',{'email':addr,'password':pwd})
        self.assertEqual(owner.json(path)['item']['model'],'Arc 3')
        owner.json(path,'DELETE')
        self.assertEqual(owner.json('/api/items')['items'],[])

if __name__ == '__main__':
    unittest.main()
