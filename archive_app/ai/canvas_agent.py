"""Forward built-in canvas Agent requests to the configured text model."""
import json
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from archive_app.ai import ai_config
from archive_app.common import Error


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def dispatch(handler, method):
    with ai_config.for_database(handler.server.db_path):
        settings = ai_config.settings()
        if method == 'GET':
            return handler.payload(200, {field: settings[field] for field in ('configured', 'format', 'model')})
        if method != 'POST':
            raise Error(405, '请求方法无效')
        try:
            url, model, key = ai_config.credentials()
        except ValueError as exc:
            raise Error(409, '请先在档案项目设置中配置文本接口') from exc

    body = json.loads(handler.rfile.read(handler.length(32 * 1024 * 1024)))
    if not isinstance(body, dict) or body.get('model') != model or handler.headers.get('X-Archive-Agent-Format') != settings['format']:
        raise Error(409, '档案库文本模型配置已变更，请重试')
    ai_config.apply_reasoning(body, settings)
    headers = {'Content-Type': 'application/json', 'Accept': 'text/event-stream, application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    request = Request(url, json.dumps(body, ensure_ascii=False).encode('utf-8'), headers, method='POST')
    try:
        upstream = build_opener(NoRedirect()).open(request, timeout=120)
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise Error(502, f'文本模型接口返回错误（{status}）') from exc
    except (URLError, OSError) as exc:
        raise Error(502, '无法连接档案库配置的文本接口') from exc
    with upstream:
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
