"""Small, reproducible regression models from scikit-learn.

Fitted models are never pickled, because loading a pickle can run code. Training
again from the same data gives the same model in seconds, and ``portable`` can
write a model as plain numbers. ``FittedModel.version`` identifies it.
"""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Tuple

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import LinearRegression, Ridge

SEED = 0
_TAIL = 0.01  # inputs and labels are limited to these quantiles of the training data


_EXTRA_FAMILIES: Dict[str, Callable[..., Any]] = {}


def register_family(name: str, build: Callable[..., Any]) -> None:
    """Add a research model from outside this package, for example from a Colab notebook.

    ``build(**settings)`` must return an object with ``fit(inputs, target)`` and
    ``predict(inputs)``. It is trained and validated exactly like the built-in ones.
    """
    if name in ("linear", "ridge", "random_forest", "hist_gradient_boosting"):
        raise ValueError(f"{name!r} is a built-in family")
    _EXTRA_FAMILIES[name] = build


@dataclass(frozen=True)
class ModelSpec:
    """A model family with its settings."""

    family: str
    settings: Tuple[Tuple[str, Any], ...] = ()

    @property
    def name(self) -> str:
        return self.family + "".join(f" {key}={value}" for key, value in self.settings)

    def build(self) -> Any:
        settings = dict(self.settings)
        if self.family == "linear":
            return LinearRegression(**settings)
        if self.family == "ridge":
            return Ridge(**settings)
        if self.family == "random_forest":
            return RandomForestRegressor(
                n_estimators=200, max_features=0.2, max_samples=0.5, random_state=SEED, n_jobs=8, **settings
            )
        if self.family == "hist_gradient_boosting":
            # Early stopping would hold out random rows, which lie between the training days.
            return HistGradientBoostingRegressor(
                early_stopping=False, learning_rate=0.05, max_leaf_nodes=15, random_state=SEED, **settings
            )
        if self.family in _EXTRA_FAMILIES:
            return _EXTRA_FAMILIES[self.family](**settings)
        raise ValueError(f"Unknown model family {self.family!r}")


# Chosen before any result was seen: strong regularisation, because the signal is weak.
CANDIDATES: Tuple[ModelSpec, ...] = (
    ModelSpec("linear"),
    ModelSpec("ridge", (("alpha", 1_000.0),)),
    ModelSpec("ridge", (("alpha", 30_000.0),)),
    ModelSpec("random_forest", (("min_samples_leaf", 50),)),
    ModelSpec("random_forest", (("min_samples_leaf", 300),)),
    ModelSpec("hist_gradient_boosting", (("max_iter", 50), ("min_samples_leaf", 300))),
    ModelSpec("hist_gradient_boosting", (("max_iter", 200), ("min_samples_leaf", 300))),
)


@dataclass
class Preprocessor:
    """Limit outliers, fill gaps with the median and standardise, all learnt from the training data only."""

    state: Dict[str, np.ndarray] = field(default_factory=dict)

    def fit(self, inputs: np.ndarray) -> "Preprocessor":
        if np.isnan(inputs).all(axis=0).any():
            raise ValueError("An input has no values in the training data")
        low, median, high = np.nanquantile(inputs, (_TAIL, 0.5, 1 - _TAIL), axis=0)
        filled = np.where(np.isnan(inputs), median, np.clip(inputs, low, high)).astype("float64")
        spread = filled.std(axis=0)
        spread = np.where(spread > 1e-9 * (1 + np.abs(median)), spread, np.inf)  # constant inputs become 0
        self.state = {"low": low, "median": median, "high": high, "mean": filled.mean(axis=0), "spread": spread}
        return self

    def transform(self, inputs: np.ndarray) -> np.ndarray:
        s = self.state
        filled = np.where(np.isnan(inputs), s["median"], np.clip(inputs, s["low"], s["high"]))
        return (filled - s["mean"]) / s["spread"]


def excess(labels: pd.Series) -> pd.Series:
    """Return the label minus the mean of all shares on the same day. Models learn to rank, not to time the market."""
    return labels - labels.groupby(level="datetime").transform("mean")


@dataclass(frozen=True)
class FittedModel:
    """A trained model with everything needed to repeat it."""

    spec: ModelSpec
    inputs: List[str]
    preprocessor: Preprocessor
    estimator: Any
    version: str
    trained_until: pd.Timestamp  # last day whose label was used

    def predict(self, panel: pd.DataFrame) -> pd.Series:
        """Return the predicted return in excess of the average share."""
        table = self.preprocessor.transform(panel[self.inputs].to_numpy())
        return pd.Series(self.estimator.predict(table), index=panel.index, name="prediction")

    def explain(self, panel: pd.DataFrame, top: int = 3) -> pd.Series:
        """Return, for each row, the inputs whose replacement by the training average changes the prediction most.

        This describes the model, not the market. Related inputs share an effect, so single values understate it.
        """
        table = self.preprocessor.transform(panel[self.inputs].to_numpy())
        base = self.estimator.predict(table)
        effects = np.empty_like(table)
        for column in range(table.shape[1]):
            changed = table.copy()
            changed[:, column] = 0.0
            effects[:, column] = base - self.estimator.predict(changed)
        strongest = np.argsort(-np.abs(effects), axis=1, kind="stable")[:, :top]
        texts = [
            "; ".join(f"{self.inputs[c]} {effects[row, c]:+.3%}" for c in columns)
            for row, columns in enumerate(strongest)
        ]
        return pd.Series(texts, index=panel.index)


def train(spec: ModelSpec, panel: pd.DataFrame, label: str, inputs: List[str], data: Mapping[str, str]) -> FittedModel:
    """Fit ``spec`` on ``panel``. ``data`` identifies the source, for example the digest of the snapshot."""
    target = excess(panel[label].astype("float64")).dropna()
    rows = panel.loc[target.index, inputs].to_numpy()
    target = target.clip(*target.quantile([_TAIL, 1 - _TAIL]))
    preprocessor = Preprocessor().fit(rows)
    estimator = spec.build().fit(preprocessor.transform(rows), target.to_numpy())
    if spec.family == "random_forest":
        # Threads add up the trees in varying order, which changes the last digits of a prediction.
        estimator.set_params(n_jobs=1)
    days = target.index.get_level_values("datetime")
    identity = {
        "model": spec.name,
        "label": label,
        "inputs": inputs,
        "days": [str(days.min().date()), str(days.max().date()), len(target)],
        "data": dict(data),
        "libraries": [sklearn.__version__, np.__version__],
    }
    version = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:12]
    return FittedModel(spec, inputs, preprocessor, estimator, f"{spec.family}-{version}", days.max())
