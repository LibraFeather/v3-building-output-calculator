from pathlib import Path
from types import SimpleNamespace as Obj
import unittest

from models.method_details import MethodDetails
from overview import BASE_LAW, COLOR_SCALES, generate, metric_colors, select_rows


def building(key):
    return Obj(loc_key=key, loc_value='同名建筑', display_bg=Obj(loc_value='工业'),
               pmgs=[Obj(loc_key='base', loc_value='基础')])


def row(key, score, principle=None, *, required=(), banned=()):
    requirements = [Obj(loc_key=principle, loc_value='同名原则')] if principle else []
    pm = Obj(loc_key=key, loc_value='同名方式', unlocking_principles=requirements,
             details=MethodDetails(required_laws=frozenset(required), banned_laws=frozenset(banned)))
    return {'pm_data': {'base': pm}, 'processed_data': {'per_capita_profit': score}}


class OverviewTests(unittest.TestCase):
    def test_metric_colors_follow_numeric_distance_and_ignore_missing_values(self):
        for stops in COLOR_SCALES.values():
            colors = metric_colors([1, 2, 3, 3, 5, 'Null', None, float('inf')], stops)
            self.assertEqual(set(colors), {1, 2, 3, 5})
            self.assertEqual([colors[i] for i in (1, 3, 5)], list(stops))
            self.assertEqual(colors[2], tuple(round((a+b)/2) for a,b in zip(stops[0], stops[1])))
            self.assertEqual(metric_colors([7, 7], stops), {7: stops[1]})
            self.assertEqual(metric_colors(['Null'], stops), {})

    def test_blacklist_precedes_choice_and_never_mutates_input(self):
        rules = {'buildings': {'历史': ['special']}, 'production_methods': {'地区': ['limited']}}
        data = [(building('special'), [row('normal', 100)]),
                (building('regular'), [row('limited', 90), row('normal', 5), row('tie', 5)])]
        result, counts = select_rows(((b, iter(rows)) for b, rows in data), rules)
        self.assertEqual([(r['建筑键'], r['方式键']) for r in result], [('regular', ('normal',))])
        self.assertEqual((counts['rows_from_blocked_buildings'], counts['rows_with_blocked_methods']), (1, 1))
        self.assertEqual([len(rows) for _, rows in data], [1, 3])
        self.assertEqual(data[1][1][0]['processed_data']['per_capita_profit'], 90)
        self.assertEqual(counts['input_rows'], 4)

    def test_tied_income_prefers_less_restrictive_laws_in_either_order(self):
        rules = {'buildings': {}, 'production_methods': {}}
        for strict, broad in [
            (row('patronage', 10.4, banned=('command', 'cooperative')), row('artists', 10.4)),
            (row('narrow', 5, required=('a',)), row('wide', 5, required=('a', 'b'))),
        ]:
            for choices in ([strict, broad], [broad, strict]):
                result, _ = select_rows([(building('art'), choices)], rules)
                self.assertEqual(result[0]['方式键'], (broad['pm_data']['base'].loc_key,))
        result, _ = select_rows([(building('art'), [row('first', 6, banned=('a',)),
            row('incomparable', 6, banned=('b',)), row('unrestricted', 5)])], rules)
        self.assertEqual([r['方式键'] for r in result], [('first',), ('incomparable',)])

    def test_rank_by_baseline_keep_distinct_improvements_then_conditional_only(self):
        data = [(building('b'), [row('base',5), row('improved',30,'p1'), row('other',20,'p2'),
                                 row('same',5,'p3'), row('weak',4,'p4')]),
                (building('a'), [row('base',10)]),
                (building('c'), [row('zero',0), row('unavailable','需单位规模数据'), row('only',80,'p2')])]
        rows, counts = select_rows(data, {'buildings': {}, 'production_methods': {}})
        self.assertEqual([(r['建筑键'], r['排名'], r['人均利润']) for r in rows], [
            ('a','1',10), ('b','2',5), ('b','原则增益',30), ('b','原则增益',20), ('c','附',80)])
        self.assertEqual((counts['main'], counts['extras'], counts['conditional_rows']), (2,2,1))

    def test_law_gains_and_joint_gains_are_strict_and_merged_by_method(self):
        laws = ('law_slave_trade', 'law_legacy_slavery')
        blocked = (BASE_LAW, 'law_debt_slavery', 'law_colonial_slavery')
        data = [(building('sugar'), [
            row('regular', 10), row('p', 15, 'principle'), row('violence', 20, banned=blocked),
            row('joint', 25, 'principle', required=laws),
            row('tie_joint', 20, 'other', required=laws),
            row('lower_joint', 14, 'principle', required=('law_debt_slavery',)),
            row('impossible', 1000, required=laws, banned=laws),
        ]), (building('elsewhere'), [row('base', 16)])]
        rows, counts = select_rows(data, {'buildings': {}, 'production_methods': {}})
        self.assertEqual([(r['方式键'][0], r['排名']) for r in rows], [
            ('base', '1'), ('regular', '2'), ('joint', '法律＋原则增益'),
            ('violence', '法律增益'), ('p', '原则增益')])
        self.assertEqual(rows[1]['方案'], '禁止蓄奴 · 无原则')
        self.assertEqual(rows[2]['方案'], '奴隶贸易 或 遗留奴隶制 · 同名原则')
        self.assertEqual(rows[3]['方案'], '奴隶贸易 或 遗留奴隶制 · 无原则')
        self.assertEqual(counts['extras'], 3)

    def test_mixed_law_alternatives_and_positive_conditional_only(self):
        mixed = row('mixed', 8, required=('law_slave_trade', 'outside_group'))
        restricted = row('restricted', 9, required=('law_slave_trade', 'outside_group'))
        restricted['pm_data']['g2'] = row('other', 0, banned=('outside_group',))['pm_data']['base']
        data = [(building('a'), [mixed, restricted]),
                (building('b'), [row('loss', 0), row('debt', 10, required=('law_debt_slavery',))])]
        rows, counts = select_rows(data, {'buildings': {}, 'production_methods': {}})
        self.assertEqual([(r['排名'], r['方案']) for r in rows], [
            ('1', '禁止蓄奴 · 无原则 · 须奴隶贸易或outside_group'),
            ('法律增益', '奴隶贸易 · 无原则 · outside_group时禁用'), ('附', '债务奴隶制 · 无原则')])
        self.assertEqual(counts['conditional_rows'], 1)

    def test_plantations_rank_by_standard_and_keep_all_real_tiers_even_on_ties(self):
        bad = ('law_regulatory_bodies', 'law_worker_protections', 'law_factory_councils')
        no_slaves = (BASE_LAW, 'law_debt_slavery', 'law_colonial_slavery')
        rules = {'buildings': {}, 'production_methods': {}}
        data = [(building('sugar'), [row('slave_exploitation_sugar', 20, banned=no_slaves),
                                     row('worker_exploitation_sugar', 5, banned=bad),
                                     row('default_labour', 5, banned=('law_slave_trade',))]),
                (building('other'), [row('generic', 7)])]
        rows, counts = select_rows(data, rules)
        self.assertEqual([(r['排名'], r['人均利润']) for r in rows],
                         [('1', 7), ('2', 5), ('剥削压榨', 5), ('暴力对待', 20)])
        self.assertEqual(rows[1]['方案'], '奴隶贸易时禁用')
        self.assertEqual(rows[2]['方案'], '排除 3 项法律〔1〕')
        self.assertIn('监管机构', rows[2]['法律图注'])
        self.assertEqual(rows[3]['方案'], '须奴隶贸易或遗留奴隶制')
        self.assertNotIn('法律图注', rows[3])
        self.assertEqual(counts['extras'], 2)

    def test_tobacco_only_shows_existing_options_and_retains_principle_requirements(self):
        data = [(building('tobacco'), [row('default_labour_tobacco', 8),
            row('worker_exploitation_tobacco', 6), row('lectors_tobacco', 7),
            row('radio_stations_tobacco', 12, 'p')])]
        rows, _ = select_rows(data, {'buildings': {}, 'production_methods': {}})
        self.assertEqual([r['排名'] for r in rows], ['1', '剥削压榨', '烟草特有'])
        self.assertIn('同名原则', rows[-1]['方案'])

    def test_new_work_method_preserves_all_tiers_and_uses_its_original_name(self):
        b = building('sugar')
        rr = [row('default_labour', 5), row('worker_exploitation_sugar', 7),
              row('slave_exploitation_sugar', 9), row('future', 11)]
        b.pmgs[0].pms = [x['pm_data']['base'] for x in rr]
        rr[-1]['pm_data']['base'].loc_value = '未来方式'
        result, _ = select_rows([(b, rr)], {'buildings': {}, 'production_methods': {}})
        self.assertEqual([r['排名'] for r in result], ['1', '剥削压榨', '暴力对待', '待归类'])
        self.assertEqual(result[-1]['基础'], '未来方式')

    def test_urban_center_ranks_by_free_church_with_both_special_laws(self):
        rr = [row('state', 12, required=('law_state_religion',)),
              row('atheism', 12, required=('law_state_atheism',)),
              row('free', 10, banned=('law_state_religion', 'law_state_atheism'))]
        result, _ = select_rows([(building('building_urban_center'), rr)],
                                {'buildings': {}, 'production_methods': {}})
        self.assertEqual([r['方式键'][0] for r in result], ['free', 'state', 'atheism'])
        self.assertIn('须国家无神论', result[-1]['方案'])

    def test_equal_score_under_exclusive_slavery_law_is_not_suppressed(self):
        trade = 'law_slave_trade'
        rr = [row('a', 10, banned=(trade,)), row('b', 10, required=(trade,))]
        result, _ = select_rows([(building('ordinary'), rr)], {'buildings': {}, 'production_methods': {}})
        self.assertEqual([r['方式键'][0] for r in result], ['a', 'b'])
        self.assertEqual(result[1]['排名'], '条件方案')
        self.assertIn('奴隶贸易', result[1]['方案'])

    def test_refuses_excel_as_a_chart_destination(self):
        with self.assertRaisesRegex(ValueError, 'PNG'):
            generate(Path('.'), Path('00_总表.xlsx'))
