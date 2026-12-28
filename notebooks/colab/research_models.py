"""Research models for Google Colab only. The local application never imports this file.

Each class follows the interface of scikit-learn, so that the usual walk-forward
validation trains and tests it like every other model. Nothing here is saved:
export supports the four basic families only.
"""

import importlib.util
from typing import Any, Dict, List

import numpy as np
from qlib_bist.models.regressors import SEED, ModelSpec, register_family

# LightGBM is missing on purpose: CVE-2026-92786 had no fixed release on 2026-12-28. See docs/research/models.md.
CHANNELS = ("SEQ_RETURN", "SEQ_VOLUME")


def available() -> Dict[str, bool]:
    """Return which optional packages the machine has. Nothing is installed."""
    return {name: importlib.util.find_spec(name) is not None for name in ("xgboost", "torch")}


def _xgboost(**settings: Any) -> Any:
    from xgboost import XGBRegressor

    fixed = {"learning_rate": 0.05, "max_depth": 4, "subsample": 1.0, "tree_method": "hist", "random_state": SEED}
    return XGBRegressor(**{**fixed, **settings})


class SequenceRegressor:
    """LSTM, GRU or a small transformer on the last daily returns and volumes of each share.

    Inputs are the ``SEQ_*`` columns in the order of ``compact_panel``: return and volume of today, of yesterday, and
    so on. The number of passes over the data is fixed, because early stopping would need a further validation period.
    """

    def __init__(self, kind: str, width: int = 16, epochs: int = 3, batch: int = 1024, rate: float = 1e-3) -> None:
        self.kind, self.width, self.epochs, self.batch, self.rate = kind, width, epochs, batch, rate

    def _shape(self, inputs: np.ndarray) -> np.ndarray:
        steps = inputs.shape[1] // len(CHANNELS)
        ordered = inputs.reshape(len(inputs), steps, len(CHANNELS))[:, ::-1]  # oldest day first
        return np.ascontiguousarray(ordered, dtype="float32")

    def _network(self, torch: Any, steps: int) -> Any:
        nn, width, kind = torch.nn, self.width, self.kind

        class Network(nn.Module):
            def __init__(self) -> None:
                super().__init__()
                if kind == "transformer":
                    self.project = nn.Linear(len(CHANNELS), width)
                    self.position = nn.Parameter(torch.zeros(1, steps, width))
                    layer = nn.TransformerEncoderLayer(width, 2, 2 * width, dropout=0.1, batch_first=True)
                    self.body = nn.TransformerEncoder(layer, 1)
                else:
                    self.body = (nn.LSTM if kind == "lstm" else nn.GRU)(len(CHANNELS), width, batch_first=True)
                self.head = nn.Linear(width, 1)

            def forward(self, x: Any) -> Any:
                if kind == "transformer":
                    return self.head(self.body(self.project(x) + self.position).mean(dim=1)).squeeze(-1)
                return self.head(self.body(x)[0][:, -1]).squeeze(-1)

        return Network()

    def fit(self, inputs: np.ndarray, target: np.ndarray) -> "SequenceRegressor":
        import torch

        torch.manual_seed(SEED)
        torch.use_deterministic_algorithms(True, warn_only=True)
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        x = torch.from_numpy(self._shape(inputs))
        self.scale = float(np.std(target)) or 1.0
        y = torch.from_numpy((target / self.scale).astype("float32"))
        self.network = self._network(torch, x.shape[1]).to(self.device).train()
        optimiser = torch.optim.AdamW(self.network.parameters(), lr=self.rate, weight_decay=1e-2)
        order = torch.Generator().manual_seed(SEED)
        for _ in range(self.epochs):
            for rows in torch.randperm(len(x), generator=order).split(
                self.batch
            ):  # order within the training days only
                optimiser.zero_grad()
                loss = torch.nn.functional.mse_loss(self.network(x[rows].to(self.device)), y[rows].to(self.device))
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.network.parameters(), 1.0)
                optimiser.step()
        return self

    def predict(self, inputs: np.ndarray) -> np.ndarray:
        import torch

        self.network.train(False)
        with torch.no_grad():
            parts = [self.network(p.to(self.device)).cpu() for p in torch.from_numpy(self._shape(inputs)).split(8192)]
        return torch.cat(parts).numpy().astype("float64") * self.scale


class Ensemble:
    """Mean of the standardised predictions of several families. No weights are learnt."""

    def __init__(self, members: str) -> None:
        self.models = [ModelSpec(*_MEMBERS[name]).build() for name in members.split("+")]

    def fit(self, inputs: np.ndarray, target: np.ndarray) -> "Ensemble":
        self.spreads: List[float] = []
        for model in self.models:
            model.fit(inputs, target)
            self.spreads.append(float(np.std(model.predict(inputs))) or 1.0)
        self.scale = float(np.mean(self.spreads))
        return self

    def predict(self, inputs: np.ndarray) -> np.ndarray:
        parts = [model.predict(inputs) / spread for model, spread in zip(self.models, self.spreads)]
        return np.mean(parts, axis=0) * self.scale


_MEMBERS = {
    "ridge": ("ridge", (("alpha", 30_000.0),)),
    "forest": ("random_forest", (("min_samples_leaf", 300),)),
    "boosting": ("hist_gradient_boosting", (("max_iter", 50), ("min_samples_leaf", 300))),
}


def register() -> None:
    """Make the families available to ``ModelSpec``."""
    register_family("xgboost", _xgboost)
    register_family("ensemble", Ensemble)
    for kind in ("lstm", "gru", "transformer"):
        register_family(kind, lambda kind=kind, **settings: SequenceRegressor(kind, **settings))
