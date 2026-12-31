# 해조 윈도우 설치 (0.3.0-beta11)

설치 파일 하나(`hejo-0.3.0-beta11-setup.exe`)로 깐다. 관리자 권한은 필요 없다.

## 설치

옛 판을 썼다면 알림 영역에서 `openskydive`를 먼저 끝낸다. 설치기는 기존 설치 폴더를 사용하며 옛 앱의 로그인 실행 설정을 이어받는다. 새 설정 폴더에 `config.json`이 없으면 `%LOCALAPPDATA%\openskydive`에서 설정 파일 하나만 `%LOCALAPPDATA%\hejo`로 복사한다. 옛 폴더는 그대로 둔다.

1. `hejo-0.3.0-beta11-setup.exe`를 연다.
2. 서명이 없어서 Windows가 「Windows의 PC 보호」 창을 띄울 수 있다. 이 창은 처음 보는 게시자의 프로그램에 뜬다.
   - 파일을 어디서 받았는지 확인한다. 이 프로젝트가 알려 준 주소에서 받은 파일만 연다.
   - 파일의 sha256을 `SHA256SUMS.txt`와 맞춰 본다. PowerShell: `Get-FileHash .\hejo-0.3.0-beta11-setup.exe`
   - 둘 다 맞으면 「추가 정보」를 누르고 「실행」을 누른다. 맞지 않으면 열지 않는다.
   - Windows 보안 기능(SmartScreen, Defender)은 끄지 않는다.
3. 처음 설치하면 `%LOCALAPPDATA%\Programs\hejo`에 깐다. 「로그인할 때 켜기」는 기본으로 꺼져 있다.
4. 시작 메뉴에서 해조를 연다. 실행 파일 이름은 `hejo-win.exe`다. 처음 실행하면 셋업 창이 뜬다.

## 셋업 순서

`모드 → 마이크 → 모델 → 받아쓰기 → 첫 지시`

| 단계 | 할 일 |
|---|---|
| 모드 | 「ChatGPT로 쓰기」와 「로컬로 쓰기」 중 하나를 고른다. ChatGPT 모드에서는 판단마다 화면 그림이 OpenAI로 간다. 로컬 모드에서는 OpenAI로 아무것도 보내지 않는다. |
| 마이크 | 「설정 열기」를 누르면 Windows 설정의 「개인 정보 및 보안 › 마이크」가 열린다. 「마이크 액세스」와 「데스크톱 앱이 마이크에 액세스하도록 허용」을 직접 켠다. 앱은 스위치를 켜지 않고, 켜졌는지만 본다. 글로만 쓰면 건너뛴다. |
| 모델 | ChatGPT 모드: Codex가 있는지와 로그인 상태를 본다. 로그인은 브라우저에서 직접 한다. 로컬 모드: 다른 컴퓨터의 OpenAI 호환 서버 주소를 넣고 「연결 시험」을 누른다. 연결되면 모델 이름이 보인다. 모델 이름에 KORMo가 있으면 「브라우저 일만 할 수 있습니다」가 같이 보이고, 브레인은 KORMo 플래너로 돈다. 앱은 서버를 20초마다 보고, 끊기면 1분 안에 알린다. |
| 받아쓰기 | 「말로 지시하기」를 고르면 함께 설치한 한국어 Nano 모델을 이 PC의 CPU에서 실행한다. 마이크를 쓰지 않으면 「글로만 쓰기」를 고른다. |
| 첫 지시 | 오른쪽 Ctrl을 누른 채 「계산기 열어 줘」라고 말하고 뗀다. 글로 지시하려면 오른쪽 Ctrl을 짧게 두 번 톡톡 누른다(또는 알림 영역 메뉴의 「글로 지시하기…」). |

## 알림 영역 메뉴

- 지금 모드를 보인다. 「모드 바꾸기」로 바꾼다. 작업 중에는 바꾸지 않는다.
- 타이핑 칸: 오른쪽 Ctrl 두 번 톡톡(한 번 0.25초 안, 사이 0.4초 안)이나 메뉴의 「글로 지시하기…」로 연다. 화면 아래 가운데에 한 줄 칸이 열리고 네 줄까지 늘어난다. Enter 보냄(한글은 Enter 한 번으로 마지막 글자를 확정하고 보낸다), Shift+Enter 줄 바꿈, Esc 닫기, 위 화살표로 앞 지시(최근 10개). 보내면 칸이 접히고 앞서 쓰던 창으로 초점이 돌아간 뒤 일을 시작한다. 2000자까지. 화면 그림에 찍히지 않고, 비밀번호 칸·잠금 화면에서는 열리지 않는다.
- 받아쓰기 모델이 없을 때 말하기 키를 길게 누르면 「받아쓰기 모델이 없습니다. 두 번 톡톡 눌러 글로 지시하세요」가 보인다.
- 동작 묶음을 시작하기 전에 Ctrl·Alt·Shift·Win이 눌려 있으면 1.5초까지 기다린다. 그래도 눌려 있으면 실행하지 않고 까닭을 알린다.
- 옛 앱이 켜져 있으면 시작할 때 기다린다. 옛 앱을 끝낸 뒤 「다시 시도」를 누른다. 다른 해조가 말하기 키를 쓰고 있으면 먼저 켠 해조를 끝내고 알림 영역에서 「다른 해조 다시 확인」을 누른다.

## 제거

「설정 › 앱 › 설치된 앱」 또는 시작 메뉴의 「해조 제거」로 지운다. 제거기가 설정·기록·받은 모델(`%LOCALAPPDATA%\hejo`)도 지울지 묻는다. 「아니요」를 누르면 남는다. murdic 폴더는 건드리지 않는다.

## 함께 넣은 것과 넣지 않은 것

- 넣은 것: 앱(.NET 8 자체 포함), 파이썬 3.14.10(python-build-standalone), 브레인, murdic 윈도우 엔진 코드, 한국어 Nano 모델, ONNX Runtime, `models.json`, `THIRD_PARTY_LICENSES.txt`.
- 넣지 않은 것: Codex(Codex 앱이나 ChatGPT 데스크톱 앱이 깐다. 찾는 순서는 아래), KORMo 가중치, CUDA.

## 설치본 고지

`win/release.ps1`이 크기와 해시를 확인한 NuGet 팩 두 개와 설치된 Inno Setup의 `license.txt`를 읽는다.
빌드가 끝나기 전에 앱, 런타임, 글꼴, 모델, Python 꾸러미의 고지를 `THIRD_PARTY_LICENSES.txt`에 모은다.
원문이 빠지면 설치 파일을 만들지 않는다.

## Codex를 찾는 순서

ChatGPT 모드는 이 PC의 Codex로 판단한다. 앱은 아래 순서로 `codex.exe`를 찾는다.

1. 환경변수 `HEJO_CODEX`
2. Codex 스토어 앱 안: `C:\Program Files\WindowsApps\OpenAI.Codex_<판>_x64__…\app\resources\codex.exe` (사용자 레지스트리에서 꾸러미 폴더를 읽는다. 판이 높은 것부터)
3. Codex 앱이 복사해 둔 것: `%LOCALAPPDATA%\OpenAI\Codex\bin\<해시>\codex.exe` (판마다 폴더가 하나다. 수정 시각이 새것부터)
4. ChatGPT 데스크톱 앱 안: `%LOCALAPPDATA%\Programs\ChatGPT\resources\…\codex.exe`
5. 새 npm 자리: `%APPDATA%\npm\node_modules\@openai\codex\node_modules\@openai\codex-win32-x64\vendor\x86_64-pc-windows-msvc\bin\codex.exe`
6. 옛 npm 자리: `%APPDATA%\npm\node_modules\@openai\codex\vendor\x86_64-pc-windows-msvc\…\codex.exe`
7. Codex 앱의 옛 실행 파일: `%LOCALAPPDATA%\OpenAI\Codex\bin\codex.exe`

앱은 후보마다 `codex --version`을 돌린다. 판이 0.180.0보다 낮거나 `--version`이 안 되면 그 후보를 건너뛴다. 2026-12-28 시험에서 0.180.0-alpha.5.1은 과제를 끝까지 했다. 0.165.0-alpha.1.2는 app-server가 되지 않았고, exec가 `--no-read-memories`를 몰라 실패했다. 앱은 `--version`, `login status`, `app-server`(막히면 `exec`)만 부른다. 로그인 정보 파일은 열지 않는다.
