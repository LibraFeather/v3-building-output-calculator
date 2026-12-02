"""Persistent, streaming input for the two exporters. Only plain export data is stored."""
from collections import namedtuple
from contextlib import contextmanager, redirect_stdout
from hashlib import file_digest, sha256
from os.path import normcase
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile, TemporaryFile
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile
from zlib import error as CompressionError
import json
import sys

from models.calculator import Calculator
from models.method_details import MethodDetails
from models.metrics import MissingReason
from models.model import Info
from utils.config_loader import application_dir
from utils.game_data_mapper import OBJ_TYPE_PATH_DICT
from utils.pathproc import GameFiles


# Bump when calculation semantics, the stored fields or their decoding change.
CACHE_VERSION = 2
Method = namedtuple('Method', 'loc_key loc_value unlocking_principles details')
Group = namedtuple('Group', 'loc_key loc_value pms')
Building = namedtuple('Building', 'loc_key loc_value display_bg pmgs')


def fingerprint(config):
    files = GameFiles(config)
    inputs = []
    uses_mod = False
    folders = [Path('common') / folder for folder in OBJ_TYPE_PATH_DICT.values()]
    for folder in [*folders, Path('localization')]:
        if folder in files.replaced and (config.mod / folder).is_dir():
            uses_mod = True
        paths = files.paths(folder)
        if folder == Path('common/buildings') and not any(
            not p.name.endswith('.md') and p.stat().st_size for p in paths
        ):
            raise ValueError('没有可计算的建筑输入。请检查原版或 Mod 目录的 common/buildings 是否含建筑定义文件。')
        for path in paths:
            if folder != Path('localization') and path.name.endswith('.md'):
                continue
            if config.mod and path.is_relative_to(config.mod):
                uses_mod = True
            with path.open('rb') as stream:
                inputs.append((normcase(path.resolve()), file_digest(stream, 'sha256').hexdigest()))

    settings = [normcase(config.vanilla.resolve()) if config.vanilla else None,
                normcase(config.mod.resolve()) if uses_mod else None, config.language,
                config.price_overrides(), config.max_combinations_per_building,
                [config.warning_enabled(key, default) for key, default in (
                    ('SHOW_LACK_LOCALIZATION_WARNING', False), ('SHOW_LOCALIZATION_WARNING', True),
                    ('SHOW_DUPLICATE_KEY_WARNING', True))]]
    slot = sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    signature = sha256(json.dumps([CACHE_VERSION, slot, inputs]).encode()).hexdigest()
    return slot, signature


def label(obj):
    return [obj.loc_key, obj.loc_value]


def building_metadata(building):
    groups = []
    for group in building.pmgs:
        methods = [[*label(pm), [label(p) for p in pm.unlocking_principles],
                    sorted(pm.details.required_laws), sorted(pm.details.banned_laws)] for pm in group.pms]
        groups.append([*label(group), methods])
    return [*label(building), label(building.display_bg), groups]


def restore_building(record):
    key, name, bg, group_data = record
    groups = []
    for group_key, group_name, method_data in group_data:
        methods = [Method(k, n, [Info(*p) for p in principles],
                          MethodDetails(required_laws=frozenset(required), banned_laws=frozenset(banned)))
                   for k, n, principles, required, banned in method_data]
        groups.append(Group(group_key, group_name, methods))
    return Building(key, name, Info(*bg), groups)


def save_results(target, config, signature):
    with ZipFile(target, 'w', compression=ZIP_DEFLATED, compresslevel=1) as archive:
        # Keep Mod diagnostics available on every hit, including skipped buildings.
        with TemporaryFile('w+t', encoding='utf-8') as log, redirect_stdout(log):
            calc = Calculator(config)
            eligible = []
            for index, (building, rows) in enumerate(calc.iter_building_rows()):
                eligible.append(building.loc_key)
                with archive.open(f'rows/{index}', 'w', force_zip64=True) as member:
                    for row in rows:
                        packed = dict(row, pm_data={g: pm.loc_key for g, pm in row['pm_data'].items()},
                                      metric_issues={k: v.name for k, v in row['metric_issues'].items()},
                                      goods_data={k: v for k, v in row['goods_data'].items() if v != 0})
                        member.write((json.dumps(packed, ensure_ascii=False, separators=(',', ':')) + '\n').encode())
            log.seek(0)
            with archive.open('diagnostics', 'w', force_zip64=True) as member:
                copyfileobj(log.buffer, member)
        manifest = dict(signature=signature, goods=[label(g) for g in calc.goods_info.values()],
                        buildings=[building_metadata(b) for b in calc.building_info_tree.values()],
                        eligible=eligible)
        archive.writestr('manifest', json.dumps(manifest, ensure_ascii=False))


class SavedResults:
    def __init__(self, archive, manifest):
        self.archive = archive
        self.goods_info = {key: Info(key, name) for key, name in manifest['goods']}
        self.building_info_tree = {b.loc_key: b for b in map(restore_building, manifest['buildings'])}
        self.eligible = manifest['eligible']

    def iter_building_rows(self):
        for index, key in enumerate(self.eligible):
            building = self.building_info_tree[key]
            yield building, self._rows(index, building)

    def _rows(self, index, building):
        methods = {g.loc_key: {pm.loc_key: pm for pm in g.pms} for g in building.pmgs}
        with self.archive.open(f'rows/{index}') as member:
            for line in member:
                row = json.loads(line)
                row['pm_data'] = {g: methods[g][pm] for g, pm in row['pm_data'].items()}
                row['metric_issues'] = {k: MissingReason[v] for k, v in row['metric_issues'].items()}
                yield row


def open_results(path, signature):
    archive = ZipFile(path)
    try:
        manifest = json.loads(archive.read('manifest'))
        if manifest['signature'] != signature:
            archive.close()
            return None
        if archive.testzip() is not None:
            raise BadZipFile('数据校验失败')
        results = SavedResults(archive, manifest)
        archive.getinfo('diagnostics')
        for index, key in enumerate(results.eligible):
            if key not in results.building_info_tree:
                raise ValueError('缺少建筑信息')
            archive.getinfo(f'rows/{index}')
        return results
    except BaseException:
        archive.close()
        raise


@contextmanager
def export_results(config):
    """Publish only complete snapshots. Failed cache I/O falls back to live calculation."""
    saved = None
    temporary = None
    try:
        directory = application_dir() / '_output' / 'cache'
        slot, signature = fingerprint(config)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f'{slot}.zip'
        try:
            saved = open_results(path, signature)
        except FileNotFoundError:
            pass
        except (BadZipFile, CompressionError, EOFError, KeyError, ValueError, TypeError, RuntimeError) as exc:
            print(f'提醒：计算缓存损坏，将重建，{exc}')
        if saved is None:
            with NamedTemporaryFile(dir=directory, delete=False) as handle:
                temporary = Path(handle.name)
            save_results(temporary, config, signature)
            if fingerprint(config) == (slot, signature):
                temporary.replace(path)
                temporary = None
                saved = open_results(path, signature)
                if saved is not None:
                    print('已建立计算缓存。')
            else:
                print('提醒：计算期间输入发生变化，本次重新读取。')
        else:
            print('已命中计算缓存。')
    except OSError as exc:
        print(f'提醒：计算缓存不可用，本次直接计算，{exc}')
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as exc:
                print(f'提醒：无法清理临时缓存 {temporary}，{exc}')
    if saved is None:
        yield Calculator(config)
    else:
        with saved.archive:
            with saved.archive.open('diagnostics') as log:
                for line in log:
                    sys.stdout.write(line.decode('utf-8').rstrip('\r\n') + '\n')
            yield saved
