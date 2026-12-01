"""Family films produced outside the shared plotter, including historical X clips."""
from dataclasses import dataclass
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import tomllib

from fgtools import media, project, proofs


@dataclass
class Film:
    key: str
    title: str
    inputs: tuple[Path, ...]
    editions: dict[Path, str]


def relative_path(name):
    path = Path(name)
    if not path.parts or path.is_absolute() or path.as_posix() != name or any(
            p.startswith('.') for p in path.parts):
        raise ValueError(f'expected a project-relative path: {name!r}')
    return path


def films(layout):
    config = layout.root / 'documentation/media/brand.toml'
    if not config.is_file():
        return []
    registry = tomllib.loads(config.read_text()).get('review', {}).get('animations', {})
    result, seen = [], set()
    catalog = media.load_brand(layout)['format'] if registry else {}
    try:
        for key, table in registry.items():
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', key):
                raise ValueError(f'invalid animation ID {key!r}')
            if key in catalog or not isinstance(table.get('title', key), str):
                raise ValueError(f'{key}: use a unique ID and a text title')
            inputs = tuple(relative_path(name) for name in table['inputs'])
            editions = {relative_path(name): label for name, label in table['editions'].items()}
            if not inputs or len(inputs) != len(set(inputs)) or not editions or seen.intersection(editions):
                raise ValueError(f'{key} needs inputs and distinct editions')
            if any(p.suffix.lower() != '.mp4' or p.parts[0] == 'site' or not isinstance(label, str)
                   for p, label in editions.items()):
                raise ValueError(f'{key} needs output-relative MP4 paths with text labels')
            seen.update(editions)
            result.append(Film(key, table.get('title', key), inputs, editions))
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise project.ProjectError(f'{config}: invalid review.animations: {error}') from error
    return result


def fingerprint(layout, film):
    digest = sha256()
    for path in film.inputs:
        source = layout.root / path
        if not source.is_file() or not source.resolve().is_relative_to(layout.root.resolve()):
            return None
        digest.update(str(path).encode() + b'\0' + sha256(source.read_bytes()).digest())
    return digest.hexdigest()


def record_edition(layout, name):
    """Called by the family render target only after its encoder succeeds."""
    output = layout.root / 'output'
    path = relative_path(name)
    film = next((f for f in films(layout) if path in f.editions), None)
    if not film or not (output / path).is_file():
        raise project.ProjectError(f'no registered, rendered edition {name!r}')
    payload = {'format': film.key, 'origin': 'family', 'fingerprint': fingerprint(layout, film)}
    if not payload['fingerprint']:
        raise project.ProjectError(f'missing source inputs for {name}')
    target = (output / path).with_suffix('.mp4.json')
    with NamedTemporaryFile('w', dir=target.parent, delete=False) as f:
        json.dump(payload, f)
        f.write('\n')
    Path(f.name).replace(target)


def film_groups(layout, root):
    from fgtools.review_media import available, link, player, title

    groups, used = [], set()
    has_x = False
    for film in films(layout):
        sig = fingerprint(layout, film)
        items, preview = [], ''
        for path, label in film.editions.items():
            used.add(path)
            if not available(root / path, root):
                items.append(f'<li>{escape(label)} · Missing</li>')
                continue
            has_x |= path.parts[0] == 'x'
            preview = preview or player(path, film.title)
            record = (root / path).with_suffix('.mp4.json')
            try:
                data = json.loads(record.read_text()) if available(record, root) else None
            except (ValueError, OSError):
                data = None
            state = 'Unverified preview'
            if isinstance(data, dict):
                state = 'Current' if sig and data.get('fingerprint') == sig else 'Older preview'
            items.append(f'<li>{link(path, label, film.title + ", " + label)} · {state}</li>')
        groups.append(f'<article class="media-format" id="film-{escape(film.key)}">'
                      f'<h3>{escape(film.title)}</h3>{preview}<ul>{"".join(items)}</ul></article>')
    other = [p.relative_to(root) for p in proofs.animations(root)
             if available(p, root) and p.relative_to(root) not in used]
    if other:
        links = ''.join(f'<li>{link(p, title(p.stem), p.stem)}</li>' for p in other)
        groups.append(f'<article class="media-format"><h3>X Animations</h3>{player(other[0], other[0].stem)}'
                      f'<ul>{links}</ul></article>')
    if has_x or other:
        groups.insert(0, '<span id="x-animations"></span>')
    return groups
