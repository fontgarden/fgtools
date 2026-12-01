from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fgtools.workflow_status import main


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
            with redirect_stdout(StringIO()) as log:
                self.assertEqual(main(args), 0)
                self.assertEqual(main(args + [str(root / family) for family in ('older', 'split', 'absent')]), 1)
            self.assertIn('current  matches', log.getvalue())
            self.assertIn('older  different: ' + 'b' * 40, log.getvalue())
            self.assertIn('split  requirements.in and requirements.txt have different', log.getvalue())
            self.assertIn('absent  missing requirements.in', log.getvalue())
