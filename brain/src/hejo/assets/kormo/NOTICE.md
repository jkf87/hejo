# KORMo-Web-9B 지시문·도구 목록

이 폴더의 `system_prompt.md`와 `tools.json`은 KORMo-Web-9B 모델과 같이 배포된 하네스 파일을 바꾸지 않고 옮긴 것이다.

- 출처: [KORMo-Web-9B](https://huggingface.co/KORMo-VL/KORMo-Web-9B) 모델 배포본의 하네스 파일(`HARNESS.md`가 설명하는 system prompt와 22개 도구 스키마). 이 저장소에서는 `bench/local/results/kormo/upstream/`에 받아 둔 사본에서 옮겼다(2026-12-28).
- 라이선스: Apache License 2.0 (동봉한 [LICENSE](LICENSE)).
- 바꾼 것: 없음. 브레인의 `kormo.py`(KormoPlanner)가 `HEJO_KORMO_ASSETS` 자리에서 읽는다. 윈도우 앱은 묶음 안 이 폴더를 그 자리로 넘긴다.
- 모델 가중치는 이 묶음에 들어 있지 않다. 모델은 사용자가 고른 서버(OpenAI 호환 `/v1`)에서 돈다.
