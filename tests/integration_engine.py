"""Actual upstream PDF engine + simulated Ollama. Does not assess LLM quality.

Produces explicitly labeled fixture outputs only, never a real-user translation.
"""
import json
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import subprocess
import sys
import threading
import pymupdf

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--layout', choices=['side','mono','alternating'], default='side')
args = parser.parse_args()
OUT = ROOT / 'tests' / ('integration-output' if args.layout == 'side' else 'integration-' + args.layout)
OUT.mkdir(exist_ok=True)
requests = []


class MockOllama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        requests.append(body)
        (OUT / 'mock-requests.json').write_text(json.dumps(requests, ensure_ascii=False, indent=2), encoding='utf-8')
        prompt = body['messages'][-1]['content']
        content = '本文介绍了一项实验研究。'
        # Upstream LLM paragraph prompts may carry structured inputs.
        # Preserve any input identifiers while returning a known fixture sentence.
        for match in re.finditer(r'\[\s*\{', prompt):
            try:
                values, _ = json.JSONDecoder().raw_decode(prompt[match.start():])
                if values and isinstance(values[0], dict):
                    content = json.dumps([{**v, 'output':'本文介绍了一项实验研究。', 'translation':'本文介绍了一项实验研究。'} for v in values], ensure_ascii=False)
            except (ValueError, TypeError):
                pass
        result = json.dumps({'model':'fixture-test', 'message':{'role':'assistant','content':content}, 'done':True, 'prompt_eval_count':10, 'eval_count':10}, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length', str(len(result)))
        self.end_headers();self.wfile.write(result)


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1',0), MockOllama)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    doc = pymupdf.open();page=doc.new_page();page.insert_text((60,85), 'This paper presents an experimental study.', fontsize=12)
    doc.save(OUT / 'fixture-english.pdf');doc.close()
    payload = {'data':str(ROOT / 'data'), 'input':str(OUT / 'fixture-english.pdf'), 'output':str(OUT), 'pages':'', 'layout':args.layout, 'translate_tables':True,
               'model':{'provider':'ollama','model':f'fixture-test-{args.layout}-{server.server_port}','base_url':f'http://127.0.0.1:{server.server_port}','api_key':''}}
    result = subprocess.run([sys.executable,'-u',str(ROOT / 'worker.py')],input=json.dumps(payload),text=True,encoding='utf-8',errors='replace',capture_output=True,timeout=100)
    (OUT / 'worker.stdout.log').write_text(result.stdout,encoding='utf-8')
    (OUT / 'worker.stderr.log').write_text(result.stderr,encoding='utf-8')
    events=[json.loads(line.split('PAPERBRIDGE:',1)[1]) for line in result.stdout.splitlines() if line.startswith('PAPERBRIDGE:')]
    for event in events:
        if event.get('type') in ('error','finish'):
            print(json.dumps(event,ensure_ascii=True))
    assert result.returncode == 0, f'Worker failed. See {OUT / "worker.stderr.log"}'
    finish=next(event for event in events if event.get('type')=='finish')
    assert finish['mono']
    assert bool(finish['dual']) == (args.layout != 'mono')
    for kind in ('mono','dual'):
        if not finish[kind]:
            continue
        pdf=pymupdf.open(finish[kind]);assert len(pdf)==(2 if kind=='dual' and args.layout=='alternating' else 1)
        text=''.join(page.get_text() for page in pdf)
        assert '本文' in text, text
        if kind=='dual':
            assert 'This paper' in text
            assert (pdf[0].rect.width > 1000) == (args.layout=='side')
        pdf[0].get_pixmap(matrix=pymupdf.Matrix(1,1)).save(OUT / (kind+'.png'))
        pdf.close()
    assert requests, 'No request reached mock Ollama'
    print('PASS: real PDFMathTranslate-next/BabelDOC + simulated Ollama, layout=' + args.layout + ', embedded readable Chinese text, original English preserved in bilingual outputs.')
    server.shutdown()
