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
        cache_location = patch('models.result_cache.application_dir', return_value=self.root)
        cache_location.start()
        self.addCleanup(cache_location.stop)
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

    def test_input_shares_use_gross_costs_and_adjusted_prices_in_both_tables(self):
        self.config.prices = {'steel': 2}
        self.fixture('goods', 'steel = { cost = 3 } tools = { cost = 2 } product = { cost = 5 }')
        self.fixture('production_method_groups', 'profit = { production_methods = { mixed single empty } }')
        self.fixture('production_methods', """
            mixed = { building_modifiers = { workforce_scaled = {
                goods_input_steel_add = 2 goods_output_steel_add = 2
                goods_input_tools_add = 4 goods_output_product_add = 5 } } }
            single = { building_modifiers = { workforce_scaled = { goods_input_steel_add = 1 } } }
            empty = { }
        """)
        steel, tools = 'steel_steel（投入占比）', 'tools_tools（投入占比）'
        for attempt in range(2):
            status, log = self.export()
            self.assertEqual(status, 0, log)
            if attempt:
                self.assertIn('已命中计算缓存', log)
            for pattern in ('00_*.xlsx', '*_b1.xlsx'):
                mixed, single, empty = self.table(pattern)
                self.assertEqual(mixed['商品投入总价值'], 20)
                self.assertEqual(mixed['steel_steel'], 0)
                self.assertNotIn('product_product（投入占比）', mixed)
                self.assertIn(steel, mixed)
                self.assertEqual((mixed[steel], mixed[tools]), (0.6, 0.4))
                self.assertEqual((single[steel], single[tools]), (1, 0))
                self.assertEqual((empty[steel], empty[tools]), ('Null', 'Null'))
                book = load_workbook(next(self.config.output.glob(pattern)), read_only=True)
                try:
                    header, first, *_ = book.active.rows
                    cell = first[[c.value for c in header].index(steel)]
                    self.assertIn('%', cell.number_format)
                finally:
                    book.close()

    def test_input_shares_with_nonpositive_total(self):
        self.fixture('production_methods', """
            make = { building_modifiers = { workforce_scaled = { goods_input_profit_add = 3 } } }
        """)
        for price in (0, -1):
            self.config.prices = {'profit': price}
            self.assertEqual(self.export()[0], 0)
            for pattern in ('00_*.xlsx', '*_b1.xlsx'):
                row, = self.table(pattern)
                self.assertEqual(row.get('profit_profit（投入占比）'), 'Null')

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

    def test_laws_filter_only_proven_conflicts_across_selected_methods(self):
        self.fixture('laws', 'law_a = { } law_b = { }')
        translation = self.mod / 'localization' / 'simp_chinese' / 'laws_l_simp_chinese.yml'
        translation.parent.mkdir(parents=True)
        translation.write_text('l_simp_chinese:\n law_a: "同名"\n law_b: "同名"\n', encoding='utf-8-sig')
        self.fixture('buildings', 'b1 = { building_group = bg production_method_groups = { g1 g2 g3 } }')
        self.fixture('production_method_groups', """
            g1 = { production_methods = { unrestricted one either missing broken } }
            g2 = { production_methods = { ban_a } }
            g3 = { production_methods = { unrestricted ban_b } }
        """)
        self.fixture('production_methods', """
            unrestricted = { }
            one = { unlocking_laws = law_a }
            either = { unlocking_laws = { law_a } unlocking_laws = law_b }
            missing = { unlocking_laws = { law_a missing_law } }
            broken = { unlocking_laws = law_a unlocking_laws = { OR = law_b } }
            ban_a = { disallowing_laws = { law_a } }
            ban_b = { disallowing_laws = law_b }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('missing_law', log)
        rows = self.table('*_b1.xlsx')
        self.assertEqual([(r['g1_g1'], r['g3_g3']) for r in rows], [
            ('unrestricted', 'unrestricted'), ('unrestricted', 'ban_b'),
            ('either', 'unrestricted'), ('missing', 'unrestricted'), ('missing', 'ban_b'),
            ('broken', 'unrestricted'), ('broken', 'ban_b')])
        self.assertEqual(rows[2]['法律要求'], '同名 [law_a] 或 同名 [law_b]')
        self.assertIn('缺少定义', rows[3]['法律要求'])
        self.assertIn('未解析', rows[-1]['法律要求'])
        self.assertEqual(len(self.table('00_*.xlsx')), len(rows))

    def test_conditions_and_cyclic_or_missing_replacement_targets(self):
        self.fixture('production_method_groups', 'profit = { production_methods = { empty make alt } }')
        self.fixture('production_methods', """
            empty = { }
            make = {
                required_input_goods = { steam electricity } required_input_goods = steam
                unlocking_geographic_regions = north unlocking_company_categories = { guild }
                replacement_if_valid = alt
            }
            alt = {
                replacement_if_valid = { make vanished } is_hidden_when_unavailable = yes
                unlocking_global_technologies = tech unlocking_religions = a disallowing_religions = b
            }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('vanished', log)
        for pattern in ('00_*.xlsx', '*_b1.xlsx'):
            empty, make, alt = self.table(pattern)
            self.assertIsNone(empty['有效时替换为'])
            self.assertEqual(make['所需可用商品'], 'make → steam、electricity')
            self.assertEqual(make['适用地理区域'], 'make → north')
            self.assertEqual(make['适用公司类别'], 'make → guild')
            self.assertEqual(make['可替代的方式'], 'make → alt')
            self.assertEqual(alt['可替代的方式'], 'alt → make')
            self.assertEqual(alt['有效时替换为'], 'alt → make、vanished（缺少目标定义）')
            self.assertEqual(alt['不可用时隐藏的方式'], 'alt')
            self.assertEqual(alt['所需全球科技'], 'alt → tech')
            self.assertEqual(alt['所需宗教'], 'alt → a')
            self.assertEqual(alt['排除宗教'], 'alt → b')

    def test_non_goods_effects_preserve_units_scopes_siblings_and_profit(self):
        self.fixture('buildings', 'b1 = { building_group = bg production_method_groups = { profit second } }')
        self.fixture('production_method_groups', """
            profit = { production_methods = { make } } second = { production_methods = { extra } }
        """)
        self.fixture('production_methods', """
            make = {
                building_modifiers = { workforce_scaled = { goods_output_profit_add = 4 country_minting_add = 100 } }
                country_modifiers = {
                    workforce_scaled = { country_ship_construction_add = 5 country_construction_add = 2 }
                    level_scaled = { country_bureaucracy_add = 4 country_minting_add = bad country_minting_add = 50 }
                    unscaled = { country_ship_construction_add = -2 building_training_rate_add = 99 }
                }
                state_modifiers = { unscaled = { country_ship_construction_add = 400 } }
            }
            extra = { country_modifiers = { unscaled = { country_ship_construction_add = 3 country_construction_add = -2 } } }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('bad', log)
        for pattern in ('00_*.xlsx', '*_b1.xlsx'):
            row, = self.table(pattern)
            for col, amount in {'舰船建造力': 6, '建造力': 0, '行政力': 4, '铸币收入': 50,
                                '商品产出总价值': 12, '商品投入总价值': 0, '利润': 12}.items():
                self.assertEqual(row[col], amount)
            self.assertNotIn('训练率加成（固定）', row)

    def test_military_ratios_and_training_are_independent_of_unit_size(self):
        self.fixture('buildings', """
            b1 = { building_group = bg production_method_groups = { g1 g2 } }
            recruit = { building_group = bg recruits_combat_units = yes production_method_groups = { plain } }
        """)
        self.fixture('production_method_groups', """
            g1 = { production_methods = { fixed ratio } }
            g2 = { production_methods = { fixed other } }
            plain = { production_methods = { fixed } }
        """)
        self.fixture('pop_types', 'workers = { wage_weight = 2 }')
        self.fixture('production_methods', """
            fixed = { building_modifiers = { level_scaled = { building_employment_workers_add = 10 } } }
            ratio = {
                profession_ratio = { custom = 1.5 officers = 2 invalid = -1 }
                building_modifiers = {
                    unscaled = { building_training_rate_add = 50 }
                    level_scaled = { building_training_rate_add = 8 }
                }
            }
            other = { profession_ratio = { unfamiliar = 2 }
                building_modifiers = { workforce_scaled = { building_training_rate_add = -3 } } }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('invalid', log)
        fixed, mixed, _, both, recruit = self.table('00_*.xlsx')
        self.assertEqual((fixed['劳动力总人数'], fixed['工资倍率']), (20, 2))
        for row in (mixed, both, recruit):
            for col in ('劳动力总人数', '工资倍率', '人均利润'):
                self.assertEqual(row[col], '需单位规模数据')
            self.assertEqual(row['利润'], 0)
        self.assertIsNone(recruit['职业配比（权重）'])
        ratio = both['职业配比（权重）']
        self.assertIn('ratio → custom 1.5 / officers 2', ratio)
        self.assertIn('other → unfamiliar 2', ratio)
        self.assertNotIn('invalid -1', ratio)
        self.assertEqual([both[c] for c in ('训练率加成（固定）', '训练率加成（每级）', '训练率加成（随就业）')],
                         [50, 8, -3])
        self.assertEqual(self.table('*_b1.xlsx')[-1]['职业配比（权重）'], ratio)

    def test_replaced_mod_laws_use_the_effective_definitions(self):
        self.fixture('laws', 'law_a = { } law_b = { }')
        self.fixture('production_methods', """
            make = { unlocking_laws = { law_a law_b } disallowing_laws = { law_a law_b } }
            alt = { }
        """)
        self.fixture('production_method_groups', 'profit = { production_methods = { make alt } }')
        vanilla = self.mod
        self.mod = self.root / 'overlay'
        self.config = RunConfig(vanilla, self.mod, self.root / 'with-overlay')
        self.fixture('laws', 'law_a = { }')
        metadata = self.mod / '.metadata' / 'metadata.json'
        metadata.parent.mkdir()
        metadata.write_text(json.dumps({'game_custom_data': {'replace_paths': ['common/laws']}}))
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('law_b', log)
        self.assertEqual([r['基础'] for r in self.table('00_*.xlsx')], ['make', 'alt'])
        self.config = RunConfig(vanilla, None, self.root / 'without-overlay')
        self.assertEqual(self.export()[0], 0)
        self.assertEqual([r['基础'] for r in self.table('00_*.xlsx')], ['alt'])

    def test_unresolved_military_subsistence_and_empty_optional_blocks(self):
        self.fixture('production_method_groups', 'profit = { production_methods = { empty bad } }')
        self.fixture('production_methods', """
            empty = { profession_ratio = { } }
            bad = { profession_ratio = scripted_weight
                country_modifiers = broken
                building_modifiers = { unscaled = { building_subsistence_output_add = 2 building_training_rate_add = 5 } }
            }
        """)
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('scripted_weight', log)
        self.assertIn('country_modifiers', log)
        plain, unknown = self.table('*_b1.xlsx')
        self.assertEqual(plain['劳动力总人数'], 0)
        self.assertIsNone(plain['职业配比（权重）'])
        self.assertIn('未解析', unknown['职业配比（权重）'])
        self.assertEqual(unknown['训练率加成（固定）'], 5)
        for col in ('劳动力总人数', '工资倍率', '人均利润', '利润', '利润/建造力'):
            self.assertEqual(unknown[col], '需单位规模数据')

    def test_late_wide_building_and_optional_metrics_reach_the_summary(self):
        self.fixture('buildings', """
            first = { building_group = bg production_method_groups = { group_a } }
            last = { building_group = bg production_method_groups = { group_a group_b group_c group_d group_e } }
        """)
        groups = ['group_a = { production_methods = { plain } }'] + [
            f'group_{c} = {{ production_methods = {{ pm_{c} }} }}' for c in 'bcde']
        self.fixture('production_method_groups', ' '.join(groups))
        self.fixture('production_methods', """
            plain = { } pm_b = { } pm_c = { } pm_d = { }
            pm_e = { required_input_goods = profit
                country_modifiers = { unscaled = { country_construction_add = 0 } }
                building_modifiers = { workforce_scaled = { goods_output_profit_add = 4 } } }
        """)
        self.assertEqual(self.export()[0], 0)
        first, last = self.table('00_*.xlsx')
        self.assertEqual(list(first)[:7], ['建筑组', '建筑', 0, 1, 2, 3, 4])
        self.assertEqual([first[k] for k in range(5)], ['plain', None, None, None, None])
        self.assertEqual([last[k] for k in range(5)], ['plain', 'pm_b', 'pm_c', 'pm_d', 'pm_e'])
        self.assertEqual((first['profit_profit'], last['profit_profit']), (0, 4))
        self.assertEqual((first['建造力'], last['建造力']), (None, 0))
        self.assertIsNone(first['所需可用商品'])
        self.assertIn('profit', last['所需可用商品'])
        self.assertNotIn('profit_profit', self.table('*_first.xlsx')[0])
        # The wide building becomes empty. Its metadata alone must not change the layout.
        self.fixture('production_methods', """
            plain = { } pm_b = { } pm_c = { } pm_d = { }
            pm_e = { unlocking_production_methods = missing }
        """)
        self.assertEqual(self.export()[0], 0)
        first, = self.table('00_*.xlsx')
        self.assertEqual(first['基础'], 'plain')
        self.assertNotIn(0, first)

    def test_spool_failure_preserves_summary_and_removes_temporary_files(self):
        self.assertEqual(self.export()[0], 0)
        summary = self.config.output / '00_总表.xlsx'
        before = summary.read_bytes()
        with patch('models.excel_output.SummaryRows.append', side_effect=OSError('disk full')):
            status, log = self.export()
        self.assertNotEqual(status, 0)
        self.assertIn(str(summary), log)
        self.assertEqual(summary.read_bytes(), before)
        self.assertEqual(len(list(self.config.output.iterdir())), 2)
        self.assertEqual(self.export()[0], 0)

    def test_all_rows_filtered_preserve_last_summary(self):
        self.assertEqual(self.export()[0], 0)
        path = self.config.output / '00_总表.xlsx'
        before = path.read_bytes()
        self.fixture('production_methods', 'make = { unlocking_production_methods = missing }')
        self.assertNotEqual(self.export()[0], 0)
        self.assertEqual(path.read_bytes(), before)

    def test_mod_overflow_has_the_same_excel_values_in_both_tables(self):
        self.fixture('production_methods', """
            make = { building_modifiers = { workforce_scaled = {
                goods_output_profit_add = 1.0e309 goods_input_profit_add = 1.0e309 } } }
        """)
        self.assertEqual(self.export()[0], 0)
        for pattern in ('00_*.xlsx', '*_b1.xlsx'):
            row, = self.table(pattern)
            self.assertEqual(row['商品投入总价值'], 'inf')
            self.assertEqual(row['商品产出总价值'], 'inf')
            self.assertIsNone(row['利润'])
            self.assertIsNone(row['profit_profit'])

    def test_repeat_export_and_explicit_result_list(self):
        from models.calculator import Calculator
        with redirect_stdout(StringIO()):
            calc = Calculator(self.config)
            self.assertTrue(calc.output())
            expected = self.table('00_*.xlsx')
            self.assertTrue(calc.output())
            self.assertEqual(self.table('00_*.xlsx'), expected)
            self.assertNotIn('building_output_info_list', vars(calc))
            rows = calc.building_output_info_list[0][1]
            self.assertEqual(rows[0]['goods_data']['profit'], 4)
            rows[0]['processed_data']['profit'] = 22
            self.assertTrue(calc.output())
            self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 22)

    def test_subsistence_income_reads_yes_no_and_reports_invalid_flags(self):
        self.fixture('production_methods', """make = { building_modifiers = {
            level_scaled = { building_employment_workers_add = 52 }
            unscaled = { building_subsistence_output_add = 1 } } }""")
        for declaration, profit in [('', 0), ('= no', 0), ('= yes', 1), ('= bad', 0),
                                    ('= yes subsistence_income = no', 0)]:
            with self.subTest(declaration=declaration):
                field = 'subsistence_income ' + declaration if declaration else ''
                self.fixture('pop_types', f'workers = {{ wage_weight = 1 {field} }}')
                status, log = self.export()
                self.assertEqual(status, 0)
                self.assertEqual(self.table('00_*.xlsx')[0]['利润'], profit)
                if declaration == '= bad':
                    self.assertIn('workers.subsistence_income', log)
                    self.assertIn('bad', log)

    def test_repeated_scopes_scales_and_invalid_siblings_share_one_reader(self):
        self.fixture('pop_types', 'workers = { wage_weight = 1 }')
        self.fixture('production_methods', """make = {
            building_modifiers = {
                workforce_scaled = { goods_output_profit_add = 4 building_training_rate_add = 5 }
                workforce_scaled = broken
                workforce_scaled = { goods_output_profit_add = 3 building_training_rate_add = 2 }
                level_scaled = { building_employment_workers_add = 10 } }
            building_modifiers = { level_scaled = { building_employment_workers_add = 2 }
                workforce_scaled = { goods_output_profit_add = bad } }
            country_modifiers = { level_scaled = { country_construction_add = 4 } }
            country_modifiers = { level_scaled = { country_construction_add = -1 } }
        }""")
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('make.building_modifiers.workforce_scaled', log)
        self.assertIn('bad', log)
        for pattern in ('00_*.xlsx', '*_b1.xlsx'):
            row, = self.table(pattern)
            self.assertEqual([row[k] for k in ('profit_profit', '训练率加成（随就业）', '劳动力总人数', '建造力')],
                             [7, 7, 12, 3])

    def test_both_uses_mod_prices_for_tables_and_vanilla_base_prices_for_chart(self):
        import overview
        self.fixture('pop_types', 'workers = { wage_weight = 1 }')
        self.fixture('production_methods', """make = { building_modifiers = { workforce_scaled = {
            goods_output_profit_add = 4 building_employment_workers_add = 10 } } }""")
        self.config.vanilla = self.mod
        self.mod = self.root / 'overlay'
        self.config.mod = self.mod
        self.fixture('goods', 'profit = { cost = 7 }')
        self.config.prices = {'profit': 2}
        self.config.output_mode = 'both'
        rules = self.root / 'rules.json'
        rules.write_text(json.dumps({'reviewed_version': 'test', 'buildings': {}, 'production_methods': {}}),
                         encoding='utf-8-sig')
        with patch.object(overview, 'RULES', rules), patch.object(overview, 'render') as render:
            status, log = self.export()
        self.assertEqual(status, 0, log)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 56)
        rows, _, target, _ = render.call_args.args
        self.assertAlmostEqual(rows[0]['人均利润'], 12 / 10 * 52)
        self.assertEqual(target, self.config.output.parent / 'building-overview.png')

    def test_only_mod_in_both_mode_keeps_tables_and_reports_missing_vanilla(self):
        self.config.output_mode = 'both'
        status, log = self.export()
        self.assertEqual(status, 1)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 12)
        self.assertIn('表格已生成', log)
        self.assertIn('总图缺少有效的原版目录', log)
        self.assertFalse(list(self.root.rglob('*.png')))

    def test_empty_input_stops_before_creating_cache_or_workbooks(self):
        self.config.mod = self.root / '_input'
        self.config.mod.mkdir()
        status, log = self.export()
        self.assertEqual(status, 1)
        self.assertIn('没有可计算的建筑输入', log)
        self.assertFalse((self.root / '_output').exists())
        self.assertFalse(self.config.output.exists())

    def test_output_mode_defaults_and_invalid_value(self):
        directory = self.root / 'config'
        directory.mkdir()
        (directory / 'warning_settings.json').write_text('{}')
        config = directory / 'config.json'
        for mode in (None, 'tables', 'both', 'overview'):
            settings = {'VANILLA_PATH': str(self.mod), 'MOD_PATH': str(self.mod)}
            if mode:
                settings['OUTPUT_MODE'] = mode
            config.write_text(json.dumps(settings))
            loaded = RunConfig.load(self.root, self.root)
            self.assertEqual(loaded.output_mode, mode or 'tables')
            self.assertEqual(loaded.mod, None if mode == 'overview' else self.mod)
        config.write_text('{"OUTPUT_MODE": "invalid"}')
        with self.assertRaisesRegex(ValueError, 'OUTPUT_MODE'):
            RunConfig.load(self.root, self.root)

    def test_warm_chart_preserves_method_laws_and_matches_live_calculation(self):
        import overview
        from models.calculator import Calculator
        self.fixture('laws', 'law_slavery_banned = { } law_debt_slavery = { } law_slave_trade = { }')
        self.fixture('production_method_groups', 'profit = { production_methods = { standard restricted } }')
        self.fixture('pop_types', 'workers = { wage_weight = 1 }')
        template = """building_modifiers = { workforce_scaled = {
            goods_output_profit_add = QUANTITY building_employment_workers_add = 10 } }"""
        self.fixture('production_methods',
                     'standard = { ' + template.replace('QUANTITY', '2') + ' } restricted = { '
                     + 'unlocking_laws = { law_debt_slavery law_slave_trade } disallowing_laws = { law_debt_slavery } '
                     + template.replace('QUANTITY', '4') + ' }')
        self.config.vanilla, self.config.mod = self.mod, None
        self.assertEqual(self.export()[0], 0)
        rules = {'buildings': {}, 'production_methods': {}}
        with redirect_stdout(StringIO()):
            live, _ = overview.select_rows(Calculator(self.config).iter_building_rows(), rules)
            with patch('models.result_cache.Calculator', side_effect=AssertionError('unexpected cache miss')), \
                    patch.object(overview, 'render') as render:
                overview.generate(self.mod, self.root / 'chart.png')
        self.assertEqual(live, render.call_args.args[0])
        self.assertEqual([(r['方式键'], r['特例'].split('可达')[0]) for r in live], [(('standard',), '奴隶贸易')])

    def test_overview_entry_streams_without_materializing_or_writing_excel(self):
        from unittest.mock import PropertyMock
        import overview
        self.fixture('pop_types', 'workers = { wage_weight = 1 }')
        self.fixture('production_methods', """make = { building_modifiers = { workforce_scaled = {
            goods_output_profit_add = 4 building_employment_workers_add = 10 } } }""")
        target = self.root / 'chart.png'
        from models.calculator import Calculator
        with patch.object(Calculator, 'building_output_info_list', new_callable=PropertyMock,
                          side_effect=AssertionError('legacy cache used')), patch.object(overview, 'render') as render:
            with redirect_stdout(StringIO()):
                counts = overview.generate(self.mod, target)
        self.assertEqual(counts['main'], 1)
        self.assertEqual(render.call_args.args[0][0]['人均利润'], 12 / 10 * 52)
        self.assertFalse(list(self.root.rglob('*.xlsx')))

    def test_chart_then_tables_share_unfiltered_results(self):
        import overview
        self.config.vanilla, self.config.mod = self.mod, self.root / 'empty_mod'
        self.config.mod.mkdir()
        self.config.prices = {'profit': 1.0}
        self.fixture('buildings', """
            regular = { building_group = bg production_method_groups = { profit } }
            special = { building_group = bg production_method_groups = { profit } }
        """)
        self.fixture('pop_types', 'workers = { wage_weight = 1 }')
        self.fixture('production_methods', """make = { building_modifiers = { workforce_scaled = {
            goods_output_profit_add = 4 building_employment_workers_add = 10 } } }""")
        rules = self.root / 'rules.json'
        data = {'reviewed_version': 'test', 'buildings': {'special': ['special']}, 'production_methods': {}}
        rules.write_text(json.dumps(data))
        with patch.object(overview, 'RULES', rules), patch.object(overview, 'render'), redirect_stdout(StringIO()):
            self.assertEqual(overview.generate(self.mod, self.root / 'a.png')['main'], 1)
            with patch('models.result_cache.Calculator', side_effect=AssertionError('recalculated')):
                status, log = self.export()
                self.assertEqual(status, 0)
                self.assertIn('已命中计算缓存', log)
                self.assertEqual({r['建筑'] for r in self.table('00_*.xlsx')}, {'regular', 'special'})
                data['buildings'] = {}
                rules.write_text(json.dumps(data))
                self.assertEqual(overview.generate(self.mod, self.root / 'other/b.png')['main'], 2)

    def test_changed_inputs_and_mod_rules_invalidate_saved_results(self):
        import os
        from models.result_cache import fingerprint
        self.config.vanilla, self.config.mod = self.mod, self.root / 'overlay'
        self.config.mod.mkdir()
        def signature():
            return fingerprint(self.config)[1]
        first = signature()
        price_path = self.mod / 'common/goods/mod.txt'
        before = price_path.stat()
        self.fixture('goods', 'profit = { cost = 5 }')
        os.utime(price_path, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertNotEqual(signature(), first)
        self.assertEqual(self.export()[0], 0)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 20)
        baseline = signature()
        for key, value in [('prices', {'profit': 0.5}), ('language', 'english'),
                           ('max_combinations_per_building', 2)]:
            with patch.object(self.config, key, value):
                self.assertNotEqual(signature(), baseline)
        self.fixture('goods', 'profit = { cost = 3 }')
        overlay = self.config.mod / 'common/goods'
        overlay.mkdir(parents=True)
        override = overlay / 'mod.txt'
        override.write_text('profit = { cost = 1 }')
        self.assertNotEqual(signature(), first)
        self.assertEqual(self.export()[0], 0)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 4)
        override.unlink()
        self.assertEqual(signature(), first)
        metadata = self.config.mod / '.metadata/metadata.json'
        metadata.parent.mkdir()
        metadata.write_text(json.dumps({'game_custom_data': {'replace_paths': ['common/goods']}}))
        self.assertNotEqual(signature(), first)
        loc = self.mod / 'localization/test_l_simp_chinese.yml'
        loc.parent.mkdir()
        previous = signature()
        loc.write_text('l_simp_chinese:\n b1: "Building"')
        self.assertNotEqual(signature(), previous)

    def test_corrupt_cache_and_unavailable_directory_preserve_export(self):
        self.assertEqual(self.export()[0], 0)
        cache = self.root / '_output/cache'
        entry, = cache.iterdir()
        entry.write_bytes(b'incomplete archive')
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('缓存损坏', log)
        with patch('models.result_cache.Calculator', side_effect=AssertionError('recalculated')):
            self.assertEqual(self.export()[0], 0)
        entry.unlink()
        cache.rmdir()
        cache.write_text('not a directory')
        status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('直接计算', log)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 12)

    def test_interrupted_rebuild_preserves_last_complete_cache(self):
        self.assertEqual(self.export()[0], 0)
        entry, = (self.root / '_output/cache').iterdir()
        original = entry.read_bytes()
        self.fixture('goods', 'profit = { cost = 5 }')
        with patch('models.result_cache.save_results', side_effect=OSError('disk full')):
            status, log = self.export()
        self.assertEqual(status, 0)
        self.assertIn('直接计算', log)
        self.assertEqual(self.table('00_*.xlsx')[0]['利润'], 20)
        self.assertEqual(entry.read_bytes(), original)
        self.assertEqual(list(entry.parent.iterdir()), [entry])

    def test_streamed_metrics_distinguish_zero_undefined_and_unknown_size(self):
        from models.calculator import Calculator
        from models.metrics import MissingReason
        self.fixture('buildings', """
            ordinary = { building_group = bg production_method_groups = { profit } }
            recruit = { building_group = bg recruits_combat_units = yes production_method_groups = { profit } }
        """)
        with redirect_stdout(StringIO()):
            calc = Calculator(self.config)
            ordinary, recruit = [next(iter(rows)) for _, rows in calc.iter_building_rows()]
            self.assertNotIn('building_output_info_list', vars(calc))
            legacy = calc.building_output_info_list
        self.assertEqual(ordinary['processed_data']['workforce_population'], 0)
        self.assertNotIn('workforce_population', ordinary['metric_issues'])
        self.assertIsNone(ordinary['processed_data']['per_capita_profit'])
        self.assertIs(ordinary['metric_issues']['per_capita_profit'], MissingReason.NO_WORKFORCE)
        self.assertIs(ordinary['metric_issues']['rate_of_return'], MissingReason.NONPOSITIVE_INPUT)
        self.assertIs(ordinary['metric_issues']['per_cc_profit'], MissingReason.ZERO_CONSTRUCTION)
        self.assertIsNone(recruit['processed_data']['workforce_population'])
        self.assertIs(recruit['metric_issues']['per_capita_profit'], MissingReason.UNKNOWN_UNIT_SIZE)
        self.assertEqual(legacy[0][1][0]['processed_data']['per_capita_profit'], 'Null')
        self.assertEqual(legacy[1][1][0]['processed_data']['workforce_population'], '需单位规模数据')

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
        from openpyxl import Workbook
        save = Workbook.save
        saves = 0

        def simulate_write_failure(book, target):
            nonlocal saves
            saves += 1
            if saves == 2:  # The detail has been saved; fail partway through the summary.
                target.write(b'incomplete workbook')
                raise OSError('simulated disk failure')
            return save(book, target)
        scratch = self.root / 'xml'
        scratch.mkdir()
        with patch('tempfile.tempdir', str(scratch)), patch.object(Workbook, 'save', simulate_write_failure):
            status, log = self.export()
        self.assertNotEqual(status, 0)
        self.assertIn(summary.name, log)
        self.assertEqual(list(scratch.iterdir()), [])
        self.assertEqual(summary.read_bytes(), prior)
        self.assertTrue(detail.is_file())
        self.assertEqual(len(list(self.config.output.iterdir())), 2)

    def test_locked_detail_does_not_block_other_workbooks(self):
        self.fixture('buildings', """
            b1 = { building_group = bg production_method_groups = { profit } }
            b2 = { building_group = bg production_method_groups = { profit } }
        """)
        self.assertEqual(self.export()[0], 0)
        locked, = self.config.output.glob('*_b1.xlsx')
        before = locked.read_bytes()
        self.fixture('production_methods', """
            make = { building_modifiers = { workforce_scaled = { goods_output_profit_add = 7 } } }
        """)
        replace = Path.replace

        def fail_locked(path, target):
            if target == locked:
                raise PermissionError('locked')
            return replace(path, target)

        with patch.object(Path, 'replace', fail_locked):
            status, log = self.export()
        self.assertNotEqual(status, 0)
        self.assertIn(str(locked), log)
        self.assertEqual(locked.read_bytes(), before)
        self.assertEqual(self.table('*_b2.xlsx')[0]['利润'], 21)
        self.assertEqual([r['利润'] for r in self.table('00_*.xlsx')], [21, 21])
        self.assertEqual(len(list(self.config.output.iterdir())), 3)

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
