import pickle
import socket

import pandas as pd
import pytest
from offline_plugin import NetworkBlockedError

from qlib_bist.security import (
    UnsafeConfigError,
    UntrustedPathError,
    load_trusted_config,
    load_verified_pickle,
    require_loopback,
    resolve_inside,
    sha256_file,
)


class _Payload:
    """Creates a marker file if it is ever unpickled without restrictions."""

    def __init__(self, marker):
        self.marker = str(marker)

    def __reduce__(self):
        return open, (self.marker, "w")


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "127.8.8.8", "::1"])
def test_loopback_hosts_are_accepted(host):
    assert require_loopback(host) == host


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.5", "example.com", "localhost.example.com", ""])
def test_other_hosts_are_rejected(host):
    with pytest.raises(ValueError, match="loopback"):
        require_loopback(host)


def test_network_is_blocked_during_tests():
    with pytest.raises(NetworkBlockedError):
        socket.create_connection(("example.com", 80), timeout=1)
    with socket.socket() as client, pytest.raises(NetworkBlockedError):
        client.connect(("192.0.2.1", 80))


def test_paths_cannot_leave_the_root(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    assert resolve_inside("a/b.pkl", root) == root / "a" / "b.pkl"
    for path in ("../secret", tmp_path / "root-sibling", tmp_path):
        with pytest.raises(UntrustedPathError):
            resolve_inside(path, root)


def test_verified_pickle_round_trip(tmp_path):
    frame = pd.DataFrame({"close": [1.0, 2.0]})
    path = tmp_path / "frame.pkl"
    frame.to_pickle(path)
    loaded = load_verified_pickle("frame.pkl", root=tmp_path, sha256=sha256_file(path).upper())
    pd.testing.assert_frame_equal(loaded, frame)


def test_modified_pickle_is_rejected(tmp_path):
    path = tmp_path / "data.pkl"
    path.write_bytes(pickle.dumps([1]))
    digest = sha256_file(path)
    path.write_bytes(pickle.dumps([2]))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_verified_pickle(path, root=tmp_path, sha256=digest)


def test_malicious_pickle_does_not_run_even_with_a_matching_digest(tmp_path):
    marker, path = tmp_path / "marker", tmp_path / "bad.pkl"
    path.write_bytes(pickle.dumps(_Payload(marker)))
    with pytest.raises(pickle.UnpicklingError, match="Forbidden class"):
        load_verified_pickle(path, root=tmp_path, sha256=sha256_file(path))
    assert not marker.exists()


def _load(tmp_path, text):
    (tmp_path / "config.yaml").write_text(text, encoding="utf-8")
    return load_trusted_config("config.yaml", root=tmp_path)


def test_allowed_config_loads(tmp_path):
    config = _load(tmp_path, "task:\n  model:\n    class: LinearModel\n    module_path: qlib.contrib.model.linear\n")
    assert config["task"]["model"]["class"] == "LinearModel"


@pytest.mark.parametrize(
    "text",
    [
        "- a list",
        "sys: {path: [/tmp]}",
        "BASE_CONFIG_PATH: other.yaml",
        "model: {class: Popen, module_path: subprocess}",
        "model: {class: os.system}",
        "model: {func: os.system}",
        "model: {class: X, module_path: ./model.py}",
        "model: {class: X, module_path: null}",
        "model: {class: X, module_path: qlib_evil.model}",
        "model: {class: X, module_path: qlib.rl.trainer}",
        "model: {class: X, module_path: qlib.contrib.model.linear, trusted: true}",
        "handlers: [{nested: {class: X, module_path: subprocess}}]",
        "model: {class: DDGDA, module_path: qlib.contrib.rolling.ddgda}",
        "model: {class: run, module_path: qlib.cli.run}",
        "dataset: file:///tmp/dataset",
        "loader: {class: StaticDataLoader, module_path: qlib.data.dataset.loader, kwargs: {config: {feature: a.pkl}}}",
        "kwargs: {config: 'C:/data/a.H5'}",
    ],
)
def test_unsafe_configs_are_rejected(tmp_path, text):
    with pytest.raises(UnsafeConfigError):
        _load(tmp_path, text)


def test_yaml_python_tags_are_rejected(tmp_path):
    marker = tmp_path / "marker"
    with pytest.raises(Exception, match="python/object"):
        _load(tmp_path, f"x: !!python/object/apply:builtins.open ['{marker.as_posix()}', 'w']")
    assert not marker.exists()
