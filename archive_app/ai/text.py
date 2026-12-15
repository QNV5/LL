"""Shared provider transport and non-streaming text calls for archive features."""
import json
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from archive_app.ai import ai_config, worldview, usage
from archive_app.common import Error


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def provider():
    try:
        return ai_config.provider()
    except ValueError as exc:
        raise Error(409, '请先在程序设置中配置文本接口') from exc


def open_text(connection, payload, *, timeout=60):
    config, url, key = connection
    ai_config.apply_reasoning(payload, config)
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    if payload.get('stream'):
        headers['Accept'] = 'text/event-stream, application/json'
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = Request(url, json.dumps(payload, ensure_ascii=False).encode(), headers)
    try:
        return build_opener(NoRedirect()).open(request, timeout=timeout)
    except HTTPError as exc:
        exc.close()
        status = 503 if exc.code == 429 or exc.code >= 500 else 502
        raise Error(status, f'文本接口返回 HTTP {exc.code}，请检查模型配置或稍后重试') from exc
    except (URLError, OSError, HTTPException) as exc:
        raise Error(503, '无法连接文本接口，请稍后重试') from exc


def complete(text, instructions, *, history=(), schema=None, max_tokens=1600, connection=None):
    # A chat and its remote compression requests share the same provider snapshot.
    bounded = connection is not None
    connection = connection or provider()
    config = connection[0]
    chat = config['format'] == 'chat'
    messages = [*history, {'role': 'user', 'content': text}]
    if chat:
        if schema:
            instructions += ' 返回符合以下 JSON Schema 的 JSON 对象。' + json.dumps(schema, ensure_ascii=False)
        payload = {'model': config['model'], 'stream': False,
                   'messages': [{'role': 'system', 'content': instructions}, *messages]}
        if bounded:
            payload['max_completion_tokens'] = max_tokens
    else:
        payload = {'model': config['model'], 'store': False, 'max_output_tokens': max_tokens,
                   'input': messages if history else text, 'instructions': instructions}
        if schema:
            payload['text'] = {'format': {'type': 'json_schema', 'name': 'character_relationships',
                                          'strict': True, 'schema': schema}}
    limit = 2 * 1024 * 1024 if schema else 256 * 1024
    try:
        with usage.track(config['model'],payload) as call:
            if call.remaining is not None:
                field='max_completion_tokens' if chat else 'max_output_tokens'
                payload[field]=min(payload.get(field,max_tokens),call.remaining)
            with open_text(connection, payload) as response:
                call.responded=True
                raw = response.read(limit + 1)
            if len(raw) > limit:
                raise Error(502, '模型响应过大')
            result = call.result = json.loads(raw)
            if chat:
                choice = result['choices'][0]
                if choice.get('finish_reason') in ('length', 'content_filter'):
                    raise Error(502, '模型未完成回答，请缩短输入后再试')
                answer = choice['message']['content'].strip()
            else:
                if result.get('status') != 'completed':
                    raise Error(502, '模型未完成回答，请缩短输入后再试')
                answer = '\n'.join(part['text'] for msg in result['output'] for part in msg.get('content', [])
                                   if part.get('type') == 'output_text').strip()
            call.output=answer
            if not answer or (not schema and len(answer) > 16000):
                raise Error(502, '模型回答为空或过长')
            return answer
    except (OSError, HTTPException) as exc:
        raise Error(503, '文本接口提前断开，请稍后重试') from exc
    except (ValueError, TypeError, IndexError, KeyError, AttributeError) as exc:
        raise Error(502, '模型响应格式无效') from exc


def request_summary(text, instructions, *, memory=None):
    return {'summary': complete(worldview.background(memory) + text, instructions)}
