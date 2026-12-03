"""End-to-end smoke checks against a temporary archive and real Qt WebEngine."""
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QUrl, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QLocalServer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenuBar, QDialog

from archive_app.runtime.desktop_backend import DesktopBackend
from desktop import DesktopController, DataDirectoryDialog
from archive_app.runtime.desktop_data import DesktopPreferences


def wait_for(predicate, timeout=20):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if predicate():
            return
        QTest.qWait(50)
    raise AssertionError('Timed out waiting for desktop state')


def changed_surface(before, after):
    before_image = before.convertToFormat(QImage.Format.Format_RGBA8888)
    after_image = after.convertToFormat(QImage.Format.Format_RGBA8888)
    left = before_image.bits().tobytes()
    right = after_image.bits().tobytes()
    return sum(max(abs(left[i+c]-right[i+c]) for c in range(3)) > 32
               for i in range(0, len(left), 4)) / (len(left) // 4)


def run():
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with tempfile.TemporaryDirectory(prefix='role-archive-test-') as work:
        directory = Path(work)
        dialog = DataDirectoryDialog(directory)
        dialog.show()
        dialog.path.setFocus()
        QTest.keyClick(dialog.path, Qt.Key.Key_Return)
        assert dialog.result() == QDialog.DialogCode.Accepted, 'Enter must accept the path, not open Browse'
        dialog.deleteLater()
        backend = DesktopBackend(directory)
        origin = backend.start()
        request = Request(origin + '/api/projects', data=json.dumps({'name': '桌面持久化测试'}).encode(),
                          headers={'Content-Type': 'application/json', 'Origin': origin})
        with urlopen(request, timeout=5) as response:
            project = json.load(response)
        for path in ('/', '/projects.html', '/assets/app-icon-catgirl.png', '/favicon.ico', '/api/status'):
            with urlopen(origin + path, timeout=5) as response:
                assert response.status == 200
        backend.stop()
        origin = backend.start()
        with urlopen(origin + '/api/projects', timeout=5) as response:
            assert json.load(response)[0]['id'] == project['id']
        ipc = QLocalServer()
        assert ipc.listen('RoleArchive-test-' + directory.name)
        controller = DesktopController(app, directory, backend, origin, ipc)
        assert controller.window is None and controller.tray.isVisible(), 'Must start hidden in tray'
        controller.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        assert controller.window.isVisible()
        assert not controller.window.findChildren(QMenuBar), 'Desktop window must not have a menu bar'
        assert controller.directory_action in controller.menu.actions(), 'Data settings must remain in the tray'
        page = controller.window.view.page()
        text = []
        def read_page():
            page.runJavaScript('document.body.innerText', lambda value: text.append(value or ''))
            return any('桌面持久化测试' in value for value in text)
        wait_for(read_page)
        page.runJavaScript("document.querySelector('.release-notice button')?.click()")
        QTest.qWait(100)
        QTest.mouseClick(controller.window.view.focusProxy(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.NoModifier, QPoint(900, 750))
        QTest.qWait(60)
        rendering = []
        page.runJavaScript("JSON.stringify({desktop:document.documentElement.dataset.desktop, waves:document.querySelectorAll('.cathedral-click-wave').length, blur:getComputedStyle(document.querySelector('.site-head')).backdropFilter})", rendering.append)
        wait_for(lambda: bool(rendering))
        settings = json.loads(rendering[0])
        assert settings == {'desktop':'true', 'waves':0, 'blur':'none'}, settings
        QTest.qWait(200)
        header = controller.window.view.grab().toImage().copy(0, 0, 1000, 90)
        white = header.copy()
        white.fill(Qt.GlobalColor.white)
        assert changed_surface(header, white) > .8, 'Frame comparison must detect a whole-surface flash'
        for _ in range(3):
            QTest.mouseClick(controller.window.view.focusProxy(), Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier, QPoint(900, 750))
            QTest.qWait(40)
            frame = controller.window.view.grab().toImage().copy(0, 0, 1000, 90)
            fraction = changed_surface(header, frame)
            # Subpixel text/focus rendering may differ by a few pixels. A broad
            # surface flash must still fail, rather than demanding bit equality.
            if fraction >= .1:
                capture = Path(__file__).resolve().parents[1] / 'build' / 'desktop'
                capture.mkdir(parents=True, exist_ok=True)
                header.save(str(capture / 'header-before.png'))
                frame.save(str(capture / 'header-after.png'))
            assert fraction < .1, f'Static header flashed ({fraction:.1%}); see build/desktop/header-*.png'
        assert not page.acceptNavigationRequest(QUrl('https://example.com/'), None, True)
        controller.window.showMinimized()
        wait_for(lambda: not controller.window.isVisible())
        controller.open_action.trigger()
        assert controller.window.isVisible()
        controller.window.close()
        assert not controller.window.isVisible()
        with urlopen(origin + '/api/status', timeout=5) as response:
            assert response.status == 200, 'Closing window must keep backend alive'
        controller.open_action.trigger()
        target = directory / 'export.zip'
        with patch('desktop.QFileDialog.getSaveFileName', return_value=(str(target), '')):
            page.download(QUrl(origin + '/api/projects/' + project['id'] + '/export'))
            wait_for(lambda: target.is_file() and target.stat().st_size > 0)
        stopped = []
        controller.preferences = DesktopPreferences(directory / 'preferences')
        destination = directory / 'changed-location'
        controller.prepare_switch(destination)
        controller.stopped.connect(lambda: stopped.append(True))
        controller.exit_action.trigger()
        wait_for(lambda: bool(stopped))
        assert backend.app is None
        controller.dispose()
        assert controller.finish_switch() == destination
        assert controller.preferences.selected() == destination
        reloaded = DesktopBackend(destination)
        new_origin = reloaded.start()
        with urlopen(new_origin + '/api/projects', timeout=5) as response:
            assert json.load(response)[0]['id'] == project['id']
        reloaded.stop()
        # Explicitly delete pages before profile and drain deferred QObject cleanup.
        from PySide6.QtCore import QCoreApplication, QEvent
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        print('PASS: hidden startup, real Chromium frontend, stable click rendering, persistence, tray activation, minimize, close-to-tray, export download, data directory copy/reload, clean shutdown')


if __name__ == '__main__':
    run()
