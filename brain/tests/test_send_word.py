import types
import pytest
from hejo.server import _wants_send


@pytest.mark.parametrize("text,want", [
    ("대화 창을 모두 닫아 줘. 글을 쓰거나 보내지 마.", False),
    ("요약만 하고 전송하지 말아 줘", False),
    ("Summarize it, do not send anything", False),
    ("요약해서 나에게 보내 줘", True),
    ("나에게 보내 줘. 다른 방에는 보내지 마.", True),
    ("이 글 전송해 줘", True),
    ("send it to me", True),
])
def test_send_word(text, want):
    t = types.SimpleNamespace(send_only_to=None, messenger_seen=True, text=text, steers=[], said=lambda: text)
    assert _wants_send(t) is want
