@echo off
rem 명령줄 control: osd run "지시" / osd stop / osd doctor
setlocal
set PYTHONPATH=E:\openskydive-win\repo\brain\src
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
rem 개발 경로는 새 변수와 옛 변수가 모두 없을 때만 쓴다. 옛 값은 hejo 모듈이 이어받는다.
if not defined HEJO_CODEX if not defined OPENSKYDIVE_CODEX set HEJO_CODEX=E:\openskydive-win\codex\package\vendor\x86_64-pc-windows-msvc\bin\codex.exe
if not defined HEJO_RUNS if not defined OPENSKYDIVE_RUNS set HEJO_RUNS=E:\openskydive-win\runs
E:\openskydive-win\venv\Scripts\python.exe -c "import sys; from hejo.cli import main; sys.exit(main())" %*
