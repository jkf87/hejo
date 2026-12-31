@echo off
rem 글 지시 보내기(화면 계정, 브레인이 켜져 있어야 한다). ask.cmd "계산기 열어서 2 더하기 3"
set PYTHONPATH=E:\openskydive-win\repo\brain\src
set PYTHONUTF8=1
E:\openskydive-win\venv\Scripts\python.exe -c "import sys; from hejo.cli import main; sys.exit(main())" run %*
