"""Generate the vanilla overview PNG independently of the Excel export."""
from argparse import ArgumentParser
from collections import Counter
from functools import lru_cache
from math import ceil, floor, isclose, isfinite
from pathlib import Path
import json

from models.result_cache import export_results
from models.excel_output import COLUMN_HEADERS, summary_methods
from utils.config import DEFAULT_MAX_COMBINATIONS, RunConfig
from utils.config_loader import application_dir


RULES = application_dir() / 'config' / 'overview_blacklist.json'
SCORE = '人均利润'
BASE_LAW = 'law_slavery_banned'
# Vanilla 1.15.2, lawgroup_slavery. Other law groups are not fixed by the chart.
SLAVERY_LAWS = {
    BASE_LAW: '禁止蓄奴',
    'law_slave_trade': '奴隶贸易',
    'law_legacy_slavery': '遗留奴隶制',
    'law_debt_slavery': '债务奴隶制',
    'law_colonial_slavery': '殖民地奴隶制',
}
# Names from the reviewed vanilla localization. Unknown future keys stay visible.
LAW_NAMES = SLAVERY_LAWS | {
    'law_state_religion': '国教', 'law_state_atheism': '国家无神论', 'law_industry_banned': '禁止工业',
    'law_tenant_farmers': '佃农', 'law_commercialized_agriculture': '商品化农业',
    'law_latifundias': '大庄园制', 'law_expanded_latifundias': '扩大大庄园制',
    'law_right_to_associate': '组织工会权', 'law_corporatized_unions': '法团化工会',
    'law_factory_councils': '工厂委员会', 'law_guaranteed_liberties': '保障自由',
    'law_regulatory_bodies': '监管机构', 'law_worker_protections': '劳动者保障',
    'law_collectivized_agriculture': '集体化农业', 'law_homesteading': '宅地法',
    'law_peasant_proprietorship': '农民产权', 'law_multicultural': '文化多元',
    'law_wage_subsidies': '工资补贴', 'law_old_age_pension': '养老金', 'law_censorship': '出版物审查',
}
STANDARD, WORKER, SLAVE = '标准条件', '剥削压榨', '暴力对待'
TOBACCO_OPTIONS = {'lectors_tobacco', 'radio_stations_tobacco'}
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


def law_conditions(methods):
    banned = set().union(*(pm.details.banned_laws for pm in methods))
    required = tuple(pm.details.required_laws - banned for pm in methods if pm.details.required_laws)
    return required, banned


def available_slavery_laws(conditions):
    required, banned = conditions
    allowed = SLAVERY_LAWS.keys() - banned
    for choices in required:
        # A surviving alternative from another group can satisfy this OR-clause.
        if choices <= SLAVERY_LAWS.keys():
            allowed.intersection_update(choices)
    return allowed


def principle_conditions(methods):
    clauses = {}
    for pm in methods:
        if pm.unlocking_principles:
            choices = sorted((p.loc_key, p.loc_value) for p in pm.unlocking_principles)
            text = ' 或 '.join(v for _, v in choices)
            clauses[tuple(k for k, _ in choices)] = f'（{text}）' if len(choices) > 1 else text
    # A required clause A already satisfies a broader clause (A or B).
    key = tuple(sorted(k for k in clauses if not any(set(other) < set(k) for other in clauses)))
    return key, ' 且 '.join(clauses[k] for k in key) or '无原则'


def implies(stronger, weaker):
    """Each OR-clause of the weaker requirement follows from a clause of the stronger."""
    return all(any(set(a).issubset(b) for a in stronger) for b in weaker)


def covers(laws, other):
    required, banned = laws
    other_required, other_banned = other
    return banned <= other_banned and implies(other_required, required)


def record_choice(choices, candidate):
    """Keep the top score and all legally incomparable ways of reaching it."""
    score = candidate[SCORE]
    if not choices or score > choices[0][SCORE]:
        choices[:] = [candidate]
    elif score == choices[0][SCORE]:
        laws = candidate['法律条件']
        if not any(covers(old['法律条件'], laws) for old in choices):
            choices[:] = [old for old in choices if not covers(laws, old['法律条件'])]
            choices.append(candidate)


def conditions_under_law(row, law):
    required, banned = row['法律条件']
    return ([clause - SLAVERY_LAWS.keys() for clause in required if law not in clause],
            banned - SLAVERY_LAWS.keys())


def building_scenarios(best):
    reference = best[BASE_LAW]
    baseline = reference.get((), [])
    result = [dict(row, 方案='禁止蓄奴 · 无原则', 排名='同收益方案') for row in baseline]
    variants = {}
    for law, scenarios in best.items():
        for principles, choices in scenarios.items():
            if law == BASE_LAW and not principles:
                continue
            comparisons = [other for key, choices_at_key in scenarios.items()
                           if key != principles and implies(principles, key) for other in choices_at_key]
            if law != BASE_LAW:
                comparisons.extend(other for key, choices_at_key in reference.items() if implies(principles, key)
                                   for other in choices_at_key if law in available_slavery_laws(other['法律条件']))
            for row in choices:
                if any((other[SCORE] >= row[SCORE] or isclose(other[SCORE], row[SCORE], rel_tol=1e-12))
                       and covers(conditions_under_law(other, law), conditions_under_law(row, law))
                       for other in comparisons):
                    continue
                identity = row['方式键']
                if identity not in variants:
                    variants[identity] = (row, [], principles)
                variants[identity][1].append(law)

    for row, laws, principles in sorted(variants.values(), key=lambda item: -item[0][SCORE]):
        if BASE_LAW in laws:
            kind = '原则增益'
        elif principles:
            kind = '法律＋原则增益'
        else:
            kind = '法律增益'
        if baseline and row[SCORE] <= baseline[0][SCORE]:
            kind = '条件方案'
        law_text = ' 或 '.join(SLAVERY_LAWS[k] for k in laws)
        result.append(dict(row, 方案=f"{law_text} · {row['方案']}", 排名=kind if baseline else '附'))
    return baseline, result


def labour_tier(methods):
    for pm in methods:
        key = pm.loc_key
        if key in ('default_labour', 'default_labour_tobacco'):
            return STANDARD
        if key.startswith('worker_exploitation_'):
            return WORKER
        if key.startswith('slave_exploitation_'):
            return SLAVE
        if key in TOBACCO_OPTIONS:
            return key
    return None


def tiered_scenarios(tiers):
    # Ordinary buildings (including the free-church reference) use None.
    reference = STANDARD if STANDARD in tiers else None
    baseline, result = building_scenarios(tiers[reference]) if reference in tiers else ([], [])
    seen = {r['方式键'] for r in result}
    order = [WORKER, SLAVE, *sorted(TOBACCO_OPTIONS), *tiers]
    for tier in dict.fromkeys(order):
        if tier == reference or tier not in tiers:
            continue
        _, variants = building_scenarios(tiers[tier])
        for row in variants:
            if tier in TOBACCO_OPTIONS and baseline and row[SCORE] <= baseline[0][SCORE]:
                continue
            if row['方式键'] in seen:
                continue
            seen.add(row['方式键'])
            kind = '烟草特有' if tier in TOBACCO_OPTIONS else tier
            row['排名'] = '待归类' if isinstance(kind, tuple) else kind
            result.append(row)
    return baseline, result


def describe_laws(rows):
    notes = {}
    for row in rows:
        required, banned = row['法律条件']
        parts = []
        if row['工作条件']:
            allowed = available_slavery_laws((required, banned))
            excluded = SLAVERY_LAWS.keys() - allowed
            if excluded:
                if len(excluded) < len(allowed):
                    parts.append('、'.join(v for k, v in SLAVERY_LAWS.items() if k in excluded) + '时禁用')
                else:
                    parts.append('须' + '或'.join(v for k, v in SLAVERY_LAWS.items() if k in allowed))
        else:
            parts.append(row['方案'])
        bans = banned - SLAVERY_LAWS.keys()
        clauses = [cl for cl in required if not cl <= SLAVERY_LAWS.keys()]
        restrictions = ['须' + '或'.join(LAW_NAMES.get(k, k) for k in sorted(cl)) for cl in clauses]
        if bans:
            names = [v for k, v in LAW_NAMES.items() if k in bans] + sorted(bans - LAW_NAMES.keys())
            restrictions.append('、'.join(names) + ('时禁用' if len(names) == 1 else '中任一项生效时禁用'))
        detail = '；'.join(restrictions)
        if bans == {'law_industry_banned'} or len(detail) > 24 or len(bans) > 2:
            number = notes.setdefault(detail, len(notes) + 1)
            row['法律图注'] = f'〔{number}〕{detail}'
            if detail == '禁止工业时禁用':
                short = '禁止工业时禁用'
                row['法律图注'] += '。该限制适用于本行生产方式组合。'
            elif not clauses:
                short = f'排除 {len(bans)} 项法律'
            elif any('law_tenant_farmers' in cl for cl in clauses):
                short = '土地法律条件'
            else:
                short = '法律条件'
            parts.append(f'{short}〔{number}〕')
        elif detail:
            parts.append(detail)
        if row['工作条件']:
            parts = parts or ['无法律限制']
            if row['原则'] != '无原则':
                parts.append(row['原则'])
        if row['排名'] == '禁止工业方案':
            parts.append('实行禁止工业')
        row['方案'] = ' · '.join(parts)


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
        tiers = {}
        work_groups = {g.loc_key for g in building.pmgs if labour_tier(getattr(g, 'pms', ()))}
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
            scenario, principle_text = principle_conditions(methods)
            conditions = law_conditions(methods)
            tier = labour_tier(methods)
            if tier is None and work_groups:
                tier = tuple(pm.loc_key for key, pm in row['pm_data'].items() if key in work_groups)
            buckets = [tier]
            if building.loc_key == 'building_urban_center':
                for religion in ('law_state_religion', 'law_state_atheism'):
                    if {religion} in conditions[0]:
                        buckets = [LAW_NAMES[religion] + '方案']
                        break
            if building.loc_key == 'building_iron_mine' and 'law_industry_banned' not in conditions[1]:
                buckets.append('禁止工业方案')
            labels = [pm.loc_value for pm in methods]
            slots = summary_methods(building.pmgs, labels, len(labels) > 4)
            candidate = {
                '建筑': building.loc_value, '类型': building.display_bg.loc_value,
                '建筑键': building.loc_key, '方式键': tuple(pm.loc_key for pm in methods),
                '方案': principle_text, '原则': principle_text, '法律条件': conditions, '工作条件': tier,
                **slots, **{COLUMN_HEADERS[k]: v for k, v in metrics.items()},
            }
            for bucket in buckets:
                if bucket not in tiers:
                    tiers[bucket] = {law: {} for law in SLAVERY_LAWS}
                for law in available_slavery_laws(conditions):
                    record_choice(tiers[bucket][law].setdefault(scenario, []), candidate)
        baseline, result = tiered_scenarios(tiers)
        if result:
            (regular if baseline else conditional).append(result)

    regular.sort(key=lambda group: -group[0][SCORE])
    conditional.sort(key=lambda group: -group[0][SCORE])
    ordered = []
    for rank, group in enumerate(regular, 1):
        group[0]['排名'] = str(rank)
        ordered.extend(group)
    for group in conditional:
        ordered.extend(group)
    counts.update(main=len(regular), extras=sum(len(g)-1 for g in regular),
                  conditional_buildings=len(conditional), conditional_rows=sum(map(len, conditional)))
    describe_laws(ordered)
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
    scale = 4

    def font(size, bold=False):
        return ImageFont.truetype(str(fonts / ('msyhbd.ttc' if bold else 'msyh.ttc')), size * scale)

    @lru_cache(maxsize=512)
    def text_mask(value, face, anchor):
        # Rasterize individual labels so memory does not grow with 16x the chart area.
        l, t, r, b = face.getbbox(value, anchor=anchor)
        left, top = floor(l / scale) - 2, floor(t / scale) - 2
        w, h = ceil(r / scale) + 2 - left, ceil(b / scale) + 2 - top
        mask = Image.new('L', (w * scale, h * scale))
        ImageDraw.Draw(mask).text((-left * scale, -top * scale), value,
                                  font=face, anchor=anchor, fill=255)
        return mask.resize((w, h), Image.Resampling.LANCZOS), left, top

    def draw_text(xy, value, *, font, fill, anchor='la'):
        if value:
            mask, dx, dy = text_mask(value, font, anchor)
            image.paste(fill, (round(xy[0]) + dx, round(xy[1]) + dy), mask)

    body, strong, note = font(22), font(22, True), font(20)
    method_keys = [k for k in ('基础','次要','自动化','其他','其他2') if any(r.get(k) for r in rows)]
    method_keys += sorted({k for row in rows for k in row if isinstance(k, int)})
    metrics = ['商品投入总价值','商品产出总价值','劳动力总人数','利润',SCORE,'回报率']
    keys = ['排名','类型','建筑','方案',*method_keys,*metrics]
    titles = {'方案':'法律与原则', '商品投入总价值':'投入','商品产出总价值':'产出','劳动力总人数':'劳动力'}
    def title(k):
        return f'方式 {k+1}' if isinstance(k,int) else titles.get(k,k)

    def display(row, k):
        v = row.get(k)
        if k == '回报率':
            return f'{v:.2%}' if isinstance(v,(float,int)) and isfinite(v) else '—'
        if isinstance(v,(float,int)):
            return f'{v:,.2f}'.rstrip('0').rstrip('.')
        return str(v).replace('‑', '-') if v else ''

    widths = [round(max(strong.getlength(title(k)), *(body.getlength(display(r,k)) for r in rows)) / scale) + 30
              for k in keys]
    left, top, step, head = 34, 155, 43, 48
    width = 2*left + sum(widths)
    legal_notes = list(dict.fromkeys(r['法律图注'] for r in rows if '法律图注' in r))
    table_end = top + head + len(rows)*step
    height = table_end + 96 + 32*len(legal_notes)
    image = Image.new('RGB',(width,height),'#f8f9f6')
    d = ImageDraw.Draw(image)
    draw_text((left,25),'常规建筑人均利润排行',font=font(44, True),fill='#17394b')
    draw_text((width-left,52),f'VICTORIA 3  /  黑名单核对版本 {version}',anchor='rm',font=strong,fill='#386274')
    draw_text((left,96),f"主榜 {counts['main']} 种建筑    ·    补充方案 {counts['extras']} 行    ·    条件附行 {counts['conditional_rows']} 行    ·    禁止蓄奴、无原则；分档种植园按标准条件排名",font=note,fill='#426173')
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
        draw_text((x+w/2,top+head/2),title(k),anchor='mm',font=strong,fill='white')
        for i,r in enumerate(rows):
            y = top + head + i*step
            is_variant = not r['排名'].isdigit()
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
            draw_text((x+w-10 if numeric else x+10,y+step/2),display(r,k),
                   font=body,anchor='rm' if numeric else 'lm',fill='#153442')
            d.line((x,y+step-1,x+w-1,y+step-1),fill='#ccd8d9')
        x += w
        d.line((x-1,top,x-1,table_end-1),fill='#bacacc')
    draw_text((left,table_end+22),'一级满员 · 商品基础价 · 人均利润按年折算，未扣工资。主行固定禁止蓄奴，城镇中心按自由教堂排名，科技和投入条件仍适用。色阶从低到高：人均利润 红→黄→绿，回报率 红→白→蓝。',font=note,fill='#405967')
    draw_text((left,table_end+54),'种植园各档列实际人均利润。法律列说明所选生产方式的条件，未标原则即无原则要求。“附”为仅在特定条件下盈利，零投入的回报率用“—”表示。',font=note,fill='#405967')
    for i, text in enumerate(legal_notes):
        draw_text((left,table_end+86+32*i),text,font=note,fill='#17394b')
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, format='PNG')


if __name__ == '__main__':
    parser = ArgumentParser(description='从原版游戏目录独立生成建筑排行 PNG。')
    parser.add_argument('game', type=Path, help='原版安装目录下的 game 文件夹')
    parser.add_argument('png', type=Path, help='输出 PNG 路径')
    args = parser.parse_args()
    print(dict(generate(args.game, args.png)))
