from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import itertools
import json
import unittest

from openpyxl import load_workbook

import main
from utils.config import RunConfig
from utils.textproc import extract_localization_blocks


class SourceEdges(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.mod = self.root / 'mod'
        self.config = RunConfig(None, self.mod, self.root / 'out')
        self.fixture('building_groups', 'bg = { }')
        self.fixture('buildings', 'b1 = { building_group = bg production_method_groups = { profit } }')
        self.fixture('production_method_groups', 'profit = { production_methods = { make } }')
        self.fixture('production_methods', 'make = { building_modifiers = { workforce_scaled = { goods_output_profit_add = 4 } } }')
        self.fixture('goods', 'profit = { cost = 3 }')

    def fixture(self, group, content):
        path = self.mod / 'common' / group / 'mod.txt'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8-sig')

    def export(self):
        with patch.object(RunConfig, 'load', return_value=self.config), patch('sys.argv', ['main.py']):
            with redirect_stdout(StringIO()) as log:
                status = main.main()
        return status, log.getvalue()

    def table(self, pattern):
        book = load_workbook(next(self.config.output.glob(pattern)), read_only=True)
        try:
            header, *rows = book.active.values
            self.assertEqual(len(header), len(set(header)), header)
            return [dict(zip(header, row)) for row in rows]
        finally:
            book.close()

    def test_mod_keys_cannot_overwrite_metrics_or_method_columns(self):
        self.assertEqual(self.export()[0], 0)
        detail, = self.table('*_b1.xlsx')
        row, = self.table('00_*.xlsx')
        for record in (detail, row):
            self.assertEqual(record['利润'], 12)
            self.assertEqual(record['profit_profit'], 4)
        self.assertIn('make', detail.values())

    def test_repeated_groups_and_methods_do_not_multiply_rows(self):
        self.fixture('buildings', 'b1 = { building_group = bg production_method_groups = { profit profit } }')
        self.fixture('production_method_groups', 'profit = { production_methods = { make make alt } }')
        self.fixture('production_methods', 'make = { } alt = { }')
        self.assertEqual(self.export()[0], 0)
        self.assertEqual(len(self.table('00_*.xlsx')), 2)

    def test_bad_prerequisites_never_unlock_and_missing_groups_do_not_emit_zero_rows(self):
        self.fixture('production_methods', '''
            make = { }
            bad_scalar = { unlocking_production_methods = typo }
            bad_block = { unlocking_production_methods = { unexpected = 42 } }
        ''')
        self.fixture('production_method_groups', 'profit = { production_methods = { make bad_scalar bad_block } }')
        self.fixture('buildings', '''
            b1 = { building_group = bg production_method_groups = { profit } }
            b2 = { building_group = bg production_method_groups = { missing } }
        ''')
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('missing', log)
        self.assertEqual([(r['建筑'], r['基础']) for r in self.table('00_*.xlsx')], [('b1', 'make')])

    def test_repeated_reference_fields_keep_distinct_valid_options(self):
        self.fixture('production_methods', 'make = { } alt = { }')
        self.fixture('production_method_groups', """
            profit = { production_methods = { make } production_methods = { alt make missing } }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('missing', log)
        self.assertEqual([row['基础'] for row in self.table('00_*.xlsx')], ['make', 'alt'])

    def test_building_limit_is_checked_before_product_and_unlock_filter(self):
        self.fixture('buildings', """
            large = { building_group = bg production_method_groups = { g1 g2 } }
            small = { building_group = bg production_method_groups = { g1 } }
        """)
        self.fixture('production_methods', """
            make = { }
            blocked = { unlocking_production_methods = { missing } }
        """)
        self.fixture('production_method_groups', """
            g1 = { production_methods = { make blocked } }
            g2 = { production_methods = { make blocked } }
        """)
        directory = self.root / 'config'
        directory.mkdir()
        (directory / 'warning_settings.json').write_text('{}')
        for limit, buildings, enumerated in [(2, ['small'], 1), (4, ['large', 'small'], 2)]:
            with self.subTest(limit=limit):
                settings = {'MOD_PATH': 'mod', 'MAX_COMBINATIONS_PER_BUILDING': limit}
                (directory / 'config.json').write_text(json.dumps(settings))
                with redirect_stdout(StringIO()):
                    self.config = RunConfig.load(self.root, self.root)
                with patch('models.calculator.itertools.product', wraps=itertools.product) as product:
                    status, log = self.export()
                self.assertEqual(status, 0)
                self.assertEqual(product.call_count, enumerated)
                self.assertEqual([r['建筑'] for r in self.table('00_*.xlsx')], buildings)
                if limit == 2:
                    self.assertIn('超过上限 2', log)
                    self.assertFalse(list(self.config.output.glob('*_large.xlsx')))

    def test_default_boundary_10000_and_10001(self):
        self.fixture('buildings', """
            fits = { building_group = bg production_method_groups = { g100 g100b } }
            over = { building_group = bg production_method_groups = { g73 g137 } }
        """)
        methods = ['make'] + [f'pm_{i}' for i in range(1, 137)]
        self.fixture('production_methods', 'make = { }\n' + '\n'.join(
            f'{pm} = {{ unlocking_production_methods = {{ missing }} }}' for pm in methods[1:]))
        groups = [('g100', 100), ('g100b', 100), ('g73', 73), ('g137', 137)]
        self.fixture('production_method_groups', '\n'.join(
            f"{key} = {{ production_methods = {{ {' '.join(methods[:size])} }} }}" for key, size in groups))
        with patch('models.calculator.itertools.product', wraps=itertools.product) as product:
            status, log = self.export()
        self.assertEqual(status, 0)
        self.assertEqual(product.call_count, 1)
        self.assertIn('10001', log)
        self.assertIn('上限 10000', log)
        self.assertEqual([row['建筑'] for row in self.table('00_*.xlsx')], ['fits'])

    def test_limit_defaults_for_old_config_and_invalid_values(self):
        directory = self.root / 'config'
        directory.mkdir()
        (directory / 'warning_settings.json').write_text('{}')
        for item in [{}, *[{'MAX_COMBINATIONS_PER_BUILDING': v} for v in [0, -3, True, 1.5, '9000', None]]]:
            with self.subTest(item=item):
                (directory / 'config.json').write_text(json.dumps(item))
                with redirect_stdout(StringIO()) as log:
                    config = RunConfig.load(self.root, self.root)
                self.assertEqual(config.max_combinations_per_building, 10_000)
                self.assertEqual('MAX_COMBINATIONS_PER_BUILDING' in log.getvalue(), bool(item))

    def test_output_directory_conflict_has_nonzero_status(self):
        self.config.output.write_text('existing file')
        status, log = self.export()
        self.assertNotEqual(status, 0)
        self.assertIn(str(self.config.output), log)
        self.assertEqual(self.config.output.read_text(), 'existing file')

    def test_failed_workbook_preserves_previous_copy_and_reports_failure(self):
        self.assertEqual(self.export()[0], 0)
        summary = self.config.output / '00_总表.xlsx'
        prior = summary.read_bytes()
        detail = next(self.config.output.glob('*_b1.xlsx'))
        detail.unlink()
        from pandas import DataFrame
        save = DataFrame.to_excel
        def simulate_write_failure(frame, path, **kwargs):
            if '建筑' in frame.columns:
                Path(path).write_bytes(b'incomplete workbook')
                raise OSError('simulated disk failure')
            return save(frame, path, **kwargs)
        with patch.object(DataFrame, 'to_excel', simulate_write_failure):
            status, log = self.export()
        self.assertNotEqual(status, 0)
        self.assertIn(summary.name, log)
        self.assertEqual(summary.read_bytes(), prior)
        self.assertTrue(detail.is_file())
        self.assertEqual(len(list(self.config.output.iterdir())), 2)

    def test_invalid_language_falls_back(self):
        directory = self.root / 'config'
        directory.mkdir()
        (directory / 'warning_settings.json').write_text('{}')
        (directory / 'config.json').write_text(json.dumps({'LOCALIZATION': [], 'MOD_PATH': 'mod'}))
        with redirect_stdout(StringIO()) as log:
            config = RunConfig.load(self.root, self.root)
        self.assertEqual(config.language, 'simp_chinese')
        self.assertIn('LOCALIZATION', log.getvalue())

    def test_localization_preserves_hash_after_escaped_quote(self):
        fields = extract_localization_blocks(r' key: "A\"#B" # translator note')
        self.assertEqual(fields['key'], r'A\"#B')
