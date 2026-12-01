"""Check the declared and installed Font.Garden workflow in each font project."""
import argparse
import base64
import hashlib
import json
import subprocess
import sys
import tomllib
from importlib.metadata import distribution
from types import SimpleNamespace
import re
from pathlib import Path


def project_pin(root):
    pins = []
    for name in ('requirements.in', 'requirements.txt'):
        path = root / name
        if not path.is_file():
            raise ValueError(f'missing {name}')
        lines = [line.partition('#')[0].strip() for line in path.read_text(encoding='utf-8').splitlines()]
        entries = [line for line in lines if re.match(r'^fgtools\b', line, re.I)]
        if len(entries) != 1:
            raise ValueError(f'expected one fgtools pin in {name}, found {len(entries)}')
        pin = re.fullmatch(r'fgtools\s*@\s*(git\+\S+)@([0-9a-f]{40})', entries[0], re.I)
        if not pin:
            raise ValueError(f'{name} needs a full Git commit for fgtools')
        pins.append((pin[1], pin[2].lower()))
    if pins[0] != pins[1]:
        raise ValueError('requirements.in and requirements.txt have different fgtools pins')
    return pins[0]


def inspect_install(root):
    """Run under the target interpreter, using the installed wheel as the catalog of record."""
    dist = distribution('fgtools')
    source = json.loads(dist.read_text('direct_url.json') or '{}')
    if source.get('dir_info', {}).get('editable'):
        raise ValueError(f"editable installation {source.get('url', '')}")
    vcs = source.get('vcs_info', {})
    if vcs.get('vcs') != 'git' or not vcs.get('commit_id'):
        raise ValueError('installed fgtools has no Git commit recorded')

    from fgtools import media
    package = Path(dist.locate_file('fgtools'))
    if Path(media.__file__).resolve() != (package / 'media.py').resolve():
        raise ValueError('imported fgtools differs from its installed distribution')
    directory = package / 'media_formats'
    catalog = tomllib.loads((directory / 'formats.toml').read_text())
    records = {str(entry): entry for entry in (dist.files or ())}
    paths = [directory / 'formats.toml', package / 'media_canvases.toml']
    for name in sorted(catalog):
        files = [directory / folder / f'{name}.py' for folder in media.FOLDERS]
        matches = [file for file in files if file.is_file()]
        if len(matches) != 1:
            raise ValueError(f'expected one installed layout for {name}')
        paths.append(matches[0])

    digest = hashlib.sha256()
    for file in paths:
        relative = file.relative_to(package.parent).as_posix()
        entry = records.get(relative)
        if entry is None or entry.hash is None:
            raise ValueError(f'unrecorded catalog file {relative}')
        data = file.read_bytes()
        checksum = hashlib.new(entry.hash.mode, data).digest()
        encoded = base64.urlsafe_b64encode(checksum).decode().rstrip('=')
        if encoded != entry.hash.value:
            raise ValueError(f'installed layout differs from the wheel: {relative}')
        digest.update(relative.encode() + b'\0' + checksum)
    formats = media.load_brand(SimpleNamespace(root=root))['format']
    if set(catalog) - formats.keys():
        raise ValueError('family catalog lost shared formats')
    for name, table in formats.items():
        canvases = table.get('canvases', ())
        if not isinstance(canvases, list) or set(canvases) - media.canvases().keys():
            raise ValueError(f'invalid canvases in family format {name}')
    return {'url': source['url'], 'revision': vcs['commit_id'], 'catalog': digest.hexdigest(),
            'shared': len(catalog), 'family': sum(t['own'] for t in formats.values())}


def installed(root, target):
    python = root / '.venv/bin/python'
    if not python.is_file():
        raise ValueError('no project environment; run make setup')
    # Isolate from PYTHONPATH, user-site directories and the calling checkout.
    result = subprocess.run([python, '-IB', Path(__file__).resolve(), '--inspect-install'],
                            cwd=root, text=True, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.strip() or 'cannot inspect installed tools')
    data = json.loads(result.stdout)
    if (data['url'], data['revision']) != (target[0].removeprefix('git+'), target[1]):
        raise ValueError(f"installed {data['url']}@{data['revision']} differs from the pin")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(prog='fgtools workflow-status', description=__doc__)
    parser.add_argument('--template', type=Path, required=True, help='local Font.Garden template checkout')
    parser.add_argument('projects', type=Path, nargs='+', help='family repository roots')
    args = parser.parse_args(argv)
    try:
        target = project_pin(args.template)
    except (OSError, ValueError) as err:
        parser.error(f'{args.template}: {err}')
    print(f'Template {args.template}  {target[1]}')
    status = 0
    reference = None
    if (args.template / '.venv').exists():
        try:
            reference = installed(args.template.resolve(), target)
        except (OSError, ValueError) as err:
            print(f'{args.template}  {err}')
            status = 1
    for root in args.projects:
        try:
            pin = project_pin(root)
            if pin != target:
                detail = pin[1] if pin[0] == target[0] else f'{pin[0]}@{pin[1]}'
                raise ValueError(f'different: {detail}')
            data = installed(root.resolve(), target)
            if reference and data['catalog'] != reference['catalog']:
                raise ValueError('installed shared catalog differs from the template installation')
            print(f"{root}  matches; {data['shared']} shared formats, {data['family']} family scripts")
        except (OSError, ValueError) as err:
            print(f'{root}  {err}')
            status = 1
    return status


if __name__ == '__main__':
    if sys.argv[1:] == ['--inspect-install']:
        try:
            print(json.dumps(inspect_install(Path.cwd())))
        except Exception as exc:
            sys.exit(str(exc))
    else:
        sys.exit(main())
