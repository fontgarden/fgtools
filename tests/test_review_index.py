"""One index serves a partial render, a complete family and a packaged site."""
import re
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from fgtools import media, project, review_index, site


class ReviewIndex(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / 'output'
        self.layout = SimpleNamespace(root=self.root, config={'familyName': 'Test Family'})

    def write(self, name, content=b'file'):
        file = self.output / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(content)
        return file

    def configure(self, text):
        path = self.root / media.MEDIA / 'brand.toml'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def record(self, folder, name, canvas, filenames):
        stem = f'media/{folder}/{name}/test-family_{name}_{canvas}'
        data = dict(family='Test Family', format=name, kind=media.FOLDERS[folder], canvas=canvas,
                    files=filenames, alt='A < B')
        return self.write(stem + '.json', json.dumps(data).encode())

    def test_incremental_index_never_renders_and_preserves_cached_assets(self):
        with mock.patch.object(media, 'designbot', side_effect=AssertionError('rendered')):
            page = review_index.build(self.layout)
            self.assertEqual(re.findall(r'<h2>(.*?)</h2>', page.read_text()), ['Standard Proofs', 'Family Proofs', 'Browser Proofs', 'Specimen', 'Images', 'Carousels', 'Marketing Animations'])
            font = self.root / 'fonts/variable/Test Family[wght].ttf'
            font.parent.mkdir(parents=True)
            font.write_bytes(b'variable')
            pdf = self.write('proof/print-proof.pdf')
            page = review_index.build(self.layout)
            self.assertIn('Test Family Proofs &amp; Media', page.read_text())
            self.assertIn('review-fonts/Test%20Family%5Bwght%5D.ttf', page.read_text())
            self.assertNotIn('full-proof.pdf', page.read_text())
            copy = self.output / 'review-fonts' / font.name
            stamp = [p.stat().st_mtime_ns for p in (copy, pdf)]
            movie = self.write('x/Text #1.mp4')
            html = review_index.build(self.layout).read_text()
            self.assertIn('id="x-animations"', html)
            self.assertIn('href="x/Text%20%231.mp4"', html)
            self.assertEqual([p.stat().st_mtime_ns for p in (copy, pdf)], stamp)
            movie.unlink()
            self.assertNotIn('x-animations', review_index.build(self.layout).read_text())

    def test_only_complete_recorded_variants_appear_even_without_a_gallery(self):
        self.write('media/images/poster/portrait.png')
        self.record('images', 'poster', 'portrait', ['portrait.png'])
        self.record('images', 'poster', 'landscape', ['missing.png'])
        self.write('media/carousels/reading/1.png')
        self.write('media/carousels/reading/book.pdf')
        self.record('carousels', 'reading', 'square', ['1.png', 'book.pdf'])
        self.write('media/videos/weight/wide.mp4')
        self.record('videos', 'weight', 'landscape', ['wide.mp4'])
        self.write('media/images/poster/unused_safe-areas.png')
        self.write('media/videos/weight/invalid.json', b'not JSON')
        html = review_index.build(self.layout).read_text()
        self.assertIn('A &lt; B', html)
        self.assertIn('Square slides (1)', html)
        self.assertIn('<video ', html)
        self.assertNotIn('missing.png', html)
        self.assertNotIn('safe-areas', html)
        self.assertNotIn('media/index.html', html)
        site.build(self.layout)
        package = self.output / 'site'
        self.assertEqual(html, (package / 'index.html').read_text())
        self.assertTrue((package / 'media/carousels/reading/book.pdf').is_file())
        self.assertFalse((package / 'media/images/poster/unused_safe-areas.png').exists())

    def test_registered_family_and_standard_destinations_and_relative_browser_assets(self):
        self.configure('''
[review]
standard_dir = "proof/standard"
[[review.sections]]
title = "Family & browser"
assets = ["proof/browser"]
[review.sections.links]
"proof/print-proof.pdf" = "Family print"
"proof/browser/index.html" = "Width & weight"
"specimen/custom.pdf" = "Print specimen"
"proof/missing.pdf" = "Unbuilt"
''')
        self.write('proof/print-proof.pdf', b'family')
        self.write('proof/proof.pdf', b'family legacy')
        self.assertIn('Standard Proofs', review_index.build(self.layout).read_text())
        site.build(self.layout)
        self.assertFalse((self.output / 'site/proof.pdf').exists())
        self.write('proof/standard/print-proof.pdf', b'standard')
        self.write('proof/browser/index.html', b'<img src="portrait.png">')
        self.write('proof/browser/portrait.png')
        self.write('specimen/custom.pdf')
        html = review_index.build(self.layout).read_text()
        site.build(self.layout)
        target = self.output / 'site'
        self.assertEqual((target / 'index.html').read_text(), html)
        self.assertIn('<base href="../">', (target / 'proof/index.html').read_text())
        self.assertIn('<base href="../../">', (target / 'proof/standard/index.html').read_text())
        self.assertEqual((target / 'proof.pdf').read_bytes(), b'standard')
        self.assertEqual((target / 'proof/print-proof.pdf').read_bytes(), b'family')
        self.assertTrue((target / 'proof/browser/portrait.png').exists())
        self.assertIn('Family Proofs', html)
        self.assertIn('Width &amp; weight', html)
        self.assertEqual(html.count('href="specimen/custom.pdf"'), 1)
        self.assertNotIn('Unbuilt', html)
        self.assertIn('href="proof/standard/print-proof.pdf"', html)

    def test_registered_family_film_preserves_legacy_urls_and_tracks_inputs(self):
        from fgtools.external_media import record_edition
        self.configure('''[review.animations.family-001]
title = "Family 001"
inputs = ["sources/film.rs"]
[review.animations.family-001.editions]
"x/wide.mp4" = "Wide"
"media/preview.mp4" = "Preview"
''')
        self.write('x/wide.mp4')
        self.write('media/preview.mp4')
        source = self.layout.root / 'sources/film.rs'
        source.parent.mkdir(exist_ok=True)
        source.write_text('first cut')
        record_edition(self.layout, 'x/wide.mp4')
        html = review_index.build(self.layout).read_text()
        self.assertIn('href="x/wide.mp4"', html)
        self.assertIn('Wide</a> · Current', html)
        self.assertIn('Preview</a> · Unverified preview', html)
        self.assertIn('id="x-animations"', html)
        site.build(self.layout)
        self.assertEqual(html, (self.output / 'site/index.html').read_text())
        self.assertTrue((self.output / 'site/media/preview.mp4').is_file())
        source.write_text('second cut')
        self.assertIn('Wide</a> · Older preview', review_index.build(self.layout).read_text())

    def test_legacy_gallery_retains_its_linked_lattice_and_safe_area_assets(self):
        self.write('media/index.html', b'<video src="videos/weight/a%20b_lattice.mp4"></video>'
                                       b'<img src="images/poster/a_safe-areas.png">')
        files = ('media/videos/weight/a b_lattice.mp4', 'media/images/poster/a_safe-areas.png')
        for name in files:
            self.write(name)
        self.write('media/images/poster/draft_safe-areas.png')
        site.build(self.layout)
        site_root = self.output / 'site'
        for name in files:
            self.assertTrue((site_root / name).is_file())
        self.assertFalse((site_root / 'media/images/poster/draft_safe-areas.png').exists())
        self.assertNotIn('_lattice', (site_root / 'index.html').read_text())

    def test_invalid_configuration_leaves_previous_site_in_place(self):
        self.write('media/index.html')
        self.write('x/legacy.mp4')
        site.build(self.layout)
        previous = self.output / 'site/index.html'
        html = previous.read_text()
        self.assertIn('media/index.html', html)
        self.assertIn('id="x-animations"', html)
        self.configure('[[review.sections]]\ntitle = "Oops"\nlinks = {"../outside" = "escape"}')
        with self.assertRaises(project.ProjectError):
            site.build(self.layout)
        self.assertEqual(previous.read_text(), html)
        self.configure('[review]\nstandard_dir = "../outside"')
        with self.assertRaises(project.ProjectError):
            review_index.build(self.layout)
