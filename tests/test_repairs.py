import io
import json
import tempfile
import unittest
from pathlib import Path

from archive_app import server
from archive_app.ai import editorial
from unittest.mock import patch
from archive_app.common import Error
from archive_app.domain import core, relations, timeline, conversations, organizer
from archive_app.ai import usage
from archive_app.storage import media, canvas_storage, exchange, backups


class Repairs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/'archive.sqlite3'
        server.initialize(self.path)
        self.db = server.connect(self.path)
        self.addCleanup(self.db.close)
        self.p = core.handle(self.db,'POST',['projects'],{'name':'测试'})['id']

        self.db.commit()

    def request(self, path='', method='GET', **body):
        parts = ['projects',self.p] + (path.split('/') if path else [])
        with self.db:
            for module in (usage,organizer,editorial,timeline,conversations,media,relations,core):
                result = module.handle(self.db,method,parts,body)
                if result is not NotImplemented:
                    return result
        raise AssertionError(parts)

    def image(self):
        data=b'GIF89a123456'
        with self.db:
            return media.upload(self.db,self.p,{'name':'a.gif'},io.BytesIO(data),len(data))['id']

    def test_restore_cover_and_impact(self):
        a,b=self.image(),self.image()
        c=self.request('characters','POST',name='甲',cover_asset_id=a)
        key='characters/'+c['id']
        self.request(key,'PATCH',revision=1,background='过去')
        result=self.request('assets/'+a+'/impact')
        self.assertEqual(result['covers'][0]['name'],'甲')
        self.request('assets/'+a,'DELETE',impact=result)
        item=self.request(key+'/revisions/1/restore','POST',revision=2)
        self.assertEqual((item['cover_asset_id'],item['revision']),('',3))
        self.request(key,'PATCH',revision=3,cover_asset_id=b)
        self.request(key+'/revisions/1/restore','POST',revision=4)
        self.request('assets/'+a+'/restore','POST')
        self.assertEqual(self.request(key)['cover_asset_id'],b)

    def test_shared_links(self):
        key='assets/'+self.image()
        for table,field in [('characters','character_ids'),('stories','story_ids')]:
            a,b,c=[self.request(table,'POST',name=n)['id'] for n in '甲乙丙']
            self.request(key,'PATCH',**{field:[a,b,c]})
            self.request(table+'/'+a,'DELETE')
            self.request(key,'PATCH',title='改名',**{field:[b]})
            self.request(table+'/'+a+'/restore','POST')
            self.assertCountEqual(self.request(key)[field],[a,b])

    def test_evidence_excludes_notes(self):
        self.request('characters','POST',name='林海')
        c=self.request('characters','POST',name='阿梨',background='林海守护阿梨。')
        self.request('characters/'+c['id']+'/analyze','POST')
        while relations.worker_once(lambda:server.connect(self.path)): pass
        suggestion=self.request('suggestions',status='pending')[0]
        path='characters/'+c['id']
        self.request(path,'PATCH',revision=1,notes='不能公开')
        self.assertNotIn('不能公开',str(relations.snapshot(self.db,self.p,c['id'])))
        self.assertFalse(relations.worker_once(lambda:server.connect(self.path)))
        self.assertEqual(self.request('suggestions',status='pending')[0]['id'],suggestion['id'])
        self.request('suggestions/'+suggestion['id']+'/accept','POST')
        self.assertTrue(self.request('relationships')[0]['evidence_current'])
        self.request(path,'PATCH',revision=2,background='已改')
        self.assertEqual(self.request('relationships')[0]['evidence_state'],'modified')

    def test_canvas_owner(self):
        def submit(kind,value,method='POST'):
            raw=json.dumps(value).encode()
            class Handler:
                rfile=io.BytesIO(raw)
                length=lambda self,limit:len(raw)
                payload=lambda self,status,value:value
            with self.db:
                return canvas_storage.dispatch(Handler(), self.db,method,['canvas-storage',kind,value['id']],{})
        canvas=dict(id='doc',schemaVersion=1,nodes=[],connections=[],archiveOwner=dict(kind='project',id=self.p))
        chat=dict(id='chat',projectId='doc')
        submit('projects',canvas)
        submit('chats',chat)
        self.request('archive','POST')
        self.assertEqual(submit('projects',canvas,'GET'),canvas)
        for kind,value in [('projects',canvas),('chats',chat)]:
            for method in ('POST','DELETE'):
                with self.assertRaises(Error): submit(kind,value,method)
        with self.assertRaises(Error): submit('projects',dict(canvas,id='copy'))
        with self.assertRaises(Error): submit('projects',dict(canvas,archiveOwner=None))
        self.request('unarchive','POST')
        submit('chats',chat)
        submit('projects',canvas)

    def test_trash_dependencies(self):
        a,b=[self.request('characters','POST',name=n)['id'] for n in '甲乙']
        edge=dict(source_id=a,target_id=b,type='friend')
        relation='relationships/'+self.request('relationships','POST',**edge)['id']
        event='timeline/'+self.request('timeline','POST',title='遇见',character_ids=[a])['id']
        for path in (relation,event): self.request(path,'DELETE',revision=1)
        self.assertEqual(len(self.request('trash')),2)
        self.assertFalse(self.request('timeline'))
        self.assertFalse(self.request('relationships'))
        self.request('characters/'+a,'DELETE')
        for path in (relation,event):
            with self.assertRaises(Error): self.request(path+'/restore','POST')
        self.request('characters/'+a+'/restore','POST')
        self.request(event+'/restore','POST')
        self.assertEqual(self.request('timeline')[0]['character_ids'],[a])
        self.request('relationships','POST',**edge)
        with self.assertRaises(Error): self.request(relation+'/restore','POST')

    def test_history_and_conversations(self):
        for text in ('第一版','第二版'): self.request('','PATCH',worldview=text)
        self.request('worldview/revisions/2/restore','POST',previous_worldview='第二版')
        versions=self.request('worldview/revisions')
        self.assertEqual((versions[0]['revision'],versions[0]['content']),(4,'第一版'))
        chat=self.request('conversations','POST',name='示例',mode='simulate')
        key='conversations/'+chat['id']
        transcript={'turns':[{'firstFloor':1,'reply':'测试'}]}
        self.request(key,'PATCH',revision=1,transcript=transcript)
        with self.assertRaises(Error): self.request(key,'PATCH',revision=1,transcript={})
        self.assertEqual(self.request(key)['transcript'],transcript)
        self.assertFalse(self.request('conversations',mode='ask'))
        self.request(key,'DELETE',revision=2)
        self.assertFalse(self.request('conversations',mode='simulate'))

    def test_checked_copy_and_retention(self):
        self.image()
        manual=backups.snapshot(self.path,self.path.parent)
        first=backups.snapshot(self.path,self.path.parent,True)
        latest=backups.snapshot(self.path,self.path.parent,True)
        backups.prune(self.path,latest,1)
        self.assertFalse(first.exists())
        self.assertTrue(manual.exists() and latest.exists())
        with manual.open('rb') as f:
            result=backups.restore_copy(self.path,f,manual.stat().st_size)
        self.assertEqual(result['files'],1)
        self.assertEqual(backups.selected_path(self.path),self.path)
        backups.select_copy(self.path,result['copy'])
        self.assertEqual(backups.selected_path(self.path),Path(result['path']))
        with self.db: self.db.execute("UPDATE asset_files SET hash='wrong'")
        broken=backups.snapshot(self.path,self.path.parent)
        with broken.open('rb') as f,self.assertRaises(Error):
            backups.restore_copy(self.path,f,broken.stat().st_size)

    def test_editorial_review(self):
        c=self.request('characters','POST',name='小明',notes='不可见',personality='勇敢')
        sid=self.request('stories','POST',name='开篇',content='小明害怕水，遇到了林海。')['id']
        source=editorial.prepare(self.db,self.p,sid)
        self.assertNotIn('不可见',str(source))
        rows=[dict(kind='人设变化',character_id=c['id'],field='personality',value='怕水',quote='小明害怕水'),
              dict(kind='新增角色',name='林海',quote='遇到了林海'),
              dict(kind='设定冲突',quote='伪造',basis='勇敢')]
        with patch.object(editorial.text,'complete',return_value=json.dumps(rows)):
            items=editorial.scan(source)
        self.assertEqual(len(items),2)
        with self.db: editorial.store(self.db,self.p,sid,source,items)
        self.assertEqual(len(self.request('characters')),1)
        for r in self.request('reviews'):
            self.request('reviews/'+r['id'],'POST',status='confirmed')
        self.assertEqual(len(self.request('characters')),2)
        self.assertEqual(self.request('characters/'+c['id'])['personality'],'怕水')

    def test_package_associations_and_scopes(self):
        field=self.request('organizer','POST',kind='field',name='等级',data={'type':'number'})['id']
        a,b=[self.request('characters','POST',name=x,custom_fields={field:12},notes='不进包')['id'] for x in '甲乙']
        s=self.request('stories','POST',name='序章',character_ids=[a],participation={a:'见证人'})['id']
        image=self.image()
        self.request('assets/'+image,'PATCH',character_ids=[a],story_ids=[s],description='立绘',tags=['青色'],
                     character_links={a:{'caption':'画像','sort_order':5}},story_links={s:{'caption':'开头'}})
        self.request('','PATCH',cover_asset_id=image)
        self.assertEqual(self.request('search',q='青色')[0]['type'],'assets')
        self.assertIn(image,core.handle(self.db,'GET',['projects'],{})[0]['cover_url'])
        self.request('options','POST',category='relation_type',name='同窗',symmetric=True)
        edge={'source_id':a,'target_id':b,'type':'custom:同窗'}
        self.request('relationships','POST',**edge)
        self.request('relationships','POST',**edge,story_id=s)
        with self.assertRaises(Error): self.request('relationships','POST',source_id=b,target_id=a,type='custom:同窗',story_id=s)
        self.request('timeline','POST',title='相遇',story_id=s,character_ids=[a])
        self.request('organizer/'+field,'DELETE',revision=1)
        self.request('characters/'+a,'PATCH',revision=1,custom_fields={},occupation='老师')
        with self.db,exchange.export_project(self.db,self.p) as bundle:
            raw=bundle.read()
        preview=exchange.receive(self.db,io.BytesIO(raw),len(raw),False)
        with self.db:
            clone=exchange.receive(self.db,io.BytesIO(raw),len(raw),True)
        self.assertEqual(clone['counts'],{k:v for k,v in preview.items() if k!='name'})
        self.p=clone['id']
        image=self.request('assets')[0]
        self.assertEqual(clone['cover_asset_id'],image['id'])
        self.assertEqual(image['tags'],['青色'])
        c=next(c for c in self.request('characters') if c['name']=='甲')
        self.assertFalse(c['notes'])
        self.assertEqual(c['custom_fields'][field],12)
        self.assertEqual(image['character_links'][c['id']]['caption'],'画像')
        s=self.request('stories')[0]
        self.assertEqual(s['participation'][c['id']],'见证人')
        self.assertEqual(image['story_links'][s['id']]['caption'],'开头')
        self.assertCountEqual([edge['story_id'] for edge in self.request('relationships')],[None,s['id']])
        self.assertTrue(all(edge['symmetric'] for edge in self.request('relationships')))

    def test_merge_and_manual_batch(self):
        from time import time
        a,b=[self.request('characters','POST',name=x)['id'] for x in '甲乙']
        for revision in (1,2):
            self.request('characters/'+a,'PATCH',revision=revision,background='甲信任乙。'+str(revision))
        jobs=self.db.execute("SELECT * FROM analysis_jobs WHERE character_id=?",(a,)).fetchall()
        self.assertEqual(len(jobs),1)
        self.assertGreater(jobs[0]['lease'],time()+27)
        self.assertFalse(relations.worker_once(lambda:server.connect(self.path)))
        batch=self.request('analysis-batch','POST',characters=[a],stories=['missing'])
        self.assertEqual(batch['jobs'],[jobs[0]['id']])
        self.assertEqual(len(batch['skipped']),1)
        self.assertTrue(relations.worker_once(lambda:server.connect(self.path)))
        self.assertEqual(self.request('suggestions')[0]['evidence']['revision'],3)

    def test_budget(self):
        self.request('','PATCH',daily_tokens=50)
        with usage.scope(self.path,self.p,'test'):
            ticket=usage.reserve('model','昨日')
            usage.finish(ticket,{'usage':{'input_tokens':30,'output_tokens':20}})
            with self.assertRaises(Error) as error: usage.reserve('model','今日')
            self.assertEqual(error.exception.status,429)
        self.request('characters','POST',name='仍可编辑')
        report=self.request('usage','PATCH',model='model',input_rate=10,output_rate=20)
        self.assertEqual(report['today'],50)
        self.assertAlmostEqual(report['rows'][0]['cost'],0.0007)

    def test_chapter_order_and_export(self):
        import zipfile
        from xml.etree import ElementTree
        from archive_app.storage import book
        a=self.request('stories','POST',name='开场',summary='旧摘要',content='甲 < 乙')
        b=self.request('stories','POST',name='回忆',branch='支线',fork_id=a['id'])
        self.request('reorder','POST',stories=[dict(b,volume='第一卷'),dict(a,volume='第二卷')])
        md=book.export(self.db,self.p,{})[2].decode()
        self.assertLess(md.index('回忆'),md.index('开场'))
        self.assertNotIn('旧摘要',md)
        txt=book.export(self.db,self.p,{'format':'txt','branch':'main','summary':'1'})[2].decode()
        self.assertNotIn('回忆',txt)
        self.assertIn('旧摘要',txt)
        with zipfile.ZipFile(io.BytesIO(book.export(self.db,self.p,{'format':'docx'})[2])) as bundle:
            doc=ElementTree.fromstring(bundle.read('word/document.xml'))
            self.assertIn('甲 < 乙',''.join(doc.itertext()))

    def test_search_private_and_deleted(self):
        other=core.handle(self.db,'POST',['projects'],{'name':'另一个项目'})['id']
        self.request('characters','POST',name='角色',notes='私密备注')
        c=self.request('characters','POST',name='海风')
        self.request('characters/'+c['id'],'DELETE')
        with self.db: core.handle(self.db,'POST',['projects',other,'characters'],{'name':'海风'})
        self.assertFalse(self.request('search',q='私密备注',scope='all'))
        hits=self.request('search',q='海风',scope='all')
        self.assertEqual([h['project_id'] for h in hits],[other])
        self.assertFalse(self.request('search',q='海风',scope=self.p))

    def test_media_processing_and_retry(self):
        import subprocess
        from archive_app.storage import previews
        try: ffmpeg=previews.executable()
        except Error: self.skipTest('Optional FFmpeg is unavailable')
        for extension,options in [('png',['-frames:v','1']),('mp4',['-t','1','-pix_fmt','yuv420p']),('wav',['-t','1'])]:
            file=self.path.parent/('example.'+extension)
            stream='sine=frequency=660' if extension=='wav' else 'color=c=blue:s=64x64'
            subprocess.run([ffmpeg,'-loglevel','error','-f','lavfi','-i',stream,*options,str(file)],check=True,timeout=15)
            with self.db,file.open('rb') as src:
                asset=media.upload(self.db,self.p,{'name':file.name},src,file.stat().st_size)
            with patch.object(previews,'executable',side_effect=Error(422,'未安装')):
                self.assertEqual(previews.process(lambda:server.connect(self.path),self.p,asset['id'])['status'],'failed')
            result=previews.process(lambda:server.connect(self.path),self.p,asset['id'])
            self.assertEqual(result['status'],'ready',(extension,result))
            self.assertTrue(result['info'])
            row=self.db.execute('SELECT length(poster),length(compatible) FROM media_previews WHERE asset_id=?',(asset['id'],)).fetchone()
            if extension!='wav': self.assertGreater(row[0],0)
            if extension!='png': self.assertGreater(row[1],0)

    def test_group_canvas_archive_and_exchange(self):
        from archive_app.domain import work_groups
        from archive_app.storage import group_exchange
        with self.db:
            other=core.handle(self.db,'POST',['projects'],{'name':'外篇'})['id']
            group=work_groups.handle(self.db,'POST',['groups'],dict(name='项目组',projects=[self.p,other]))['id']
            doc=dict(schemaVersion=1,id='group-doc',title='回忆',nodes=[],connections=[],archiveOwner=dict(kind='group',id=group))
            self.db.execute("INSERT INTO canvas_storage VALUES('projects','group-doc','group',?,?,NULL)",(group,canvas_storage.encode(doc)))
            work_groups.handle(self.db,'POST',['groups',group,'archive'],{})
            with self.assertRaises(Error): canvas_storage.check_document(self.db,doc['id'])
            work_groups.handle(self.db,'POST',['groups',group,'unarchive'],{})
            canvas_storage.check_document(self.db,doc['id'])
        with self.db,group_exchange.export_group(self.db,group) as output: raw=output.read()
        preview=group_exchange.receive(self.db,io.BytesIO(raw),len(raw),False)
        self.assertEqual(preview['canvases'],['回忆'])
        with self.db: clone=group_exchange.receive(self.db,io.BytesIO(raw),len(raw),True)
        self.assertEqual(clone['counts'],{'canvases':1,'works':2})

    def test_private_edits_do_not_cancel_running_analysis(self):
        self.request('characters','POST',name='林海')
        c=self.request('characters','POST',name='阿梨',background='林海守护阿梨。')
        self.request('characters/'+c['id']+'/analyze','POST')
        analyze=relations.offline
        def during(data):
            self.request('characters/'+c['id'],'PATCH',revision=1,notes='未公开')
            return analyze(data)
        with patch.object(relations,'offline',side_effect=during):
            relations.worker_once(lambda:server.connect(self.path))
        self.assertEqual(len(self.request('suggestions',status='pending')),1)
        self.request('characters/'+c['id'],'PATCH',revision=2,background='没有关联')
        self.assertFalse(self.request('suggestions',status='pending'))
        self.assertEqual(len(self.request('suggestions',status='superseded')),1)

    def test_story_evidence_trash(self):
        a,b=[self.request('characters','POST',name=n)['id'] for n in ['林海','阿梨']]
        story=self.request('stories','POST',name='初识',content='林海守护阿梨。',character_ids=[a,b])
        path='stories/'+story['id']
        self.request(path+'/analyze','POST')
        self.assertTrue(relations.worker_once(lambda:server.connect(self.path)))
        suggested=self.request('suggestions',status='pending')[0]
        self.request('suggestions/'+suggested['id']+'/accept','POST')
        self.request(path,'DELETE')
        edge=self.request('relationships')[0]
        self.assertEqual(edge['evidence_state'],'deleted')
        self.assertEqual(edge['evidence'],suggested['evidence'])

    def test_templates_fields_and_catalog(self):
        values={}
        for kind,value in [('text','示例'),('number',0),('boolean',False),('enum','乙')]:
            field=self.request('organizer','POST',kind='field',name=kind,data={'type':kind,'choices':['甲','乙']})
            values[field['id']]=value
        c=self.request('characters','POST',name='甲',custom_fields=values)
        self.assertEqual(c['custom_fields'],values)
        with self.assertRaises(Error):
            self.request('characters','POST',name='错误',custom_fields={field['id']:'丙'})
        self.request('organizer','POST',kind='template',name='模板',data={**c,'notes':'私密备注'})
        self.assertNotIn('私密备注',str(self.request('organizer')))
        s=self.request('stories','POST',name='后记')
        for kind in ('place','item','organization','clue'):
            data={'aliases':['旧称'],'description':'示例','stories':[s['id']],'entries':[{'character':c['id'],'role':'会长','start':'五月'}]}
            self.request('organizer','POST',kind=kind,name=kind,data=data)
        self.assertEqual(len(self.request('organizer')['records']),9)
        self.request('archive','POST')
        with self.assertRaises(Error): self.request('organizer','POST',kind='place',name='只读')

    def test_semantic_matching_cites_only_public_text(self):
        from archive_app.ai import semantic
        self.request('characters','POST',name='林海',notes='隐私字句')
        other=self.request('stories','POST',name='移除',content='已删原文')
        self.request('stories/'+other['id'],'DELETE')
        self.request('stories','POST',name='港口',content='一滴水从眼角滑落。')
        def model(payload,instructions):
            self.assertNotIn('隐私字句',payload)
            self.assertNotIn('已删原文',payload)
            rows=json.loads(payload)['passages']
            i=next(r['index'] for r in rows if r['title']=='港口')
            return json.dumps([dict(index=i,quote='一滴水从眼角滑落。',score=4),dict(index=0,quote='捏造',score=5)])
        with patch.object(semantic.text,'complete',side_effect=model):
            results=semantic.search(self.db,self.p,{'q':'伤心'},lambda:None)
        self.assertEqual([r['name'] for r in results],['港口'])

    def test_fork_restore_requires_explicit_choice(self):
        source=self.request('stories','POST',name='来源')
        branch=self.request('stories','POST',name='平行世界',fork_id=source['id'],content='最初')
        path='stories/'+branch['id']
        origin='stories/'+source['id']
        self.request(origin,'DELETE')
        changed=self.request(path,'PATCH',revision=1,content='编辑',fork_id=source['id'])
        self.assertEqual(changed['fork_id'],source['id'])
        restore=path+'/revisions/1/restore'
        with self.assertRaises(Error) as blocked: self.request(restore,'POST',revision=2)
        self.assertEqual(blocked.exception.status,409)
        self.assertEqual(blocked.exception.details,{'trashed_fork':'来源'})
        self.assertEqual(self.request(path)['revision'],2)
        text=self.request(restore,'POST',revision=2,fork_action='skip')
        self.assertEqual((text['fork_id'],text['content']),('','最初'))
        self.assertEqual(len(self.request('trash')),1)
        restored=self.request(restore,'POST',revision=3,fork_action='restore')
        self.assertEqual((restored['fork_id'],restored['revision']),(source['id'],4))
        self.assertFalse(self.request('trash'))

    def test_event_partial_patch_and_explicit_unlink(self):
        a,b=[self.request('characters','POST',name=n)['id'] for n in '甲乙']
        sid=self.request('stories','POST',name='幕后')['id']
        path='timeline/'+self.request('timeline','POST',title='起程',moment='夏天',branch='东线',
            character_ids=[a,b],story_id=sid,sort_order=6)['id']
        targets=['characters/'+a,'stories/'+sid]
        for target in targets: self.request(target,'DELETE')
        visible=self.request('timeline')[0]
        self.assertEqual(visible['character_ids'],[b])
        self.assertTrue(visible['hidden_story'])
        self.request(path,'PATCH',title='返程',revision=1,story_id='',character_ids=[])
        for target in targets: self.request(target+'/restore','POST')
        e=self.request('timeline')[0]
        self.assertEqual((e['character_ids'],e['story_id'],e['branch'],e['moment'],e['sort_order']),([a],sid,'东线','夏天',6))
        self.request(path,'PATCH',revision=2,story_id='',character_ids=[])
        self.assertIsNone(self.request('timeline')[0]['story_id'])
        self.assertFalse(self.request('timeline')[0]['character_ids'])

    def test_restore_snapshot_replaces_only_active_custom_values(self):
        active,retired=[self.request('organizer','POST',name=n,kind='field',data={'type':'number'})['id'] for n in ('等级','旧等级')]
        path='characters/'+self.request('characters','POST',name='甲')['id']
        self.request(path,'PATCH',revision=1,custom_fields={active:55,retired:8})
        self.request('organizer/'+retired,'DELETE',revision=1)
        result=self.request(path+'/revisions/1/restore','POST',revision=2)
        self.assertEqual(result['custom_fields'],{retired:8})
        self.assertEqual(self.request(path+'/revisions')[0]['snapshot']['custom_fields'],{retired:8})
        restored=self.request(path+'/revisions/2/restore','POST',revision=3)
        self.assertEqual(restored['custom_fields'],{active:55,retired:8})

    def test_unsent_call_releases_budget_and_can_retry(self):
        from archive_app.ai import text
        self.request('','PATCH',daily_tokens=50)
        connection=({'format':'chat','model':'m'},'http://localhost','')
        reply=json.dumps({'choices':[{'message':{'content':'ok'}}],'usage':{'prompt_tokens':17,'completion_tokens':2}}).encode()
        with usage.scope(self.path,self.p,'ask'), patch.object(text,'open_text',side_effect=[Error(503,'发送前失败'),io.BytesIO(reply)]) as transport:
            with self.assertRaises(Error) as first: text.complete('a','b',connection=connection)
            self.assertEqual(first.exception.status,503)
            report=self.request('usage')
            self.assertEqual((report['today'],report['held'],report['rows'][0]['status']),(0,0,'failed'))
            self.assertEqual(text.complete('a','b',connection=connection),'ok')
            self.assertEqual(transport.call_count,2)
        self.assertEqual(self.request('usage')['today'],19)

    def test_unknown_usage_and_billed_failure_are_distinct(self):
        from archive_app.ai import text
        connection=({'format':'chat','model':'m'},'http://localhost','')
        reply=json.dumps({'choices':[{'finish_reason':'length'}],'usage':{'prompt_tokens':9,'completion_tokens':10}}).encode()
        with usage.scope(self.path,self.p,'ask'),patch.object(text,'open_text',side_effect=[io.BytesIO(b'{'),io.BytesIO(reply)]):
            for _ in range(2):
                with self.assertRaises(Error): text.complete('a','b',connection=connection)
        report=self.request('usage')
        self.assertEqual(report['today'],19)
        self.assertGreater(report['held'],0)
        self.assertEqual({(r['status'],r['failed']) for r in report['rows']},{('unknown',1),('actual',1)})

    def story_proposal(self):
        a,b=[self.request('characters','POST',name=n)['id'] for n in ('林海','阿梨')]
        chapter=self.request('stories','POST',name='出航',character_ids=[a,b],content='林海守护阿梨。')
        other=self.request('stories','POST',name='归航')
        edge={'type':'protects','source_id':a,'target_id':b,'strength':1,'description':'旧描述'}
        for sid in (None,chapter['id'],other['id']):
            self.request('relationships','POST',story_id=sid,**edge)
        self.request('stories/'+chapter['id']+'/analyze','POST')
        relations.worker_once(lambda:server.connect(self.path))
        proposal=self.request('suggestions',status='pending')[0]
        existing={r['story_id']:r for r in self.request('relationships')}
        return chapter,other,proposal,existing

    def test_reorder_keeps_proposal_until_evidence_or_cast_changes(self):
        chapter,other,proposal,_=self.story_proposal()
        self.request('reorder','POST',stories=[dict(other,volume='上卷'),dict(chapter,volume='下卷')])
        self.assertEqual(self.request('suggestions',status='pending')[0]['id'],proposal['id'])
        self.assertEqual(self.request('suggestions')[0]['evidence']['revision'],1)
        self.request('stories/'+chapter['id'],'PATCH',revision=2,character_ids=chapter['character_ids'][:1])
        self.assertFalse(self.request('suggestions',status='pending'))

    def test_scoped_review_updates_only_selected_relationship(self):
        chapter,other,proposal,edges=self.story_proposal()
        target=edges[chapter['id']]
        self.assertEqual(proposal['story_id'],chapter['id'])
        self.assertEqual((proposal['base_id'],proposal['base_revision']),(target['id'],1))
        self.request('suggestions/'+proposal['id']+'/accept','POST',edits={'story_id':chapter['id'],'strength':5})
        rows=self.request('relationships')
        self.assertEqual(len(rows),3)
        for r in rows:
            self.assertEqual((r['revision'],r['strength']),(2,5) if r['id']==target['id'] else (1,1))

    def test_redirected_review_checks_the_final_scope_revision(self):
        chapter,other,proposal,edges=self.story_proposal()
        target=edges[other['id']]
        path='suggestions/'+proposal['id']+'/accept'
        edits={'story_id':other['id'],'strength':4}
        self.request('relationships/'+target['id'],'PATCH',revision=1,description='已更改')
        with self.assertRaises(Error) as stale:
            self.request(path,'POST',edits=edits,expected={'id':target['id'],'revision':1})
        self.assertEqual(stale.exception.status,409)
        self.request(path,'POST',edits=edits,expected={'id':target['id'],'revision':2})
        for r in self.request('relationships'):
            self.assertEqual(r['revision'],3 if r['id']==target['id'] else 1)

    def test_duplicate_event_requires_confirmed_match(self):
        a,b=[self.request('characters','POST',name=n)['id'] for n in '甲乙']
        s=self.request('stories','POST',name='序章')['id']
        data=dict(title='初遇',character_ids=[a,b],story_id=s,branch='西线',sort_order=12,moment='春日')
        path='timeline/'+self.request('timeline','POST',**data)['id']
        self.request(path,'DELETE',revision=1)
        self.request('timeline','POST',**dict(data,branch='东线'))
        self.request('timeline','POST',**dict(data,character_ids=[a]))
        match=self.request('timeline','POST',**dict(data,character_ids=[b,a]))['id']
        with self.assertRaises(Error) as conflict:self.request(path+'/restore','POST')
        details=conflict.exception.details
        self.assertEqual([r['id'] for r in details['duplicates']],[match])
        self.assertEqual(len(self.request('timeline')),3)
        self.request(path+'/restore','POST',revision=details['revision'],keep_duplicates={match:1})
        self.assertEqual(len(self.request('timeline')),4)

    def test_analysis_revision_survives_restart_but_not_text_changes(self):
        chapter,_,proposal,_=self.story_proposal()
        path='stories/'+chapter['id']
        self.request(path,'PATCH',revision=1,volume='卷二')
        server.initialize(self.path)
        self.assertEqual(self.request('suggestions',status='pending')[0]['id'],proposal['id'])
        self.request(path,'PATCH',revision=2,summary='摘要已变')
        self.assertFalse(self.request('suggestions',status='pending'))
        self.request(path+'/analyze','POST')
        self.assertTrue(relations.worker_once(lambda:server.connect(self.path)))
        self.assertTrue(self.request('suggestions',status='pending'))
        self.request(path,'PATCH',revision=3,content='全新正文')
        self.assertFalse(self.request('suggestions',status='pending'))

    def test_budget_unknown_timeout_and_unsent_image(self):
        from archive_app.ai import illustration,text
        from urllib.error import URLError
        config=({'format':'openai','model':'mock'},'http://127.0.0.1','')
        with usage.scope(self.path,self.p,'illustrations'),patch.object(illustration.ai_config,'provider',return_value=config),patch.object(illustration,'build_opener') as opener:
            opener.return_value.open.side_effect=URLError(ConnectionRefusedError())
            with self.assertRaises(Error): illustration.render('测试',[])
        self.assertEqual(self.request('usage')['held'],0)
        self.assertEqual(self.request('usage')['rows'][0]['status'],'failed')
        with usage.scope(self.path,self.p,'ask'),patch.object(text,'open_text',side_effect=TimeoutError()):
            with self.assertRaises(Error): text.complete('a','b',connection=({'format':'chat','model':'mock'},'http://127.0.0.1',''))
        self.assertEqual(self.request('usage')['today'],0)
        self.assertGreater(self.request('usage')['held'],0)
