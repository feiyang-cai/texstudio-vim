import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'diagnostics', Path(__file__).resolve().parents[1] / 'upstream-release-controller.py')
controller = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.pr = dict(number=24, draft=True, base=dict(ref='master'),
                       head=dict(ref='copilot/test', repo=dict(full_name=controller.repository),
                                 sha='a'*40),
                       body=f"<!-- upstream-release-sync:stable:4.9.10:{'b'*40}:{'c'*40} -->")

    @patch.dict(os.environ, CONTROLLER_ACTION='diagnose', UPSTREAM_RELEASE_PUBLICATION_ENABLED='true')
    def test_entrypoint_only_validates(self):
        with (patch.object(controller, 'list_all', return_value=[self.pr]),
              patch.object(controller, 'diagnose_inputs') as inputs,
              patch.object(controller, 'validate_sync_metadata') as validate,
              patch.object(controller, 'promote_candidate') as promote,
              patch.object(controller, 'api', return_value={'parents': []}) as api):
            controller.main()
            inputs.assert_called_once()
            validate.assert_called_once()
            validate.side_effect = RuntimeError('wrong parents')
            with self.assertRaisesRegex(RuntimeError, '24'):
                controller.main()
            promote.assert_not_called()
            self.assertEqual([call.args[0] for call in api.call_args_list], ['GET', 'GET'])

    def test_skip_external_heads_and_unmarked_prs(self):
        other = dict(self.pr, head=dict(ref='copilot/test', repo=None))
        with (patch.object(controller, 'list_all', return_value=[other, dict(self.pr, body=None)]),
              patch.object(controller, 'diagnose_inputs') as inputs):
            controller.diagnose_syncs()
            inputs.assert_not_called()

    def test_reject_stale_base_before_fetch(self):
        with patch.object(controller, 'api') as api:
            with self.assertRaisesRegex(RuntimeError, 'Stale'):
                controller.diagnose_inputs(controller.marker_from(self.pr['body']), {})
            api.assert_not_called()
