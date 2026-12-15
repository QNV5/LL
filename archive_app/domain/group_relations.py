"""Evidence and review for relationships scoped to a group of works."""
from collections import Counter
import json

from archive_app.common import Error
from archive_app.ai import worldview
from archive_app.domain import core, relations, work_groups


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS group_relationships (
        id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES work_groups(id),
        signature TEXT NOT NULL, status TEXT NOT NULL, relation TEXT NOT NULL,
        evidence TEXT NOT NULL, dependencies TEXT NOT NULL, created_at TEXT NOT NULL,
        UNIQUE(group_id, signature)
    )""")


def _selected(db, works, body, field, table, maximum):
    ids = body.get(field, [])
    if not isinstance(ids, list) or len(ids) > maximum or any(
        not isinstance(id_, str) or not id_ or len(id_) > 80 for id_ in ids
    ):
        raise Error(400, '所选角色或剧情数量无效')
    rows = []
    for id_ in dict.fromkeys(ids):
        row = db.execute(f'SELECT project_id FROM {table} WHERE id=? AND deleted_at IS NULL', (id_,)).fetchone()
        if row is None or row['project_id'] not in works:
            raise Error(400, '请选择组内可用的角色或剧情')
        rows.append(core.entity(db, table, row['project_id'], id_))
    return rows


def prepare(db, group, body):
    works = work_groups.members(db, group)
    characters = _selected(db, works, body, 'characters', 'characters', 16)
    stories = _selected(db, works, body, 'stories', 'stories', 12)
    if len({row['project_id'] for row in characters}) < 2:
        raise Error(400, '请选择来自至少两部作品的角色')
    aliases = Counter(alias for row in characters for alias in _names(row))
    roster = [
        {'id': row['id'], 'name': row['name'], 'project_id': row['project_id'],
         'work': works[row['project_id']], 'revision': row['revision'],
         'aliases': [alias for alias in _names(row) if aliases[alias] == 1]}
        for row in characters
    ]
    evidence = []
    for table, rows, fields in (
        ('characters', characters, relations.FIELDS), ('stories', stories, ('summary', 'content')),
    ):
        for row in rows:
            for field in fields:
                text = row[field].strip()
                for offset in range(0, len(text), 11400):
                    evidence.append({
                        'id': f'{table}/{row["id"]}/{field}/{offset}', 'kind': table,
                        'entity_id': row['id'], 'project_id': row['project_id'],
                        'name': row['name'], 'work': works[row['project_id']],
                        'revision': row['revision'], 'field': field, 'text': text[offset:offset + 12000],
                    })
                    if offset + 12000 >= len(text):
                        break
    if not evidence:
        raise Error(422, '请先填写角色档案，或选择有正文的剧情')
    if sum(len(item['text']) for item in evidence) > 96000:
        raise Error(413, '所选资料过长，请减少选取范围')
    mode = body.get('mode', 'offline')
    if mode not in ('offline', 'cloud'):
        raise Error(400, '请选择有效的分析方式')
    data = {'scope': 'group', 'characters': roster, 'evidence': evidence}
    if mode == 'cloud':
        data['worldview'] = worldview.for_projects(db, (r['project_id'] for r in [*characters, *stories]))
    return mode, data


def _names(row):
    return set(filter(None, [row['name'], *row['aliases']]))


def _fields(value):
    type_ = value.get('type')
    time = value.get('temporal_status')
    strength = value.get('strength')
    if (not isinstance(type_, str) or type_ not in relations.TYPES
            or not isinstance(time, str) or time not in relations.TIMES
            or type(strength) is not int or not 1 <= strength <= 5):
        raise Error(400, '请检查关系类型、时间状态和强度（1–5）')
    return {'type': type_, 'temporal_status': time, 'strength': strength,
            'description': core._text(value.get('description', ''), '关系描述', 4000)}


def _current(db, works, dependencies):
    for dep in dependencies:
        if dep['project_id'] not in works:
            return False
        table = dep['kind']
        row = db.execute(f'SELECT revision FROM {table} WHERE project_id=? AND id=? AND deleted_at IS NULL',
                         (dep['project_id'], dep['entity_id'])).fetchone()
        if row is None or row['revision'] != dep['revision']:
            return False
    return True


def store(db, group, data, candidates):
    works = work_groups.members(db, group)
    people = {row['id']: row for row in data['characters']}
    evidence = {ref['id']: ref for ref in data['evidence']}
    count = 0
    for candidate in candidates:
        if not isinstance(candidate, dict) or any(
            not isinstance(candidate.get(key), str)
            for key in ('source_id', 'target_id', 'quote', 'evidence_id')
        ):
            continue
        source, target = people.get(candidate['source_id']), people.get(candidate['target_id'])
        if not source or not target or source['project_id'] == target['project_id']:
            continue
        ref = evidence.get(candidate['evidence_id'])
        quote = candidate['quote'].strip()
        if not ref or not quote or len(quote) > 600 or quote not in ref['text']:
            continue
        try:
            edge = _fields(candidate)
        except Error:
            continue
        ends = (source['id'], target['id'])
        if edge['type'] in relations.SYMMETRIC:
            ends = sorted(ends)
        edge.update(source_id=ends[0], target_id=ends[1])
        dependencies = [
            {'kind': 'characters', 'entity_id': row['id'], 'project_id': row['project_id'],
             'revision': row['revision']} for row in (source, target)
        ]
        excerpt = {key: ref[key] for key in ('kind', 'entity_id', 'project_id', 'name', 'work', 'revision', 'field')}
        excerpt['quote'] = quote
        dependencies.append(excerpt)
        if not _current(db, works, dependencies):
            continue
        signature = relations.fingerprint([*ends, edge['type'], edge['temporal_status'],
                                           *[people[id_]['revision'] for id_ in ends],
                                           ref['entity_id'], ref['field'], ref['revision'], quote])
        count += db.execute("""INSERT INTO group_relationships VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(group_id,signature) DO NOTHING""",
            (core.new_id(), group, signature, 'pending', relations.packed(edge),
             relations.packed(excerpt), relations.packed(dependencies), core.now())).rowcount
    return count


def _view(row):
    edge = json.loads(row['relation'])
    return {**edge, 'id': row['id'], 'status': row['status'],
            'evidence': json.loads(row['evidence']),
            'type_label': relations.TYPES[edge['type']], 'symmetric': edge['type'] in relations.SYMMETRIC}


def handle(db, method, parts, body):
    if len(parts) < 3 or parts[0] != 'groups' or parts[2] != 'relationships':
        return NotImplemented
    group = parts[1]
    works = work_groups.members(db, group)
    if len(parts) == 3 and method == 'GET':
        people = {row[0] for row in db.execute("""SELECT c.id FROM characters c
            JOIN group_members m ON m.project_id=c.project_id
            JOIN projects p ON p.id=c.project_id
            WHERE m.group_id=? AND m.active=1 AND c.deleted_at IS NULL AND p.deleted_at IS NULL""", (group,))}
        result = []
        for row in db.execute('SELECT * FROM group_relationships WHERE group_id=? ORDER BY created_at DESC,id', (group,)):
            edge = _view(row)
            if {edge['source_id'], edge['target_id']} <= people:
                if edge['status'] == 'pending' and not _current(db, works, json.loads(row['dependencies'])):
                    edge['status'] = 'superseded'
                result.append(edge)
        return {'edges': [e for e in result if e['status'] == 'accepted'], 'suggestions': result,
                'types': relations.TYPES}
    if len(parts) == 5 and method == 'POST' and parts[4] in ('accept', 'reject'):
        work_groups.get_group(db, group, write=True)
        row = db.execute('SELECT * FROM group_relationships WHERE group_id=? AND id=?', (group, parts[3])).fetchone()
        if row is None or row['status'] != 'pending':
            raise Error(409, '建议已处理或不存在，请刷新')
        dependencies = json.loads(row['dependencies'])
        if not _current(db, works, dependencies):
            raise Error(409, '分析资料已更新，请重新分析')
        edge = json.loads(row['relation'])
        status = 'rejected'
        if parts[4] == 'accept':
            edge.update(_fields(body))
            if edge['type'] in relations.SYMMETRIC:
                edge['source_id'], edge['target_id'] = sorted([edge['source_id'], edge['target_id']])
            for current in db.execute("SELECT relation FROM group_relationships WHERE group_id=? AND status='accepted'", (group,)):
                saved = json.loads(current['relation'])
                if all(saved[key] == edge[key] for key in ('source_id', 'target_id', 'type', 'temporal_status')):
                    raise Error(409, '相同角色、类型和时间的关系已存在')
            status = 'accepted'
        db.execute('UPDATE group_relationships SET status=?,relation=? WHERE id=?',
                   (status, relations.packed(edge), row['id']))
        return {'status': status}
    raise Error(404, '项目组关系接口不存在')
