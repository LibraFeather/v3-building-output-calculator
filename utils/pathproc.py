"""Select the base files and Mod overrides for a single run."""
from pathlib import Path
from utils.config import RunConfig
from utils.config_loader import read_object


class GameFiles:
    def __init__(self, config: RunConfig):
        self.config = config
        self.replaced = set()
        if config.mod:
            metadata = config.mod / '.metadata' / 'metadata.json'
            if metadata.is_file():
                custom = read_object(metadata).get('game_custom_data', {})
                paths = custom.get('replace_paths', []) if isinstance(custom, dict) else []
                if isinstance(paths, list):
                    self.replaced = {Path(p.replace('\\', '/')) for p in paths if isinstance(p, str)}

    def paths(self, folder) -> list[Path]:
        folder = Path(folder)
        roots = [self.config.vanilla, self.config.mod]
        if folder in self.replaced and self.config.mod and (self.config.mod / folder).is_dir():
            roots = [self.config.mod]
        selected = {}
        for root in roots:
            if root is None:
                continue
            directory = root / folder
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob('*')):
                if folder == Path('localization') and not path.name.endswith(f'l_{self.config.language}.yml'):
                    continue
                if path.is_file():
                    selected[path.relative_to(directory)] = path
        return list(selected.values())
