import math

import numpy as np
import pandas as pd
from stock_fundamental.fundamentals.metrics import _to_float


def test_to_float():
    assert _to_float(1.5) == 1.5
    assert _to_float("3.14") == 3.14
    assert _to_float(None) is np.nan
    assert _to_float("n/a") is np.nan


def test_to_float_pandas_nan():
    assert math.isnan(_to_float(pd.NA))
