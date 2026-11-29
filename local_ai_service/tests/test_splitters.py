"""Leakage guards for all split strategies (synthetic data, no DB)."""
import unittest

import numpy as np
import pandas as pd

from lab import splitters


def panel(frequency="quarter", tickers=30, periods=24, seed=0):
    rng = np.random.default_rng(seed)
    freq = "QE" if frequency == "quarter" else "ME"
    cutoffs = pd.date_range("2018-03-31", periods=periods, freq=freq)
    horizon = pd.DateOffset(months=3)
    rows = []
    for c in cutoffs:
        for t in range(tickers):
            rows.append(dict(sample_id=f"T{t}:{c.date()}", ticker=f"T{t}", cutoff=c, target_end=c + horizon,
                             label_available_at=c + horizon, label_relative=int(rng.random() > .5),
                             actual_return=rng.normal()))
    return pd.DataFrame(rows)


class Guards(unittest.TestCase):
    def check_no_future(self, p, split):
        for origin, tr, te in splitters.folds(p, sorted(p.cutoff.unique()), split, "label_relative"):
            train = p.iloc[tr]
            self.assertTrue((train.label_available_at < origin).all())
            self.assertTrue((train.target_end < origin).all())
            self.assertTrue((p.iloc[te].cutoff == origin).all())

    def test_all_strategies_only_train_on_known_labels(self):
        for frequency in ("quarter", "month"):
            p = panel(frequency, periods=40)
            for split in (dict(strategy="walk_forward"),
                          dict(strategy="rolling_window", parameters=dict(window_months=12)),
                          dict(strategy="single_split", parameters=dict(split_date="2020-06-30"))):
                self.check_no_future(p, splitters.normalize(split, frequency))

    def test_monthly_default_embargo_is_one_month(self):
        p = panel("month", periods=30)
        split = splitters.normalize(dict(strategy="walk_forward"), "month")
        origin = pd.Timestamp("2019-12-31")
        train = p[splitters.train_mask(p, origin, split)]
        self.assertTrue((train.label_available_at < origin - pd.DateOffset(months=1)).all())

    def test_changing_unavailable_labels_does_not_change_training_rows(self):
        p = panel("quarter", periods=20)
        split = splitters.normalize(dict(strategy="walk_forward"), "quarter")
        origin = pd.Timestamp("2021-03-31")
        altered = p.copy()
        future = altered.label_available_at >= origin
        altered.loc[future, "label_relative"] = 1 - altered.loc[future, "label_relative"]
        a = p[splitters.train_mask(p, origin, split)]
        b = altered[splitters.train_mask(altered, origin, split)]
        pd.testing.assert_frame_equal(a, b)

    def test_rolling_window_drops_old_rows(self):
        p = panel("quarter", periods=24)
        split = splitters.normalize(dict(strategy="rolling_window", parameters=dict(window_months=12)), "quarter")
        origin = pd.Timestamp("2022-12-31")
        train = p[splitters.train_mask(p, origin, split)]
        self.assertGreaterEqual(train.cutoff.min(), origin - pd.DateOffset(months=12))

    def test_single_split_uses_one_fixed_training_set(self):
        p = panel("quarter", periods=24)
        split = splitters.normalize(dict(strategy="single_split", parameters=dict(split_date="2020-12-31")), "quarter")
        a = splitters.train_mask(p, pd.Timestamp("2021-06-30"), split)
        b = splitters.train_mask(p, pd.Timestamp("2022-12-31"), split)
        self.assertTrue(a.equals(b))
        self.assertIsNone(splitters.train_mask(p, pd.Timestamp("2020-09-30"), split))

    def test_rejects_unknown_parameters(self):
        with self.assertRaises(ValueError):
            splitters.normalize(dict(strategy="walk_forward", parameters=dict(test_size=2)), "quarter")
        with self.assertRaises(ValueError):
            splitters.normalize(dict(strategy="random_kfold"), "quarter")


if __name__ == "__main__":
    unittest.main()
