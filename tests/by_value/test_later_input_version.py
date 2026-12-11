"""By value: the input document check, with a later input version stood in for."""

import unittest
from unittest import mock

from shuttle.core import decisions as core
from shuttle.core import fixed
from shuttle.core.drivers import command, table

from by_value import test_document as documents


class ALaterInputVersion(unittest.TestCase):
    def test_a_driver_added_after_the_documents_version_is_unknown_to_it(self):
        """A later version stood in for: one more driver, added in input version 4."""
        with (
            mock.patch.object(fixed, "INPUT_VERSION", 4),
            mock.patch.object(fixed, "EXECUTOR_ADDED_IN", {"throwaway": 4}, create=True),
            mock.patch.dict(table.DRIVERS, {"throwaway": command}),
        ):
            for version in (2, 3):
                with self.subTest(version):
                    got = core.validate_document(documents.naming("command", version))
                    self.assertIsNone(got["refusal"], got["problem"])
                    got = core.validate_document(documents.naming("throwaway", version))
                    self.assertEqual(got["refusal"], documents.at_input_check("unknown_executor"))
                    self.assertIn("throwaway", got["problem"])
                    self.assertIn("4", got["problem"])
            got = core.validate_document(documents.naming("throwaway", 4))
            self.assertIsNone(got["refusal"], got["problem"])


if __name__ == "__main__":
    unittest.main()
