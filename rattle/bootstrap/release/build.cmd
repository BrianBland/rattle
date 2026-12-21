@echo off
rem Copyright 2026 Open Rattle contributors
rem SPDX-License-Identifier: Apache-2.0
rem build.cmd SOURCE.rt OUT.exe: compiles one Rattle file for Windows and shows the command that it runs.
setlocal enabledelayedexpansion
if "%~2"=="" (
  echo usage: build.cmd SOURCE.rt OUT.exe
  exit /b 2
)
set "HERE=%~dp0"
set "LIBS=core,os,access,heap,global,alloc,std"
set "BUILT="
for %%n in (core os access heap global alloc std) do set BUILT=!BUILT! "%%n=%HERE%std\%%n.rti"
echo "%HERE%rattle.exe" build --unproved --baseline --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
"%HERE%rattle.exe" build --unproved --baseline --target x86_64-windows --library-crates %LIBS% --crate-name app --output "%~2" %BUILT% "app=%~1,%LIBS%"
exit /b %ERRORLEVEL%
