"""Full-frame technical quality metrics for multi-fish trajectories."""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import warnings

from matplotlib.lines import Line2D
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns


TECHNICAL_QC_CACHE_SCHEMA = "technical-trajectory-qc-v3"
TAIL_TECHNICAL_QC_CACHE_SCHEMA = "technical-trajectory-tail-qc-v1"


@dataclass(frozen=True)
class JumpSizeSummary:
    """Per-fish nonzero frame-to-frame jump-size summaries."""

    histogram_edges_mm: np.ndarray
    histogram_counts: np.ndarray
    histogram_underflow_count: np.ndarray
    histogram_overflow_count: np.ndarray
    nonzero_jump_count: np.ndarray
    median_mm_per_frame: np.ndarray
    p999_mm_per_frame: np.ndarray


@dataclass(frozen=True)
class TechnicalTrajectoryResult:
    """Per-fish counts and fractions from one requested trajectory selection."""

    requested_frames: int
    observed_frames: int
    missing_position_count: np.ndarray
    outside_dish_count: np.ndarray
    implausible_jump_count: np.ndarray
    missing_position_fraction: np.ndarray
    outside_dish_fraction: np.ndarray
    implausible_jump_fraction: np.ndarray
    jump_size_summary: JumpSizeSummary = None


@dataclass(frozen=True)
class WindowedTechnicalTrajectoryResult:
    """Technical results for ordered, non-overlapping frame windows."""

    windows: tuple
    results: tuple


class TechnicalTrajectoryAccumulator:
    """Accumulate technical trajectory counts without retaining complete recordings."""

    def __init__(
        self,
        n_fish,
        centres_px,
        px_per_mm,
        dish_radius_mm,
        max_jump_mm_per_frame,
        requested_frames,
        jump_size_bin_edges_mm=None,
    ):
        self.n_fish = int(n_fish)
        self.centres_px = np.asarray(centres_px, dtype=float)
        self.px_per_mm = float(px_per_mm)
        self.dish_radius_mm = float(dish_radius_mm)
        self.max_jump_mm_per_frame = float(max_jump_mm_per_frame)
        self.requested_frames = int(requested_frames)

        if self.n_fish < 1:
            raise ValueError("n_fish must be positive.")
        if self.centres_px.shape != (self.n_fish,):
            raise ValueError("centres_px must contain one crop centre per fish.")
        if not np.isfinite(self.px_per_mm) or self.px_per_mm <= 0:
            raise ValueError("px_per_mm must be positive and finite.")
        if not np.isfinite(self.dish_radius_mm) or self.dish_radius_mm <= 0:
            raise ValueError("dish_radius_mm must be positive and finite.")
        if (
            not np.isfinite(self.max_jump_mm_per_frame)
            or self.max_jump_mm_per_frame <= 0
        ):
            raise ValueError("max_jump_mm_per_frame must be positive and finite.")
        if self.requested_frames <= 0:
            raise ValueError("requested_frames must be positive.")

        self.observed_frames = 0
        self.missing_position_count = np.zeros(self.n_fish, dtype=np.int64)
        self.outside_dish_count = np.zeros(self.n_fish, dtype=np.int64)
        self.implausible_jump_count = np.zeros(self.n_fish, dtype=np.int64)
        if jump_size_bin_edges_mm is None:
            self._jump_size_bin_edges_mm = None
            self._jump_size_values = None
        else:
            edges = np.asarray(jump_size_bin_edges_mm, dtype=float)
            if (
                edges.ndim != 1
                or edges.size < 2
                or not np.isfinite(edges).all()
                or edges[0] <= 0
                or np.any(np.diff(edges) <= 0)
            ):
                raise ValueError(
                    "jump_size_bin_edges_mm must be finite, positive, and strictly increasing."
                )
            self._jump_size_bin_edges_mm = edges.copy()
            self._jump_size_values = [[] for _ in range(self.n_fish)]
        self._previous_xy_mm = None
        self._previous_valid = None

    def start_segment(self):
        """Prevent jump comparisons across noncontiguous requested segments."""
        self._previous_xy_mm = None
        self._previous_valid = None

    def _record_jump_distances(self, distances, valid):
        if self._jump_size_values is None:
            return
        distances = np.asarray(distances, dtype=float)
        valid = np.asarray(valid, dtype=bool)
        if distances.ndim != 2 or valid.shape != distances.shape:
            raise ValueError("Jump distances and validity must have matching 2-D shapes.")
        for fish_index in range(self.n_fish):
            values = distances[
                valid[:, fish_index] & (distances[:, fish_index] > 0),
                fish_index,
            ]
            if values.size:
                self._jump_size_values[fish_index].append(values.copy())

    def add_chunk(self, raw_xy_px):
        """Accumulate one consecutive chunk shaped ``(frames, fish, 2)``."""
        raw_xy_px = np.asarray(raw_xy_px, dtype=float)
        if raw_xy_px.ndim != 3 or raw_xy_px.shape[1:] != (self.n_fish, 2):
            raise ValueError(
                f"raw_xy_px must have shape (frames, {self.n_fish}, 2)."
            )
        if raw_xy_px.shape[0] == 0:
            return

        valid = np.isfinite(raw_xy_px).all(axis=2)
        self.missing_position_count += (~valid).sum(axis=0)
        self.observed_frames += raw_xy_px.shape[0]

        xy_mm = (
            raw_xy_px - self.centres_px[np.newaxis, :, np.newaxis]
        ) / self.px_per_mm
        radial_distance = np.sqrt(np.square(xy_mm).sum(axis=2))
        self.outside_dish_count += (
            valid & (radial_distance > self.dish_radius_mm)
        ).sum(axis=0)

        if self._previous_xy_mm is not None:
            boundary_valid = self._previous_valid & valid[0]
            boundary_distance = np.sqrt(
                np.square(xy_mm[0] - self._previous_xy_mm).sum(axis=1)
            )
            self.implausible_jump_count += (
                boundary_valid
                & (boundary_distance > self.max_jump_mm_per_frame)
            )
            self._record_jump_distances(
                boundary_distance[np.newaxis, :],
                boundary_valid[np.newaxis, :],
            )

        if raw_xy_px.shape[0] > 1:
            pair_valid = valid[:-1] & valid[1:]
            frame_distance = np.sqrt(
                np.square(np.diff(xy_mm, axis=0)).sum(axis=2)
            )
            self.implausible_jump_count += (
                pair_valid
                & (frame_distance > self.max_jump_mm_per_frame)
            ).sum(axis=0)
            self._record_jump_distances(frame_distance, pair_valid)

        self._previous_xy_mm = xy_mm[-1].copy()
        self._previous_valid = valid[-1].copy()

    def result(self):
        """Return counts and fractions, including out-of-bounds sampling loss."""
        if self.observed_frames > self.requested_frames:
            raise ValueError("Observed frames exceed requested frames.")

        unavailable_frames = self.requested_frames - self.observed_frames
        missing_count = self.missing_position_count + unavailable_frames
        denominator = float(self.requested_frames)
        jump_size_summary = None
        if self._jump_size_values is not None:
            histogram_counts = np.zeros(
                (self.n_fish, self._jump_size_bin_edges_mm.size - 1),
                dtype=np.int64,
            )
            histogram_underflow_count = np.zeros(self.n_fish, dtype=np.int64)
            histogram_overflow_count = np.zeros(self.n_fish, dtype=np.int64)
            nonzero_jump_count = np.zeros(self.n_fish, dtype=np.int64)
            median_mm_per_frame = np.full(self.n_fish, np.nan, dtype=float)
            p999_mm_per_frame = np.full(self.n_fish, np.nan, dtype=float)
            for fish_index, chunks in enumerate(self._jump_size_values):
                values = (
                    np.concatenate(chunks)
                    if chunks
                    else np.empty(0, dtype=float)
                )
                nonzero_jump_count[fish_index] = values.size
                if not values.size:
                    continue
                histogram_counts[fish_index], _ = np.histogram(
                    values,
                    bins=self._jump_size_bin_edges_mm,
                )
                histogram_underflow_count[fish_index] = np.count_nonzero(
                    values < self._jump_size_bin_edges_mm[0]
                )
                histogram_overflow_count[fish_index] = np.count_nonzero(
                    values > self._jump_size_bin_edges_mm[-1]
                )
                median_mm_per_frame[fish_index], p999_mm_per_frame[fish_index] = (
                    np.quantile(values, [0.5, 0.999])
                )
            jump_size_summary = JumpSizeSummary(
                histogram_edges_mm=self._jump_size_bin_edges_mm.copy(),
                histogram_counts=histogram_counts,
                histogram_underflow_count=histogram_underflow_count,
                histogram_overflow_count=histogram_overflow_count,
                nonzero_jump_count=nonzero_jump_count,
                median_mm_per_frame=median_mm_per_frame,
                p999_mm_per_frame=p999_mm_per_frame,
            )
        return TechnicalTrajectoryResult(
            requested_frames=self.requested_frames,
            observed_frames=self.observed_frames,
            missing_position_count=missing_count.copy(),
            outside_dish_count=self.outside_dish_count.copy(),
            implausible_jump_count=self.implausible_jump_count.copy(),
            missing_position_fraction=missing_count / denominator,
            outside_dish_fraction=self.outside_dish_count / denominator,
            implausible_jump_fraction=self.implausible_jump_count / denominator,
            jump_size_summary=jump_size_summary,
        )


def _normalize_segments(segments):
    normalized = tuple((int(start), int(stop)) for start, stop in segments)
    if not normalized or any(start < 0 or stop <= start for start, stop in normalized):
        raise ValueError("segments must contain positive start-inclusive/stop-exclusive ranges.")
    return normalized


def _normalize_disjoint_windows(windows):
    """Validate ordered, non-overlapping start-inclusive/stop-exclusive windows."""
    normalized = _normalize_segments(windows)
    if any(
        following_start < previous_stop
        for (_, previous_stop), (following_start, _) in zip(
            normalized,
            normalized[1:],
        )
    ):
        raise ValueError("windows must be ordered and non-overlapping.")
    return normalized


def tail_frame_windows(video_frame_count, fps, tail_duration_min, bin_duration_min):
    """Return equal frame windows spanning the final requested video duration."""
    video_frame_count = int(video_frame_count)
    fps = float(fps)
    tail_duration_min = float(tail_duration_min)
    bin_duration_min = float(bin_duration_min)
    if video_frame_count < 1:
        raise ValueError("video_frame_count must be positive.")
    if not np.isfinite(fps) or fps <= 0:
        raise ValueError("fps must be positive and finite.")
    if not np.isfinite(tail_duration_min) or tail_duration_min <= 0:
        raise ValueError("tail_duration_min must be positive and finite.")
    if not np.isfinite(bin_duration_min) or bin_duration_min <= 0:
        raise ValueError("bin_duration_min must be positive and finite.")

    tail_frames_float = tail_duration_min * 60 * fps
    bin_frames_float = bin_duration_min * 60 * fps
    tail_frames = int(round(tail_frames_float))
    bin_frames = int(round(bin_frames_float))
    if not np.isclose(tail_frames_float, tail_frames) or not np.isclose(
        bin_frames_float,
        bin_frames,
    ):
        raise ValueError("Tail and bin durations must resolve to whole frames.")
    if tail_frames % bin_frames:
        raise ValueError("tail_duration_min must be divisible by bin_duration_min.")
    if video_frame_count < tail_frames:
        raise ValueError(
            f"Video has {video_frame_count} frames, fewer than the requested "
            f"{tail_frames}-frame tail window."
        )

    tail_start = video_frame_count - tail_frames
    return tuple(
        (start, start + bin_frames)
        for start in range(tail_start, video_frame_count, bin_frames)
    )


def _add_windowed_chunk(accumulators, windows, chunk_start, raw_xy_px):
    """Send overlapping parts of a raw trajectory chunk to their window accumulator."""
    chunk_stop = chunk_start + raw_xy_px.shape[0]
    for accumulator, (window_start, window_stop) in zip(accumulators, windows):
        overlap_start = max(chunk_start, window_start)
        overlap_stop = min(chunk_stop, window_stop)
        if overlap_stop <= overlap_start:
            continue
        relative_start = overlap_start - chunk_start
        relative_stop = overlap_stop - chunk_start
        accumulator.add_chunk(raw_xy_px[relative_start:relative_stop])


def analyze_trajectory_file_windows(
    trajectory_path,
    windows,
    n_fish,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
    chunk_frames=50_000,
):
    """Calculate technical metrics for ordered windows in one contiguous file read."""
    trajectory_path = Path(trajectory_path)
    windows = _normalize_disjoint_windows(windows)
    chunk_frames = int(chunk_frames)
    if chunk_frames < 1:
        raise ValueError("chunk_frames must be positive.")

    accumulators = [
        TechnicalTrajectoryAccumulator(
            n_fish=n_fish,
            centres_px=centres_px,
            px_per_mm=px_per_mm,
            dish_radius_mm=dish_radius_mm,
            max_jump_mm_per_frame=max_jump_mm_per_frame,
            requested_frames=stop - start,
        )
        for start, stop in windows
    ]
    for accumulator in accumulators:
        accumulator.start_segment()

    read_start = windows[0][0]
    read_stop = windows[-1][1]
    if trajectory_path.suffix.casefold() == ".npy":
        raw_array = np.load(trajectory_path, mmap_mode="r")
        if raw_array.ndim != 3 or raw_array.shape[1] < n_fish or raw_array.shape[2] < 2:
            raise ValueError("Trajectory array does not contain the requested fish x/y data.")
        available_stop = min(read_stop, raw_array.shape[0])
        for chunk_start in range(read_start, available_stop, chunk_frames):
            chunk_stop = min(chunk_start + chunk_frames, available_stop)
            values = np.asarray(raw_array[chunk_start:chunk_stop, :n_fish, :2], dtype=float)
            _add_windowed_chunk(accumulators, windows, chunk_start, values)
    else:
        with trajectory_path.open("r", encoding="utf-8") as handle:
            first_value = handle.readline().lstrip()
        if first_value.startswith("("):
            raise ValueError("Old Bonsai tuple format is not supported by the technical QC reader.")
        header_rows = 1 if first_value.startswith("X") else 0
        xy_columns = [column for fish in range(n_fish) for column in (fish * 3, fish * 3 + 1)]
        try:
            reader = pd.read_csv(
                trajectory_path,
                header=None,
                sep=r"\s+",
                usecols=xy_columns,
                skiprows=read_start + header_rows,
                nrows=read_stop - read_start,
                chunksize=chunk_frames,
            )
            chunk_start = read_start
            for chunk in reader:
                values = chunk.to_numpy(dtype=float).reshape(len(chunk), n_fish, 2)
                _add_windowed_chunk(accumulators, windows, chunk_start, values)
                chunk_start += len(chunk)
        except pd.errors.EmptyDataError:
            pass

    return WindowedTechnicalTrajectoryResult(
        windows=windows,
        results=tuple(accumulator.result() for accumulator in accumulators),
    )


def analyze_trajectory_file(
    trajectory_path,
    segments,
    n_fish,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
    chunk_frames=50_000,
    jump_size_bin_edges_mm=None,
):
    """Read requested full-resolution segments and calculate technical metrics."""
    trajectory_path = Path(trajectory_path)
    segments = _normalize_segments(segments)
    chunk_frames = int(chunk_frames)
    if chunk_frames < 1:
        raise ValueError("chunk_frames must be positive.")

    requested_frames = sum(stop - start for start, stop in segments)
    accumulator = TechnicalTrajectoryAccumulator(
        n_fish=n_fish,
        centres_px=centres_px,
        px_per_mm=px_per_mm,
        dish_radius_mm=dish_radius_mm,
        max_jump_mm_per_frame=max_jump_mm_per_frame,
        requested_frames=requested_frames,
        jump_size_bin_edges_mm=jump_size_bin_edges_mm,
    )

    if trajectory_path.suffix.casefold() == ".npy":
        raw_array = np.load(trajectory_path, mmap_mode="r")
        if raw_array.ndim != 3 or raw_array.shape[1] < n_fish or raw_array.shape[2] < 2:
            raise ValueError("Trajectory array does not contain the requested fish x/y data.")
        for start, stop in segments:
            accumulator.start_segment()
            available_stop = min(stop, raw_array.shape[0])
            for chunk_start in range(start, available_stop, chunk_frames):
                chunk_stop = min(chunk_start + chunk_frames, available_stop)
                accumulator.add_chunk(
                    np.asarray(raw_array[chunk_start:chunk_stop, :n_fish, :2], dtype=float)
                )
        return accumulator.result()

    with trajectory_path.open("r", encoding="utf-8") as handle:
        first_value = handle.readline().lstrip()
    if first_value.startswith("("):
        raise ValueError("Old Bonsai tuple format is not supported by the technical QC reader.")
    header_rows = 1 if first_value.startswith("X") else 0
    xy_columns = [column for fish in range(n_fish) for column in (fish * 3, fish * 3 + 1)]

    for start, stop in segments:
        accumulator.start_segment()
        try:
            reader = pd.read_csv(
                trajectory_path,
                header=None,
                sep=r"\s+",
                usecols=xy_columns,
                skiprows=start + header_rows,
                nrows=stop - start,
                chunksize=chunk_frames,
            )
            for chunk in reader:
                values = chunk.to_numpy(dtype=float)
                accumulator.add_chunk(values.reshape(values.shape[0], n_fish, 2))
        except pd.errors.EmptyDataError:
            continue

    return accumulator.result()


def technical_cache_path(
    cache_dir,
    trajectory_path,
    segments,
    n_fish,
    fps,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
    jump_size_bin_edges_mm=None,
):
    """Return the independent technical-QC cache path and its complete key."""
    trajectory_path = Path(trajectory_path)
    try:
        raw_mtime = trajectory_path.stat().st_mtime
    except OSError:
        raw_mtime = None
    cache_key = {
        "schema": TECHNICAL_QC_CACHE_SCHEMA,
        "trajectory_path": str(trajectory_path),
        "raw_mtime": raw_mtime,
        "segments": [list(segment) for segment in _normalize_segments(segments)],
        "n_fish": int(n_fish),
        "fps": float(fps),
        "centres_px": np.asarray(centres_px, dtype=float).tolist(),
        "px_per_mm": float(px_per_mm),
        "dish_radius_mm": float(dish_radius_mm),
        "max_jump_mm_per_frame": float(max_jump_mm_per_frame),
        "jump_size_bin_edges_mm": (
            None
            if jump_size_bin_edges_mm is None
            else np.asarray(jump_size_bin_edges_mm, dtype=float).tolist()
        ),
    }
    digest = hashlib.sha1(
        json.dumps(cache_key, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:12]
    return Path(cache_dir) / f"technical_qc_{digest}.npz", cache_key


def analyze_trajectory_file_cached(
    cache_dir,
    use_cache,
    trajectory_path,
    segments,
    n_fish,
    fps,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
    chunk_frames=50_000,
    jump_size_bin_edges_mm=None,
):
    """Load or calculate one experiment's independent technical-QC result."""
    cache_path, cache_key = technical_cache_path(
        cache_dir=cache_dir,
        trajectory_path=trajectory_path,
        segments=segments,
        n_fish=n_fish,
        fps=fps,
        centres_px=centres_px,
        px_per_mm=px_per_mm,
        dish_radius_mm=dish_radius_mm,
        max_jump_mm_per_frame=max_jump_mm_per_frame,
        jump_size_bin_edges_mm=jump_size_bin_edges_mm,
    )
    if use_cache and cache_path.exists():
        with np.load(cache_path, allow_pickle=False) as cached:
            jump_size_summary = None
            if "jump_size_histogram_counts" in cached.files:
                jump_size_summary = JumpSizeSummary(
                    histogram_edges_mm=cached["jump_size_histogram_edges_mm"].astype(float),
                    histogram_counts=cached["jump_size_histogram_counts"].astype(np.int64),
                    histogram_underflow_count=cached[
                        "jump_size_histogram_underflow_count"
                    ].astype(np.int64),
                    histogram_overflow_count=cached[
                        "jump_size_histogram_overflow_count"
                    ].astype(np.int64),
                    nonzero_jump_count=cached["jump_size_nonzero_jump_count"].astype(
                        np.int64
                    ),
                    median_mm_per_frame=cached[
                        "jump_size_median_mm_per_frame"
                    ].astype(float),
                    p999_mm_per_frame=cached["jump_size_p999_mm_per_frame"].astype(float),
                )
            result = TechnicalTrajectoryResult(
                requested_frames=int(cached["requested_frames"]),
                observed_frames=int(cached["observed_frames"]),
                missing_position_count=cached["missing_position_count"].astype(np.int64),
                outside_dish_count=cached["outside_dish_count"].astype(np.int64),
                implausible_jump_count=cached["implausible_jump_count"].astype(np.int64),
                missing_position_fraction=cached["missing_position_fraction"].astype(float),
                outside_dish_fraction=cached["outside_dish_fraction"].astype(float),
                implausible_jump_fraction=cached["implausible_jump_fraction"].astype(float),
                jump_size_summary=jump_size_summary,
            )
        return result, cache_path, True

    result = analyze_trajectory_file(
        trajectory_path=trajectory_path,
        segments=segments,
        n_fish=n_fish,
        centres_px=centres_px,
        px_per_mm=px_per_mm,
        dish_radius_mm=dish_radius_mm,
        max_jump_mm_per_frame=max_jump_mm_per_frame,
        chunk_frames=chunk_frames,
        jump_size_bin_edges_mm=jump_size_bin_edges_mm,
    )
    if use_cache:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_values = {
            "requested_frames": np.asarray(result.requested_frames),
            "observed_frames": np.asarray(result.observed_frames),
            "missing_position_count": result.missing_position_count,
            "outside_dish_count": result.outside_dish_count,
            "implausible_jump_count": result.implausible_jump_count,
            "missing_position_fraction": result.missing_position_fraction,
            "outside_dish_fraction": result.outside_dish_fraction,
            "implausible_jump_fraction": result.implausible_jump_fraction,
            "meta_json": np.asarray(json.dumps(cache_key, sort_keys=True, default=str)),
        }
        if result.jump_size_summary is not None:
            cache_values.update(
                {
                    "jump_size_histogram_edges_mm": result.jump_size_summary.histogram_edges_mm,
                    "jump_size_histogram_counts": result.jump_size_summary.histogram_counts,
                    "jump_size_histogram_underflow_count": (
                        result.jump_size_summary.histogram_underflow_count
                    ),
                    "jump_size_histogram_overflow_count": (
                        result.jump_size_summary.histogram_overflow_count
                    ),
                    "jump_size_nonzero_jump_count": (
                        result.jump_size_summary.nonzero_jump_count
                    ),
                    "jump_size_median_mm_per_frame": (
                        result.jump_size_summary.median_mm_per_frame
                    ),
                    "jump_size_p999_mm_per_frame": result.jump_size_summary.p999_mm_per_frame,
                }
            )
        np.savez_compressed(cache_path, **cache_values)
    return result, cache_path, False


def tail_technical_cache_path(
    cache_dir,
    trajectory_path,
    windows,
    n_fish,
    fps,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
):
    """Return the independent cache path and complete key for tail-window QC."""
    trajectory_path = Path(trajectory_path)
    try:
        raw_mtime = trajectory_path.stat().st_mtime
    except OSError:
        raw_mtime = None
    cache_key = {
        "schema": TAIL_TECHNICAL_QC_CACHE_SCHEMA,
        "trajectory_path": str(trajectory_path),
        "raw_mtime": raw_mtime,
        "windows": [list(window) for window in _normalize_disjoint_windows(windows)],
        "n_fish": int(n_fish),
        "fps": float(fps),
        "centres_px": np.asarray(centres_px, dtype=float).tolist(),
        "px_per_mm": float(px_per_mm),
        "dish_radius_mm": float(dish_radius_mm),
        "max_jump_mm_per_frame": float(max_jump_mm_per_frame),
    }
    digest = hashlib.sha1(
        json.dumps(cache_key, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()[:12]
    return Path(cache_dir) / f"technical_tail_qc_{digest}.npz", cache_key


def _windowed_result_from_cache(cached):
    windows = tuple(tuple(map(int, window)) for window in cached["windows"])
    results = []
    for index in range(len(windows)):
        results.append(
            TechnicalTrajectoryResult(
                requested_frames=int(cached["requested_frames"][index]),
                observed_frames=int(cached["observed_frames"][index]),
                missing_position_count=cached["missing_position_count"][index].astype(np.int64),
                outside_dish_count=cached["outside_dish_count"][index].astype(np.int64),
                implausible_jump_count=cached["implausible_jump_count"][index].astype(np.int64),
                missing_position_fraction=cached["missing_position_fraction"][index].astype(float),
                outside_dish_fraction=cached["outside_dish_fraction"][index].astype(float),
                implausible_jump_fraction=cached["implausible_jump_fraction"][index].astype(float),
            )
        )
    return WindowedTechnicalTrajectoryResult(windows=windows, results=tuple(results))


def analyze_trajectory_file_windows_cached(
    cache_dir,
    use_cache,
    trajectory_path,
    windows,
    n_fish,
    fps,
    centres_px,
    px_per_mm,
    dish_radius_mm,
    max_jump_mm_per_frame,
    chunk_frames=50_000,
):
    """Load or calculate independent tail-window metrics for one trajectory file."""
    cache_path, cache_key = tail_technical_cache_path(
        cache_dir=cache_dir,
        trajectory_path=trajectory_path,
        windows=windows,
        n_fish=n_fish,
        fps=fps,
        centres_px=centres_px,
        px_per_mm=px_per_mm,
        dish_radius_mm=dish_radius_mm,
        max_jump_mm_per_frame=max_jump_mm_per_frame,
    )
    if use_cache and cache_path.exists():
        with np.load(cache_path, allow_pickle=False) as cached:
            return _windowed_result_from_cache(cached), cache_path, True

    result = analyze_trajectory_file_windows(
        trajectory_path=trajectory_path,
        windows=windows,
        n_fish=n_fish,
        centres_px=centres_px,
        px_per_mm=px_per_mm,
        dish_radius_mm=dish_radius_mm,
        max_jump_mm_per_frame=max_jump_mm_per_frame,
        chunk_frames=chunk_frames,
    )
    if use_cache:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            cache_path,
            windows=np.asarray(result.windows, dtype=np.int64),
            requested_frames=np.asarray(
                [window_result.requested_frames for window_result in result.results]
            ),
            observed_frames=np.asarray(
                [window_result.observed_frames for window_result in result.results]
            ),
            missing_position_count=np.stack(
                [window_result.missing_position_count for window_result in result.results]
            ),
            outside_dish_count=np.stack(
                [window_result.outside_dish_count for window_result in result.results]
            ),
            implausible_jump_count=np.stack(
                [window_result.implausible_jump_count for window_result in result.results]
            ),
            missing_position_fraction=np.stack(
                [window_result.missing_position_fraction for window_result in result.results]
            ),
            outside_dish_fraction=np.stack(
                [window_result.outside_dish_fraction for window_result in result.results]
            ),
            implausible_jump_fraction=np.stack(
                [window_result.implausible_jump_fraction for window_result in result.results]
            ),
            meta_json=np.asarray(json.dumps(cache_key, sort_keys=True, default=str)),
        )
    return result, cache_path, False


def collect_qtl_tail_technical_qc(
    summary_sample_table,
    video_table,
    experiments,
    animal_numbers_for_experiment,
    resolve_trajectory_scale,
    expected_n_fish,
    fps,
    tail_duration_min,
    bin_duration_min,
    cache_dir,
    use_cache,
    max_jump_mm_per_frame,
):
    """Collect per-fish technical metrics in equal windows before every video end."""
    required_video_columns = {
        "experiment_key",
        "experiment",
        "experiment_label",
        "date",
        "duration_seconds",
        "video_frame_count",
        "short_recording",
    }
    missing_video_columns = required_video_columns - set(video_table.columns)
    if missing_video_columns:
        raise ValueError(
            "video_table is missing columns: " + ", ".join(sorted(missing_video_columns))
        )
    if video_table["experiment_key"].duplicated().any():
        raise ValueError("video_table must contain one row per experiment_key.")

    video_by_key = video_table.set_index("experiment_key", drop=False)
    results = []
    for _, experiment_row in experiments.iterrows():
        experiment_key = experiment_row["experiment_key"]
        expected_samples = summary_sample_table.loc[
            summary_sample_table["experiment_key"].eq(experiment_key),
            ["anNr", "QTLID"],
        ]
        if expected_samples.empty:
            continue
        if experiment_key not in video_by_key.index:
            raise ValueError(f"No video metadata is available for experiment {experiment_key}.")

        video_row = video_by_key.loc[experiment_key]
        windows = tail_frame_windows(
            video_frame_count=video_row["video_frame_count"],
            fps=fps,
            tail_duration_min=tail_duration_min,
            bin_duration_min=bin_duration_min,
        )
        bin_records = []
        for bin_index, (start, stop) in enumerate(windows):
            bin_records.append(
                {
                    "tail_bin_index": bin_index,
                    "tail_start_frame": start,
                    "tail_stop_frame": stop,
                    "minutes_before_end_start": (start - int(video_row["video_frame_count"]))
                    / (float(fps) * 60),
                    "minutes_before_end_stop": (stop - int(video_row["video_frame_count"]))
                    / (float(fps) * 60),
                }
            )

        try:
            animal_numbers = animal_numbers_for_experiment(experiment_row)
            n_fish = len(animal_numbers)
            if n_fish != expected_n_fish:
                raise ValueError(f"Expected {expected_n_fish} animal IDs, found {n_fish}.")
            centres_px, px_per_mm, dish_radius_mm, _ = resolve_trajectory_scale(
                experiment_row,
                n_fish,
            )
            windowed_result, cache_path, cache_hit = analyze_trajectory_file_windows_cached(
                cache_dir=cache_dir,
                use_cache=use_cache,
                trajectory_path=str(experiment_row["txtPath"]),
                windows=windows,
                n_fish=n_fish,
                fps=fps,
                centres_px=centres_px,
                px_per_mm=px_per_mm,
                dish_radius_mm=dish_radius_mm,
                max_jump_mm_per_frame=max_jump_mm_per_frame,
            )
            for bin_record, window_result in zip(bin_records, windowed_result.results):
                if window_result.observed_frames < window_result.requested_frames:
                    warnings.warn(
                        f'{experiment_row.get("folder", experiment_key)} tail bin '
                        f'{bin_record["tail_bin_index"]} supplied '
                        f"{window_result.observed_frames} of "
                        f"{window_result.requested_frames} requested frames."
                    )
                metrics = pd.DataFrame(
                    {
                        "anNr": np.asarray(animal_numbers, dtype=int),
                        "tail_requested_frames": window_result.requested_frames,
                        "tail_observed_frames": window_result.observed_frames,
                        "tail_observed_frame_fraction": (
                            window_result.observed_frames / window_result.requested_frames
                        ),
                        "missing_position_count": window_result.missing_position_count,
                        "outside_dish_count": window_result.outside_dish_count,
                        "implausible_jump_count": window_result.implausible_jump_count,
                        "missing_position_fraction": window_result.missing_position_fraction,
                        "outside_dish_fraction": window_result.outside_dish_fraction,
                        "implausible_jump_fraction": window_result.implausible_jump_fraction,
                        "technical_tail_cache_hit": cache_hit,
                        "technical_tail_cache_path": str(cache_path),
                        "technical_tail_qc_error": "",
                    }
                )
                metrics = metrics.merge(
                    expected_samples,
                    on="anNr",
                    how="inner",
                    validate="one_to_one",
                )
                metrics["experiment_key"] = experiment_key
                for key, value in bin_record.items():
                    metrics[key] = value
                results.append(metrics)
        except Exception as exc:
            message = str(exc)
            warnings.warn(
                "Tail technical trajectory QC could not be calculated for "
                f'{experiment_row.get("folder", experiment_key)}: {message}'
            )
            for bin_record in bin_records:
                failed = expected_samples[["anNr", "QTLID"]].copy()
                failed["experiment_key"] = experiment_key
                for key, value in bin_record.items():
                    failed[key] = value
                for column in (
                    "tail_requested_frames",
                    "tail_observed_frames",
                    "tail_observed_frame_fraction",
                    "missing_position_count",
                    "outside_dish_count",
                    "implausible_jump_count",
                    "missing_position_fraction",
                    "outside_dish_fraction",
                    "implausible_jump_fraction",
                ):
                    failed[column] = np.nan
                failed["technical_tail_cache_hit"] = False
                failed["technical_tail_cache_path"] = ""
                failed["technical_tail_qc_error"] = message
                results.append(failed)

    if not results:
        raise ValueError("No experiment-fish rows were available for tail technical QC.")
    tail_results = pd.concat(results, ignore_index=True).merge(
        video_table[
            [
                "experiment_key",
                "experiment",
                "experiment_label",
                "date",
                "duration_seconds",
                "video_frame_count",
                "short_recording",
            ]
        ],
        on="experiment_key",
        how="left",
        validate="many_to_one",
    )
    if tail_results.duplicated(["experiment_key", "QTLID", "tail_bin_index"]).any():
        raise AssertionError("Tail technical QC has duplicate experiment-fish-bin rows.")
    return tail_results


def summarize_qtl_tail_technical_qc(tail_results, metric_definitions, threshold):
    """Summarize tail-window technical fractions by experiment and bin."""
    threshold = float(threshold)
    if not np.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be finite and from 0 to 1.")
    metric_definitions = dict(metric_definitions)
    metric_columns = [definition["column"] for definition in metric_definitions.values()]
    required_columns = {
        "experiment_key",
        "experiment",
        "experiment_label",
        "date",
        "duration_seconds",
        "video_frame_count",
        "short_recording",
        "tail_bin_index",
        "tail_start_frame",
        "tail_stop_frame",
        "minutes_before_end_start",
        "minutes_before_end_stop",
        "tail_requested_frames",
        "tail_observed_frames",
        "tail_observed_frame_fraction",
        "technical_tail_qc_error",
        *metric_columns,
    }
    missing_columns = required_columns - set(tail_results.columns)
    if missing_columns:
        raise ValueError(
            "tail_results is missing columns: " + ", ".join(sorted(missing_columns))
        )

    group_columns = [
        "experiment_key",
        "experiment",
        "experiment_label",
        "date",
        "duration_seconds",
        "video_frame_count",
        "short_recording",
        "tail_bin_index",
        "tail_start_frame",
        "tail_stop_frame",
        "minutes_before_end_start",
        "minutes_before_end_stop",
    ]
    grouped = tail_results.groupby(group_columns, dropna=False, sort=True)
    summary = grouped[
        [
            "tail_requested_frames",
            "tail_observed_frames",
            "tail_observed_frame_fraction",
            "technical_tail_qc_error",
        ]
    ].first().reset_index()
    for metric_name, metric_definition in metric_definitions.items():
        metric_column = metric_definition["column"]
        values = grouped[metric_column].agg(
            mean_fraction="mean",
            median_fraction="median",
            flagged_fish_fraction=lambda series: series.gt(threshold).where(
                series.notna()
            ).mean(),
        ).reset_index()
        values = values.rename(
            columns={
                "mean_fraction": f"{metric_name}_mean_fraction",
                "median_fraction": f"{metric_name}_median_fraction",
                "flagged_fish_fraction": f"{metric_name}_flagged_fish_fraction",
            }
        )
        summary = summary.merge(values, on=group_columns, how="left", validate="one_to_one")
    return summary


def summarize_qtl_tail_deterioration(experiment_metrics, metric_definitions):
    """Compare the first and last ten minutes of each recording tail."""
    metric_definitions = dict(metric_definitions)
    group_columns = [
        "experiment_key",
        "experiment",
        "experiment_label",
        "date",
        "duration_seconds",
        "video_frame_count",
        "short_recording",
    ]
    required_columns = set(group_columns + ["tail_bin_index"])
    required_columns.update(
        f"{metric_name}_mean_fraction" for metric_name in metric_definitions
    )
    missing_columns = required_columns - set(experiment_metrics.columns)
    if missing_columns:
        raise ValueError(
            "experiment_metrics is missing columns: " + ", ".join(sorted(missing_columns))
        )

    summaries = []
    for group_values, experiment_data in experiment_metrics.groupby(
        group_columns,
        dropna=False,
        sort=True,
    ):
        experiment_data = experiment_data.sort_values("tail_bin_index")
        row = dict(zip(group_columns, group_values))
        row["tail_bin_count"] = len(experiment_data)
        for metric_name in metric_definitions:
            metric_column = f"{metric_name}_mean_fraction"
            early_mean = experiment_data.loc[
                experiment_data["tail_bin_index"].lt(2), metric_column
            ].mean()
            late_mean = experiment_data.loc[
                experiment_data["tail_bin_index"].ge(4), metric_column
            ].mean()
            row[f"{metric_name}_early_mean_fraction"] = early_mean
            row[f"{metric_name}_late_mean_fraction"] = late_mean
            row[f"{metric_name}_late_minus_early"] = late_mean - early_mean
        summaries.append(row)
    return pd.DataFrame(summaries)


def plot_qtl_tail_technical_qc(
    experiment_metrics,
    metric_definitions,
    threshold,
    figure_dpi,
):
    """Plot experiment-level tracking metrics against minutes before video end."""
    threshold = float(threshold)
    if not np.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError("threshold must be finite and from (0, 1].")
    metric_definitions = dict(metric_definitions)
    required_columns = {
        "experiment_label",
        "short_recording",
        "minutes_before_end_start",
        "minutes_before_end_stop",
    }
    required_columns.update(
        f"{metric_name}_mean_fraction" for metric_name in metric_definitions
    )
    missing_columns = required_columns - set(experiment_metrics.columns)
    if missing_columns:
        raise ValueError(
            "experiment_metrics is missing columns: " + ", ".join(sorted(missing_columns))
        )

    data = experiment_metrics.copy()
    data["minutes_before_end_midpoint"] = (
        data["minutes_before_end_start"] + data["minutes_before_end_stop"]
    ) / 2
    short_labels = data.loc[data["short_recording"], "experiment_label"].drop_duplicates()
    short_colors = dict(zip(short_labels, sns.color_palette("tab10", len(short_labels))))
    figure, axes = plt.subplots(
        len(metric_definitions),
        1,
        figsize=(11, 10),
        dpi=figure_dpi,
        sharex=True,
        squeeze=False,
    )
    axes = axes.ravel()
    for axis, (metric_name, metric_definition) in zip(axes, metric_definitions.items()):
        value_column = f"{metric_name}_mean_fraction"
        for experiment_label, experiment_data in data.groupby("experiment_label", sort=False):
            short_recording = bool(experiment_data["short_recording"].iloc[0])
            axis.plot(
                experiment_data["minutes_before_end_midpoint"],
                experiment_data[value_column],
                color=short_colors.get(experiment_label, "0.72"),
                linewidth=2.0 if short_recording else 0.8,
                alpha=0.95 if short_recording else 0.45,
                label=experiment_label if short_recording else None,
                zorder=3 if short_recording else 1,
            )
        axis.axhline(
            threshold,
            color=metric_definition["color"],
            linestyle="--",
            linewidth=1.25,
            label=f"technical threshold > {threshold:g}",
            zorder=2,
        )
        axis.set_yscale("symlog", linthresh=threshold, linscale=1)
        axis.set_ylim(bottom=0)
        axis.set_ylabel(metric_definition["label"])
        sns.despine(ax=axis)

    axes[-1].set_xlabel("Minutes before video end")
    axes[-1].set_xlim(-30, 0)
    legend_handles = [
        Line2D([0], [0], color="0.72", linewidth=1.2, label="recording ≥ 3 h 5 min")
    ]
    legend_handles.extend(
        Line2D([0], [0], color=color, linewidth=2, label=label)
        for label, color in short_colors.items()
    )
    legend_handles.append(
        Line2D(
            [0],
            [0],
            color="0.25",
            linestyle="--",
            linewidth=1.25,
            label=f"technical threshold > {threshold:g}",
        )
    )
    axes[0].legend(
        handles=legend_handles,
        title="Short recordings (< 3 h 5 min)",
        frameon=False,
        bbox_to_anchor=(1.01, 1),
        loc="upper left",
    )
    figure.suptitle(
        "Tracking integrity in the final 30 minutes of each video",
        fontweight="bold",
    )
    figure.tight_layout(rect=[0, 0, 0.82, 0.97])
    return figure, axes


def collect_qtl_technical_qc(
    summary_sample_table,
    selections,
    experiments,
    animal_numbers_for_experiment,
    resolve_trajectory_scale,
    expected_n_fish,
    fps,
    cache_dir,
    use_cache,
    max_jump_mm_per_frame,
    jump_size_bin_edges_mm=None,
):
    """Collect independent full-frame technical metrics for QTL experiment-fish rows."""
    results = []
    for _, experiment_row in experiments.iterrows():
        experiment_key = experiment_row["experiment_key"]
        expected_samples = summary_sample_table.loc[
            summary_sample_table["experiment_key"].eq(experiment_key),
            ["anNr", "QTLID"],
        ]
        if expected_samples.empty:
            continue

        try:
            matching_selections = selections.loc[
                selections["experiment_key"].eq(experiment_key)
            ]
            if len(matching_selections) != 1:
                raise ValueError(
                    "Expected one shared trajectory selection; "
                    f"found {len(matching_selections)}."
                )
            selection = matching_selections.iloc[0]
            animal_numbers = animal_numbers_for_experiment(experiment_row)
            n_fish = len(animal_numbers)
            if n_fish != expected_n_fish:
                raise ValueError(f"Expected {expected_n_fish} animal IDs, found {n_fish}.")

            centres_px, px_per_mm, dish_radius_mm, _ = resolve_trajectory_scale(
                experiment_row,
                n_fish,
            )
            technical_result, cache_path, cache_hit = analyze_trajectory_file_cached(
                cache_dir=cache_dir,
                use_cache=use_cache,
                trajectory_path=str(experiment_row["txtPath"]),
                segments=selection["segments"],
                n_fish=n_fish,
                fps=fps,
                centres_px=centres_px,
                px_per_mm=px_per_mm,
                dish_radius_mm=dish_radius_mm,
                max_jump_mm_per_frame=max_jump_mm_per_frame,
                jump_size_bin_edges_mm=jump_size_bin_edges_mm,
            )
            if technical_result.observed_frames < technical_result.requested_frames:
                warnings.warn(
                    f'{experiment_row.get("folder", experiment_key)} supplied '
                    f"{technical_result.observed_frames} of "
                    f"{technical_result.requested_frames} requested full-resolution frames."
                )

            experiment_metrics = pd.DataFrame(
                {
                    "anNr": np.asarray(animal_numbers, dtype=int),
                    "technical_requested_frames": technical_result.requested_frames,
                    "technical_observed_frames": technical_result.observed_frames,
                    "missing_position_count": technical_result.missing_position_count,
                    "outside_dish_count": technical_result.outside_dish_count,
                    "implausible_jump_count": technical_result.implausible_jump_count,
                    "missing_position_fraction": technical_result.missing_position_fraction,
                    "outside_dish_fraction": technical_result.outside_dish_fraction,
                    "implausible_jump_fraction": technical_result.implausible_jump_fraction,
                    "technical_cache_hit": cache_hit,
                    "technical_cache_path": str(cache_path),
                    "technical_qc_error": "",
                }
            )
            jump_size_summary = technical_result.jump_size_summary
            if jump_size_summary is None:
                experiment_metrics["jump_size_histogram_counts"] = [None] * len(
                    experiment_metrics
                )
                experiment_metrics["jump_size_histogram_underflow_count"] = np.nan
                experiment_metrics["jump_size_histogram_overflow_count"] = np.nan
                experiment_metrics["jump_size_nonzero_jump_count"] = np.nan
                experiment_metrics["jump_size_median_mm_per_frame"] = np.nan
                experiment_metrics["jump_size_p999_mm_per_frame"] = np.nan
            else:
                experiment_metrics["jump_size_histogram_counts"] = [
                    row.copy() for row in jump_size_summary.histogram_counts
                ]
                experiment_metrics["jump_size_histogram_underflow_count"] = (
                    jump_size_summary.histogram_underflow_count
                )
                experiment_metrics["jump_size_histogram_overflow_count"] = (
                    jump_size_summary.histogram_overflow_count
                )
                experiment_metrics["jump_size_nonzero_jump_count"] = (
                    jump_size_summary.nonzero_jump_count
                )
                experiment_metrics["jump_size_median_mm_per_frame"] = (
                    jump_size_summary.median_mm_per_frame
                )
                experiment_metrics["jump_size_p999_mm_per_frame"] = (
                    jump_size_summary.p999_mm_per_frame
                )
            experiment_metrics = (
                experiment_metrics.merge(
                    expected_samples,
                    on="anNr",
                    how="inner",
                    validate="one_to_one",
                ).drop(columns="anNr")
            )
            experiment_metrics["experiment_key"] = experiment_key
            results.append(experiment_metrics)
        except Exception as exc:
            message = str(exc)
            warnings.warn(
                "Technical trajectory QC could not be calculated for "
                f'{experiment_row.get("folder", experiment_key)}: {message}'
            )
            failed = expected_samples[["QTLID"]].copy()
            failed["experiment_key"] = experiment_key
            failed["technical_requested_frames"] = np.nan
            failed["technical_observed_frames"] = np.nan
            for column in (
                "missing_position_count",
                "outside_dish_count",
                "implausible_jump_count",
                "missing_position_fraction",
                "outside_dish_fraction",
                "implausible_jump_fraction",
                "jump_size_histogram_counts",
                "jump_size_histogram_underflow_count",
                "jump_size_histogram_overflow_count",
                "jump_size_nonzero_jump_count",
                "jump_size_median_mm_per_frame",
                "jump_size_p999_mm_per_frame",
            ):
                failed[column] = None if column == "jump_size_histogram_counts" else np.nan
            failed["technical_cache_hit"] = False
            failed["technical_cache_path"] = ""
            failed["technical_qc_error"] = message
            results.append(failed)

    if not results:
        raise ValueError("No experiment-fish rows were available for technical QC.")
    technical_results = pd.concat(results, ignore_index=True)
    if technical_results.duplicated(["experiment_key", "QTLID"]).any():
        raise AssertionError("Technical QC results contain duplicate experiment-fish rows.")
    return technical_results


def _validate_active_metric_names(metric_definitions, active_metric_names):
    """Validate an ordered nonempty subset of registered technical metrics."""
    metric_names = tuple(metric_definitions)
    if active_metric_names is None:
        return metric_names
    if not isinstance(active_metric_names, (list, tuple)) or not active_metric_names:
        raise ValueError("active_metric_names must be a nonempty list or tuple.")
    if not all(isinstance(metric_name, str) for metric_name in active_metric_names):
        raise ValueError("active_metric_names must contain metric-name strings.")
    if len(set(active_metric_names)) != len(active_metric_names):
        raise ValueError("active_metric_names must not contain duplicate metric names.")
    unknown_metrics = set(active_metric_names) - set(metric_names)
    if unknown_metrics:
        raise ValueError(
            "active_metric_names contains unknown metric key(s): "
            + ", ".join(sorted(unknown_metrics))
        )
    return tuple(active_metric_names)


def add_technical_qc_flags(
    qc_table,
    technical_results,
    metric_definitions,
    threshold,
    active_metric_names=None,
):
    """Merge metrics and aggregate strict flags only across active metrics."""
    threshold = float(threshold)
    if not np.isfinite(threshold) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be finite and from 0 to 1.")
    active_metric_names = _validate_active_metric_names(
        metric_definitions,
        active_metric_names,
    )

    flagged = qc_table.merge(
        technical_results,
        on=["experiment_key", "QTLID"],
        how="left",
        validate="one_to_one",
    )
    for metric_name, metric_info in metric_definitions.items():
        flag_column = f"{metric_name}_technical_flag"
        flagged[flag_column] = flagged[metric_info["column"]].gt(threshold).fillna(False)

    fraction_columns = [
        metric_definitions[metric_name]["column"]
        for metric_name in active_metric_names
    ]
    flag_columns = [
        f"{metric_name}_technical_flag" for metric_name in active_metric_names
    ]
    flagged["technical_qc_flag"] = flagged[flag_columns].any(axis=1)
    flagged["technical_qc_missing_flag"] = flagged[fraction_columns].isna().any(axis=1)

    def reason_text(row):
        return "; ".join(
            metric_info["label"] + " > threshold"
            for metric_name, metric_info in metric_definitions.items()
            if metric_name in active_metric_names
            if row[f"{metric_name}_technical_flag"]
        )

    flagged["technical_qc_reasons"] = flagged.apply(reason_text, axis=1)
    return flagged


def plot_pooled_jump_size_distributions(
    data,
    family_column,
    family_order,
    family_colors,
    histogram_edges_mm,
    figure_dpi,
    threshold_mm_per_frame,
    histogram_column="jump_size_histogram_counts",
    underflow_column="jump_size_histogram_underflow_count",
    overflow_column="jump_size_histogram_overflow_count",
):
    """Plot pooled nonzero jump-size densities separately for each family."""
    edges = np.asarray(histogram_edges_mm, dtype=float)
    if (
        edges.ndim != 1
        or edges.size < 2
        or not np.isfinite(edges).all()
        or edges[0] <= 0
        or np.any(np.diff(edges) <= 0)
    ):
        raise ValueError("histogram_edges_mm must be finite, positive, and increasing.")

    summaries = {}
    for family in family_order:
        family_data = data.loc[data[family_column].eq(family)]
        available_mask = family_data[histogram_column].map(
            lambda values: isinstance(values, np.ndarray)
        )
        available_data = family_data.loc[available_mask]
        histogram_rows = [
            np.asarray(values, dtype=np.int64)
            for values in available_data[histogram_column].tolist()
        ]
        if not histogram_rows:
            raise ValueError(f"No jump-size histograms are available for {family}.")
        counts = np.sum(np.stack(histogram_rows), axis=0)
        if counts.shape != (edges.size - 1,):
            raise ValueError("Jump-size histogram counts do not match histogram edges.")
        underflow = int(
            pd.to_numeric(available_data[underflow_column], errors="coerce")
            .fillna(0)
            .sum()
        )
        overflow = int(
            pd.to_numeric(available_data[overflow_column], errors="coerce")
            .fillna(0)
            .sum()
        )
        total = int(counts.sum() + underflow + overflow)
        if total <= 0:
            raise ValueError(f"No valid jumps are available for {family}.")
        density = counts / (total * np.diff(edges))
        summaries[family] = {
            "counts": counts,
            "underflow": underflow,
            "overflow": overflow,
            "total": total,
            "density": density,
            "fish_count": int(available_data["QTLID"].nunique()),
            "experiment_count": int(available_data["experiment_label"].nunique()),
        }

    occupied_edges = [
        edges[index + 1]
        for summary in summaries.values()
        for index in np.flatnonzero(summary["counts"])
    ]
    common_x_max = max(
        [float(threshold_mm_per_frame) * 2, *occupied_edges]
    ) * 1.05
    positive_densities = [
        value
        for summary in summaries.values()
        for value in summary["density"]
        if value > 0
    ]
    common_y_max = max(positive_densities) * 1.05

    figures = {}
    for family in family_order:
        summary = summaries[family]
        figure, axis = plt.subplots(figsize=(10, 6), dpi=figure_dpi)
        axis.stairs(
            summary["density"],
            edges,
            color=family_colors[family],
            fill=True,
            alpha=0.28,
            linewidth=1.6,
            label=family,
        )
        axis.axvline(
            threshold_mm_per_frame,
            color="#762A83",
            linestyle="--",
            linewidth=1.6,
            label=f"Implausible-jump cutoff: {threshold_mm_per_frame:g} mm/frame",
        )
        axis.set_xscale("log")
        axis.set_yscale("linear")
        axis.set_xlim(edges[0], common_x_max)
        axis.set_ylim(0, common_y_max)
        axis.set_xlabel("Jump size (mm/frame)")
        axis.set_ylabel("Probability density (1/mm)")
        axis.set_title(
            f"{family}: pooled nonzero frame-to-frame jump-size distribution\n"
            f"{summary['total']:,} jumps from {summary['fish_count']} fish "
            f"across {summary['experiment_count']} experiments",
            fontweight="bold",
        )
        underflow_fraction = summary["underflow"] / summary["total"]
        overflow_fraction = summary["overflow"] / summary["total"]
        axis.text(
            0.98,
            0.97,
            f"0 < jump < {edges[0]:g} mm: {summary['underflow']:,} "
            f"({underflow_fraction:.3g})\n"
            f"> {edges[-1]:g} mm: {summary['overflow']:,} "
            f"({overflow_fraction:.3g})",
            transform=axis.transAxes,
            ha="right",
            va="top",
            fontsize=9,
            bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "none"},
        )
        axis.legend(frameon=False)
        sns.despine(ax=axis)
        figure.tight_layout()
        figures[family] = figure
    return figures


def _median_mad_interval(values):
    numeric = pd.to_numeric(pd.Series(values), errors="coerce").dropna()
    median = numeric.median()
    mad = (numeric - median).abs().median()
    scaled_mad = 1.4826 * mad
    return median - scaled_mad, median + scaled_mad


def plot_jump_size_quantiles_by_experiment(
    data,
    family_column,
    family_order,
    experiment_order_by_line_and_date,
    add_plot_positions,
    line_palette,
    figure_dpi,
    median_column="jump_size_median_mm_per_frame",
    p999_column="jump_size_p999_mm_per_frame",
):
    """Plot per-fish nonzero jump-size quantiles by experiment."""
    metrics = (
        (median_column, "Median nonzero jump size"),
        (p999_column, "99.9th-percentile nonzero jump size"),
    )
    panel_data = data.loc[data[family_column].isin(family_order)].copy()
    if panel_data.empty:
        raise ValueError("No jump-size samples are available for the requested families.")
    missing_line_colors = set(panel_data["line"].dropna().unique()) - set(line_palette)
    if missing_line_colors:
        raise ValueError(
            "Missing jump-size plot colors for lines: "
            + ", ".join(sorted(missing_line_colors))
        )

    experiment_count = panel_data["experiment_label"].nunique()
    figure, axes = plt.subplots(
        len(metrics),
        len(family_order),
        figsize=(max(13, 0.8 * experiment_count + 4), 10),
        dpi=figure_dpi,
        sharey="row",
        squeeze=False,
    )
    plotted_lines = []
    for row_index, (value_column, value_label) in enumerate(metrics):
        for column_index, family in enumerate(family_order):
            axis = axes[row_index, column_index]
            family_data = panel_data.loc[
                panel_data[family_column].eq(family)
                & panel_data[value_column].notna()
            ].copy()
            if family_data.empty:
                raise ValueError(f"No jump-size samples are available for {family}.")
            order = experiment_order_by_line_and_date(family_data)
            positioned = add_plot_positions(family_data, order)
            finite = positioned[positioned[value_column].notna()].copy()
            family_lines = (
                family_data[["line"]]
                .drop_duplicates()
                .assign(_line_order=lambda frame: frame["line"].str.casefold())
                .sort_values("_line_order")["line"]
                .tolist()
            )
            plotted_lines.extend(family_lines)
            axis.scatter(
                finite["_plot_x"],
                finite[value_column],
                s=34,
                c=finite["line"].map(line_palette),
                alpha=0.55,
                edgecolor="white",
                linewidth=0.4,
                zorder=2,
            )
            sns.pointplot(
                data=finite,
                x="experiment_label",
                y=value_column,
                hue="line",
                hue_order=family_lines,
                palette=line_palette,
                order=order,
                dodge=False,
                estimator=np.median,
                errorbar=_median_mad_interval,
                linestyle="-",
                markers="D",
                capsize=0.12,
                legend=False,
                ax=axis,
            )
            axis.set_yscale("log")
            if row_index == len(metrics) - 1:
                axis.set_xlabel("Experiment (line, then date)")
                axis.tick_params(axis="x", labelrotation=90, labelbottom=True)
            else:
                axis.set_xlabel("")
                axis.tick_params(axis="x", labelbottom=False)
            axis.set_ylabel(f"{value_label} (mm/frame)" if column_index == 0 else "")
            axis.set_title(
                family if row_index == 0 else "",
                fontsize=16,
                fontweight="bold",
                pad=12,
            )
            sns.despine(ax=axis)

    line_handles = [
        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="none",
            markerfacecolor=line_palette[line],
            markeredgecolor="white",
            markersize=7,
            label=line,
        )
        for line in dict.fromkeys(plotted_lines)
    ]
    figure.legend(
        handles=line_handles,
        title="Line",
        frameon=False,
        bbox_to_anchor=(0.84, 0.92),
        loc="upper left",
    )
    figure.suptitle(
        "Nonzero frame-to-frame jump size per experiment: median and 99.9th percentile",
        fontweight="bold",
    )
    figure.tight_layout(rect=[0, 0, 0.82, 0.95])
    figure.subplots_adjust(wspace=0.08, hspace=0.16)
    return figure, axes


def plot_technical_qc_distributions(
    data,
    metric_definitions,
    threshold,
    experiment_order,
    add_plot_positions,
    summary_color,
    figure_dpi,
    active_metric_names=None,
):
    """Plot full-frame technical fractions for every experiment-fish sample."""
    active_metric_names = _validate_active_metric_names(
        metric_definitions,
        active_metric_names,
    )
    order = experiment_order(data)
    positioned = add_plot_positions(data, order)
    fig_width = max(13, 0.8 * len(order) + 3)
    fig, axes = plt.subplots(
        len(metric_definitions),
        1,
        figsize=(fig_width, 14),
        dpi=figure_dpi,
        sharex=True,
        squeeze=False,
    )
    axes = axes.ravel()

    for ax, (metric_name, metric_info) in zip(axes, metric_definitions.items()):
        value_column = metric_info["column"]
        finite = positioned.loc[positioned[value_column].notna()]
        ax.scatter(
            finite["_plot_x"],
            finite[value_column],
            s=30,
            color=metric_info["color"],
            alpha=0.5,
            edgecolor="white",
            linewidth=0.35,
            zorder=2,
        )
        for x_position, experiment_label in enumerate(order):
            values = pd.to_numeric(
                data.loc[data["experiment_label"].eq(experiment_label), value_column],
                errors="coerce",
            ).dropna()
            if values.empty:
                continue
            q1, median, q3 = np.percentile(values, [25, 50, 75])
            ax.errorbar(
                x_position,
                median,
                yerr=np.array([[median - q1], [q3 - median]]),
                fmt="D",
                markersize=4.5,
                color=summary_color,
                ecolor=summary_color,
                elinewidth=1.2,
                capsize=3,
                zorder=4,
            )
        ax.axhline(
            threshold,
            color=metric_info["color"],
            linestyle="--",
            linewidth=1.5,
            label=f"strict flag cutoff > {threshold:g}",
        )
        ax.set_yscale("symlog", linthresh=threshold, linscale=1)
        ax.set_ylim(bottom=0)
        ax.set_ylabel(metric_info["label"])
        if metric_name not in active_metric_names:
            ax.set_title("Secondary diagnostic; not used for active technical QC")
        ax.legend(frameon=False, loc="upper right")
        sns.despine(ax=ax)

    axes[-1].set_xticks(np.arange(len(order)))
    axes[-1].set_xticklabels(order, rotation=90)
    axes[-1].set_xlabel("Experiment")
    fig.suptitle("Full-frame technical trajectory QC by experiment", fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.98])
    return fig, axes


def plot_si_with_technical_flags(
    data,
    technical_metrics,
    experiment_order,
    add_plot_positions,
    unflagged_color,
    summary_color,
    figure_dpi,
    figure_height,
    final_si_y_limits=None,
):
    """Plot SI with independent full-frame technical-QC overlays."""
    order = experiment_order(data)
    positioned = add_plot_positions(data, order)
    complete_si = positioned.loc[positioned["si"].notna()].copy()
    fig_width = max(11, 0.9 * len(order) + 3)
    fig, ax = plt.subplots(figsize=(fig_width, figure_height), dpi=figure_dpi)
    ax.scatter(
        complete_si["_plot_x"],
        complete_si["si"],
        s=38,
        color=unflagged_color,
        alpha=0.58,
        edgecolor="white",
        linewidth=0.45,
        zorder=2,
    )
    sns.pointplot(
        data=complete_si,
        x="experiment_label",
        y="si",
        order=order,
        color=summary_color,
        errorbar="sd",
        linestyle="-",
        markers="D",
        capsize=0.12,
        ax=ax,
    )

    for metric_name, metric_info in technical_metrics.items():
        metric_rows = complete_si.loc[complete_si[f"{metric_name}_technical_flag"]]
        ax.scatter(
            metric_rows["_plot_x"],
            metric_rows["si"],
            s=metric_info["marker_size"],
            marker=metric_info["marker"],
            facecolors="none",
            edgecolors=metric_info["color"],
            linewidths=1.8,
            zorder=6,
        )

    for x_position, experiment_label in enumerate(order):
        experiment_data = data.loc[data["experiment_label"].eq(experiment_label)]
        annotations = [
            (1.20, f'tech={int(experiment_data["technical_qc_flag"].sum())}', "#4D004B", True),
        ]
        annotations.extend(
            (
                1.165 - 0.035 * index,
                f'{info["abbreviation"]}='
                f'{int(experiment_data[f"{name}_technical_flag"].sum())}',
                info["color"],
                False,
            )
            for index, (name, info) in enumerate(technical_metrics.items())
        )
        for y_position, label, color, bold in annotations:
            ax.text(
                x_position,
                y_position,
                label,
                transform=ax.get_xaxis_transform(),
                ha="center",
                va="bottom",
                fontsize=7.2 if bold else 6.8,
                fontweight="bold" if bold else "normal",
                color=color,
            )

    legend_handles = [
        Line2D(
            [0], [0], marker="o", linestyle="none",
            markerfacecolor=unflagged_color, markeredgecolor="white",
            label="all fish", markersize=7,
        )
    ]
    for metric_info in technical_metrics.values():
        legend_handles.append(
            Line2D(
                [0], [0], marker=metric_info["marker"], linestyle="none",
                markerfacecolor="none", markeredgecolor=metric_info["color"],
                markeredgewidth=1.8,
                label=metric_info["label"] + " (technical)", markersize=9,
            )
        )

    ax.axhline(0, color="0.35", linestyle=":", linewidth=1)
    ax.set_xlabel("Experiment")
    ax.set_ylabel("Shoaling index")
    if final_si_y_limits is not None:
        y_limits = tuple(map(float, final_si_y_limits))
        ax.set_ylim(*y_limits)
        below = np.isfinite(complete_si["si"]) & complete_si["si"].lt(y_limits[0])
        above = np.isfinite(complete_si["si"]) & complete_si["si"].gt(y_limits[1])
        technical_review = complete_si["technical_qc_flag"]
        ax.text(
            0.02,
            0.98,
            f"Hidden below: {int(below.sum())} points "
            f"({int((below & technical_review).sum())} technical-QC flagged)\n"
            f"Hidden above: {int(above.sum())} points "
            f"({int((above & technical_review).sum())} technical-QC flagged)",
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontsize=8,
            bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "none"},
        )
    ax.set_title(
        "Shoaling index with full-frame technical QC flags",
        y=1.26,
        pad=0,
    )
    ax.tick_params(axis="x", rotation=90)
    ax.legend(
        handles=legend_handles,
        title="QC overlay",
        frameon=False,
        bbox_to_anchor=(1.01, 1),
        loc="upper left",
    )
    sns.despine(ax=ax)
    fig.tight_layout()
    return fig, ax
