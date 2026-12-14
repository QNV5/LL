"""Machine-local Responses provider settings. Project archives never contain credentials."""
import base64
import ctypes
import ipaddress
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from urllib.parse import urlsplit

from archive_app.common import Error


DEFAULT_BASE = 'https://api.openai.com/v1'
DEFAULT_MODEL = 'gpt-4.1-mini'
DEFAULT_CONTEXT_WINDOW = 65536
DEFAULT_COMPRESS_AT = 80
REASONING_LEVELS = ('auto', 'none', 'minimal', 'low', 'medium', 'high', 'xhigh')
_path = ContextVar('ai_settings_file', default=None)
_image = ContextVar('image_provider', default=False)
_lock = threading.Lock()


@contextmanager
def for_database(database, image=False):
    database = Path(database).resolve()
    mode = _image.set(image)
    token = _path.set(database.with_name(database.name + ('.image.json' if image else '.ai.json')))
    try:
        yield
    finally:
        _path.reset(token)
        _image.reset(mode)


def validate_url(value):
    if not isinstance(value, str) or not value or len(value) > 2048 or any(ord(c) < 33 or ord(c) > 126 or c == '\\' for c in value):
        raise Error(400, '请填写有效的接口地址')
    try:
        url = urlsplit(value)
        host = url.hostname
        port = url.port
    except ValueError:
        raise Error(400, '接口地址格式有误') from None
    if not host or url.username is not None or url.password is not None or '?' in value or '#' in value:
        raise Error(400, '地址不能包含凭据、查询参数或片段')
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == 'localhost'
    if url.scheme != 'https' and not (local and url.scheme == 'http'):
        raise Error(400, '远程接口需要 HTTPS，本机回环地址也支持 HTTP')
    return value


def _base(value):
    return validate_url(value).rstrip('/').removesuffix('/responses').rstrip('/')


def _model(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or not value.isprintable():
        raise Error(400, '请填写有效的模型标识')
    return value.strip()


def _protect(value, decrypt=False):
    # DPAPI binds the encrypted Windows credential to the current OS user.
    if os.name != 'nt' or not value:
        return value
    class Blob(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.c_void_p)]
    data = base64.b64decode(value, validate=True) if decrypt else value.encode('utf-8')
    buf = ctypes.create_string_buffer(data)
    src = Blob(len(data), ctypes.addressof(buf))
    dest = Blob()
    crypt = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    if not crypt(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dest)):
        raise Error(500, '当前系统用户无法读取或保护模型密钥')
    try:
        result = ctypes.string_at(dest.data, dest.size)
        return result.decode('utf-8') if decrypt else base64.b64encode(result).decode('ascii')
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(dest.data))


def _load():
    path = _path.get()
    if path is None or not path.exists():
        return {}
    return json.loads(path.read_text(encoding='utf-8'))


def _effective(saved):
    image = _image.get()
    env_base = DEFAULT_BASE if image else _base(os.environ.get('OPENAI_BASE_URL') or DEFAULT_BASE)
    base = saved.get('base_url', env_base)
    model = saved.get('model') or ('gpt-image-1' if image else os.environ.get('OPENAI_MODEL') or DEFAULT_MODEL)
    fmt = saved.get('format', 'openai' if image else 'responses')
    local_key = _protect(saved.get('secret', ''), decrypt=True)
    env_key = os.environ.get('OPENAI_API_KEY', '').strip() if not image and env_base == base else ''
    key = local_key or env_key
    result = {'base_url': base, 'model': model, 'format': fmt, 'configured': bool(key) or (bool(saved) and urlsplit(base).hostname in ('localhost','127.0.0.1','::1')),
              'key_source': 'local' if local_key else 'environment' if env_key else 'none',
              'reasoning_effort': saved.get('reasoning_effort', 'auto')}
    if not image:
        result.update(context_window=saved.get('context_window', DEFAULT_CONTEXT_WINDOW),
                      compress_at=saved.get('compress_at', DEFAULT_COMPRESS_AT))
    return result, key


def settings():
    return _effective(_load())[0]


def provider():
    """Resolve settings, endpoint and key from one consistent snapshot."""
    result, key = _effective(_load())
    if not result['configured']:
        raise ValueError('请在程序设置中配置 AI 接口和密钥')
    suffix = {'responses':'/responses', 'chat':'/chat/completions'}.get(result['format'], '')
    return result, result['base_url'] + suffix, key


def apply_reasoning(payload, config):
    effort = config['reasoning_effort']
    if config['format'] == 'chat':
        payload.pop('reasoning_effort', None)
        if effort != 'auto':
            payload['reasoning_effort'] = effort
    else:
        reasoning = payload.get('reasoning')
        reasoning = dict(reasoning) if isinstance(reasoning, dict) else {}
        reasoning.pop('effort', None)
        if effort != 'auto':
            reasoning['effort'] = effort
        if reasoning:
            payload['reasoning'] = reasoning
        else:
            payload.pop('reasoning', None)


def discovery_credentials(body):
    saved, stored_key = _effective(_load())
    fmt = body.get('format', saved['format'])
    if fmt not in (('openai', 'gemini', 'sd') if _image.get() else ('responses', 'chat')):
        raise Error(400, '未知接口格式')
    base = _base(body.get('base_url', saved['base_url']))
    if fmt == 'chat':
        base = base.removesuffix('/chat/completions')
    key = validate_key(body.get('api_key', ''))
    if not key and body.get('clear_key') is not True and base == saved['base_url'] and fmt == saved['format']:
        key = stored_key
    return base, fmt, key


def validate_key(key):
    if not isinstance(key, str) or len(key) > 4000 or (key and (not key.isascii() or not key.isprintable() or any(c.isspace() for c in key))):
        raise Error(400, '密钥格式有误')
    return key


def update(body):
    allowed = {'api_key', 'base_url', 'model', 'clear_key', 'format', 'reasoning_effort'}
    if not _image.get():
        allowed.update(('context_window', 'compress_at'))
    if not isinstance(body, dict) or set(body) - allowed:
        raise Error(400, '模型配置包含未知字段')
    with _lock:
        saved = _load()
        old, _ = _effective(saved)
        base = _base(body.get('base_url', old['base_url']))
        fmt = body.get('format', old['format'])
        if fmt not in (('openai', 'gemini', 'sd') if _image.get() else ('responses', 'chat')):
            raise Error(400, '未知接口格式')
        if fmt == 'chat': base = base.removesuffix('/chat/completions')
        model = _model(body.get('model', old['model']))
        key = validate_key(body.get('api_key', ''))
        effort = body.get('reasoning_effort', old['reasoning_effort'])
        if effort not in REASONING_LEVELS or (_image.get() and effort != 'auto'):
            raise Error(400, '未知思考等级')
        clear = body.get('clear_key', False)
        if type(clear) is not bool or (key and clear):
            raise Error(400, '请选择替换或清除密钥')
        if base != old['base_url'] and old['key_source'] != 'none' and not (key or clear):
            raise Error(400, '更换接口地址时请重新输入该服务的密钥，或选择清除本地密钥')
        secret = _protect(key) if key else '' if clear or base != old['base_url'] else saved.get('secret', '')
        saved = {'format': fmt, 'base_url': base, 'model': model, 'secret': secret, 'reasoning_effort': effort}
        if not _image.get():
            window = body.get('context_window', old['context_window'])
            threshold = body.get('compress_at', old['compress_at'])
            if type(window) is not int or not 2048 <= window <= 2097152:
                raise Error(400, '对话上下文窗口须为 2048 至 2097152 之间的整数')
            if type(threshold) is not int or not 50 <= threshold <= 95:
                raise Error(400, '远程压缩阈值须为 50 至 95 之间的整数')
            saved.update(context_window=window, compress_at=threshold)
        path = _path.get()
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            tmp_path.write_text(json.dumps(saved), encoding='utf-8')
            os.replace(tmp_path, path)
        finally:
            tmp_path.unlink(missing_ok=True)
        return _effective(saved)[0]
