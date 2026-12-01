"""Portable input signatures for a rendered marketing edition and its index."""
from functools import cached_property
import hashlib
import json
from pathlib import Path

from . import media, media_layout
from .install_tools import CARGO_TOOLS
from .proof_web import samples


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def file_digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


class Inputs:
    """Calculate project-wide inputs once per index or render, independent of output location."""
    def __init__(self, layout, brand):
        self.layout = layout
        self.brand = brand

    @cached_property
    def common(self):
        font = media.built_font(self.layout)
        source = getattr(self.layout, 'sources', self.layout.root / 'sources')
        settings = {k: v for k, v in self.brand.items() if k not in ('format', 'review')}
        engine = [file_digest(p) for p in (Path(media.__file__), Path(media_layout.__file__),
                                           media.PLOTTER, media.HERE / 'proof_fonts/IBMPlexMono-Regular.ttf')]
        return {
            'font_sha256': file_digest(font) if font else None,
            'renderer_sha256': digest([engine, CARGO_TOOLS['designbot']['commit']]),
            'project_sha256': digest([settings, media.project_layout(self.layout), media.description(self.layout),
                                      samples.read(source)[0], file_digest(media.WORDS)]),
        }

    @cached_property
    def outline(self):
        return media.outlines(self.layout)

    def record(self, table, canvas, outline_chars=()):
        # Removing portrait from a format does not change its landscape artwork.
        settings = {k: v for k, v in table.items() if k not in ('script', 'canvases')}
        inputs = {**self.common, 'layout_sha256': file_digest(table['script']),
                  'settings_sha256': digest([settings, canvas]),
                  'outlines': {char: digest(self.outline(char)) for char in sorted(outline_chars)}}
        return {'origin': table['origin'], 'inputs': inputs, 'fingerprint': digest(inputs)}
