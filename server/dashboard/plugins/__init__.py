from dashboard.plugins.base import CardSpec, Plugin
from dashboard.plugins.containers import ContainersPlugin
from dashboard.plugins.server import ServerPlugin
from dashboard.settings import Settings


def _build_containers(settings: Settings) -> ContainersPlugin:
    if settings.docker_socket is None:
        raise ValueError("plugin containers requires docker_socket in the settings")
    return ContainersPlugin(settings.docker_socket, settings.cgroup_root, settings.proc_root)


def build_plugins(settings: Settings) -> list[Plugin]:
    builders = {
        "containers": lambda: _build_containers(settings),
        "server": lambda: ServerPlugin(settings.proc_root, settings.sys_root, settings.disk_root),
    }
    plugins = []
    for name in settings.plugins:
        if name not in builders:
            raise ValueError(f"unknown plugin: {name}")
        plugins.append(builders[name]())
    return plugins


__all__ = ["CardSpec", "ContainersPlugin", "Plugin", "ServerPlugin", "build_plugins"]
