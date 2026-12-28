"""Experiment tracking on a local SQLite database.

Qlib's recorder copies ``git diff``, ``git status``, the command line and some
environment variables into every run, and can load artifacts with unrestricted
pickle. The classes here remove both behaviours without changing Qlib.
"""

import re
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from mlflow.exceptions import MlflowException
from qlib.config import C
from qlib.workflow.exp import MLflowExperiment
from qlib.workflow.expm import ExpAlreadyExistError, MLflowExpManager
from qlib.workflow.recorder import MLflowRecorder

from .paths import REPOSITORY_ROOT

_SECRET_NAME = re.compile(
    r"(?:^|[^a-z])(?:password|passwd|pwd|secret|token|credentials?|api[_-]?key|private[_-]?key)(?:$|[^a-z])",
    re.IGNORECASE,
)
_URL_WITH_PASSWORD = re.compile(r"://[^/\s:@]*:[^/\s@]+@")


class SensitiveValueError(ValueError):
    """Something that looks like a credential was about to be recorded."""


def _reject_secrets(values: Dict[str, Any]) -> None:
    # A safety net for mistakes: it recognises names and URLs, not every secret.
    for name, value in values.items():
        if _SECRET_NAME.search(name) or _URL_WITH_PASSWORD.search(str(value)):
            raise SensitiveValueError(f"{name!r} looks like a credential and was not recorded")


class LocalRecorder(MLflowRecorder):
    """Recorder that stores no local source, command line or environment, and never unpickles freely."""

    def start_run(self) -> Any:
        run = super().start_run()
        self.set_tags(**C["bist_run_tags"])  # which data the run used, and whether it is synthetic
        return run

    def _log_uncommitted_code(self) -> None:
        """Record which commit ran and whether the tree was modified, but not the changes themselves."""
        try:
            commit, status = (
                subprocess.run(
                    ["git", *arguments], cwd=REPOSITORY_ROOT, capture_output=True, text=True, check=True
                ).stdout.strip()
                for arguments in (["rev-parse", "HEAD"], ["status", "--porcelain"])
            )
        except (OSError, subprocess.CalledProcessError):
            return  # Not a Git checkout.
        self.set_tags(git_commit=commit, git_modified=str(bool(status)))

    def log_params(self, **kwargs: Any) -> None:
        kept = {k: v for k, v in kwargs.items() if k != "cmd-sys.argv" and not k.startswith("_QLIB_")}
        _reject_secrets(kept)
        super().log_params(**kept)

    def set_tags(self, **kwargs: Any) -> None:
        _reject_secrets(kwargs)
        super().set_tags(**kwargs)

    def load_object(self, name: str, unpickler: Any = None, *, trusted: bool = False) -> Any:
        if trusted or unpickler is not None:
            raise ValueError("Unrestricted artifact loading is disabled in Qlib BIST AI")
        return super().load_object(name)


def _as_local(instance: Any, local_class: type) -> Any:
    # Qlib names its own classes when it reads runs back. The local classes add
    # no state, so switching the class is equivalent to constructing them.
    instance.__class__ = local_class
    return instance


class LocalExperiment(MLflowExperiment):
    """Experiment whose recorders are always ``LocalRecorder``."""

    def create_recorder(self, recorder_name: Optional[str] = None) -> LocalRecorder:
        return _as_local(super().create_recorder(recorder_name), LocalRecorder)

    def _get_recorder(self, recorder_id: Optional[str] = None, recorder_name: Optional[str] = None) -> LocalRecorder:
        return _as_local(super()._get_recorder(recorder_id, recorder_name), LocalRecorder)

    def list_recorders(self, *args: Any, **kwargs: Any) -> Any:
        recorders = super().list_recorders(*args, **kwargs)
        for recorder in recorders.values() if isinstance(recorders, dict) else recorders:
            _as_local(recorder, LocalRecorder)
        return recorders


class LocalExpManager(MLflowExpManager):
    """Store runs in SQLite and artifacts in one explicit directory.

    MLflow has deprecated the file store that Qlib defaults to. With SQLite,
    MLflow would put artifacts in ``./mlruns`` of whatever the working directory
    is, so the location is passed explicitly when an experiment is created.
    """

    def __init__(self, uri: str, default_exp_name: Optional[str], artifact_root: str):
        if not uri.startswith("sqlite:///"):
            raise ValueError("LocalExpManager only supports local SQLite tracking databases")
        super().__init__(uri, default_exp_name)
        self._artifact_root = Path(artifact_root).resolve()

    def create_exp(self, experiment_name: Optional[str] = None) -> LocalExperiment:
        assert experiment_name is not None
        try:
            experiment_id = self.client.create_experiment(
                experiment_name, artifact_location=self._artifact_root.as_uri()
            )
        except MlflowException as error:
            if error.error_code == "RESOURCE_ALREADY_EXISTS":
                raise ExpAlreadyExistError() from error
            raise
        return LocalExperiment(experiment_id, experiment_name, self.uri)

    def _get_exp(self, experiment_id: Optional[str] = None, experiment_name: Optional[str] = None) -> LocalExperiment:
        return _as_local(super()._get_exp(experiment_id, experiment_name), LocalExperiment)

    def list_experiments(self) -> Dict[str, LocalExperiment]:
        return {name: _as_local(exp, LocalExperiment) for name, exp in super().list_experiments().items()}
