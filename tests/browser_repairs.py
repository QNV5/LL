"""Standalone Edge smoke checks. Run python -B -X utf8 -m tests.browser_repairs."""
import tempfile
import threading
from pathlib import Path
from contextlib import closing

from playwright.sync_api import sync_playwright
from archive_app import server
from archive_app.domain import core


def verify_review_and_restore(page,home,api,c,s):
    # A writing conversation owns its own compact story list.
    req=page.request
    branch=req.post(api+'/stories',data=dict(name='支线',branch='平行',fork_id=s,content='原始文本',character_ids=[c])).json()
    path=api+'/stories/'+branch['id']
    turn=dict(question='改写',reply='创作会话提交的新正文',setup=dict(story_id=branch['id'],character_ids=[c]),
              sources=[dict(title='支线',kind='stories',id=branch['id'],revision=1)])
    assert req.post(api+'/conversations',data=dict(name='创作',mode='write',transcript=dict(turns=[turn]))).ok
    page.goto(home+'agent//write')
    page.locator('button[data-update]').first.click()
    fork=page.locator('#editor[open] [name=fork_id]')
    fork.wait_for()
    assert fork.input_value()==s and fork.locator('option').count()>=2,(fork.inner_html(),fork.input_value(),s)
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    assert req.get(path).json()['fork_id']==s
    page.locator('button[data-act=edit-story]').first.click()
    page.locator('#editor[open]').wait_for()
    assert fork.input_value()==s
    page.locator('#cancel-dialog').click()
    assert req.delete(api+'/stories/'+s,data={}).ok
    page.locator('[data-act=restore-version][data-id="1"]').click()
    page.locator('#submit-dialog').click()
    page.locator('#editor [name=fork_action]').select_option('restore')
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    assert req.get(path).json()['content']=='原始文本'
    assert req.get(api+'/stories/'+s).ok

    event=dict(title='码头相遇',story_id=s,character_ids=[c],description='事件原文')
    existing=req.post(api+'/timeline',data=event).json()['id']
    for target in ('/stories/'+s,'/characters/'+c):
        assert req.delete(api+target,data={}).ok
    page.goto(home+'timeline')
    page.locator('[data-act=timeline-edit]').first.click()
    page.locator('#editor[open] [name=title]').fill('再次相遇')
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    for target in ('/stories/'+s,'/characters/'+c):
        assert req.post(api+target+'/restore',data={}).ok
    saved=req.get(api+'/timeline').json()[0]
    assert saved['story_id']==s and saved['character_ids']==[c]
    event['title']='再次相遇'
    assert req.delete(api+'/timeline/'+existing,data={'revision':2}).ok
    assert req.post(api+'/timeline',data=event).ok
    page.goto(home+'trash')
    restore=page.locator('button[data-act=restore-item][data-id="timeline/'+existing+'"]')
    restore.click()
    page.locator('#editor').get_by_text('事件原文',exact=True).wait_for()
    page.locator('#cancel-dialog').click()
    assert len(req.get(api+'/timeline').json())==1
    restore.click()
    page.locator('#editor[open]').wait_for()
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    assert len(req.get(api+'/timeline').json())==2

    field=next(r['id'] for r in req.get(api+'/organizer').json()['records'] if r['kind']=='field')
    before=req.get(api+'/characters/'+c).json()
    assert req.patch(api+'/characters/'+c,data={'revision':before['revision'],'custom_fields':{field:55}}).ok
    page.goto(home+'characters/'+c+'/history')
    page.locator('[data-act=restore-version][data-id="1"]').click()
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    assert req.get(api+'/characters/'+c).json()['custom_fields']=={}
    assert req.patch(api,data={'ai_mode':'offline'}).ok
    b=next(row for row in req.get(api+'/characters').json() if row['name']=='阿梨')
    story=req.post(api+'/stories',data=dict(name='同行',content='林海守护阿梨。',character_ids=[c,b['id']])).json()
    for sid,label in [(story['id'],'章节原值'),(None,'全局原值')]:
        assert req.post(api+'/relationships',data=dict(source_id=c,target_id=b['id'],type='protects',
            description=label,story_id=sid,strength=1)).ok
    assert req.post(api+'/stories/'+story['id']+'/analyze',data={}).ok
    return story['id']


def confirm_scoped_review(page,home,api,sid):
    page.goto(home+'suggestions')
    page.locator('[data-act=accept-suggestion]').first.click()
    scope=page.locator('#editor[open] select[name=story_id]')
    comparison=page.locator('#editor .relation-compare')
    assert scope.input_value()==sid and '章节原值' in comparison.inner_text()
    scope.select_option('')
    assert '全局原值' in comparison.inner_text()
    scope.select_option(sid)
    assert '章节原值' in comparison.inner_text()
    page.locator('#submit-dialog').click()
    page.locator('#editor').wait_for(state='hidden')
    edges=[r for r in page.request.get(api+'/relationships').json() if r['type']=='protects']
    assert len(edges)==2 and all(e['revision']==(2 if e['story_id']==sid else 1) for e in edges)


def main():
    with tempfile.TemporaryDirectory() as work, server.ArchiveServer(('127.0.0.1',0),server.Handler) as app, sync_playwright() as playwright:
        path=app.db_path=Path(work)/'temp.sqlite3'
        server.initialize(path)
        app.ui_version=server.frontend_versions()
        app.update_stop=threading.Event()
        app.daemon_threads=True
        with closing(server.connect(path)) as db,db:
            p=core.handle(db,'POST',['projects'],{'name':'测试工程','ai_mode':'off'})['id']
            c=core.handle(db,'POST',['projects',p,'characters'],{'name':'林海'})['id']
            s=core.handle(db,'POST',['projects',p,'stories'],{'name':'序章','content':'林海出现。','character_ids':[c]})['id']
        threading.Thread(target=app.serve_forever,daemon=True).start()
        url='http://127.0.0.1:'+str(app.server_port)
        home=url+'/archive.html#'+p+'/'
        api=url+'/api/projects/'+p
        browser=playwright.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page()
        page.set_default_timeout(6000)
        page.add_init_script("localStorage.setItem('archive-release-read:"+server.release_version()+"','1')")
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        try:
            for area in ['library','characters','stories','relations','suggestions','reviews','assets','agent','worldview','settings','trash','search','timeline']:
                page.goto(home+area)
                page.wait_for_function("area=>location.hash.includes(area) && document.querySelector('.nav-btn.active')?.dataset.id===area",arg=area)
                page.wait_for_timeout(220)
                assert '无法读取工作区' not in page.locator('#archive-view').inner_text(),area
            page.goto(home+'characters/'+c+'/profile')
            page.locator('[data-act=edit-char]').first.click()
            page.locator('#editor [name=occupation]').fill('待恢复草稿')
            dialogs=[]
            def accept(d):
                dialogs.append(d.message)
                d.accept()
            page.on('dialog',accept)
            page.keyboard.press('Escape')
            page.locator('#editor').wait_for(state='hidden')
            page.locator('[data-act=edit-char]').first.click()
            page.locator('#editor').wait_for(state='visible')
            assert page.locator('#editor [name=occupation]').input_value()=='待恢复草稿'
            assert len(dialogs)==2,dialogs
            assert page.request.patch(api+'/characters/'+c,data={'revision':1,'occupation':'其他页面'}).ok
            page.locator('#submit-dialog').click()
            page.locator('#conflict input').check()
            assert '其他页面' in page.locator('#conflict').inner_text()
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            assert page.request.get(api+'/characters/'+c).json()['occupation']=='待恢复草稿'
            page.goto(home+'library')
            page.locator('[data-act=library-tab][data-id=field]').click()
            page.locator('[data-act=add-entry][data-id=field]').click()
            page.locator('#editor input[name=name]').fill('初见年龄')
            page.locator('#editor select[name=type]').select_option('number')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            page.goto(home+'characters')
            page.locator('[data-act=character-layout]').click()
            page.locator('[data-act=favorite]').first.click()
            page.get_by_text('★ 林海',exact=True).first.wait_for()
            page.locator('[data-act=edit-char]').first.click()
            page.locator('#editor [name=name]').fill('阿梨')
            page.locator('#editor input[name^="custom."]').first.fill('18')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            page.get_by_text('初见年龄',exact=True).first.wait_for()
            page.goto(home+'stories/'+s)
            page.locator('[data-act=edit-story]').first.click()
            page.locator('#editor [name=volume]').fill('第一卷')
            page.locator('#editor [name="caption.'+c+'"]').fill('主角')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            assert page.request.get(api+'/stories/'+s).json()['participation'][c]=='主角'
            page.goto(home+'library')
            page.locator('[data-act=library-tab][data-id=template]').click()
            page.locator('[data-act=add-entry][data-id=template]').click()
            page.locator('#editor input[name=name]').fill('访客')
            page.locator('#editor select[name=source]').select_option(c)
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            page.goto(home+'characters')
            page.locator('[data-act=edit-char]').first.click()
            page.locator('#editor select[name=template]').select_option(label='访客')
            assert page.locator('#editor [name=occupation]').input_value()=='待恢复草稿'
            page.locator('#cancel-dialog').click()
            page.locator('#filters input[name=query]').fill('林海')
            page.locator('#filters button[type=submit]').click()
            page.get_by_text('当前匹配 1 位',exact=True).wait_for()
            page.locator('[data-act=save-filter]').click()
            page.locator('#editor [name=name]').fill('只看林海')
            page.locator('#submit-dialog').click()
            page.locator('[data-act=use-filter]').first.wait_for()
            page.locator('[data-act=use-filter]').first.click()
            page.locator('[data-act=tag-batch]').first.click()
            page.locator('#editor [name=tags]').fill('旅行者')
            page.locator('#submit-dialog').click()
            page.get_by_text('林海 · 成功',exact=True).first.wait_for()
            page.locator('#cancel-dialog').click()
            assert page.request.get(api+'/characters/'+c).json()['tags']==['旅行者']
            page.goto(home+'assets')
            page.locator('[data-act=upload]').first.click()
            import base64
            png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIW2P4//8/AwAI/AL+KDvKAAAAAElFTkSuQmCC')
            page.locator('#editor [name=file]').set_input_files(dict(name='cover.png',mimeType='image/png',buffer=png))
            page.locator('#submit-dialog').click()
            page.locator('[data-act=edit-asset]').first.wait_for()
            page.locator('[data-act=edit-asset]').first.click()
            page.locator('#editor [name=description]').fill('收藏蓝图')
            page.locator('#editor [name=character_ids][value="'+c+'"]').check()
            page.locator('#editor [name="caption.'+c+'"]').fill('初见')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            page.goto(home+'settings')
            page.locator('[data-act=edit-project]').first.click()
            page.locator('#editor select[name=cover_asset_id]').select_option(label='cover.png')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            assert page.request.get(api).json()['cover_asset_id']
            page.goto(home+'search')
            page.locator('#filters input[name=query]').fill('收藏蓝图')
            page.locator('#filters button[type=submit]').click()
            page.get_by_text('cover.png',exact=True).first.wait_for()
            page.goto(home+'relations')
            page.locator('[data-act=edit-relation]').first.click()
            page.locator('#editor [name=story_id]').select_option(s)
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            page.locator('[data-act=toggle-proposals]').click()
            page.get_by_text('隐藏待审核建议',exact=True).first.wait_for()
            page.goto(home+'worldview')
            page.locator('#worldview-section').click()
            page.locator('#editor [name=body]').fill('群岛')
            page.locator('#submit-dialog').click()
            page.locator('#worldview-save').click()
            page.get_by_text('已保存',exact=True).first.wait_for()
            page.locator('#worldview-history').click()
            page.locator('#world-compare').wait_for()
            page.locator('#cancel-dialog').click()
            page.goto(home+'agent//simulate')
            page.locator('#chat-new').click()
            page.locator('#editor [name=title]').fill('新模拟')
            page.locator('#submit-dialog').click()
            page.locator('#editor').wait_for(state='hidden')
            assert page.locator('#chat-select option:checked').inner_text()=='新模拟'
            records=page.request.get(api+'/conversations?mode=simulate').json()
            item=next(r for r in records if r['name']=='新模拟')
            turn=dict(question='天色暗了',author='导演',firstFloor=1,setup=dict(character_ids=[c]),turns=[
                dict(character_id=None,name='旁白',content='落雨。'),dict(character_id=c,name='林海',content='走吧。')])
            assert page.request.patch(api+'/conversations/'+item['id'],data={'revision':item['revision'],'transcript':{'turns':[turn]}}).ok
            page.reload()
            page.locator('#chat-story').click()
            page.locator('#editor input[name=start]').fill('2')
            page.locator('#submit-dialog').click()
            page.locator('#generate-summary').wait_for()
            content=page.locator('#editor textarea[name=content]').input_value()
            assert '旁白：落雨。' in content and '林海：走吧。' in content and '天色暗了' not in content,content
            page.locator('#cancel-dialog').click()
            from archive_app.domain import relations
            chapter=verify_review_and_restore(page,home,api,c,s)
            assert relations.worker_once(lambda:server.connect(path))
            confirm_scoped_review(page,home,api,chapter)
            page.goto(url+'/canvas?owner=project&ownerId='+p)
            page.get_by_text('新建画布',exact=True).first.click(timeout=16000)
            page.get_by_text('画布 1',exact=True).first.click()
            page.wait_for_url('**/canvas/*',timeout=15000)
            doc=page.url
            assert page.request.post(api+'/archive',data={}).ok
            page.get_by_text('已归档，只读',exact=False).first.wait_for(timeout=12000)
            page.reload()
            page.get_by_text('已归档，只读',exact=False).first.wait_for(timeout=12000)
            page.goto(url+'/canvas?owner=project&ownerId='+p)
            page.get_by_text('已归档，只读',exact=False).first.wait_for(timeout=12000)
            assert page.get_by_text('新建画布',exact=True).count()==0
            assert page.request.post(api+'/unarchive',data={}).ok
            page.get_by_text('新建画布',exact=True).first.wait_for(timeout=12000)
            assert not errors,errors
            print('EDGE OK',doc)
        except Exception:
            print('ERRORS',errors,'URL',page.url,'BODY',page.locator('body').inner_text()[:1300])
            raise
        finally:
            app.update_stop.set()
            browser.close()
            app.shutdown()


if __name__=='__main__': main()
