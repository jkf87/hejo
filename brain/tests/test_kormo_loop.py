"""Opt-in loopcut/endcheck: deterministic fake llama-server, no model or desktop."""
import hashlib
import json
import threading
import time

import pytest
from PIL import Image

from hejo import kormo
from hejo.planner import Step
from test_kormo import ASSETS, MARK, call_text

CLICK = call_text('click', x=500, y=500)
DONE = call_text('finished', answer='first')


def render(msgs, tools):
    return ''.join(f"<|{m['role']}|>{m['content']}<|end|>" for m in msgs) + '<|assistant|><think>\n', MARK


@pytest.fixture
def fake(monkeypatch):
    """In-process equivalent of test_kormo.Fake's completion responses (sandbox-safe)."""
    from types import SimpleNamespace
    f = SimpleNamespace(replies=[], reqs=[], delay=0, port=1)
    f.completions = lambda: [r for r in f.reqs if r.get('n_predict') != 0]

    class Call:
        def __init__(self, host, port, body, timeout):
            f.reqs.append(body)
            self.err, self.timings = None, {}
            self.text = f.replies.pop(0) if body.get('n_predict') != 0 else ''
            self.cancelled = threading.Event()
            self.t_end = time.monotonic()

        def wait(self, timeout=None):
            self.cancelled.wait(f.delay)
            self.t_end = time.monotonic()
            if self.cancelled.is_set():
                self.err = RuntimeError('cancelled')
            return self

        def cancel(self):
            self.cancelled.set()

    monkeypatch.setattr(kormo, '_Call', Call)
    monkeypatch.setattr(kormo.KormoPlanner, '_live_states', {})
    yield f


@pytest.fixture
def make(monkeypatch, fake):
    monkeypatch.setenv('HEJO_KORMO_DESK', '1')
    monkeypatch.delenv('HEJO_KORMO_LOOPCUT', raising=False)
    monkeypatch.delenv('HEJO_KORMO_ENDCHECK', raising=False)

    def build(*answers, loop=False, end=False, live='ga', chat=False):
        monkeypatch.setenv('HEJO_KORMO_LOOPCUT', str(int(loop)))
        monkeypatch.setenv('HEJO_KORMO_ENDCHECK', str(int(end)))
        monkeypatch.setenv('HEJO_KORMO_CHAT', str(int(chat)))
        fake.replies[:] = answers
        p = kormo.KormoPlanner(base_url=f'http://127.0.0.1:{fake.port}/v1', live=live, assets=ASSETS, renderer=render)
        p.history = []
        return p
    return build


def image(box=None):
    im = Image.new('RGB', (1000, 600), 'white')
    if box:
        im.paste('black', box)
    return im


def step(p, im=None, ok=True, **ctx):
    im = im if im is not None else image()
    result = p.plan('Read the title and save the document.', im, 1000, 600, p.history, ctx=ctx)
    p.history.append(Step(result[0], [{'ok': ok}]))
    return result


def last_text(p):
    return next(m['content'][0]['text'] for m in reversed(p.msgs) if m['role'] == 'tool')


@pytest.mark.parametrize('live,chat', [('ga', False), ('ga', True), ('na2', False)])
def test_disabled_request_bytes_match_baseline(make, monkeypatch, live, chat):
    # Hashes captured from the pre-change planner, covering full request bodies.
    p = make(CLICK, DONE, live=live, chat=chat)
    bodies = []

    def query():
        from types import SimpleNamespace
        bodies.append(json.dumps(p._body(p.msgs), sort_keys=True, ensure_ascii=False))
        return SimpleNamespace(text=[CLICK, DONE][len(bodies)-1], err=None, timings={}, t_end=time.monotonic())

    monkeypatch.setattr(p, '_query', query)
    a, b = step(p), step(p)
    assert a[0][0]['op'] == 'click' and b[0][0]['answer'] == 'first'
    digest = hashlib.sha256('\n'.join(bodies).encode()).hexdigest()
    assert digest == BASELINE[(live, chat)]


BASELINE = {('ga', False): '374f94cca958f98eecbab76b22a1875b38a86157aa377d2fdab186b54038942b', ('ga', True): 'f1c14673e10a8d9d45e9e2f458ecf9f9915e787dec81204cb09c75054ad1ef44', ('na2', False): '9536c9aad3e5ef4d954edaef7534211c8c7f58d8caf5dc1c810f53b9f41e5fee'}


@pytest.mark.parametrize('end', [False, True])
def test_third_unchanged_action_warns_and_eighth_stops(make, fake, end):
    p = make(*([CLICK] * 9), loop=True, end=end)
    step(p)
    for n in range(1, 8):
        step(p)
        text = last_text(p)
        assert (kormo.LOOPCUT_NOTICE in text) == (n >= 3)
        assert kormo.LOOP_NOTICE not in text
    result = step(p)
    assert result[0][0] == {'op': 'stop', 'ok': False, 'answer': kormo.LOOP_STOPPED}
    assert p.harness_stats['loopcut_notices'] == 5
    assert len(fake.completions()) == 8


@pytest.mark.parametrize('action', [call_text('type', text='abc'), call_text('hotkey', keys=['Enter']),
                                  call_text('scroll', scroll_dy=200), call_text('goto', url='https://example.org')])
def test_repeated_nonclick_actions(make, action):
    p = make(*([action] * 4), loop=True)
    for n in range(4):
        step(p)
        if n:
            assert (kormo.LOOPCUT_NOTICE in last_text(p)) == (n == 3)
            assert (kormo.SCROLL_STILL in last_text(p)) == ('<function=scroll>' in action)


@pytest.mark.parametrize('other', [call_text('click', x=600, y=500), call_text('double_click', x=500, y=500),
                                 call_text('type', text='different'), call_text('hotkey', keys=['Tab']),
                                 call_text('scroll', scroll_dy=-200)])
def test_different_action_or_position_resets(make, other):
    p = make(CLICK, CLICK, other, CLICK, loop=True)
    for _ in range(4):
        step(p)
    assert kormo.LOOPCUT_NOTICE not in last_text(p)
    assert p.repeat_guard.n == 1


@pytest.mark.parametrize('box', [(490, 290, 503, 303), (200, 200, 207, 211), (100, 100, 800, 500)])
def test_small_real_or_large_change_resets(make, box):
    p = make(*([CLICK] * 4), loop=True)
    for _ in range(3):
        step(p)
    step(p, image(box))
    assert kormo.LOOPCUT_NOTICE not in last_text(p)
    assert p.repeat_guard.n == 0


@pytest.mark.parametrize('box', [(900, 10, 945, 26), (510, 280, 512, 300)])
def test_clock_or_caret_only_does_not_reset(make, box):
    p = make(*([CLICK] * 4), loop=True)
    for _ in range(3):
        step(p)
    step(p, image(box))
    assert kormo.LOOPCUT_NOTICE in last_text(p)


def test_failed_action_and_changed_view_reset(make):
    p = make(*([CLICK] * 6), loop=True)
    step(p)
    step(p, ok=False)
    step(p)
    assert p.repeat_guard.n == 0
    step(p)
    step(p, front_id='other')
    assert p.repeat_guard.n == 0


@pytest.mark.parametrize('loop', [False, True])
@pytest.mark.parametrize('answer,want', [('second', 'second'), ('', 'first')])
def test_endcheck_fresh_frame_second_answer_and_no_early_tts(make, fake, loop, answer, want):
    p = make(DONE, call_text('finished', answer=answer), loop=loop, end=True)
    first = step(p)
    assert first[0] == [{'op': 'inspect'}]
    assert 'first' not in repr(first[1:]) and 'finished' not in repr(first[1:])
    fresh = image((100, 100, 400, 400))
    second = step(p, fresh)
    assert second[0][0]['answer'] == want
    assert kormo.ENDCHECK_NOTICE in last_text(p)
    assert p._request in last_text(p)
    assert kormo.png_b64(fresh) in fake.completions()[-1]['prompt']['multimodal_data']
    assert p.harness_stats == {'loopcut_notices': 0, 'endcheck_asked': 1, 'endcheck_continued': 0}


def test_continue_rechecks_twice_then_finishes(make):
    p = make(DONE, CLICK, DONE, CLICK, DONE, end=True)
    assert step(p)[0] == [{'op': 'inspect'}]
    assert step(p)[0][0]['op'] == 'click'
    assert step(p)[0] == [{'op': 'inspect'}]
    assert step(p)[0][0]['op'] == 'click'
    assert step(p)[0][0]['op'] == 'stop'
    assert p.harness_stats['endcheck_asked'] == p.harness_stats['endcheck_continued'] == 2


@pytest.mark.parametrize('name', ['fail', 'EXIT'])
def test_failure_never_checks(make, name):
    p = make(call_text(name), end=True)
    assert step(p)[0][0]['ok'] is False
    assert p.harness_stats['endcheck_asked'] == 0


def test_new_request_resets_counts(make):
    p = make(DONE, CLICK, DONE, end=True)
    step(p)
    step(p)
    p.history = []
    step(p)
    assert p.harness_stats['endcheck_asked'] == 0
    assert p.harness_stats['endcheck_continued'] == 0
    assert p.harness_responses['endcheck'] == {}


@pytest.mark.parametrize('live', ['ga', 'na2'])
def test_prepared_finish_still_requires_fresh_check(make, live):
    p = make(DONE, DONE, end=True, live=live)
    p.prepare(p._request or 'Read the title and save the document.', image())
    assert step(p)[0] == [{'op': 'inspect'}]
    assert p.calls[0]['used'] == 'hit'
    assert step(p)[0][0]['op'] == 'stop'
    assert p.harness_stats['endcheck_asked'] == 1


def test_cancel_between_finish_and_check(make, fake, caplog):
    p = make(DONE, DONE, end=True)
    step(p)
    p.close()
    p.close()
    with pytest.raises(RuntimeError, match='cancelled'):
        step(p)
    assert len(fake.completions()) == 1
    lines = [r.message for r in caplog.records if r.message.startswith('KORMo harness ')]
    assert len(lines) == 1 and 'Read the title' not in lines[0] and 'first' not in lines[0]


def test_cancel_during_check(make, fake):
    p = make(DONE, DONE, end=True)
    step(p)
    fake.delay = 1
    errors = []

    def run():
        try:
            step(p)
        except RuntimeError as exc:
            errors.append(str(exc))
    t = threading.Thread(target=run)
    t.start()
    deadline = time.monotonic() + 2
    while len(fake.completions()) < 2 and time.monotonic() < deadline:
        time.sleep(.01)
    p.close()
    t.join(3)
    assert not t.is_alive() and errors == ['cancelled']


def test_clicks_within_near_and_scroll_amounts_count_as_same(make):
    p = make(CLICK, call_text('click', x=525, y=500), CLICK, CLICK, loop=True)
    for _ in range(4):
        step(p)
    assert kormo.LOOPCUT_NOTICE in last_text(p)
    p = make(call_text('scroll', scroll_dy=200), call_text('scroll', scroll_dy=400, scroll_dx=5),
             call_text('scroll', scroll_dy=100), DONE, loop=True)
    for _ in range(4):
        step(p)
    assert kormo.LOOPCUT_NOTICE in last_text(p)


@pytest.mark.parametrize('first,other', [
    (call_text('type', text='a'), call_text('type', text='b')),
    (call_text('hotkey', keys=['Enter']), call_text('hotkey', keys=['Tab'])),
    (call_text('scroll', scroll_dy=200), call_text('scroll', scroll_dy=-200)),
])
def test_argument_change_breaks_repeat(make, first, other):
    p = make(first, first, other, first, loop=True)
    for _ in range(4):
        step(p)
    assert kormo.LOOPCUT_NOTICE not in last_text(p)
    assert p.repeat_guard.n == 1


def test_new_task_resets_loop_stats(make):
    p = make(*([CLICK] * 5), loop=True)
    for _ in range(4):
        step(p)
    assert p.harness_stats['loopcut_notices'] == 1
    p.history = []
    step(p)
    assert p.harness_stats['loopcut_notices'] == p.repeat_guard.n == 0


def test_fail_during_check_does_not_count_as_continuation(make):
    p = make(DONE, call_text('fail'), end=True)
    step(p)
    assert step(p)[0][0]['ok'] is False
    assert p.harness_stats['endcheck_asked'] == 1
    assert p.harness_stats['endcheck_continued'] == 0


def test_new_flags_read_at_construction_and_independent(make, monkeypatch):
    p = make(DONE, end=True)
    monkeypatch.setenv('HEJO_KORMO_ENDCHECK', '0')
    monkeypatch.setenv('HEJO_KORMO_LOOPCUT', '1')
    assert p.endcheck and not p.loopcut
    assert step(p)[0] == [{'op': 'inspect'}]


def test_cancel_while_waiting_for_prepared_reply(make, fake):
    p = make(DONE, end=True)
    p.prepare('Read the title and save the document.', image())
    fake.delay = 1
    errors = []

    def run():
        try:
            step(p)
        except RuntimeError as exc:
            errors.append(str(exc))
    thread = threading.Thread(target=run)
    thread.start()
    deadline = time.monotonic() + 2
    while p._active_call is None and time.monotonic() < deadline:
        time.sleep(.01)
    p.close()
    thread.join(3)
    assert not thread.is_alive() and errors == ['cancelled']


# Same HTTP fake as the existing KORMo suite. Socket setup is blocked in restricted
# sandboxes; the in-process cases above still exercise the planner and exact bodies.
from test_kormo import fake as http_fake  # noqa: E402, F401


def test_http_fake_endcheck_roundtrip(http_fake, monkeypatch):
    monkeypatch.setenv('HEJO_KORMO_DESK', '1')
    monkeypatch.setenv('HEJO_KORMO_ENDCHECK', '1')
    monkeypatch.setenv('HEJO_KORMO_LOOPCUT', '1')
    http_fake.replies[:] = [DONE, call_text('finished', answer='verified')]
    p = kormo.KormoPlanner(base_url=f'http://127.0.0.1:{http_fake.port}/v1', live='ga', assets=ASSETS)
    p.history = []
    assert step(p)[0] == [{'op': 'inspect'}]
    assert step(p, image((100, 100, 400, 400)))[0][0]['answer'] == 'verified'
    assert len(http_fake.completions()) == 2


@pytest.mark.parametrize('os_name,clock', [('mac', (900, 10, 945, 26)), ('windows', (900, 570, 945, 590))])
def test_clock_and_caret_blink_together(make, os_name, clock):
    p = make(*([CLICK] * 4), loop=True)
    p.os_name = os_name
    for _ in range(3):
        step(p)
    im = image(clock)
    im.paste('black', (510, 280, 512, 300))
    step(p, im)
    assert kormo.LOOPCUT_NOTICE in last_text(p)


@pytest.mark.parametrize('loop', [False, True])
def test_scroll_still_feedback_survives_loopcut(make, loop):
    scroll = call_text('scroll', scroll_dy=200)
    p = make(*([scroll] * 5), loop=loop)
    step(p)
    for n in range(1, 4):
        step(p)
        text = last_text(p)
        assert text.count(kormo.SCROLL_STILL) == 1
        assert 'Succeed: `scroll`' not in text
        assert (kormo.LOOPCUT_NOTICE in text) == (loop and n == 3)
        assert kormo.LOOP_NOTICE not in text
        if loop and n == 3:
            assert text.index(kormo.SCROLL_STILL) < text.index(kormo.LOOPCUT_NOTICE)
    step(p, image((100, 100, 800, 500)))
    text = last_text(p)
    assert 'Succeed: `scroll`' in text
    assert kormo.SCROLL_STILL not in text and kormo.LOOPCUT_NOTICE not in text


def test_closed_planner_stays_cancelled_and_fresh_task_uses_new_instance(make, fake):
    old = make(DONE, end=True)
    step(old)
    old.close()
    old.history = []
    with pytest.raises(RuntimeError, match='cancelled'):
        step(old)
    assert len(fake.completions()) == 1
    fresh = make(DONE, DONE, end=True)
    assert not fresh._cancelled.is_set()
    assert step(fresh)[0] == [{'op': 'inspect'}]
    assert step(fresh)[0][0]['op'] == 'stop'
    assert fresh.harness_stats['endcheck_asked'] == 1
    with pytest.raises(RuntimeError, match='cancelled'):
        step(old)
    assert len(fake.completions()) == 3
