import sys

from models.result_cache import export_results
from models.excel_output import ExcelOutput
from utils.config import RunConfig


VERSION = "0.9.0"


def main():
    if sys.argv[1:] == ['--version']:
        print(VERSION)
        return 0
    config = RunConfig.load()
    if config.vanilla is None and config.mod is None:
        print("错误：找不到原版或 Mod 输入。请检查 config/config.json。")
        return 1
    with export_results(config) as results:
        export = ExcelOutput(results.iter_building_rows(), results.goods_info, config.output)
        return 0 if export.write() else 1


if __name__ == '__main__':
    status = main()
    if getattr(sys, 'frozen', False) and not sys.argv[1:] and sys.stdin and sys.stdout:
        if sys.stdin.isatty() and sys.stdout.isatty():
            try:
                input("按回车键退出")
            except EOFError:
                pass  # Some Windows console hosts report a TTY with closed input.
    sys.exit(status)
