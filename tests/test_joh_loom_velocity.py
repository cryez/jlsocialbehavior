import json
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from functions import joh_loom_helpers as loom


class LoomSlidingVelocityTests(unittest.TestCase):
    def tables(self, x=None, y=None, **settings):
        if x is None:
            x = np.arange(301, dtype=float)
        animals = pd.DataFrame({
            "animal_01_x": x,
            "animal_01_y": np.zeros(len(x)) if y is None else y,
            "animal_01_orientation": np.zeros(len(x)),
        })
        trials = pd.DataFrame([{
            "trial": 0, "condition_trial": 1, "block": 0,
            "block_start_frame": 0, "block_end_frame": len(x) - 1,
            "episode": "CLsemi020R", "side": "R", "loom_max_size": 20,
        }])
        arguments = dict(n_animals=1, pre_window_frames=60, window_frames=120)
        arguments.update(settings)
        return loom._trial_max_velocity_tables(animals, trials, **arguments)

    def test_default_windows_and_constant_speed_conversion(self):
        # 3/4/5 tracking units per frame -> 37.5 mm/s at 30 fps and 4 units/mm.
        frame = np.arange(301, dtype=float)
        with mock.patch.object(loom.np, "hypot", wraps=np.hypot) as hypot:
            summary, fish = self.tables(x=3 * frame, y=4 * frame)
        self.assertEqual([call.args[0].shape for call in hypot.call_args_list], [(10, 1), (4, 1)])
        self.assertEqual(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 37.5)
        self.assertEqual(fish.loc[0, "fish_max_linear_velocity_mm_s"], 37.5)
        self.assertEqual(summary.loc[0, "trial_median_max_linear_velocity_mm_s"], 37.5)

    def test_first_and_last_pre_windows_contribute(self):
        for endpoint in (90, 150):
            with self.subTest(endpoint=endpoint):
                x = np.zeros(301)
                x[endpoint] = 40
                _, fish = self.tables(x=x)
                self.assertEqual(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 2.5)

    def test_first_and_last_post_windows_contribute(self):
        for endpoint in (150, 270):
            with self.subTest(endpoint=endpoint):
                x = np.zeros(301)
                x[endpoint] = 40
                _, fish = self.tables(x=x)
                self.assertEqual(fish.loc[0, "fish_max_linear_velocity_mm_s"], 10)

    def test_sliding_windows_detect_a_burst_missed_by_fixed_bins(self):
        x = np.zeros(301)
        x[170:180] = 40
        _, sliding = self.tables(x=x)
        _, fixed = self.tables(x=x, step_frames=30)
        self.assertEqual(sliding.loc[0, "fish_max_linear_velocity_mm_s"], 10)
        self.assertEqual(fixed.loc[0, "fish_max_linear_velocity_mm_s"], 0)

    def test_pre_onset_burst_and_crossing_windows_cannot_determine_post_maximum(self):
        x = np.zeros(301)
        x[140:150] = 400
        _, fish = self.tables(x=x)
        self.assertEqual(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 25)
        self.assertEqual(fish.loc[0, "fish_max_linear_velocity_mm_s"], 0)

    def test_window_size_and_both_durations_change_results_independently(self):
        x = np.zeros(301)
        x[90] = 40
        x[270] = 40
        _, default = self.tables(x=x)
        _, short_pre = self.tables(x=x, pre_window_frames=30)
        _, short_post = self.tables(x=x, window_frames=60)
        _, short_window = self.tables(x=x, window_size_frames=15)
        self.assertEqual(default.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 2.5)
        self.assertEqual(short_pre.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 0)
        self.assertEqual(default.loc[0, "fish_max_linear_velocity_mm_s"], 10)
        self.assertEqual(short_post.loc[0, "fish_max_linear_velocity_mm_s"], 0)
        self.assertEqual(short_window.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 4)

    def test_nondivisible_durations_keep_only_regular_full_windows(self):
        frame = np.arange(301, dtype=float)
        _, fish = self.tables(x=frame ** 2, pre_window_frames=65, window_frames=125)
        # Pre starts 85,95,105,115; post starts 150,...,240. No appended 245 start.
        self.assertEqual(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 1725)
        self.assertEqual(fish.loc[0, "fish_max_linear_velocity_mm_s"], 3825)

    def test_missing_windows_are_ignored_and_missing_fish_remain_nan(self):
        for missing in (np.nan, np.inf):
            with self.subTest(missing=missing):
                x = np.arange(301, dtype=float)
                x[90] = missing
                x[180] = missing
                _, fish = self.tables(x=x)
                self.assertEqual(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"], 7.5)
                self.assertEqual(fish.loc[0, "fish_max_linear_velocity_mm_s"], 7.5)
                x[150:] = missing
                summary, fish = self.tables(x=x)
                self.assertTrue(np.isnan(fish.loc[0, "fish_max_linear_velocity_mm_s"]))
                self.assertTrue(np.isnan(summary.loc[0, "trial_median_max_linear_velocity_mm_s"]))
                self.assertEqual(summary.loc[0, "n_fish"], 0)
        summary, fish = self.tables(x=np.full(301, np.nan))
        self.assertTrue(np.isnan(fish.loc[0, "fish_mean_pre_loom_linear_velocity_mm_s"]))
        self.assertEqual(summary.loc[0, "n_fish"], 0)

    def test_full_configured_range_must_fit_even_when_last_grid_window_ends_earlier(self):
        for arguments in (
            {"x": np.arange(270, dtype=float)},
            {"x": np.arange(271, dtype=float), "window_frames": 125},
            {"onset_in_block": 50},
        ):
            with self.subTest(arguments=arguments):
                summary, fish = self.tables(**arguments)
                self.assertTrue(summary.empty)
                self.assertTrue(fish.empty)

    def test_invalid_frame_and_conversion_settings_are_rejected(self):
        for name, invalid_values in {
            "window_size_frames": [0, -1, 30.5, True, 121],
            "step_frames": [0, -1, 10.5, True],
            "pre_window_frames": [0, -1, 29, 60.5],
            "window_frames": [0, -1, 29, 120.5],
            "fps": [0, -1, np.nan, np.inf],
            "units_per_mm": [0, -1, np.nan, np.inf],
        }.items():
            for value in invalid_values:
                with self.subTest(setting=name, value=value), self.assertRaises(ValueError):
                    self.tables(**{name: value})

    def test_editable_seconds_convert_without_silent_truncation(self):
        self.assertEqual(loom.velocity_duration_frames(2.0, 30), 60)
        self.assertEqual(loom.velocity_duration_frames(4.0, 30), 120)
        self.assertEqual(loom.velocity_duration_frames(0.1, 30), 3)
        self.assertEqual(loom.velocity_duration_frames(1 / 3, 30), 10)
        for duration in (0, -1, 0.01, 1e-12, np.nan, np.inf):
            with self.subTest(duration=duration), self.assertRaises(ValueError):
                loom.velocity_duration_frames(duration, 30)
        for fps in (0, -1, np.nan, np.inf):
            with self.subTest(fps=fps), self.assertRaises(ValueError):
                loom.velocity_duration_frames(2, fps)

    def test_public_summary_uses_the_sliding_calculation(self):
        x = np.zeros(301)
        x[170:180] = 40
        with mock.patch.object(loom, "_trial_max_velocity_tables", wraps=loom._trial_max_velocity_tables) as tables:
            self.tables(x=x)
        animals, trials = tables.call_args.args
        summary = loom.trial_max_velocity_summary(animals, trials, n_animals=1)
        self.assertEqual(summary.loc[0, "trial_median_max_linear_velocity_mm_s"], 10)

    def test_each_control_and_old_schema_invalidates_cached_metrics(self):
        arguments = dict(
            txt_path=Path(__file__), n_animals=1, animal_ids=[1], animal_genotypes=["hi"],
            onset_in_block=150, pre_frames=50, post_frames=99,
            baseline_frames=(100, 140), response_frames=(149, 180),
            velocity_frame_start=0, velocity_frame_end=300, velocity_step_frames=30,
            fps=30, units_per_mm=4.0, max_velocity_window_frames=120,
            pre_velocity_window_frames=60, max_velocity_step_frames=10,
            max_velocity_window_size_frames=30,
        )
        expected = loom._loom_cache_settings(**arguments)
        path = mock.Mock()
        path.open = mock.mock_open(read_data=json.dumps(expected))
        self.assertTrue(loom._cache_settings_match(path, expected))
        path.open = mock.mock_open(read_data=json.dumps({**expected, "schema_version": 8}))
        self.assertFalse(loom._cache_settings_match(path, expected))
        for control in (
            "max_velocity_window_frames", "pre_velocity_window_frames",
            "max_velocity_step_frames", "max_velocity_window_size_frames",
        ):
            with self.subTest(control=control):
                changed = loom._loom_cache_settings(**{**arguments, control: arguments[control] + 10})
                path.open = mock.mock_open(read_data=json.dumps(expected))
                self.assertFalse(loom._cache_settings_match(path, changed))

    def test_custom_settings_apply_to_sided_and_unsided_extraction(self):
        frame = np.arange(1600, dtype=float)
        animals = pd.DataFrame({
            "animal_01_x": frame ** 2, "animal_01_y": np.zeros(1600),
            "animal_01_orientation": np.zeros(1600),
            "stim_x_embedded": np.zeros(1600), "stim_y_embedded": np.zeros(1600),
            "stim_size_embedded": np.zeros(1600), "episode_embedded": "CLsemi030",
        })
        animals.loc[150:170, "stim_size_embedded"] = 30
        animals.loc[450:470, "stim_size_embedded"] = 30
        animals.loc[800:, "episode_embedded"] = "CLsemi020R"
        row = pd.Series({"experiment": "synthetic", "txt_path": "synthetic.txt",
                         "animal_ids": [101], "animal_genotypes": {101: "hi"}})
        with mock.patch.object(loom, "load_animal_file", return_value=animals):
            tables = loom._process_loom_experiment(
                row, onset_in_block=150, pre_frames=50, post_frames=99,
                baseline_frames=(100, 140), response_frames=(149, 180),
                velocity_frame_start=0, velocity_frame_end=300, velocity_step_frames=30,
                fps=30, units_per_mm=4.0, max_velocity_window_frames=100,
                pre_velocity_window_frames=50, max_velocity_step_frames=7,
                max_velocity_window_size_frames=20,
            )
        for table_name, onsets in (
            ("fish_trial_max_velocity", [950]),
            ("unsided_fish_trial_max_velocity", [150, 450]),
        ):
            fish = tables[table_name]
            self.assertEqual(fish["fixed_loom_onset_frame"].tolist(), onsets)
            self.assertEqual(fish["animal_id"].tolist(), [101] * len(onsets))
            self.assertEqual(fish["genotype"].tolist(), ["hi"] * len(onsets))
            np.testing.assert_allclose(fish["fish_max_linear_velocity_mm_s"],
                                       (2 * np.asarray(onsets) + 174) * 7.5)
            np.testing.assert_allclose(fish["fish_mean_pre_loom_linear_velocity_mm_s"],
                                       (2 * np.asarray(onsets) - 52) * 7.5)
        # The existing fish-average consumer retains one row per experiment/fish.
        unsided = tables["unsided_fish_trial_max_velocity"]
        fish_means = unsided.groupby(["experiment", "animal_id", "genotype"])[
            ["fish_mean_pre_loom_linear_velocity_mm_s", "fish_max_linear_velocity_mm_s"]
        ].mean()
        self.assertEqual(len(fish_means), 1)
        self.assertAlmostEqual(
            fish_means.iloc[0]["fish_max_linear_velocity_mm_s"]
            / fish_means.iloc[0]["fish_mean_pre_loom_linear_velocity_mm_s"],
            774 / 548,
        )
        self.assertEqual(tables["trial_velocity"]["epFrame"].unique().tolist(), list(range(30, 301, 30)))

    def test_notebook_settings_reach_collection_for_each_editable_control(self):
        root = Path(__file__).resolve().parents[1]
        for notebook in ("Analyses/Selection/LoomAnalysisCR.ipynb", "Analyses/QTLmapping/LoomAnalysis_QTL.ipynb"):
            cells = json.loads((root / notebook).read_text(encoding="utf-8"))["cells"]
            settings = next("".join(c["source"]) for c in cells if "VELOCITY_WINDOW_SIZE_FRAMES =" in "".join(c["source"]))
            settings = settings[settings.index("FPS = 30"):]
            settings = settings.split("# Print the resolved paths")[0]
            collection = next("".join(c["source"]) for c in cells if "collect_or_load_loom_analysis_data(" in "".join(c["source"])).split("# Apply independent duration filters")[0]
            for control, value, argument, expected in (
                (None, None, "pre_velocity_window_frames", 60),
                ("VELOCITY_WINDOW_SIZE_FRAMES", 20, "max_velocity_window_size_frames", 20),
                ("VELOCITY_SLIDE_STEP_FRAMES", 5, "max_velocity_step_frames", 5),
                ("VELOCITY_PRE_ONSET_SECONDS", 3.0, "pre_velocity_window_frames", 90),
                ("VELOCITY_POST_ONSET_SECONDS", 5.0, "max_velocity_window_frames", 150),
            ):
                with self.subTest(notebook=notebook, control=control):
                    env = {"loom": loom, "experiments": pd.DataFrame(), "PROCESSING_DIR": root}
                    env.update(FORCE_REPROCESS_RAW_DATA=False, LEGACY_ONSET_IN_BLOCK=150,
                               PRE_FRAMES=50, POST_FRAMES=99, BASELINE_FRAMES=(100, 140),
                               RESPONSE_FRAMES=(149, 180), VELOCITY_FRAME_START=0,
                               VELOCITY_FRAME_END=300, VELOCITY_STEP_FRAMES=30)
                    edited = settings if control is None else "\n".join(
                        f"{control} = {value!r}" if line.startswith(control + " =") else line
                        for line in settings.splitlines()
                    )
                    exec(edited, env)
                    with mock.patch.object(loom, "collect_or_load_loom_analysis_data", return_value={}) as collect:
                        exec(collection, env)
                    self.assertEqual(collect.call_args.kwargs[argument], expected)
                    self.assertEqual(collect.call_args.kwargs["velocity_step_frames"], 30)


if __name__ == "__main__":
    unittest.main()
