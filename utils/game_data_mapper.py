"""
游戏对象转字典函数
"""
import os

import utils.textproc as tp

# 文件路径

OBJ_TYPE_PATH_DICT = {
    'buildings': 'buildings',
    'building_groups': 'building_groups',
    'goods': 'goods',
    'laws': 'laws',
    'pop_types': 'pop_types',
    'power_bloc_identities': 'power_bloc_identities',
    'power_bloc_principles': 'power_bloc_principles',
    'production_method_groups': 'production_method_groups',
    'production_methods': 'production_methods',
    'script_values': 'script_values',
    'technologies': 'technology\\technologies'
}


def get_obj_types_dict(files) -> dict:
    return {
        kind: tp.convert_path_to_game_objects_dict(files.paths(os.path.join('common', folder)))
        for kind, folder in OBJ_TYPE_PATH_DICT.items()
    }
