@echo off
cd /d "%~dp0"
echo A instalar as bibliotecas do Driver DNA...
py -3 -m pip install --upgrade -r requirements.txt
echo.
echo Pronto. Agora usa gravar.bat
pause
