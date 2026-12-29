"""Verify the running app's outbound path with an intentionally invalid test key.

No real credential or paper content is read or sent. An authentication rejection
proves the cloud API was reached, not that the user's credential is valid.
"""
import json
from pathlib import Path
import re
from urllib.request import Request,urlopen
from urllib.error import HTTPError

ROOT=Path(__file__).resolve().parents[1]
running=json.loads((ROOT/'data'/'running.json').read_text(encoding='utf-8'))
base=running['url']
with urlopen(base,timeout=5) as response:
    html=response.read().decode()
token=re.search(r'name="app-token" content="([^"]+)"',html)[1]
payload={'provider':'openai','model':'Qwen/Qwen2.5-7B-Instruct','base_url':'https://api.siliconflow.cn/v1','api_key':'paperbridge-invalid-diagnostic-key'}
req=Request(base+'/api/test-model',data=json.dumps(payload).encode(),headers={'X-App-Token':token})
try:
    with urlopen(req,timeout=25) as response:
        raise AssertionError('Invalid diagnostic key unexpectedly accepted')
except HTTPError as error:
    result=json.load(error)
    assert error.code==400,result
    assert result.get('error')=='API Key 无效或已过期。',result
    print('PASS: running desktop app reached SiliconFlow and received expected authentication rejection for deliberately invalid key.')
    print('APP_URL',base)
