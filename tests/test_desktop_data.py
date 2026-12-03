import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from contextlib import closing

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from archive_app import server
from archive_app.domain import core
from archive_app.runtime.desktop_data import DesktopPreferences, copy_archive, validate_directory


class DataDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / 'original'
        server.initialize(self.source / 'archive.sqlite3')
        with closing(server.connect(self.source / 'archive.sqlite3')) as db, db:
            self.project = core.handle(db, 'POST', ['projects'], {'name': '保留的角色档案'})

    def tearDown(self):
        self.temp.cleanup()

    def projects(self, directory):
        with closing(server.connect(directory / 'archive.sqlite3')) as db:
            return core.handle(db, 'GET', ['projects'], {})

    def test_copy_to_empty_directory_and_remember(self):
        target = self.root / 'new'
        (self.source / 'archive.sqlite3.ai.json').write_text('{"secret":"fixture"}', encoding='utf-8')
        (self.source / 'archive.sqlite3.backup.json').write_text(json.dumps({'directory':str(self.source/'backups')}))
        self.assertTrue(copy_archive(self.source, target))
        self.assertEqual(self.projects(target), self.projects(self.source))
        self.assertEqual((target / 'archive.sqlite3.ai.json').read_bytes(), (self.source / 'archive.sqlite3.ai.json').read_bytes())
        self.assertEqual(json.loads((target / 'archive.sqlite3.backup.json').read_text())['directory'], str(target / 'backups'))
        prefs = DesktopPreferences(self.root / 'settings')
        prefs.save(target)
        self.assertEqual(DesktopPreferences(prefs.home).selected(), target)
        self.assertEqual(prefs.selected(self.source), self.source)

    def test_existing_archive_is_loaded_not_overwritten(self):
        target = self.root / 'existing'
        server.initialize(target / 'archive.sqlite3')
        with closing(server.connect(target / 'archive.sqlite3')) as db, db:
            core.handle(db, 'POST', ['projects'], {'name': '另一份已有档案'})
        before = (target / 'archive.sqlite3').read_bytes()
        self.assertFalse(copy_archive(self.source, target))
        self.assertEqual((target / 'archive.sqlite3').read_bytes(), before)
        self.assertEqual(self.projects(target)[0]['name'], '另一份已有档案')
        self.assertEqual(self.projects(self.source)[0]['name'], '保留的角色档案')

    def test_corrupt_or_incomplete_archive_is_rejected_unchanged(self):
        target = self.root / 'broken'
        target.mkdir()
        database = target / 'archive.sqlite3'
        database.write_bytes(b'not a sqlite database')
        with self.assertRaises(ValueError):
            copy_archive(self.source, target)
        self.assertEqual(database.read_bytes(), b'not a sqlite database')
        database.unlink()
        (target / 'archive.sqlite3.ai.json').write_text('{}')
        with self.assertRaises(ValueError):
            validate_directory(target)
        self.assertFalse(database.exists())

    def test_failed_copy_rolls_back_only_new_files(self):
        target = self.root / 'failed-copy'
        target.mkdir()
        (target / 'unrelated.txt').write_text('keep me')
        (self.source / 'archive.sqlite3.ai.json').write_text('{}')
        with patch('archive_app.runtime.desktop_data.shutil.copyfileobj', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                copy_archive(self.source, target)
        self.assertFalse((target / 'archive.sqlite3').exists())
        self.assertEqual((target / 'unrelated.txt').read_text(), 'keep me')
        self.assertEqual(self.projects(self.source)[0]['id'], self.project['id'])

    def test_missing_saved_location_does_not_initialize_empty_archive(self):
        prefs = DesktopPreferences(self.root / 'settings')
        prefs.save(self.root / 'disconnected-drive')
        with self.assertRaises(ValueError):
            prefs.selected()
        self.assertFalse((self.root / 'disconnected-drive').exists())


if __name__ == '__main__':
    unittest.main()
