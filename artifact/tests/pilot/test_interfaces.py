import unittest
from typing import cast

from artifact.src.pilot.adapters.interface import ExecutionAdapter
from artifact.src.pilot.adapters.local_git import LocalGitAdapter
from artifact.src.pilot.adapters.swe_smith import SWEsmithAdapter
from artifact.src.pilot.drivers import protocol
from artifact.src.pilot.drivers.codex import CodexDriver, Settings as CodexSettings, patch_protocol
from artifact.src.pilot.drivers.interface import Driver
from artifact.src.pilot.drivers.ollama import OllamaDriver, Settings as OllamaSettings
from artifact.src.pilot.p0_types import AdapterConfig, SWEsmithAdapterConfig


class InterfaceTests(unittest.TestCase):
    def test_concrete_drivers_implement_shared_interface(self):
        codex = CodexDriver(CodexSettings("codex", "medium", 1000, 5))
        ollama = OllamaDriver(OllamaSettings("http://127.0.0.1:11434/api/generate", 0.2,
                                             1024, 256, 1000, "5m"))
        self.assertIsInstance(codex, Driver)
        self.assertIsInstance(ollama, Driver)
        self.assertIs(patch_protocol, protocol)

    def test_concrete_adapters_implement_shared_interface(self):
        local = LocalGitAdapter(cast(AdapterConfig, {}))
        swe_smith = SWEsmithAdapter(cast(SWEsmithAdapterConfig, {}))
        self.assertIsInstance(local, ExecutionAdapter)
        self.assertIsInstance(swe_smith, ExecutionAdapter)


if __name__ == "__main__":
    unittest.main()
