"""Index the available proofs, specimens and marketing media in output/."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from filecmp import cmp
from html import escape
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import tomllib
from urllib.parse import quote

from filelock import FileLock

from fgtools import media, project, proofs
from fgtools.review_media import available, media_sections


STYLE = """
:root {
  color-scheme: light dark;
  --space: clamp(1rem, 4vw, 3rem);
  --half: calc(var(--space) / 2);
  --quarter: calc(var(--space) / 4);
}
* { box-sizing: border-box }
body { margin: 0; padding: var(--space); font: 1rem/1.5 system-ui, sans-serif }
h1 { margin: 0 0 var(--space); font: 700 clamp(2.5rem, 7vw, 5rem)/1.05 ReviewFamily, sans-serif;
     text-box: trim-both cap alphabetic }
h2, h3, ul, li, p { margin: 0; padding: 0 }
h2 { font-size: 1.25rem; line-height: 1.25 }
h3 { font-size: 1rem; line-height: 1.35 }
.collections { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space) }
.collections + .collections { margin-block-start: var(--space) }
.collections > section { border-block-start: 2px solid; padding-block-start: var(--half); min-width: 0 }
section > p { margin-block: var(--quarter) var(--half) }
ul { list-style: none }
li + li { margin-block-start: var(--quarter) }
a { color: inherit; text-underline-offset: .17em }
.media-format { margin-block-start: var(--half) }
.media-format + .media-format { margin-block-start: var(--space) }
.media-preview { display: block; margin-block: var(--quarter); max-width: 100%; width: 100%;
                max-height: 14rem; object-fit: contain; object-position: left center }
.media-variants { display: flex; flex-wrap: wrap; gap: var(--quarter) var(--half); align-items: baseline }
.media-variants li { margin: 0 }
details { margin-block-start: var(--quarter) }
summary { cursor: pointer; width: fit-content }
details a { display: inline-block; margin-inline-end: var(--quarter) }
@media (min-width: 46.01rem) {
  nav.collections > section { display: grid; grid-template-rows: subgrid; grid-row: span 3; row-gap: 0 }
}
@media (max-width: 46rem) { .collections { grid-template-columns: repeat(2, minmax(0, 1fr)) } }
@media (max-width: 34rem) { .collections { grid-template-columns: minmax(0, 1fr) } }
"""


@dataclass(frozen=True)
class Section:
    title: str
    description: str
    links: dict[str, str]
    assets: tuple[str, ...] = ()


def configuration(layout):
    brand = layout.root / media.MEDIA / 'brand.toml'
    if not brand.is_file():
        return Path('proof'), []
    try:
        review = tomllib.loads(brand.read_text(encoding='utf-8')).get('review', {})
        standard = proofs.standard_dir(review, layout.root / 'output')
        records = review.get('sections', [])
        if not isinstance(records, list):
            raise ValueError('review.sections must be a list of sections')
        sections = []
        for record in records:
            title = record['title']
            description = record.get('description', '')
            links = record['links']
            assets = record.get('assets', [])
            if not isinstance(title, str) or not title.strip() or not isinstance(description, str):
                raise ValueError('each review section needs a title and may have a text description')
            if not isinstance(links, dict) or not all(isinstance(label, str) for label in links.values()):
                raise ValueError(f'{title}: links must map output paths to labels')
            if not isinstance(assets, list):
                raise ValueError(f'{title}: assets must be a list of output paths')
            for name in [*links, *assets]:
                if not isinstance(name, str):
                    raise ValueError(f'{title}: expected a path, got {name!r}')
                path = Path(name)
                if (not path.parts or path.is_absolute() or '..' in path.parts or
                        path.parts[0] == 'site' or path.as_posix() != name or
                        any(part.startswith('.') for part in path.parts)):
                    raise ValueError(f'{title}: {name!r} must be a relative path inside output/')
            sections.append(Section(title, description, links, tuple(assets)))
    except (KeyError, AttributeError, TypeError, ValueError) as error:
        raise project.ProjectError(f'{brand}: invalid review configuration: {error}') from error
    return standard, sections


def copy_file(source, target):
    """Keep copies used by a review page unchanged on an index-only refresh."""
    if target.is_file() and cmp(source, target, shallow=False):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target.parent) as temporary:
        staged = Path(temporary) / target.name
        shutil.copy2(source, staged)
        staged.replace(target)


def heading_font(layout, output, target):
    # A family browser specimen may already provide a portable copy of its font.
    for font in sorted((output / 'proof').glob('*.ttf')):
        if available(font, output):
            relative = font.relative_to(output)
            if target != output:
                copy_file(font, target / relative)
            return relative
    fonts = getattr(layout, 'fonts', layout.root / 'fonts')
    for folder, suffix in (('variable', '.ttf'), ('ttf', '.ttf'), ('otf', '.otf')):
        candidates = sorted((fonts / folder).glob('*' + suffix),
                            key=lambda p: ('italic' in p.stem.lower(), 'regular' not in p.stem.lower(), p.name))
        if candidates:
            font = candidates[0]
            relative = Path('review-fonts') / font.name
            copy_file(font, target / relative)
            return relative
    for font in sorted((output / 'review-fonts').glob('*')):
        if font.suffix in ('.ttf', '.otf') and available(font, output):
            relative = font.relative_to(output)
            if target != output:
                copy_file(font, target / relative)
            return relative
    return None


def section_html(root, section):
    items = ''.join(f'<li><a href="{quote(name)}">{escape(label)}</a></li>'
                    for name, label in section.links.items() if available(root / name, root))
    if not items:
        items = '<li>No files available.</li>'
    description = f'<p>{escape(section.description)}</p>' if section.description else ''
    return f'<section><h2>{escape(section.title)}</h2>{description}<ul>{items}</ul></section>'


def save_page(path, page):
    # A browser may be reading this file while the next render refreshes the index.
    with TemporaryDirectory(dir=path.parent) as temp:
        staged = Path(temp) / path.name
        staged.write_text(page, encoding='utf-8')
        staged.replace(path)


def legacy_is_current(legacy, editions, root):
    if not available(legacy, root):
        return False
    present = [p for p in editions if available(p, root)]
    return (len(present) < len(editions) or
            legacy.stat().st_mtime_ns > max(p.stat().st_mtime_ns for p in present))


def write_pages(layout, root, standard_dir, sections):
    """Write the same review page at the root and at the existing proof URL."""
    output = layout.root / 'output'
    family = str(layout.config.get('familyName') or layout.root.name)
    standard = {(standard_dir / name).as_posix(): title for name, title in proofs.BOOKS}
    editions = [root / name for name in standard]
    legacy = 'proof/proof.pdf'
    if standard_dir == Path('proof') and legacy_is_current(root / legacy, editions, root):
        standard[legacy] = 'Legacy Print Proof' if any(p.is_file() for p in editions) else 'Print Proof'
    family_links, browser_links, specimen_links = {}, {}, {}
    for section in sections:
        for name, label in section.links.items():
            path = Path(name)
            if path.parts[0] == 'specimen':
                specimen_links[name] = label
            elif path.suffix.lower() in ('.html', '.htm'):
                browser_links[name] = label
            else:
                family_links[name] = label
    for report in sorted((root / 'diff').glob('*/diffenator.html')):
        browser_links.setdefault(report.relative_to(root).as_posix(), f'Diffenator3 · {report.parent.name}')
    specimens = sorted((root / 'specimen').glob('*.pdf'))
    if not specimens and (root / 'specimen.pdf').is_file():
        specimens = [root / 'specimen.pdf']
    for path in specimens:
        specimen_links.setdefault(path.relative_to(root).as_posix(), 'Print Specimen' if len(specimens) == 1 else path.stem)
    collections = [
        Section('Standard Proofs', 'Font.Garden editions for comparing families.', standard),
        Section('Family Proofs', 'Proofs specific to this family.', family_links),
        Section('Browser Proofs', 'Interactive specimens and saved comparisons.', browser_links),
        Section('Specimen', '', specimen_links),
    ]
    media_html, has_media = media_sections(layout, root)
    gallery = ''
    if not has_media and available(root / 'media/index.html', root):
        gallery = '<p><a href="media/index.html">Media gallery</a></p>'
    proof_html = ''.join(section_html(root, section) for section in collections)
    content = ''
    if proof_html:
        content += f'<nav class="collections" aria-label="Proofs">{proof_html}</nav>'
    if media_html:
        content += f'<div class="collections">{media_html}</div>'
    content += gallery

    title = escape(family) + ' Proofs &amp; Media'
    face = ''
    relative = heading_font(layout, output, root)
    if relative:
        src = quote(relative.as_posix())
        face = f'@font-face {{font-family:ReviewFamily;src:url("{src}");font-weight:1 1000;font-display:swap}}'
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{face}{STYLE}</style></head>
<body><main><h1>{title}</h1>{content}</main></body></html>
"""
    save_page(root / 'index.html', page)
    for folder in dict.fromkeys((Path('proof'), standard_dir)):
        if (root / folder).is_dir():
            base = '../' * len(folder.parts)
            save_page(root / folder / 'index.html', page.replace('<title>', f'<base href="{base}"><title>', 1))
    return root / 'index.html'


def build(layout):
    root = layout.root / 'output'
    standard_dir, sections = configuration(layout)
    root.mkdir(exist_ok=True, parents=True)
    with FileLock(str(root / '.review-index.lock')):
        return write_pages(layout, root, standard_dir, sections)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='fgtools index', description=__doc__)
    parser.add_argument('--record-animation', action='append', default=[], metavar='OUTPUT-PATH',
                        help='record inputs for a freshly encoded external family animation')
    args = parser.parse_args(argv)
    layout = project.load()
    from fgtools.external_media import record_edition
    for path in args.record_animation:
        record_edition(layout, path)
    project.show(build(layout))
