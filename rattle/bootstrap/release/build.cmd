@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem build.cmd SOURCE.rt OUT.exe [-O3]: compiles one Rattle file for Windows and shows the command that it runs.
rem Without a third argument the build is quick and the program slow (--baseline). With -O3 it is the other way round.
setlocal enabledelayedexpansion
if "%~2"=="" goto usage
set "LEVEL=--baseline"
if not "%~3"=="" (
  if /i "%~3"=="-O3" (set "LEVEL=-O3") else if /i "%~3"=="--baseline" (set "LEVEL=--baseline") else goto usage
)
set "HERE=%~dp0"
if "%LEVEL%"=="-O3" if not exist "%HERE%std\core.rtb" (
  echo build.cmd: this package has no std\*.rtb, which -O3 needs
  exit /b 2
)
set "LIBS=core,os,access,heap,global,alloc,std"
set "BUILT="
for %%n in (core os access heap global alloc std) do set BUILT=!BUILT! "%%n=%HERE%std\%%n.rti"
echo "%HERE%rattle.exe" build --unproved %LEVEL% --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
"%HERE%rattle.exe" build --unproved %LEVEL% --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
exit /b %ERRORLEVEL%
:usage
echo usage: build.cmd SOURCE.rt OUT.exe [-O3]
exit /b 2
