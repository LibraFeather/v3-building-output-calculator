import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from openpyxl import load_workbook

from models.calculator import Calculator
from models.excel_output import summary_methods
from utils.config import RunConfig


def sheet_rows(path):
    book = load_workbook(path, read_only=True)
    try:
        header, *rows = book.active.values
        return [dict(zip(header, row)) for row in rows]
    finally:
        book.close()


class ExportTests(unittest.TestCase):
    def test_custom_and_wide_layouts(self):
        groups = [SimpleNamespace(loc_key=f'g{i}', loc_value='custom') for i in range(5)]
        four = summary_methods(groups[:4], ['a', 'b', 'c', 'd'], False)
        self.assertEqual(four['自动化'], '')
        self.assertEqual([four[k] for k in ['基础', '次要', '其他', '其他2']], list('abcd'))
        self.assertEqual(summary_methods(groups, list('abcde'), True), dict(enumerate('abcde')))

    def test_mixed_mod_exports_valid_rows_and_preserves_names(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod = root / 'mod'
            def fixture(folder, text):
                path = mod / 'common' / folder / 'sample.txt'
                path.parent.mkdir(parents=True)
                path.write_text(text, encoding='utf-8-sig')

            fixture('buildings', '''
                building_good = { building_group = bg_ok required_construction = 5
                    production_method_groups = { pmg_base pmg_custom pmg_automation_x } }
                building_loop = { building_group = bg_loop required_construction = 5
                    production_method_groups = { pmg_base } }
            ''')
            fixture('building_groups', 'bg_ok = { } bg_loop = { parent_group = bg_loop }')
            fixture('goods', 'grain = { cost = 2 }')
            fixture('power_bloc_principles', 'custom_pillar = { }')
            fixture('production_method_groups', '''
                pmg_base = { production_methods = { pm_base pm_broken } }
                pmg_custom = { production_methods = { pm_a pm_b } }
                pmg_automation_x = { production_methods = { pm_auto } }
            ''')
            fixture('production_methods', '''
                pm_base = { unlocking_principles = { custom_pillar }
                    building_modifiers = { workforce_scaled = { goods_output_grain_add = 4 } } }
                pm_broken = { unlocking_production_methods = { pm_missing } }
                pm_a = { } pm_b = { } pm_auto = { }
            ''')
            loc = mod / 'localization/test_l_simp_chinese.yml'
            loc.parent.mkdir()
            long_name = '相同建筑' * 16
            loc.write_text(f'l_simp_chinese:\n building_good: "{long_name}"\n building_loop: "{long_name}"\n'
                           ' pm_a: "同名"\n pm_b: "同名"\n pm_auto: "自动工序"\n', encoding='utf-8-sig')
            config = RunConfig(None, mod, root / 'out')
            with redirect_stdout(StringIO()) as report:
                Calculator(config).output()
            self.assertIn('pm_missing', report.getvalue())
            self.assertIn('bg_loop', report.getvalue())
            rows = sheet_rows(config.output / '00_总表.xlsx')
            good = [r for r in rows if r['建筑'] == long_name + '_building_good']
            self.assertEqual(len(rows), 3)
            self.assertEqual(len(good), 2)
            self.assertEqual({r['次要'] for r in good}, {'同名_pm_a', '同名_pm_b'})
            for row in good:
                self.assertEqual(row['自动化'], '自动工序')
                self.assertEqual(row['商品产出总价值'], 8)
                self.assertEqual(row['原则要求'], 'custom_pillar')
            detail = sheet_rows(next(config.output.glob('*_building_good.xlsx')))
            self.assertEqual([r['商品产出总价值'] for r in detail], [8, 8])


if __name__ == '__main__':
    unittest.main()
