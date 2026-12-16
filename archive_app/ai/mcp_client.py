"""One explicit tool operation per Streamable HTTP connection. No model-initiated calls."""
import json
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.request import Request, build_opener

from archive_app.ai import ai_config, mcp_server, text
from archive_app.common import Error
from archive_app.domain import core


MAX_RESPONSE = 1024 * 1024


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS mcp_connections (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, UNIQUE(project_id,name))''')


def handle(db, method, parts, body):
    if len(parts) not in (3, 4) or parts[0] != 'projects' or parts[2] != 'mcp':
        return NotImplemented
    project = parts[1]
    core.get_project(db, project, write=method != 'GET')
    if len(parts) == 3 and method == 'GET':
        return list(map(dict, db.execute('SELECT id,name,url FROM mcp_connections WHERE project_id=? ORDER BY name', (project,))))
    if len(parts) == 3 and method == 'POST':
        if body.keys() != {'name', 'url'}:
            raise Error(400, '请填写 MCP 名称与地址')
        name = core._text(body['name'], 'MCP 名称', 80, True)
        url = ai_config.validate_url(body['url'])
        key = core.new_id()
        db.execute('INSERT INTO mcp_connections VALUES (?,?,?,?)', (project, key, name, url))
        return {'id': key, 'name': name, 'url': url}
    if len(parts) == 4 and method == 'DELETE':
        get(db, project, parts[3])
        db.execute('DELETE FROM mcp_connections WHERE project_id=? AND id=?', (project, parts[3]))
        return {'removed': True}
    raise Error(405, '不支持此操作')


def get(db, project, key):
    core.get_project(db, project)
    row = db.execute('SELECT url FROM mcp_connections WHERE project_id=? AND id=?', (project, key)).fetchone()
    if not row:
        raise Error(404, '本项目没有这个 MCP 服务')
    return ai_config.validate_url(row['url'])


def _receive(response, rid):
    if response.headers.get_content_type() == 'application/json':
        raw = response.read(MAX_RESPONSE + 1)
        if len(raw) <= MAX_RESPONSE:
            return json.loads(raw)
    elif response.headers.get_content_type() == 'text/event-stream':
        budget, deadline, data = MAX_RESPONSE, time.monotonic() + 30, []
        while budget > 0 and time.monotonic() < deadline:
            line = response.readline(budget + 1)
            budget -= len(line)
            if not line or budget < 0:
                break
            if line.startswith(b'data:'):
                data.append(line[5:].strip())
            elif not line.strip() and data:
                raw = b'\n'.join(data)
                data.clear()
                if raw:
                    message = json.loads(raw)
                    if isinstance(message, dict) and message.get('id') == rid:
                        return message
    raise Error(502, 'MCP 响应过大、超时或格式不受支持')


class Client:
    def __init__(self, url, token):
        self.url = url
        self.opener = build_opener(text.NoRedirect())
        self.headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
        if token:
            self.headers['Authorization'] = 'Bearer ' + token
        self.serial = 0

    def rpc(self, method, params=None, *, notify=False):
        msg = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
        if not notify:
            self.serial += 1
            msg['id'] = self.serial
        request = Request(self.url, json.dumps(msg, allow_nan=False).encode(), self.headers)
        with self.opener.open(request, timeout=20) as response:
            if notify:
                return
            if method == 'initialize':
                sid = response.headers.get('Mcp-Session-Id')
                if sid and re.fullmatch(r'[!-~]{1,1024}', sid):
                    self.headers['Mcp-Session-Id'] = sid
            data = _receive(response, self.serial)
        if not isinstance(data, dict) or data.get('jsonrpc') != '2.0' or data.get('id') != self.serial:
            raise Error(502, 'MCP 回应与请求不匹配')
        if 'error' in data or not isinstance(data.get('result'), dict):
            raise Error(502, f'MCP 请求 {method} 失败，请检查服务和参数')
        return data['result']

    def connect(self):
        response = self.rpc('initialize', {'protocolVersion': mcp_server.VERSIONS[0], 'capabilities': {},
                                           'clientInfo': {'name': 'll-archive', 'version': '1.0'}})
        version = response.get('protocolVersion')
        if version not in mcp_server.VERSIONS:
            raise Error(502, '不兼容的 MCP 协议版本')
        self.headers['MCP-Protocol-Version'] = version
        self.rpc('notifications/initialized', notify=True)

    def close(self):
        if 'Mcp-Session-Id' in self.headers:
            try:
                with self.opener.open(Request(self.url, headers=self.headers, method='DELETE'), timeout=3):
                    pass
            except HTTPError as exc:
                exc.close()
            except (OSError, HTTPException):
                pass

    def tools(self):
        params, tools = {}, []
        for _ in range(10):
            result = self.rpc('tools/list', params)
            if not isinstance(result.get('tools'), list):
                raise Error(502, 'MCP 工具清单无效')
            for tool in result['tools']:
                if not isinstance(tool, dict) or not isinstance(tool.get('name'), str):
                    raise Error(502, 'MCP 工具定义无效')
                tools.append({key: tool.get(key) for key in ('name', 'description', 'inputSchema')})
            if not result.get('nextCursor'):
                return {'tools': tools}
            params = {'cursor': result['nextCursor']}
        raise Error(502, 'MCP 工具清单超过 10 页')


def run(url, action, body):
    if not isinstance(body, dict) or body.keys() - {'token', 'name', 'arguments'}:
        raise Error(400, 'MCP 请求格式无效')
    token = body.get('token', '')
    if not isinstance(token, str) or not re.fullmatch('[!-~]{0,4096}', token):
        raise Error(400, 'MCP 令牌格式无效')
    if action == 'call':
        name = core._text(body.get('name'), '工具名', 256, True)
        if not isinstance(body.get('arguments'), dict):
            raise Error(400, '工具参数应为 JSON 对象')
    elif action != 'tools':
        raise Error(404, '不支持此 MCP 操作')
    client = Client(url, token)
    try:
        client.connect()
        if action == 'tools':
            return client.tools()
        result = client.rpc('tools/call', {'name': name, 'arguments': body['arguments']})
        if result.get('isError'):
            raise Error(502, 'MCP 工具执行失败，请检查参数或服务端状态')
        blocks = result.get('content', [])
        content = '\n'.join(b['text'] for b in blocks if isinstance(b, dict) and b.get('type') == 'text'
                            and isinstance(b.get('text'), str))
        if not content and result.get('structuredContent') is not None:
            content = json.dumps(result['structuredContent'], ensure_ascii=False, allow_nan=False)
        if not content.strip():
            raise Error(502, 'MCP 工具未返回文本或结构化结果')
        return {'text': content[:12000], 'truncated': len(content) > 12000}
    except HTTPError as exc:
        exc.close()
        raise Error(502, f'MCP 服务返回 HTTP {exc.code}，请检查地址和授权') from exc
    except (OSError, HTTPException) as exc:
        raise Error(503, '连接 MCP 服务失败或超时') from exc
    except (ValueError, TypeError, RecursionError) as exc:
        raise Error(502, 'MCP 响应格式无效') from exc
    finally:
        client.close()
