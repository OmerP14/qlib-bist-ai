"""Model files that contain numbers only.

A fitted model is written as one JSON document: coefficients or tree tables, the
preprocessing and a description. Reading it cannot run code, unlike pickle,
joblib or ONNX with custom operators, and every value is checked before use.
Predictions are computed here with NumPy, so a model trained with another version
of scikit-learn, for example on Google Colab, gives the same results.

The digest is not stored in the file, because someone who can change the file
could change it too. Compare it with the one shown where the model was trained.
"""

import hashlib
import hmac
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

import numpy as np
import pandas as pd

from qlib_bist.security.paths import PathLike

from .regressors import FittedModel, ModelSpec, Preprocessor

FORMAT = "qlib-bist-model-1"
MAX_FILE_BYTES = 128 * 1024**2
_MAX_INPUTS, _MAX_TREES, _MAX_NODES = 2_000, 5_000, 2_000_000
_VERSION = re.compile(r"[a-z_]{1,40}-[0-9a-f]{12}")
_NAME = re.compile(r"[A-Za-z0-9_]{1,60}")
_STATE = ("low", "median", "high", "mean", "spread")
_KEYS = {"format", "version", "spec", "inputs", "preprocessor", "estimator", "trained_until", "description"}
_DESCRIPTION = {"market": str, "horizon": int, "is_synthetic": bool, "data": str, "libraries": dict}


class ModelFileError(ValueError):
    """A model file is damaged, altered or not in the expected form."""


@dataclass(frozen=True)
class LinearScorer:
    """Linear and ridge regression."""

    coefficients: np.ndarray
    intercept: float

    def predict(self, table: np.ndarray) -> np.ndarray:
        return table @ self.coefficients + self.intercept


@dataclass(frozen=True)
class TreeScorer:
    """Sum or mean of regression trees. ``left`` is -1 in a leaf."""

    trees: Tuple[Mapping[str, np.ndarray], ...]
    baseline: float
    divisor: float
    single_precision: bool  # random forests compare 32-bit inputs with 64-bit thresholds

    def predict(self, table: np.ndarray) -> np.ndarray:
        inputs = table.astype("float32") if self.single_precision else table
        rows, total = np.arange(len(table)), np.full(len(table), self.baseline)
        for tree in self.trees:
            node = np.zeros(len(table), dtype=np.int64)
            inner = tree["left"][node] >= 0
            while inner.any():  # children always have higher numbers, so this ends
                at, where = node[inner], rows[inner]
                goes_left = inputs[where, tree["feature"][at]] <= tree["threshold"][at]
                node[inner] = np.where(goes_left, tree["left"][at], tree["right"][at])
                inner = tree["left"][node] >= 0
            total += tree["value"][node]
        return total / self.divisor


def _estimator_content(model: FittedModel) -> Dict[str, Any]:
    estimator, family = model.estimator, model.spec.family
    if isinstance(estimator, LinearScorer) or family in ("linear", "ridge"):
        if isinstance(estimator, LinearScorer):
            return {
                "kind": "linear",
                "coefficients": estimator.coefficients.tolist(),
                "intercept": estimator.intercept,
            }
        return {
            "kind": "linear",
            "coefficients": estimator.coef_.tolist(),
            "intercept": float(estimator.intercept_),
        }
    trees: List[Dict[str, List[Any]]] = []
    if isinstance(estimator, TreeScorer):
        trees = [{key: values.tolist() for key, values in tree.items()} for tree in estimator.trees]
        baseline, divisor, single = estimator.baseline, estimator.divisor, estimator.single_precision
    elif family == "random_forest":
        for member in estimator.estimators_:
            tree, leaf = member.tree_, member.tree_.children_left < 0
            trees.append(
                {
                    "left": tree.children_left.tolist(),
                    "right": tree.children_right.tolist(),
                    "feature": np.where(leaf, 0, tree.feature).tolist(),
                    "threshold": np.where(leaf, 0.0, tree.threshold).tolist(),
                    "value": tree.value[:, 0, 0].tolist(),
                }
            )
        baseline, divisor, single = 0.0, float(len(trees)), True
    elif family == "hist_gradient_boosting":
        for (predictor,) in estimator._predictors:
            nodes = predictor.nodes
            leaf = nodes["is_leaf"].astype(bool)
            if nodes["is_categorical"].any():
                raise ModelFileError("Categorical splits cannot be exported")
            trees.append(
                {
                    "left": np.where(leaf, -1, nodes["left"].astype("int64")).tolist(),
                    "right": np.where(leaf, -1, nodes["right"].astype("int64")).tolist(),
                    "feature": np.where(leaf, 0, nodes["feature_idx"].astype("int64")).tolist(),
                    "threshold": np.where(leaf, 0.0, nodes["num_threshold"]).tolist(),
                    "value": nodes["value"].tolist(),
                }
            )
        baseline, divisor, single = float(np.ravel(estimator._baseline_prediction)[0]), 1.0, False
    else:
        raise ModelFileError(f"Models of the family {family!r} cannot be exported as plain numbers")
    return {"kind": "trees", "trees": trees, "baseline": baseline, "divisor": divisor, "single_precision": single}


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ModelFileError(problem)


def _numbers(values: Any, length: int, what: str, *, whole: bool = False) -> np.ndarray:
    _require(isinstance(values, list) and len(values) == length, f"{what}: expected {length} values")
    kinds = (int,) if whole else (int, float)
    _require(all(type(value) in kinds for value in values), f"{what}: only numbers are allowed")
    try:
        result = np.array(values, dtype="int64" if whole else "float64")
    except OverflowError as error:
        raise ModelFileError(f"{what}: number out of range") from error
    _require(bool(np.isfinite(result).all()), f"{what}: values must be finite")
    return result


def _scorer(content: Any, width: int) -> Any:
    _require(isinstance(content, dict), "estimator: wrong form")
    if content.get("kind") == "linear":
        _require(set(content) == {"kind", "coefficients", "intercept"}, "estimator: unexpected entries")
        coefficients = _numbers(content["coefficients"], width, "coefficients")
        return LinearScorer(coefficients, float(_numbers([content["intercept"]], 1, "intercept")[0]))
    _require(content.get("kind") == "trees", "estimator: unknown kind")
    names = {"kind", "trees", "baseline", "divisor", "single_precision"}
    _require(set(content) == names and type(content["single_precision"]) is bool, "estimator: unexpected entries")
    stored = content["trees"]
    _require(isinstance(stored, list) and 0 < len(stored) <= _MAX_TREES, "estimator: wrong number of trees")
    trees, count = [], 0
    for tree in stored:
        _require(isinstance(tree, dict) and isinstance(tree.get("left"), list), "tree: wrong form")
        _require(set(tree) == {"left", "right", "feature", "threshold", "value"}, "tree: unexpected entries")
        size = len(tree["left"])
        count += size
        _require(0 < size and count <= _MAX_NODES, "tree: wrong number of nodes")
        checked = {name: _numbers(tree[name], size, name, whole=True) for name in ("left", "right", "feature")}
        checked.update({name: _numbers(tree[name], size, name) for name in ("threshold", "value")})
        left, right, own = checked["left"], checked["right"], np.arange(size)
        leaf = (left == -1) & (right == -1)
        inner = (left > own) & (right > own) & (left < size) & (right < size)
        _require(bool((leaf | inner).all()), "tree: nodes must point forwards")
        _require(bool(((checked["feature"] >= 0) & (checked["feature"] < width)).all()), "tree: unknown input")
        trees.append(checked)
    baseline, divisor = _numbers([content["baseline"], content["divisor"]], 2, "baseline and divisor")
    _require(divisor > 0, "divisor: must be positive")
    return TreeScorer(tuple(trees), float(baseline), float(divisor), content["single_precision"])


def _parse(data: bytes) -> Tuple[FittedModel, Dict[str, Any]]:
    def refuse(name: str) -> None:
        raise ModelFileError(f"{name} is not allowed")

    try:
        content = json.loads(data.decode("utf-8"), parse_constant=refuse)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise ModelFileError("The file is not valid JSON") from error
    _require(isinstance(content, dict) and set(content) == _KEYS, "Unexpected or missing entries")
    _require(content["format"] == FORMAT, "Unsupported format")
    version, inputs, spec = content["version"], content["inputs"], content["spec"]
    _require(isinstance(version, str) and bool(_VERSION.fullmatch(version)), "Invalid version")
    _require(isinstance(inputs, list) and 0 < len(inputs) <= _MAX_INPUTS, "Invalid inputs")
    _require(all(isinstance(name, str) and _NAME.fullmatch(name) for name in inputs), "Invalid name of an input")
    _require(len(set(inputs)) == len(inputs) and not any(n.startswith("label_") for n in inputs), "Invalid inputs")
    _require(isinstance(spec, dict) and set(spec) == {"family", "settings"}, "Invalid spec")
    _require(isinstance(spec["family"], str) and version.rsplit("-", 1)[0] == spec["family"], "Invalid family")
    _require(
        isinstance(spec["settings"], dict) and all(type(v) in (int, float, bool) for v in spec["settings"].values()),
        "Invalid settings",
    )
    state = content["preprocessor"]
    _require(isinstance(state, dict) and set(state) == set(_STATE), "Invalid preprocessor")
    preprocessor = Preprocessor({name: _numbers(state[name], len(inputs), name) for name in _STATE})
    spread = preprocessor.state["spread"]
    _require(bool((spread >= 0).all()), "spread: must not be negative")
    preprocessor.state["spread"] = np.where(spread == 0, np.inf, spread)  # 0 marks an input that never changed
    description = content["description"]
    _require(isinstance(description, dict) and set(description) == set(_DESCRIPTION), "Invalid description")
    for name, kind in _DESCRIPTION.items():
        _require(type(description[name]) is kind, f"description.{name}: wrong type")
    _require(description["horizon"] > 0, "description.horizon: must be positive")
    try:
        until = pd.Timestamp(content["trained_until"])
    except (TypeError, ValueError) as error:
        raise ModelFileError("Invalid trained_until") from error
    _require(isinstance(content["trained_until"], str) and until is not pd.NaT, "Invalid trained_until")
    estimator = _scorer(content["estimator"], len(inputs))
    model = FittedModel(
        ModelSpec(spec["family"], tuple(spec["settings"].items())), inputs, preprocessor, estimator, version, until
    )
    return model, description


def export_model(
    model: FittedModel,
    path: PathLike,
    *,
    market: str,
    horizon: int,
    is_synthetic: bool,
    data: str,
    libraries: Mapping[str, str],
    sample: pd.DataFrame,
) -> str:
    """Write ``model`` to a new file and return its SHA-256.

    ``data`` names the training data, for example the digest of its snapshot. The
    file is only written if reading it back gives the same predictions for ``sample``.
    """
    state = {name: values.tolist() for name, values in model.preprocessor.state.items()}
    state["spread"] = [0.0 if math.isinf(value) else value for value in state["spread"]]
    content = {
        "format": FORMAT,
        "version": model.version,
        "spec": {"family": model.spec.family, "settings": dict(model.spec.settings)},
        "inputs": list(model.inputs),
        "preprocessor": state,
        "estimator": _estimator_content(model),
        "trained_until": str(model.trained_until.date()),
        "description": {
            "market": market,
            "horizon": horizon,
            "is_synthetic": is_synthetic,
            "data": data,
            "libraries": dict(libraries),
        },
    }
    encoded = json.dumps(content, allow_nan=False, separators=(",", ":")).encode("utf-8")
    copy, _ = _parse(encoded)
    if not np.allclose(copy.predict(sample), model.predict(sample), rtol=1e-9, atol=1e-12):
        raise ModelFileError("The exported model predicts something else; nothing was written")
    with Path(path).open("xb") as stream:
        stream.write(encoded)
    return hashlib.sha256(encoded).hexdigest()


def import_model(path: PathLike, *, sha256: str, known_inputs: Sequence[str]) -> Tuple[FittedModel, Dict[str, Any]]:
    """Read a model file whose digest was obtained separately. Return the model and its description.

    The description is what the file claims. Nothing in it makes a model validated;
    see ``governance``.
    """
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    _require(len(data) <= MAX_FILE_BYTES, "The file is too large")
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest().encode(), sha256.strip().lower().encode()):
        raise ModelFileError(f"SHA-256 mismatch for {str(path)!r}; refusing to load it")
    model, description = _parse(data)
    unknown = set(model.inputs) - set(known_inputs)
    _require(not unknown, f"The model needs inputs that are not available here: {sorted(unknown)[:5]}")
    return model, description
