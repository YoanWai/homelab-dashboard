from dashboard.plugins.base import CardSpec, Plugin
from dashboard.plugins.server import ServerPlugin
from dashboard.settings import Settings


def build_plugins(settings: Settings) -> list[Plugin]:
    builders = {
        "server": lambda: ServerPlugin(settings.proc_root, settings.sys_root, settings.disk_root),
    }
    plugins = []
    for name in settings.plugins:
        if name not in builders:
            raise ValueError(f"unknown plugin: {name}")
        plugins.append(builders[name]())
    return plugins


__all__ = ["CardSpec", "Plugin", "ServerPlugin", "build_plugins"]
