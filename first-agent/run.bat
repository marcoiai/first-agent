@echo off
setlocal

set "ROOT_DIR=%~dp0"
set "PYTHON_EXE=%ROOT_DIR%.venv\Scripts\python.exe"

if not exist "%PYTHON_EXE%" (
  echo Virtualenv not found at %ROOT_DIR%.venv
  echo Create it first with:
  echo   cd %ROOT_DIR%
  echo   python -m venv .venv
  echo   .venv\Scripts\activate
  echo   pip install -r requirements.txt
  exit /b 1
)

pushd "%ROOT_DIR%"
"%PYTHON_EXE%" -m market_agent.main %*
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
