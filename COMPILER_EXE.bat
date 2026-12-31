@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Compilation autonome — Launcher G.O.T

cd /d "%~dp0"

echo.
echo ============================================================
echo   LAUNCHER G.O.T — COMPILATION DE VOTRE PROPRE EXECUTABLE
echo ============================================================
echo.
echo Ce script crée dist\LauncherGOT.exe directement depuis le
echo code source présent dans ce dossier (aucun téléchargement
echo d'exécutable précompilé, aucun secret caché).
echo.

set "PY_CMD="
where py >nul 2>&1
if %errorlevel%==0 (
    py -3 --version >nul 2>&1
    if %errorlevel%==0 set "PY_CMD=py -3"
)
if not defined PY_CMD (
    where python >nul 2>&1
    if %errorlevel%==0 (
        python --version >nul 2>&1
        if %errorlevel%==0 set "PY_CMD=python"
    )
)

if not defined PY_CMD (
    echo [ERREUR] Python 3 n'est pas installé sur cet ordinateur.
    echo.
    where winget >nul 2>&1
    if %errorlevel%==0 (
        choice /C ON /M "Voulez-vous installer Python 3.12 automatiquement via Windows (winget) ?"
        if errorlevel 2 goto :ouvrir_python
        echo.
        echo Installation de Python 3.12 en cours...
        winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
        if %errorlevel% neq 0 (
            echo [ERREUR] L'installation automatique a échoué.
            goto :ouvrir_python
        )
        echo.
        echo Python 3.12 est installé !
        echo Fermez cette fenêtre et double-cliquez à nouveau sur COMPILER_EXE.bat.
        pause
        exit /b 0
    )
    :ouvrir_python
    echo Téléchargez Python 3 (cochez bien "Add Python to PATH") :
    echo   https://www.python.org/downloads/
    echo Puis relancez COMPILER_EXE.bat.
    pause
    exit /b 1
)

echo [1/4] Python détecté :
%PY_CMD% --version
echo.

if not exist ".venv_build\Scripts\python.exe" (
    echo [2/4] Création d'un environnement isolé (.venv_build)...
    %PY_CMD% -m venv .venv_build
    if %errorlevel% neq 0 (
        echo [ERREUR] Impossible de créer l'environnement virtuel.
        pause
        exit /b 1
    )
) else (
    echo [2/4] Environnement isolé (.venv_build) déjà présent.
)
echo.

set "VENV_PY=.venv_build\Scripts\python.exe"

echo [3/4] Installation des dépendances (pywebview, websockets, pyinstaller)...
"%VENV_PY%" -m pip install --upgrade pip --quiet
"%VENV_PY%" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERREUR] L'installation des dépendances a échoué.
    echo Vérifiez votre connexion Internet puis réessayez.
    pause
    exit /b 1
)
echo.

echo [4/4] Compilation de LauncherGOT.exe...
"%VENV_PY%" build_exe.py
if %errorlevel% neq 0 (
    echo [ERREUR] La compilation a échoué.
    pause
    exit /b 1
)

echo.
echo [Nettoyage] Suppression des fichiers temporaires de compilation (.venv_build, build, caches)...
if exist ".venv_build" rmdir /s /q ".venv_build"
if exist "build" rmdir /s /q "build"
if exist "__pycache__" rmdir /s /q "__pycache__"

echo.
echo ============================================================
echo   SUCCES ! Votre exécutable est prêt :
echo     %~dp0dist\LauncherGOT.exe
echo   Son empreinte SHA-256 est dans :
echo     %~dp0dist\LauncherGOT.exe.sha256
echo ============================================================
echo.
if exist "dist\LauncherGOT.exe" (
    explorer "%~dp0dist"
)
pause
exit /b 0
