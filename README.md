# 建筑产值简易计算工具 v0.9.0

Calista C.Manstainne，Recognized User L，02/12/2024

本工具可实现如下功能：

- 通过读取游戏文件，自动计算建筑的产出信息，结果以excel文件形式输出，以方便使用者在excel中处理数据。

v0.9.0 已用 Victoria 3 1.15.2 的原版数据和小型 Mod 样例验证。计算口径见下文。

## 版本说明

此工具分为py版和exe版，后者通过pyinstaller生成，以在无Python的环境下使用。

## 使用前操作(仅限py版)

### 安装Python

本工具基于[Python 3.12](https://www.python.org/)开发，因此需要安装Python解释器来运作。

### 安装Pandas库和openpyxl库

1. 安装好Python后，按`win+r`键打开运行后，输入`cmd`，回车，打开命令提示符窗口。
2. 在命令提示符窗口输入如下代码后回车，以安装pandas库：
    ```cmd
    pip install pandas
    ```
3. 在命令提示符窗口输入如下代码后回车，以安装openpyxl库：
    ```cmd
    pip install openpyxl
    ```
也可以在源码目录运行 `python -m pip install -r requirements.txt` 一次安装两项依赖。

## 使用方法

1. **配置游戏文件路径**：打开`config\config.json`文件，将`VANILLA_PATH`修改为`Victoria 3\game`的路径。  
   示例：
   ```json
   {
      "VANILLA_PATH": "C:\\Program Files (x86)\\Steam\\steamapps\\common\\Victoria 3\\game"
   }
   ```
2. **运行程序**：运行`main.py`(py版)或`main.exe`(exe版)。
3. **查看结果**：结果会被输出至`_output\buildings`文件夹。

## 配置文件说明

### `config.json`
`MOD_PATH`：模组文件夹路径，默认为`_input`。  
`VANILLA_PATH`：原版游戏路径，路径结尾应为`game`。  
`LOCALIZATION`：输出excel的语言。（为了防止相同本地化值造成的报错，位于excel文件首行的本地化值都会加上本地化键作为区分）  
`GOODS_COST_OFFSET`：商品价格相对于基础价格的偏离倍数，原版为0.25~1.75。

`MAX_COMBINATIONS_PER_BUILDING` 设置每个建筑可枚举的候选组合上限，默认 10000。取各生产方式组选项数的乘积，在检查前置条件之前判定。恰好达到上限时正常计算，超过时跳过整个建筑，在控制台提示，并继续处理其他建筑。例如，将此项改为 20000 即可提高上限。请填写 JSON 正整数。旧配置缺少此项或值无效时使用默认值。


### `warning_settings.json`
`SHOW_DUPLICATE_KEY_WARNING`：是否显示重复游戏对象错误，默认为`True`，比如原版的`building_vineyard_plantation`被定义了两次，此时就会提示错误。（mod和原版出现重复时不会报错）  
`SHOW_LOCALIZATION_WARNING`：是否显示本地化文件格式错误，仅检测引号是否封闭，默认为`True`。  
`SHOW_LACK_LOCALIZATION_WARNING`：是否显示本地化值缺失错误，默认为`False`。

## 注意事项

本程序计算的利润基于建筑生产/消耗的商品和自给产出，默认基于基础价格，如果建筑存在其他效果，或者建筑受到其他修正影响，本工具不会考虑，因此计算结果和真实值可能存在偏差。

### mod相关

1. 本工具可以计算mod建筑的产值，但是可能因为代码格式导致程序出错。
2. 在运行过程中，如果遇到异常，本工具会尝试显示异常原因。
3. 计算mod建筑时，可以选择：
   1. 在`config\config.json`文件里将`MOD_PATH`修改为mod的路径，程序会自动读取`metadata.json`，以确定哪些文件夹需要覆盖原版文件。
      示例：
      ```json
      {
         "MOD_PATH": "C:\\Program Files (x86)\\Steam\\steamapps\\workshop\\content\\529340\\2935989855"
      }
      ```
   2. 将mod文件复制进`_input`文件夹（不是整个mod文件夹，而是mod文件夹内的文件）。
4. 长建筑名在总表中完整显示；文件名中超过 50 字符的显示名使用 dummy，保留建筑键。同名建筑和同一组中同译名的生产方式在表内附上内部键。
5. 在显示建筑组时，如果建筑组的根建筑组是`bg_manufacturing`，那么显示的建筑组将会是`bg_manufacturing`的下一级子建筑组（如果存在）。
其他建筑组均只会显示根建筑组。
6. 总表对最多四个生产方式组使用常用列。按组键中的独立 automation 字段或组译名“自动化”识别，将首个匹配组放入自动化列，其他组保留相对顺序。四个组均无法识别时，第 4 个放入“其他2”。有建筑超过四组时，总表沿用按原顺序编号的列。
7. 商品与固定岗位的计算读取`<pm>.building_modifiers`中的一部分`modifier`：
   1. `workforce_scaled`和`level_scaled`中的
      1. `goods_input/output_<good>_add`
      2. `building_employment_<pop_type>_add`
   2. `unscaled`中的
      1. `goods_input/output_<good>_add/mult`
8. 程序会将`technology`的`era`转化为`int`变量，解析方式是通过正则表达式捕获`era`变量中的第一段连续数字，这可能无法处理某些命名。
9. 原则名优先使用直接译文，其次按常规命名规则寻找原则组翻译，自定义名称缺少译文时显示内部键。
10. 本程序可能无法正确处理本地化中的`replace`文件夹。

### 如何阅读生产方式组合

- 同一生产方式的可选法律以“或”连接，不同方式的要求以“且”连接。只有某个方式的全部可选法律都被本组合明令禁止时，计算器才据此删行。Mod 缺失法律定义或含无法解析的备选项时，表内标注原因并保留可能成立的组合。
- 所需可用商品、地理区域、公司类别等条件列标出来源方式。普通配方与条件替代配方各占一行，“有效时替换为”和“可替代的方式”可双向查找。两行代表两种选择，具体存档中能启用哪种，取决于当时的条件。
- 舰船建造力、建造力、行政力和铸币收入分别按一级建筑、满员计算，保留各自单位。商品价值与利润按原公式计算。分表只显示该建筑涉及的额外指标，显式数值 0 会保留。
- 兵营、征兵中心以及 Mod 中声明职业配比的方式按脚本显示各职业权重。训练率分别列出固定、每级及随就业变化的加成。缺少单位规模时，总人数、工资倍率、人均利润显示“需单位规模数据”。若同一组合还有依赖人数的自给产出，其利润与每建造力利润也使用这一标记。
- 新增数值列读取脚本中的数值常量。遇到无法求值的 Mod 表达式会给出带文件和方式键的提示，同一组合仍可导出其余已识别的数值。

### 程序逻辑简述
1. 读取`config`文件内的配置文件。
2. 处理特定文件夹下的文件，将代码转化为嵌套字典，用`RawGameObject`类储存这些信息。这一步会粗略检测格式问题，比如括号相关的错误。
3. 处理本地化内容，这里会读取所有的本地化文件，以字典形式储存。这一步会检测所有本地化值的引号是否闭合，默认所有本地化值只有一行。
4. 处理嵌套字典，将`RawGameObject`类变为有各自独特属性的`GameObject`类。这一步会检测游戏对象是否有特定的属性，和属性的类型是否正确，
比如检测某个商品的基础价格是否存在，以及是否是整数或浮点数。
5. 将`GameObject`类转变为`Info`类，使其能够被`Calculator`类处理。这一步会检测游戏对象的某些属性是否有定义，比如建筑的建筑组是否存在。
6. 由计算器生成生产方式组合和收支，Excel 导出模块生成总表与分表。

## 启动与开发

从程序所在目录启动可直接使用包内的配置和输入目录。配置文件相对于源码入口或 EXE 定位，相对游戏路径、Mod 路径和输出目录按启动时的工作目录解析。输出目录会自动创建。已有工作簿可能来自之前的版本或 Mod，比较两次结果时请分别使用空目录。

每张工作簿单独保存。若 Excel 占用了文件或磁盘写入失败，程序会报告失败路径并返回非零退出码。已成功导出的表格可查看，写入失败的目标保留上一次的文件内容。

源码可运行 `python main.py --version` 查看版本，运行 `python -m unittest discover -s tests -v` 执行回归测试。Windows 打包使用 PyInstaller 6.14.2，安装后在 PowerShell 运行 `.\build.ps1`。打包后的 `dist` 包含 EXE 和配套配置。

## 许可证
本项目采用 [GNU General Public License v3.0](https://www.gnu.org/licenses/gpl-3.0.en.html#license-text) 许可证。