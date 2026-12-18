import http.client
import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from dashboard.docker_client import UnixHTTPConnection
from dashboard.settings import ActionSettings
from dashboard.storage import Store

ContainerVerb = Literal["start", "stop", "restart"]
EnvironmentVerb = Literal["start", "stop"]
CiVerb = Literal["rerun", "rerun-failed", "cancel"]
STOP_GRACE_SECONDS = 10
DOCKER_TIMEOUT_SECONDS = 25
GITHUB_TIMEOUT_SECONDS = 10
GITHUB_API = "https://api.github.com"
GITHUB_PATHS: dict[str, str] = {"rerun": "rerun", "rerun-failed": "rerun-failed-jobs", "cancel": "cancel"}

logger = logging.getLogger(__name__)


def repo_owner(repo: str) -> str:
    return repo.split("/")[0].lower()


class ActionFailed(Exception):
    pass


class Actions:
    def __init__(self, settings: ActionSettings, store: Store):
        self.containers = settings.containers
        self.environments = {environment.name: environment.containers for environment in settings.environments}
        self.jobs = {job.name: job for job in settings.jobs}
        self._jobs_dir = settings.jobs_dir
        self._socket = settings.docker_socket
        self._token_files = {owner.lower(): path for owner, path in settings.github_token_files.items()}
        self._store = store

    @property
    def ci_owners(self) -> list[str]:
        return list(self._token_files)

    def container(self, user: str, name: str, verb: ContainerVerb) -> None:
        self._audited(user, verb, name, lambda: _docker_post(self._socket, name, verb))

    def environment(self, user: str, name: str, verb: EnvironmentVerb) -> None:
        self._audited(user, f"{verb} environment", name, lambda: self._switch(self.environments[name], verb))

    def _switch(self, containers: list[str], verb: EnvironmentVerb) -> None:
        def switch_one(container: str) -> str | None:
            try:
                _docker_post(self._socket, container, verb)
            except ActionFailed as error:
                return f"{container}: {error}"
            return None

        # Stops run together, each can take the whole grace period. Starts follow the listed order, databases first.
        with ThreadPoolExecutor(len(containers) if verb == "stop" else 1) as pool:
            problems = list(filter(None, pool.map(switch_one, containers)))
        if problems:
            raise ActionFailed("; ".join(problems))

    def job(self, user: str, name: str) -> None:
        self._audited(user, "run job", name, lambda: self._request_job(name))

    def _request_job(self, name: str) -> None:
        """The host watches this folder and runs the job itself, so the container needs no rights on the host."""
        try:
            (self._jobs_dir / f"{name}.request").touch()
        except OSError as error:
            raise ActionFailed(f"the job folder cannot be written ({type(error).__name__})") from error

    def ci_run(self, user: str, repo: str, run_id: int, verb: CiVerb) -> None:
        token_file = self._token_files[repo_owner(repo)]
        self._audited(user, f"ci {verb}", f"{repo} run {run_id}", lambda: _github_post(token_file, repo, run_id, verb))

    def _audited(self, user: str, action: str, target: str, run: Callable[[], None]) -> None:
        entry = self._store.action_add(time.time(), user, action, target)
        result = "failed: unexpected error"
        try:
            run()
            result = "ok"
        except ActionFailed as error:
            result = f"failed: {error}"
            raise
        finally:
            self._store.action_finish(entry, result)
            logger.info("action %s on %s: %s", action, target, result)


def _docker_post(socket_path: Path, name: str, verb: ContainerVerb) -> None:
    grace = "" if verb == "start" else f"?t={STOP_GRACE_SECONDS}"
    connection = UnixHTTPConnection(socket_path, DOCKER_TIMEOUT_SECONDS)
    try:
        connection.request("POST", f"/containers/{quote(name, safe='')}/{verb}{grace}", headers={"Content-Length": "0"})
        response = connection.getresponse()
        body = response.read()
    except (OSError, http.client.HTTPException) as error:
        raise ActionFailed(f"Docker did not answer ({type(error).__name__})") from error
    finally:
        connection.close()
    # Docker answers 304 when the container is already in the requested state.
    if response.status not in (204, 304):
        raise ActionFailed(f"Docker answered {response.status}{_message(body)}")


def _github_post(token_file: Path, repo: str, run_id: int, verb: CiVerb) -> None:
    try:
        token = token_file.read_text().strip()
    except OSError as error:
        raise ActionFailed(f"the GitHub token file cannot be read ({type(error).__name__})") from error
    request = urllib.request.Request(
        f"{GITHUB_API}/repos/{quote(repo)}/actions/runs/{run_id}/{GITHUB_PATHS[verb]}",
        method="POST",
        data=b"",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "homelab-dashboard",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=GITHUB_TIMEOUT_SECONDS):
            pass
    except urllib.error.HTTPError as error:
        raise ActionFailed(f"GitHub answered {error.code}{_message(error.read())}") from error
    except OSError as error:
        raise ActionFailed(f"GitHub did not answer ({type(error).__name__})") from error


def _message(body: bytes) -> str:
    try:
        return f": {str(json.loads(body)['message'])[:200]}"
    except (ValueError, KeyError, TypeError):
        return ""
