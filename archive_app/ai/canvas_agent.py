"""Forward built-in canvas Agent requests to the configured text model."""
import json
from archive_app.ai import ai_config, text, worldview, usage
from archive_app.common import Error


def dispatch(handler, method, memory=None):
    with ai_config.for_database(handler.server.db_path):
        if method == 'GET':
            settings = ai_config.settings()
            return handler.payload(200, {field: settings[field] for field in ('configured', 'format', 'model')})
        if method != 'POST':
            raise Error(405, '请求方法无效')
        connection = text.provider()
        settings = connection[0]

    body = json.loads(handler.rfile.read(handler.length(32 * 1024 * 1024)))
    if not isinstance(body, dict) or body.get('model') != settings['model'] or handler.headers.get('X-Archive-Agent-Format') != settings['format']:
        raise Error(409, '档案库文本模型配置已变更，请重试')
    if memory:
        background = worldview.background(memory)
        field = 'messages' if settings['format'] == 'chat' else 'input'
        messages = body.get(field)
        if field == 'input' and isinstance(messages, str):
            body[field] = background + messages
        elif isinstance(messages, list):
            # Preserve system/developer ordering and tool-call pairs.
            user = next((m for m in messages if isinstance(m, dict) and m.get('role') == 'user'), None)
            if user and isinstance(user.get('content'), str):
                user['content'] = background + user['content']
            elif user and isinstance(user.get('content'), list):
                kind = 'text' if field == 'messages' else 'input_text'
                user['content'].insert(0, {'type': kind, 'text': background})
            else:
                messages.append({'role': 'user', 'content': background})
        else:
            raise Error(400, '画布消息格式无效')
    with usage.track(settings['model'],body) as call:
        if call.remaining is not None:
            field='max_output_tokens' if settings['format']!='chat' else 'max_tokens' if 'max_tokens' in body else 'max_completion_tokens'
            requested=body.get(field)
            body[field]=min(requested,call.remaining) if type(requested) is int else call.remaining
        measured=bytearray()
        with text.open_text(connection, body, timeout=120) as upstream:
            call.responded=True
            handler.send_response(upstream.status)
            handler.send_header('Content-Type', upstream.headers.get('Content-Type', 'application/json'))
            handler.end_headers()
            while True:
                try:
                    chunk = upstream.read1(64 * 1024)
                except OSError:
                    handler.close_connection = True
                    raise
                if not chunk:
                    break
                if len(measured)<4*1024*1024: measured.extend(chunk)
                handler.wfile.write(chunk)
                handler.wfile.flush()
        decoded=measured.decode('utf-8','replace')
        try:
            info=json.loads(decoded)
        except ValueError:
            info={}
            for line in reversed(decoded.splitlines()):
                if not line.startswith('data:') or '"usage"' not in line: continue
                try: data=json.loads(line[5:])
                except ValueError: continue
                if isinstance(data,dict) and data.get('response',data).get('usage'):
                    info=data.get('response',data)
                    break
        call.result=info
        call.output=decoded
