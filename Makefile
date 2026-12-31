# hejo 배포판. 자세한 것은 docs/PACKAGING.md
.PHONY: dmg app-test board selftest
dmg:            ## build/release/hejo-<판>-arm64.dmg
	python3 mac/scripts/build-release.py
app-test:       ## 시험 앱만(local.hejo.setuptest), DMG 없이
	python3 mac/scripts/build-release.py --no-dmg --test-copy
board:          ## 셋업 화면 보드 그림
	cd mac && swift build -c debug && .build/debug/hejo --setup-board ../build/setup_board.png
selftest:
	cd mac && swift build -c debug && .build/debug/hejo --selftest
