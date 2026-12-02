"""Excel presentation of the calculated building combinations."""
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

from models.method_details import EXTRA_HEADERS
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
    'unlocking_principles': '原则要求',
    **EXTRA_HEADERS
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


def column_titles(objects, reserved, kind):
    """Produce unique display headers even when different data types share a Mod key."""
    taken = set(reserved)
    titles = {}
    for obj in objects:
        base = f"{obj.loc_value}_{obj.loc_key}"
        title = base
        if title in taken:
            title = f"{base}（{kind}）"
        number = 2
        while title in taken:
            title = f"{base}（{kind} {number}）"
            number += 1
        taken.add(title)
        titles[obj.loc_key] = title
    return titles


class ExcelOutput:
    def __init__(self, buildings, goods, directory):
        self.buildings = buildings
        self.goods = column_titles(goods.values(), COLUMN_HEADERS.values(), "商品")
        self.directory = Path(directory)

    def write(self):
        self.failed = False
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"错误：无法创建输出目录 {self.directory}，{exc}")
            return False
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
            self._write(self._ordered(frame, first), '00_总表.xlsx')
        else:
            error.can_not_output('00_总表.xlsx')
        return bool(summary) and not self.failed

    def _write_building(self, building, rows, name, wide):
        group_titles = column_titles(building.pmgs, set(self.goods.values()) | set(COLUMN_HEADERS.values()), "生产方式组")
        duplicates = {g.loc_key: Counter(pm.loc_value for pm in g.pms) for g in building.pmgs}
        detail, summary = [], []
        for row in rows:
            methods = {}
            for group, pm in row['pm_data'].items():
                methods[group_titles[group]] = (f"{pm.loc_value}_{pm.loc_key}"
                                  if duplicates[group][pm.loc_value] > 1 else pm.loc_value)
            metrics = row['processed_data'] | row['other_data']
            values = {COLUMN_HEADERS[key]: value for key, value in metrics.items()}
            values.update((self.goods[key], value) for key, value in row['goods_data'].items())
            detail.append(methods | values)
            slots = summary_methods(building.pmgs, methods.values(), wide)
            summary.append({'建筑组': building.display_bg.loc_value, '建筑': name} | slots | values)
        file_label = building.loc_value if len(building.loc_value) <= 50 else 'dummy'
        filename = error.check_filename(f"{building.display_bg.loc_value}_{file_label}_{building.loc_key}.xlsx")
        if detail:
            frame = pd.DataFrame(detail)
            empty = [title for title in self.goods.values() if (frame[title] == 0).all()]
            other_titles = {COLUMN_HEADERS[key] for row in rows for key in row['other_data']}
            empty += [title for title in other_titles if (frame[title].isna() | frame[title].eq('')).all()]
            self._write(self._ordered(frame.drop(columns=empty), group_titles.values()), filename)
        else:
            error.can_not_output(filename)
        return summary

    def _ordered(self, frame, methods):
        columns = [*methods, *COLUMN_HEADERS.values(), *self.goods.values()]
        return frame[[column for column in columns if column in frame]]

    def _write(self, frame, filename):
        target = self.directory / filename
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.directory, suffix='.xlsx', delete=False) as handle:
                temporary = Path(handle.name)
            frame.to_excel(temporary, index=False)
            temporary.replace(target)
        except OSError as exc:
            self.failed = True
            print(f"错误：写入失败，{target}，{exc}")
        else:
            print(f"输出成功：{filename}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
