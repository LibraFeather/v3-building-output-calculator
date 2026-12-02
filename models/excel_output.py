"""Excel presentation of the calculated building combinations."""
from collections import Counter
from pathlib import Path

import pandas as pd

from utils import error


COLUMN_HEADERS = {
    'input_cost': '商品投入总价值',
    'output_cost': '商品产出总价值',
    'workforce_population': '劳动力总人数',
    'profit': '利润',
    'per_capita_profit': '人均利润',
    'per_cc_profit': '利润/建造力',
    'rate_of_return': '回报率',
    'wage_weight': '工资倍率',
    'era': '时代要求',
    'highest_tech': '最高科技要求',
    'techs_all': '全部科技要求',
    'unlocking_laws': '法律要求',
    'disallowing_laws': '法律限制',
    'unlocking_identity': '核心理念支柱要求',
    'unlocking_principles': '原则要求'
}


def summary_methods(groups, labels, wide):
    """Keep source order in positional layouts and reserve automation for matching groups."""
    if wide:
        return dict(enumerate(labels))
    slots = {'基础': '', '次要': '', '自动化': '', '其他': ''}
    other = []
    for group, label in zip(groups, labels):
        tokens = group.loc_key.split('_')
        if not slots['自动化'] and ('automation' in tokens or group.loc_value == '自动化'):
            slots['自动化'] = label
        else:
            other.append(label)
    for index, label in enumerate(other):
        column = ('基础', '次要', '其他', '其他2')[index]
        slots[column] = label
    return slots


class ExcelOutput:
    def __init__(self, buildings, goods, directory):
        self.buildings = buildings
        self.goods = {key: f"{good.loc_value}_{key}" for key, good in goods.items()}
        self.directory = Path(directory)

    def write(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        summary = []
        counts = Counter(building.loc_value for building, _ in self.buildings)
        wide = max((len(building.pmgs) for building, rows in self.buildings if rows), default=0) > 4
        for building, rows in self.buildings:
            name = building.loc_value
            if counts[name] > 1:
                name = f"{name}_{building.loc_key}"
            summary.extend(self._write_building(building, rows, name, wide))
        if summary:
            frame = pd.DataFrame(summary)
            if wide:
                method_columns = sorted(key for key in frame if isinstance(key, int))
            else:
                method_columns = [key for key in ('基础', '次要', '自动化', '其他', '其他2') if key in frame]
            first = ['建筑组', '建筑', *method_columns]
            self._write(frame[first + [c for c in frame if c not in first]], '00_总表.xlsx', {})
        else:
            error.can_not_output('00_总表.xlsx')

    def _write_building(self, building, rows, name, wide):
        group_titles = {g.loc_key: f"{g.loc_value}_{g.loc_key}" for g in building.pmgs}
        duplicates = {g.loc_key: Counter(pm.loc_value for pm in g.pms) for g in building.pmgs}
        detail, summary = [], []
        for row in rows:
            methods = {}
            for group, pm in row['pm_data'].items():
                methods[group] = (f"{pm.loc_value}_{pm.loc_key}"
                                  if duplicates[group][pm.loc_value] > 1 else pm.loc_value)
            values = row['processed_data'] | row['other_data'] | row['goods_data']
            detail.append(methods | values)
            slots = summary_methods(building.pmgs, methods.values(), wide)
            summary.append({'建筑组': building.display_bg.loc_value, '建筑': name} | slots | values)
        file_label = building.loc_value if len(building.loc_value) <= 50 else 'dummy'
        filename = error.check_filename(f"{building.display_bg.loc_value}_{file_label}_{building.loc_key}.xlsx")
        if detail:
            frame = pd.DataFrame(detail)
            empty = [key for key in self.goods if (frame[key] == 0).all()]
            empty += [key for key in rows[0]['other_data'] if (frame[key] == '').all()]
            self._write(frame.drop(columns=empty), filename, group_titles)
        else:
            error.can_not_output(filename)
        return summary

    def _write(self, frame, filename, group_titles):
        frame.rename(columns=group_titles | COLUMN_HEADERS | self.goods).to_excel(
            self.directory / filename, index=False)
        print(f"输出成功：{filename}")
