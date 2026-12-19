@echo off
setlocal
call "%~dp0_env.cmd"
"%PY%" -c "import json, os, webbrowser; port = json.load(open('config.json', encoding='utf-8-sig')).get('ui_port', 8000) if os.path.isfile('config.json') else 8000; webbrowser.open(f'http://127.0.0.1:{port}/#sip') if port else print('The control panel is disabled in config.json.')"
