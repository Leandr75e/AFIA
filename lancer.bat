@echo off
rem Lance l interface AFIA (double-clic).
cd /d "%~dp0"
python -c "import fitz, streamlit" 2>nul || python -m pip install -r requirements.txt
if errorlevel 1 (echo Python 3.10 ou plus est necessaire : https://www.python.org/downloads/ & pause & exit /b 1)
python -m streamlit run app.py
if errorlevel 1 pause
