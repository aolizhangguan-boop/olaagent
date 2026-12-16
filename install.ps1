# olaagent 一行命令安装入口
# 用法（PowerShell 里粘贴一行）：
#   irm https://raw.githubusercontent.com/aolizhangguan-boop/olaagent/main/install.ps1 | iex
# 它会从 GitHub 下载最新版 olaagent，解压后自动安装并打开配置向导。

$ErrorActionPreference = "Stop"

# 发布时可以把下面改成你的 GitHub 用户名（仓库名默认 olaagent）；
# 没改也没关系，安装时会让你输入一次用户名。
$GitHubUser = "aolizhangguan-boop"
$RepoName   = "olaagent"
$Branch     = "main"

Write-Host ""
Write-Host "  olaagent 安装" -ForegroundColor Cyan
if ($GitHubUser -notmatch '^[A-Za-z0-9-]+$') {
    $GitHubUser = (Read-Host "  请输入你的 GitHub 用户名").Trim()
}
if ($GitHubUser -notmatch '^[A-Za-z0-9-]+$') {
    Write-Host "  用户名不对，安装已停止。" -ForegroundColor Red
    return
}
Write-Host "  正在从 GitHub 下载最新版，请稍等..."
Write-Host ""

$zipUrl  = "https://codeload.github.com/$GitHubUser/$RepoName/zip/refs/heads/$Branch"
$tmpDir  = Join-Path $env:TEMP ("olaagent-download-" + [guid]::NewGuid().ToString("N"))
$zipFile = Join-Path $tmpDir "olaagent.zip"
New-Item -ItemType Directory -Force -Path $tmpDir | Out-Null

try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -Uri $zipUrl -OutFile $zipFile -UseBasicParsing
    Expand-Archive -Force -Path $zipFile -DestinationPath $tmpDir

    $repoDir = Join-Path $tmpDir "$RepoName-$Branch"
    $appDir  = Join-Path $repoDir "olaagent"
    $installer = Join-Path $appDir "install.ps1"
    if (-not (Test-Path $installer)) {
        throw "下载包里没找到安装程序，请确认仓库结构没被改动。"
    }

    Write-Host "  下载完成，开始安装..."
    # 适应所有环境：有 Python 用 Python 版，没有 Python 有 Node 用 Node 版，
    # 都没有安装器会试自动下载免安装 Python，失败再中文引导。
    $hasPython = [bool](Get-Command py -ErrorAction SilentlyContinue) -or [bool](Get-Command python -ErrorAction SilentlyContinue)
    $hasNode = [bool](Get-Command node -ErrorAction SilentlyContinue)
    if ($hasPython) { Write-Host "  检测到 Python，用 Python 版。" }
    elseif ($hasNode) { Write-Host "  没检测到 Python，检测到 Node.js，用 Node 版（功能一样）。" }
    else { Write-Host "  Python 和 Node.js 都没检测到，安装器会试自动下载免安装 Python。" }
    $nodeDir = Join-Path $repoDir "node"
    Write-Host ""
    & powershell -NoProfile -ExecutionPolicy Bypass -File $installer -NodeDir $nodeDir
}
catch {
    Write-Host ""
    Write-Host "  安装没成功，原因：" -ForegroundColor Red
    Write-Host ("  " + $_.Exception.Message)
    Write-Host ""
    Write-Host "  常见原因：网络连不上 GitHub，或者仓库还没发布/用户名没改对。"
    Write-Host "  可以稍后再试一次同一行命令。"
}
finally {
    Remove-Item -Recurse -Force $tmpDir -ErrorAction SilentlyContinue
}
