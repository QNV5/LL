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
from archive_app.ai import agent, ai_config, illustration, knowledge, mcp_server, story_diff_summary
from archive_app.common import Error
from archive_app.domain import core, relations, timeline


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, body))
        reply = self.server.reply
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
        self.assertEqual(history, turns[-4:])
        self.assertEqual(refs[data['focus'] - 1]['id'], self.story)
        self.assertEqual(len(data['project']['description']), 4000)
        self.assertTrue(data['project']['truncated'])
        self.assertTrue(data['sources'][0]['truncated'])
        self.assertLessEqual(len(data['sources'][0]['excerpt']), 2200)
        with self.assertRaises(Error):
            agent.prepare(self.db, self.project, {'message': '问题', 'history': turns + turns[:2]})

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
