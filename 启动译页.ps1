$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
try {
    $appConfig = Get-Content -LiteralPath (Join-Path $appRoot 'runtime.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $pythonCandidates = @()
    if ($env:PAPERBRIDGE_PYTHON) { $pythonCandidates += $env:PAPERBRIDGE_PYTHON }
    $pythonCandidates += (Join-Path $appRoot '.venv\Scripts\python.exe')
    $pythonCandidates += $appConfig.python_candidates
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand -and $pythonCommand.Source -notlike '*WindowsApps*') { $pythonCandidates += $pythonCommand.Source }
    $appPython = $pythonCandidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    if (-not $appPython) { throw '未找到 Python 运行环境。请查看文件夹内的使用说明.md。' }
    $runFile = Join-Path $appRoot 'data\running.json'
    if (Test-Path -LiteralPath $runFile) {
        try {
            $existingApp = Get-Content -LiteralPath $runFile -Raw -Encoding UTF8 | ConvertFrom-Json
            $appUri = [Uri]$existingApp.url
            if ($appUri.Host -eq '127.0.0.1' -and $appUri.Scheme -eq 'http') {
                $alive = Invoke-RestMethod -Uri ($existingApp.url + '/api/state') -TimeoutSec 2
                if ($alive.engine) {
                    & $appPython (Join-Path $appRoot 'open_window.py') $existingApp.url
                    exit
                }
            }
        } catch { }
    }
    & $appPython (Join-Path $appRoot 'app.py')
    if ($LASTEXITCODE -ne 0) { throw '程序启动失败，请使用“调试启动.cmd”查看错误信息。' }
} catch {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($_.Exception.Message, '译页', 'OK', 'Error') | Out-Null
    exit 1
}
