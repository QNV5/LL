"""Responsive layout checks with a temporary server, library and theme settings."""
import argparse
import json
import tempfile
import threading
from contextlib import closing
from pathlib import Path

from playwright.sync_api import sync_playwright

from archive_app import server
from archive_app.domain import core, work_groups, timeline, relations


def seed(path):
    with closing(server.connect(path)) as db,db:
        projects=[core.handle(db,'POST',['projects'],dict(name=n,type='长篇小说',description=d))['id']
                  for n,d in [('潮汐来信','岛屿、灯塔与一封迟到的信。'),('远岸纪事',''),('群星之歌','一段跨越时间与记忆的旅程。')]]
        p=projects[0]
        group=work_groups.handle(db,'POST',['groups'],dict(name='海港三部曲',projects=projects))['id']
        chars=[core.handle(db,'POST',['projects',p,'characters'],dict(name=n,occupation=role,tags=tags,faction='南城'))['id']
               for n,role,tags in [('林海','守塔人',['主角','勇敢']),('阿梨','向导',[]),('白霜','旅行者',['搭档']),
                                   ('陈铎','船长',['配角']),('叶青','画师',[]),('阿泽','信使',['邮局'])]]
        stories=[core.handle(db,'POST',['projects',p,'stories'],dict(name=n,kind='chapter',sort_order=i,
                 content='林海守护阿梨。',summary='潮汐退去，海岸边留下了一只旧木箱。',character_ids=chars[:2]))['id']
                 for i,n in enumerate(['第一章 归港','第二章 潮音','第三章 旧日回声'])]
        timeline.handle(db,'POST',['projects',p,'timeline'],dict(title='初遇',character_ids=chars[:2],story_id=stories[0],
                        moment='夏日清晨',description='码头边，船笛响起。'))
        relations.handle(db,'POST',['projects',p,'relationships'],dict(source_id=chars[0],target_id=chars[1],
                         type='protects',story_id=stories[0],strength=2,description='同行'))
        relations.enqueue_story(db,p,stories[0],manual=True)
    relations.worker_once(lambda:server.connect(path))
    return p,group,chars[0],stories[0]


def audit(page):
    return page.evaluate("""() => {
      const issues = [];
      const visible = el=>el && el.getClientRects().length && el.getBoundingClientRect().width;
      const bounds = document.documentElement;
      if (bounds.scrollWidth>innerWidth+1) issues.push('page overflow '+bounds.scrollWidth);
      for (const el of document.querySelectorAll('main,.panel,.actions,.toolbar,.page-head,.form-grid,.site-head,dialog[open],#editor-fields,.settings-group,.row,.project-card,.tile,.tabs,.scene-fields')) {
        if (!visible(el)) continue;
        if (el.scrollWidth>el.clientWidth+2) issues.push((el.id||el.className)+' overflow '+(el.scrollWidth-el.clientWidth));
      }
      for (const bar of document.querySelectorAll('.page-head > .actions,.site-head,.toolbar,dialog footer')) {
        const controls=[...bar.querySelectorAll('input:not([type=checkbox]),select,button,a.button')].filter(visible);
        for (const [i,el] of controls.entries()) {
          const a=el.getBoundingClientRect();
          for (const other of controls.slice(0,i)) {
            const b=other.getBoundingClientRect();
            if (Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>2 && Math.min(a.right,b.right)-Math.max(a.left,b.left)>2) issues.push('overlap '+el.textContent.slice(0,10));
          }
        }
      }
      for (const row of document.querySelectorAll('.filter-bar,.relation-filters,.analysis-filters,.relation-endpoints,.form-grid,.exchange-cards')) {
        const controls=[...row.querySelectorAll('input:not([type=checkbox],[type=radio]),select,.searchable-select-trigger,.filter-buttons button,.relation-endpoints button,.exchange-cards .primary')].filter(visible);
        for (const [i,el] of controls.entries()) {
          const a=el.getBoundingClientRect();
          for (const other of controls.slice(0,i)) {
            const b=other.getBoundingClientRect();
            if (Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top)>12 && Math.abs(a.bottom-b.bottom)>1) issues.push('control baseline '+row.className);
          }
        }
      }
      const cards=[...document.querySelectorAll('.character-grid .character-card')].filter(visible);
      if (cards.length && cards.some(c=>c.offsetHeight!==cards[0].offsetHeight)) issues.push('card height');
      return issues;
    }""")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--capture',type=Path)
    parser.add_argument('--themes',nargs='+',default=['apple','default','cathedral-glass'])
    parser.add_argument('--widths',nargs='+',type=int,default=[1440,1160,900,768,600,390,320])
    opts=parser.parse_args()
    with tempfile.TemporaryDirectory() as work,server.ArchiveServer(('127.0.0.1',0),server.Handler) as app,sync_playwright() as playwright:
        path=app.db_path=Path(work)/'test.sqlite3'
        app.theme.config_path=Path(work)/'config.json'
        app.ui_version=server.frontend_versions()
        app.update_stop=threading.Event()
        app.daemon_threads=True
        server.initialize(path)
        p,group,c,s=seed(path)
        threading.Thread(target=app.serve_forever,daemon=True).start()
        base='http://127.0.0.1:'+str(app.server_port)
        home='/archive.html#'+p+'/'
        routes={name:home+name for name in ['characters','stories','library','worldview','timeline','assets',
            'relations','suggestions','reviews','agent','search','settings','trash']}
        routes.update(profile=home+'characters/'+c,story=home+'stories/'+s,simulate=home+'agent//simulate',
            program='/archive.html#/program-settings',projects='/projects.html',groups='/groups.html',exchange='/exchange.html',
            changelog='/changelog.html',**{'group-'+view:'/groups.html?group='+group+'#'+view
            for view in ['overview','appearances','graph','analysis','settings']})
        routes.update(canvas=home+'canvas',group_canvas='/groups.html?group='+group+'#canvas')
        browser=playwright.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(device_scale_factor=.65 if opts.capture else 1)
        page.add_init_script("if (location.protocol==='http:') localStorage.setItem('archive-release-read:"+server.release_version()+"','1')")
        page.set_default_timeout(6000)
        errors=[]
        page.on('pageerror',lambda exc:errors.append(str(exc)))
        checked=0
        try:
            for theme in opts.themes:
                app.theme.config_path.write_text(json.dumps({'theme':theme}))
                page.goto('about:blank')
                for name,route in routes.items():
                    page.set_viewport_size({'width':opts.widths[0],'height':950})
                    page.goto(base+route)
                    canvas=None
                    if name in ('canvas','group_canvas'):
                        frame=page.locator('iframe.workspace-canvas:not([hidden])').first
                        frame.wait_for()
                        canvas=frame.element_handle().content_frame()
                        canvas.locator('.canvas-create-actions button').last.wait_for(timeout=15000)
                        if not canvas.locator('.canvas-library article').count():
                            canvas.get_by_text('新建画布',exact=True).click()
                        canvas.locator('.canvas-library article input[type=checkbox]').first.check()
                        canvas.get_by_text('下载选中',exact=True).wait_for()
                    elif route.startswith(home):
                        page.wait_for_function("area=>document.querySelector('.nav-btn.active')?.dataset.id===area",arg=route[len(home):].split('/')[0])
                        page.locator('#archive-view .page-head, #archive-view .empty').first.wait_for()
                        page.wait_for_timeout(60)
                        assert '无法读取工作区' not in page.locator('#archive-view').inner_text(),name
                    else: page.wait_for_timeout(130)
                    for action in [None]+({'characters':['edit-char'],'stories':['edit-story'],'timeline':['timeline-new'],'suggestions':['accept-suggestion']}.get(name,[])):
                        if action:
                            page.locator('[data-act="'+action+'"]').first.click()
                            page.locator('#editor[open]').wait_for()
                        for width in opts.widths:
                            page.set_viewport_size({'width':width,'height':900})
                            page.evaluate('document.fonts.ready')
                            page.wait_for_timeout(30)
                            label=f'{theme}-{width}-{action or name}'
                            issues=audit(page)
                            if canvas:
                                issues.extend(audit(canvas))
                                if canvas.locator('.canvas-create-actions').evaluate(
                                    'row=>row.scrollWidth>row.clientWidth+1 || row.firstElementChild.offsetTop!==row.lastElementChild.offsetTop'):
                                    issues.append('canvas toolbar alignment')
                            if issues: errors.append((label,issues))
                            checked+=1
                            if opts.capture:
                                page.screenshot(path=str(opts.capture/(label+'.jpg')),type='jpeg',quality=86,animations='disabled')
                        if action: page.locator('#cancel-dialog').click()
            print('CHECKS',checked,'ISSUES',len(errors),flush=True)
            for error in errors: print('LAYOUT',error,flush=True)
            if errors: raise AssertionError('Responsive layout check failed')
        finally:
            app.update_stop.set()
            browser.close()
            app.shutdown()


if __name__=='__main__': main()
