@echo off
rem 화면 계정에서 브레인을 켠다. 127.0.0.1 TCP + 실행마다 새 토큰(%LOCALAPPDATA%\hejo\brain.json).
setlocal
set OSD_VOICE_DIR=E:\openskydive-win\repo\voice
call "%~dp0osd.cmd" serve %*
exit /b %ERRORLEVEL%
