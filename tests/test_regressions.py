from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest

from models.model import RawGameObject
from models.method_details import read_modifiers
from utils import error, textproc


class ScriptTests(unittest.TestCase):
    def test_literals_and_following_fields(self):
        text = 'example = { title = "A#{B\\"C" # comment }\n x = 2 x = 3 }\nafter = 4'
        objects = textproc.convert_text_into_game_object_dict(text, None, None, 'mod.txt')
        self.assertEqual(objects['example'].block, {'title': '"A#{B\\"C"', 'x': [2, 3]})
        self.assertEqual(objects['after'].block, 4)

    def test_ordered_logic_and_recovery_after_unclosed_quote(self):
        sample = 'sample = { value = "unfinished\n x = 2 add = 1 add = 3 }'
        with redirect_stdout(StringIO()) as messages:
            obj = textproc.convert_text_into_game_object_dict(sample, None, None, 'sample.txt')['sample']
        self.assertEqual(obj.block['x'], 2)
        self.assertEqual([obj.block['add.[0]'], obj.block['add.[1]']], [1, 3])
        self.assertIn('sample.txt', messages.getvalue())

    def test_unknown_numeric_item_keeps_valid_siblings(self):
        obj = RawGameObject('mod.txt', 'pm', 'pm_test', {'building_modifiers': {'level_scaled': {'goods_output_grain_add': [2, 'unknown', 3]}}}, '')
        with redirect_stdout(StringIO()) as messages:
            result = read_modifiers(obj).building['level_scaled']
        self.assertEqual(result, {'goods_output_grain_add': 5})
        self.assertIn('unknown', messages.getvalue())

    def test_custom_principle_and_missing_translation(self):
        result = {}
        error.localize_principle(result, ['custom', 'other'], {'custom': '自定义'})
        self.assertEqual(result, {'custom': '自定义', 'other': 'other'})


class FileTests(unittest.TestCase):
    def test_overlay_and_independent_runs(self):
        from utils.config import RunConfig
        from utils.pathproc import GameFiles

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder, names in [('base', ['shared', 'base']), ('mod', ['shared', 'custom'])]:
                path = root / folder / 'common/goods'
                path.mkdir(parents=True)
                for name in names:
                    (path / (name + '.txt')).touch()
            metadata = root / 'mod/.metadata/metadata.json'
            metadata.parent.mkdir()
            config = RunConfig(root / 'base', root / 'mod', root / 'out')
            for name in ['common/goods', r'common\goods']:
                metadata.write_text(json.dumps({'game_custom_data': {'replace_paths': [name]}}))
                paths = GameFiles(config).paths('common/goods')
                self.assertEqual({p.stem for p in paths}, {'shared', 'custom'})
            metadata.write_text('{}')
            paths = GameFiles(config).paths('common/goods')
            self.assertEqual({p.stem for p in paths}, {'base', 'shared', 'custom'})
            self.assertIn(root / 'mod/common/goods/shared.txt', paths)


if __name__ == '__main__':
    unittest.main()
