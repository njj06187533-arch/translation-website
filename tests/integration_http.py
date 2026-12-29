"""End-to-end loopback HTTP + real PDF engine + simulated cloud API."""
import json
import re
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'tests' / 'http-data'
KEY = 'fixture-session-key-never-persist-312'
SEEN = []


class FakeCloud(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == '/v1/chat/completions', self.path
        assert self.headers.get('Authorization') == 'Bearer ' + KEY
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        SEEN.append(body)
        prompt = body['messages'][-1]['content']
        content = '本文介绍了一项实验研究。'
        for match in re.finditer(r'\[\s*\{', prompt):
            try:
                values, _ = json.JSONDecoder().raw_decode(prompt[match.start():])
                if values and isinstance(values[0], dict):
                    content = json.dumps([{'id':v.get('id',0),'output':'本文介绍了一项实验研究。'} for v in values],ensure_ascii=False)
            except (ValueError,TypeError):
                pass
        result = json.dumps({'id':'fixture','object':'chat.completion','choices':[{'index':0,'message':{'role':'assistant','content':content},'finish_reason':'stop'}],
                             'usage':{'prompt_tokens':10,'completion_tokens':10,'total_tokens':20}}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(result)));self.end_headers();self.wfile.write(result)


if __name__ == '__main__':
    DATA.mkdir(parents=True,exist_ok=True)
    mock=ThreadingHTTPServer(('127.0.0.1',0),FakeCloud)
    threading.Thread(target=mock.serve_forever,daemon=True).start()
    app=subprocess.Popen([sys.executable,'-u',str(ROOT/'app.py'),'--no-browser','--port','0','--data',str(DATA)],stdout=subprocess.PIPE,text=True,encoding='utf-8')
    try:
        base=app.stdout.readline().strip()
        with urlopen(base) as response:
            html=response.read().decode()
        token=re.search(r'name="app-token" content="([^"]+)"',html)[1]
        def request(path,payload=None,headers=None):
            body=None if payload is None else payload if isinstance(payload,bytes) else json.dumps(payload).encode()
            return urlopen(Request(base+path,data=body,headers={'X-App-Token':token,**(headers or {})}),timeout=30)
        try:
            urlopen(Request(base+'/api/settings',data=b'{}'),timeout=5)
            raise AssertionError('missing session token accepted')
        except HTTPError as error:
            assert error.code==403
        cfg={'provider':'openai','model':f'fixture-cloud-{mock.server_port}','base_url':f'http://127.0.0.1:{mock.server_port}/v1','api_key':KEY}
        with request('/api/test-model',cfg) as response:
            assert '本文' in json.load(response)['text']
        with request('/api/settings',cfg) as response:
            assert json.load(response)['ok']
        assert KEY not in (DATA/'settings.json').read_text()
        doc=pymupdf.open();p=doc.new_page();p.insert_text((60,85),'This paper presents an experimental study.',fontsize=12)
        with request('/api/upload',doc.tobytes(),{'X-Filename':'fixture-http.pdf'}) as response:
            job=json.load(response)
        doc.close()
        with request('/api/start',{'id':job['id'],'model':cfg,'layout':'side'}) as response:
            assert json.load(response)['status']=='queued'
        deadline=time.monotonic()+90
        while time.monotonic()<deadline:
            with request('/api/state') as response:
                updated=next(j for j in json.load(response)['jobs'] if j['id']==job['id'])
            if updated['status'] in ('completed','failed','cancelled'):
                break
            time.sleep(.25)
        assert updated['status']=='completed',updated
        assert updated['progress']==100
        assert {o['kind'] for o in updated['outputs']}=={'mono','dual'}
        for kind in ('source','mono','dual'):
            with request(f'/api/files/{job["id"]}/{kind}?download=1') as response:
                content=response.read()
                assert content.startswith(b'%PDF-')
                assert 'attachment' in response.headers['Content-Disposition']
            if kind!='source':
                pdf=pymupdf.open(stream=content,filetype='pdf')
                assert '本文' in ''.join(p.get_text() for p in pdf)
                pdf.close()
        for file in DATA.rglob('*'):
            if file.is_file() and file.suffix in ('.json','.log','.toml'):
                assert KEY not in file.read_text(encoding='utf-8',errors='replace'),file
        assert len(SEEN)>1
        print('PASS: HTTP upload -> queued translation -> actual PDF engine -> valid mono/dual downloads; simulated cloud authentication; no API key in saved settings/jobs/logs; missing session token rejected.')
    finally:
        try:
            request('/api/shutdown',{'exit':True}).close()
            app.wait(timeout=10)
        except Exception:
            app.terminate()
        mock.shutdown()
