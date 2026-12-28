import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import offline_plugin  # noqa: E402


def pytest_configure(config):
    if not config.pluginmanager.is_registered(offline_plugin):
        config.pluginmanager.register(offline_plugin, "offline_plugin")
