$ErrorActionPreference = 'Stop'
$appRoot = $PSScriptRoot
$appTarget = Join-Path $appRoot '译页.exe'
if (-not (Test-Path -LiteralPath $appTarget -PathType Leaf)) { throw '请先保留完整的译页程序文件夹。' }
$appShell = New-Object -ComObject WScript.Shell
$desktopRoot = $appShell.SpecialFolders.Item('Desktop')
$shortcutPath = Join-Path $desktopRoot '译页.lnk'
if (Test-Path -LiteralPath $shortcutPath) {
    $existingShortcut = $appShell.CreateShortcut($shortcutPath)
    if ($existingShortcut.TargetPath -ne $appTarget) { $shortcutPath = Join-Path $desktopRoot '译页论文翻译.lnk' }
}
if (Test-Path -LiteralPath $shortcutPath) {
    $existingShortcut = $appShell.CreateShortcut($shortcutPath)
    if ($existingShortcut.TargetPath -ne $appTarget) { throw '桌面已有同名快捷方式，未覆盖。' }
}
$desiredHotkey = 'CTRL+ALT+Y'
Get-ChildItem -LiteralPath $desktopRoot -Filter '*.lnk' -File | ForEach-Object {
    if ($_.FullName -ne $shortcutPath) {
        $otherShortcut = $appShell.CreateShortcut($_.FullName)
        if ($otherShortcut.Hotkey -eq $desiredHotkey -or $otherShortcut.Hotkey -eq 'ALT+CTRL+Y') {
            throw 'Ctrl+Alt+Y 已被其他桌面快捷方式使用，请先更改原快捷键。'
        }
    }
}
$shortcut = $appShell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $appTarget
$shortcut.WorkingDirectory = $appRoot
$shortcut.IconLocation = (Join-Path $appRoot 'public\app.ico') + ',0'
$shortcut.Description = '启动译页论文翻译；Ctrl+Alt+Y'
$shortcut.Hotkey = $desiredHotkey
$shortcut.WindowStyle = 1
$shortcut.Save()
$verifiedShortcut = $appShell.CreateShortcut($shortcutPath)
if ($verifiedShortcut.TargetPath -ne $appTarget -or -not $verifiedShortcut.Hotkey) { throw '快捷方式写入验证未通过。' }
[PSCustomObject]@{Shortcut=$shortcutPath;Hotkey=$verifiedShortcut.Hotkey;Target=$verifiedShortcut.TargetPath} | ConvertTo-Json
