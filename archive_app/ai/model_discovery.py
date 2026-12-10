"""Read model catalogs from configured provider protocols."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from archive_app.ai import ai_config
from archive_app.ai.canvas_agent import NoRedirect
from archive_app.common import Error


def discover(body, image=False):
    if not isinstance(body, dict):
        raise Error(400, '请求格式无效')
    base, fmt, key = ai_config.discovery_credentials(body)
    endpoint = '/sdapi/v1/sd-models' if fmt == 'sd' else '/models'
    headers = {'x-goog-api-key': key} if fmt == 'gemini' and key else {'Authorization': 'Bearer ' + key} if key else {}
    try:
        with build_opener(NoRedirect()).open(Request(base + endpoint, headers=headers), timeout=10) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise Error(502, '模型目录过大')
        data = json.loads(raw)
        if fmt == 'sd':
            names = ['auto', *(row.get('title') for row in data)]
        elif fmt == 'gemini':
            names = [row.get('name', '').removeprefix('models/') for row in data['models']
                     if 'generateContent' in row.get('supportedGenerationMethods', [])]
        else:
            names = [row.get('id') for row in data['data']]
        names = list(dict.fromkeys(name for name in names if isinstance(name, str) and name and len(name) <= 200))
        if fmt == 'gemini':
            names = [name for name in names if 'image' in name.lower() or name == body.get('model')]
        elif image and fmt == 'openai':
            names.sort(key=lambda name: not any(term in name.lower() for term in ('image', 'dall-e', 'flux', 'sdxl')))
        return names
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise Error(502, f'模型目录返回 HTTP {status}，可手动填写模型名称') from exc
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Error(502, '无法读取模型目录，可手动填写模型名称') from exc
