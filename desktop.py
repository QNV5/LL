"""Windows tray application with its own bundled Chromium frontend."""
import argparse
import hashlib
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import threading
import subprocess

from PySide6.QtCore import QCoreApplication, QEvent, QLockFile, QObject, QStandardPaths, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog,
    QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton,
    QSystemTrayIcon, QVBoxLayout)
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView

from archive_app.paths import WEB
from archive_app.runtime.desktop_backend import DesktopBackend
from archive_app.runtime.desktop_data import DesktopPreferences, copy_archive, validate_directory


class DataDirectoryDialog(QDialog):
    def __init__(self, directory, parent=None):
        super().__init__(parent)
        self.setWindowTitle('数据保存目录')
        self.resize(640, 260)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('当前目录：' + str(directory)))
        row = QHBoxLayout()
        self.path = QLineEdit(str(directory))
        self.path.setAccessibleName('数据保存目录')
        self.path.returnPressed.connect(self.accept)
        row.addWidget(self.path)
        browse = QPushButton('浏览…')
        browse.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.path.textChanged.connect(self.describe)
        self.describe()
        hint = QLabel('切换时会重新打开程序。请先保存界面中尚未保存的编辑内容。原目录中的资料会保留。')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('切换并重新打开')
        buttons.button(QDialogButtonBox.StandardButton.Save).setDefault(True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def browse(self):
        directory = QFileDialog.getExistingDirectory(self, '选择数据保存目录', self.path.text())
        if directory:
            self.path.setText(directory)

    def describe(self):
        if (Path(self.path.text().strip()) / 'archive.sqlite3').is_file():
            self.summary.setText('此目录已有档案：切换后加载其中的资料，不覆盖已有数据库。')
        else:
            self.summary.setText('此目录没有档案：将当前数据库与接口配置复制到这里，再切换使用。')

    def accept(self):
        if not self.path.text().strip() or not Path(self.path.text().strip()).is_absolute():
            QMessageBox.warning(self, '目录无效', '请选择或输入完整的绝对目录路径。')
            return
        super().accept()


class ArchivePage(QWebEnginePage):
    def __init__(self, profile, origin, parent):
        super().__init__(profile, parent)
        self.setBackgroundColor(QColor('#111a22'))
        self.origin = QUrl(origin)
        self.newWindowRequested.connect(lambda request: request.openIn(self))

    def acceptNavigationRequest(self, url, kind, main_frame):
        # All frontend pages stay in the app. Never launch the system browser.
        return (url.scheme(), url.host(), url.port()) == (
            self.origin.scheme(), self.origin.host(), self.origin.port()
        ) or url.toString() == 'about:blank'


class ArchiveWindow(QMainWindow):
    def __init__(self, profile, origin, icon, on_hide):
        super().__init__()
        self.on_hide = on_hide
        self.setWindowTitle('角色档案库')
        self.setWindowIcon(icon)
        self.resize(1280, 860)
        self.view = QWebEngineView(self)
        self.view.setPage(ArchivePage(profile, origin, self.view))
        self.setCentralWidget(self.view)
        self.view.setUrl(QUrl(origin))

    def closeEvent(self, event):
        event.ignore()
        self.hide()
        self.on_hide()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self.hide)


class DesktopController(QObject):
    stopped = Signal()

    def __init__(self, app, directory, backend, origin, instance_server, preferences=None):
        super().__init__(app)
        self.app = app
        self.directory = directory
        self.backend = backend
        self.origin = origin
        self.window = None
        self.quitting = False
        self.hide_notice = False
        self.preferences = preferences
        self.pending_directory = None
        self.pending_lock = None
        self.instance_server = instance_server
        self.instance_server.newConnection.connect(self.activate_existing)
        self.icon = QIcon(str(WEB / 'favicon.ico'))
        app.setWindowIcon(self.icon)
        self.profile = QWebEngineProfile('role-archive', self)
        self.profile.setPersistentStoragePath(str(directory / 'web-profile'))
        self.profile.setCachePath(str(directory / 'web-cache'))
        self.profile.downloadRequested.connect(self.download)
        self.tray = QSystemTrayIcon(self.icon, self)
        self.tray.setToolTip('角色档案库 · 后台运行中')
        self.menu = QMenu()
        self.open_action = QAction('打开角色档案库', self)
        self.open_action.triggered.connect(self.show_window)
        self.menu.addAction(self.open_action)
        self.menu.setDefaultAction(self.open_action)
        folder = self.menu.addAction('打开数据文件夹')
        folder.triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))))
        self.directory_action = self.menu.addAction('更改数据保存目录…')
        self.directory_action.setShortcut('Ctrl+Shift+D')
        self.directory_action.triggered.connect(self.change_directory)
        self.menu.addSeparator()
        self.exit_action = self.menu.addAction('退出程序')
        self.exit_action.setShortcut('Ctrl+Q')
        self.exit_action.triggered.connect(self.quit)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.tray_activated)
        self.tray.show()
        self.stopped.connect(app.quit)

    def activate_existing(self):
        while self.instance_server.hasPendingConnections():
            connection = self.instance_server.nextPendingConnection()
            connection.close()
            connection.deleteLater()
        if not self.quitting:
            self.show_window()

    def tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self):
        if self.quitting:
            return
        if self.window is None:
            self.window = ArchiveWindow(self.profile, self.origin, self.icon, self.hidden_notice)
            self.window.addAction(self.exit_action)
            self.window.addAction(self.directory_action)
            self.window.statusBar().showMessage('数据目录：' + str(self.directory))
            self.profile.setDownloadPath(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation))
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def change_directory(self):
        if self.quitting:
            return
        dialog = DataDirectoryDialog(self.directory, self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        target = Path(dialog.path.text().strip()).resolve()
        if target == self.directory.resolve():
            return
        try:
            self.prepare_switch(target)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self.window, '无法切换数据目录', str(exc))
            return
        self.quit()

    def prepare_switch(self, target):
        target = Path(target).resolve()
        target.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(target / 'desktop.lock'))
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise ValueError('所选目录正在被另一个桌面实例使用，请先退出该实例。')
        try:
            validate_directory(target)
        except Exception:
            lock.unlock()
            raise
        self.pending_directory = target
        self.pending_lock = lock

    def finish_switch(self):
        target = self.pending_directory
        try:
            copy_archive(self.directory, target)
            self.preferences.save(target)
            return target
        finally:
            self.pending_lock.unlock()
            self.pending_lock = None

    def hidden_notice(self):
        if not self.hide_notice:
            self.hide_notice = True
            self.tray.showMessage('角色档案库仍在运行', '点击托盘图标可恢复窗口；右键菜单可退出程序。')

    def download(self, request):
        target, _ = QFileDialog.getSaveFileName(self.window, '保存文件',
            str(Path(request.downloadDirectory()) / request.suggestedFileName()))
        if target:
            request.setDownloadDirectory(str(Path(target).parent))
            request.setDownloadFileName(Path(target).name)
            request.accept()
        else:
            request.cancel()

    def quit(self):
        if self.quitting:
            return
        self.quitting = True
        self.open_action.setEnabled(False)
        self.exit_action.setEnabled(False)
        self.directory_action.setEnabled(False)
        self.tray.setToolTip('角色档案库 · 正在结束后台任务…')
        if self.window:
            self.window.hide()
            # Release WebSocket requests so HTTP server_close can finish.
            self.window.view.stop()
        def finish():
            try:
                self.backend.stop()
            except Exception:
                logging.exception('Desktop shutdown failed')
            finally:
                self.stopped.emit()
        threading.Thread(target=finish, name='desktop-shutdown', daemon=True).start()

    def dispose(self):
        self.tray.hide()
        if self.window:
            self.window.deleteLater()
            self.window = None
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.profile.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.instance_server.close()


def launch_desktop(directory):
    command = [sys.executable]
    if not getattr(sys, 'frozen', False):
        command.append(str(Path(__file__).resolve()))
    command.extend(['--data-dir', str(directory), '--show'])
    # A one-file child must extract its own runtime before the parent cleans up.
    env = {**os.environ, 'PYINSTALLER_RESET_ENVIRONMENT': '1'}
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    subprocess.Popen(command, env=env, creationflags=flags)


def main():
    parser = argparse.ArgumentParser(description='角色档案库桌面版')
    parser.add_argument('--data-dir', type=Path, help='独立的数据目录（默认当前用户的 LocalAppData/RoleArchive）')
    parser.add_argument('--show', action='store_true', help='启动后直接显示应用窗口')
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setApplicationName('RoleArchive')
    app.setApplicationDisplayName('角色档案库')
    app.setQuitOnLastWindowClosed(False)
    preferences = DesktopPreferences(os.environ.get('ROLE_ARCHIVE_SETTINGS_DIR') or
        QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    try:
        directory = preferences.selected(args.data_dir)
        validate_directory(directory)
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, '数据目录不可用', str(exc))
        return 1
    handler = RotatingFileHandler(directory / 'desktop.log', maxBytes=2_000_000, backupCount=3, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, '无法启动', '当前桌面没有可用的系统托盘，请在正常 Windows 桌面会话中运行。')
        return 1
    identity = 'RoleArchive-' + hashlib.sha256(os.path.normcase(str(directory)).encode()).hexdigest()[:24]
    lock = QLockFile(str(directory / 'desktop.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        client = QLocalSocket()
        # The first instance may still be initializing its IPC endpoint.
        for _ in range(20):
            client.connectToServer(identity)
            if client.waitForConnected(250):
                client.disconnectFromServer()
                return 0
            client.abort()
            threading.Event().wait(0.1)
        QMessageBox.information(None, '角色档案库', '程序已在运行或正在退出，请稍后点击系统托盘图标。')
        return 0
    instance_server = QLocalServer(app)
    QLocalServer.removeServer(identity)
    if not instance_server.listen(identity):
        raise RuntimeError(instance_server.errorString())
    backend = DesktopBackend(directory)
    restart_directory = None
    try:
        origin = backend.start()
        logging.info('Desktop started: %s; data: %s', origin, directory)
        controller = DesktopController(app, directory, backend, origin, instance_server, preferences)
        if args.show:
            QTimer.singleShot(0, controller.show_window)
        result = app.exec()
        controller.dispose()
        if controller.pending_directory:
            try:
                restart_directory = controller.finish_switch()
            except Exception as exc:
                logging.exception('Data directory switch failed')
                QMessageBox.critical(None, '切换失败', f'原档案仍然保留，将重新打开原目录。\n{exc}')
                restart_directory = directory
        return result
    except Exception:
        logging.exception('Desktop startup failed')
        QMessageBox.critical(None, '启动失败', f'请查看日志：{directory / "desktop.log"}')
        return 1
    finally:
        backend.stop()
        lock.unlock()
        if restart_directory:
            launch_desktop(restart_directory)


if __name__ == '__main__':
    sys.exit(main())
