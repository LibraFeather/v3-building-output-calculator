param([string]$DistPath = "$PSScriptRoot/dist", [string]$WorkPath = "$PSScriptRoot/build")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    python -c "from PIL import ImageDraw, ImageFont, PngImagePlugin"
    if ($LASTEXITCODE -ne 0) { throw "Install requirements-overview.txt before building." }
    $optional = 'matplotlib', 'scipy', 'IPython', 'pytest', 'sqlalchemy', 'pyarrow', 'PyQt5',
                'PySide6', 'tkinter', 'torch', 'numba', 'jax', 'xarray', 'sympy', 'notebook', 'lxml'
    $excludes = foreach ($module in $optional) { '--exclude-module'; $module }
    python -m PyInstaller --onefile --name main --hidden-import openpyxl --hidden-import PIL.PngImagePlugin @excludes --distpath $DistPath --workpath $WorkPath --specpath $WorkPath "$PSScriptRoot/main.py"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
    foreach ($part in 'config', 'README.md', 'VersionHistory.md', 'LICENSE') {
        Copy-Item -LiteralPath $part -Destination $DistPath -Recurse -Force
    }
    New-Item -ItemType Directory -Force "$DistPath/_input" | Out-Null
}
finally { Pop-Location }
