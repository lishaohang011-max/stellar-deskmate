import asyncio
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from deskmate.manager import check_bounded, logout


class AccountActions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = SimpleNamespace(codex="fake", profiles={"target": {"home": temp.name}})

    @patch("deskmate.manager.subprocess.run")
    def test_unknown_never_executes(self, run):
        with self.assertRaises(ValueError):
            logout(self.settings, "unknown")
        run.assert_not_called()

    @patch.dict(os.environ, {"CODEX_HOME":"other", "OPENAI_API_KEY":"dummy"})
    @patch("deskmate.manager.subprocess.run")
    def test_logout_only_selected_home(self, run):
        run.side_effect = [subprocess.CompletedProcess([], 0),
                           subprocess.CompletedProcess([], 1, b"", b"Not logged in\n")]
        self.assertTrue(logout(self.settings, "target"))
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [["fake", "logout"], ["fake", "login", "status"]])
        for call in run.call_args_list:
            env = call.kwargs["env"]
            self.assertEqual(env["CODEX_HOME"], self.settings.profiles["target"]["home"])
            self.assertNotIn("OPENAI_API_KEY", env)

    @patch("deskmate.manager.subprocess.run")
    def test_cannot_claim_unverified_logout(self, run):
        run.side_effect = [subprocess.CompletedProcess([], 0),
                           subprocess.CompletedProcess([], 1, b"", b"network error")]
        with self.assertRaises(ValueError):
            logout(self.settings, "target")

    def test_hundred_profiles_bounded_and_ordered(self):
        active = peak = 0
        async def check(settings, name):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            return name
        with patch("deskmate.manager.check_login", check):
            for count in (0, 1, 4, 10, 100):
                ids = list(range(count))
                self.assertEqual(asyncio.run(check_bounded(self.settings, ids)), ids)
        self.assertEqual(peak, 4)
