from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fgtools.workflow_status import inspect_install, main


class WorkflowStatus(unittest.TestCase):
    def test_reports_every_family_and_detects_a_split_or_missing_pin(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for family, revision in [('template', 'a'), ('current', 'a'), ('older', 'b'), ('split', 'a')]:
                repo = root / family
                repo.mkdir()
                for name in ('requirements.in', 'requirements.txt'):
                    ref = 'b' if family == 'split' and name == 'requirements.txt' else revision
                    (repo / name).write_text('fgtools @ git+https://github.com/fontgarden/fgtools@' + ref * 40 + '\n')
            args = ['--template', str(root / 'template'), str(root / 'current')]
            with patch('fgtools.workflow_status.installed', return_value={'shared': 9, 'family': 0, 'catalog': 'x'}), redirect_stdout(StringIO()) as log:
                self.assertEqual(main(args), 0)
                self.assertEqual(main(args + [str(root / family) for family in ('older', 'split', 'absent')]), 1)
            self.assertIn('current  matches', log.getvalue())
            self.assertIn('older  different: ' + 'b' * 40, log.getvalue())
            self.assertIn('split  requirements.in and requirements.txt have different', log.getvalue())
            self.assertIn('absent  missing requirements.in', log.getvalue())

    def test_matching_declaration_without_project_environment_is_reported(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            line = 'fgtools @ git+https://github.com/fontgarden/fgtools@' + 'a' * 40
            for name in ('requirements.in', 'requirements.txt'):
                (root / name).write_text(line)
            with redirect_stdout(StringIO()) as log:
                self.assertEqual(main(['--template', temp, temp]), 1)
            self.assertIn('no project environment', log.getvalue())

    def test_mismatched_catalog_is_reported_even_for_matching_revision(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '.venv').mkdir()
            line = 'fgtools @ git+https://github.com/fontgarden/fgtools@' + 'a' * 40
            for name in ('requirements.in', 'requirements.txt'):
                (root / name).write_text(line)
            with patch('fgtools.workflow_status.installed', side_effect=[{'catalog': 'a'}, {'catalog': 'b'}]), redirect_stdout(StringIO()) as log:
                self.assertEqual(main(['--template', temp, temp]), 1)
            self.assertIn('catalog differs from the template', log.getvalue())

    def test_editable_checkout_cannot_match_a_release_install(self):
        with patch('fgtools.workflow_status.distribution') as package:
            package.return_value.read_text.return_value = '{"url":"file:///tools","dir_info":{"editable":true}}'
            with self.assertRaisesRegex(ValueError, 'editable installation'):
                inspect_install(Path('.'))
