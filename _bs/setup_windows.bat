@echo off
REM ============================================================
REM Setup Windows — PySpark BigData (учебное задание)
REM ============================================================

setlocal enabledelayedexpansion

set "SCRIPT_DIR=%~dp0"
set "JAVA_HOME=%SCRIPT_DIR%\.jdk"
set "HADOOP_HOME=%SCRIPT_DIR%\.hadoop"

echo [1/4] Установка JDK (Temurin JDK 17) ...
if not exist "%JAVA_HOME%" (
    powershell -Command "
        $url = 'https://github.com/adoptium/temurin17-binaries/releases/download/jdk-17.0.9%2B9/OpenJDK17U-jdk_x64_windows_hotspot_17.0.9_9.zip'
        $out = '%SCRIPT_DIR%.downloads\temurin.zip'
        Invoke-WebRequest -Uri $url -OutFile $out
        Expand-Archive -Path $out -DestinationDir '%SCRIPT_DIR%' -Force
        del $out
    "
    echo    JDK установлен в %JAVA_HOME%
) else (
    echo    JDK уже установлен
)

echo [2/4] Установка winutils/hadoop.dll (hadoop-3.3.5) ...
if not exist "%HADOOP_HOME%\bin\hadoop.dll" (
    for %%f in (winutils.exe hadoop.dll libwinutils.dll) do (
        powershell -Command "
            $url = 'https://raw.githubusercontent.com/cdarlint/winutils/master/hadoop-3.3.5/bin/%%f'
            Invoke-WebRequest -Uri $url -OutFile '%HADOOP_HOME%\bin\%%f'
        " 2>nul || echo    WARNING: %%f не скачан (404)
    )
    echo    winutils установлены в %HADOOP_HOME%\bin
) else (
    echo    winutils уже установлены
)

echo [3/4] Установка Python-зависимостей ...
pip install -r requirements.txt
if errorlevel 1 (
    echo    ERROR: pip install failed
    pause
    exit /b 1
)

echo [4/4] Проверка PySpark ...
set SPARK_HOME=%SCRIPT_DIR%
set PATH=%JAVA_HOME%;%HADOOP_HOME%\bin;%PATH%
python -c "import pyspark; print('  PySpark', pyspark.__version__)"

echo.
echo ============================================================
echo  Setup завершён!
echo  Запуск ETL:  python run_pipeline.py --stages 1,2,3,4
echo  Документация: README.md
echo ============================================================
pause
