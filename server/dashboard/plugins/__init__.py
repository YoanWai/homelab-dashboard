from dashboard.plugins.base import CardSpec, Plugin
from dashboard.plugins.containers import ContainersPlugin
from dashboard.plugins.exec_plugin import ExecPlugin
from dashboard.plugins.server import ServerPlugin
from dashboard.settings import Settings
from dashboard.storage import Store


def _build_containers(settings: Settings, store: Store | None) -> ContainersPlugin:
    if settings.docker_socket is None:
        raise ValueError("plugin containers requires docker_socket in the settings")
    return ContainersPlugin(
        settings.docker_socket,
        settings.cgroup_root,
        settings.proc_root,
        store=store,
        port_label=settings.containers_port_label,
        descriptions_file=settings.container_descriptions_file,
    )


def build_plugins(settings: Settings, store: Store | None = None) -> list[Plugin]:
    builders = {
        "containers": lambda: _build_containers(settings, store),
        "server": lambda: ServerPlugin(settings.proc_root, settings.sys_root, settings.disk_root),
    }
    plugins = []
    for name in settings.plugins:
        if name not in builders:
            raise ValueError(f"unknown plugin: {name}")
        plugins.append(builders[name]())
    plugins.extend(ExecPlugin(spec) for spec in settings.exec_plugins)
    return plugins


__all__ = ["CardSpec", "ContainersPlugin", "ExecPlugin", "Plugin", "ServerPlugin", "build_plugins"]
