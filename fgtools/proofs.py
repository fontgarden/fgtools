"""Render the Print and Full proof PDFs, their red-grid editions and a static review index."""
from __future__ import annotations

import argparse
from copy import copy
from html import escape
from os.path import relpath
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from filelock import FileLock
from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from fgtools import media, media_layout, project


BOOKS = (
    ('print-proof.pdf', 'Print Proof'), ('print-proof-grid.pdf', 'Print Proof with red grid'),
    ('full-proof.pdf', 'Full Proof'), ('full-proof-grid.pdf', 'Full Proof with red grid'),
)


# The bundled IBM Plex Mono advances by 600 units at 1000 units per em.
CAPTION_ADVANCE = 0.6


class ProofSheet(media_layout.Sheet):
    def caption(self, text, x, baseline, size):
        self.add('caption', x, baseline, size, '400', self.colors['ink'], '', text)

    def header(self, *fields, row=0):
        self.rule(row)
        fields = [field for field in fields if field]
        if not fields:
            return
        unit = self.grid['unit']
        available = self.measure - 2 * unit * (len(fields) - 1)
        size = min(self.grid['label_size'], available / (CAPTION_ADVANCE * sum(map(len, fields))))
        widths = [len(field) * CAPTION_ADVANCE * size for field in fields]
        gap = (self.measure - sum(widths)) / max(1, len(fields) - 1)
        baseline = self.y(row) + unit * 2 + size * 0.75
        x = self.x(0)
        for field, width in zip(fields, widths):
            self.caption(field, x, baseline, size)
            x += width + gap


def overview(job, canvas, units):
    """Show the family itself, or a real outline when it cannot spell its name yet."""
    face = job.type
    sheet = ProofSheet(media_layout.lattice(canvas, units), face, name='overview')
    sheet.page()
    left, right, top, bottom = sheet.x(0), sheet.x(sheet.cols), sheet.y(0), sheet.y(sheet.rows)
    height = bottom - top
    def caption(text, x, y, size=24):
        # Captions identify the font; the large specimen and the paths below come from the font.
        # The metadata face is monospaced. Allow room for a long family name or a production glyph name.
        max_width = right - x if x > left else sheet.measure * 0.69
        size = min(size, max_width / max(1, len(text) * CAPTION_ADVANCE))
        sheet.caption(text, x, y, size)

    with TTFont(face.path) as built:
        style = built['name'].getBestSubFamilyName() or ''
        weight = built['OS/2'].usWeightClass
        if 'fvar' in built:
            weight = next((axis.defaultValue for axis in built['fvar'].axes if axis.axisTag == 'wght'), weight)
        caption(job.family, left, top + 20)
        caption(f'Version {job.facts["version"]}', left + sheet.measure * 0.72, top + 20)
        sheet.line(left, top + 36, right, top + 36)
        if face.covers(job.family):
            size = min(240, height * 0.32)
            # Optical size can change the width. Fix it at the fitted display setting
            # so both the width calculation and the plotter see the same design.
            optical_size = size * sheet.grid['scale']
            advance, ink_left, ink_right = face.measure(job.family, weight, size=size)
            size = min(size, sheet.measure * 0.97 / max(advance, ink_right - ink_left, 0.01))
            sheet.add('text', left - ink_left * size, top + height * 0.48, size,
                      f'{weight:g},opsz={optical_size:g}' if 'opsz' in face.axis_tags else weight, sheet.colors['ink'], '', job.family)
            caption(style, left, top + height * 0.59)
        else:
            glyphs = built.getGlyphSet()
            cmap = built.getBestCmap() or {}
            # A blank starter has .notdef and spaces. A partial family usually has a visible letter.
            visible = (cmap[code] for code in sorted(cmap) if chr(code).isprintable() and not chr(code).isspace())
            name = next(visible, built.getGlyphOrder()[0])
            glyph = glyphs[name]
            bounds = BoundsPen(glyphs)
            glyph.draw(bounds)
            if bounds.bounds:
                x0, y0, x1, y1 = bounds.bounds
                scale = min(sheet.measure * 0.85 / max(1, x1 - x0), height * 0.36 / max(1, y1 - y0))
                pen = media_layout.OutlinePen(glyphs, scale, left - x0 * scale, top + height * 0.51 + y0 * scale)
                glyph.draw(pen)
                sheet.path(pen.commands)
            caption(f'{name}   /   {style}', left, top + height * 0.59)
        metrics = (('Glyphs', str(job.facts['glyphs'])), ('Encoded characters', str(job.facts['characters'])),
                   ('Units per em', str(face.upm)))
        for row, (label, value) in enumerate(metrics):
            y = top + height * (0.73 + row * 0.10)
            sheet.line(left, y - 32, right, y - 32)
            caption(label, left, y)
            caption(value, left + sheet.measure * 0.72, y)
    return sheet


def proof_sheet(sheet, *, screen, grid):
    """Keep the geometry; set the paper, ink and optional underlay for this edition."""
    edition = copy(sheet)
    light = sheet.colors
    colors = {'ink': (244, 244, 244), 'ground': (22, 22, 22), 'secondary': (176, 176, 176),
              'grid': (90, 90, 90), 'accent': (250, 164, 138)} if screen else {**light, 'ground': (255, 255, 255)}
    edition.colors = colors
    recolor = {rgb: colors[name] for name, rgb in light.items() if name in colors}
    ink_field = {'text': 5, 'caption': 5, 'line': 6, 'oval': 5, 'rect': 5, 'path': 2}
    rules = []
    if grid:
        step = sheet.grid['module'] / 4
        minor, major = ((65, 37, 37), (100, 55, 55)) if screen else ((248, 222, 222), (231, 177, 177))
        for i in range(sheet.cols * 4 + 1):
            x = sheet.x(0) + i * step
            rules.append(('line', x, sheet.y(0), x, sheet.y(sheet.rows), 0.8, major if i % 4 == 0 else minor))
        for i in range(sheet.rows * 4 + 1):
            y = sheet.y(0) + i * step
            rules.append(('line', sheet.x(0), y, sheet.x(sheet.cols), y, 0.8, major if i % 4 == 0 else minor))
    edition.pages = []
    for page in sheet.pages:
        items = rules.copy()
        for item in page['items']:
            i = ink_field[item[0]]
            items.append((*item[:i], recolor.get(item[i], item[i]), *item[i + 1:]))
        edition.pages.append({**page, 'items': items})
    return edition


def animations(output):
    return sorted(path for path in (output / 'x').glob('*.mp4') if path.is_file())


def standard_dir(review, output):
    """Standard PDFs default to proof/. Families may reserve that directory for older URLs."""
    name = review.get('standard_dir', 'proof')
    if not isinstance(name, str):
        raise project.ProjectError('review.standard_dir must be an output-relative directory')
    path = Path(name)
    if (not path.parts or path.parts[0] != 'proof' or path.as_posix() != name or
            any(part.startswith('.') for part in path.parts) or
            not (output / path).resolve().is_relative_to(output.resolve())):
        raise project.ProjectError('review.standard_dir must be proof or a directory inside proof/')
    return path


def write_index(folder, family, clips, *, destination=None):
    def link(href, title):
        return f'<a href="{escape(quote(href))}">{escape(title)}</a>'
    links = [link(filename, title) for filename, title in BOOKS]
    groups = ['<h2>Print</h2>', *links[:2], '<h2>Full</h2>', *links[2:]]
    if clips:
        groups.extend(['<h2>Animations</h2>', *(link(relpath(path, destination or folder), path.stem) for path in clips)])
    (folder / 'index.html').write_text(f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(family)} proofs</title>
<style>
:root {{color-scheme:light dark}} body {{max-width:40rem;margin:8vh auto;padding:0 1.4rem;font:1rem/1.5 system-ui}}
h1 {{font-size:2rem}} h2 {{font-size:1.125rem;margin:2rem 0 .25rem}}
a {{display:block;width:fit-content;padding:.35rem 0;text-underline-offset:.18em}}
</style><h1>{escape(family)} proofs</h1>
{chr(10).join(groups)}
</html>
""", encoding='utf-8')


def build(layout, page_names=()):
    names = media.pages(media.PROOF, page_names)
    if not media.designbot():
        raise SystemExit(f'The proofs need DesignBot. Install it with {media.INSTALL}.')
    canvas = media.canvases()['page']
    face, facts = media.font_type(layout)
    brand = media.load_brand(layout)
    units = media.project_layout(layout)
    job = media.make_job(layout, brand, face, facts)
    print_sheets = [overview(job, canvas, units)]
    details = []
    for name in ['reading', *(n for n in names if n not in ('release', 'reading'))]:
        script = media.DEFAULTS / 'proofs' / f'{name}.py'
        if not script.exists():
            # Print and diagnostic pages use the shared layout, independent of marketing overrides.
            script = media.find_script(media.DEFAULTS, name)[1]
        sheet, reason = media.compose({'script': script}, job, canvas, units, {}, name, sheet_class=ProofSheet)
        if not sheet:
            print(f'{name} skipped: {reason}')
        elif sheet.faults:
            raise SystemExit('Proof layout faults:\n  ' + '\n  '.join(sheet.faults))
        else:
            (print_sheets if name == 'reading' else details).append(sheet)
    output_root = layout.root / 'output'
    folder = output_root / standard_dir(brand.get('review', {}), output_root)
    folder.mkdir(parents=True, exist_ok=True)
    with FileLock(str(folder / '.proofs.lock')), TemporaryDirectory(dir=folder) as temporary:
        work = Path(temporary)
        for filename, title in BOOKS:
            screen = filename.startswith('full-')
            pages = print_sheets + details if screen else print_sheets
            sheets = [proof_sheet(sheet, screen=screen, grid=filename.endswith('-grid.pdf')) for sheet in pages]
            output = work / filename
            result = media.run_plotter(layout, sheets, output, plot_folder=work)
            if result.returncode or not output.is_file():
                raise SystemExit(f'DesignBot did not write {title}.\n{result.stdout[-1500:]}{result.stderr[-3000:]}')
            print(f'{filename}  {sum(len(sheet.pages) for sheet in sheets)} pages', flush=True)
        write_index(work, job.family, animations(output_root), destination=folder)
        for filename in [*(name for name, _ in BOOKS), 'index.html']:
            (work / filename).replace(folder / filename)
    return folder / 'index.html'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='fgtools proofs', description=__doc__)
    parser.add_argument('pages', nargs='*', help='diagnostic sections for the Full Proof: ' + ', '.join(media.PROOF))
    args = parser.parse_args(argv)
    project.show(build(project.load(), args.pages))
