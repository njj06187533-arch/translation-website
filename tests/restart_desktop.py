"""Restart our own inactive desktop server outside the managed tool sandbox."""
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if __name__ == '__main__':
    running = ROOT / 'data' / 'running.json'
    if running.exists():
        previous = json.loads(running.read_text(encoding='utf-8'))
        base = previous['url']
        if not re.fullmatch(r'http://127\.0\.0\.1:\d+',base):
            raise ValueError('Unexpected app address')
        with urlopen(base+'/api/state',timeout=3) as response:
            state=json.load(response)
        if any(job['status'] in ('running','queued') for job in state['jobs']):
            raise ValueError('Active jobs exist; restart deferred')
        with urlopen(base,timeout=3) as response:
            html=response.read().decode('utf-8')
        token=re.search(r'name="app-token" content="([^"]+)"',html)[1]
        with urlopen(Request(base+'/api/shutdown',data=b'{}',headers={'X-App-Token':token}),timeout=3) as response:
            response.read()
        for _ in range(50):
            if not running.exists():
                break
            time.sleep(.1)
        if running.exists():
            raise ValueError('Previous app did not stop')
    log=(ROOT/'data'/'startup.log').open('a',encoding='utf-8')
    proc=subprocess.Popen([sys.executable,'-u',str(ROOT/'app.py')],cwd=ROOT,stdout=log,stderr=log,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    for _ in range(300):
        if running.exists():
            current=json.loads(running.read_text(encoding='utf-8'))
            # Windows venv python.exe may delegate to another process, so the
            # listening server PID need not equal the launcher's Popen PID.
            if current.get('url')=='http://127.0.0.1:18976':
                with urlopen(current['url']+'/api/state',timeout=3) as response:
                    assert response.status==200
                print('DESKTOP_RESTARTED',current['url'])
                break
        if proc.poll() is not None:
            raise ValueError('App startup failed; see data/startup.log')
        time.sleep(.1)
    else:
        raise TimeoutError('App did not become ready')
