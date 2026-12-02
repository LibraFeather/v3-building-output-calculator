param([string]$DistPath = "$PSScriptRoot/dist", [string]$WorkPath = "$PSScriptRoot/build")
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    # Optional packages found on a developer machine are unnecessary for .xlsx export.
    $optional = 'matplotlib', 'scipy', 'IPython', 'pytest', 'sqlalchemy', 'pyarrow', 'PyQt5',
                'PySide6', 'tkinter', 'torch', 'numba', 'jax', 'xarray', 'sympy', 'notebook', 'lxml'
    $excludes = foreach ($module in $optional) { '--exclude-module'; $module }
    python -m PyInstaller --onefile --name main --hidden-import openpyxl @excludes --distpath $DistPath --workpath $WorkPath --specpath $WorkPath "$PSScriptRoot/main.py"
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed ($LASTEXITCODE)" }
    foreach ($part in 'config', 'README.md', 'VersionHistory.md', 'LICENSE') {
        Copy-Item -LiteralPath $part -Destination $DistPath -Recurse -Force
    }
    New-Item -ItemType Directory -Force "$DistPath/_input" | Out-Null
}
finally { Pop-Location }
