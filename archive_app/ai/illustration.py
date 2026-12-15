"""Generate illustrations from project characters, stories and explicitly selected media."""
import base64
import io
import json
import re
import uuid
from contextlib import closing
from http.client import IncompleteRead, RemoteDisconnected
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, build_opener

from archive_app.ai import ai_config, worldview, usage
from archive_app.ai.text import NoRedirect
from archive_app.domain import core
from archive_app.storage import media
from archive_app.common import Error


def multipart(fields, refs):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in fields.items():
        parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode(), str(value).encode(), b'\r\n'])
    for index, (mime, data) in enumerate(refs):
        parts.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="ref{index}.{mime.split("/")[1]}"\r\nContent-Type: {mime}\r\n\r\n'.encode(), data, b'\r\n'])
    parts.append(f'--{boundary}--\r\n'.encode())
    return b''.join(parts), 'multipart/form-data; boundary=' + boundary


def render(prompt, refs, options=None, expected_model=None):
    try:
        config, base, key = ai_config.provider()
        model = config['model']
    except ValueError as exc:
        raise Error(409, '请先在程序设置中配置生图接口') from exc
    if expected_model is not None and expected_model != model:
        raise Error(409, '生图模型配置已变更，请刷新画布')
    options = options or {}
    fmt = config['format']
    headers = {'Authorization': 'Bearer ' + key} if key else {}
    content_type = 'application/json'
    body = None
    if fmt == 'openai':
        endpoint = '/images/edits' if refs else '/images/generations'
        payload = {'model': model, 'prompt': prompt, 'n': 1}
        if options.get('size') and options['size'] != 'auto':
            payload['size'] = options['size']
        if options.get('quality') and options['quality'] != 'auto':
            payload['quality'] = options['quality']
        if not model.startswith('gpt-image'):
            payload['response_format'] = 'b64_json'
        if refs:
            body, content_type = multipart(payload, refs)
    elif fmt == 'gemini':
        endpoint = '/models/' + quote(model, safe='') + ':generateContent'
        headers = {'x-goog-api-key': key} if key else {}
        parts = [{'text': prompt}] + [{'inlineData': {'mimeType': mime, 'data': base64.b64encode(data).decode()}} for mime, data in refs]
        payload = {'contents': [{'parts': parts}], 'generationConfig': {'responseModalities': ['TEXT', 'IMAGE']}}
    else:
        if len(refs) > 1:
            raise Error(422, 'WebUI 图生图每次支持一张初始参考图，请只选一张')
        endpoint = '/sdapi/v1/' + ('img2img' if refs else 'txt2img')
        payload = {'prompt': prompt, 'steps': 24, 'width': 768, 'height': 768}
        if model != 'auto':
            payload['override_settings'] = {'sd_model_checkpoint': model}
        if refs:
            payload.update(init_images=[base64.b64encode(refs[0][1]).decode()], denoising_strength=0.65)
    headers['Content-Type'] = content_type
    request = Request(base + endpoint, data=body or json.dumps(payload).encode(), headers=headers)
    try:
        with usage.track(model,{'prompt':prompt}) as call:
            with build_opener(NoRedirect()).open(request, timeout=240) as response:
                call.responded=True
                raw = response.read(30 * media.MIB + 1)
            if len(raw) > 30 * media.MIB:
                raise Error(502, '生图响应过大')
            result = call.result = json.loads(raw)
            if fmt == 'gemini':
                parts = result['candidates'][0]['content']['parts']
                encoded = next(p['inlineData']['data'] for p in parts if 'inlineData' in p)
            elif fmt == 'openai':
                encoded = result['data'][0]['b64_json']
            else:
                encoded = result['images'][0]
            image = base64.b64decode(encoded, validate=True)
            mime = media.detect(image[:512], '')
            if not mime.startswith('image/') or len(image) > media.LIMIT['image']:
                raise Error(502, '接口输出不是支持的图片或超过 20 MB')
            return mime, image
    except HTTPError as exc:
        raise Error(502, f'生图接口返回 HTTP {exc.code}，请检查模型、接口格式和参考图支持情况') from exc
    except (OSError, URLError, IncompleteRead) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, (ConnectionResetError, ConnectionAbortedError, RemoteDisconnected, IncompleteRead)):
            message = '生图服务提前断开连接，生成结果未确认。请先查看渠道的生成记录，再决定是否重试。'
        elif isinstance(reason, TimeoutError):
            message = '等待生图服务响应超时，生成结果未确认。请先查看渠道的生成记录，再决定是否重试。'
        else:
            message = '无法连接生图服务，请检查接口地址和网络。'
        raise Error(503, message) from exc
    except (KeyError, IndexError, StopIteration, TypeError, ValueError) as exc:
        raise Error(502, '生图接口未返回有效图片，请检查所选模型和返回格式') from exc


def canvas_images(body, *, memory=None):
    if not isinstance(body, dict) or not isinstance(body.get('prompt'), str) or not body['prompt'].strip() or not isinstance(body.get('model'), str):
        raise Error(400, '请输入提示词并选择模型')
    count = body.get('count', 1)
    inputs = body.get('images', [])
    if type(count) is not int or not 1 <= count <= 15 or not isinstance(inputs, list) or len(inputs) > 16:
        raise Error(400, '图片数量或参考图数量超出范围')
    refs = []
    for value in inputs:
        match = re.fullmatch(r'data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/=]+)', value) if isinstance(value, str) else None
        if not match:
            raise Error(422, '参考图须是受支持的图片')
        try:
            data = base64.b64decode(match[2], validate=True)
        except ValueError as exc:
            raise Error(422, '参考图无法读取') from exc
        mime = media.detect(data[:512], '')
        if not mime.startswith('image/') or len(data) > media.LIMIT['image']:
            raise Error(422, '参考图格式或大小无效')
        refs.append((mime, data))
    options = {key: body[key] for key in ('size', 'quality') if isinstance(body.get(key), str)}
    results = []
    for _ in range(count):
        mime, image = render(worldview.background(memory) + body['prompt'], refs, options, expected_model=body['model'])
        results.append(f'data:{mime};base64,' + base64.b64encode(image).decode())
    return results


def generate(connect, path, project, body):
    if not isinstance(body, dict):
        raise Error(400, '请求格式无效')
    ids, sid, selected = body.get('characters', []), body.get('story'), body.get('references', [])
    prompt = body.get('prompt')
    if not isinstance(ids,list) or len(ids) > 12 or (sid is not None and not isinstance(sid,str)) or not all(isinstance(i,str) for i in ids):
        raise Error(422, '章节或角色参数无效，最多可选 12 位角色')
    if not ids and not sid:
        raise Error(422, '请至少选择一个角色或章节')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>32000:
        raise Error(422, '提示词须为 1 至 32000 字')
    if not isinstance(selected,list) or len(selected)>8 or not all(isinstance(i,str) for i in selected) or len(set(selected))!=len(selected):
        raise Error(422, '最多可选 8 张参考图')
    refs = []
    reference_labels = []
    with closing(connect(path)) as db:
        db.execute('BEGIN')
        memory = core.get_project(db, project, write=True)['worldview']
        story = core.entity(db,'stories',project,sid) if sid else None
        cast = [core.entity(db,'characters',project,cid) for cid in ids]
        names = {character['id']: character['name'] for character in cast}
        outfit = body.get('outfit', '')
        if not isinstance(outfit, str) or (outfit and (len(cast) != 1 or outfit not in cast[0]['wardrobe'])):
            raise Error(422, '请从当前角色的衣服库中重新选择服装')
        if outfit:
            reference_labels.append(f"指定服装（{cast[0]['name']}）：{outfit}")
        title = story['name'] if story else '、'.join(names.values())
        total = 0
        for aid in selected:
            row = db.execute('SELECT * FROM assets WHERE project_id=? AND id=? AND deleted_at IS NULL',(project,aid)).fetchone()
            if not row or row['mime'] not in ('image/png','image/jpeg','image/webp'):
                raise Error(422, '参考图须为当前项目中的 PNG、JPEG 或 WebP')
            asset = media.describe(db,row)
            if sid not in asset['story_ids'] and not set(ids).intersection(asset['character_ids']):
                raise Error(422, '参考图未关联所选角色或剧情')
            subjects = [names[cid] for cid in names if cid in asset['character_ids']]
            if sid in asset['story_ids']:
                subjects.append('场景 ' + story['name'])
            reference_labels.append(f"参考图 {len(refs)+1}《{row['title']}》用于：" + '、'.join(subjects))
            total += row['size']
            if total > 20 * media.MIB:
                raise Error(413, '参考图合计不能超过 20 MB')
            with db.blobopen('asset_files','content',row['file_id'],readonly=True) as blob:
                refs.append((row['mime'], blob.read()))
    with ai_config.for_database(path, image=True):
        mime, data = render(worldview.background(memory) + '\n'.join([prompt, *reference_labels]), refs)
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        asset = media.upload(db,project,{'name':'illustration.'+mime.split('/')[1], 'category':'cg', 'title':('插画 · '+title)[:250], 'story_id':sid, 'outfit':outfit},io.BytesIO(data),len(data))
        media.set_links(db, project, asset['id'], list(dict.fromkeys(ids)))
        return {'id': asset['id']}
