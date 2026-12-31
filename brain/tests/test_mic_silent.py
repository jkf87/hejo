"""TASK_winnano 7: 녹음이 무음이면(check_wav 최댓값·윈도우 엔진 음량) 마이크를 확인하라고 알린다. 다른 받아쓰기 실패는 그대로."""
from hejo.server import MIC_SILENT_ANSWER, fail_answer


def test_silent_recording_asks_to_check_mic():
    assert MIC_SILENT_ANSWER == "마이크에서 소리가 들어오지 않았습니다. 마이크를 확인해 주세요."
    assert fail_answer("voice: 음성이 무음이다(최댓값 0.0010): C:\\a.wav") == MIC_SILENT_ANSWER
    assert fail_answer("voice: 음성이 무음이다(말소리 음량 없음): a.wav") == MIC_SILENT_ANSWER


def test_other_voice_failures_unchanged():
    assert fail_answer("voice: 받아쓰기 실패: 끝을 찾지 못했습니다") == "음성 받아쓰기에 실패했습니다. 다시 말해 주세요."
    assert fail_answer("voice: empty transcript") == "말소리를 알아듣지 못했습니다. 다시 말해 주세요."
