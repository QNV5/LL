"""Portable ZIP packages for project groups and their current member works."""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import tempfile
import zipfile

from archive_app.common import Error
from archive_app.domain import core, group_relations, relations, work_groups
from archive_app.storage import canvas_storage, exchange


@contextmanager
def export_group(db, group):
    db.execute('BEGIN')
    metadata = work_groups.get_group(db, group)
    catalog = work_groups.catalog(db, group)
    works = list(catalog['works'])
    if not 2 <= len(works) <= 100:
        raise Error(422, '项目组资料包须包含 2 至 100 部可用作品')
    graph = group_relations.handle(db, 'GET', ['groups', group, 'relationships'], {})
    manifest = {
        'schema_version': 1, 'kind': 'archive-group',
        'name': metadata['name'], 'description': metadata['description'],
        'works': works, 'appearances': catalog['appearances'],
        'reports': catalog['reports'], 'relations': graph['edges'],
    }
    with tempfile.TemporaryFile() as output:
        with zipfile.ZipFile(output, 'w') as bundle:
            for index, project in enumerate(works):
                with exchange.export_project(db, project) as archive:
                    size = archive.seek(0, 2)
                    if output.tell() + size > exchange.MAX_PACKAGE:
                        raise Error(413, '项目组资料包过大，请使用整库备份')
                    archive.seek(0)
                    with bundle.open(f'works/{index}.zip', 'w') as target:
                        shutil.copyfileobj(archive, target, 1024 * 1024)
            manifest['canvases'], manifest['canvas_resources'] = canvas_storage.export_project_canvases(
                db, group, bundle, output, exchange.MAX_PACKAGE, owner='group')
            raw = json.dumps(manifest, ensure_ascii=False).encode()
            if len(raw) > 16 * 1024 * 1024:
                raise Error(413, '项目组资料包清单过大')
            bundle.writestr('manifest.json', raw)
        if output.tell() > exchange.MAX_PACKAGE:
            raise Error(413, '项目组资料包过大，请使用整库备份')
        output.seek(0)
        yield output


def _members(bundle, manifest, directory):
    works = manifest['works']
    if (not isinstance(works, list) or not 2 <= len(works) <= 100
            or any(not isinstance(key, str) or not key or len(key) > 80 for key in works)
            or len(set(works)) != len(works)):
        raise ValueError('invalid members')
    allowed = {'manifest.json', *(f'works/{i}.zip' for i in range(len(works)))}
    canvas_storage.validate_package_canvases(manifest, allowed, bundle)
    if allowed != set(bundle.namelist()):
        raise ValueError('unexpected entries')
    total = sum(bundle.getinfo(name).file_size for name in allowed if not name.startswith('works/'))
    members = []
    for index, project in enumerate(works):
        path = directory / f'{index}.zip'
        with bundle.open(f'works/{index}.zip') as source, path.open('wb') as target:
            shutil.copyfileobj(source, target, 1024 * 1024)
        with zipfile.ZipFile(path) as package:
            total += sum(entry.file_size for entry in package.infolist())
            if total > exchange.MAX_PACKAGE:
                raise Error(413, '项目组资料包解包后过大')
            members.append((project, path, exchange._read_manifest(package)))
    return members


def _copy_group_records(db, group, manifest, projects, chars, stories):
    works = work_groups.members(db, group)
    for entry in manifest['appearances']:
        base = {'source': projects[entry['source']], 'target': projects[entry['target']],
                'character_id': chars[entry['character_id']]}
        work_groups.save_appearance(db, group, works, base)
        for detail in entry['details']:
            story = stories.get(detail['story_id'])
            if story:
                core.entity(db, 'stories', base['target'], story)
            # Keep the recorded title and quotation even when the original story has since changed.
            db.execute('INSERT OR IGNORE INTO group_appearance_details VALUES(?,?,?,?,?,?,?,?)',
                       (group, base['character_id'], base['target'], story or '',
                        core._text(detail['story_name'], '剧情标题', 120),
                        core._text(detail['timing'], '出场时机', 240),
                        core._text(detail['mode'], '出场方式', 240),
                        core._text(detail['evidence'], '原文依据', 1000)))
    for report in reversed(manifest['reports']):
        sources = []
        for original in report['sources']:
            ids = chars if original['kind'] == 'characters' else stories
            sources.append({**original, 'project_id': projects.get(original.get('project_id'), ''),
                            'id': ids.get(original.get('id'), '')})
        db.execute('INSERT INTO group_reports VALUES(?,?,?,?,?)', (core.new_id(), group,
                   core._text(report['created_at'], '报告时间', 80, True), relations.packed(sources),
                   core._text(report['summary'], '分析报告', 16000)))
    for edge in manifest['relations']:
        value = group_relations._fields(edge)
        ends = [chars[edge['source_id']], chars[edge['target_id']]]
        endpoints = [db.execute('SELECT project_id FROM characters WHERE id=?', (key,)).fetchone()[0] for key in ends]
        if endpoints[0] == endpoints[1]:
            raise ValueError('invalid relation')
        if value['type'] in relations.SYMMETRIC:
            ends.sort()
        value.update(source_id=ends[0], target_id=ends[1])
        evidence = edge['evidence']
        ids = chars if evidence['kind'] == 'characters' else stories
        evidence = {**evidence, 'project_id': projects.get(evidence.get('project_id'), ''),
                    'entity_id': ids.get(evidence.get('entity_id'), '')}
        db.execute('INSERT INTO group_relationships VALUES(?,?,?,?,?,?,?,?)',
                   (core.new_id(), group, relations.fingerprint(value), 'accepted', relations.packed(value),
                    relations.packed(evidence), '[]', core.now()))


def receive(db, stream, size, commit):
    if not 0 < size <= exchange.MAX_PACKAGE:
        raise Error(413, '数据包大小无效')
    try:
        with tempfile.TemporaryFile() as upload, tempfile.TemporaryDirectory() as directory:
            remaining = size
            while remaining:
                chunk = stream.read(min(remaining, 1024 * 1024))
                if not chunk:
                    raise Error(400, '上传中断')
                upload.write(chunk)
                remaining -= len(chunk)
            with zipfile.ZipFile(upload) as bundle:
                files = bundle.infolist()
                if (len(files) > 10002 or len({row.filename for row in files}) != len(files)
                        or sum(row.file_size for row in files) > exchange.MAX_PACKAGE
                        or bundle.getinfo('manifest.json').file_size > 16 * 1024 * 1024):
                    raise ValueError('invalid ZIP')
                manifest = json.loads(bundle.read('manifest.json'))
                if manifest['kind'] != 'archive-group' or manifest['schema_version'] != 1:
                    raise ValueError('invalid version')
                name = core._text(manifest['name'], '项目组名称', 120, True)
                description = core._text(manifest['description'], '项目组简介', 200000)
                for key in ('appearances', 'reports', 'relations'):
                    if not isinstance(manifest[key], list) or any(not isinstance(row, dict) for row in manifest[key]):
                        raise ValueError('invalid records')
                members = _members(bundle, manifest, Path(directory))
                if not commit:
                    return {'name': name, 'works': len(members), 'appearances': len(manifest['appearances']),
                            'reports': len(manifest['reports']), 'relations': len(manifest['relations']),
                            'canvases':[doc['title'] for doc in manifest.get('canvases',[])]}
                db.execute('BEGIN IMMEDIATE')
                projects, chars, stories = {}, {}, {}
                for original, path, member in members:
                    with zipfile.ZipFile(path) as package:
                        project, character_ids, story_ids = exchange.import_project(db, member, package)
                    if chars.keys() & character_ids.keys() or stories.keys() & story_ids.keys():
                        raise ValueError('duplicate source ids')
                    projects[original] = project['id']
                    chars.update(character_ids)
                    stories.update(story_ids)
                group = work_groups.handle(db, 'POST', ['groups'], {
                    'name': name, 'description': description, 'projects': list(projects.values()),
                })['id']
                _copy_group_records(db, group, manifest, projects, chars, stories)
                canvas_storage.import_project_canvases(db, group, manifest, bundle, owner='group')
                count=db.execute("""SELECT count(*) FROM canvas_storage WHERE collection='projects'
                    AND owner='group' AND project_id=? AND content IS NOT NULL""",(group,)).fetchone()[0]
                if count!=len(manifest.get('canvases',[])): raise Error(422,'组内画布数量不符')
                return {'id': group, 'name': name,'counts':{'canvases':count,'works':len(projects)}}
    except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, zipfile.BadZipFile) as exc:
        raise Error(422, '项目组资料包无效或损坏') from exc
