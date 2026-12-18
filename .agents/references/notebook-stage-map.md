# Notebook Stage Map

Purpose: route notebook and figure work without reading entire notebooks first.

Use this file for tasks involving `Analyses/*.ipynb`, `legacy/DeprecatedAnalyses/LarschAndBaier2018/*.ipynb`, figure composition, or notebook-specific reruns.

## Workflow groups

1. Historical paper reproduction
   - Entry: `legacy/DeprecatedAnalyses/LarschAndBaier2018/2018_00_GenerateAllFigures.ipynb`.
   - Related notebooks: `2018_BM_*` and `composeFigure*.ipynb`.
   - Purpose: load analysis outputs, run panel-specific statistics/plots, compose final figures.

2. Active analyses
   - Entries: `Analyses/Selection/ShoalingSelectionAnalysis_2025_slim_clean.ipynb`, `Analyses/Selection/ShoalingSelectionAnalysis_2025History.ipynb`, `Analyses/Selection/LoomAnalysisCR.ipynb`, `Analyses/QTLmapping/ShoalingQTLMappingAnalysis_2026.ipynb`, `Analyses/QTLmapping/QTLQualityControl.ipynb`, `Analyses/QTLmapping/QTLRecordingQC.ipynb`, `Analyses/QTLmapping/QTLMetadataExclusions.ipynb`, `Analyses/QTLmapping/LoomAnalysis_QTL.ipynb`, `Analyses/QTLmapping/DNAExtraction_QTL.ipynb`, and `Analyses/Dish-useAnalysis.ipynb`.
   - Purpose: current selection and selection history, QTL mapping, fish-level QTL quality control, recording/trajectory-level QTL quality control, exclusion-aware QTL metadata export, multi-experiment loom responses, DNA extraction concentration/yield/size analysis, and dish-use summaries.
   - Inactive notebooks formerly in `Analyses/old/` and `Analyses/others/` are now in `legacy/Analyses/old/` and `legacy/Analyses/others/`. Use `legacy/README.md` and `legacy/move-manifest.csv` to find archived workflows and helpers.

3. Helper-backed notebook work
   - Owners: `functions/notebookHelper.py`, `functions/dish_use.py`, `functions/joh_loom_helpers.py`, `functions/plotFunctions_joh.py`, and `functions/paperFigureProps.py`. Archive-only carryover, slowdown, and vector-field helpers live in `legacy/functions/`.
   - Use active helpers for repeated loading, statistics, and plotting idioms; archived helpers belong to their historical workflows.
   - Dish-use analysis: `Analyses/Dish-useAnalysis.ipynb` and QTL QC use `functions.dish_use.analyze_dish_use` for sampled-frame occupancy and evenness. QTL QC additionally uses its thresholded inaccessible-dish proportion and median inaccessible-bin distance, with a notebook setting controlling the inclusive per-bin sample cutoff. `grid_side_length` is cells per axis; `dish_bin_count` and `visited_bin_count` count eligible and visited bins. The dish notebook requires ROI geometry for raw loading and reads current or legacy radius fields on cache hits; QTL retains its separate trajectory-loader and cache conventions.
   - Recording QC: `Analyses/QTLmapping/QTLRecordingQC.ipynb` owns a self-contained QTL summary/window loader, a side-effect-free per-experiment video-duration/frame-count check, a six-bin final-30-minute tracking review, the fixed-window full-frame technical trajectory analysis, active-metric selection, pooled and Sel1/Sel3 SI correlations, and one-second occupancy heatmaps for active strict technical-QC flags. `functions/technical_trajectory_qc.py` owns full-frame and tail-window counts, fractions, caching, active-only aggregation, and technical-QC plots. Inactive full-frame metrics remain secondary diagnostics; the tail review retains per-fish diagnostics and reports per-experiment early-to-late change; neither review excludes recordings.
   - Metadata exclusions: `Analyses/QTLmapping/QTLMetadataExclusions.ipynb` preserves the user-provided `MetaData_QTL.xlsx` `AllAn` rows and columns, combines canonical fish-QC exclusions, active recording-QC flags, and user-listed manual experiments by `anNr`, and appends exclusion status and provenance before exporting CSV summaries.
   - DNA extraction: `Analyses/QTLmapping/DNAExtraction_QTL.ipynb` reads the first worksheet of the Karine/Behavior DNA workbook and plots primary Nanodrop concentration and total DNA yield by recording and versus estimated size. Workbook `Yield (µg)` values convert to ng with an inclusive 30 ng threshold; concentration retains its 3 ng/µL threshold. Yield analysis excludes recordings whose measured yields are all zero and removes every remaining zero-yield sample before its summaries and plots. `functions/qtl_dna_extraction.py` maps local summary indices through ordered rosters to global `QTLID`, verifies episode-invariant sizes, and summarizes all-date F2 coverage without sequencing exclusions. This workflow writes under `ARTIFACT_ROOT/results/dna_extraction_qtl/`, outside the repository, following the shared output convention.

4. Looming animal-response analysis
   - Active entries: `Analyses/Selection/LoomAnalysisCR.ipynb`/`Analyses/QTLmapping/LoomAnalysis_QTL.ipynb` for metadata-selected multi-experiment cohorts. The single-recording `legacy/Analyses/old/LoomingAnimalResponseAnalysis.ipynb` is inactive.
   - Input: a raw primary-2026 animal trajectory file with embedded stimulus columns; the notebook derives sided closed-loop trials from `CLfull###L/R`, `CLsemi###L/R`, and November's `CLsemi150L/R###` labels. The new format's final three digits give the maximum size; original episode IDs are retained, and size/side conditions share chronological repeat indexing across formats. Unsided `CLsemi###` blocks are split into trials at each positive-size pulse.
   - Purpose: inspect trial-specific orientation, raw linear/angular velocity, trial timing, fish-level pre-loom mean and post-loom maximum velocity, actual rotated trajectories, legacy center-distance traces, and baseline/response escape metrics. Both active loom notebooks expose sliding velocity window size (30 frames), slide step (10 frames), pre-onset duration (2 seconds), and post-onset duration (4 seconds); each summary uses only full windows within its own period, with no onset-crossing windows.
   - Legacy alignment: reusable extraction uses a fixed `epFrame=150` onset within each CL block, the legacy rotation convention, no L/R mirroring, and raw-coordinate baseline/response displacement metrics. The notebook owns the analysis settings and display composition; `functions/joh_loom_helpers.py` owns loading, trial parsing, extraction, and legacy metric semantics.
   - Multi-experiment semantics: `LoomAnalysisCR.ipynb` selects experiments dynamically from `MetaData_CR.xlsx`, reduces each recording before combining experiments, aligns repeats with a one-based condition-trial index, and treats experiments as equally weighted replicates. Its global plot switch selects either exact pooled-fish cache rows or experiment-level genotype summaries derived from `AllAn` animal IDs.
   - QTL SI correlation: `ShoalingQTLMappingAnalysis_2026.ipynb` exports its already calculated `dfEpiAn` SI values and `AllAn.QTLID` to `ARTIFACT_ROOT/results/qtl_mapping/qtl_shoaling_index.csv` outside the repository; the loom reader uses that same location. Rerun through its export cell before the final `LoomAnalysis_QTL.ipynb` section. That section matches F2 fish by QTLID, selects SI episode `02k20f`, and correlates SI with the mean of available finite, nonnegative unsided `CLsemi030` trial maxima. It uses the existing experiment-duration filter, adds no five-valid-trial or baseline requirement, and displays coverage plus Sel1/Sel3 Pearson panels coloured by line. Export/import and matching live directly in the respective notebooks; loom caches are unchanged.

## Key outputs

- Active plot exports are PDF-only in flat `results/<workflow>/` folders beneath the notebook's local `ARTIFACT_ROOT`; settings, summaries and notebook-configured caches use flat `processing/<workflow>/` folders. See `canonical-outputs.md` for names, cross-workflow readers and helper-cache exceptions. Existing files must be copied manually or regenerated.
- Archived vector-field plots from `legacy/functions/vector_field_analysis.py`, including vector-field and attraction/thigmotaxis images.
- Downstream tables loaded from `*_siSummary_epi*.csv`, `*MapData.npy`, and size files.
- Loom notebook outputs are in-memory figures/tables; no canonical output file or summary-writer stage is registered for `LoomingAnimalResponseAnalysis.ipynb`.
- `LoomAnalysisCR.ipynb` and `LoomAnalysis_QTL.ipynb` write seven notebook-specific per-experiment `csv.gz` cache tables: five sided tables plus unsided fish-level response and maximum-velocity tables. JSON settings sidecars validate each derived cache set; schema version 9 rebuilds older caches for sliding velocity windows and the two-second pre-loom mean, retaining November-format looms, table schemas, and cache filenames. All four effective sliding-window settings participate in cache validation. These are not canonical pipeline outputs.

## Navigation notes

- Read `canonical-outputs.md` before changing notebook assumptions about generated file names or columns.
- If a notebook contains reusable transformations, move them to the owning module only when the task requires a refactor.
- For plot changes, render or inspect the resulting artifact before claiming success.
