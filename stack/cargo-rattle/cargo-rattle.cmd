@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem cargo-rattle.cmd: runs the Python program beside it from a Command Prompt, as `cargo-rattle new hello`.
rem (`cargo rattle ...` needs cargo-rattle.exe instead: see windows\launcher.rs.)
rem
rem Python is looked for in `python\` beside this file, then py.exe, then python.exe, in the folders of PATH
rem only. `where` and a bare name also look in the current folder first, which would let a project that
rem you have cloned supply the program: a program under the current folder is not taken. For the same
rem reason this file calls no program by a bare name (not `where`, `find` or `ping`): it uses only commands of
rem cmd itself and the `for` form that looks in PATH alone.
rem The Microsoft Store puts a stand-in python.exe in \WindowsApps\ that only opens the Store, and a Python
rem that was installed from the Store lives there too: a program in that folder is taken if it runs code.
setlocal
set "HERE=%~dp0"
if exist "%HERE%python\python.exe" (
  "%HERE%python\python.exe" "%HERE%cargo-rattle" %*
  exit /b %ERRORLEVEL%
)
set "PATH0=%PATH%"
set "WANT=py.exe"
set "ARG=-3"
:search
set "N=0"
:again
set "PY="
for %%P in (%WANT%) do set "PY=%%~$PATH:P"
if not defined PY goto missing
set /a N+=1
if %N% gtr 32 goto missing
call :usable "%PY%" %ARG%
if not errorlevel 1 goto run
rem Not this one: leave its folder out of the search, and look again.
for %%F in ("%PY%") do set "DIR=%%~dpF"
set "DIR=%DIR:~0,-1%"
call set "PATH=%%PATH:%DIR%;=%%"
call set "PATH=%%PATH:;%DIR%=%%"
goto again
:missing
set "PATH=%PATH0%"
if "%WANT%"=="py.exe" (
  set "WANT=python.exe"
  set "ARG="
  goto search
)
echo cargo-rattle: this needs Python 3.11 or later: install it from https://www.python.org/downloads/ 1>&2
exit /b 1
:run
set "PATH=%PATH0%"
if "%WANT%"=="py.exe" "%PY%" -3 "%HERE%cargo-rattle" %*
if not "%WANT%"=="py.exe" "%PY%" "%HERE%cargo-rattle" %*
exit /b %ERRORLEVEL%
:usable
rem :usable PROGRAM [ARGUMENT]: exit code 0 if PROGRAM is not under the current folder, and, when it is in a folder
rem WindowsApps, runs Python 3.11 or later. The folder is tested by a substitution, not by a program.
set "CAND=%~1"
call set "UNDER=%%CAND:%CD%\=%%"
if /i not "%UNDER%"=="%CAND%" exit /b 1
if /i "%CAND:\WindowsApps\=%"=="%CAND%" exit /b 0
"%CAND%" %~2 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
exit /b
