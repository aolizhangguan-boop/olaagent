# olaagent 卸载脚本
# 删除程序、桌面快捷方式和 PATH 项；会先问要不要保留数据和记忆。
param([switch]$KeepData, [switch]$RemoveAll)

$ErrorActionPreference = "Continue"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$DestDir = Join-Path $env:LOCALAPPDATA "olaagent"

Write-Host "========================================"
Write-Host "  olaagent 卸载"
Write-Host "  位置：$DestDir"
Write-Host "========================================"

if (-not (Test-Path $DestDir)) {
    Write-Host "没找到已安装的 olaagent，可能已经卸载过了。"
    Read-Host "按回车关闭"
    exit 0
}

# 决定是否保留数据
$Keep = $false
if ($KeepData) {
    $Keep = $true
} elseif ($RemoveAll) {
    $Keep = $false
} else {
    Write-Host ""
    Write-Host "要保留 ola 的记忆和配置吗？保留的话以后重装还能接着用。"
    $answer = Read-Host "输入 y 保留，直接回车全部删除"
    $Keep = ($answer -eq "y" -or $answer -eq "Y")
}

# 1. 从用户 PATH 移除
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($UserPath) {
    $Parts = $UserPath -split ";" | Where-Object { $_ -ne "" -and $_ -ne $DestDir }
    [Environment]::SetEnvironmentVariable("Path", ($Parts -join ";"), "User")
    Write-Host "已从 PATH 移除 olaagent。"
}

# 2. 删桌面快捷方式
$ShortcutPath = Join-Path ([Environment]::GetFolderPath("Desktop")) "olaagent.lnk"
if (Test-Path $ShortcutPath) {
    Remove-Item $ShortcutPath -Force
    Write-Host "已删除桌面快捷方式。"
}

# 3. 删程序（或全部）
if ($Keep) {
    $ProgramFiles = @("agent.py", "olaagent.cmd", "README.txt", "install.ps1", "uninstall.ps1",
                      ("$([char]0x542F)$([char]0x52A8).bat"),
                      ("$([char]0x5B89)$([char]0x88C5).bat"),
                      ("$([char]0x5378)$([char]0x8F7D).bat"))
    foreach ($name in $ProgramFiles) {
        $target = Join-Path $DestDir $name
        if (Test-Path $target) { Remove-Item $target -Force }
    }
    Write-Host "程序已删除。记忆、配置和对话还留在这里：$DestDir"
    Write-Host "以后重新安装 olaagent，会自动接着用这些记忆。"
} else {
    try {
        Remove-Item $DestDir -Recurse -Force
        Write-Host "olaagent 已全部删除，包括记忆和配置。"
    } catch {
        Write-Host "有些文件没删掉（可能 ola 还在运行）。先关掉 ola 的窗口，"
        Write-Host "再手动删除这个文件夹：$DestDir"
    }
}

Write-Host ""
Write-Host "卸载完成。新开的终端里 olaagent 命令就不存在了。"
Read-Host "按回车关闭"
