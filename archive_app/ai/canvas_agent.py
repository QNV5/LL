"""Forward built-in canvas Agent requests to the configured text model."""
import json
from archive_app.ai import ai_config, text
from archive_app.common import Error


def dispatch(handler, method):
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
    with text.open_text(connection, body, timeout=120) as upstream:
        handler.send_response(upstream.status)
        handler.send_header('Content-Type', upstream.headers.get('Content-Type', 'application/json'))
        handler.end_headers()
        while True:
            try:
                chunk = upstream.read1(64 * 1024)
            except OSError:
                handler.close_connection = True
                break
            if not chunk:
                break
            handler.wfile.write(chunk)
            handler.wfile.flush()
