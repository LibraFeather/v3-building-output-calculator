import sys

from models.result_cache import export_results
from models.excel_output import ExcelOutput
from overview import generate
from utils.config import RunConfig


VERSION = "0.9.1"


def main():
    if sys.argv[1:] == ['--version']:
        print(VERSION)
        return 0
    try:
        config = RunConfig.load()
    except ValueError as exc:
        print(f"配置错误：{exc}")
        return 1

    success = True
    if config.output_mode in ('tables', 'both'):
        try:
            with export_results(config) as results:
                export = ExcelOutput(results.iter_building_rows(), results.goods_info, config.output)
                success = export.write()
        except (OSError, ValueError) as exc:
            print(f"表格生成失败：{exc}")
            success = False
        if success:
            print(f"表格已生成：{config.output}")

    if config.output_mode in ('overview', 'both'):
        target = config.output.parent / 'building-overview.png'
        try:
            generate(config.vanilla, target, limit=config.max_combinations_per_building, warnings=config.warnings)
            print(f"总图已生成：{target}")
        except (OSError, ValueError) as exc:
            print(f"总图生成失败：{exc}")
            success = False
    return 0 if success else 1


if __name__ == '__main__':
    status = main()
    if getattr(sys, 'frozen', False) and not sys.argv[1:] and sys.stdin and sys.stdout:
        if sys.stdin.isatty() and sys.stdout.isatty():
            try:
                input("按回车键退出")
            except EOFError:
                pass  # Some Windows console hosts report a TTY with closed input.
    sys.exit(status)
