@echo off
cd /d "%~dp0backend"
if not exist venv (
  py -3.12 -m venv venv
)
call venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
