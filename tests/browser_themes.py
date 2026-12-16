"""Appearance workflow with an isolated database/config and real browser."""
import argparse
import base64
import json
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

from archive_app import server
from tests.browser_layout import audit, seed
from tests.test_themes import PNG


def verify_liquid_material(page, app, base, characters, capture):
    page.emulate_media(color_scheme='light', reduced_motion='no-preference', forced_colors='none')
    page.set_viewport_size({'width': 1440, 'height': 800})
    page.goto(base + characters)
    sidebar = page.locator('#side[data-liquid-selection]')
    sidebar.wait_for()
    page.evaluate('document.fonts.ready')
    header = page.locator('.site-head')
    assert 'blur(' in header.evaluate('el => getComputedStyle(el).backdropFilter')
    assert 'blur(' in sidebar.evaluate('el => getComputedStyle(el).backdropFilter')
    assert page.locator('.character-card').first.evaluate('el => getComputedStyle(el).backdropFilter') == 'none'

    # The same capsule slides to the selected item even when routing rebuilds the buttons.
    sidebar.evaluate("""side => {
      side.addEventListener('transitionrun', event => {
        if (event.pseudoElement === '::before' && event.propertyName === 'transform') {
          side.setAttribute('data-test-capsule-moved', '');
        }
      });
    }""")
    page.locator('#side [data-id=stories]').click()
    page.locator('#side [data-id=stories][aria-current=page]').wait_for()
    page.locator('#side[data-test-capsule-moved]').wait_for()
    sidebar.evaluate('side => Promise.all(side.getAnimations({subtree: true}).map(animation => animation.finished))')
    assert sidebar.evaluate("""side => {
      const button = side.querySelector('[aria-current=page]').getBoundingClientRect();
      const capsule = getComputedStyle(side, '::before');
      const position = new DOMMatrix(capsule.transform);
      return Math.abs(position.f + side.getBoundingClientRect().top + side.clientTop - side.scrollTop - button.top) < 1
        && Math.abs(parseFloat(capsule.width) - button.width) < 1;
    }""")

    # A prominent action responds to the pointer and retains its native click and keyboard behavior.
    page.locator('#side [data-id=characters]').click()
    button = page.locator('[data-act=edit-char].primary').first
    button.hover()
    page.locator('[data-act=edit-char][data-liquid-highlight]').wait_for()
    page.mouse.down()
    page.wait_for_timeout(200)
    assert float(button.evaluate('el => getComputedStyle(el).scale')) < 1
    page.mouse.up()
    page.locator('#editor[open]').wait_for()
    page.locator('#cancel-dialog').click()
    button.press('Space')
    page.locator('#editor[open]').wait_for()
    page.locator('#cancel-dialog').click()

    # The toolbar becomes denser at the scroll edge.
    page.set_viewport_size({'width': 1440, 'height': 460})
    page.evaluate('scrollTo(0, 140)')
    page.locator('.site-head[data-liquid-scrolled]').wait_for()
    page.evaluate('scrollTo(0, 0)')
    page.locator('.site-head[data-liquid-scrolled]').wait_for(state='detached')

    original = app.theme.read_config()
    try:
        # A high-contrast custom wallpaper runs through the same theme and navigation.
        wallpaper = page.evaluate("""() => {
          const canvas = document.createElement('canvas');
          canvas.width = canvas.height = 96;
          const context = canvas.getContext('2d');
          context.fillStyle = '#000'; context.fillRect(0, 0, 96, 96);
          context.fillStyle = '#fff'; context.fillRect(0, 0, 48, 96);
          return canvas.toDataURL('image/png');
        }""")
        app.theme.update({'theme': 'liquid-glass', 'background': wallpaper})
        page.set_viewport_size({'width': 390, 'height': 850})
        page.reload()
        assert 'data:image/png' in page.evaluate("getComputedStyle(document.body,'::before').backgroundImage")
        nav_toggle = page.locator('.nav-toggle')
        nav_toggle.click()
        sidebar.wait_for()
        assert not audit(page)
        if capture:
            page.screenshot(path=str(capture / 'custom-background-mobile.png'), animations='disabled')
        nav_toggle.click()
        sidebar.wait_for(state='detached')

        page.emulate_media(reduced_motion='reduce', contrast='more')
        assert header.evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
        assert nav_toggle.evaluate('el => getComputedStyle(el).transitionDuration') == '0s'
        page.emulate_media(contrast='no-preference', forced_colors='active')
        assert header.evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
        page.emulate_media(forced_colors='none')
        session = page.context.new_cdp_session(page)
        session.send('Emulation.setEmulatedMedia', {'features': [
            {'name': 'prefers-reduced-transparency', 'value': 'reduce'},
        ]})
        assert header.evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
        session.send('Emulation.setEmulatedMedia', {'features': []})
        session.detach()
    finally:
        app.theme.config_path.write_text(json.dumps(original))

    page.route('**/themes/liquid-glass/40-interaction.js*', lambda route: route.abort())
    page.set_viewport_size({'width': 1440, 'height': 800})
    page.reload()
    active = page.locator('#side [aria-current=page]')
    active.wait_for()
    assert active.evaluate("el => getComputedStyle(el).backgroundColor") != 'rgba(0, 0, 0, 0)'
    print('PASS: shared glass, navigation transition, pointer/keyboard, scroll edge, custom wallpaper and accessibility fallbacks', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--capture', type=Path)
    parser.add_argument('--material-only', action='store_true')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work, server.ArchiveServer(('127.0.0.1', 0), server.Handler) as app, sync_playwright() as pw:
        app.db_path = Path(work) / 'test.sqlite3'
        app.theme.config_path = Path(work) / 'config.json'
        app.ui_version = server.frontend_versions()
        app.update_stop = threading.Event()
        app.daemon_threads = True
        server.initialize(app.db_path)
        project, group, character, story = seed(app.db_path)
        threading.Thread(target=app.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{app.server_port}'
        browser = pw.chromium.launch(channel='msedge', headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 960})
        page.add_init_script("if(location.protocol==='http:')localStorage.setItem('archive-release-read:" + server.release_version() + "','1')")
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        settings = base + '/archive.html#/program-settings'
        try:
            if args.capture:
                args.capture.mkdir(parents=True, exist_ok=True)
            if args.material_only:
                app.theme.update({'theme': 'liquid-glass'})
                verify_liquid_material(page, app, base, f'/archive.html#{project}/characters', args.capture)
                assert not errors, errors
                return
            page.goto(settings)
            page.locator('#theme-form').wait_for()
            page.select_option('#theme-form select', 'liquid-glass')
            upload = {'name': 'custom.png', 'mimeType': 'image/png', 'buffer': base64.b64decode(PNG.split(',')[1])}
            page.locator('[name=background]').set_input_files(upload)
            page.locator('.theme-background-preview').wait_for(state='visible')
            with page.expect_navigation():
                page.locator('#theme-form button[type=submit]').click()
            page.locator('#theme-form').wait_for()
            assert page.locator('#theme-form select').input_value() == 'liquid-glass'
            assert page.locator('#theme-form option:checked').inner_text() == '玻璃态'
            assert page.request.get(base + '/api/theme').json()['has_background']
            css = page.request.get(base + '/api/theme/background.css')
            assert css.ok and PNG in css.text() and css.headers['cache-control'] == 'no-store'
            assert page.request.head(base + '/api/theme/background.css').ok
            assert page.locator('link[data-theme-background]').count() == 1
            assert 'data:image/png' in page.evaluate("getComputedStyle(document.body,'::before').backgroundImage")
            # Reset must remove the image and reload all theme resources.
            page.locator('[name=clear_background]').check()
            with page.expect_navigation():
                page.locator('#theme-form button[type=submit]').click()
            page.locator('#theme-form').wait_for()
            assert not page.request.get(base + '/api/theme').json()['has_background']
            assert not page.locator('link[data-theme-background]').count()
            # Invalid/oversized uploads give readable feedback without saving.
            page.locator('[name=background]').set_input_files({'name': 'large.png', 'mimeType': 'image/png', 'buffer': b'x' * (4 * 1024 * 1024 + 1)})
            page.locator('#theme-error').wait_for(state='visible')
            assert '4 MiB' in page.locator('#theme-error').inner_text()
            assert not page.locator('[name=background]').input_value()
            # Lock cannot be bypassed with direct requests.
            config = app.theme.read_config()
            app.theme.config_path.write_text(json.dumps(dict(config, allow_theme_changes=False)))
            page.reload()
            page.locator('#theme-form').wait_for()
            assert page.locator('#theme-form select').is_disabled()
            assert page.request.patch(base + '/api/theme', data={'theme': 'default'}).status == 403
            app.theme.config_path.write_text(json.dumps(config))
            checks = 0
            routes = {
                'projects': '/projects.html', 'settings': '/archive.html#/program-settings',
                'characters': f'/archive.html#{project}/characters',
                'profile': f'/archive.html#{project}/characters/{character}',
                'story': f'/archive.html#{project}/stories/{story}',
                'timeline': f'/archive.html#{project}/timeline',
                'graph': f'/archive.html#{project}/relations',
                'groups': f'/groups.html?group={group}#graph', 'exchange': '/exchange.html',
            }
            if args.capture:
                args.capture.mkdir(parents=True, exist_ok=True)
            for scheme in ['light', 'dark']:
                page.emulate_media(color_scheme=scheme)
                for name, route in routes.items():
                    page.goto(base + route)
                    page.locator('main:visible').first.wait_for()
                    page.wait_for_timeout(180)
                    for width in [1440, 820, 390]:
                        page.set_viewport_size({'width': width, 'height': 960})
                        page.evaluate('document.fonts.ready')
                        page.wait_for_timeout(30)
                        issues = audit(page)
                        assert not issues, (scheme, name, width, issues)
                        if args.capture and name in ('characters', 'settings', 'projects'):
                            page.screenshot(path=str(args.capture / f'{scheme}-{name}-{width}.png'), animations='disabled')
                        checks += 1
            # Sidebar remains scrollable with no visual scrollbar.
            page.set_viewport_size({'width': 1440, 'height': 460})
            page.goto(base + routes['characters'])
            page.locator('#workspace-nav .nav-btn').first.wait_for()
            assert page.locator('#side').evaluate("el => getComputedStyle(el).scrollbarWidth") == 'none'
            assert page.locator('#side').evaluate("el => { el.scrollTop = 100; return el.scrollTop > 0; }")
            # Changes to OS appearance update material without a reload.
            page.emulate_media(color_scheme='light')
            light = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--liquid-material')")
            page.emulate_media(color_scheme='dark')
            assert light != page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--liquid-material')")
            page.emulate_media(reduced_motion='reduce')
            assert page.locator('.nav-btn').first.evaluate("el => getComputedStyle(el).transitionDuration") == '0s'
            verify_liquid_material(page, app, base, routes['characters'], args.capture)
            assert not errors, errors
            print(f'PASS: appearance upload/reset/lock/validation/scrolling; {checks} layout checks; light/dark and reduced motion; no browser errors', flush=True)
        finally:
            browser.close()
            app.update_stop.set()
            app.shutdown()


if __name__ == '__main__':
    main()
