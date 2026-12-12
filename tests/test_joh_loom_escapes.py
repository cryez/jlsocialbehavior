import unittest

import numpy as np
import pandas as pd

from functions import joh_loom_helpers as loom


class LoomEscapePercentageTests(unittest.TestCase):
    def trials(self, experiment="exp1", animal_id=1, pre=None, post=None):
        return pd.DataFrame({
            "experiment": experiment, "animal_id": animal_id, "genotype": "f2",
            "trial": np.arange(5),
            "fish_mean_pre_loom_linear_velocity_mm_s": [1.] * 5 if pre is None else pre,
            "fish_max_linear_velocity_mm_s": [0., 2., 2.01, 3., 1.] if post is None else post,
        })

    def test_strict_trial_threshold_before_fish_aggregation(self):
        trials = self.trials(pre=[1., 10., 1., 1., 1.], post=[0., 20., 2.01, 3., 1.])
        original = trials.copy(deep=True)
        row = loom.summarize_loom_escape_percentages(trials).iloc[0]
        self.assertEqual(row["n_escapes"], 2)
        self.assertEqual(row["escape_percentage"], 40.)
        # The ratio of mean speeds would be below 2 for this fish.
        pd.testing.assert_frame_equal(trials, original)

    def test_all_or_no_escapes(self):
        trials = pd.concat([
            self.trials(animal_id=1, post=[3.] * 5),
            self.trials(animal_id=2, post=[2.] * 5),
        ])
        result = loom.summarize_loom_escape_percentages(trials)
        self.assertEqual(result["escape_percentage"].tolist(), [100., 0.])

    def test_invalid_speed_excludes_fish_without_counting_invalid_as_failure(self):
        for pre, post in [(0., 3.), (-1., 3.), (np.nan, 3.), (np.inf, 3.),
                          (1., np.nan), (1., np.inf), (1., -1.)]:
            with self.subTest(pre=pre, post=post):
                row = loom.summarize_loom_escape_percentages(
                    self.trials(pre=[pre, 1., 1., 1., 1.], post=[post, 3., 3., 3., 3.])
                ).iloc[0]
                self.assertEqual(row["n_valid_trials"], 4)
                self.assertEqual(row["n_escapes"], 4)
                self.assertTrue(pd.isna(row["escape_percentage"]))

    def test_incomplete_or_extra_series_have_no_percentage(self):
        trials = self.trials()
        for frame in [trials.iloc[:4], pd.concat([trials, trials.iloc[:1].assign(trial=5)])]:
            self.assertTrue(loom.summarize_loom_escape_percentages(frame)["escape_percentage"].isna().all())

    def test_same_animal_id_in_different_experiments_is_separate(self):
        trials = pd.concat([self.trials(), self.trials(experiment="exp2", post=[3.] * 5)])
        result = loom.summarize_loom_escape_percentages(trials)
        self.assertEqual(result["escape_percentage"].tolist(), [40., 100.])

    def test_duplicate_trial_rejected(self):
        trials = self.trials()
        with self.assertRaisesRegex(ValueError, "one row"):
            loom.summarize_loom_escape_percentages(pd.concat([trials, trials.iloc[:1]]))

    def test_empty_input_and_missing_genotype(self):
        self.assertTrue(loom.summarize_loom_escape_percentages(self.trials().iloc[:0]).empty)
        result = loom.summarize_loom_escape_percentages(self.trials().assign(genotype=np.nan))
        self.assertEqual(result.loc[0, "escape_percentage"], 40.)


if __name__ == "__main__":
    unittest.main()
