@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动上海虹桥枢纽真模型实时推理演示服务 (PPO + HiGHS MILP + BGE)...
".venv\Scripts\python.exe" "live_demo_server.py"
pause
