"""Chronological training and prediction without overlap between training labels and later periods."""

from dataclasses import dataclass
from typing import Iterator, List, Mapping, Sequence, Tuple

import pandas as pd

from .features import input_names, label_name
from .regressors import FittedModel, ModelSpec, train

TRAINING_STEP = 5  # train on every fifth session; neighbouring days have nearly the same label
HISTORY_FOR_TRAINING = 400  # sessions needed before the first predicted year


@dataclass(frozen=True)
class Fold:
    """Train on ``training`` and predict ``prediction``; both are lists of sessions."""

    training: Sequence[pd.Timestamp]
    prediction: Sequence[pd.Timestamp]


def folds(days: Sequence[pd.Timestamp], years: Sequence[int], horizon: int) -> Iterator[Fold]:
    """Yield one fold per year, training on everything before it.

    The label of a day ends ``horizon + 1`` sessions later. Days whose label would
    end in or after the predicted year are left out of the training data.
    """
    days = sorted(days)
    for year in years:
        inside = [day for day in days if day.year == year]
        if not inside:
            raise ValueError(f"No data in {year}")
        usable = days.index(inside[0]) - (horizon + 1)
        if usable < HISTORY_FOR_TRAINING:
            raise ValueError(f"Too little data before {year}")
        yield Fold(days[:usable][::-TRAINING_STEP][::-1], inside)


def walk_forward(
    spec: ModelSpec, panel: pd.DataFrame, horizon: int, years: Sequence[int], data: Mapping[str, str]
) -> Tuple[pd.Series, List[FittedModel]]:
    """Return out-of-sample predictions for ``years`` and the model of each year."""
    level = panel.index.get_level_values("datetime")
    predictions, models = [], []
    for fold in folds(list(level.unique()), years, horizon):
        model = train(spec, panel[level.isin(fold.training)], label_name(horizon), input_names(panel), data)
        predictions.append(model.predict(panel[level.isin(fold.prediction)]))
        models.append(model)
    return pd.concat(predictions), models
