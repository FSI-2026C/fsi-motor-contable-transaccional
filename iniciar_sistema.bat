@echo off
title Motor Contable Transaccional - COMERCIAL ANDINA S.A.C.
cd /d "%~dp0"
echo Iniciando Motor Contable Transaccional - COMERCIAL ANDINA S.A.C....
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe backend\app.py
) else (
  python backend\app.py
)
pause
