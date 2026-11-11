@echo off
rem 在本项目目录下执行命令，避免 "can't open file ... tools\xxx.py" 这种错。
rem
rem 用法：
rem   双击                          跑自检
rem   run.cmd tools\check_env.py    跑指定脚本
rem   run.cmd server\app.py         起服务
chcp 65001 >nul
cd /d "%~dp0"
if "%~1"=="" (
    py -3.13 tools\verify_all.py
) else (
    py -3.13 %*
)
if "%~1"=="" pause
