"""Variance inflation factors computed with an intercept in each auxiliary regression.

Migrated from fix-batch1 ``scripts/mrp_core/statistics.py`` (S1-09). The numeric
behaviour is unchanged: the auxiliary regression of every predictor on the other
predictors keeps an intercept, and the intercept term itself is never reported.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor


def variance_inflation_factors(
    frame: pd.DataFrame, predictors: list[str]
) -> list[dict[str, Any]]:
    """Compute VIF with an intercept in each auxiliary regression.

    A VIF is 1 / (1 - R^2_j) from regressing predictor j on the other predictors
    and an intercept. Omitting the intercept when predictors have nonzero means
    produces severely inflated diagnostics that do not match the fitted model.
    """
    if len(predictors) <= 1:
        return []
    design = sm.add_constant(frame[predictors].astype(float), has_constant="add")
    matrix = design.to_numpy(float)
    return [
        {
            "term": name,
            "vif": float(variance_inflation_factor(matrix, index + 1)),
        }
        for index, name in enumerate(predictors)
    ]