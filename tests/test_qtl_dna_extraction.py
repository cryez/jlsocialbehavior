from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from functions.qtl_dna_extraction import (
    YIELD_COLUMN, load_qtl_dna_samples, summarize_qtl_dna, summarize_qtl_dna_yield,
)


class QtlDnaExtractionTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1] / 'tmp'
        root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.settings_path = self.directory / 'processingSettings.csv'
        self.settings = pd.DataFrame({
            'folder': ['recording_a', 'recording_b'], 'setup': [1, 2],
            'anNr': ['101:102', '201,202'],
            'txtPath': ['C:\\raw\\a.csv', 'C:\\raw\\b.csv'],
        })
        self.settings.to_csv(self.settings_path, index=False)
        self.metadata = pd.DataFrame({
            'anNr': [101, 102, 201, 202, 203],
            'QTLID': ['Q1_A1', 'Q1_A2', 'Q2_A1', 'Q2_A2', 'Q1_A1'],
            'LarschID': [1, 2, 3, 4, 5], 'genotype': ['F2'] * 4 + ['esc'],
            'line': ['Sel1A'] * 5, 'expNr': [1, 1, 2, 2, 2],
            'expDate': ['2026-05-11'] * 2 + ['2026-06-26'] * 3,
            'status_sequencing': ['excluded', 'included', 'included', 'included', 'na'],
            'Nanodrop Conc(ng/ul)': [3.0, 'N/A', 0.0, 8.0, 99.0],
            'Nanodrop Conc(ng/ul).1': [100.0] * 5,
            YIELD_COLUMN: [0.03, 0.06, 0.0, 'N/A', 99.0],
        })
        self.write_summary('a', [5.0, 6.0, 5.0, 6.0])
        self.write_summary('b', [7.0, 8.0, 7.0, 8.0])

    def write_summary(self, stem, sizes):
        pd.DataFrame({
            'animalIndex': [0, 1, 0, 1], 'anSize': sizes,
        }).to_csv(self.directory / f'{stem}_siSummary_epi5.0.csv', index=False)

    def load(self):
        with patch('functions.qtl_dna_extraction.pd.read_excel', return_value=self.metadata):
            return load_qtl_dna_samples('unused.xlsx', self.settings_path)

    def test_global_identity_and_repeated_episodes(self):
        samples = self.load()
        self.assertEqual(len(samples), 4)
        self.assertEqual(samples.set_index('QTLID')['anSize'].to_dict(), {
            'Q1_A1': 5.0, 'Q1_A2': 6.0, 'Q2_A1': 7.0, 'Q2_A2': 8.0,
        })
        self.assertTrue(samples['recording_match'].eq('both').all())

    def test_primary_only_all_dates_and_excluded_fish(self):
        samples = self.load().set_index('QTLID')
        self.assertEqual(samples.loc['Q1_A1', 'dna_concentration_ng_ul'], 3)
        self.assertEqual(samples.loc['Q1_A1', 'status_sequencing'], 'excluded')
        self.assertTrue(np.isnan(samples.loc['Q1_A2', 'dna_concentration_ng_ul']))
        self.assertEqual(samples.loc['Q2_A1', 'dna_concentration_ng_ul'], 0)

    def test_threshold_equality_and_measured_denominator(self):
        summary = summarize_qtl_dna(self.load()).set_index('expNr')
        self.assertEqual(summary.loc[1, 'n_meets_threshold'], 1)
        self.assertEqual(summary.loc[1, 'percent_meets_threshold'], 100)
        self.assertEqual(summary.loc[2, 'percent_meets_threshold'], 50)
        self.assertEqual(summary.loc[1, 'n_missing_concentration'], 1)
        self.assertEqual(summary.loc[1, 'n_sequencing_excluded'], 1)

    def test_empty_experiment_is_reported_without_zero_imputation(self):
        self.metadata.loc[:1, 'Nanodrop Conc(ng/ul)'] = np.nan
        summary = summarize_qtl_dna(self.load()).set_index('expNr')
        self.assertEqual(summary.loc[1, 'n_measured'], 0)
        self.assertTrue(np.isnan(summary.loc[1, 'percent_meets_threshold']))

    def test_yield_conversion_and_independent_coverage(self):
        samples = self.load()
        values = samples.set_index('QTLID')['dna_yield_ng']
        self.assertEqual(values.loc['Q1_A1'], 30)
        self.assertEqual(values.loc['Q1_A2'], 60)
        self.assertEqual(values.loc['Q2_A1'], 0)
        self.assertTrue(np.isnan(values.loc['Q2_A2']))
        summary = summarize_qtl_dna_yield(samples).set_index('expNr')
        self.assertEqual(summary.loc[1, 'n_measured'], 2)
        self.assertEqual(summary.loc[1, 'n_complete_pairs'], 2)
        self.assertEqual(summary.loc[1, 'n_meets_threshold'], 2)
        self.assertEqual(summary.loc[1, 'percent_meets_threshold'], 100)
        self.assertEqual(summary.loc[1, 'mean_ng'], 45)
        self.assertAlmostEqual(summary.loc[1, 'sd_ng'], np.std([30, 60], ddof=1))
        self.assertEqual(summary.loc[1, 'n_sequencing_excluded'], 1)
        self.assertEqual(summary.loc[2, 'n_missing_yield'], 1)
        self.assertEqual(summary.loc[2, 'percent_meets_threshold'], 0)

    def test_invalid_yield_is_missing_without_zero_imputation(self):
        self.metadata[YIELD_COLUMN] = [np.inf, -np.inf, 'invalid', np.nan, 99]
        samples = self.load()
        self.assertTrue(samples['dna_yield_ng'].isna().all())
        summary = summarize_qtl_dna_yield(samples)
        self.assertEqual(len(summary), 2)
        self.assertTrue(summary['n_measured'].eq(0).all())
        self.assertTrue(summary['n_missing_yield'].eq(2).all())
        self.assertTrue(summary[['mean_ng', 'sd_ng', 'percent_meets_threshold']].isna().all().all())

    def test_yield_missing_size_keeps_experiment_measurement(self):
        self.write_summary('a', [0, 6, 0, 6])
        summary = summarize_qtl_dna_yield(self.load(), threshold_ng=45).set_index('expNr')
        self.assertEqual(summary.loc[1, 'n_measured'], 2)
        self.assertEqual(summary.loc[1, 'n_complete_pairs'], 1)
        self.assertEqual(summary.loc[1, 'n_meets_threshold'], 1)
        self.assertEqual(summary.loc[1, 'percent_meets_threshold'], 50)

    def test_missing_summary_preserves_concentration(self):
        (self.directory / 'b_siSummary_epi5.0.csv').unlink()
        samples = self.load().set_index('QTLID')
        self.assertEqual(samples.loc['Q2_A2', 'dna_concentration_ng_ul'], 8)
        self.assertTrue(np.isnan(samples.loc['Q2_A2', 'anSize']))
        self.assertFalse(samples.loc['Q2_A2', 'summary_available'])

    def test_nonpositive_size_is_missing_and_unmatched_fish_retained(self):
        self.write_summary('a', [0, 6, 0, 6])
        self.metadata.loc[3, 'anNr'] = 999
        samples = self.load().set_index('QTLID')
        self.assertTrue(np.isnan(samples.loc['Q1_A1', 'anSize']))
        self.assertEqual(samples.loc['Q2_A2', 'recording_match'], 'left_only')
        self.assertEqual(samples.loc['Q2_A2', 'dna_concentration_ng_ul'], 8)

    def test_duplicate_f2_id_rejected(self):
        self.metadata.loc[2, 'QTLID'] = 'Q1_A1'
        with self.assertRaisesRegex(ValueError, 'QTLID must be present and unique'):
            self.load()

    def test_overlapping_rosters_rejected(self):
        self.settings.loc[1, 'anNr'] = '101:102'
        self.settings.to_csv(self.settings_path, index=False)
        with self.assertRaisesRegex(ValueError, 'rosters overlap'):
            self.load()

    def test_conflicting_sizes_rejected(self):
        self.write_summary('a', [5, 6, 5.1, 6])
        with self.assertRaisesRegex(ValueError, 'Conflicting episode-level sizes'):
            self.load()

    def test_fractional_local_index_rejected(self):
        path = self.directory / 'a_siSummary_epi5.0.csv'
        pd.DataFrame({'animalIndex': [0.5], 'anSize': [5]}).to_csv(path, index=False)
        with self.assertRaisesRegex(ValueError, 'integer identifiers'):
            self.load()


if __name__ == '__main__':
    unittest.main()
