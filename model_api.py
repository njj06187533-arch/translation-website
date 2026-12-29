"""Shared model adapter; plaintext credentials stay out of URLs and logs."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request


def normalize_model(raw, require_key=True):
    provider = raw.get('provider', 'ollama')
    if provider not in ('ollama', 'gemini', 'openai'):
        raise ValueError('请选择支持的翻译模型类型。')
    name = str(raw.get('model', '')).strip()
    if not name or len(name) > 180:
        raise ValueError('请填写模型名称。')
    base = str(raw.get('base_url', '')).strip().rstrip('/')
    if provider == 'gemini':
        base = 'https://generativelanguage.googleapis.com/v1beta/openai'
    if provider == 'ollama' and not base:
        base = 'http://127.0.0.1:11434'
    url = urllib.parse.urlsplit(base)
    if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('服务地址必须是完整的 http/https 地址，不能含密码或查询参数。')
    # Plain HTTP is only intended for a model running on this computer.
    if url.scheme == 'http' and url.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError('远程模型请使用 https 地址。')
    key = str(raw.get('api_key', '')).strip()
    if require_key and provider != 'ollama' and not key:
        raise ValueError('请在模型设置中填写 API Key。Key 仅在本次运行中保留。')
    if '\n' in key or '\r' in key:
        raise ValueError('API Key 格式无效。')
    return {'provider': provider, 'model': name, 'base_url': base, 'api_key': key}


def public_model(model):
    return {k: v for k, v in model.items() if k != 'api_key'}


def redact(message, key=''):
    value = str(message)
    if key:
        value = value.replace(key, '[API Key]')
    return re.sub(r'(?i)(Bearer\s+)[^\s\"\']+', r'\1[API Key]', value)


def explain_error(message):
    value = str(message)
    if '10013' in value:
        return '系统阻止了程序的网络连接（WinError 10013）。请退出程序后，从本机文件夹双击“译页.exe”重新启动，再测试模型连接。'
    if 'connection error' in value.lower() or 'apiconnectionerror' in value.lower():
        return '翻译引擎未能连接模型服务。请在“模型设置”中测试短句翻译，检查服务地址、网络和程序的联网权限后重试。'
    return value


def request_json(url, payload=None, key='', timeout=30):
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    req = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        explanations = {401: 'API Key 无效或已过期。', 403: '账号、地区或模型访问权限不足。', 404: '模型名称或服务地址不存在。', 429: '免费额度或请求频率已达上限，请稍后重试或更换模型。'}
        raise ValueError(explanations.get(exc.code, f'模型服务返回 HTTP {exc.code}，请检查服务状态。')) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ValueError('无法连接模型服务。请检查服务是否启动、地址和网络，然后重试。') from None


def local_models(base='http://127.0.0.1:11434'):
    cfg = normalize_model({'provider': 'ollama', 'model': 'probe', 'base_url': base})
    result = request_json(cfg['base_url'] + '/api/tags', timeout=2)
    return [m['name'] for m in result.get('models', []) if isinstance(m, dict) and m.get('name')]


def test_model(raw):
    cfg = normalize_model(raw)
    messages = [{'role': 'user', 'content': 'Translate into simplified Chinese. Output translation only: This paper presents an experimental study.'}]
    if cfg['provider'] == 'ollama':
        result = request_json(cfg['base_url'] + '/api/chat', {'model': cfg['model'], 'messages': messages, 'stream': False, 'think': False}, timeout=120)
        content = result.get('message', {}).get('content', '')
    else:
        result = request_json(cfg['base_url'] + '/chat/completions', {'model': cfg['model'], 'messages': messages, 'max_tokens': 300}, cfg['api_key'], timeout=90)
        content = result.get('choices', [{}])[0].get('message', {}).get('content', '')
    content = re.sub(r'<think>.*?</think>', '', content, flags=re.S).strip()
    if not content:
        raise ValueError('模型没有返回可读内容，请更换模型或检查参数。')
    return content[:1200]
