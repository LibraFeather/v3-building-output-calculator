"""Generate the vanilla overview PNG independently of the Excel export."""
from argparse import ArgumentParser
from collections import Counter
from math import isclose, isfinite
from pathlib import Path
import json

from models.result_cache import export_results
from models.excel_output import COLUMN_HEADERS, summary_methods
from utils.config import DEFAULT_MAX_COMBINATIONS, RunConfig
from utils.config_loader import application_dir


RULES = application_dir() / 'config' / 'overview_blacklist.json'
SCORE = '人均利润'
COLOR_SCALES = {
    SCORE: ((244, 142, 130), (255, 232, 156), (107, 193, 135)),
    '回报率': ((245, 151, 153), (249, 247, 244), (119, 170, 220)),
}


def metric_colors(values, stops):
    """Map the column's finite values linearly from low through middle to high."""
    numbers = {v for v in values if isinstance(v, (int, float)) and isfinite(v)}
    if not numbers:
        return {}
    low, high = min(numbers), max(numbers)
    if low == high:
        return {low: stops[1]}
    result = {}
    for value in numbers:
        t = 2 * ((value - low) / (high - low))
        segment = min(int(t), 1)
        fraction = t - segment
        result[value] = tuple(round(a + fraction * (b - a))
                              for a, b in zip(stops[segment], stops[segment + 1]))
    return result


def blocked_keys(groups):
    return {key for keys in groups.values() for key in keys}


def select_rows(buildings, rules):
    blocked_buildings = blocked_keys(rules['buildings'])
    blocked_methods = blocked_keys(rules['production_methods'])
    regular, conditional = [], []
    counts = Counter()
    for building, rows in buildings:
        counts['input_buildings'] += 1
        if building.loc_key in blocked_buildings:
            counts['blocked_buildings'] += 1
            blocked_count = sum(1 for _ in rows)
            counts['rows_from_blocked_buildings'] += blocked_count
            counts['input_rows'] += blocked_count
            continue
        best = {}
        for row in rows:
            counts['input_rows'] += 1
            methods = list(row['pm_data'].values())
            if any(pm.loc_key in blocked_methods for pm in methods):
                counts['rows_with_blocked_methods'] += 1
                continue
            metrics = row['processed_data']
            score = metrics['per_capita_profit']
            if not isinstance(score, (int, float)) or not isfinite(score) or score <= 0:
                continue
            # Keep alternatives from one method together; independent requirements
            # from different methods remain separate. Translation never identifies a scenario.
            requirements = {}
            for pm in methods:
                if pm.unlocking_principles:
                    choices = sorted((p.loc_key, p.loc_value) for p in pm.unlocking_principles)
                    requirements[tuple(k for k, _ in choices)] = ' 或 '.join(v for _, v in choices)
            scenario = tuple(sorted(requirements))
            if scenario in best and score <= best[scenario][SCORE]:
                continue
            labels = [pm.loc_value for pm in methods]
            slots = summary_methods(building.pmgs, labels, len(labels) > 4)
            best[scenario] = {
                '建筑': building.loc_value, '类型': building.display_bg.loc_value,
                '建筑键': building.loc_key, '方式键': tuple(pm.loc_key for pm in methods),
                '方案': ' 且 '.join(requirements[k] for k in scenario) or '无原则',
                **slots, **{COLUMN_HEADERS[k]: v for k, v in metrics.items()},
            }
        baseline = best.pop((), None)
        variants = sorted(best.values(), key=lambda r: -r[SCORE])
        if baseline:
            improved = [r for r in variants if r[SCORE] > baseline[SCORE]
                        and not isclose(r[SCORE], baseline[SCORE], rel_tol=1e-12)]
            regular.append([baseline, *improved])
        elif variants:
            conditional.append(variants)

    regular.sort(key=lambda group: -group[0][SCORE])
    conditional.sort(key=lambda group: -group[0][SCORE])
    ordered = []
    for rank, group in enumerate(regular, 1):
        for index, row in enumerate(group):
            row['排名'] = str(rank) if index == 0 else '增益'
            ordered.append(row)
    for group in conditional:
        for row in group:
            row['排名'] = '附'
            ordered.append(row)
    counts.update(main=len(regular), extras=sum(len(g)-1 for g in regular),
                  conditional_buildings=len(conditional), conditional_rows=sum(map(len, conditional)))
    return ordered, counts


def generate(game, png, *, limit=DEFAULT_MAX_COMBINATIONS, warnings=None):
    if png.suffix.lower() != '.png':
        raise ValueError('输出路径须为 PNG 文件。')
    if game is None or not (game / 'common' / 'production_methods').is_dir():
        raise ValueError('总图缺少有效的原版目录，请选取原版安装目录中的 game 文件夹（VANILLA_PATH）。')
    try:
        rules = json.loads(RULES.read_text(encoding='utf-8-sig'))
    except ValueError as exc:
        raise ValueError(f'无法读取总图黑名单 {RULES}，{exc}') from exc
    if not isinstance(rules, dict) or not isinstance(rules.get('reviewed_version'), str):
        raise ValueError(f'总图黑名单 {RULES} 缺少有效的 reviewed_version。')
    for field in ('buildings', 'production_methods'):
        groups = rules.get(field)
        if not isinstance(groups, dict) or not all(
            isinstance(keys, list) and all(isinstance(key, str) for key in keys)
            for keys in groups.values()
        ):
            raise ValueError(f'总图黑名单 {RULES} 的 {field} 应按原因分组列出键名。')
    # Read vanilla at base prices. No Mod folder, Excel input or export calls.
    config = RunConfig(vanilla=game, mod=None, output=png.parent, max_combinations_per_building=limit,
                       warnings=warnings or {})
    with export_results(config) as calc:
        known_buildings = set(calc.building_info_tree)
        known_methods = {pm.loc_key for b in calc.building_info_tree.values() for group in b.pmgs for pm in group.pms}
        for kind, known in [('buildings', known_buildings), ('production_methods', known_methods)]:
            missing = blocked_keys(rules[kind]) - known
            if missing:
                print(f"请复核黑名单，本次输入未找到 {kind} 条目：{', '.join(sorted(missing))}")
        rows, counts = select_rows(calc.iter_building_rows(), rules)
    render(rows, counts, png, rules['reviewed_version'])
    return counts


def render(rows, counts, target, version):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ModuleNotFoundError as exc:
        if exc.name != 'PIL':
            raise
        raise ValueError('生成总图需要 Pillow，请运行 python -m pip install -r requirements-overview.txt。') from exc

    if not rows:
        raise ValueError('筛选后没有人均利润为正的组合。')
    fonts = Path('C:/Windows/Fonts')
    def font(size, bold=False):
        return ImageFont.truetype(str(fonts / ('msyhbd.ttc' if bold else 'msyh.ttc')), size)

    body, strong, note = font(22), font(22, True), font(20)
    method_keys = [k for k in ('基础','次要','自动化','其他','其他2') if any(r.get(k) for r in rows)]
    method_keys += sorted({k for row in rows for k in row if isinstance(k, int)})
    metrics = ['商品投入总价值','商品产出总价值','劳动力总人数','利润',SCORE,'回报率']
    keys = ['排名','类型','建筑','方案',*method_keys,*metrics]
    titles = {'商品投入总价值':'投入','商品产出总价值':'产出','劳动力总人数':'劳动力'}
    def title(k):
        return f'方式 {k+1}' if isinstance(k,int) else titles.get(k,k)

    def display(row, k):
        v = row.get(k)
        if k == '回报率':
            return f'{v:.2%}' if isinstance(v,(float,int)) and isfinite(v) else '—'
        if isinstance(v,(float,int)):
            return f'{v:,.2f}'.rstrip('0').rstrip('.')
        return str(v) if v else ''

    widths = [round(max(strong.getlength(title(k)), *(body.getlength(display(r,k)) for r in rows))) + 30
              for k in keys]
    left, top, step, head = 34, 155, 43, 48
    width = 2*left + sum(widths)
    height = top + head + len(rows)*step + 96
    image = Image.new('RGB',(width,height),'#f8f9f6')
    d = ImageDraw.Draw(image)
    d.text((left,25),'常规建筑人均利润排行',font=font(44, True),fill='#17394b')
    d.text((width-left,52),f'VICTORIA 3  /  原版规则 {version}',anchor='rm',font=strong,fill='#386274')
    d.text((left,96),f"主榜 {counts['main']} 种建筑    ·    原则增益 {counts['extras']} 行    ·    按无原则最优解排序，附行紧随对应建筑",font=note,fill='#426173')
    categories = sorted({row['类型'] for row in rows})
    palette = ['#c6ddea','#d1e5cb','#e8d8bd','#b9dedb','#e2d4eb','#f4dbab','#ebcfc8',
               '#d3deef','#d8e4b5','#c4dfcc','#ddd6c1','#bbd3ed','#e1d5bd']
    colors = {name:palette[i % len(palette)] for i,name in enumerate(categories)}
    bars = dict(zip(metrics,['#f7d290','#a9c9eb','#ebc9de','#9ad3df']))
    maxima = {k:max(r[k] for r in rows) for k in bars}
    scales = {k: metric_colors((r.get(k) for r in rows), stops) for k, stops in COLOR_SCALES.items()}
    x = left
    for k, w in zip(keys, widths):
        d.rectangle((x,top,x+w-1,top+head-1), fill='#1c687c')
        d.text((x+w/2,top+head/2),title(k),anchor='mm',font=strong,fill='white')
        for i,r in enumerate(rows):
            y = top + head + i*step
            is_variant = r['排名'] in ('增益','附')
            base = ('#f1f7f4' if is_variant else ('#ffffff' if i%2==0 else '#f5f7f7'))
            if k in ('建筑','类型'):
                base = colors[r['类型']]
            if k == '方案' and is_variant:
                base = '#c8e6d4'
            if k in scales:
                base = scales[k].get(r.get(k), '#eceff0')
            d.rectangle((x,y,x+w-1,y+step-1), fill=base)
            if k in bars and r[k]>0 and maxima[k]>0:
                end = max(1,round((w-4)*r[k]/maxima[k]))
                d.rectangle((x+2,y+6,x+1+end,y+step-7),fill=bars[k])
            numeric = k in metrics
            d.text((x+w-10 if numeric else x+10,y+step/2),display(r,k),
                   font=body,anchor='rm' if numeric else 'lm',fill='#153442')
            d.line((x,y+step-1,x+w-1,y+step-1),fill='#ccd8d9')
        x += w
        d.line((x-1,top,x-1,height-97),fill='#bacacc')
    d.text((left,height-74),'一级满员 · 商品基础价 · 人均利润按年折算，未扣工资。无原则方案仍受科技、法律和投入条件约束。色阶从低到高：人均利润 红→黄→绿，回报率 红→白→蓝。',font=note,fill='#405967')
    d.text((left,height-42),'增益行列出采用原则后的人均利润；同收益只列无原则解。附表示仅有原则方案盈利。零投入的回报率以“—”表示。',font=note,fill='#405967')
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, format='PNG')


if __name__ == '__main__':
    parser = ArgumentParser(description='从原版游戏目录独立生成建筑排行 PNG。')
    parser.add_argument('game', type=Path, help='原版安装目录下的 game 文件夹')
    parser.add_argument('png', type=Path, help='输出 PNG 路径')
    args = parser.parse_args()
    print(dict(generate(args.game, args.png)))
