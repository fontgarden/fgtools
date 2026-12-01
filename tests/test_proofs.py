"""Regression checks for the shared proof bundle and its published links."""
from contextlib import redirect_stdout
from io import StringIO
from os import utime
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from fgtools import media, proofs, site
from tests.test_media_layout import font_file


class Proofs(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.layout = SimpleNamespace(root=self.root, fonts=self.root / 'fonts', sources=self.root / 'sources',
                                      masters=[], config={'familyName': 'Tiny & Co'})
        ttf = self.layout.fonts / 'ttf/Tiny-Regular.ttf'
        ttf.parent.mkdir(parents=True)
        copyfile(font_file('A ', 'Tiny & Co'), ttf)
        self.layout.sources.mkdir()

    def draw(self, selected=(), fail=None):
        self.editions = {}
        def render(layout, sheets, output, *, plot_folder):
            self.editions[output.name] = sheets
            if output.name == fail:
                return SimpleNamespace(returncode=1, stdout='', stderr='render failed')
            output.write_bytes(b'%PDF ' + output.name.encode())
            return SimpleNamespace(returncode=0)
        with mock.patch.object(media, 'designbot', return_value='designbot'), \
                mock.patch.object(media, 'run_plotter', side_effect=render), redirect_stdout(StringIO()):
            return proofs.build(self.layout, selected)

    def test_partial_static_family_generates_real_outline_and_matching_editions(self):
        index = self.draw()
        self.assertIn('Tiny &amp; Co', index.read_text())
        for name, _ in proofs.BOOKS:
            self.assertIn(f'href="{name}"', index.read_text())
            self.assertTrue((index.parent / name).is_file())
        for clean, grid in [('print-proof.pdf', 'print-proof-grid.pdf'), ('full-proof.pdf', 'full-proof-grid.pdf')]:
            for a, b in zip(self.editions[clean], self.editions[grid], strict=True):
                for p, q in zip(a.pages, b.pages, strict=True):
                    self.assertEqual(p['items'], q['items'][-len(p['items']):])
                    self.assertGreater(len(q['items']), len(p['items']))
        self.assertIn('path', [item[0] for item in self.editions['print-proof.pdf'][0].pages[0]['items']])
        self.assertIn('character-set', [s.name for s in self.editions['full-proof.pdf']])
        self.assertNotEqual(self.editions['print-proof.pdf'][0].colors['ground'],
                            self.editions['full-proof.pdf'][0].colors['ground'])

    def test_reserved_standard_folder_preserves_family_editions_and_x_links(self):
        brand = self.root / media.MEDIA / 'brand.toml'
        brand.parent.mkdir(parents=True)
        brand.write_text('[review]\nstandard_dir = "proof/standard"')
        previous = self.root / 'output/proof/print-proof.pdf'
        previous.parent.mkdir(parents=True)
        previous.write_bytes(b'family proof')
        movie = self.root / 'output/x/Title #1.mp4'
        movie.parent.mkdir()
        movie.write_bytes(b'animation')
        index = self.draw()
        self.assertEqual(index.parent, previous.parent / 'standard')
        self.assertEqual(previous.read_bytes(), b'family proof')
        self.assertIn('href="../../x/Title%20%231.mp4"', index.read_text())

    def test_long_diagnostic_header_fields_fit_even_in_a_partial_font(self):
        self.draw(['character-set'])
        sheet = self.editions['full-proof.pdf'][-1]
        sheet.page()
        fields = ('Old Standard Monospace Display Pro', 'Character set', '1,024 characters', 'Version 12.187')
        sheet.header(*fields)
        labels = [item for item in sheet.pages[-1]['items'] if item[0] == 'caption']
        self.assertEqual([item[-1] for item in labels], list(fields))
        for left, right in zip(labels, labels[1:]):
            self.assertLess(left[1] + len(left[-1]) * proofs.CAPTION_ADVANCE * left[3], right[1])
        last = labels[-1]
        self.assertAlmostEqual(sheet.x(sheet.cols), last[1] + len(last[-1]) * proofs.CAPTION_ADVANCE * last[3])

    def test_filtered_build_and_failure_keep_previous_complete_set(self):
        folder = self.draw(['character-set']).parent
        self.assertEqual([s.name for s in self.editions['full-proof.pdf']], ['overview', 'character-set'])
        previous = {p: p.read_bytes() for p in folder.glob('*.pdf')}
        with self.assertRaisesRegex(SystemExit, 'render failed'):
            self.draw(['spacing'], fail='full-proof.pdf')
        self.assertEqual(previous, {p: p.read_bytes() for p in folder.glob('*.pdf')})
        with self.assertRaisesRegex(SystemExit, 'No page'):
            self.draw(['unknown'])

    def test_legacy_site_rebuild_after_trying_a_suite_publishes_newer_proof(self):
        index = self.draw()
        legacy = index.parent / 'proof.pdf'
        legacy.write_bytes(b'%PDF recent legacy proof')
        newer = index.stat().st_mtime_ns + 1_000_000_000
        utime(legacy, ns=(newer, newer))
        parts = dict(site.build(self.layout))
        self.assertNotIn('proof/index.html', parts)
        self.assertEqual((self.root / 'output/site/proof.pdf').read_bytes(), legacy.read_bytes())

    def test_site_collects_late_rendered_animation_and_legacy_print_url(self):
        self.draw()
        movie = self.root / 'output/x/One #1.mp4'
        movie.parent.mkdir()
        movie.write_bytes(b'movie')
        specimen = self.root / 'output/specimen/print.pdf'
        specimen.parent.mkdir()
        specimen.write_bytes(b'specimen')
        parts = dict(site.build(self.layout))
        self.assertIn('proof/index.html', parts)
        self.assertIn('specimen.pdf', parts)
        output = self.root / 'output/site'
        proof = (output / 'proof/index.html').read_text()
        self.assertIn('<base href="../">', proof)
        self.assertIn('href="x/One%20%231.mp4"', proof)
        self.assertEqual((output / 'x' / movie.name).read_bytes(), movie.read_bytes())
        self.assertEqual((output / 'proof.pdf').read_bytes(), (output / 'proof/print-proof.pdf').read_bytes())
        self.assertFalse((output / 'proof/.proofs.lock').exists())
