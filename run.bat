@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "PYTHON=python"
set "VENV=%~dp0.venv"
set "VENV_PYTHON=%VENV%\Scripts\python.exe"

where %PYTHON% >nul 2>&1 || (
    echo Не найден python. Установите Python 3 с https://www.python.org/
    exit /b 1
)

"%PYTHON%" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 || (
    echo Нужен Python 3.10 или новее.
    exit /b 1
)

if not exist "%VENV_PYTHON%" (
    echo Создаю виртуальное окружение .venv...
    "%PYTHON%" -m venv "%VENV%" || (
        echo Не удалось создать виртуальное окружение.
        exit /b 1
    )
)

echo Устанавливаю зависимости...
"%VENV_PYTHON%" -m pip install --upgrade pip >nul 2>&1
"%VENV_PYTHON%" -m pip install -r requirements.txt || (
    echo Не удалось установить зависимости.
    exit /b 1
)

if not exist server\data.json (
    echo Первый запуск: задайте пароль администратора kyzka (скрытый ввод).
    "%VENV_PYTHON%" -m server.passwd kyzka
)

echo Панель запускается: http://127.0.0.1:4173
echo Остановка: Ctrl+C.
"%VENV_PYTHON%" -m server
