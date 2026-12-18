# Canonical Outputs

Purpose: identify authoritative output writers and avoid downstream schema drift.

Use this file before changing filenames, columns, array shapes, cache behavior, rerun logic, or notebook assumptions about generated artifacts.

## Social behavior outputs

- `*_siSummary_epi<episodeDur>.csv`
  - Writer: `models/experiment.py`.
  - Created from per-animal/per-episode statistics.
  - Current fields include identifiers, partner, `si`, episode/time fields, age, average speed, smoothed speed, animal size, thigmotaxis, bout duration, leadership, and sync metrics.

- `*MapData.npy`
  - Writer: `models/experiment.py`.
  - Depends on `SaveNeighborhoodMaps` and `filteredMaps`.
  - Contains neighborhood, speed, and turn maps for data and shifted controls.

- `*_anSize.csv`
  - Writers: `models/experiment.py`, `functions/getAnimalSizeFromVideo.py`, `functions/video_functions.py`.
  - Represents cached animal size estimates from video frames.

- `anSizeAll.csv`
  - Documented by `models/experiment_set.py` as aggregate size output.
  - Before changing behavior, find the current writer in helpers/notebooks.

## Notebook and figure outputs

- `Analyses/QTLmapping/ShoalingQTLMappingAnalysis_2026.ipynb` writes `ARTIFACT_ROOT/results/qtl_mapping/qtl_shoaling_index.csv` outside the repository directly from its existing `dfEpiAn` SI calculation, preserving the current cohort and every calculated episode/genotype. Columns are `QTLID`, `episode`, `si`, `anNr`, `experiment`, `line`, `setup`, `genotype`, `date`, and `lineSet`; `(QTLID, episode)` is unique. `animalIndex` already represents global `AllAn.anNr` at this stage; the export attaches `AllAn.QTLID` and source-recording provenance without recalculating SI. The final section of `LoomAnalysis_QTL.ipynb` reads this export, selects bout-like-dot episode `02k20f`, and joins fish by QTLID with recording/anNr consistency checks. The writer uses its existing `outputDir`; the loom reader uses the same `ARTIFACT_ROOT` destination.
- `Analyses/QTLmapping/DNAExtraction_QTL.ipynb` writes `ARTIFACT_ROOT/results/dna_extraction_qtl/` artifacts outside the repository: `qtl_dna_samples.csv` (all F2 workbook rows plus primary numeric concentration, numeric `dna_yield_ng` converted from `Yield (µg)`, matched recording/setup, `anSize` in mm, and matching coverage), `qtl_dna_by_experiment.csv` (coverage, sequencing-label counts, mean/SD, and inclusive 3 ng/µL threshold counts/percentages), `qtl_dna_concentration_by_experiment.pdf`, `qtl_dna_concentration_vs_animal_size.pdf`, `qtl_dna_yield_by_experiment.csv` (yield-specific coverage, mean/SD in ng, and inclusive 30 ng threshold counts/percentages), `qtl_dna_yield_by_experiment.pdf`, and `qtl_dna_yield_vs_animal_size.pdf`. Yield is multiplied by 1,000 from workbook micrograms; its measured-fish denominator is independent of concentration availability. Yield summaries and both yield figures exclude recordings with at least one numeric yield whose numeric yields are all zero; all remaining zero-yield samples are also excluded before yield summaries, threshold percentages, correlation and plotting; missing-only recordings remain in coverage summaries. The full sample export and concentration analysis retain their original coverage. Inputs are the first worksheet of `Karine/Behavior/MetaData_QTL_NEW_with_exclusions_DNA_081226_foranalysis_CR.xlsx` and existing QTL settings/summary CSVs. No secondary Nanodrop substitution, date cutoff, or exclusion filter is applied; settings/summaries are read in place. This destination follows the shared artifact-root convention below; a notebook guard rejects output destinations inside the repository.
- Active notebook artifacts use `C:/Users/crodri19/larschpostdoc_analyses/selection_shoaling` as `ARTIFACT_ROOT`. Processing settings, summaries and notebook-configured caches write directly to `processing/<workflow>/`; exported tables and PDF-only plots write directly to `results/<workflow>/`, with no further subfolders. Workflow names are `selection`, `selection_history`, `qtl_mapping`, `qtl_quality_control`, `qtl_recording_qc`, `qtl_metadata_exclusions`, `dish_use`, `loom_selection`, `loom_qtl`, and `dna_extraction_qtl`.
- QC, recording QC, metadata exclusions and dish-use read QTL settings/summaries from `processing/qtl_mapping/`. Metadata exclusions reads its two QC inputs from `results/qtl_quality_control/` and `results/qtl_recording_qc/`; QTL mapping reads `dfEpiAn_selection.csv` from `results/selection/`. Both Loom notebooks keep display-only figures and use separate flat processing folders. History currently has no active result export.
- Only notebook-configured paths are relocated. Helper-written size/video caches (`*_anSize.csv`, `anSizeAll.csv`, `videoProps.pickle`) and temporary video frames retain their existing locations. Existing files are not migrated automatically. Saved notebook outputs can show old paths until rerun; inline raster displays remain supported.
- Historical `LarschAndBaier2018/output` style locations are described in `readme.md`; the notebook collection now lives in `legacy/DeprecatedAnalyses/LarschAndBaier2018/`.
- Notebook-generated figures are owned by the notebook stage unless the repeated plot logic lives in `functions/`.
- `legacy/functions/vector_field_analysis.py` writes named PNG outputs for vector-field, thigmotaxis, and attraction analyses.
- `Analyses/Dish-useAnalysis.ipynb` owns `occupancy_heatmap_grid_<folder>_<window>` PDF figures, `_metrics.csv`, and `_dish_evenness.csv`, plus `individual_dish_evenness_distribution_<folder>_<window>` PDF figures and `_dish_evenness_distribution.csv`. Bin-count columns remain `reachable_bin_count` and `visited_reachable_bin_count`. Its notebook-specific `.npz` trajectory caches write `dish_radius_mm`; readers also accept legacy `arena_radius_mm`, preferring the current field. Existing cache names and files are preserved. QTL QC retains its own cache schema and writes `spaceEvenness`, `inaccessible_dish_proportion`, `median_inaccessible_distance_to_center_mm`, `trajectory_valid_samples`, `trajectory_invalid_sample_proportion`, and `stationary_time_seconds` to its QC tables without changing cached arrays.
- `Analyses/QTLmapping/QTLQualityControl.ipynb` owns `qtl_quality_control_metrics.csv`, `qtl_quality_control_flagged.csv`, `qtl_quality_control_excluded.csv`, `qtl_quality_control_coverage.csv`, `qtl_quality_control_reference.csv`, and `qtl_quality_control_by_experiment.csv`. The metrics table contains all samples and all metric values, zMADs, group-specific raw thresholds, per-metric flags, active/secondary flag summaries, active-metric outlier scores, and categorical exclusion labels; the flagged and excluded tables are row subsets with the same schema. The experiment table contains one row per experiment and the minimum, median, and maximum of every registered raw QC metric across all samples, including flagged and excluded rows. The notebook also owns `qtl_qc_si_by_experiment_with_outliers` and `qtl_qc_si_by_experiment_with_exclusions` PDF figures; the exclusion figure summarizes retained samples and overlays excluded samples only.
- `Analyses/QTLmapping/QTLRecordingQC.ipynb` owns `qtl_technical_qc_metrics.csv`, `qtl_technical_qc_flagged.csv`, `qtl_tail_tracking_qc_by_fish.csv`, `qtl_tail_tracking_qc_by_experiment.csv`, `qtl_tail_tracking_qc_deterioration.csv`, `qtl_recording_video_duration_by_experiment` PDF, `qtl_tail_tracking_qc_final_30min` PDF, `qtl_technical_qc_metrics_by_experiment` PDF, `qtl_recording_qc_flagged_occupancy_heatmaps` PDF, `qtl_recording_qc_si_by_experiment_with_technical_flags` PDF, `qtl_recording_qc_si_correlations` PDF, and `qtl_recording_qc_si_correlations_by_selection_family` PDF outputs. `functions/technical_trajectory_qc.py` owns the independent hashed `technical_qc_*.npz` and `technical_tail_qc_*.npz` cache schemas. The duration figure uses side-effect-free video-container probing, the tail figure uses six five-minute tracking windows before each stored video end, and the occupancy and final SI figures use only metrics selected in `TECHNICAL_QC_FLAGGING_METRICS`. All registered metrics remain in the metrics CSV, diagnostic distributions, and pooled/family SI correlations.
- `Analyses/QTLmapping/QTLMetadataExclusions.ipynb` owns `MetaData_QTL_with_exclusions.csv` and `qtl_metadata_exclusion_summary_by_line.csv`. The metadata CSV preserves the user-provided `MetaData_QTL.xlsx` `AllAn` table and appends `excluded` (`excluded`, `included`, or `na`) plus `exclusion_source`; the summary reports those final counts per line. Inputs are the canonical fish-QC excluded subset, active recording-QC flagged subset, and a notebook-local manual experiment-ID list resolved through processing-settings rosters.

## Video and preprocessing outputs

- ROI files are owned by `functions/gui_circle.py` and discovery logic in `models/experiment.py`.
- Background/median/scale artifacts are owned by `functions/getMedVideo.py` and `functions/video_functions.py`.
- Historical split videos and rotated/preprocessed media are owned by wrappers in `legacy/root-scripts/` and preprocessing scripts in `legacy/scripts/`. Relocation preserves output filenames and schemas.

## Rules

- Change the writer first when output semantics are wrong.
- Verify the first downstream consumer when a writer output changes.
- Do not silently rename canonical outputs from notebooks or wrappers.
- Record meaningful output changes in the relevant workflow recent-changes log.
