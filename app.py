"""译页: loopback-only desktop workbench for PDFMathTranslate-next."""
import argparse
import importlib.metadata
import json
import mimetypes
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit
import uuid
import webbrowser

from model_api import local_models, normalize_model, public_model, redact, test_model
from key_store import KeyStore

ROOT = Path(__file__).resolve().parent
MAX_UPLOAD = 150 * 1024 * 1024
TERMINAL = ('completed', 'failed', 'cancelled')
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def write_json(path, value):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def validate_pages(value, count):
    value = str(value or '').strip().replace('，', ',').replace(' ', '')
    if not value:
        return ''
    if not re.fullmatch(r'[1-9]\d*(?:-[1-9]\d*)?(?:,[1-9]\d*(?:-[1-9]\d*)?)*', value):
        raise ValueError('页码格式示例：1-5 或 1,3,5-8。')
    for part in value.split(','):
        values = list(map(int, part.split('-')))
        if min(values) < 1 or max(values) > count or values[0] > values[-1]:
            raise ValueError(f'页码应在 1–{count} 之间，范围起始页不能大于结束页。')
    return value


class Workbench:
    def __init__(self, data):
        self.data = Path(data).resolve()
        (self.data / 'jobs').mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.key_store = KeyStore(self.data)
        self.jobs = {}
        self.pending = queue.Queue()
        self.processes = {}
        self.active = set()
        self.cancelled = set()
        self.stopping = False
        for path in (self.data / 'jobs').glob('*/job.json'):
            try:
                job = json.loads(path.read_text(encoding='utf-8'))
                if job['status'] not in TERMINAL and job['status'] != 'uploaded':
                    job.update(status='failed', stage='上次运行已中断，可重新翻译。', error='程序关闭时任务尚未完成，请重新翻译。')
                    write_json(path, job)
                self.jobs[job['id']] = job
            except (ValueError, KeyError, OSError):
                pass
        threading.Thread(target=self.run_queue, daemon=True).start()

    def folder(self, jid):
        if not re.fullmatch(r'[0-9a-f]{32}', jid):
            raise ValueError('任务不存在。')
        return self.data / 'jobs' / jid

    def update(self, jid, **values):
        with self.lock:
            job = self.jobs[jid]
            job.update(values, updated=time.time())
            write_json(self.folder(jid) / 'job.json', job)
            return dict(job)

    def list_jobs(self):
        with self.lock:
            return [dict(j) for j in sorted(self.jobs.values(), key=lambda j: j['created'], reverse=True)]

    def resolve_model(self, raw):
        model = normalize_model(raw, require_key=False)
        if model['provider'] != 'ollama' and not model['api_key']:
            model['api_key'] = self.key_store.get(model)
        return normalize_model(model)

    def load_settings(self):
        file = self.data / 'settings.json'
        saved = json.loads(file.read_text(encoding='utf-8')) if file.exists() else {}
        result = {k: saved[k] for k in ('provider', 'model', 'base_url') if k in saved}
        has_key = False
        if result.get('model'):
            model = normalize_model(result, require_key=False)
            has_key = model['provider'] != 'ollama' and self.key_store.has(model)
        remember = has_key or saved.get('remember_key', os.name == 'nt')
        if result.get('provider') == 'ollama':
            remember = False
        return dict(result, has_saved_key=has_key, remember_key=bool(remember), remember_supported=os.name == 'nt')

    def save_settings(self, options):
        model = normalize_model(options, require_key=False)
        with self.lock:
            remember = options.get('remember_key') is True and model['provider'] != 'ollama'
            if remember:
                if model['api_key']:
                    self.key_store.set(model, model['api_key'])
                elif not self.key_store.has(model):
                    raise ValueError('请先填写 API Key，再勾选记住密钥。')
            elif model['provider'] != 'ollama':
                self.key_store.forget(model)
            write_json(self.data / 'settings.json', dict(public_model(model), remember_key=remember))
            return self.load_settings()

    def add_pdf(self, filename, body):
        if not filename.lower().endswith('.pdf') or not body.startswith(b'%PDF-'):
            raise ValueError('请选择有效的 PDF 文件。第一版暂不支持 Word 或图片。')
        import pymupdf
        try:
            with pymupdf.open(stream=body, filetype='pdf') as doc:
                if doc.needs_pass:
                    raise ValueError('此 PDF 有密码保护，请先在本机解锁后导入。')
                count = len(doc)
                if not count:
                    raise ValueError('此 PDF 没有页面。')
                selectable = any(doc[i].get_text().strip() for i in range(min(3, count)))
        except ValueError:
            raise
        except Exception:
            raise ValueError('PDF 无法解析或已损坏，请更换文件。') from None
        jid = uuid.uuid4().hex
        folder = self.folder(jid)
        folder.mkdir()
        (folder / 'source.pdf').write_bytes(body)
        name = re.split(r'[/\\]', filename)[-1][:180]
        job = {'id': jid, 'name': name, 'size': len(body), 'page_count': count, 'selectable': selectable,
               'created': time.time(), 'status': 'uploaded', 'progress': 0, 'stage': '已导入，选择模型与排版后开始翻译', 'outputs': [], 'error': ''}
        with self.lock:
            self.jobs[jid] = job
            self.update(jid)
        return job

    def start(self, jid, options):
        with self.lock:
            if jid not in self.jobs:
                raise ValueError('请先导入 PDF。')
            job = self.jobs[jid]
            if jid in self.active:
                raise ValueError('上一次任务正在停止，请稍后再试。')
            if job['status'] not in (*TERMINAL, 'uploaded'):
                raise ValueError('此任务已在队列中。')
            model = self.resolve_model(options.get('model', {}))
            layout = options.get('layout', 'side')
            if layout not in ('mono', 'side', 'alternating'):
                raise ValueError('输出排版无效。')
            pages = validate_pages(options.get('pages'), job['page_count'])
            self.cancelled.discard(jid)
            # Use a new output directory per attempt, preserving older files on retry.
            attempt = uuid.uuid4().hex[:12]
            output = self.folder(jid) / ('out-' + attempt)
            output.mkdir()
            payload = {'attempt': attempt, 'input': str(self.folder(jid) / 'source.pdf'), 'output': str(output), 'data': str(self.data),
                       'model': model, 'layout': layout, 'pages': pages, 'translate_tables': False}
            self.update(jid, attempt=attempt, status='queued', progress=0, stage='等待翻译', error='', outputs=[], model=public_model(model), layout=layout, pages=pages)
            self.pending.put((jid, payload))
            return dict(self.jobs[jid])

    def cancel(self, jid):
        with self.lock:
            if jid not in self.jobs:
                raise ValueError('任务不存在。')
            if self.jobs[jid]['status'] in ('queued', 'running'):
                self.cancelled.add(jid)
                proc = self.processes.get(jid)
                if proc and proc.poll() is None:
                    self.kill(proc)
                return self.update(jid, status='cancelled', stage='已取消，可重新翻译。')
            return dict(self.jobs[jid])

    @staticmethod
    def kill(proc):
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        else:
            proc.terminate()

    def run_queue(self):
        while True:
            jid, payload = self.pending.get()
            try:
                with self.lock:
                    if jid in self.cancelled or self.stopping or payload.get('attempt') != self.jobs[jid].get('attempt'):
                        continue
                    self.active.add(jid)
                    self.update(jid, status='running', stage='正在连接模型', progress=0)
                # Ollama model check avoids long upstream retries for missing models.
                if payload['model']['provider'] == 'ollama':
                    models = local_models(payload['model']['base_url'])
                    expected = payload['model']['model']
                    if expected not in models and expected + ':latest' not in models:
                        raise ValueError('本地还没有这个模型。请先运行 ollama pull ' + expected + '，或在设置中选择已下载的模型。')
                key = payload['model'].get('api_key', '')
                env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
                with self.lock:
                    if jid in self.cancelled or self.stopping:
                        continue
                    proc = subprocess.Popen([sys.executable, '-u', str(ROOT / 'worker.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace', env=env, creationflags=NO_WINDOW)
                    self.processes[jid] = proc
                log_path = self.folder(jid) / 'engine.log'
                def drain_stderr():
                    with log_path.open('w', encoding='utf-8') as log:
                        for line in proc.stderr:
                            log.write(redact(line, key))
                log_thread = threading.Thread(target=drain_stderr, daemon=True)
                log_thread.start()
                proc.stdin.write(json.dumps(payload))
                proc.stdin.close()
                outputs = []
                failure = ''
                for line in proc.stdout:
                    if not line.startswith('PAPERBRIDGE:'):
                        continue
                    try:
                        event = json.loads(line[len('PAPERBRIDGE:'):])
                    except ValueError:
                        continue
                    with self.lock:
                        if jid in self.cancelled:
                            continue
                        if event.get('type') == 'error':
                            failure = redact(event.get('error', '翻译失败'), key)
                        elif event.get('type') == 'finish':
                            import pymupdf
                            for kind in ('mono', 'dual'):
                                if not event.get(kind):
                                    continue
                                file = Path(event[kind]).resolve()
                                if not file.is_relative_to(Path(payload['output'])) or not file.is_file():
                                    raise ValueError('引擎返回的文件路径无效。')
                                with pymupdf.open(file) as pdf:
                                    if len(pdf) == 0:
                                        raise ValueError('引擎生成的 PDF 没有页面。')
                                outputs.append({'kind': kind, 'file': str(file.relative_to(self.folder(jid))), 'size': file.stat().st_size})
                        else:
                            progress = event.get('overall_progress')
                            values = {'stage': str(event.get('stage', event.get('stage_name', '正在处理 PDF')))}
                            if isinstance(progress, (int, float)):
                                values['progress'] = min(99, max(self.jobs[jid]['progress'], round(progress, 1)))
                            self.update(jid, **values)
                code = proc.wait()
                log_thread.join(timeout=3)
                with self.lock:
                    if jid in self.cancelled:
                        continue
                    if code != 0 or failure or not outputs:
                        raise ValueError(failure or '翻译引擎未生成 PDF。请先测试模型连接；首次运行还需要下载字体及版面分析资源。')
                    if payload['layout'] != 'mono' and not any(o['kind'] == 'dual' for o in outputs):
                        raise ValueError('翻译引擎未生成双语 PDF，请检查引擎日志。')
                    self.update(jid, status='completed', progress=100, stage='翻译完成', outputs=outputs)
            except Exception as exc:
                with self.lock:
                    if jid not in self.cancelled:
                        self.update(jid, status='failed', stage='翻译未完成', error=redact(exc, payload.get('model', {}).get('api_key', ''))[:2500])
            finally:
                with self.lock:
                    self.active.discard(jid)
                    active = self.processes.pop(jid, None)
                    if active and active.poll() is None:
                        self.kill(active)
                # Drop the only server-side reference to the API key for this attempt.
                payload.clear()
                self.pending.task_done()

    def close(self):
        with self.lock:
            self.stopping = True
            for jid in list(self.jobs):
                self.cancel(jid)


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, BrokenPipeError):
            # PDF viewers may close preloaded/keep-alive connections on dialog close.
            pass

    def log_message(self, *args):
        pass

    def send_bytes(self, content, mime='application/json; charset=utf-8', status=200, extra=None):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(content)

    def json(self, value, status=200):
        self.send_bytes(json.dumps(value, ensure_ascii=False).encode('utf-8'), status=status)

    def valid_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}')

    def do_GET(self):
        if not self.valid_host():
            return self.json({'error': '无效的本机地址'}, 403)
        path = urlsplit(self.path).path
        try:
            if path == '/api/state':
                versions = {}
                for name in ('pdf2zh-next', 'babeldoc', 'PyMuPDF'):
                    try:
                        versions[name] = importlib.metadata.version(name)
                    except importlib.metadata.PackageNotFoundError:
                        versions[name] = None
                return self.json({'jobs': self.server.workbench.list_jobs(), 'engine': versions})
            if path == '/api/settings':
                return self.json(self.server.workbench.load_settings())
            match = re.fullmatch(r'/api/files/([0-9a-f]{32})/(source|mono|dual)', path)
            if match:
                jid, kind = match.groups()
                job = self.server.workbench.jobs[jid]
                if kind == 'source':
                    file = self.server.workbench.folder(jid) / 'source.pdf'
                else:
                    entry = next((o for o in job['outputs'] if o['kind'] == kind), None)
                    if not entry:
                        return self.json({'error': '文件尚未生成。'}, 404)
                    file = (self.server.workbench.folder(jid) / entry['file']).resolve()
                    if not file.is_relative_to(self.server.workbench.folder(jid)):
                        raise ValueError('文件路径无效。')
                suffix = {'source': '原文', 'mono': '中文', 'dual': '双语'}[kind]
                name = Path(job['name']).stem + '-' + suffix + '.pdf'
                download = urlsplit(self.path).query == 'download=1'
                disposition = 'attachment' if download else 'inline'
                return self.send_bytes(file.read_bytes(), 'application/pdf', extra={'Content-Disposition': f"{disposition}; filename=paper-{kind}.pdf; filename*=UTF-8''{quote(name)}"})
            if path == '/':
                text = (ROOT / 'public' / 'index.html').read_text(encoding='utf-8').replace('__APP_TOKEN__', self.server.token)
                return self.send_bytes(text.encode(), 'text/html; charset=utf-8')
            public = {'/app.js': 'text/javascript; charset=utf-8', '/style.css': 'text/css; charset=utf-8', '/icon.svg': 'image/svg+xml'}
            if path in public:
                return self.send_bytes((ROOT / 'public' / path[1:]).read_bytes(), public[path])
            self.json({'error': '页面不存在。'}, 404)
        except (ValueError, KeyError, OSError) as exc:
            self.json({'error': '无法读取文件或任务。' if isinstance(exc, (KeyError, OSError)) else str(exc)}, 400)

    def do_POST(self):
        if not self.valid_host() or not secrets.compare_digest(self.headers.get('X-App-Token', ''), self.server.token):
            self.close_connection = True
            return self.json({'error': '页面会话已失效，请重新打开程序。'}, 403)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            path = urlsplit(self.path).path
            limit = MAX_UPLOAD if path == '/api/upload' else 64 * 1024
            if size < 1 or size > limit:
                self.close_connection = True
                return self.json({'error': '文件超过 150 MB，或请求内容为空。'}, 413)
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError('文件传输未完成，请重新导入。')
            workbench = self.server.workbench
            if path == '/api/upload':
                return self.json(workbench.add_pdf(unquote(self.headers.get('X-Filename', 'paper.pdf')), body))
            options = json.loads(body)
            if not isinstance(options, dict):
                raise ValueError('请求格式错误。')
            if path == '/api/settings':
                return self.json({'ok': True, 'settings': workbench.save_settings(options)})
            if path == '/api/models':
                return self.json({'models': local_models(options.get('base_url', 'http://127.0.0.1:11434'))})
            if path == '/api/test-model':
                return self.json({'text': test_model(workbench.resolve_model(options))})
            if path == '/api/start':
                return self.json(workbench.start(options.get('id'), options))
            if path == '/api/cancel':
                return self.json(workbench.cancel(options.get('id')))
            if path == '/api/open-output':
                folder = workbench.folder(options.get('id', ''))
                if options.get('id') not in workbench.jobs:
                    raise ValueError('任务不存在。')
                if os.name == 'nt':
                    os.startfile(str(folder))
                return self.json({'ok': True})
            if path == '/api/shutdown':
                self.json({'ok': True})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            self.json({'error': '接口不存在。'}, 404)
        except (ValueError, KeyError, OSError, ImportError) as exc:
            message = '缺少 PDF 组件，请按使用说明安装依赖。' if isinstance(exc, ImportError) else str(exc)
            self.json({'error': message}, 400)


def open_desktop(url, data):
    candidates = [Path(os.environ.get('ProgramFiles(x86)', 'C:/Program Files (x86)')) / 'Microsoft/Edge/Application/msedge.exe',
                  Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Microsoft/Edge/Application/msedge.exe',
                  Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Google/Chrome/Application/chrome.exe']
    for browser in candidates:
        if browser.is_file():
            # Dedicated profile gives this desktop app its own window and taskbar entry.
            subprocess.Popen([str(browser), '--app=' + url, '--user-data-dir=' + str(Path(data) / 'browser-profile'),
                              '--no-first-run', '--no-default-browser-check', '--window-size=1320,910'], creationflags=NO_WINDOW)
            return
    webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=18976)
    parser.add_argument('--data', default=str(ROOT / 'data'))
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    workbench = Workbench(args.data)
    server.daemon_threads = True
    server.workbench = workbench
    server.token = secrets.token_urlsafe(32)
    url = f'http://127.0.0.1:{server.server_port}'
    write_json(workbench.data / 'running.json', {'url': url, 'pid': os.getpid()})
    print(url, flush=True)
    if not args.no_browser:
        open_desktop(url, workbench.data)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        workbench.close()
        server.server_close()
        (workbench.data / 'running.json').unlink(missing_ok=True)


if __name__ == '__main__':
    main()
