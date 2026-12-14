"""Project-scoped, text-only Skills. Imported files are never extracted or executed."""
import io
import json
import re
import zipfile
import zlib
from heapq import nlargest

from archive_app.ai import knowledge
from archive_app.common import Error
from archive_app.domain import core


LIMIT = 8 * 1024 * 1024


def init(db):
    db.execute('''CREATE TABLE IF NOT EXISTS imported_skills (
        project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        id TEXT PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL,
        instructions TEXT NOT NULL, documents TEXT NOT NULL, files INTEGER NOT NULL,
        UNIQUE(project_id, name))''')


def _metadata(raw):
    text = raw.decode('utf-8-sig').replace('\r\n', '\n')
    match = re.fullmatch(r'---[ \t]*\n(.*?)\n---[ \t]*\n(.*)', text, re.S)
    if not match:
        raise Error(400, 'SKILL.md 需要以 --- 包围的 name 和 description 开头')
    # Read only the two display fields. No YAML object construction or tag expansion.
    meta = {}
    for key, value, continuation in re.findall(r'^(name|description):[ \t]*([^\n]*)((?:\n[ \t]+[^\n]*)*)', match[1], re.M):
        value = value.strip()
        if not value or value in ('>', '|', '>-', '|-', '>+', '|+'):
            value = ' '.join(continuation.split())
        elif value.startswith('"'):
            value = json.loads(value)
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        meta[key] = value
    name = core._text(meta.get('name'), 'Skill 名称', 64, True)
    desc = core._text(meta.get('description'), '使用场景', 1024, True)
    instructions = core._text(match[2], 'Skill 正文', 40000, True)
    return name, desc, instructions


def parse(data):
    docs = {}
    try:
        if data.startswith(b'PK'):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                items = archive.infolist()
                if len(items) > 2000 or sum(f.file_size for f in items) > LIMIT * 2:
                    raise Error(413, 'Skill 解压后最多 16 MiB、2000 个条目')
                names = set()
                for item in items:
                    path = item.filename.rstrip('/')
                    if (len(path) > 512 or any(x in ('', '.', '..') for x in path.split('/'))
                            or '\\' in path or ':' in path or path in names or item.flag_bits & 1):
                        raise Error(400, 'Skill 包含无效路径、重名或加密文件')
                    names.add(path)
                entries = [f for f in names if f.split('/')[-1].lower() == 'skill.md']
                if len(entries) != 1:
                    raise Error(400, '每个压缩包应包含一个 SKILL.md')
                root = entries[0][:-8]
                data = archive.read(entries[0])
                for item in items:
                    path = item.filename.removeprefix(root)
                    if (item.filename.startswith(root + 'references/') and not item.is_dir()
                            and path.lower().endswith(('.txt', '.md', '.json', '.jsonl', '.csv'))):
                        docs[path] = archive.read(item).decode('utf-8-sig')
        name, desc, instructions = _metadata(data)
    except (ValueError, RuntimeError, zipfile.BadZipFile, KeyError, EOFError, zlib.error) as exc:
        raise Error(400, '无法读取 Skill，请检查 ZIP、UTF-8 编码与头部格式') from exc
    return name, desc, instructions, docs


def store(db, project, parsed):
    core.get_project(db, project, write=True)
    name, desc, instructions, docs = parsed
    if db.execute('SELECT 1 FROM imported_skills WHERE project_id=? AND name=?', (project, name)).fetchone():
        raise Error(409, '本项目已导入同名 Skill，请先移除旧版')
    key = core.new_id()
    db.execute('INSERT INTO imported_skills VALUES (?,?,?,?,?,?,?)',
               (project, key, name, desc, instructions, json.dumps(docs, ensure_ascii=False), len(docs)))
    return {'id': key, 'name': name, 'files': len(docs)}


def listing(db, project):
    rows = db.execute('SELECT id,name,description,files FROM imported_skills WHERE project_id=? ORDER BY name', (project,))
    return list(map(dict, rows))


def _get(db, project, key):
    row = db.execute('SELECT * FROM imported_skills WHERE project_id=? AND id=?', (project, key)).fetchone()
    if not row:
        raise Error(404, '本项目没有这个 Skill')
    return dict(row)


def handle(db, method, parts, body):
    if len(parts) not in (3, 4) or parts[0] != 'projects' or parts[2] != 'skills':
        return NotImplemented
    project = parts[1]
    core.get_project(db, project, write=method != 'GET')
    if len(parts) == 3 and method == 'GET':
        return listing(db, project)
    if len(parts) == 4 and method in ('GET', 'DELETE'):
        item = _get(db, project, parts[3])
        if method == 'DELETE':
            db.execute('DELETE FROM imported_skills WHERE project_id=? AND id=?', (project, parts[3]))
            return {'removed': True}
        item['documents'] = list(json.loads(item['documents']))
        return item
    raise Error(405, '不支持此操作')


def _references(docs, query):
    # Our snapshot filenames are opaque. Include the index title in matching and in the citation.
    titles = {}
    for line in docs.get('references/index.jsonl', '').splitlines():
        try:
            record = json.loads(line)
            if isinstance(record.get('title'), str):
                titles[record['path']] = record['title'][:250]
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            continue
    terms = knowledge._terms(query)
    def hits():
        for path, content in docs.items():
            if path == 'references/index.jsonl' and titles:
                continue
            title = titles.get(path, path)
            lower = content.casefold()
            positions = [lower.find(word) for word in terms if word in lower]
            score = len(positions) + 10 * sum(word in title.casefold() for word in terms)
            start = max(0, positions[0] - 400) if positions else 0
            yield score, {'title': title, 'path': path, 'excerpt': content[start:start+1800]}
    return [doc for _, doc in nlargest(3, hits(), key=lambda item: item[0])]


def context(db, project, ids, question):
    if (not isinstance(ids, list) or len(ids) > 3 or not all(isinstance(key, str) for key in ids)
            or len(ids) != len(set(ids))):
        raise Error(400, '每次最多选择 3 个不同 Skill')
    selected = []
    for key in ids:
        item = _get(db, project, key)
        selected.append({'name': item['name'], 'instructions': item['instructions'][:12000],
                         'truncated': len(item['instructions']) > 12000,
                         'references': _references(json.loads(item['documents']), question)})
    return selected
