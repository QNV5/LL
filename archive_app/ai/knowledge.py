"""A shared, read-only projection of current project knowledge for Agent, MCP and Skill exports."""
import json
import re
from heapq import nlargest

from archive_app.common import Error
from archive_app.domain import core


KINDS = ('characters', 'stories', 'relationships', 'timeline')
# Keep this list explicit. New fields (especially private ones) must not become searchable by default.
CHARACTER_FIELDS = {
    'aliases': '别名', 'disambiguation': '消歧', 'tags': '标签', 'gender': '性别', 'age': '年龄',
    'birthday': '生日', 'species': '种族', 'occupation': '职业', 'faction': '阵营', 'role_kind': '定位',
    'story_status': '状态', 'appearance': '外貌', 'wardrobe': '服装', 'personality': '性格',
    'abilities': '能力', 'background': '背景', 'arc': '成长', 'plot': '剧情',
}


def overview(db, project):
    info = core.get_project(db, project)
    return {'name': info['name'], 'type': info['type'], 'description': info['description'][:4000],
            'worldview': info.get('worldview', ''), 'truncated': len(info['description']) > 4000}


def focus_title(db, project, kind, record_id):
    if kind not in ('characters', 'stories') or not record_id:
        raise Error(400, '请选择当前项目的角色或剧情')
    row = db.execute(f'SELECT name FROM {kind} WHERE project_id=? AND id=? AND deleted_at IS NULL',
                     (project, record_id)).fetchone()
    return row['name'] if row else None


def _rows(db, project, kind, record_id):
    # Only fixed SQL fragments, never interpolated client values. Both joins and lookups stay in scope.
    if kind == 'characters':
        sql = f"SELECT r.id,r.revision,r.name,{','.join(CHARACTER_FIELDS)} FROM characters r"
        visible, order = 'r.deleted_at IS NULL', 'r.updated_at DESC'
    elif kind == 'stories':
        sql = '''SELECT r.id,r.revision,r.name,r.summary,r.content,r.kind,
            (SELECT group_concat(c.name,'、') FROM story_characters sc JOIN characters c
            ON c.project_id=sc.project_id AND c.id=sc.character_id AND c.deleted_at IS NULL
            WHERE sc.project_id=r.project_id AND sc.story_id=r.id) AS cast_names FROM stories r'''
        visible, order = 'r.deleted_at IS NULL', 'r.sort_order,r.updated_at DESC'
    elif kind == 'relationships':
        sql = '''SELECT r.id,r.revision,a.name AS source,b.name AS target,r.type,r.description,
            r.strength,r.temporal_status,s.name AS story,EXISTS(SELECT 1 FROM json_each(p.symmetric_types)
                WHERE value=r.type) AS symmetric FROM relationships r JOIN projects p ON p.id=r.project_id
            LEFT JOIN stories s ON s.id=r.story_id AND s.project_id=r.project_id
            JOIN characters a ON a.project_id=r.project_id AND a.id=r.source_id
            JOIN characters b ON b.project_id=r.project_id AND b.id=r.target_id'''
        visible, order = 'r.deleted_at IS NULL AND a.deleted_at IS NULL AND b.deleted_at IS NULL AND s.deleted_at IS NULL', 'r.updated_at DESC'
    elif kind == 'timeline':
        sql = '''SELECT r.id,r.revision,r.title AS name,r.moment,r.description,s.name AS story,
            (SELECT group_concat(c.name,'、') FROM timeline_cast t JOIN characters c
            ON c.project_id=t.project_id AND c.id=t.character_id AND c.deleted_at IS NULL
            WHERE t.project_id=r.project_id AND t.event_id=r.id) AS cast_names FROM timeline_events r
            LEFT JOIN stories s ON s.project_id=r.project_id AND s.id=r.story_id AND s.deleted_at IS NULL'''
        visible, order = 'r.deleted_at IS NULL', 'r.sort_order'
    else:
        raise Error(400, '不支持的资料类型')
    sql += f' WHERE r.project_id=? AND {visible}'
    if record_id is not None:
        return db.execute(sql + ' AND r.id=?', (project, record_id))
    return db.execute(sql + f' ORDER BY {order},r.id', (project,))


def _document(row, kind):
    if kind == 'characters':
        title = row['name']
        fields = {}
        for key, label in CHARACTER_FIELDS.items():
            value = row[key]
            if key in ('aliases', 'tags', 'wardrobe'):
                value = '、'.join(json.loads(value))
            if key in core.OPTION_LABELS:
                value = core.OPTION_LABELS[key].get(value, value.removeprefix('custom:'))
            fields[label] = value
    elif kind == 'stories':
        title = row['name']
        fields = {'类型': {'chapter': '章节', 'event': '事件', 'note': '笔记'}.get(row['kind']),
                  '角色': row['cast_names'], '摘要': row['summary'], '正文': row['content']}
    elif kind == 'relationships':
        relation = core.RELATION_TYPES.get(row['type'], row['type'].removeprefix('custom:'))
        arrow = '↔' if row['symmetric'] or row['type'] in core.SYMMETRIC_RELATIONS else '→'
        title = f"{row['source']} {arrow} {row['target']} · {relation}"
        fields = {'剧情':row['story'],'强度': row['strength'], '时间状态': row['temporal_status'], '说明': row['description']}
    else:
        title = row['name']
        fields = {'时间': row['moment'], '角色': row['cast_names'], '剧情': row['story'], '事件': row['description']}
    text = '\n'.join(f'{label}：{value}' for label, value in fields.items() if value)
    return {'kind': kind, 'id': row['id'], 'title': title, 'revision': row['revision'], 'text': text}


def documents(db, project, kind):
    """Yield full current records from an already scoped project, one at a time."""
    for row in _rows(db, project, kind, None):
        yield _document(row, kind)


def read(db, project, kind, record_id, offset=0, length=6000):
    core.get_project(db, project)
    row = _rows(db, project, kind, record_id).fetchone()
    if not row:
        raise Error(404, '此项目中没有这条资料')
    doc = _document(row, kind)
    text = doc['text']
    end = offset + length
    return {**doc, 'text': text[offset:end], 'offset': offset, 'total': len(text),
            'next_offset': end if end < len(text) else None}


def _terms(question):
    # Lightweight bilingual recall for free-form questions. Exact MCP search never uses these expansions.
    words = re.findall(r'[\u3400-\u9fff]+|[\w-]+', question.casefold()[:512])
    terms = []
    for word in words:
        if len(word) > 1:
            terms.append(word)
        if len(word) > 2 and '\u3400' <= word[0] <= '\u9fff':
            terms.extend(word[i:i+2] for i in range(len(word)-1))
    return list(dict.fromkeys(terms))[:32]


TOPICS = {'关系': 'relationships', '时间线': 'timeline', '剧情': 'stories', '章节': 'stories',
          '角色': 'characters', '人物': 'characters'}


def _topic(question):
    for word, kind in TOPICS.items():
        if word in question:
            return kind
    return None


def search(db, project, query='', kind=None, *, limit=8, offset=0, question=False, focus=None):
    core.get_project(db, project)
    needle = query.strip().casefold()
    topic = _topic(needle) if question else None
    keywords = needle
    if topic:
        # Split before forming bigrams so terms don't span the boundary of a category label.
        for label in (*TOPICS, '事件'):
            keywords = keywords.replace(label, ' ')
    terms = _terms(keywords) if question else [needle]
    excerpt_size = 2200 if question else 360
    total = 0
    topic_only = 0

    def matches():
        nonlocal total, topic_only
        for category in ([kind] if kind else KINDS):
            for doc in documents(db, project, category):
                title, text = doc['title'].casefold(), doc.pop('text')
                body = text.casefold() if needle else ''
                pinned = focus == (category, doc['id'])
                score = 10000 if pinned else 0
                if needle and (title == needle or (question and title in needle)):
                    score += 300
                index = None
                for term in terms:
                    if not term:
                        continue
                    if term in title:
                        score += 20
                    pos = body.find(term)
                    if pos >= 0:
                        score += min(len(term), 10)
                        if index is None:
                            index = pos
                if topic == category:
                    if score:
                        score += 16
                    else:
                        # Browse this category only when there are no specific matches.
                        topic_only += 1
                        score = 1
                if not score and needle:
                    continue
                start = max(0, (index or 0) - excerpt_size // 4)
                total += 1
                yield score, {**doc, 'excerpt': text[start:start+excerpt_size], 'offset': start,
                              'truncated': start > 0 or len(text) > excerpt_size}

    # Only retain the best matches, even for an empty query in a large project.
    ranked = nlargest(offset + limit, matches(), key=lambda hit: hit[0])
    if topic_only and total > topic_only:
        ranked = [hit for hit in ranked if hit[0] > 1]
        total -= topic_only
    return {'items': [doc for _, doc in ranked[offset:]], 'total': total,
            'next_offset': offset + limit if total > offset + limit else None}
