@echo off
rem 한글 입력기 시험(화면 계정): 20초 알림 → 창 내림 → 메모장·설정 검색 칸 → 치우기 → 창 되돌림
set DOTNET_ROOT=E:\openskydive-win\dotnet
set A=E:\openskydive-win\app\hejo-win.exe
%A% --notice 20 "해조 한글 입력기 시험: 메모장·설정에 글을 넣습니다" || exit /b 5
%A% --tidy hide E:\openskydive-win\tmp\ime_hidden.txt
%A% --imetest notepad
%A% --probe notepad
%A% --close notepad
%A% --imetest settings
%A% --close settings
%A% --tidy show E:\openskydive-win\tmp\ime_hidden.txt
