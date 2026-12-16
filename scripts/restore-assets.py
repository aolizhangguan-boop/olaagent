# -*- coding: utf-8 -*-
"""还原二进制资源（图标）与 GBK 编码的 .bat 启动文件。

仓库里图标以 .b64 文本保存、.bat 以本脚本内嵌文本保存，
这样任何同步方式都不会损坏它们。克隆后运行一次即可：
    python scripts/restore-assets.py
"""
import base64
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ICONS = [
    "desktop/assets/icon.png",
    "desktop/assets/icon.ico",
    "olaagent/logo.ico",
    "olaagent/olaagent/ui/logo.png",
    "olaagent/olaagent/ui/logo-256.png",
]

BATS = {
    "olaagent/安装.bat": '@echo off\r\nchcp 936 >nul\r\ntitle olaagent 安装\r\ncd /d %~dp0\r\npowershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*\r\necho.\r\npause\r\n',
    "olaagent/卸载.bat": '@echo off\r\nchcp 936 >nul\r\ntitle olaagent 卸载\r\ncd /d %~dp0\r\npowershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1" %*\r\necho.\r\npause\r\n',
    "olaagent/启动.bat": None,  # 见下方长文本
}

START_BAT = """@echo off
chcp 936 >nul
title olaagent
cd /d %~dp0

where py >nul 2>nul
if %errorlevel%==0 (
  py -3 agent.py start
  goto :end
)
where python >nul 2>nul
if %errorlevel%==0 (
  python agent.py start
  goto :end
)
where node >nul 2>nul
if %errorlevel%==0 (
  node ..\\node\\agent.js start
  goto :end
)

echo ==================================================
echo   你的电脑还没装 Python，ola 需要它才能醒来。
echo   别急，一步步来：
echo.
echo   第 1 步：马上会自动打开 Python 下载页面
echo   第 2 步：点页面上大大的黄色 Download 按钮下载
echo   第 3 步：双击下载好的安装包
echo   第 4 步：安装窗口最下面有个勾选框
echo           "Add python.exe to PATH"，一定要勾上！
echo   第 5 步：点 Install Now，等它装完
echo   第 6 步：回来再双击这个「启动.bat」就可以了
echo ==================================================
start https://www.python.org/downloads/
pause
exit /b 1

:end
echo.
echo ola 已经休息了。想再叫醒它，双击「启动.bat」就行。
pause
"""


def main():
    for rel in ICONS:
        src = os.path.join(ROOT, rel + ".b64")
        dst = os.path.join(ROOT, rel)
        if os.path.exists(src):
            with open(src, "rb") as f:
                data = base64.b64decode(f.read())
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as f:
                f.write(data)
            print("还原", rel)
    BATS["olaagent/启动.bat"] = START_BAT.replace("\n", "\r\n")
    for rel, text in BATS.items():
        dst = os.path.join(ROOT, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(text.encode("gbk"))
        print("还原", rel)
    print("完成。")


if __name__ == "__main__":
    main()
