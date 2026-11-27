import tempfile
import unittest
from pathlib import Path

from matplotlib import pyplot as plt
import numpy as np
import pandas as pd

from functions.technical_trajectory_qc import (
    TechnicalTrajectoryAccumulator,
    add_technical_qc_flags,
    collect_qtl_technical_qc,
    collect_qtl_tail_technical_qc,
    analyze_trajectory_file_cached,
    analyze_trajectory_file_windows,
    analyze_trajectory_file_windows_cached,
    plot_jump_size_quantiles_by_experiment,
    plot_pooled_jump_size_distributions,
    plot_qtl_tail_technical_qc,
    plot_si_with_technical_flags,
    plot_technical_qc_distributions,
    summarize_qtl_tail_deterioration,
    summarize_qtl_tail_technical_qc,
    tail_frame_windows,
    tail_technical_cache_path,
    technical_cache_path,
)


class TechnicalTrajectoryQCTests(unittest.TestCase):
    def make_accumulator(self, requested_frames, max_jump=20.0):
        return TechnicalTrajectoryAccumulator(
            n_fish=1,
            centres_px=np.array([0.0]),
            px_per_mm=1.0,
            dish_radius_mm=50.0,
            max_jump_mm_per_frame=max_jump,
            requested_frames=requested_frames,
        )

    def test_all_valid_and_strict_jump_boundary(self):
        accumulator = self.make_accumulator(requested_frames=3)
        accumulator.start_segment()
        accumulator.add_chunk(
            np.array([[[0.0, 0.0]], [[20.0, 0.0]], [[40.1, 0.0]]])
        )

        result = accumulator.result()

        self.assertEqual(result.missing_position_count.tolist(), [0])
        self.assertEqual(result.outside_dish_count.tolist(), [0])
        self.assertEqual(result.implausible_jump_count.tolist(), [1])
        self.assertAlmostEqual(result.implausible_jump_fraction[0], 1 / 3)

    def test_missing_short_read_outside_and_overlapping_jump(self):
        accumulator = self.make_accumulator(requested_frames=6)
        accumulator.start_segment()
        accumulator.add_chunk(
            np.array(
                [
                    [[0.0, 0.0]],
                    [[np.nan, 0.0]],
                    [[60.0, 0.0]],
                    [[0.0, 0.0]],
                ]
            )
        )

        result = accumulator.result()

        self.assertEqual(result.observed_frames, 4)
        self.assertEqual(result.missing_position_count.tolist(), [3])
        self.assertEqual(result.outside_dish_count.tolist(), [1])
        self.assertEqual(result.implausible_jump_count.tolist(), [1])
        self.assertAlmostEqual(result.missing_position_fraction[0], 0.5)
        self.assertAlmostEqual(result.outside_dish_fraction[0], 1 / 6)
        self.assertAlmostEqual(result.implausible_jump_fraction[0], 1 / 6)

    def test_chunk_boundary_is_compared_but_segment_boundary_is_not(self):
        continuous = self.make_accumulator(requested_frames=2)
        continuous.start_segment()
        continuous.add_chunk(np.array([[[0.0, 0.0]]]))
        continuous.add_chunk(np.array([[[21.0, 0.0]]]))

        separated = self.make_accumulator(requested_frames=2)
        separated.start_segment()
        separated.add_chunk(np.array([[[0.0, 0.0]]]))
        separated.start_segment()
        separated.add_chunk(np.array([[[21.0, 0.0]]]))

        self.assertEqual(continuous.result().implausible_jump_count.tolist(), [1])
        self.assertEqual(separated.result().implausible_jump_count.tolist(), [0])

    def test_missing_frame_is_not_bridged_for_jump_detection(self):
        accumulator = self.make_accumulator(requested_frames=3)
        accumulator.start_segment()
        accumulator.add_chunk(
            np.array([[[0.0, 0.0]], [[np.nan, np.nan]], [[40.0, 0.0]]])
        )

        self.assertEqual(accumulator.result().implausible_jump_count.tolist(), [0])

    def test_jump_size_summary_accumulates_chunk_boundaries_and_quantiles(self):
        accumulator = TechnicalTrajectoryAccumulator(
            n_fish=1,
            centres_px=np.array([0.0]),
            px_per_mm=1.0,
            dish_radius_mm=50.0,
            max_jump_mm_per_frame=5.0,
            requested_frames=5,
            jump_size_bin_edges_mm=np.array([0.5, 2.0, 5.0, 20.0]),
        )
        accumulator.start_segment()
        accumulator.add_chunk(
            np.array([[[0.0, 0.0]], [[0.0, 0.0]], [[1.0, 0.0]]])
        )
        accumulator.add_chunk(np.array([[[3.0, 0.0]], [[13.0, 0.0]]]))

        result = accumulator.result()

        self.assertEqual(result.implausible_jump_count.tolist(), [1])
        self.assertAlmostEqual(result.implausible_jump_fraction[0], 1 / 5)
        self.assertIsNotNone(result.jump_size_summary)
        summary = result.jump_size_summary
        self.assertEqual(summary.nonzero_jump_count.tolist(), [3])
        self.assertEqual(summary.histogram_counts.tolist(), [[1, 1, 1]])
        self.assertEqual(summary.histogram_underflow_count.tolist(), [0])
        self.assertEqual(summary.histogram_overflow_count.tolist(), [0])
        self.assertAlmostEqual(summary.median_mm_per_frame[0], 2.0)
        self.assertAlmostEqual(summary.p999_mm_per_frame[0], 9.984)

    def test_jump_size_summary_does_not_bridge_missing_or_segment_boundaries(self):
        accumulator = TechnicalTrajectoryAccumulator(
            n_fish=1,
            centres_px=np.array([0.0]),
            px_per_mm=1.0,
            dish_radius_mm=50.0,
            max_jump_mm_per_frame=5.0,
            requested_frames=4,
            jump_size_bin_edges_mm=np.array([0.5, 2.0, 20.0]),
        )
        accumulator.start_segment()
        accumulator.add_chunk(np.array([[[0.0, 0.0]], [[np.nan, 0.0]]]))
        accumulator.start_segment()
        accumulator.add_chunk(np.array([[[20.0, 0.0]], [[21.0, 0.0]]]))

        summary = accumulator.result().jump_size_summary

        self.assertEqual(summary.nonzero_jump_count.tolist(), [1])
        self.assertEqual(summary.histogram_counts.tolist(), [[1, 0]])

    def test_all_zero_distances_are_excluded_from_jump_size_summary(self):
        accumulator = TechnicalTrajectoryAccumulator(
            n_fish=1,
            centres_px=np.array([0.0]),
            px_per_mm=1.0,
            dish_radius_mm=50.0,
            max_jump_mm_per_frame=5.0,
            requested_frames=3,
            jump_size_bin_edges_mm=np.array([0.1, 1.0, 10.0]),
        )
        accumulator.start_segment()
        accumulator.add_chunk(np.zeros((3, 1, 2), dtype=float))

        result = accumulator.result()
        summary = result.jump_size_summary

        self.assertEqual(result.implausible_jump_fraction.tolist(), [0.0])
        self.assertEqual(summary.nonzero_jump_count.tolist(), [0])
        self.assertEqual(summary.histogram_counts.tolist(), [[0, 0]])
        self.assertEqual(summary.histogram_underflow_count.tolist(), [0])
        self.assertTrue(np.isnan(summary.median_mm_per_frame[0]))
        self.assertTrue(np.isnan(summary.p999_mm_per_frame[0]))

    def test_fraction_flag_is_strictly_greater_than_threshold(self):
        threshold = 0.001
        qc_table = pd.DataFrame(
            {
                "experiment_key": [1, 1, 1],
                "QTLID": ["below", "equal", "above"],
            }
        )
        technical_results = pd.DataFrame(
            {
                "experiment_key": [1, 1, 1],
                "QTLID": ["below", "equal", "above"],
                "test_fraction": [
                    np.nextafter(threshold, -np.inf),
                    threshold,
                    np.nextafter(threshold, np.inf),
                ],
            }
        )

        flagged = add_technical_qc_flags(
            qc_table,
            technical_results,
            {"test": {"column": "test_fraction", "label": "Test fraction"}},
            threshold,
        )

        self.assertEqual(
            flagged["test_technical_flag"].tolist(),
            [False, False, True],
        )

    def test_active_metrics_control_aggregate_flags_missingness_and_reasons(self):
        qc_table = pd.DataFrame(
            {
                "experiment_key": [1, 1, 1, 1],
                "QTLID": [
                    "active",
                    "secondary",
                    "inactive-missing",
                    "active-missing",
                ],
            }
        )
        technical_results = pd.DataFrame(
            {
                "experiment_key": [1, 1, 1, 1],
                "QTLID": [
                    "active",
                    "secondary",
                    "inactive-missing",
                    "active-missing",
                ],
                "active_fraction": [0.2, 0.0, 0.0, np.nan],
                "secondary_fraction": [0.0, 0.2, np.nan, 0.0],
            }
        )
        metrics = {
            "active": {"column": "active_fraction", "label": "Active fraction"},
            "secondary": {
                "column": "secondary_fraction",
                "label": "Secondary fraction",
            },
        }

        flagged = add_technical_qc_flags(
            qc_table,
            technical_results,
            metrics,
            threshold=0.1,
            active_metric_names=["active"],
        )

        self.assertEqual(
            flagged["active_technical_flag"].tolist(),
            [True, False, False, False],
        )
        self.assertEqual(
            flagged["secondary_technical_flag"].tolist(),
            [False, True, False, False],
        )
        self.assertEqual(
            flagged["technical_qc_flag"].tolist(),
            [True, False, False, False],
        )
        self.assertEqual(
            flagged["technical_qc_missing_flag"].tolist(),
            [False, False, False, True],
        )
        self.assertEqual(
            flagged["technical_qc_reasons"].tolist(),
            ["Active fraction > threshold", "", "", ""],
        )

        default_flagged = add_technical_qc_flags(
            qc_table,
            technical_results,
            metrics,
            threshold=0.1,
        )
        self.assertEqual(
            default_flagged["technical_qc_flag"].tolist(),
            [True, True, False, False],
        )
        self.assertEqual(
            default_flagged["technical_qc_missing_flag"].tolist(),
            [False, False, True, True],
        )

    def test_active_metric_selection_validation(self):
        qc_table = pd.DataFrame({"experiment_key": [1], "QTLID": ["fish"]})
        technical_results = pd.DataFrame(
            {"experiment_key": [1], "QTLID": ["fish"], "test_fraction": [0.0]}
        )
        metrics = {"test": {"column": "test_fraction", "label": "Test"}}

        invalid_selections = ([], ["test", "test"], ["unknown"], [1])
        for selection in invalid_selections:
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                add_technical_qc_flags(
                    qc_table,
                    technical_results,
                    metrics,
                    threshold=0.1,
                    active_metric_names=selection,
                )

    def test_distribution_plot_labels_inactive_metrics_as_diagnostic(self):
        data = pd.DataFrame(
            {
                "experiment_label": ["experiment-a", "experiment-a"],
                "active_fraction": [0.0, 0.2],
                "secondary_fraction": [0.05, 0.15],
            }
        )
        metrics = {
            "active": {
                "column": "active_fraction",
                "label": "Active fraction",
                "color": "#B2182B",
            },
            "secondary": {
                "column": "secondary_fraction",
                "label": "Secondary fraction",
                "color": "#762A83",
            },
        }

        def add_plot_positions(frame, order):
            positioned = frame.copy()
            positioned["_plot_x"] = np.linspace(-0.1, 0.1, len(positioned))
            return positioned

        figure, axes = plot_technical_qc_distributions(
            data=data,
            metric_definitions=metrics,
            threshold=0.1,
            experiment_order=lambda frame: ["experiment-a"],
            add_plot_positions=add_plot_positions,
            summary_color="#202020",
            figure_dpi=72,
            active_metric_names=["active"],
        )
        try:
            figure.canvas.draw()
            self.assertEqual(axes[0].get_title(), "")
            self.assertEqual(
                axes[1].get_title(),
                "Secondary diagnostic; not used for active technical QC",
            )
        finally:
            plt.close(figure)

    def test_si_plot_uses_only_technical_qc_flags(self):
        data = pd.DataFrame(
            {
                "experiment_label": ["experiment-a"] * 4,
                "si": [-1.5, -0.2, 0.3, 1.5],
                "missing_position_technical_flag": [True, False, False, False],
                "outside_dish_technical_flag": [False, True, False, False],
                "implausible_jump_technical_flag": [False, False, False, True],
                "technical_qc_flag": [True, True, False, True],
            }
        )
        technical_metrics = {
            "missing_position": {
                "label": "Missing-position fraction",
                "color": "#B2182B",
                "marker": "X",
                "marker_size": 150,
                "abbreviation": "missing",
            },
            "outside_dish": {
                "label": "Outside-dish fraction",
                "color": "#EF8A62",
                "marker": "P",
                "marker_size": 170,
                "abbreviation": "outside",
            },
            "implausible_jump": {
                "label": "Implausible-jump fraction",
                "color": "#762A83",
                "marker": "*",
                "marker_size": 205,
                "abbreviation": "jump",
            },
        }

        def add_plot_positions(frame, order):
            positioned = frame.copy()
            positioned["_plot_x"] = np.linspace(-0.12, 0.12, len(positioned))
            return positioned

        figure, axis = plot_si_with_technical_flags(
            data=data,
            technical_metrics=technical_metrics,
            experiment_order=lambda frame: ["experiment-a"],
            add_plot_positions=add_plot_positions,
            unflagged_color="#808080",
            summary_color="#202020",
            figure_dpi=72,
            figure_height=5,
            final_si_y_limits=(-1, 1),
        )
        try:
            figure.canvas.draw()
            self.assertEqual(
                axis.get_title(),
                "Shoaling index with full-frame technical QC flags",
            )
            self.assertEqual(
                [text.get_text() for text in axis.get_legend().get_texts()],
                [
                    "all fish",
                    "Missing-position fraction (technical)",
                    "Outside-dish fraction (technical)",
                    "Implausible-jump fraction (technical)",
                ],
            )
            annotations = "\n".join(text.get_text() for text in axis.texts)
            self.assertIn("tech=3", annotations)
            self.assertIn("missing=1", annotations)
            self.assertIn("outside=1", annotations)
            self.assertIn("jump=1", annotations)
            self.assertIn("Hidden below: 1 points (1 technical-QC flagged)", annotations)
            self.assertIn("Hidden above: 1 points (1 technical-QC flagged)", annotations)
            self.assertNotIn("qc=", annotations.casefold())
            self.assertNotIn("review", annotations.casefold())
        finally:
            plt.close(figure)

    def test_cache_round_trip_and_jump_setting_key(self):
        repository_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            temp_dir = Path(temp_dir)
            trajectory_path = temp_dir / "trajectory.npy"
            np.save(
                trajectory_path,
                np.array([[[0.0, 0.0]], [[5.0, 0.0]], [[30.0, 0.0]]]),
            )
            arguments = {
                "cache_dir": temp_dir / "cache",
                "use_cache": True,
                "trajectory_path": trajectory_path,
                "segments": ((0, 3),),
                "n_fish": 1,
                "fps": 30,
                "centres_px": np.array([0.0]),
                "px_per_mm": 1.0,
                "dish_radius_mm": 50.0,
                "max_jump_mm_per_frame": 20.0,
                "jump_size_bin_edges_mm": np.array([0.5, 2.0, 20.0]),
                "chunk_frames": 1,
            }

            calculated, cache_path, was_cached = analyze_trajectory_file_cached(**arguments)
            loaded, loaded_path, loaded_from_cache = analyze_trajectory_file_cached(**arguments)
            alternate_path, _ = technical_cache_path(
                cache_dir=arguments["cache_dir"],
                trajectory_path=trajectory_path,
                segments=arguments["segments"],
                n_fish=1,
                fps=30,
                centres_px=np.array([0.0]),
                px_per_mm=1.0,
                dish_radius_mm=50.0,
                max_jump_mm_per_frame=35.0,
            )
            alternate_edges_path, _ = technical_cache_path(
                cache_dir=arguments["cache_dir"],
                trajectory_path=trajectory_path,
                segments=arguments["segments"],
                n_fish=1,
                fps=30,
                centres_px=np.array([0.0]),
                px_per_mm=1.0,
                dish_radius_mm=50.0,
                max_jump_mm_per_frame=20.0,
                jump_size_bin_edges_mm=np.array([0.25, 1.0, 20.0]),
            )

            self.assertFalse(was_cached)
            self.assertTrue(loaded_from_cache)
            self.assertEqual(cache_path, loaded_path)
            self.assertNotEqual(cache_path, alternate_path)
            self.assertNotEqual(cache_path, alternate_edges_path)
            self.assertEqual(calculated.implausible_jump_count.tolist(), [1])
            self.assertTrue(
                np.array_equal(
                    calculated.implausible_jump_count,
                    loaded.implausible_jump_count,
                )
            )
            self.assertTrue(
                np.array_equal(
                    calculated.jump_size_summary.histogram_counts,
                    loaded.jump_size_summary.histogram_counts,
                )
            )
            self.assertTrue(
                np.array_equal(
                    calculated.jump_size_summary.nonzero_jump_count,
                    loaded.jump_size_summary.nonzero_jump_count,
                )
            )
            self.assertTrue(
                np.array_equal(
                    calculated.jump_size_summary.p999_mm_per_frame,
                    loaded.jump_size_summary.p999_mm_per_frame,
                )
            )

    def test_collect_full_qc_exposes_jump_summaries_per_fish(self):
        repository_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            temp_dir = Path(temp_dir)
            trajectory_path = temp_dir / "trajectory.npy"
            raw_xy = np.array(
                [
                    [[0.0, 0.0], [0.0, 0.0]],
                    [[1.0, 0.0], [2.0, 0.0]],
                    [[3.0, 0.0], [4.0, 0.0]],
                ]
            )
            np.save(trajectory_path, raw_xy)
            results = collect_qtl_technical_qc(
                summary_sample_table=pd.DataFrame(
                    {
                        "experiment_key": ["experiment", "experiment"],
                        "anNr": [101, 102],
                        "QTLID": ["fish-a", "fish-b"],
                    }
                ),
                selections=pd.DataFrame(
                    {
                        "experiment_key": ["experiment"],
                        "segments": [((0, 3),)],
                    }
                ),
                experiments=pd.DataFrame(
                    {
                        "experiment_key": ["experiment"],
                        "folder": ["folder"],
                        "txtPath": [str(trajectory_path)],
                    }
                ),
                animal_numbers_for_experiment=lambda row: np.array([101, 102]),
                resolve_trajectory_scale=lambda row, n_fish: (
                    np.zeros(n_fish), 1.0, 50.0, "roi",
                ),
                expected_n_fish=2,
                fps=1,
                cache_dir=temp_dir / "cache",
                use_cache=False,
                max_jump_mm_per_frame=20.0,
                jump_size_bin_edges_mm=np.array([0.5, 2.0, 20.0]),
            )

        self.assertEqual(len(results), 2)
        self.assertEqual(results["jump_size_nonzero_jump_count"].tolist(), [2, 2])
        self.assertEqual(
            results["jump_size_histogram_counts"].iloc[0].tolist(),
            [1, 1],
        )
        self.assertAlmostEqual(results["jump_size_median_mm_per_frame"].iloc[1], 2.0)

    def test_tail_windows_and_windowed_metrics_include_short_reads(self):
        repository_root = Path(__file__).resolve().parents[1]
        windows = tail_frame_windows(
            video_frame_count=12,
            fps=1,
            tail_duration_min=0.2,
            bin_duration_min=0.1,
        )
        self.assertEqual(windows, ((0, 6), (6, 12)))

        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            trajectory_path = Path(temp_dir) / "trajectory.npy"
            raw_xy = np.zeros((10, 1, 2), dtype=float)
            raw_xy[7, 0] = np.nan
            raw_xy[8, 0] = (60.0, 0.0)
            np.save(trajectory_path, raw_xy)

            result = analyze_trajectory_file_windows(
                trajectory_path=trajectory_path,
                windows=windows,
                n_fish=1,
                centres_px=np.array([0.0]),
                px_per_mm=1.0,
                dish_radius_mm=50.0,
                max_jump_mm_per_frame=20.0,
                chunk_frames=2,
            )

        first, second = result.results
        self.assertEqual(first.observed_frames, 6)
        self.assertEqual(first.implausible_jump_count.tolist(), [0])
        self.assertEqual(second.observed_frames, 4)
        self.assertEqual(second.missing_position_count.tolist(), [3])
        self.assertEqual(second.outside_dish_count.tolist(), [1])
        self.assertEqual(second.implausible_jump_count.tolist(), [1])
        self.assertAlmostEqual(second.missing_position_fraction[0], 0.5)

    def test_tail_window_boundary_is_not_compared_and_cache_round_trips(self):
        repository_root = Path(__file__).resolve().parents[1]
        windows = ((0, 6), (6, 12))
        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            temp_dir = Path(temp_dir)
            trajectory_path = temp_dir / "trajectory.npy"
            raw_xy = np.zeros((12, 1, 2), dtype=float)
            raw_xy[6:, 0, 0] = 100.0
            np.save(trajectory_path, raw_xy)
            arguments = {
                "cache_dir": temp_dir / "cache",
                "use_cache": True,
                "trajectory_path": trajectory_path,
                "windows": windows,
                "n_fish": 1,
                "fps": 1,
                "centres_px": np.array([0.0]),
                "px_per_mm": 1.0,
                "dish_radius_mm": 200.0,
                "max_jump_mm_per_frame": 20.0,
                "chunk_frames": 2,
            }
            calculated, cache_path, was_cached = analyze_trajectory_file_windows_cached(
                **arguments
            )
            loaded, loaded_path, loaded_from_cache = analyze_trajectory_file_windows_cached(
                **arguments
            )
            alternate_path, _ = tail_technical_cache_path(
                cache_dir=arguments["cache_dir"],
                trajectory_path=trajectory_path,
                windows=((0, 4), (4, 12)),
                n_fish=1,
                fps=1,
                centres_px=np.array([0.0]),
                px_per_mm=1.0,
                dish_radius_mm=200.0,
                max_jump_mm_per_frame=20.0,
            )

        self.assertFalse(was_cached)
        self.assertTrue(loaded_from_cache)
        self.assertEqual(cache_path, loaded_path)
        self.assertNotEqual(cache_path, alternate_path)
        self.assertEqual(
            [window.implausible_jump_count.tolist() for window in calculated.results],
            [[0], [0]],
        )
        self.assertEqual(
            [window.implausible_jump_count.tolist() for window in loaded.results],
            [[0], [0]],
        )

    def test_tail_windows_match_for_npy_and_text_trajectories(self):
        repository_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            temp_dir = Path(temp_dir)
            raw_xy = np.zeros((12, 1, 2), dtype=float)
            raw_xy[8, 0] = (60.0, 0.0)
            npy_path = temp_dir / "trajectory.npy"
            text_path = temp_dir / "trajectory.txt"
            np.save(npy_path, raw_xy)
            np.savetxt(
                text_path,
                np.column_stack((raw_xy[:, 0, :], np.zeros(len(raw_xy)))),
            )
            arguments = {
                "windows": ((0, 6), (6, 12)),
                "n_fish": 1,
                "centres_px": np.array([0.0]),
                "px_per_mm": 1.0,
                "dish_radius_mm": 50.0,
                "max_jump_mm_per_frame": 20.0,
                "chunk_frames": 2,
            }
            npy_result = analyze_trajectory_file_windows(
                trajectory_path=npy_path,
                **arguments,
            )
            text_result = analyze_trajectory_file_windows(
                trajectory_path=text_path,
                **arguments,
            )

        for npy_window, text_window in zip(npy_result.results, text_result.results):
            self.assertEqual(npy_window.observed_frames, text_window.observed_frames)
            self.assertTrue(
                np.array_equal(
                    npy_window.missing_position_count,
                    text_window.missing_position_count,
                )
            )
            self.assertTrue(
                np.array_equal(
                    npy_window.outside_dish_count,
                    text_window.outside_dish_count,
                )
            )
            self.assertTrue(
                np.array_equal(
                    npy_window.implausible_jump_count,
                    text_window.implausible_jump_count,
                )
            )

    def test_jump_size_distribution_and_quantile_plots_render_by_family(self):
        edges = np.array([0.1, 1.0, 2.0, 4.0, 100.0])
        data = pd.DataFrame(
            {
                "selection_family": ["Sel1", "Sel1", "Sel3", "Sel3"],
                "line": ["Sel1A", "Sel1B", "Sel3A", "Sel3C"],
                "date": pd.to_datetime(
                    ["2026-01-01", "2026-01-02", "2026-01-01", "2026-01-02"]
                ),
                "experiment_label": ["Sel1A_1", "Sel1B_1", "Sel3A_1", "Sel3C_1"],
                "QTLID": ["a", "b", "c", "d"],
                "jump_size_histogram_counts": [
                    np.array([8, 2, 0, 0]),
                    np.array([6, 4, 0, 0]),
                    np.array([5, 4, 1, 0]),
                    np.array([4, 5, 1, 0]),
                ],
                "jump_size_histogram_underflow_count": [1, 0, 2, 0],
                "jump_size_histogram_overflow_count": [0, 1, 0, 1],
                "jump_size_median_mm_per_frame": [0.3, 0.4, 0.8, 0.9],
                "jump_size_p999_mm_per_frame": [1.8, 2.2, 3.0, 3.5],
            }
        )

        def experiment_order(frame):
            return frame.sort_values(["line", "date"])["experiment_label"].tolist()

        def add_positions(frame, order):
            positioned = frame.copy()
            positioned["_plot_x"] = [order.index(label) for label in positioned["experiment_label"]]
            return positioned

        pooled = plot_pooled_jump_size_distributions(
            data=data,
            family_column="selection_family",
            family_order=["Sel1", "Sel3"],
            family_colors={"Sel1": "#CE9223", "Sel3": "#1B5699"},
            histogram_edges_mm=edges,
            figure_dpi=72,
            threshold_mm_per_frame=2.0,
        )
        quantile_figure, axes = plot_jump_size_quantiles_by_experiment(
            data=data,
            family_column="selection_family",
            family_order=["Sel1", "Sel3"],
            experiment_order_by_line_and_date=experiment_order,
            add_plot_positions=add_positions,
            line_palette={
                "Sel1A": "#E29844",
                "Sel1B": "#E2551E",
                "Sel3A": "#163F97",
                "Sel3C": "#7555A9",
            },
            figure_dpi=72,
        )
        try:
            for figure in pooled.values():
                figure.canvas.draw()
            quantile_figure.canvas.draw()
            self.assertEqual(set(pooled), {"Sel1", "Sel3"})
            self.assertEqual(axes.shape, (2, 2))
            pooled_axes = [figure.axes[0] for figure in pooled.values()]
            self.assertTrue(all(axis.get_xscale() == "log" for axis in pooled_axes))
            self.assertTrue(all(axis.get_yscale() == "linear" for axis in pooled_axes))
            self.assertEqual(pooled_axes[0].get_xlim(), pooled_axes[1].get_xlim())
            self.assertEqual(pooled_axes[0].get_ylim(), pooled_axes[1].get_ylim())
            self.assertEqual(pooled_axes[0].get_xlim()[0], edges[0])
            self.assertGreaterEqual(pooled_axes[0].get_xlim()[1], 4.0)
            self.assertLess(pooled_axes[0].get_xlim()[1], edges[-1])
            self.assertEqual(axes[0, 0].get_title(), "Sel1")
            self.assertEqual(axes[0, 1].get_title(), "Sel3")
            self.assertEqual(axes[1, 0].get_title(), "")
            self.assertFalse(any(label.get_visible() for label in axes[0, 0].get_xticklabels()))
            self.assertTrue(any(label.get_visible() for label in axes[1, 0].get_xticklabels()))
        finally:
            for figure in pooled.values():
                plt.close(figure)
            plt.close(quantile_figure)

    def test_tail_summary_deterioration_and_plot(self):
        metric_definitions = {
            "missing_position": {
                "column": "missing_position_fraction",
                "label": "Missing-position fraction",
                "color": "#B2182B",
            },
            "outside_dish": {
                "column": "outside_dish_fraction",
                "label": "Outside-dish fraction",
                "color": "#EF8A62",
            },
            "implausible_jump": {
                "column": "implausible_jump_fraction",
                "label": "Implausible-jump fraction",
                "color": "#762A83",
            },
        }
        records = []
        for experiment_label, short_recording, offset in (
            ("short", True, 0.0),
            ("control", False, 0.0),
        ):
            for bin_index in range(6):
                for fish in range(2):
                    records.append(
                        {
                            "experiment_key": experiment_label,
                            "experiment": experiment_label,
                            "experiment_label": experiment_label,
                            "date": pd.Timestamp("2026-01-01"),
                            "duration_seconds": 10_000,
                            "video_frame_count": 300_000,
                            "short_recording": short_recording,
                            "tail_bin_index": bin_index,
                            "tail_start_frame": bin_index * 9_000,
                            "tail_stop_frame": (bin_index + 1) * 9_000,
                            "minutes_before_end_start": -30 + bin_index * 5,
                            "minutes_before_end_stop": -25 + bin_index * 5,
                            "tail_requested_frames": 9_000,
                            "tail_observed_frames": 9_000,
                            "tail_observed_frame_fraction": 1.0,
                            "technical_tail_qc_error": "",
                            "missing_position_fraction": offset + bin_index * 0.001,
                            "outside_dish_fraction": 0.0,
                            "implausible_jump_fraction": 0.0,
                        }
                    )
        experiment_metrics = summarize_qtl_tail_technical_qc(
            pd.DataFrame(records),
            metric_definitions,
            threshold=0.002,
        )
        deterioration = summarize_qtl_tail_deterioration(
            experiment_metrics,
            metric_definitions,
        )

        short_row = deterioration.loc[
            deterioration["experiment_label"].eq("short")
        ].iloc[0]
        self.assertAlmostEqual(
            short_row["missing_position_early_mean_fraction"], 0.0005)
        self.assertAlmostEqual(
            short_row["missing_position_late_mean_fraction"], 0.0045)
        self.assertAlmostEqual(short_row["missing_position_late_minus_early"], 0.004)
        self.assertAlmostEqual(
            experiment_metrics.loc[
                experiment_metrics["tail_bin_index"].eq(5),
                "missing_position_flagged_fish_fraction",
            ].iloc[0],
            1.0,
        )

        figure, axes = plot_qtl_tail_technical_qc(
            experiment_metrics=experiment_metrics,
            metric_definitions=metric_definitions,
            threshold=0.002,
            figure_dpi=72,
        )
        try:
            figure.canvas.draw()
            self.assertEqual(len(axes), 3)
            self.assertEqual(
                figure._suptitle.get_text(),
                "Tracking integrity in the final 30 minutes of each video",
            )
        finally:
            plt.close(figure)

    def test_collect_tail_metrics_merges_video_and_fish_identifiers(self):
        repository_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(dir=repository_root) as temp_dir:
            temp_dir = Path(temp_dir)
            trajectory_path = temp_dir / "trajectory.npy"
            np.save(trajectory_path, np.zeros((12, 2, 2), dtype=float))
            tail_results = collect_qtl_tail_technical_qc(
                summary_sample_table=pd.DataFrame(
                    {
                        "experiment_key": ["experiment", "experiment"],
                        "anNr": [101, 102],
                        "QTLID": ["fish-a", "fish-b"],
                    }
                ),
                video_table=pd.DataFrame(
                    {
                        "experiment_key": ["experiment"],
                        "experiment": ["folder"],
                        "experiment_label": ["recording"],
                        "date": [pd.Timestamp("2026-01-01")],
                        "duration_seconds": [12.0],
                        "video_frame_count": [12],
                        "short_recording": [True],
                    }
                ),
                experiments=pd.DataFrame(
                    {
                        "experiment_key": ["experiment"],
                        "folder": ["folder"],
                        "txtPath": [str(trajectory_path)],
                    }
                ),
                animal_numbers_for_experiment=lambda row: np.array([101, 102]),
                resolve_trajectory_scale=lambda row, n_fish: (
                    np.zeros(n_fish), 1.0, 50.0, "roi",
                ),
                expected_n_fish=2,
                fps=1,
                tail_duration_min=0.2,
                bin_duration_min=0.1,
                cache_dir=temp_dir / "cache",
                use_cache=False,
                max_jump_mm_per_frame=20.0,
            )

        self.assertEqual(len(tail_results), 4)
        self.assertEqual(
            tail_results["tail_bin_index"].value_counts().sort_index().tolist(),
            [2, 2],
        )
        self.assertEqual(set(tail_results["QTLID"]), {"fish-a", "fish-b"})
        self.assertEqual(tail_results["short_recording"].unique().tolist(), [True])


if __name__ == "__main__":
    unittest.main()
