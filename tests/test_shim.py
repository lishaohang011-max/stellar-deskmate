import unittest
from deskmate.shim import serves_app_server


class ShimTests(unittest.TestCase):
    def test_native_startup_config_probe_is_not_a_streaming_server(self):
        self.assertFalse(serves_app_server(['-c','features.code_mode_host=true','app-server',
            '--analytics-default-enabled','--print-startup-config','--startup-client-info','{}']))

    def test_native_streaming_invocation_is_intercepted(self):
        self.assertTrue(serves_app_server(['-c','features.code_mode_host=true','app-server','--analytics-default-enabled']))

    def test_tools_and_non_server_subcommands_pass_through(self):
        for args in [['--version'],['exec','app-server'],['app-server','generate-json-schema','--out','x'],['app-server','--help']]:
            self.assertFalse(serves_app_server(args))
