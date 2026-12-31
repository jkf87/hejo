# 해조 맥 배포판 (0.3.0-beta11)

## 만들기

```sh
make dmg        # build/release/hejo-0.3.0-beta11-arm64.dmg
make app-test   # 시험 앱만: build/release/test/hejo-setuptest.app (번들 ID local.hejo.setuptest)
```

`mac/scripts/build-release.py`가 하는 일 (머딕 배포판과 같은 방식):

1. python-build-standalone 3.14.10(arm64, 20261110)을 받고 sha256을 맞춘다. 머딕이 이미 받아 둔 같은 파일이 있으면 읽어서 복사한다.
2. Swift 앱을 release로 빌드한다. 소스 경로는 `-file-prefix-map`으로 바꾸고 `strip -S -x`로 기호를 뺀다.
3. 묶음 안에 넣는 것: 브레인 소스(`brain/src/hejo`), 음성 연결(`voice/hejo_voice.py`), 머딕 `dictate`(커밋 `dafba21`, MIT), `models.json`, 앱 아이콘.
4. 꾸러미: 머딕 배포판의 고정판(`voice-requirements.txt`, `voice-engine-requirements.txt`, mlx-whisper 0.4.3, murmur 0c0c409)을 먼저 깔고, 브레인 고정판(`brain-requirements.txt`, uv.lock에서 뽑음)에서 겹치지 않는 이름만 더한다. mlx·mlx-metal은 macOS 14 휠로 바꾼다. `pip check`는 mlx-whisper의 torch·more-itertools(머딕도 일부러 뺌)만 허용한다.
5. 테스트·Tk·pip·헤더·`.pyc`를 지우고, 번들 밖을 가리키는 install name·rpath를 고친다. 설치 출처 기록(`direct_url.json`)은 모두 뺀다.
6. `THIRD_PARTY_LICENSES.txt`를 만든다(앱과 제3자 라이선스 원문, 고지, MPL 소스 주소). 앱 안과 DMG 첫 화면에 둔다.
7. `mac/scripts/sign-local.sh`로 서명한다. 기존 로컬 서명 인증서와 키체인을 그대로 쓴다. 번들 ID를 `local.hejo.mac`으로 바꿔 옛 앱과 서명 지정 요건이 달라졌다.
8. `hejo` 볼륨에 `hejo.app`, 배경 그림, Applications 바로가기를 넣고 UDZO 형식으로 압축한다. 실행 파일과 `CFBundleName`은 `hejo`, `CFBundleDisplayName`은 「해조」다.

개인 정보 훑기: `python3 mac/scripts/scan-private.py build/release/work/hejo.app --dmg build/release/hejo-0.3.0-beta11-arm64.dmg`

## 고지 확인

`tools/bundle_licenses.py`의 `SOURCE_URL`은 아직 비어 있다. 배포 전에 해당 판의 소스를 받을 주소를 넣는다.
묶음의 Python 꾸러미에서 라이선스 원문을 찾지 못하면 이름을 출력하고 서명 전에 멈춘다. 꾸러미에 원문이 빠진 판은 `tools/licenses_extra/`에 원문을 둔다.
`--reuse`를 주면 `build/release/work` 안에 있는 이전 앱의 Python 런타임과 꾸러미를 다시 쓴다. 옛 묶음만 있으면 `hejo.app`으로 이름을 바꾼다. 실행 파일, 브레인, 음성 연결 코드, `Info.plist` 전체와 고지를 새로 쓴다.

## 넣지 않은 것

- **모델 파일.** 받아쓰기 모델(2.57 GB)은 셋업에서 크기·출처·라이선스를 보이고 동의를 받은 뒤 받는다. 이어받기·sha256 확인·취소가 된다. 머딕이 있으면 그 엔진이나 모델을 같이 쓴다(읽기만).
- **Codex.** 넣지 않았다. 까닭:
  1. 크기: 이 맥의 ChatGPT 앱 안 codex-cli 폴더는 386 MB다. DMG가 그만큼 커진다. (GitHub 릴리스의 단독 실행 파일 크기는 확인하지 않았다.)
  2. ChatGPT 모드는 어차피 사용자의 ChatGPT 로그인이 필요하다. ChatGPT 데스크톱 앱을 깔면 Codex가 같이 들어오고, 앱이 스스로 업데이트한다. 우리가 넣으면 판이 낡는다.
  3. 로컬 모드는 Codex가 없어야 한다.
  셋업은 Codex를 찾고(`HEJO_CODEX` → ChatGPT 앱 안 → Codex.app → `~/.local/bin` → Homebrew → npm 전역), 없으면 ChatGPT 앱 내려받기 쪽을 연다. 넣기로 바꾸면 LICENSE·NOTICE를 같이 넣는다.

## 다른 맥에서 처음 열 때 (사용자용)

Developer ID가 없어 공증을 하지 못했다. macOS가 처음 열기를 막을 수 있다. 앱을 받은 곳이 확실할 때만 진행한다. 다른 맥에서 처음 열기는 아직 확인하지 않았다.

1. DMG를 열고 `hejo.app`을 Applications로 끌어다 놓는다.
2. Applications에서 해조를 연다. 「확인되지 않은 개발자」 창이 뜨면 「완료」(또는 취소)를 누른다.
3. 시스템 설정 › 개인정보 보호 및 보안을 연다. 아래쪽 「보안」에 해조가 차단됐다는 안내가 뜬다. 「그래도 열기」를 누르고 암호나 Touch ID로 확인한다.
4. 앱을 다시 연다. 첫 화면에서 「시스템 설정 열기」를 누른다. 앱 아이콘을 화면 기록, 손쉬운 사용, 입력 감시 목록에 차례로 끌어다 놓는다. 목록에서 해조 또는 `hejo`를 찾아 직접 스위치를 켠다.
5. macOS가 요청하면 「종료 후 다시 열기」를 고른다. 마이크는 말로 지시할 때만 허용한다.

보안 설정 자체를 끄지 않는다. 권한이 이어지지 않으면 첫 화면에서 빠진 권한을 확인한다.

## 옛 판에서 올리기

- 옛 앱을 먼저 끝낸다. 해조를 설치하고 위 순서로 권한을 새로 한 번 받는다. 새 앱을 써 본 뒤 옛 앱은 직접 지운다.
- `~/Library/Application Support/hejo/config.json`이 없을 때만 같은 상위 폴더의 `openskydive/config.json`을 복사한다. 원본은 그대로 둔다. 기록·오디오·소켓·모델·로그는 옮기지 않는다.
- 시험 앱(`local.hejo.setuptest`)과 `HEJO_SUPPORT_DIR`을 지정한 실행에서는 옛 설정을 복사하지 않는다. 옛 환경 변수 `OPENSKYDIVE_SUPPORT_DIR`만 있어도 마찬가지다.
- 0.1.1 설정처럼 `mode`와 `setup_done`이 모두 없으면 ChatGPT 모드로 셋업을 마친 것으로 읽는다. 새 권한 안내는 처음 한 번 표시한다.
- 0.1.1은 브레인을 저장소에서 따로 켰다. 0.3.0-beta11 배포판은 앱이 브레인을 켠다. 배포판을 쓰면 `hejo.command`로 따로 켜지 않는다.
