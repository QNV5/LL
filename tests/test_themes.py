"""Theme permissions, background validation and resource loading contracts."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from archive_app.common import Error
from archive_app.runtime.themes import Theme


PNG = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aN1cAAAAASUVORK5CYII='


class ThemeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.theme = Theme(self.root)
        for name, allowed in [('glass', True), ('locked', False)]:
            folder = self.root / 'web' / 'themes' / name
            folder.mkdir(parents=True)
            (folder / 'theme.json').write_text(json.dumps({'label': name, 'allow_custom_background': allowed}))
            (folder / '10-colors.css').write_text(':root {}')

    def configure(self, **config):
        self.theme.config_path.write_text(json.dumps(config), encoding='utf-8')

    def test_default_does_not_load_resources_without_background(self):
        for config in ({}, {'theme': None}, {'theme': ''}, {'theme': '  '}, {'theme': 'default'}):
            self.configure(**config)
            self.assertEqual(self.theme.references(), '')

    def test_upload_persists_preserves_config_and_css_loads_last(self):
        self.configure(theme='glass', other={'keep': 1})
        result = self.theme.update({'theme': 'glass', 'background': PNG})
        self.assertTrue(result['has_background'])
        self.assertNotIn('theme_background', result)
        self.assertEqual(self.theme.read_config()['other'], {'keep': 1})
        self.assertIn(PNG.encode(), Theme(self.root).background_css())
        refs = self.theme.references()
        self.assertLess(refs.index('10-colors.css'), refs.index('/api/theme/background.css'))

    def test_switch_hides_background_until_supported_theme_and_reset(self):
        self.theme.update({'theme': 'glass', 'background': PNG})
        self.theme.update({'theme': 'locked'})
        self.assertEqual(self.theme.background_css(), b'')
        self.assertNotIn('data-theme-background', self.theme.references())
        self.theme.update({'theme': 'default'})
        self.assertIn(PNG.encode(), self.theme.background_css())
        self.theme.update({'background': None})
        self.assertFalse(self.theme.settings()['has_background'])
        self.assertEqual(self.theme.references(), '')

    def test_permissions_enforced_without_config_mutation(self):
        for body in ({'theme': 'glass'}, {'background': PNG}, {'background': None}):
            self.configure(theme='glass', allow_theme_changes=False, theme_background=PNG)
            before = self.theme.config_path.read_bytes()
            with self.assertRaises(Error) as error:
                self.theme.update(body)
            self.assertEqual(error.exception.status, 403)
            self.assertEqual(self.theme.config_path.read_bytes(), before)
        self.configure(theme='locked')
        with self.assertRaises(Error) as error:
            self.theme.update({'theme': 'locked', 'background': PNG})
        self.assertEqual(error.exception.status, 403)

    def test_invalid_images_and_unknown_themes_do_not_mutate_config(self):
        self.configure(theme='glass')
        before = self.theme.config_path.read_bytes()
        for value in ['https://example.test/a.png', 'data:image/svg+xml;base64,PHN2Zz4=',
                      'data:image/png;base64,YWJj', 'data:image/png;base64,====', 42,
                      'data:image/jpeg;base64,' + PNG.split(',')[1], 'x' * (6 * 1024 * 1024)]:
            with self.subTest(value=str(value)[:60]), self.assertRaises(Error):
                self.theme.update({'theme': 'glass', 'background': value})
            self.assertEqual(self.theme.config_path.read_bytes(), before)
        with self.assertRaises(Error):
            self.theme.update({'theme': '../outside'})

    def test_legacy_and_invalid_metadata_keep_theme_usable(self):
        manifest = self.root / 'web/themes/glass/theme.json'
        for value in ['[]', '{', '{"allow_custom_background": "true"}']:
            manifest.write_text(value)
            self.assertFalse(self.theme.metadata('glass')['allow_custom_background'])
            self.assertEqual(self.theme.update({'theme': 'glass'})['theme'], 'glass')
        manifest.unlink()
        self.assertFalse(self.theme.metadata('glass')['allow_custom_background'])

    def test_atomic_write_failure_keeps_previous_config_and_cleans_tempfile(self):
        self.configure(theme='glass')
        before = self.theme.config_path.read_bytes()
        with patch('archive_app.runtime.themes.os.replace', side_effect=OSError('disk')):
            with self.assertRaises(Error) as error:
                self.theme.update({'theme': 'default', 'background': PNG})
        self.assertEqual(error.exception.status, 500)
        self.assertEqual(self.theme.config_path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ['config.json', 'web'])

    def test_invalid_config_is_reported_without_overwriting(self):
        self.theme.config_path.write_text('{invalid')
        with self.assertRaises(Error) as error:
            self.theme.update({'theme': 'glass'})
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.theme.config_path.read_text(), '{invalid')

    def test_background_size_boundary(self):
        image = b'\x89PNG\r\n\x1a\n' + b'x' * (Theme.MAX_BACKGROUND - 8)
        value = 'data:image/png;base64,' + base64.b64encode(image).decode()
        self.assertEqual(Theme.validate_background(value), value)
        oversized = 'data:image/png;base64,' + base64.b64encode(image + b'x').decode()
        with self.assertRaises(Error):
            Theme.validate_background(oversized)


if __name__ == '__main__':
    unittest.main()
