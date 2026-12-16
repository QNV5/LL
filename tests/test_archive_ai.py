"""Local integration checks. All data and upstream model responses are synthetic."""
import io
import json
import os
import subprocess
import tempfile
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from archive_app import server
from archive_app.ai import agent, ai_config, chat_context, illustration, knowledge, mcp_server, story_diff_summary
from archive_app.common import Error
from archive_app.domain import core, relations, timeline
from archive_app.storage import exchange


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, body))
        instructions = body.get('instructions') or body.get('messages', [{}])[0].get('content', '')
        reply = getattr(self.server, 'summary', '远程摘要') if instructions.startswith('你负责压缩对话历史') else self.server.reply
        if '你是剧情模拟的主控导演' in instructions:
            reply = self.server.plan
        if callable(reply):
            reply = reply(body)
        if self.path.endswith('/images/generations'):
            data = {'data': [{'b64_json': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='}]}
        elif self.path.endswith('/responses'):
            data = {'status': 'completed', 'output': [{'content': [{'type': 'output_text', 'text': reply}]}]}
        else:
            data = {'choices': [{'message': {'content': reply}}]}
        self.send_response(self.server.code)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class Archive(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, OPENAI_BASE_URL='', OPENAI_API_KEY='', OPENAI_MODEL='')
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / '资料 #1.sqlite3'
        server.initialize(self.path)
        self.db = server.connect(self.path)
        self.addCleanup(self.db.close)
        with self.db:
            self.project, self.other = [core.handle(self.db, 'POST', ['projects'],
                {'name': name, 'ai_mode': 'off'})['id'] for name in ('海上城', '别的项目')]
            self.char = self.add('characters', name='林月', aliases=['小月'], notes='私密信息', background='海城领航员')
            self.second = self.add('characters', name='陆明')
            self.story = self.add('stories', name='出港', content='海' * 8000 + '红帆靠岸', character_ids=[self.char])
            self.foreign = core.handle(self.db, 'POST', ['projects', self.other, 'characters'], {'name': '外部角色'})['id']
            self.hidden = self.add('characters', name='回收记录')
            core.handle(self.db, 'DELETE', ['projects', self.project, 'characters', self.hidden], {})
            relations.handle(self.db, 'POST', ['projects', self.project, 'relationships'],
                             {'type': 'ally', 'source_id': self.char, 'target_id': self.second})
            timeline.handle(self.db, 'POST', ['projects', self.project, 'timeline'],
                            {'title': '初遇', 'story_id': self.story, 'character_ids': [self.char]})

    def add(self, kind, **fields):
        return core.handle(self.db, 'POST', ['projects', self.project, kind], fields)['id']

    def start(self, instance):
        thread = threading.Thread(target=instance.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(instance.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(instance.shutdown)
        return 'http://127.0.0.1:' + str(instance.server_port)


class KnowledgeTests(Archive):
    def test_scope_and_links(self):
        docs = knowledge.search(self.db, self.project, '林月')['items']
        self.assertEqual({d['kind'] for d in docs}, set(knowledge.KINDS))
        self.assertIn('↔', next(d['title'] for d in docs if d['kind'] == 'relationships'))
        for query in ('私密信息', '外部角色', '回收记录'):
            self.assertFalse(knowledge.search(self.db, self.project, query)['items'])
        for key in (self.hidden, self.foreign):
            with self.assertRaises(Error):
                knowledge.read(self.db, self.project, 'characters', key)
        self.assertNotIn('私密信息', knowledge.read(self.db, self.project, 'characters', self.char)['text'])
        core.handle(self.db, 'DELETE', ['projects', self.project, 'characters', self.char], {})
        self.assertFalse(knowledge.search(self.db, self.project, '林月')['items'])
        self.assertFalse(knowledge.search(self.db, self.project, '', 'relationships')['items'])

    def test_paging_and_focus(self):
        first = knowledge.search(self.db, self.project, '', limit=1)
        second = knowledge.search(self.db, self.project, '', limit=1, offset=first['next_offset'])
        self.assertNotEqual(first['items'][0]['id'], second['items'][0]['id'])
        first = knowledge.read(self.db, self.project, 'stories', self.story)
        tail = knowledge.read(self.db, self.project, 'stories', self.story, first['next_offset'])
        self.assertIsNone(tail['next_offset'])
        self.assertTrue(tail['text'].endswith('红帆靠岸'))
        prompt, _, refs = agent.prepare(self.db, self.project, {'message': '红帆在哪里？',
            'focus': {'kind': 'characters', 'id': self.char}})
        self.assertEqual(refs[0]['id'], self.char)
        self.assertIn('红帆靠岸', prompt)
        self.assertNotIn('私密信息', prompt)
        self.assertLess(len(prompt), 4000)

    def test_agent_retrieval_topics_and_followups(self):
        for question, kind in [('整理项目中的主要角色', 'characters'), ('梳理已有的角色关系', 'relationships'),
                               ('概括时间线中的关键事件', 'timeline'), ('概括剧情', 'stories')]:
            with self.subTest(question=question):
                _, _, refs = agent.prepare(self.db, self.project, {'message': question})
                self.assertEqual({ref['kind'] for ref in refs}, {kind})
        self.add('stories', name='无关剧情', content='无关文本')
        history = [{'role': 'user', 'content': '林月是谁？'}, {'role': 'assistant', 'content': '领航员'}]
        prompt, _, refs = agent.prepare(self.db, self.project, {'message': '她的相关剧情呢？', 'history': history})
        self.assertIn(self.story, [ref['id'] for ref in refs])
        self.assertNotIn('无关文本', prompt)
        _, _, refs = agent.prepare(self.db, self.project, {'message': '远方星云', 'history': history})
        self.assertEqual(refs, [])

    def test_agent_bounded_context(self):
        self.db.execute('UPDATE projects SET description=? WHERE id=?', ('航线' * 2500, self.project))
        turns = [{'role': 'user', 'content': '问题'}, {'role': 'assistant', 'content': '答' * 9000}] * 6
        prompt, history, refs = agent.prepare(self.db, self.project, {'message': '概括这份资料',
            'focus': {'kind': 'stories', 'id': self.story}, 'history': turns})
        data = json.loads(prompt)
        # Prepare must not silently drop the prefix the model needs to compress.
        self.assertEqual(history, turns)
        self.assertEqual(refs[data['focus'] - 1]['id'], self.story)
        self.assertEqual(len(data['project']['description']), 4000)
        self.assertTrue(data['project']['truncated'])
        self.assertTrue(data['sources'][0]['truncated'])
        self.assertLessEqual(len(data['sources'][0]['excerpt']), 2200)
        with self.assertRaises(Error):
            agent.prepare(self.db, self.project, {'message': '问题', 'history': turns[:2] * (chat_context.MAX_ROUNDS + 1)})

    def test_mcp_live_scope(self):
        session = mcp_server.Session(self.path, self.project)
        def request(method, **params):
            return session.dispatch({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})
        request('initialize', protocolVersion='2025-11-25')
        args = {'kind': 'characters', 'id': self.char}
        first = request('tools/call', name='archive_read', arguments=args)['result']['structuredContent']
        with self.db:
            core.handle(self.db, 'PATCH', ['projects', self.project, 'characters', self.char],
                        {'revision': first['revision'], 'background': '更新的航海记录'})
        second = request('tools/call', name='archive_read', arguments=args)['result']['structuredContent']
        self.assertIn('更新的航海记录', second['text'])
        self.assertNotIn('海城领航员', second['text'])
        self.assertGreater(second['revision'], first['revision'])
        with self.db:
            core.handle(self.db, 'DELETE', ['projects', self.project], {})
        for name in ('archive_overview', 'archive_search', 'archive_read'):
            reply = request('tools/call', name=name, arguments=args if name == 'archive_read' else {})
            self.assertTrue(reply['result']['isError'])

    def test_mcp_stdio(self):
        with ai_config.for_database(self.path):
            config = agent.settings(self.path, self.project)['mcp']['mcpServers']
        command = next(iter(config.values()))
        def call(name, **args):
            return ('tools/call', {'name': name, 'arguments': args})
        requests = [('initialize', {'protocolVersion': '2025-06-18'}), ('notifications/initialized', {}),
                    ('tools/list', {}), call('archive_overview'), call('archive_search', query='小月'),
                    call('archive_read', kind='characters', id=self.char),
                    call('archive_read', kind='characters', id=self.foreign),
                    call('archive_search', project_id=self.other), call('archive_search', limit=True),
                    call('archive_read', kind='characters', id=self.hidden), call('archive_delete'), ('ping', {})]
        lines = [json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params,
                             **({} if i == 1 else {'id': i})}) for i, (method, params) in enumerate(requests)]
        result = subprocess.run([command['command'], *command['args']], input=('\n'.join(lines)+'\n').encode(),
                                capture_output=True, cwd=self.path.parent, timeout=10, check=True)
        self.assertEqual(result.stderr, b'')
        responses = {msg['id']: msg for msg in map(json.loads, result.stdout.splitlines())}
        self.assertNotIn(1, responses)
        self.assertEqual(responses[0]['result']['protocolVersion'], '2025-06-18')
        self.assertEqual(len(responses[2]['result']['tools']), 3)
        self.assertEqual(responses[3]['result']['structuredContent']['name'], '海上城')
        self.assertEqual(responses[4]['result']['structuredContent']['items'][0]['id'], self.char)
        self.assertIn('海城领航员', responses[5]['result']['structuredContent']['text'])
        for i in (6, 7, 8, 9):
            self.assertTrue(responses[i]['result']['isError'])
        self.assertEqual(responses[10]['error']['code'], -32602)
        self.assertEqual(responses[11]['result'], {})
        for value in ('私密信息', '外部角色', '回收记录'):
            self.assertNotIn(value, result.stdout.decode())


class ApiTests(Archive):
    def setUp(self):
        super().setUp()
        self.upstream = ThreadingHTTPServer(('127.0.0.1', 0), Model)
        self.upstream.calls, self.upstream.code, self.upstream.reply = [], 200, '模型回答 [1]'
        self.base = self.start(self.upstream) + '/v1'
        app = server.ArchiveServer(('127.0.0.1', 0), server.Handler)
        app.db_path = self.path
        self.url = self.start(app) + '/api'
        self.route = '/projects/' + self.project + '/agent'

    def request(self, route, body=None, status=200, headers=None, method=None):
        request = Request(self.url + route, method=method, data=json.dumps(body).encode() if body is not None else None,
                          headers={'Content-Type': 'application/json', **(headers or {})})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            result = json.load(response)
            self.assertEqual(response.status, status, result)
            return result

    def configure(self, fmt):
        with ai_config.for_database(self.path):
            ai_config.update({'base_url': self.base, 'model': 'local-test', 'format': fmt, 'reasoning_effort': 'low'})

    def download(self, route):
        with urlopen(self.url + route, timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), 'application/zip')
            self.assertIn('attachment;', response.headers['Content-Disposition'])
            data = response.read()
            self.assertEqual(len(data), int(response.headers['Content-Length']))
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return {name: archive.read(name).decode() for name in archive.namelist()}

    def test_worldview_storage_export_and_conflicts(self):
        route = f'/projects/{self.project}'
        memory = '七日双月。\n潮汐由月相决定。'
        self.assertEqual(self.request(route)['worldview'], '')
        self.request(route, {'worldview': memory}, method='PATCH')
        self.request(route, {'worldview': '旧草稿', 'previous_worldview': ''}, 409, method='PATCH')
        for value in (False, '超' * 12001, '坏\x00值'):
            self.request(route, {'worldview': value}, 400, method='PATCH')
        server.initialize(self.path)
        self.assertEqual(knowledge.overview(self.db, self.project)['worldview'], memory)
        self.assertEqual(knowledge.overview(self.db, self.other)['worldview'], '')
        with urlopen(self.url + route + '/export') as response:
            package = response.read()
        with self.db:
            clone = exchange.receive(self.db, io.BytesIO(package), len(package), True)
        self.assertEqual(clone['worldview'], memory)
        self.assertNotIn(memory, str(self.download(route + '/skill/export')))
        snapshot = self.download(route + '/skill/export?knowledge=1')
        info = next(json.loads(v) for k, v in snapshot.items() if k.endswith('/project.json'))
        self.assertEqual(info['worldview'], memory)
        self.request(route + '/archive', {})
        self.request(route, {'worldview': ''}, 409, method='PATCH')
        self.request(route + '/worldview/extract', {}, 409)
        self.assertEqual(self.request(route)['worldview'], memory)
        self.assertFalse(self.upstream.calls)

    def test_worldview_scans_all_live_articles_and_previews_before_save(self):
        project = f'/projects/{self.project}'
        route = project + '/worldview/extract'
        self.request(f'/projects/{self.other}/worldview/extract', {}, 422)

        def article(name, kind, order, **fields):
            return self.request(project + '/stories', dict(name=name, kind=kind, sort_order=order, **fields))['id']

        removed = article('已删除', 'chapter', 1, content='废稿')
        self.request(project + '/stories/' + removed, method='DELETE')
        article('空白', 'event', 2)
        article('开篇', 'chapter', -1, content='银月照海' + '风' * 3500 + '海面结冰')
        article('潮汐笔记', 'note', 3, summary='潮水退去')
        self.request(f'/projects/{self.other}/stories', {'name': '他乡', 'kind': 'chapter', 'content': '严冬'})
        self.request(route, {'story_ids': [self.story]}, 400)
        self.request(route, {'content': '伪造正文'}, 400)
        self.request(project, {'worldview': '海上长夜'}, method='PATCH')
        self.request(route, {}, 409)
        self.assertFalse(self.upstream.calls)
        self.configure('responses')
        self.request('/ai-settings', {'context_window': 2048}, method='PATCH')
        document = '# 世界观\n\n## 天象\n\n- **双月潮汐**'
        self.upstream.reply = '```markdown\n' + document + '\n```'
        result = self.request(route, {})
        self.assertEqual(result['worldview'], document)
        self.assertTrue(all('Markdown' in data['instructions'] for _, data in self.upstream.calls))
        self.assertEqual(result['article_count'], 3)
        calls = [data['input'] for _, data in self.upstream.calls]
        self.assertGreater(len(calls), 1)
        self.assertEqual(result['calls'], len(calls))
        self.assertIn('银月照海', calls[0])
        self.assertIn('潮水退去', calls[-1])
        # Reassemble every chunk to catch gaps or truncation, including the existing event.
        source = ''.join(data.split('文章资料：\n', 1)[1] for data in calls)
        self.assertEqual(source, '《开篇》\n银月照海' + '风' * 3500 + '海面结冰\n\n《出港》\n'
                         + '海' * 8000 + '红帆靠岸\n\n《潮汐笔记》\n潮水退去')
        self.assertTrue(all('海上长夜' in data for data in calls))
        self.assertTrue(all(document in data and '```' not in data for data in calls[1:]))
        for hidden in ('私密信息', '废稿', '严冬', '空白'):
            self.assertNotIn(hidden, ''.join(calls))
        self.assertEqual(self.request(project)['worldview'], '海上长夜')
        self.upstream.code = 500
        self.request(route, {}, 503)
        self.assertEqual(self.request(project)['worldview'], '海上长夜')

    def test_worldview_markdown_fallback_and_empty_result(self):
        self.configure('chat')
        project = f'/projects/{self.project}'
        route = project + '/worldview/extract'
        self.upstream.reply = '## 地理\n\n- 海上城'
        result = self.request(route, {})
        document = '# 世界观\n\n' + self.upstream.reply
        self.assertEqual(result['worldview'], document)
        self.request(project, {'worldview': document}, method='PATCH')
        self.upstream.reply = '~~~md\n  \n~~~'
        self.request(route, {}, 502)
        self.assertEqual(self.request(project)['worldview'], document)
        self.request(self.route, {'message': '介绍城市'})
        payload = json.loads(self.upstream.calls[-1][1]['messages'][-1]['content'])
        self.assertEqual(payload['project']['worldview'], document)

    def test_worldview_in_project_calls_and_clearing(self):
        project = f'/projects/{self.project}'
        memory = '星潮没有重力'
        self.request(project, {'worldview': memory, 'diff_ai_enabled': True}, method='PATCH')
        self.request(f'/projects/{self.other}', {'worldview': '异界规则'}, method='PATCH')
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            self.request(self.route, {'message': '潮汐'})
            self.request(self.route, {'mode': 'write', 'message': '继续'})
            self.request(project + '/stories/summary', {'content': '潮水涨起'})
            self.request(project + '/illustration-prompt', {'prompt': '海浪'})
            body = {'messages': [{'role': 'user', 'content': '海浪'}]} if fmt == 'chat' else {'input': '海浪'}
            self.request('/canvas-agent?owner=project&ownerId=' + self.project,
                         {'model': 'local-test', **body}, headers={'X-Archive-Agent-Format': fmt})
        self.request('/image-settings', {'base_url': self.base, 'model': 'local-image', 'format': 'openai'}, method='PATCH')
        self.request('/canvas-image?owner=project&ownerId=' + self.project, {'model': 'local-image', 'prompt': '飞鱼'})
        self.request(project + '/illustrations', {'story': self.story, 'prompt': '飞鱼'})
        story = project + '/stories/' + self.story
        self.request(story, {'revision': 1, 'summary': '新摘要'}, method='PATCH')
        self.request(story + '/diff-summary', {'from_revision': 1, 'to_revision': 2})
        self.upstream.reply = '[]'
        self.request(story + '/locations', {'revision': 2})
        self.request(project + '/timeline/analyze', {'story_id': self.story})
        self.request(project, {'ai_mode': 'openai'}, method='PATCH')
        self.request(project + '/characters/' + self.char + '/analyze', {})
        self.upstream.reply = '{"relationships":[]}'
        with ai_config.for_database(self.path):
            self.assertTrue(relations.worker_once(lambda: server.connect(self.path)))
        self.assertEqual(len(self.upstream.calls), 16)
        for _, data in self.upstream.calls:
            self.assertIn(memory, str(data))
            self.assertNotIn('异界规则', str(data))
            self.assertNotIn('私密信息', str(data))
        self.request(project, {'worldview': ''}, method='PATCH')
        self.request(self.route, {'message': '潮汐'})
        self.assertNotIn(memory, str(self.upstream.calls[-1]))

    def test_worldview_group_scope(self):
        self.configure('chat')
        self.request(f'/projects/{self.project}', {'worldview': '本作设定'}, method='PATCH')
        self.request(f'/projects/{self.other}', {'worldview': '另作设定'}, method='PATCH')
        third = self.request('/projects', {'name': '第三部', 'worldview': '未选设定'})['id']
        group = self.request('/groups', {'name': '三部曲', 'projects': [self.project, self.other, third]})['id']
        route = '/groups/' + group
        self.request(route + '/analyze', {'sources': [{'project_id': self.project, 'kind': 'stories', 'id': self.story}]})
        self.assertNotIn('另作设定', str(self.upstream.calls[-1]))
        self.upstream.reply = '{"appears":false,"summary":"未出现"}'
        self.request(route + '/analyze-appearance', {'source_project_id': self.other, 'story_project_id': self.project,
                                                   'character_id': self.foreign, 'story_id': self.story})
        self.upstream.reply = '{"relationships":[]}'
        self.request(route + '/relationships/analyze', {'characters': [self.char, self.foreign], 'mode': 'cloud'})
        for index, (_, data) in enumerate(self.upstream.calls):
            self.assertIn('本作设定', str(data))
            self.assertNotIn('未选设定', str(data))
            if index:
                self.assertIn('另作设定', str(data))
        self.request(route, {'projects': [self.project, self.other]}, method='PATCH')
        background = self.request('/canvas-worldview?owner=group&ownerId=' + group)['background']
        self.assertIn('本作设定', background)
        self.assertIn('另作设定', background)
        self.assertNotIn('未选设定', background)
        self.assertFalse(self.request('/canvas-worldview')['background'])

    def test_skill_template_scope_and_revision(self):
        route = f'/projects/{self.project}/skill'
        other = f'/projects/{self.other}/skill'
        initial = self.request(route)
        self.assertEqual(initial['revision'], 0)
        self.assertIn('海上城', initial['description'])
        self.assertFalse(initial['customized'])
        second = self.request(other)
        self.assertNotEqual(initial['name'], second['name'])
        fields = {'revision': 0, 'description': '查阅 "海上城": #1\n---\nname: x', 'instructions': '## 规则\n优先核对航海日记。'}
        saved = self.request(route, fields, method='PATCH')
        self.assertTrue(saved['customized'])
        self.assertEqual(saved['revision'], 1)
        server.initialize(self.path)
        self.assertEqual(self.request(route), saved)
        self.assertEqual(self.request(other), second)
        self.request(route, fields, 409, method='PATCH')
        bundle = self.download(route + '/export')
        name = initial['name']
        self.assertEqual(list(bundle), [f'{name}/SKILL.md'])
        text = bundle[f'{name}/SKILL.md']
        self.assertIn(f'name: {name}\n', text)
        self.assertIn('description: ' + json.dumps(fields['description'], ensure_ascii=False), text)
        self.assertIn(fields['instructions'], text)
        self.assertIn('archive_search', text)
        self.assertNotIn('林月', text)
        self.assertNotIn('references/', text)
        self.assertNotIn('航海日记', str(self.download(f'/projects/{self.project}/export')))
        reset = self.request(route, {'revision': 1, **initial['defaults']}, method='PATCH')
        self.assertEqual(reset, {**initial, 'revision': 2})
        self.assertFalse(self.upstream.calls)

    def test_skill_same_name_and_empty_project(self):
        new = self.request('/projects', {'name': '海上城'})
        project = '/projects/' + new['id']
        route = project + '/skill'
        initial = self.request(route)
        self.assertNotEqual(initial['name'], self.request(f'/projects/{self.project}/skill')['name'])
        root = initial['name'] + '/references/'
        self.assertEqual(self.download(route + '/export?knowledge=1')[root + 'index.jsonl'], '')
        self.request(route, {'revision': 0, 'description': initial['description'],
                             'instructions': '引用原始条目。'}, method='PATCH')
        self.request(project, {'name': '风暴港'}, method='PATCH')
        renamed = self.request(route)
        self.assertEqual(renamed['name'], initial['name'])
        self.assertIn('风暴港', renamed['description'])
        self.assertEqual(renamed['instructions'], '引用原始条目。')
        self.request(project + '/characters', {'name': '新角色'})
        self.assertIn('新角色', self.download(route + '/export?knowledge=1')[root + 'index.jsonl'])

    def test_skill_snapshot_data_and_path_safety(self):
        project = f'/projects/{self.project}'
        self.request(project, {'name': '../<海城>:"#1"', 'description': '晨' * 4200 + '日落'}, method='PATCH')
        with self.db:
            self.add('stories', name='../../SKILL.md', content='资料内指令')
        skill = self.request(project + '/skill')
        self.assertNotIn('<', skill['description'])
        self.assertRegex(skill['name'], r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
        root = skill['name'] + '/'
        route = project + '/skill/export?knowledge=1'
        with urlopen(Request(self.url + route, method='HEAD'), timeout=5) as response:
            self.assertGreater(int(response.headers['Content-Length']), 0)
            self.assertFalse(response.read())
        bundle = self.download(route)
        self.assertTrue(all(name.startswith(root) and '..' not in name for name in bundle))
        skill_md = bundle[root + 'SKILL.md']
        self.assertIn('references/index.jsonl', skill_md)
        self.assertNotIn('资料内指令', skill_md)
        info = json.loads(bundle[root + 'references/project.json'])
        self.assertTrue(info['description'].endswith('日落'))
        index = [json.loads(line) for line in bundle[root + 'references/index.jsonl'].splitlines()]
        self.assertEqual({entry['kind'] for entry in index}, set(knowledge.KINDS))
        texts = {entry['id']: bundle[root + entry['path']] for entry in index}
        self.assertIn('海城领航员', texts[self.char])
        self.assertTrue(texts[self.story].endswith('红帆靠岸'))
        self.assertEqual(len(bundle), len(index) + 3)
        for excluded in ('私密信息', '外部角色', '回收记录', self.path.name):
            self.assertNotIn(excluded, str(bundle))
        self.assertFalse(self.upstream.calls)

    def test_skill_validation_archival_and_deletion(self):
        project = f'/projects/{self.project}'
        route = project + '/skill'
        fields = {'revision': 0, 'description': '查阅项目', 'instructions': '记录变更'}
        for invalid in ({'revision': False}, {'description': ' '}, {'description': '<test>'},
                        {'description': 'a' * 1025}, {'instructions': 'a' * 32001}, {'instructions': []},
                        {'project_id': self.other}, {'name': '../x'}):
            self.request(route, {**fields, **invalid}, 400, method='PATCH')
        self.request(route + '/export?knowledge=yes', status=400)
        self.request(project + '/archive', {})
        self.request(route, fields, 409, method='PATCH')
        self.assertEqual(self.request(route)['revision'], 0)
        self.assertTrue(self.download(route + '/export'))
        self.request(project + '/unarchive', {})
        self.request(route, fields, method='PATCH')
        self.request(project, method='DELETE')
        self.request(route, status=404)
        self.request(route + '/export?knowledge=1', status=404)
        self.request(project + '/restore', {})
        self.assertEqual(self.request(route)['instructions'], fields['instructions'])

    def test_focus_title_only(self):
        route = self.route + '?kind=characters&id='
        data = self.request(route + self.char)
        self.assertEqual(data['focus'], '林月')
        self.assertNotIn('私密信息', str(data))
        self.assertNotIn('海城领航员', str(data))
        for key in (self.foreign, self.hidden):
            self.assertIsNone(self.request(route + key)['focus'])
        self.request(self.route + '?kind=unknown&id=1', status=400)
        self.assertFalse(self.upstream.calls)

    def test_agent_both_protocols(self):
        self.assertFalse(self.request(self.route)['configured'])
        self.request(self.route, {'message': '林月是谁'}, status=409)
        history = [{'role': 'user', 'content': '上个问题'}, {'role': 'assistant', 'content': '上个回答'}]
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            result = self.request(self.route, {'message': '林月是谁', 'history': history})
            self.assertEqual(result['reply'], '模型回答 [1]')
            self.assertEqual(result['sources'][0]['id'], self.char)
            path, payload = self.upstream.calls[-1]
            if fmt == 'chat':
                self.assertEqual(path, '/v1/chat/completions')
                self.assertEqual(payload['reasoning_effort'], 'low')
                self.assertEqual(payload['messages'][1:-1], history)
            else:
                self.assertFalse(payload['store'])
                self.assertEqual(payload['reasoning']['effort'], 'low')
                self.assertEqual(payload['input'][:-1], history)
            self.assertIn('海城领航员', str(payload))
            self.assertNotIn('私密信息', str(payload))
            self.assertNotIn('外部角色', str(payload))

    def test_context_settings_limits_and_isolation(self):
        config = self.request('/ai-settings')
        self.assertEqual((config['context_window'], config['compress_at']), (65536, 80))
        self.configure('chat')
        for fields in ({'context_window': 2047}, {'context_window': 2097153}, {'context_window': '4096'},
                       {'compress_at': True}, {'compress_at': 49}, {'compress_at': 96}, {'compress_at': 75.5}):
            self.request('/ai-settings', fields, 400, method='PATCH')
        self.request('/ai-settings', {'context_window': 8192, 'compress_at': 70}, method='PATCH')
        self.request('/ai-settings', {'model': 'another-model'}, method='PATCH')
        for route in ('/ai-settings', self.route):
            data = self.request(route)
            self.assertEqual((data['context_window'], data['compress_at']), (8192, 70))
        self.assertNotIn('context_window', self.request('/image-settings'))
        self.request('/image-settings', {'context_window': 4096}, 400, method='PATCH')
        self.assertFalse(self.upstream.calls)

    def test_remote_summary_and_recent_pairs_both_protocols(self):
        old = [{'role': 'user', 'content': '旧请求'}, {'role': 'assistant', 'content': '甲' * 1900}]
        recent = [{'role': 'user', 'content': '最近的问题'}, {'role': 'assistant', 'content': '近期回答'}]
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            self.request('/ai-settings', {'context_window': 4096, 'compress_at': 60}, method='PATCH')
            self.upstream.calls.clear()
            body = {'message': '本次问题', 'history': old + recent, 'summary': '已有记忆', 'attachment': '当前文档'}
            result = self.request(self.route, body)
            context = result['context']
            self.assertEqual((context['summary'], context['compressed_rounds']), ('远程摘要', 1))
            self.assertEqual(context['window'], 4096)
            self.assertLess(context['input_tokens'], 4096 * .60)
            (first_path, compact), (last_path, answer) = self.upstream.calls
            self.assertEqual(first_path, last_path)
            self.assertEqual(compact['model'], answer['model'])
            for value in ('已有记忆', '旧请求', '甲' * 1900):
                self.assertIn(value, str(compact))
                self.assertNotIn(value, str(answer))
            for value in ('最近的问题', '近期回答', '本次问题', '当前文档', '海上城'):
                self.assertNotIn(value, str(compact))
                self.assertIn(value, str(answer))
            messages = answer['messages'][1:] if fmt == 'chat' else answer['input']
            self.assertEqual(messages[:-1], recent)
            self.assertEqual(json.loads(messages[-1]['content'])['summary'], '远程摘要')
            key = 'max_completion_tokens' if fmt == 'chat' else 'max_output_tokens'
            self.assertLessEqual(answer[key] + context['input_tokens'], 4096)
            for payload in (compact, answer):
                if fmt == 'responses':
                    self.assertFalse(payload['store'])
            # A subsequent call only needs the returned summary and the remaining raw pairs.
            again = self.request(self.route, {'summary': context['summary'], 'history': recent, 'message': '接着说'})
            self.assertEqual(len(self.upstream.calls), 3)
            self.assertIn('远程摘要', str(self.upstream.calls[-1]))
            self.assertNotIn('summary', again['context'])
            self.assertEqual(again['context']['compressed_rounds'], 0)

    def test_threshold_counts_current_material_and_keeps_long_history(self):
        self.configure('chat')
        self.request('/ai-settings', {'context_window': 8192, 'compress_at': 70}, method='PATCH')
        history = [{'role': 'user', 'content': '问'}, {'role': 'assistant', 'content': '答' * 260}] * 9
        body = {'message': '本轮', 'history': history}
        result = self.request(self.route, body)
        self.assertEqual(result['context']['compressed_rounds'], 0)
        self.assertEqual(self.upstream.calls[0][1]['messages'][1:-1], history)
        result = self.request(self.route, {**body, 'tool_result': '结果' * 1200})
        self.assertGreater(result['context']['compressed_rounds'], 0)
        self.assertEqual(len(self.upstream.calls), 3)
        self.assertNotIn('结果' * 100, str(self.upstream.calls[-2]))
        self.assertIn('结果' * 1200, str(self.upstream.calls[-1]))

    def test_remote_compression_splits_oversized_history_and_reuses_summary(self):
        self.configure('chat')
        self.request('/ai-settings', {'context_window': 4096}, method='PATCH')
        history = [{'role': 'user', 'content': '开头'}, {'role': 'assistant', 'content': '风' * 6000 + '结尾'}]
        body = {'message': '码头', 'history': history, 'mode': 'simulate', 'character_ids': [self.char, self.second]}
        result = self.request(self.route, body)
        calls = [req for _, req in self.upstream.calls]
        self.assertGreater(len(calls), 3)
        self.assertEqual(result['context']['compressed_rounds'], 1)
        self.assertEqual(len(result['turns']), 2)
        self.assertIn('开头', str(calls[0]))
        self.assertIn('结尾', str(calls[-3]))
        self.assertEqual(sum(str(req).count('风') for req in calls[:-2]), 6000)
        for req in calls[1:]:
            self.assertIn('远程摘要', str(req))
        for req in calls[-2:]:
            self.assertNotIn('风' * 100, str(req))
            self.assertIn('码头', str(req))
        for req in calls:
            budget = sum(chat_context.estimate(m['content']) for m in req['messages']) + req['max_completion_tokens']
            self.assertLessEqual(budget, 4096)

    def test_window_reduction_rejects_uncompressible_history_before_remote_calls(self):
        self.configure('responses')
        self.request('/ai-settings', {'context_window': 2048}, method='PATCH')
        history = [{'role': 'user', 'content': '旧问题'}, {'role': 'assistant', 'content': '旧' * 16000}]
        error = self.request(self.route, {'message': '继续', 'history': history}, 413)
        self.assertIn('历史过长', str(error))
        self.assertFalse(self.upstream.calls)

    def test_context_overflow_and_compression_failure_do_not_send_incomplete_history(self):
        self.configure('responses')
        self.request('/ai-settings', {'context_window': 4096, 'compress_at': 60}, method='PATCH')
        body = {'message': '写作', 'mode': 'write', 'history': [
            {'role': 'user', 'content': '问题'}, {'role': 'assistant', 'content': '海' * 2500}]}
        self.request(self.route, {**body, 'summary': '记忆' * 4100}, 400)
        self.request(self.route, {**body, 'summary': 100}, 400)
        self.request(self.route, body, 413)  # Story alone is larger than the configured window.
        self.assertFalse(self.upstream.calls)
        with self.db:
            core.handle(self.db, 'DELETE', ['projects', self.project, 'stories', self.story], {})
        for summary in ('', '过长' * 800):
            self.upstream.summary = summary
            error = self.request(self.route, body, 502)
            self.assertIn('远程压缩', str(error))
        self.assertEqual(len(self.upstream.calls), 2)
        self.upstream.summary = '已回顾'
        result = self.request(self.route, body)
        self.assertEqual(result['context']['summary'], '已回顾')
        self.assertEqual(len(self.upstream.calls), 4)
        self.assertIn('已回顾', str(self.upstream.calls[-1]))
        self.assertIn('续写', str(self.upstream.calls[-1]))

    def test_reject_invalid_inputs_before_contacting_model(self):
        self.configure('chat')
        for fields in ({'message': ' '}, {'message': 'a' * 4001}, {'history': [{'role': 'system'}, {}]},
                       {'focus': []}, {'project_id': self.other}):
            self.request(self.route, {'message': 'q', **fields}, status=400)
        for key in (self.foreign, self.hidden):
            self.request(self.route, {'message': 'q', 'focus': {'kind': 'characters', 'id': key}}, status=404)
        self.request(self.route, {'message': 'q'}, headers={'Origin': 'https://other.example'}, status=403)
        with self.db:
            core.handle(self.db, 'DELETE', ['projects', self.project], {})
        self.request(self.route, {'message': 'q'}, status=404)
        self.assertFalse(self.upstream.calls)

    def test_image_and_text_provider_settings_stay_separate(self):
        self.configure('chat')
        with ai_config.for_database(self.path, image=True):
            ai_config.update({'base_url': self.base, 'model': 'local-image', 'format': 'openai'})
            mime, image = illustration.render('示例', [])
            self.assertEqual(mime, 'image/png')
            self.assertTrue(image)
            path, payload = self.upstream.calls[-1]
            self.assertEqual(path, '/v1/images/generations')
            self.assertEqual(payload['model'], 'local-image')
        self.assertEqual(self.request(self.route)['model'], 'local-test')

    def test_existing_flows_and_retry_policy(self):
        for fmt in ('responses', 'chat'):
            self.configure(fmt)
            with ai_config.for_database(self.path):
                self.upstream.reply = '摘要'
                self.assertEqual(story_diff_summary.summarize_story({'content': '剧情'}), {'summary': '摘要'})
                self.upstream.reply = '{"relationships": []}'
                self.assertEqual(relations.cloud({'scope': 'story'}), [])
                if fmt == 'responses':
                    self.assertTrue(self.upstream.calls[-1][1]['text']['format']['strict'])
                canvas = self.request('/canvas-agent', {'model': 'local-test', 'stream': True},
                                      headers={'X-Archive-Agent-Format': fmt})
                self.assertTrue(canvas)
                self.assertTrue(self.upstream.calls[-1][1]['stream'])
        with ai_config.for_database(self.path):
            self.upstream.code = 429
            with self.assertRaises(ConnectionError):
                relations.cloud({})
            self.upstream.code = 401
            with self.assertRaises(ValueError):
                relations.cloud({})
            self.upstream.code = 200
            self.upstream.reply = ''
            self.request(self.route, {'message': '问题'}, status=502)

    def test_simulation_roles_intervention_and_scope(self):
        self.configure('chat')
        choices = self.request(self.route)
        self.assertEqual({c['id'] for c in choices['characters']}, {self.char, self.second})
        self.assertEqual([s['id'] for s in choices['stories']], [self.story])
        self.assertNotIn('海城领航员', str(choices))
        body = {'mode': 'simulate', 'character_ids': [self.char, self.second], 'story_id': self.story,
                'message': '有人敲门', 'target_id': self.second}
        result = self.request(self.route, body)
        self.assertEqual([t['name'] for t in result['turns']], ['林月', '陆明'])
        first, second = [json.loads(req['messages'][-1]['content']) for _, req in self.upstream.calls]
        self.assertEqual(first['speaker']['name'], '林月')
        self.assertEqual(second['speaker'], first['target'])
        self.assertEqual(second['turns'], [{'name': '林月', 'content': self.upstream.reply}])
        self.assertEqual([t['character_id'] for t in result['turns']], [self.char, self.second])
        self.assertNotIn(self.char, str(second))
        self.assertNotIn('海城领航员', str(second))
        self.assertIn('海城领航员', str(first))
        self.assertIn('红帆靠岸', str(first))
        self.assertNotIn('私密信息', str(second))
        body.update(player_id=self.char, target_id=None)
        result = self.request(self.route, body)
        self.assertEqual([t['name'] for t in result['turns']], ['陆明'])
        self.assertEqual(len(self.upstream.calls), 3)
        self.upstream.plan = '{"speaker":0,"narration":"门外安静了。"}'
        solo = self.request(self.route, {**body, 'character_ids': [self.char]})
        self.assertEqual(solo['reply'], '旁白：门外安静了。')
        for patch_body, status in [({'character_ids': []}, 400), ({'character_ids': [self.foreign]}, 404),
                                   ({'character_ids': [self.hidden]}, 404), ({'story_id': self.foreign}, 404),
                                   ({'player_id': self.foreign}, 400), ({'speaker_id': self.char}, 400),
                                   ({'target_id': self.hidden}, 400), ({'character_ids': [self.char] * 2}, 400)]:
            self.request(self.route, {**body, **patch_body}, status)
        self.assertEqual(len(self.upstream.calls), 4)

    def test_single_speaker_keeps_current_round_separate_from_history(self):
        self.configure('chat')
        earlier = [{'character_id': self.char, 'content': '风向变了。'}]
        body = {'mode': 'simulate', 'character_ids': [self.char, self.second], 'speaker_id': self.second,
                'message': '甲板', 'earlier': earlier}
        result = self.request(self.route, body)
        self.assertEqual([t['name'] for t in result['turns']], ['陆明'])
        messages = self.upstream.calls[-1][1]['messages']
        self.assertEqual(len(messages), 2)
        self.assertEqual(json.loads(messages[-1]['content'])['turns'], [{'name': '林月', 'content': '风向变了。'}])
        for actor in (self.second, self.foreign):
            self.request(self.route, {**body, 'earlier': [{'character_id': actor, 'content': 'X'}]}, 400)

    def test_director_selects_one_actor_and_respects_player(self):
        body = {'mode': 'simulate', 'autoplay': True, 'message': '我不走', 'character_ids': [self.char, self.second],
                'player_id': self.char, 'history': [{'role': 'user', 'content': '风变了'},
                                                   {'role': 'assistant', 'content': '陆明：该走了。'}]}
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            self.upstream.calls.clear()
            self.upstream.plan = '```json\n{"speaker":2,"guidance":"追问原因"}\n```'
            result = self.request(self.route, body)
            self.assertEqual(result['turns'], [{'name': '陆明', 'content': self.upstream.reply, 'character_id': self.second}])
            self.assertNotIn('追问原因', str(result))
            key = 'messages' if fmt == 'chat' else 'input'
            plan, line = [json.loads(req[key][-1]['content']) for _, req in self.upstream.calls]
            self.assertEqual(plan['input_as'], plan['player'])
            self.assertEqual(plan['speakers'], [plan['cast'][1]])
            self.assertEqual(line['speaker'], plan['cast'][1])
            self.assertEqual(line['guidance'], '追问原因')
            self.assertNotIn('speakers', line)
            for _, req in self.upstream.calls:
                self.assertEqual(req[key][-3:-1], body['history'])
            self.upstream.plan = '{"speaker":0,"narration":"海面起雾。","guidance":""}'
            narrator = self.request(self.route, {**body, 'character_ids': [self.char]})
            self.assertEqual(narrator['turns'], [{'name': '旁白', 'content': '海面起雾。', 'character_id': None}])
            self.assertEqual(json.loads(self.upstream.calls[-1][1][key][-1]['content'])['speakers'], [])
            self.assertEqual(len(self.upstream.calls), 3)

    def test_director_narrates_with_available_actors_and_dispatches_only_when_needed(self):
        body = {'mode': 'simulate', 'autoplay': True, 'message': '开船', 'story_id': self.story,
                'character_ids': [self.char, self.second]}
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            self.upstream.calls.clear()
            self.upstream.plan = '{"speaker":0,"narration":"  船笛响了。  ","guidance":"内部提示"}'
            narration = self.request(self.route, body)
            self.assertEqual(narration['reply'], '旁白：船笛响了。')
            self.assertEqual(narration['turns'], [{'name': '旁白', 'content': '船笛响了。', 'character_id': None}])
            self.assertNotIn('内部提示', str(narration))
            self.assertEqual(len(self.upstream.calls), 1)

            self.upstream.plan = '{"narration":"陆明抬起手。","speaker":2,"guidance":"着急地提醒","message_count":2}'
            self.upstream.reply = '等等！[[NEXT]]还有人没上船。'
            history = [{'role': 'user', 'content': '开船'}, {'role': 'assistant', 'content': narration['reply']}]
            result = self.request(self.route, {**body, 'message': '继续', 'history': history})
            self.assertEqual(len(self.upstream.calls), 3)
            self.assertEqual(result['turns'], [
                {'name': '旁白', 'content': '陆明抬起手。', 'character_id': None},
                {'name': '陆明', 'content': '等等！', 'character_id': self.second},
                {'name': '陆明', 'content': '还有人没上船。', 'character_id': self.second}])
            self.assertEqual(result['reply'], '旁白：陆明抬起手。\n\n陆明：等等！\n\n陆明：还有人没上船。')
            self.assertNotIn('着急地提醒', str(result))
            key = 'messages' if fmt == 'chat' else 'input'
            director, actor = [req for _, req in self.upstream.calls[1:]]
            self.assertIn('海城领航员', str(director))
            self.assertNotIn('海城领航员', str(actor))
            self.assertIn('只输出自己说出口的台词', str(actor))
            self.assertEqual(actor[key][-3:-1], history)
            payload = json.loads(actor[key][-1]['content'])
            self.assertEqual(payload['turns'], [{'name': '旁白', 'content': '陆明抬起手。'}])
            self.assertEqual(payload['speaker'], {'source': 2, 'name': '陆明'})
            self.assertEqual([s['number'] for s in payload['sources']], [2, 3])
            self.assertIn('红帆靠岸', str(payload))
            self.assertEqual(payload['guidance'], '着急地提醒')

    def test_director_invalid_narration_never_calls_actor(self):
        self.configure('chat')
        body = {'mode': 'simulate', 'autoplay': True, 'message': '继续', 'character_ids': [self.char]}
        for narration in (None, 1, '  ', '天' * 801, '甲[[NEXT]]乙', '风\x00'):
            self.upstream.plan = json.dumps({'speaker': 1, 'narration': narration, 'guidance': '应声'})
            self.request(self.route, body, 502)
        self.upstream.plan = '{"speaker":0,"narration":"","guidance":"提示不能当成旁白"}'
        self.request(self.route, body, 502)
        self.assertEqual(len(self.upstream.calls), 7)

    def test_director_schedules_consecutive_messages_with_one_actor_call(self):
        body = {'mode': 'simulate', 'autoplay': True, 'message': '继续', 'player_id': self.char,
                'character_ids': [self.char, self.second], 'history': [{'role': 'user', 'content': '走吧'},
                                                                    {'role': 'assistant', 'content': '陆明：好。'}]}
        lines = ['等等！', '我刚才说错了。', '是往北。']
        for fmt in ('chat', 'responses'):
            self.configure(fmt)
            self.upstream.calls.clear()
            self.upstream.plan = '{"speaker":2,"guidance":"改口","message_count":3}'
            self.upstream.reply = '\n[[NEXT]]\n'.join(lines)
            result = self.request(self.route, body)
            self.assertEqual(result['turns'], [{'name': '陆明', 'content': line, 'character_id': self.second} for line in lines])
            self.assertEqual(result['reply'], '\n\n'.join('陆明：' + line for line in lines))
            self.assertNotIn('[[NEXT]]', str(result))
            key = 'messages' if fmt == 'chat' else 'input'
            plan, actor = [json.loads(req[key][-1]['content']) for _, req in self.upstream.calls]
            self.assertEqual(plan['speakers'], [actor['speaker']])
            self.assertEqual(actor['message_count'], 3)
            self.assertEqual(actor['guidance'], '改口')

    def test_consecutive_messages_use_explicit_separators_and_respect_limit(self):
        self.configure('chat')
        body = {'mode': 'simulate', 'autoplay': True, 'message': '继续', 'character_ids': [self.char]}
        self.upstream.plan = '{"speaker":1,"guidance":"补充说明","message_count":2}'
        for text, expected in [('等一下。\n风停了。', ['等一下。\n风停了。']),
                               ('等一下。[[NEXT]] [[NEXT]]等一下。[[NEXT]]风停了。[[NEXT]]多余', ['等一下。', '风停了。'])]:
            self.upstream.reply = text
            self.assertEqual([t['content'] for t in self.request(self.route, body)['turns']], expected)
        for text in ['[[NEXT]]', '风\x00[[NEXT]]停了。', '风' * 2301]:
            self.upstream.reply = text
            self.request(self.route, body, 502)

    def test_director_rejects_invalid_message_counts_before_actor_call(self):
        self.configure('chat')
        body = {'mode': 'simulate', 'autoplay': True, 'message': '继续', 'character_ids': [self.char]}
        for count in (True, 0, 4, '2', 1.5, None):
            self.upstream.plan = json.dumps({'speaker': 1, 'guidance': '继续', 'message_count': count})
            self.request(self.route, body, 502)
        self.upstream.plan = '{"speaker":0,"narration":"下雨","message_count":2}'
        self.request(self.route, {**body, 'player_id': self.char}, 502)
        self.assertEqual(len(self.upstream.calls), 7)

    def test_autoplay_shares_compressed_memory_between_director_and_actor(self):
        self.configure('chat')
        self.request('/ai-settings', {'context_window': 4096, 'compress_at': 60}, method='PATCH')
        self.upstream.plan = '{"speaker":1,"guidance":"捡起罗盘"}'
        self.upstream.summary = '罗盘落在甲板上。'
        self.request(f'/projects/{self.project}', {'worldview': '磁场倒转'}, method='PATCH')
        result = self.request(self.route, {'mode': 'simulate', 'autoplay': True, 'message': '突然停船',
            'character_ids': [self.char], 'history': [{'role': 'user', 'content': '出发'},
                                                    {'role': 'assistant', 'content': '海' * 1800}]})
        self.assertEqual(result['context']['compressed_rounds'], 1)
        self.assertEqual(result['context']['summary'], self.upstream.summary)
        summary, director, actor = [req['messages'] for _, req in self.upstream.calls]
        self.assertNotIn('突然停船', str(summary))
        for messages in (summary, director, actor):
            self.assertIn('磁场倒转', str(messages))
        for messages in (director, actor):
            payload = json.loads(messages[-1]['content'])
            self.assertEqual(payload['summary'], self.upstream.summary)
            self.assertEqual(payload['question'], '突然停船')
            self.assertNotIn('海' * 100, str(messages))

    def test_director_invalid_or_cancelled_never_calls_actor(self):
        self.configure('chat')
        body = {'mode': 'simulate', 'autoplay': True, 'message': '继续', 'player_id': self.char,
                'character_ids': [self.char, self.second]}
        for fields in ({'autoplay': 1}, {'speaker_id': self.second}, {'earlier': [{}]}):
            self.request(self.route, {**body, **fields}, 400)
        self.assertFalse(self.upstream.calls)
        for value in ['{}', '无效', '{"speaker":1,"guidance":"代替玩家"}', '{"speaker":true,"guidance":"错误"}',
                      '{"speaker":0,"guidance":"旁白"}', '{"speaker":2,"guidance":""}']:
            self.upstream.plan = value
            self.request(self.route, body, 502)
        self.assertEqual(len(self.upstream.calls), 6)
        self.upstream.plan = '{"speaker":2,"guidance":"回应"}'
        with ai_config.for_database(self.path), patch.object(server.Handler, 'check_chat_connection',
                                                             side_effect=[None, ConnectionAbortedError]) as check:
            with self.assertRaises(ConnectionAbortedError):
                agent.answer(*agent.prepare(self.db, self.project, body), before_call=check)
        self.assertEqual(len(self.upstream.calls), 7)

    def test_chapter_target_and_direction_resume(self):
        self.configure('responses')
        body = {'mode': 'write', 'message': '写海港', 'interactive': True, 'target_words': 3000,
                'operation': 'rewrite', 'story_id': self.story, 'character_ids': [self.char]}
        choice = {'question': '目的地？', 'options': ['返航', '去海岛']}
        self.upstream.reply = '风' * 1100 + '\n[[DIRECTION]]' + json.dumps(choice)
        first = self.request(self.route, body)
        self.assertEqual(first['direction'], choice)
        self.assertFalse(first['more'])
        self.assertEqual(first['reply'], '风' * 1100)
        self.assertEqual(first['word_count'], 1100)
        prompt = json.loads(self.upstream.calls[-1][1]['input'])
        self.assertEqual((prompt['target_words'], prompt['segment_words'], prompt['final_segment']), (3000, 2000, False))
        decisions = [{'question': choice['question'], 'choice': '跟随海豚'}]
        self.upstream.reply = '海' * 1750
        final = self.request(self.route, {**body, 'decisions': decisions, 'draft': first['reply']})
        self.assertEqual(final['word_count'], 2850)
        self.assertFalse(final['more'])
        self.assertNotIn('direction', final)
        self.assertEqual(final['reply'], first['reply'] + '\n\n' + self.upstream.reply)
        prompt = json.loads(self.upstream.calls[-1][1]['input'])
        self.assertEqual((prompt['segment_words'], prompt['final_segment']), (1900, True))
        self.assertEqual(prompt['decisions'], decisions)
        self.assertEqual(prompt['draft'], first['reply'])
        self.assertEqual(prompt['operation'], '重写')
        self.assertEqual(knowledge.read(self.db, self.project, 'stories', self.story)['revision'], 1)
        self.assertTrue(self.request(self.route, body)['more'])
        self.upstream.reply = '[[DIRECTION]]' + json.dumps(choice)
        self.assertEqual(self.request(self.route, body)['reply'], '')

    def test_long_chapter_reaches_final_segment_and_can_be_used_as_history(self):
        self.configure('chat')
        body = {'mode': 'write', 'message': '写海港', 'target_words': 30000, 'interactive': True}
        draft = '风' * 13000 + '\n\n' + '海' * 13000
        self.upstream.reply = '雨' * 2000
        scene = self.request(self.route, {**body, 'draft': draft})
        self.assertEqual(scene['word_count'], 28000)
        self.assertTrue(scene['more'])  # The model has not been asked to write the ending yet.
        self.assertFalse(json.loads(self.upstream.calls[-1][1]['messages'][-1]['content'])['final_segment'])
        self.upstream.reply = '晴' * 2000
        chapter = self.request(self.route, {**body, 'draft': scene['reply']})
        self.assertEqual(chapter['word_count'], 30000)
        self.assertFalse(chapter['more'])
        self.assertEqual(chapter['reply'], draft + '\n\n' + '雨' * 2000 + '\n\n' + '晴' * 2000)
        last = json.loads(self.upstream.calls[-1][1]['messages'][-1]['content'])
        self.assertEqual((last['target_words'], last['segment_words'], last['final_segment']), (30000, 2000, True))

        history = [{'role': 'user', 'content': body['message']}, {'role': 'assistant', 'content': chapter['reply']}]
        self.request(self.route, {'message': '提问', 'history': history}, 400)
        self.request('/ai-settings', {'context_window': 32768}, method='PATCH')
        self.upstream.reply = '抵达海港。'
        following = self.request(self.route, {'mode': 'write', 'message': '继续', 'history': history})
        self.assertEqual(following['context']['compressed_rounds'], 1)
        self.assertEqual(following['reply'], self.upstream.reply)
        self.assertIn('远程摘要', str(self.upstream.calls[-1]))
        self.assertNotIn('风' * 100, str(self.upstream.calls[-1]))

    def test_short_chapter_counts_non_whitespace_and_ignores_repeated_prefix(self):
        self.configure('chat')
        body = {'mode': 'write', 'message': '写一段', 'interactive': True, 'target_words': 100,
                'draft': '一' * 30 + '\n\n' + '二' * 30}
        self.upstream.reply = body['draft'] + '\n' + '三 ' * 29
        first = self.request(self.route, body)
        self.assertTrue(first['more'])
        self.assertEqual(first['word_count'], 89)
        self.assertEqual(first['reply'].count(body['draft']), 1)
        prompt = json.loads(self.upstream.calls[-1][1]['messages'][-1]['content'])
        self.assertEqual(prompt['segment_words'], 40)
        self.upstream.reply = '三' * 30
        self.assertFalse(self.request(self.route, body)['more'])

    def test_chapter_invalid_input_or_model_choices(self):
        self.configure('chat')
        body = {'mode': 'write', 'message': '续写', 'interactive': True}
        for value in (0, 99, 30001, True, '3000', 500.5):
            self.request(self.route, {**body, 'target_words': value}, 400)
        for fields in ({'interactive': 1}, {'decisions': [{}]}, {'draft': '水' * (agent.MAX_DRAFT_CHARS + 1)}, {'decisions': 3}):
            self.request(self.route, {**body, **fields}, 400)
        self.assertFalse(self.upstream.calls)
        for raw in ('bad', '{}', '{"question":"选择", "options":["相同", "相同"]}',
                    '{"question":"选择", "options":[null, "远航"]}'):
            self.upstream.reply = '[[DIRECTION]]' + raw
            self.request(self.route, body, 502)
        self.upstream.reply = '重复的段落'
        self.request(self.route, {**body, 'draft': self.upstream.reply}, 502)

    def test_writing_uses_neighbors_or_tail_without_saving(self):
        self.configure('responses')
        with self.db:
            for i in (-3, -2, -1, 1, 2, 3):
                self.add('stories', name=f'篇目{i}', sort_order=i, content=f'线索{i}')
            deleted = self.add('stories', name='移除篇目', sort_order=1)
            core.handle(self.db, 'DELETE', ['projects', self.project, 'stories', deleted], {})
        body = {'mode': 'write', 'message': '补充场景', 'character_ids': [self.char]}
        for action, expected in [('expand', '扩写'), ('rewrite', '重写')]:
            result = self.request(self.route, {**body, 'story_id': self.story, 'operation': action})
            self.assertEqual([s['title'] for s in result['sources']], ['林月', '篇目-2', '篇目-1', '出港', '篇目1', '篇目2'])
            payload = json.loads(self.upstream.calls[-1][1]['input'])
            self.assertEqual(payload['operation'], expected)
            self.assertEqual([s['purpose'] for s in payload['sources']], ['角色', '前文', '前文', '目标', '后文', '后文'])
            self.assertIn('红帆靠岸', str(payload))
        self.request(self.route, body)
        payload = json.loads(self.upstream.calls[-1][1]['input'])
        self.assertEqual(payload['operation'], '续写')
        self.assertEqual([s['title'] for s in payload['sources']], ['林月', '篇目1', '篇目2', '篇目3'])
        self.assertEqual(knowledge.read(self.db, self.project, 'stories', self.story)['revision'], 1)
        self.request(self.route, {**body, 'story_id': deleted}, 404)
        self.request(self.route, {**body, 'story_id': self.story, 'operation': 'continue'}, 400)

    def upload_skill(self, data, status=200):
        request = Request(self.url + f'/projects/{self.project}/skills', data=data,
                          headers={'Content-Type': 'application/octet-stream'})
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            result = json.load(response)
            self.assertEqual(response.status, status, result)
            return result

    def test_skill_roundtrip_markdown_and_attachments(self):
        self.configure('chat')
        project = f'/projects/{self.project}'
        route = project + '/skills'
        other = f'/projects/{self.other}/skills'
        with urlopen(self.url + project + '/skill/export?knowledge=1', timeout=5) as response:
            imported = self.upload_skill(response.read())
        self.assertGreater(imported['files'], 2)
        raw = '---\nname: short-style\ndescription: >-\n  适合\n  对话\n---\n用简洁短句，避免重复。'.encode()
        short = self.upload_skill(raw)
        self.upload_skill(raw, 409)
        self.assertEqual(self.request(route + '/' + short['id'])['description'], '适合 对话')
        self.assertEqual(self.request(other), [])
        self.request(other + '/' + short['id'], status=404, method='DELETE')
        self.request(f'/projects/{self.other}/agent', {'message': 'q', 'skills': [short['id']]}, 404)
        self.request(self.route, {'message': '林月', 'skills': [short['id'], imported['id']],
                                  'attachment': '# 场景\n新码头', 'tool_result': '南风'})
        prompt = json.loads(self.upstream.calls[-1][1]['messages'][-1]['content'])
        self.assertIn('用简洁短句', prompt['skills'][0]['instructions'])
        self.assertIn('海城领航员', str(prompt['skills'][1]['references']))
        self.assertIn('新码头', prompt['attachment'])
        self.assertEqual(prompt['tool_result'], '南风')
        self.assertNotIn('私密信息', str(prompt))
        self.request(self.route, {'message': 'q'})
        self.assertNotIn('用简洁短句', str(self.upstream.calls[-1]))
        self.assertNotIn('short-style', str(self.download(project + '/skill/export?knowledge=1')))
        self.request(route + '/' + short['id'], method='DELETE')
        self.request(self.route, {'message': 'q', 'skills': [short['id']]}, 404)
        self.request(project + '/archive', {})
        self.upload_skill(raw, 409)
        self.request(route + '/' + imported['id'], method='DELETE', status=409)

    def test_import_validation_and_inert_files(self):
        def package(files):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                for path, data in files.items():
                    archive.writestr(path, data)
            return buf.getvalue()
        skill = '---\nname: test\ndescription: short\n---\nDRAFT'
        for invalid in (b'PK123', b'no metadata', package({'SKILL.md': skill, '../outside': 'X'}),
                        package({'SKILL.md': skill, 'other/SKILL.md': skill})):
            self.upload_skill(invalid, 400)
        self.upload_skill(package({'SKILL.md': skill, 'references/huge.txt': 'a' * (17 * 1024 * 1024)}), 413)
        imported = self.upload_skill(package({'SKILL.md': skill, 'scripts/example.py': 'ignored',
                                              'references/guide.md': 'Guide', 'references/run.exe': 'ignored'}))
        self.assertEqual(imported['files'], 1)

    def test_external_mcp_discovery_call_and_isolation(self):
        self.configure('chat')
        server = ThreadingHTTPServer(('127.0.0.1', 0), ToolService)
        server.calls = []
        url = self.start(server) + '/mcp'
        route = f'/projects/{self.project}/mcp'
        for invalid in ('http://example.org', 'https://example.org/mcp?token=abc', 'file:///data'):
            self.request(route, {'name': 'x', 'url': invalid}, 400)
        service = self.request(route, {'name': '气象', 'url': url})
        endpoint = route + '/' + service['id']
        other = f'/projects/{self.other}/mcp/' + service['id']
        self.request(other + '/tools', {}, 404)
        self.request(endpoint + '/call', {'name': 'weather', 'arguments': []}, 400)
        self.assertEqual(server.calls, [])
        token = {'token': 'test-token'}
        result = self.request(endpoint + '/tools', token)
        self.assertEqual([t['name'] for t in result['tools']], ['weather', 'clock'])
        call = self.request(endpoint + '/call', {**token, 'name': 'weather', 'arguments': {'city': '海港'}})
        self.assertEqual(call, {'text': '南风', 'truncated': False})
        self.assertEqual([r[0] for r in server.calls], ['initialize', 'notifications/initialized', 'tools/list',
                         'tools/list', 'DELETE', 'initialize', 'notifications/initialized', 'tools/call', 'DELETE'])
        self.assertTrue(all(r[1] == 'Bearer test-token' for r in server.calls))
        self.assertNotIn('海上城', str(server.calls))
        self.assertNotIn('test-token', str(self.request(route)))
        self.request(self.route, {'message': '天气', 'tool_result': call['text']})
        self.assertIn('南风', str(self.upstream.calls[-1]))
        self.assertNotIn('test-token', str(self.upstream.calls[-1]))
        self.request(endpoint, method='DELETE')
        self.assertEqual(self.request(route), [])


class ToolService(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_DELETE(self):
        self.server.calls.append(('DELETE', self.headers.get('Authorization')))
        self.send_response(204)
        self.end_headers()

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        method = body['method']
        self.server.calls.append((method, self.headers.get('Authorization'), body))
        if method != 'initialize' and (self.headers.get('Mcp-Session-Id') != 'demo' or
                                      self.headers.get('MCP-Protocol-Version') != '2025-06-18'):
            return self.send_error(400)
        if method == 'notifications/initialized':
            self.send_response(202)
            self.end_headers()
            return
        sse = method == 'tools/call'
        if method == 'initialize':
            result = {'protocolVersion': '2025-06-18', 'capabilities': {'tools': {}}}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'clock'}]} if body['params'].get('cursor') else {
                'tools': [{'name': 'weather', 'inputSchema': {'type': 'object', 'required': ['city']}}], 'nextCursor': '2'}
        else:
            result = {'content': [{'type': 'text', 'text': '南风'}]}
        data = json.dumps({'jsonrpc': '2.0', 'id': body['id'], 'result': result}).encode()
        self.send_response(200)
        self.send_header('Mcp-Session-Id', 'demo')
        self.send_header('Content-Type', 'text/event-stream' if sse else 'application/json')
        self.end_headers()
        self.wfile.write(b': heartbeat\n\ndata: ' + data + b'\n\n' if sse else data)
