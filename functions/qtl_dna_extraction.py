"""Read-only sample matching and fish-level summaries for QTL DNA extraction."""

from pathlib import Path
import re

import numpy as np
import pandas as pd


CONCENTRATION_COLUMN = 'Nanodrop Conc(ng/ul)'
YIELD_COLUMN = 'Yield (\u00b5g)'


def _integers(values, label):
    numbers = pd.to_numeric(values, errors='coerce')
    if not (np.isfinite(numbers) & numbers.mod(1).eq(0)).all():
        raise ValueError(f'{label} must contain finite integer identifiers.')
    return numbers.astype(int)


def _roster(row):
    for column in ('anIDAll', 'anNr'):
        value = row.get(column)
        if pd.notna(value) and str(value).strip():
            text = str(value).strip()
            if ':' in text:
                bounds = _integers(pd.Series(text.split(':')), 'Roster bounds')
                if len(bounds) != 2 or bounds.iloc[1] < bounds.iloc[0]:
                    raise ValueError(f'Invalid animal roster: {text}')
                return np.arange(bounds.iloc[0], bounds.iloc[1] + 1)
            return _integers(pd.Series(re.split(r'[\s,]+', text)), 'Roster').to_numpy()
    raise ValueError(f'Missing animal roster for {row["folder"]}.')


def load_qtl_dna_samples(workbook, processing_settings_csv, summary_dir=None):
    """Return every F2 workbook row, matched to recording and size by global QTLID.

    The workbook's anNr crosswalk resolves ordered recording rosters to QTLID;
    summary animalIndex/animalID are never treated as global sample identifiers.
    Missing summary files or nonpositive sizes remain missing, without removing
    concentration or yield measurements. Ambiguous identity or conflicting sizes fail.
    """
    samples = pd.read_excel(workbook, sheet_name=0)
    required = {'anNr', 'QTLID', 'LarschID', 'genotype', 'line', 'expNr',
                'expDate', 'status_sequencing', CONCENTRATION_COLUMN, YIELD_COLUMN}
    missing = required - set(samples)
    if missing:
        raise ValueError(f'DNA worksheet is missing columns: {sorted(missing)}')
    samples = samples.loc[
        samples['genotype'].astype('string').str.strip().str.casefold().eq('f2')
    ].copy()
    if samples.empty:
        raise ValueError('The first worksheet contains no F2 fish.')
    samples['anNr'] = _integers(samples['anNr'], 'Workbook anNr')
    samples['expNr'] = _integers(samples['expNr'], 'Workbook expNr')
    samples['QTLID'] = samples['QTLID'].astype('string').str.strip().replace('', pd.NA)
    for key in ('anNr', 'QTLID'):
        if samples[key].isna().any() or samples[key].duplicated().any():
            raise ValueError(f'F2 workbook {key} must be present and unique.')
    samples['expDate'] = pd.to_datetime(samples['expDate'], errors='raise')
    concentration = pd.to_numeric(samples[CONCENTRATION_COLUMN], errors='coerce')
    samples['dna_concentration_ng_ul'] = concentration.where(np.isfinite(concentration))
    # The workbook stores total yield in micrograms; plots and thresholds use ng.
    yield_ng = pd.to_numeric(samples[YIELD_COLUMN], errors='coerce') * 1000
    samples['dna_yield_ng'] = yield_ng.where(np.isfinite(yield_ng))

    settings = pd.read_csv(processing_settings_csv)
    summary_dir = Path(summary_dir or Path(processing_settings_csv).parent)
    mappings = []
    sizes = []
    for _, row in settings.iterrows():
        roster = _roster(row)
        mapping = pd.DataFrame({'anNr': roster})
        mapping['experiment'] = str(row['folder']).strip()
        mapping['setup'] = str(row['setup']).strip().removesuffix('.0')
        # Normalize Windows separators before extracting a stem on any platform.
        stem = Path(str(row['txtPath']).replace('\\', '/')).stem
        paths = sorted(summary_dir.glob(stem + '*siSummary_epi5.0.csv'))
        if len(paths) > 1:
            raise ValueError(f'Ambiguous summary files for {stem}: {paths}')
        mapping['summary_available'] = bool(paths)
        mappings.append(mapping)
        if not paths:
            continue
        summary = pd.read_csv(paths[0], usecols=['animalIndex', 'anSize'])
        indices = _integers(summary['animalIndex'], 'Summary animalIndex')
        if not indices.between(0, len(roster) - 1).all():
            raise ValueError(f'Out-of-range animalIndex in {paths[0].name}.')
        summary['anNr'] = roster[indices.to_numpy()]
        summary['anSize'] = pd.to_numeric(summary['anSize'], errors='coerce')
        counts = summary.groupby('anNr')['anSize'].nunique()
        if counts.gt(1).any():
            raise ValueError(f'Conflicting episode-level sizes in {paths[0].name}.')
        sizes.append(summary.groupby('anNr', as_index=False)['anSize'].first())

    if not mappings:
        raise ValueError('Processing settings contain no experiment rosters.')
    mappings = pd.concat(mappings, ignore_index=True)
    if mappings['anNr'].duplicated().any():
        raise ValueError('Animal rosters overlap across processing-settings recordings.')
    identity = samples[['anNr', 'QTLID']]
    matched = mappings.merge(identity, on='anNr', how='inner', validate='one_to_one')
    if sizes:
        size_table = pd.concat(sizes, ignore_index=True)
        matched = matched.merge(size_table, on='anNr', how='left', validate='one_to_one')
    else:
        matched['anSize'] = np.nan
    valid_size = np.isfinite(matched['anSize']) & matched['anSize'].gt(0)
    matched['anSize'] = matched['anSize'].where(valid_size)
    samples = samples.merge(
        matched.drop(columns='anNr'), on='QTLID', how='left', validate='one_to_one',
        indicator='recording_match',
    )
    samples['summary_available'] = samples['summary_available'].eq(True)
    samples['experiment_label'] = (
        'Q' + samples['expNr'].astype(str) + ' · ' + samples['line'].astype(str)
        + ' · s' + samples['setup'].fillna('?')
        + '\n' + samples['expDate'].dt.strftime('%d-%m-%Y')
    )
    return samples.sort_values(['expDate', 'expNr', 'QTLID']).reset_index(drop=True)


def summarize_qtl_dna(samples, threshold_ng_ul=3.0):
    """Include zero-measurement experiments and use measured fish as denominator."""
    return _summarize_qtl_dna(
        samples, 'dna_concentration_ng_ul', threshold_ng_ul, 'ng_ul', 'concentration',
    )


def filter_qtl_dna_yield_experiments(samples):
    """Exclude recordings whose measured yields are all zero; keep missing-only groups."""
    groups = ['expNr', 'expDate', 'line', 'experiment', 'setup', 'experiment_label']
    yields = samples.groupby(groups, dropna=False, sort=False)['dna_yield_ng']
    measured = yields.transform('count').gt(0)
    all_zero = yields.transform(lambda values: values.dropna().eq(0).all())
    return samples.loc[~(measured & all_zero)].copy()


def summarize_qtl_dna_yield(samples, threshold_ng=30.0):
    """Summarize yield independently of concentration, with an inclusive ng cutoff."""
    return _summarize_qtl_dna(samples, 'dna_yield_ng', threshold_ng, 'ng', 'yield')


def _summarize_qtl_dna(samples, value_column, threshold, unit, metric):
    data = samples.assign(
        measured=samples[value_column].notna(),
        size_available=samples['anSize'].notna(),
        complete_pair=samples[value_column].notna() & samples['anSize'].notna(),
        meets_threshold=samples[value_column].ge(threshold),
        unmatched=samples['recording_match'].eq('left_only'),
        sequencing_included=samples['status_sequencing'].eq('included'),
        sequencing_excluded=samples['status_sequencing'].eq('excluded'),
    )
    groups = ['expNr', 'expDate', 'line', 'experiment', 'setup', 'experiment_label']
    result = data.groupby(groups, dropna=False, sort=False).agg(
        n_f2=('QTLID', 'size'), n_measured=('measured', 'sum'),
        n_size_available=('size_available', 'sum'), n_complete_pairs=('complete_pair', 'sum'),
        n_unmatched=('unmatched', 'sum'), n_meets_threshold=('meets_threshold', 'sum'),
        n_sequencing_included=('sequencing_included', 'sum'),
        n_sequencing_excluded=('sequencing_excluded', 'sum'),
        **{f'mean_{unit}': (value_column, 'mean'),
           f'sd_{unit}': (value_column, 'std')},
    ).reset_index()
    result[f'n_missing_{metric}'] = result['n_f2'] - result['n_measured']
    result['n_missing_size'] = result['n_f2'] - result['n_size_available']
    result['percent_meets_threshold'] = (
        100 * result['n_meets_threshold'] / result['n_measured'].replace(0, np.nan)
    )
    return result
