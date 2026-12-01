"""Tests of fgtools/media.py: the formats of a project and the outputs."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from fgtools import media


def project_with(formats='', scripts=None):
    """A project with formats.toml and the scripts {name: folder}."""
    root = Path(tempfile.mkdtemp())
    folder = root / 'documentation/media'
    folder.mkdir(parents=True)
    (folder / 'brand.toml').write_text('[text]\nwords = ["A"]\n')
    if formats:
        (folder / 'formats.toml').write_text(formats)
    for name, kind_folder in (scripts or {}).items():
        (folder / kind_folder).mkdir(exist_ok=True)
        (folder / kind_folder / f'{name}.py').write_text('def draw(sheet, job):\n    sheet.page()\n')
    return SimpleNamespace(root=root)


class Media(unittest.TestCase):
    def test_a_project_without_files_has_the_default_formats(self):
        formats = media.load_brand(SimpleNamespace(root=Path(tempfile.mkdtemp())))['format']
        self.assertEqual((formats['weight-axis']['kind'], formats['weight-axis']['own']), ('video', False))
        self.assertEqual(formats['glyph']['kind'], 'carousel')
        for name, table in formats.items():
            self.assertTrue(table['script'].is_file(), name)
            for canvas in table['canvases']:
                self.assertIn(canvas, media.canvases(), name)

    def test_a_project_changes_a_default_format_and_adds_its_own(self):
        layout = project_with('[words]\ncanvases = ["square"]\ncaption = "Words"\n\n[loop]\ncanvases = ["vertical"]\n',
                              {'loop': 'videos', 'release': 'images'})
        formats = media.load_brand(layout)['format']
        self.assertEqual((formats['words']['canvases'], formats['words']['caption']), (['square'], 'Words'))
        self.assertEqual((formats['loop']['kind'], formats['loop']['own']), ('video', True))
        self.assertTrue(formats['release']['own'])
        self.assertFalse(formats['link-card']['own'])
        found = media.outputs({'format': formats}, ['words', 'loop'])
        self.assertEqual([(name, canvas) for name, _, canvas, _ in found], [('words', 'square'), ('loop', 'vertical')])

    def test_a_format_without_a_script_or_with_an_unknown_canvas_stops_the_command(self):
        with self.assertRaises(SystemExit):
            media.load_brand(project_with('[poster]\ncanvases = ["portrait"]\n'))
        layout = project_with('[poster]\ncanvases = ["poster-size"]\n', {'poster': 'images'})
        with self.assertRaises(SystemExit):
            media.outputs(media.load_brand(layout))

    def test_the_description_is_the_first_paragraph_of_the_design_file(self):
        root = Path(tempfile.mkdtemp())
        (root / 'CONTEXT.md').write_text('# A Font\n\nA Font is a `typeface`\nfor tests.\n\nSecond paragraph.\n')
        self.assertEqual(media.description(SimpleNamespace(root=root)), 'A Font is a typeface for tests.')

    def test_the_commit_of_a_folder_outside_git_is_none(self):
        self.assertIsNone(media.commit(tempfile.mkdtemp()))


class MediaEditions(unittest.TestCase):
    def test_copy_as_creates_separate_layout_and_preserves_local_settings(self):
        from unittest.mock import patch
        layout = project_with('["002"]\ncanvases = ["portrait"]\ncaption = "A broadside"\n')
        with patch.object(media.project, 'load', return_value=layout):
            media.main(['--copy', '002', '--as', 'test-001'])
            with self.assertRaises(SystemExit):
                media.main(['--copy', '002', '--as', 'test-001'])
        formats = media.load_brand(layout)['format']
        self.assertEqual(formats['002']['origin'], 'shared')
        self.assertEqual(formats['test-001']['origin'], 'family')
        self.assertEqual(formats['test-001']['canvases'], ['portrait'])
        self.assertEqual(formats['test-001']['caption'], 'A broadside')
        self.assertEqual(formats['test-001']['script'].read_bytes(), formats['002']['script'].read_bytes())

    def test_index_reconciles_desired_editions_and_existing_renders(self):
        import json
        from fgtools import media_provenance, review_media
        layout = project_with('[local]\ncanvases = ["portrait", "vertical"]\n', {'local': 'images'})
        layout.config = {'familyName': 'Test'}
        font = layout.root / 'fonts/ttf/Test.ttf'
        font.parent.mkdir(parents=True)
        font.write_bytes(b'font-one')
        output = layout.root / 'output'
        folder = output / 'media/images/local'
        folder.mkdir(parents=True)
        brand = media.load_brand(layout)
        table = brand['format']['local']
        inputs = media_provenance.Inputs(layout, brand)
        for canvas in ['portrait', 'landscape']:
            stem = f'test_local_{canvas}'
            (folder / (stem + '.png')).write_bytes(b'png')
            record = dict(family='Test', format='local', canvas=canvas, kind='image', files=[stem + '.png'])
            record.update(inputs.record(table, media.canvases()[canvas]))
            (folder / (stem + '.json')).write_text(json.dumps(record))
        def read():
            return review_media.media_sections(layout, output)[0]
        initial = read()
        self.assertIn('Current', initial)
        self.assertIn('Retired', initial)
        self.assertIn('Vertical <small>Missing', initial)
        self.assertIn('Test Images', initial)
        # Edits to a separate format should not age this one.
        with (layout.root / media.MEDIA / 'formats.toml').open('a') as conf:
            conf.write('\n[words]\ncaption = "new"\n')
        self.assertIn('Current', read())
        table['script'].write_text('# updated recipe')
        self.assertIn('Older preview', read())
        self.assertNotIn('>Current<', read())
        table['script'].write_text('def draw(sheet, job):\n    sheet.page()\n')
        font.write_bytes(b'font-two')
        self.assertIn('Older preview', read())
        self.assertIn('local/test_local_portrait.png', read())

    def test_failed_video_keeps_previous_bytes_and_record(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        layout = project_with()
        folder = layout.root / 'output/media/videos/002'
        folder.mkdir(parents=True)
        video = folder / 'test_002_portrait.mp4'
        record = folder / 'test_002_portrait.json'
        video.write_bytes(b'old video')
        record.write_bytes(b'old record')
        def failed_plot(layout, sheets, output, **kwargs):
            output.write_bytes(b'partial video')
            return SimpleNamespace(returncode=1, stdout='', stderr='')
        with patch.object(media, 'run_plotter', side_effect=failed_plot), self.assertRaises(SystemExit):
            media.render(layout, '002', dict(folder='videos', kind='video'), 'portrait', {}, None, 'Test', {})
        self.assertEqual(video.read_bytes(), b'old video')
        self.assertEqual(record.read_bytes(), b'old record')


if __name__ == '__main__':
    unittest.main()
