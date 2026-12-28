@echo off
chcp 65001 >nul
title AuthData
rem 桌面窗口模式：不带黑框启动；想看到报错就把 pythonw 换成 python
start "" "F:\deep learning__venv\venv\Scripts\pythonw.exe" "%~dp0app\desktop.py"
