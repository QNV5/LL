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
    page.set_viewport_size({'width': 1440, 'height': 960})
    page.goto(base + characters)
    page.locator('#side[data-liquid-refraction]').wait_for()
    # A detailed background exposes actual refraction; a flat gradient cannot prove it.
    wallpaper = page.evaluate("""() => {
      const canvas = document.createElement('canvas'); canvas.width = 1440; canvas.height = 960;
      const context = canvas.getContext('2d');
      const gradient = context.createLinearGradient(0, 0, 1440, 960);
      gradient.addColorStop(0, '#699dff'); gradient.addColorStop(.45, '#dab8ff'); gradient.addColorStop(1, '#7fe1bc');
      context.fillStyle = gradient; context.fillRect(0, 0, 1440, 960);
      context.strokeStyle = '#ffffff'; context.lineWidth = 3;
      for (let x = 0; x < 1440; x += 32) { context.beginPath(); context.moveTo(x, 0); context.lineTo(x, 960); context.stroke(); }
      for (let y = 0; y < 960; y += 32) { context.beginPath(); context.moveTo(0, y); context.lineTo(1440, y); context.stroke(); }
      return canvas.toDataURL('image/png');
    }""")
    original = app.theme.read_config()
    app.theme.update({'theme': 'liquid-glass', 'background': wallpaper})
    page.reload()
    header = page.locator('.site-head[data-liquid-refraction]')
    header.wait_for()
    page.mouse.move(700, 940)
    page.wait_for_timeout(150)
    refracted = header.screenshot(animations='disabled')
    header.evaluate("""el => {
      const style = getComputedStyle(el);
      el.style.backdropFilter = `saturate(${parseFloat(style.getPropertyValue('--liquid-saturation'))}) blur(${parseFloat(style.getPropertyValue('--liquid-blur'))}px)`;
    }""")
    plain = header.screenshot(animations='disabled')
    header.evaluate("el => el.style.removeProperty('backdrop-filter')")
    changed = page.evaluate("""async ([first, second]) => {
      const pixels = async value => {
        const image = new Image(); image.src = 'data:image/png;base64,' + value; await image.decode();
        const canvas = document.createElement('canvas'); canvas.width = image.width; canvas.height = image.height;
        const context = canvas.getContext('2d'); context.drawImage(image, 0, 0);
        return {data: context.getImageData(0, 0, canvas.width, canvas.height).data, width: canvas.width, height: canvas.height};
      };
      const a = await pixels(first), b = await pixels(second); let count = 0;
      for (let y = 1; y < 14; y++) for (let x = 40; x < a.width - 40; x++) {
        const i = (y * a.width + x) * 4;
        if (Math.max(...[0,1,2].map(c => Math.abs(a.data[i+c] - b.data[i+c]))) > 4) count++;
      }
      return count;
    }""", [base64.b64encode(refracted).decode(), base64.b64encode(plain).decode()])
    if capture:
        (capture / 'refraction-on.png').write_bytes(refracted)
        (capture / 'refraction-off.png').write_bytes(plain)
        page.screenshot(path=str(capture / 'custom-background-refraction.png'), animations='disabled')
    assert changed > 100, ('SVG lens did not change rendered background pixels', changed)

    # Resizing and route changes keep a bounded number of filters, rather than growing GPU layers.
    for width in [3840, 820, 390, 1440]:
        page.set_viewport_size({'width': width, 'height': 960})
        page.wait_for_timeout(70)
        assert page.locator('.liquid-filter-definitions filter').count() == 2
        if width == 3840:
            sample = page.locator('.liquid-filter-definitions feImage').first.evaluate("""async el => {
              const image = new Image(); image.src = el.getAttribute('href'); await image.decode();
              return {width: image.width, height: image.height};
            }""")
            assert sample['height'] >= 60 and sample['width'] * sample['height'] <= 196608, sample
    button = page.locator('[data-act=edit-char].primary').first
    box = button.bounding_box()
    x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.wait_for_timeout(190)
    assert button.get_attribute('data-liquid-pressed') == 'true'
    assert float(button.evaluate('el => getComputedStyle(el).scale').split()[0]) > 1
    assert button.bounding_box()['width'] - box['width'] <= 3.2
    assert button.bounding_box()['height'] - box['height'] <= 3.2
    page.mouse.move(x + 12, y + 2)
    page.wait_for_timeout(40)
    assert abs(float(button.evaluate("el => el.style.getPropertyValue('--liquid-drag-x')").removesuffix('px'))) <= 4
    page.mouse.up()
    page.locator('#editor[open]').wait_for()
    assert not page.locator('[data-liquid-pressed]').count()
    assert not audit(page)
    page.locator('#cancel-dialog').click()
    # Losing focus while Space is still held must not leave the button enlarged.
    button.focus()
    page.keyboard.down(' ')
    page.keyboard.press('Tab')
    assert not page.locator('[data-liquid-pressed]').count()
    page.keyboard.up(' ')

    # No-dispersion mode uses one displacement pass and still works after resize.
    header.evaluate("el => el.style.setProperty('--liquid-dispersion', '0')")
    page.set_viewport_size({'width': 1439, 'height': 960})
    page.wait_for_function("() => document.querySelector('.liquid-filter-definitions filter')?.querySelectorAll('feDisplacementMap').length === 1")
    header.evaluate("el => el.style.removeProperty('--liquid-dispersion')")
    page.set_viewport_size({'width': 1440, 'height': 960})
    page.wait_for_function("() => document.querySelector('.liquid-filter-definitions filter')?.querySelectorAll('feDisplacementMap').length === 3")
    button.focus()
    page.keyboard.down(' ')
    assert button.get_attribute('data-liquid-pressed') == 'true'
    page.keyboard.up(' ')
    page.locator('#editor[open]').wait_for()
    page.locator('#cancel-dialog').click()

    # Reduced motion disables feedback, and changing it during a press clears the state.
    button.hover()
    page.mouse.down()
    page.emulate_media(reduced_motion='reduce')
    page.wait_for_function("() => !document.querySelector('[data-liquid-pressed]')")
    page.mouse.move(700, 940)
    page.mouse.up()
    button.hover()
    page.mouse.down()
    assert not page.locator('[data-liquid-pressed]').count()
    page.mouse.move(700, 940)
    page.mouse.up()
    page.emulate_media(reduced_motion='no-preference')
    session = page.context.new_cdp_session(page)
    session.send('Emulation.setEmulatedMedia', {'features': [{'name': 'prefers-reduced-transparency', 'value': 'reduce'}]})
    page.wait_for_function("() => !document.querySelector('[data-liquid-refraction]')")
    assert header.count() == 0
    assert page.locator('.site-head').evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
    session.send('Emulation.setEmulatedMedia', {'features': []})
    page.locator('.site-head[data-liquid-refraction]').wait_for()
    page.emulate_media(forced_colors='active')
    page.wait_for_function("() => !document.querySelector('[data-liquid-refraction]')")
    assert page.locator('.site-head').evaluate('el => getComputedStyle(el).backdropFilter') == 'none'
    page.emulate_media(forced_colors='none')

    # Native touch scrolling still works when a gesture starts on an interactive control.
    page.set_viewport_size({'width': 390, 'height': 700})
    page.goto(base + characters)
    button = page.locator('[data-act=edit-char].primary').first
    button.wait_for()
    box = button.bounding_box()
    x, y = box['x'] + box['width']/2, box['y'] + box['height']/2
    session.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [{'x': x, 'y': y}]})
    for offset in [20, 40, 80, 120]:
        session.send('Input.dispatchTouchEvent', {'type': 'touchMove', 'touchPoints': [{'x': x, 'y': y-offset}]})
        page.wait_for_timeout(35)
    session.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
    page.wait_for_timeout(100)
    assert page.evaluate('scrollY') > 0
    assert not page.locator('[data-liquid-pressed], #editor[open]').count()
    session.detach()
    app.theme.config_path.write_text(json.dumps(original))
    page.set_viewport_size({'width': 1440, 'height': 960})
    # The application keeps working when the optional lens script cannot load.
    page.route('**/themes/liquid-glass/35-refraction.js*', lambda route: route.abort())
    page.reload()
    page.locator('[data-act=edit-char].primary').first.wait_for()
    assert not page.locator('[data-liquid-refraction]').count()
    assert 'blur(2px)' in page.locator('.site-head').evaluate('el => getComputedStyle(el).backdropFilter')
    print(f'PASS: real refraction ({changed} changed edge pixels), press/keyboard, bounded filters, touch scrolling, reduced transparency/motion, forced colors and script fallback', flush=True)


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
