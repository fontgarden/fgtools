"""List finished marketing media on the review page using each render's metadata."""

from collections import defaultdict
from dataclasses import dataclass
from html import escape
import json
from pathlib import Path
from urllib.parse import quote

from fgtools import media
from fgtools.media_provenance import Inputs


@dataclass
class Variant:
    canvas: str
    alt: str
    files: list[Path]
    record: dict
    status: str = ''


def title(name):
    return ' '.join(word[:1].upper() + word[1:] for word in name.replace('-', ' ').replace('_', ' ').split())


def available(path, root):
    return path.is_file() and path.resolve().is_relative_to(root.resolve())


def read_variant(record_path, root, kind):
    if not available(record_path, root):
        return None
    try:
        record = json.loads(record_path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    name = record_path.parent.name
    canvas = record.get('canvas')
    if record.get('format') != name or record.get('kind') != kind or not isinstance(canvas, str):
        return None
    # Safe-area and lattice renders have an extra suffix on the record stem.
    family = record.get('family')
    if not isinstance(family, str) or record_path.stem != f'{media.slug(family)}_{name}_{canvas}':
        return None
    names = record.get('files')
    if not isinstance(names, list) or not names:
        return None
    files = []
    for filename in names:
        if not isinstance(filename, str) or Path(filename).name != filename:
            return None
        path = record_path.parent / filename
        if not available(path, root):
            return None
        files.append(path.relative_to(root))
    extensions = {path.suffix for path in files}
    expected = {'.png', '.pdf'} if kind == 'carousel' else {'.' + media.EXTENSION[kind]}
    if extensions != expected:
        return None
    return Variant(canvas, str(record.get('alt') or ''), files, record)


def url(path):
    return escape(quote(path.as_posix()))


def link(path, label, accessible_label):
    return f'<a href="{url(path)}" aria-label="{escape(accessible_label)}">{escape(label)}</a>'


def player(path, label):
    return (f'<video class="media-preview" controls playsinline preload="metadata" '
            f'src="{url(path)}" aria-label="{escape(label)}"></video>')


def format_group(name, kind, variants, missing, override=False):
    heading = title(name)
    # A wide animation and a square still remain readable in a narrow column.
    preferred = 'landscape' if kind == 'video' else 'square'
    preview = next((v for v in variants if v.canvas == preferred), variants[0])
    asset = next(path for path in preview.files if path.suffix != '.pdf')
    label = f'{heading}, {preview.canvas}'
    if kind == 'video':
        visual = player(asset, label)
    else:
        visual = (f'<a href="{url(asset)}"><img class="media-preview" src="{url(asset)}" '
                  f'loading="lazy" alt="{escape(preview.alt or label)}"></a>')

    items = []
    for variant in variants:
        canvas = title(variant.canvas)
        if kind == 'carousel':
            pdf = next(path for path in variant.files if path.suffix == '.pdf')
            slides = [path for path in variant.files if path.suffix == '.png']
            item = link(pdf, f'{canvas} PDF', f'{heading}, {canvas} carousel PDF')
            slide_links = [link(path, str(i), f'{heading}, {canvas}, slide {i}')
                           for i, path in enumerate(slides, 1)]
            item += (f'<details><summary>{escape(canvas)} slides ({len(slides)})</summary>'
                     f'<div class="slide-links">{" ".join(slide_links)}</div></details>')
        elif len(variant.files) == 1:
            item = link(variant.files[0], canvas, f'{heading}, {canvas}')
        else:
            item = ' '.join(link(path, f'{canvas} {i}', f'{heading}, {canvas}, part {i}')
                            for i, path in enumerate(variant.files, 1))
        items.append(f'<li>{item} <small>{variant.status}</small></li>')
    items += [f'<li>{escape(title(canvas))} <small>Missing</small></li>' for canvas in missing]
    if override:
        heading += ' (Family Override)'
    return (f'<article class="media-format"><h3>{escape(heading)}</h3>{visual}'
            f'<ul class="media-variants">{"".join(items)}</ul></article>')


def status(variant, table, canvas, inputs):
    if not table or canvas is None:
        return 'Retired'
    saved = variant.record
    if not saved.get('fingerprint') or not inputs.common['font_sha256']:
        return 'Unverified preview'
    stored_inputs = saved.get('inputs')
    if not isinstance(stored_inputs, dict):
        return 'Unverified preview'
    outlines = stored_inputs.get('outlines', {})
    if not isinstance(outlines, dict) or not all(isinstance(c, str) and len(c) == 1 for c in outlines):
        return 'Unverified preview'
    current = inputs.record(table, canvas, outlines)
    return 'Current' if current['fingerprint'] == saved['fingerprint'] else 'Older preview'


def media_sections(layout, root):
    from fgtools.external_media import film_groups
    root = Path(root).resolve()
    brand = media.load_brand(layout)
    inputs = Inputs(layout, brand)
    catalog = brand['format']
    canvases = media.canvases()
    sections = []
    has_media = False
    family = str(layout.config.get('familyName') or layout.root.name)
    titles = {'images': 'Images', 'carousels': 'Carousels', 'videos': 'Marketing Animations'}
    for folder, kind in media.FOLDERS.items():
        by_format = defaultdict(list)
        for record in sorted((root / 'media' / folder).glob('*/*.json')):
            variant = read_variant(record, root, kind)
            if variant:
                by_format[record.parent.name].append(variant)
        has_media |= bool(by_format)
        configured = {name: table for name, table in catalog.items() if table['folder'] == folder}
        groups, pending = defaultdict(list), defaultdict(list)
        for name in sorted(by_format.keys() | configured.keys()):
            table = configured.get(name)
            variants = by_format.get(name, [])
            owner = 'Archive' if not table else (family if table['own'] else 'Font.Garden')
            expected = table.get('canvases', []) if table else []
            for variant in variants:
                canvas = canvases.get(variant.canvas) if variant.canvas in expected else None
                variant.status = status(variant, table, canvas, inputs)
            missing = [canvas for canvas in expected if all(v.canvas != canvas for v in variants)]
            if variants:
                groups[owner].append(format_group(name, kind, variants, missing,
                                                   table is not None and table['origin'] == 'override'))
            elif missing:
                sizes = ', '.join(escape(title(c)) for c in missing)
                pending[owner].append(f'<li>{escape(title(name))} · {sizes}</li>')
        if kind == 'video':
            groups[family].extend(film_groups(layout, root))
        parts = []
        for owner in dict.fromkeys(('Font.Garden', family, 'Archive')):
            entries = list(groups[owner])
            if pending[owner]:
                entries.append(f'<details><summary>Missing formats ({len(pending[owner])})</summary>'
                               + f'<ul>{"".join(pending[owner])}</ul></details>')
            if entries:
                category = 'Animations' if kind == 'video' else titles[folder]
                label = 'Archived formats' if owner == 'Archive' else f'{owner} {category}'
                parts.append(f'<section aria-label="{escape(label)}"><p><strong>{escape(label)}</strong></p>'
                             + ''.join(entries) + '</section>')
        body = ''.join(parts) or '<p>No files available.</p>'
        sections.append(f'<section class="media-section"><h2>{titles[folder]}</h2>{body}</section>')
    return ''.join(sections), has_media
