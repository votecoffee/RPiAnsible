@echo off
setlocal
set "RPI_PYTHON=%USERPROFILE%\AppData\Local\Programs\Python\Python313\pythonw.exe"
if not exist "%RPI_PYTHON%" (
    py -3 "%~dp0windows_gui.py" --host 192.168.1.19 --user walden --key "%USERPROFILE%\Documents\Codex\RPiAnsible-SSH\walden-192.168.1.19" --source "%~dp0..\RpiSensorHat"
    exit /b
)
start "" "%RPI_PYTHON%" "%~dp0windows_gui.py" --host 192.168.1.19 --user walden --key "%USERPROFILE%\Documents\Codex\RPiAnsible-SSH\walden-192.168.1.19" --source "%~dp0..\RpiSensorHat"
