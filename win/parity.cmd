@echo off
rem 윈도우판 과제 측정(화면 계정). parity.cmd [--k 3] [과제 …]
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
rem HEJO_RUNS 기본 경로는 parity_win.py에서 정한다.
E:\openskydive-win\venv\Scripts\python.exe E:\openskydive-win\repo\win\bench\parity_win.py %*
