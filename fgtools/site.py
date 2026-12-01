"""Package the already rendered proofs, specimen and marketing media for GitHub Pages."""
from __future__ import annotations

import argparse
from html.parser import HTMLParser
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from filelock import FileLock

from fgtools import project, proofs, review_index
from fgtools.external_media import films
from fgtools.media import FOLDERS
from fgtools.review_media import available


class GalleryLinks(HTMLParser):
    """Legacy galleries may expose a lattice or safe-area edition by its own URL."""
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key in ('href', 'src') and value:
                path = urlsplit(value)
                if not path.scheme and not path.netloc:
                    self.paths.add(Path(unquote(path.path)).as_posix())


def copy_artifact(output, site, relative):
    """Preserve relative URLs inside registered HTML proofs and their assets."""
    source = output / relative
    if not source.resolve().is_relative_to(output.resolve()):
        return
    if source.is_dir():
        for file in source.rglob('*'):
            parts = file.relative_to(source).parts
            if any(part.startswith('.') for part in parts):
                continue
            if available(file, output):
                target = site / file.relative_to(output)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, target)
    elif available(source, output):
        target = site / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def collect(layout, output, site, standard_dir, sections):
    parts = []
    folder = output / standard_dir
    legacy = output / 'proof/proof.pdf'
    books = [folder / filename for filename, _ in proofs.BOOKS]
    if folder.is_dir():
        # The standard renderer replaces all four editions under this same lock.
        with FileLock(str(folder / '.proofs.lock')):
            present = [p for p in books if available(p, output)]
            legacy_current = standard_dir == Path('proof') and review_index.legacy_is_current(legacy, books, output)
            for file in present:
                copy_artifact(output, site, file.relative_to(output))
            if present and not legacy_current:
                parts.append(('proof/index.html', 'Proof editions'))
    else:
        legacy_current = standard_dir == Path('proof') and available(legacy, output)
    print_source = site / standard_dir / 'print-proof.pdf'
    if legacy_current:
        copy_artifact(output, site, 'proof/proof.pdf')
        print_source = site / 'proof/proof.pdf'
    if print_source.is_file():
        shutil.copy2(print_source, site / 'proof.pdf')
        parts.append(('proof.pdf', 'The print proof (PDF)'))

    clips = [p for p in proofs.animations(output) if available(p, output)]
    for clip in clips:
        copy_artifact(output, site, clip.relative_to(output))
    if clips:
        parts.append(('index.html#x-animations', 'X animations'))

    for film in films(layout):
        for path in film.editions:
            copy_artifact(output, site, path)
            copy_artifact(output, site, path.with_suffix('.mp4.json'))

    media = output / 'media'
    gallery = GalleryLinks()
    if available(media / 'index.html', output):
        gallery.feed((media / 'index.html').read_text(encoding='utf-8'))
        copy_artifact(output, site, 'media/index.html')
        parts.append(('media/', 'The marketing media gallery'))
    for folder_name in FOLDERS:
        source = media / folder_name
        # Retain previous media bundles, including files from before render records.
        for file in source.rglob('*'):
            if any(part.startswith('.') for part in file.relative_to(source).parts):
                continue
            debug = '_safe-areas' in file.stem or '_lattice' in file.stem
            if not debug or file.relative_to(media).as_posix() in gallery.paths:
                if available(file, output):
                    copy_artifact(output, site, file.relative_to(output))

    for specimen in sorted((output / 'specimen').glob('*.pdf')):
        if available(specimen, output):
            copy_artifact(output, site, specimen.relative_to(output))
            shutil.copy2(specimen, site / 'specimen.pdf')
    if (site / 'specimen.pdf').is_file():
        parts.insert(0, ('specimen.pdf', 'The print specimen (PDF)'))
    for report in sorted((output / 'diff').glob('*/diffenator.html')):
        copy_artifact(output, site, report.parent.relative_to(output))
    for section in sections:
        for name in (*section.links, *section.assets):
            copy_artifact(output, site, name)
        parts.extend((name, label) for name, label in section.links.items() if (site / name).is_file())
    review_index.write_pages(layout, site, standard_dir, sections)
    return parts


def build(layout):
    """Produce a portable site. A failed collection leaves the existing site intact."""
    output = layout.root / 'output'
    standard_dir, sections = review_index.configuration(layout)
    output.mkdir(exist_ok=True, parents=True)
    with FileLock(str(output / '.site.lock')), TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary) / 'site'
        staging.mkdir()
        with FileLock(str(output / '.review-index.lock')):
            parts = collect(layout, output, staging, standard_dir, sections)
        target = output / 'site'
        previous = Path(temporary) / 'previous'
        if target.exists():
            target.replace(previous)
        try:
            staging.replace(target)
        except OSError:
            if previous.exists():
                previous.replace(target)
            raise
    return parts


def main(argv=None):
    parser = argparse.ArgumentParser(prog='fgtools site', description=__doc__)
    parser.parse_args(argv)
    layout = project.load()
    for path, text in build(layout):
        print(f'output/site/{path}  {text}')
    project.show(layout.root / 'output/site/index.html')


if __name__ == '__main__':
    main()
