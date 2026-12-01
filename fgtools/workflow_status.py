"""Compare the fgtools Git pins of font projects with a template checkout."""
import argparse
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
    for root in args.projects:
        try:
            pin = project_pin(root)
            if pin == target:
                print(f'{root}  matches')
                continue
            detail = pin[1] if pin[0] == target[0] else f'{pin[0]}@{pin[1]}'
            print(f'{root}  different: {detail}')
        except (OSError, ValueError) as err:
            print(f'{root}  {err}')
        status = 1
    return status
