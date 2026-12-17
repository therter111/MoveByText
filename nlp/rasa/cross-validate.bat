@echo off
rem 10-fold cross-validation of the Rasa NLU model on the 629 hand-written cases of LlmPromptTest, the only training
rem data there is. Results land in nlp\rasa\results\cv-<date>-<time>.
rem Option: --resume results\cv-... (continue a stopped run).
setlocal
cd /d "%~dp0"

if not defined RASA_VENV set "RASA_VENV=%USERPROFILE%\.venvs\movebytext-rasa"
if not exist "%RASA_VENV%\Scripts\activate.bat" (
    echo Can't find the Rasa environment at "%RASA_VENV%". Install Python 3.10 and requirements.txt, or set RASA_VENV.
    exit /b 1
)
call "%RASA_VENV%\Scripts\activate.bat"

python cross_validate.py %* || goto :fail
exit /b 0

:fail
echo.
echo Cross-validation failed or stopped, see the messages above.
exit /b 1
