"""
数据计算类
"""
import itertools
from collections import Counter
from functools import cached_property

from models.method_details import combination_details
from models.metrics import MissingReason, table_metrics
from models.tree import BuildingInfoTree
from models.excel_output import ExcelOutput
from utils.config import RunConfig
import utils.error as error


class Calculator:
    def __init__(self, config=None):
        self.config = config or RunConfig.load()
        with error.diagnostic_settings(self.config):
            info_tree = BuildingInfoTree(self.config)
        self.goods_info = info_tree.goods_info
        self.pop_type_info = info_tree.obj.pop_types

        self.building_info_tree = info_tree.buildings_info

    # ------------------------------------------------------------------------------------------
    def __iter_rows(self, building):
        combinations = itertools.product(*(pmg.pms for pmg in building.pmgs))

        group_keys = [group.loc_key for group in building.pmgs]
        for combination in combinations:
            pms_set = {pm.loc_key for pm in combination}
            # 检查每个 pm 的 unlocking_production_methods 是否与 pms_set 有交集，除非它是空集
            can_generate_data = all(
                pm.unlocking_production_methods is None or not pm.unlocking_production_methods.isdisjoint(pms_set)
                for pm in combination
            )

            if not can_generate_data:
                continue
            banned = set().union(*(pm.details.banned_laws for pm in combination))
            if any(pm.details.required_laws and pm.details.required_laws <= banned for pm in combination):
                continue

            one_line_data = self.__generate_one_line_data(dict(zip(group_keys, combination)), building)
            one_line_data = self.__calculate_data(one_line_data, building)
            yield one_line_data

    def __generate_one_line_data(self, pmg_to_combination_map: dict, building) -> dict:
        def check_workforce_positive(workforce_dict: dict) -> dict:
            for k, v in workforce_dict.items():
                if v < 0:
                    workforce_dict[k] = 0
            return workforce_dict

        def calculate_good(goods_add, goods_mult):
            for good in goods_add:
                if good in goods_mult:
                    mult = 1 + goods_mult[good]
                    goods_add[good] = goods_add[good] * mult if mult > 0 else 0
            return goods_add

        def add_object_to_list(objects_list: list, new_list: list) -> None:
            for _object in objects_list:
                if _object not in new_list:
                    new_list.append(_object)

        goods_input_add = Counter()  # pycharm会记住嵌套字典的变量类型，所以这里把Counter单独拿出来处理
        goods_output_add = Counter()
        goods_input_mult = Counter()
        goods_output_mult = Counter()
        workforce = Counter()
        one_line_data = {'raw_data': {}, 'pm_data': {}, 'processed_data': {}, 'other_data': {}, 'goods_data': {}}

        # 处理建筑本身的科技需求
        if building.unlocking_techs:
            era = max(building.unlocking_techs, key=lambda _tech: _tech.era).era
            highest_tech = []
            for tech in building.unlocking_techs:
                if tech.era == era and tech not in highest_tech:
                    highest_tech.append(tech)
        else:
            era = 0
            highest_tech = []

        subsistence_output = 0

        techs_all = building.unlocking_techs.copy()
        unlocking_principles = []
        unlocking_identity = []

        for pmg, pm in pmg_to_combination_map.items():
            goods_input_add.update(pm.goods_add['input'])
            goods_output_add.update(pm.goods_add['output'])
            goods_input_mult.update(pm.goods_mult['input'])
            goods_output_mult.update(pm.goods_mult['output'])
            workforce.update(pm.workforce)
            subsistence_output += pm.subsistence_output

            one_line_data['pm_data'][pmg] = pm
            for tech in pm.unlocking_technologies:
                if tech.era > era:
                    era = tech.era
                    highest_tech = [tech]
                elif tech.era == era and tech not in highest_tech:
                    highest_tech.append(tech)
                if tech not in techs_all:
                    techs_all.append(tech)
            add_object_to_list(pm.unlocking_principles, unlocking_principles)
            if pm.unlocking_identity:
                unlocking_identity.append(pm.unlocking_identity)

        one_line_data['raw_data'] = {
            'goods_input': calculate_good(dict(goods_input_add), dict(goods_input_mult)),
            'goods_output': calculate_good(dict(goods_output_add), dict(goods_output_mult)),
            'workforce': check_workforce_positive(dict(workforce)),  # 将负值变为0
            'subsistence_output': subsistence_output
        }

        one_line_data['other_data'] = {
            'era': era,
            'highest_tech': ' '.join([tech.loc_value for tech in highest_tech]),
            'techs_all': ' '.join([tech.loc_value for tech in techs_all]),
            'unlocking_principles': ' '.join([principle.loc_value for principle in unlocking_principles]),
            'unlocking_identity': ' '.join([identity.loc_value for identity in unlocking_identity]),
            **combination_details(pmg_to_combination_map.values())
        }

        one_line_data['goods_data'] = {
            good_info.loc_key:
                one_line_data['raw_data']['goods_output'].get(good, 0)
                - one_line_data['raw_data']['goods_input'].get(good, 0)
            for good, good_info in self.goods_info.items()
        }
        return one_line_data

    def __calculate_data(self, one_line_data: dict, building) -> dict:
        goods_input = one_line_data['raw_data']['goods_input']
        goods_output = one_line_data['raw_data']['goods_output']
        workforce = one_line_data['raw_data']['workforce']
        subsistence_output = one_line_data['raw_data']['subsistence_output']

        # Net quantities cannot recover input costs when the same good is also produced.
        input_costs = {good: amount * self.goods_info[good].cost for good, amount in goods_input.items()}
        one_line_data['input_costs'] = input_costs
        input_cost = sum(input_costs.values())
        output_cost = sum(goods_output[good] * self.goods_info[good].cost for good in goods_output)
        workforce_population = sum(workforce.values())
        profit = (output_cost - input_cost
                  + sum(subsistence_output * workforce[pop_type] * self.pop_type_info[pop_type].subsistence_income
                        for pop_type in workforce) / 52)
        issues = {}
        if workforce_population:
            per_capita_profit = profit / workforce_population * 52
            wage_weight = sum(workforce[pop] * self.pop_type_info[pop].wage_weight for pop in workforce) / workforce_population
        else:
            per_capita_profit = wage_weight = None
            issues['per_capita_profit'] = issues['wage_weight'] = MissingReason.NO_WORKFORCE
        if building.required_construction:
            per_cc_profit = profit / building.required_construction
        else:
            per_cc_profit = None
            issues['per_cc_profit'] = MissingReason.ZERO_CONSTRUCTION
        if input_cost > 0:
            rate_of_return = output_cost / input_cost
        else:
            rate_of_return = None
            issues['rate_of_return'] = MissingReason.NONPOSITIVE_INPUT

        if building.recruits_units or any('profession_ratio' in pm.details.labels for pm in one_line_data['pm_data'].values()):
            workforce_population = wage_weight = per_capita_profit = None
            for key in ('workforce_population', 'wage_weight', 'per_capita_profit'):
                issues[key] = MissingReason.UNKNOWN_UNIT_SIZE
            if subsistence_output:
                profit = per_cc_profit = None
                issues['profit'] = issues['per_cc_profit'] = MissingReason.UNKNOWN_UNIT_SIZE

        one_line_data['metric_issues'] = issues
        one_line_data['processed_data'] = {
            'input_cost': input_cost,
            'output_cost': output_cost,
            'workforce_population': workforce_population,
            'profit': profit,
            'per_capita_profit': per_capita_profit,
            'per_cc_profit': per_cc_profit,
            'rate_of_return': rate_of_return,
            'wage_weight': wage_weight
        }
        del one_line_data['raw_data']
        return one_line_data

    # ------------------------------------------------------------------------------------------
    def iter_building_rows(self):
        """Yield each eligible building and a single-pass iterator of calculated rows."""
        limit = self.config.max_combinations_per_building
        for building in self.building_info_tree.values():
            # A later empty group makes the whole product empty, even after a large prefix.
            sizes = [len(group.pms) for group in building.pmgs]
            count = 0 if 0 in sizes else 1
            for size in sizes:
                count *= size
                if count > limit:
                    break
            if count > limit:
                print(f"提醒：{building.loc_value}（{building.loc_key}）至少有 {count} 个候选组合，"
                      f"超过上限 {limit}，已跳过该建筑。可修改 MAX_COMBINATIONS_PER_BUILDING。")
                continue
            yield building, self.__iter_rows(building)

    @cached_property
    def building_output_info_list(self) -> list:
        """Materialize only for callers that explicitly request the editable row list."""
        buildings = []
        for building, rows in self.iter_building_rows():
            legacy_rows = []
            for row in rows:
                row['processed_data'] = table_metrics(row)
                del row['metric_issues']
                legacy_rows.append(row)
            buildings.append((building, legacy_rows))
        return buildings

    def output(self):
        batches = self.__dict__.get('building_output_info_list')
        if batches is None:
            batches = self.iter_building_rows()
        return ExcelOutput(batches, self.goods_info, self.config.output).write()
