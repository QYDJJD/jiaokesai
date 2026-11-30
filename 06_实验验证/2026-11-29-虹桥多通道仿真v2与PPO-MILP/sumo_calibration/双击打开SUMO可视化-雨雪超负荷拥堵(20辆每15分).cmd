@echo off
chcp 65001 >nul
set "SUMO_HOME=E:\sumo_pkg\sumo"
set "PATH=E:\sumo_pkg\sumo\bin;%PATH%"
start "" "E:\sumo_pkg\sumo\bin\sumo-gui.exe" -c "%~dp0net_files\demo_rain_snow_20.sumocfg"
