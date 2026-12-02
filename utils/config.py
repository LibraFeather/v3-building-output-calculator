"""Settings for one calculation. Relative paths use the launch directory."""
from dataclasses import dataclass, field
from math import isfinite
from pathlib import Path

from constants.path import OUTPUT_PATH
from utils.config_loader import application_dir, read_object


DEFAULT_MAX_COMBINATIONS = 10_000


@dataclass
class RunConfig:
    vanilla: Path | None
    mod: Path | None
    output: Path
    language: str = 'simp_chinese'
    prices: dict = field(default_factory=dict)
    warnings: dict = field(default_factory=dict)
    max_combinations_per_building: int = DEFAULT_MAX_COMBINATIONS
    output_mode: str = 'tables'

    def price_overrides(self):
        return {key: value for key, value in self.prices.items() if value != 1}

    @classmethod
    def load(cls, app_dir=None, work_dir=None):
        directory = (Path(app_dir) if app_dir else application_dir()) / 'config'
        base = Path(work_dir or Path.cwd()).resolve()
        data = read_object(directory / 'config.json')
        warnings = read_object(directory / 'warning_settings.json')

        mode = data.get('OUTPUT_MODE', 'tables')
        if mode not in ('tables', 'overview', 'both'):
            raise ValueError('OUTPUT_MODE 应为 tables、overview 或 both。')

        def directory_for(key, default):
            raw = data.get(key) or default
            if isinstance(raw, str) and raw:
                path = base / raw
                try:
                    if path.is_dir():
                        return path
                except OSError as exc:
                    print(f"提醒：无法访问 {key}，{exc}")
                    return None
            print(f"提醒：找不到输入目录 {key}，{raw}")
            return None

        prices = {}
        offsets = data.get('GOODS_COST_OFFSET', {})
        if isinstance(offsets, dict):
            for key, value in offsets.items():
                if type(value) in (float, int) and isfinite(value):
                    prices[key] = value
                else:
                    print(f"提醒：商品价格倍率无效，{key} 使用 1")
        language = data.get('LOCALIZATION', 'simp_chinese')
        if not isinstance(language, str) or not language.strip():
            print("提醒：LOCALIZATION 无效，使用 simp_chinese")
            language = 'simp_chinese'
        limit = data.get('MAX_COMBINATIONS_PER_BUILDING', DEFAULT_MAX_COMBINATIONS)
        if type(limit) is not int or limit < 1:
            print(f"提醒：MAX_COMBINATIONS_PER_BUILDING 应为正整数，使用 {DEFAULT_MAX_COMBINATIONS}")
            limit = DEFAULT_MAX_COMBINATIONS
        mod = None if mode == 'overview' else directory_for('MOD_PATH', '_input')
        return cls(directory_for('VANILLA_PATH', ''), mod,
                   base / OUTPUT_PATH / 'buildings', language,
                   prices, warnings, max_combinations_per_building=limit, output_mode=mode)

    def warning_enabled(self, name, default):
        return str(self.warnings.get(name, default)).lower() == 'true'
