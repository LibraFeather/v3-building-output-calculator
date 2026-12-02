from pathlib import Path
from types import SimpleNamespace as Obj
import unittest

from overview import COLOR_SCALES, generate, metric_colors, select_rows


def building(key):
    return Obj(loc_key=key, loc_value='同名建筑', display_bg=Obj(loc_value='工业'),
               pmgs=[Obj(loc_key='base', loc_value='基础')])


def row(key, score, principle=None):
    requirements = [Obj(loc_key=principle, loc_value='同名原则')] if principle else []
    pm = Obj(loc_key=key, loc_value='同名方式', unlocking_principles=requirements)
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

    def test_rank_by_baseline_keep_distinct_improvements_then_conditional_only(self):
        data = [(building('b'), [row('base',5), row('improved',30,'p1'), row('other',20,'p2'),
                                 row('same',5,'p3'), row('weak',4,'p4')]),
                (building('a'), [row('base',10)]),
                (building('c'), [row('zero',0), row('unavailable','需单位规模数据'), row('only',80,'p2')])]
        rows, counts = select_rows(data, {'buildings': {}, 'production_methods': {}})
        self.assertEqual([(r['建筑键'], r['排名'], r['人均利润']) for r in rows], [
            ('a','1',10), ('b','2',5), ('b','增益',30), ('b','增益',20), ('c','附',80)])
        self.assertEqual((counts['main'], counts['extras'], counts['conditional_rows']), (2,2,1))

    def test_refuses_excel_as_a_chart_destination(self):
        with self.assertRaisesRegex(ValueError, 'PNG'):
            generate(Path('.'), Path('00_总表.xlsx'))
