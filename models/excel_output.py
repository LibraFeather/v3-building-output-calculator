"""Excel presentation of the calculated building combinations."""
from collections import Counter
from math import isfinite, isnan
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryFile
import json

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Alignment, Border, Font, Side
from openpyxl.utils import get_column_letter

from models.method_details import EXTRA_HEADERS
from models.metrics import table_metrics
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


def excel_value(value):
    """Keep pandas' blank/inf conventions when a Mod's arithmetic overflows."""
    if isinstance(value, float) and not isfinite(value):
        return '' if isnan(value) else str(value)
    return value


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


def column_titles(objects, reserved, kind, suffix=''):
    """Produce unique display headers even when different data types share a Mod key."""
    taken = set(reserved)
    titles = {}
    for obj in objects:
        base = f"{obj.loc_value}_{obj.loc_key}{suffix}"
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


def write_sheet(path, headers, rows, count, input_columns):
    headers = [*headers, *input_columns.values()]
    if count >= 1048576 or len(headers) > 16384:
        raise ValueError(f"超过 Excel 单表容量（{count} 行数据，{len(headers)} 列）")
    book = Workbook(write_only=True)
    sheet = book.create_sheet('Sheet1')
    # Supply the known extent for readers that rely on Excel's dimension metadata.
    sheet.calculate_dimension = lambda: f'A1:{get_column_letter(len(headers))}{count + 1}'
    edge = Side(style='thin')
    border = Border(left=edge, right=edge, top=edge, bottom=edge)
    header_cells = []
    for title in headers:
        cell = WriteOnlyCell(sheet, value=title)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center', vertical='top')
        cell.border = border
        header_cells.append(cell)
    try:
        sheet.append(header_cells)
        for values, costs, total in rows:
            # Non-finite totals have already been converted to text by excel_value.
            valid = isinstance(total, (int, float)) and total > 0
            for key in input_columns:
                if valid:
                    cell = WriteOnlyCell(sheet, value=excel_value(costs.get(key, 0) / total))
                    cell.number_format = '0.00%'
                    values.append(cell)
                else:
                    values.append('Null')
            sheet.append(values)
        # Own the file handle so that failed ZIP writes cannot lock it on Windows.
        with path.open('wb') as target:
            book.save(target)
    finally:
        # openpyxl normally removes its worksheet XML after a successful ZIP save.
        writer = sheet._writer
        if writer is not None and Path(writer.out).exists():
            try:
                if not sheet.closed:
                    sheet.close()
            finally:
                writer.cleanup()
        book.close()


class SummaryRows:
    """Spool compact rows until the final method layout and optional columns are known."""

    def __init__(self, spool, goods, input_titles):
        self.spool = spool
        self.goods = goods
        self.input_titles = input_titles
        self.used_inputs = set()
        self.buildings = []
        self.max_groups = 0
        self.narrow_slots = set()
        self.metrics = set()
        self.count = 0

    def start_building(self, building, name, labels):
        self.buildings.append((building, name))
        self.max_groups = max(self.max_groups, len(labels))
        if len(labels) <= 4:
            self.narrow_slots.update(summary_methods(building.pmgs, labels, False))

    def append(self, labels, metrics, goods, costs):
        self.metrics.update(metrics)
        self.used_inputs.update(costs)
        record = [len(self.buildings) - 1, labels, metrics, goods, costs]
        self.spool.write(json.dumps(record, ensure_ascii=False, separators=(',', ':')) + '\n')
        self.count += 1

    def save(self, path):
        wide = self.max_groups > 4
        slots = (list(range(self.max_groups)) if wide else
                 [k for k in ('基础', '次要', '自动化', '其他', '其他2') if k in self.narrow_slots])
        metric_keys = [k for k in COLUMN_HEADERS if k in self.metrics]
        headers = ['建筑组', '建筑', *slots, *(COLUMN_HEADERS[k] for k in metric_keys), *self.goods.values()]

        def rows():
            self.spool.seek(0)
            for line in self.spool:
                index, labels, metrics, goods, costs = json.loads(line)
                building, name = self.buildings[index]
                methods = summary_methods(building.pmgs, labels, wide)
                values = [building.display_bg.loc_value, name, *(methods.get(k) for k in slots),
                          *(metrics.get(k) for k in metric_keys), *(goods.get(k, 0) for k in self.goods)]
                yield values, costs, metrics['input_cost']

        inputs = {k: title for k, title in self.input_titles.items() if k in self.used_inputs}
        write_sheet(path, headers, rows(), self.count, inputs)


class ExcelOutput:
    def __init__(self, buildings, goods, directory):
        self.buildings = list(buildings)  # Building metadata and lazy row iterators.
        self.goods = column_titles(goods.values(), COLUMN_HEADERS.values(), "商品")
        reserved = set(self.goods.values()) | set(COLUMN_HEADERS.values())
        self.input_titles = column_titles(goods.values(), reserved, "投入", "（投入占比）")
        self.directory = Path(directory)

    def write(self):
        self.failed = False
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            print(f"错误：无法创建输出目录 {self.directory}，{exc}")
            return False
        counts = Counter(building.loc_value for building, _ in self.buildings)
        filename = '00_总表.xlsx'
        try:
            with TemporaryFile(mode='w+t', encoding='utf-8', dir=self.directory) as spool:
                summary = SummaryRows(spool, self.goods, self.input_titles)
                for building, rows in self.buildings:
                    name = building.loc_value
                    if counts[name] > 1:
                        name = f"{name}_{building.loc_key}"
                    try:
                        self._write_building(building, rows, name, summary)
                    finally:
                        # A failed spool write can leave a streamed cache member open.
                        if hasattr(rows, 'close'):
                            rows.close()
                if not summary.count:
                    print("没有可导出的生产方式组合，请检查建筑定义、前置条件和枚举上限。")
                    return False
                self._write(filename, summary.save)
        except OSError as exc:
            print(f"错误：写入总表临时数据失败，{self.directory / filename}，{exc}")
            return False
        return not self.failed

    def _write_building(self, building, rows, name, summary):
        reserved = set(self.goods.values()) | set(COLUMN_HEADERS.values()) | set(self.input_titles.values())
        group_titles = column_titles(building.pmgs, reserved, "生产方式组")
        duplicates = {g.loc_key: Counter(pm.loc_value for pm in g.pms) for g in building.pmgs}
        detail = []
        used_goods = set()
        used_inputs = set()
        metric_keys = set()
        for row in rows:
            methods = {}
            for group, pm in row['pm_data'].items():
                methods[group_titles[group]] = (f"{pm.loc_value}_{pm.loc_key}"
                                  if duplicates[group][pm.loc_value] > 1 else pm.loc_value)
            labels = list(methods.values())
            if not detail:
                summary.start_building(building, name, labels)
            metrics = {k: excel_value(v) for k, v in (table_metrics(row) | row['other_data']).items()}
            goods = {k: excel_value(v) for k, v in row['goods_data'].items() if v != 0}
            costs = row['input_costs']
            summary.append(labels, metrics, goods, costs)
            used_goods.update(goods)
            used_inputs.update(costs)
            metric_keys.update(row['processed_data'])
            metric_keys.update(k for k in row['other_data'] if metrics[k] not in ('', None))
            values = {COLUMN_HEADERS[key]: value for key, value in metrics.items()}
            values.update((self.goods[key], value) for key, value in goods.items())
            detail.append((methods | values, costs))
        file_label = building.loc_value if len(building.loc_value) <= 50 else 'dummy'
        filename = error.check_filename(f"{building.display_bg.loc_value}_{file_label}_{building.loc_key}.xlsx")
        if not detail:
            error.can_not_output(filename)
            return
        fixed_columns = [*group_titles.values(), *(COLUMN_HEADERS[k] for k in COLUMN_HEADERS if k in metric_keys)]
        goods_columns = [title for k, title in self.goods.items() if k in used_goods]
        inputs = {k: title for k, title in self.input_titles.items() if k in used_inputs}

        def values():
            for record, costs in detail:
                row = [*(record.get(k) for k in fixed_columns), *(record.get(k, 0) for k in goods_columns)]
                yield row, costs, record[COLUMN_HEADERS['input_cost']]

        self._write(filename, lambda path: write_sheet(path, fixed_columns + goods_columns, values(), len(detail), inputs))

    def _write(self, filename, save):
        target = self.directory / filename
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.directory, suffix='.xlsx', delete=False) as handle:
                temporary = Path(handle.name)
            save(temporary)
            temporary.replace(target)
        except (OSError, ValueError) as exc:
            self.failed = True
            print(f"错误：写入失败，{target}，{exc}")
        else:
            print(f"输出成功：{filename}")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
