@echo off
rem Runs the makeitso CLI with the first Python 3.9+ it finds.
rem MAKEITSO_PYTHON overrides the search: a path, which may have spaces, or a command such as "py -3".
setlocal
set "RUN=%~dp0..\src\run.py"
rem No ( ) block here: a path such as Program Files (x86) would close it.
if not defined MAKEITSO_PYTHON goto search
set PY=%MAKEITSO_PYTHON%
if exist "%MAKEITSO_PYTHON:"=%" set PY="%MAKEITSO_PYTHON:"=%"
goto run
:search
for %%P in (python3 python "py -3") do (
  %%~P -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && (
    set "PY=%%~P"
    goto run
  )
)
echo makeitso: needs Python 3.9 or newer (python3, python or py -3) 1>&2
exit /b 127
:run
%PY% -I "%RUN%" %*
exit /b %errorlevel%
