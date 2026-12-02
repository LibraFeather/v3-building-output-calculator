"""Production-method conditions and non-goods effects, read once per definition."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import isfinite
import re


REFERENCE_HEADERS = {
    'required_input_goods': '所需可用商品',
    'unlocking_geographic_regions': '适用地理区域',
    'unlocking_company_categories': '适用公司类别',
    'unlocking_religions': '所需宗教',
    'disallowing_religions': '排除宗教',
    'unlocking_global_technologies': '所需全球科技',
    'replacement_if_valid': '有效时替换为',
}
CONDITION_HEADERS = REFERENCE_HEADERS | {
    'replaces': '可替代的方式',
    'is_hidden_when_unavailable': '不可用时隐藏的方式',
    'profession_ratio': '职业配比（权重）',
}
COUNTRY_OUTPUTS = {
    'country_ship_construction_add': '舰船建造力',
    'country_construction_add': '建造力',
    'country_bureaucracy_add': '行政力',
    'country_minting_add': '铸币收入',
}
TRAINING_HEADERS = {
    'unscaled': '训练率加成（固定）',
    'level_scaled': '训练率加成（每级）',
    'workforce_scaled': '训练率加成（随就业）',
}
EXTRA_HEADERS = CONDITION_HEADERS | COUNTRY_OUTPUTS | TRAINING_HEADERS


@dataclass
class MethodDetails:
    required_laws: frozenset = frozenset()
    banned_laws: frozenset = frozenset()
    labels: dict = field(default_factory=dict)
    effects: dict = field(default_factory=dict)


def entries(value):
    """Repeated script fields can arrive as nested lists; keep declaration order."""
    if isinstance(value, list):
        for part in value:
            yield from entries(part)
    else:
        yield value


def reference_keys(raw, field_name):
    keys = {}
    complete = True
    for value in entries(raw.block.get(field_name, [])):
        if value == {}:
            continue
        if isinstance(value, str) and value.strip():
            keys[value] = None
        else:
            complete = False
            print(f"提醒：{raw.path} {raw.loc_key}.{field_name} 含无效引用 {value}")
    return tuple(keys), complete


def mappings(raw, value, field_name):
    if isinstance(value, list) and len(value) > 1:
        print(f"提醒：{raw.path} {raw.loc_key}.{field_name} 重复声明，合并有效脚本块")
    for block in entries(value):
        if isinstance(block, dict):
            yield block
        else:
            print(f"提醒：{raw.path} {raw.loc_key}.{field_name} 需要脚本块，跳过 {block}")


def numeric_value(raw, number, field_name, nonnegative=False, allow_nonfinite=False):
    if type(number) in (int, float):
        try:
            valid = allow_nonfinite or isfinite(number)
        except OverflowError:
            valid = False
        if valid and (not nonnegative or number >= 0):
            return number
    print(f"提醒：{raw.path} {raw.loc_key}.{field_name} 数值无效，跳过 {number}")
    return None


@dataclass
class MethodModifiers:
    building: dict = field(default_factory=dict)
    effects: Counter = field(default_factory=Counter)


def modifier_declarations(raw, scope):
    for block in mappings(raw, raw.block.get(scope, []), scope):
        for scale in TRAINING_HEADERS:
            path = f'{scope}.{scale}'
            for mods in mappings(raw, block.get(scale, []), path):
                for key, value in mods.items():
                    yield scale, key, value


def read_modifiers(raw):
    """Merge repeated scope, scale and numeric declarations in source order."""
    result = MethodModifiers()
    for scope in ('building_modifiers', 'country_modifiers'):
        for scale, key, value in modifier_declarations(raw, scope):
            if scope == 'country_modifiers':
                if key not in COUNTRY_OUTPUTS:
                    continue
                target, column = result.effects, key
            elif key == 'building_training_rate_add':
                target, column = result.effects, scale
            else:
                target, column = result.building.setdefault(scale, Counter()), key
            path = f'{scope}.{scale}.{key}'
            for number in entries(value):
                # Goods can overflow; their historical display is handled at export.
                amount = numeric_value(raw, number, path, allow_nonfinite=target is not result.effects)
                if amount is not None:
                    target[column] += amount
    return result


def read_laws(raw, details, laws, label):
    for field_name in ('unlocking_laws', 'disallowing_laws'):
        keys, complete = reference_keys(raw, field_name)
        known = frozenset(item for item in keys if item in laws)
        missing = [item for item in keys if item not in laws]
        if missing:
            print(f"提醒：{raw.path} {raw.loc_key}.{field_name} 缺少法律定义 {', '.join(missing)}")
        required = field_name == 'unlocking_laws'
        if required:
            # An unknown alternative may still satisfy the entire requirement.
            if complete and not missing:
                details.required_laws = known
        else:
            details.banned_laws = known
        values = [label(item) if item in known else f'{item}（缺少定义）' for item in keys]
        if not complete:
            values.append('未解析')
        if values:
            details.labels[field_name] = (' 或 ' if required else '、').join(values)


def profession_weights(raw, label):
    parts = []
    for block in entries(raw.block.get('profession_ratio', [])):
        if not isinstance(block, dict):
            print(f"提醒：{raw.path} {raw.loc_key}.profession_ratio 需要脚本块，跳过 {block}")
            parts.append('未解析')
            continue
        for profession, value in block.items():
            for weight in entries(value):
                number = numeric_value(raw, weight, f'profession_ratio.{profession}', nonnegative=True)
                parts.append(f"{label(profession)} {number if number is not None else '未解析'}")
    return ' / '.join(parts)


def read_method_details(methods, names, laws, modifiers):
    def label(key):
        # Excel cannot render the inline icons used in the game's localization.
        text = re.sub(r'@[\w.-]+!|\[Nbsp\]', '', names.get(key, key)).strip()
        return f'{text} [{key}]' if text and text != key else key

    result = {}
    replaced_by = defaultdict(list)
    for key, raw in methods.items():
        details = MethodDetails(effects=modifiers[key].effects)
        result[key] = details
        read_laws(raw, details, laws, label)
        for field_name in REFERENCE_HEADERS:
            keys, complete = reference_keys(raw, field_name)
            values = []
            for item in keys:
                text = label(item)
                if field_name == 'replacement_if_valid':
                    if item in methods:
                        replaced_by[item].append(label(key))
                    else:
                        text += '（缺少目标定义）'
                        print(f"提醒：{raw.path} {key}.{field_name} 缺少目标 {item}")
                values.append(text)
            if not complete:
                values.append('未解析')
            if values:
                details.labels[field_name] = '、'.join(values)
        if raw.block.get('is_hidden_when_unavailable') == 'yes':
            details.labels['is_hidden_when_unavailable'] = label(key)
        weights = profession_weights(raw, label)
        if weights:
            details.labels['profession_ratio'] = weights
    for target, sources in replaced_by.items():
        result[target].labels['replaces'] = '、'.join(sources)
    return result


def combination_details(methods):
    labels = defaultdict(list)
    effects = Counter()
    for pm in methods:
        effects.update(pm.details.effects)
        for key, text in pm.details.labels.items():
            if key not in ('unlocking_laws', 'disallowing_laws', 'is_hidden_when_unavailable'):
                text = f'{pm.loc_key} → {text}'
            if text not in labels[key]:
                labels[key].append(text)
    cells = dict(effects)
    for key, parts in labels.items():
        cells[key] = (' 且 '.join(f'({p})' for p in parts) if key == 'unlocking_laws' and len(parts) > 1
                      else '；'.join(parts))
    return cells
