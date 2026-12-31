"""소켓 없이 plan 전체를 돌린다. 그림 속에 완전히 보이는 행만 가짜 모델이 옮긴다."""
import base64
import copy
import io
import os
import re
import subprocess
import time
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from hejo import kormo, kormo_read as kr
from hejo.planner import Step
from test_kormo import call_text


def result(text):
    return SimpleNamespace(text=text, timings={}, err=None, t_end=time.monotonic())


class Document:
    def __init__(self, count=40, height=320, scale=1, up=False, duplicates=None):
        self.height, self.scale, self.width = height, scale, 600
        self.row = 28
        self.lines = [f'Entry {i:02d} amber {i*i+11}' for i in range(count)]
        if count == 40:
            self.lines[21] = self.lines[5]  # 다른 위치에 실제 같은 이름인 두 행
        if duplicates is not None:
            left,right=duplicates
            self.lines[right]=self.lines[left]
        self.paper = Image.new('RGB', (600, count*self.row+12), 'white')
        d = ImageDraw.Draw(self.paper)
        font = ImageFont.load_default(size=16)
        for i, line in enumerate(self.lines):
            # 가짜 모델은 이 10비트 표식을 읽는다. 표식과 행 전체가 보여야 답한다.
            y = 6+i*self.row
            d.text((174, y), str(i), font=font, fill='black')
            d.rectangle((200, y, 211, y+17), fill='black')
            for bit in range(10):
                if (i+1) & (1 << bit):
                    d.rectangle((216+bit*5, y, 219+bit*5, y+17), fill='black')
            d.text((278, y), line, font=font, fill='black')
        self.offset = self.end if up else 0
        self.calls = []

    @property
    def end(self):
        return max(0, self.paper.height-self.height)

    def frame(self):
        im = self.paper.crop((0, self.offset, self.width, self.offset+self.height))
        d = ImageDraw.Draw(im)
        d.text((10, 25), 'SIDEBAR DO NOT READ', fill='black')
        return im

    def apply(self, item):
        if item['op'] == 'scroll':
            self.calls.append(item.copy())
            dy = round(item['px']*self.scale) * (1 if item['dir'] == 'down' else -1)
            self.offset = max(0, min(self.end, self.offset+dy))

    def transcribe(self, b64):
        # 지원하는 창은 항상 2배 확대된다. 이미지를 실제 읽고 완전한 표식만 찾는다.
        im = Image.open(io.BytesIO(base64.b64decode(b64))).convert('L')
        im = im.resize((im.width//2, im.height//2), Image.Resampling.NEAREST)
        found = []
        # 표식의 폭 12px 및 높이 18px로 원래 좌표를 몰라도 행을 찾는다.
        data = im.point(lambda v: 0 if v < 128 else 255).tobytes()
        w,h=im.size
        for y in range(h-17):
            row=data[y*w:(y+1)*w]
            x=row.find(bytes(12))
            while x >= 0 and x+62 < w:
                if ((not x or row[x-1]) and row[x+12] and
                        (not y or data[(y-1)*w+x]) and
                        data[(y+17)*w+x]==data[(y+17)*w+x+11]==0):
                    n=sum((1 << bit) for bit in range(10) if not data[(y+8)*w+x+17+bit*5])-1
                    if 0 <= n < len(self.lines):
                        found.append((y,self.lines[n]))
                x=row.find(bytes(12),x+1)
        # 위나 아래에 잘린 표식이 있으면 가짜 모델도 그럴듯한 오독을 낸다.
        if found:
            anchors=[]
            for y in range(h-17):
                row=data[y*w:(y+1)*w]
                x=row.find(bytes(12))
                if x>=0 and x+12<w and row[x+12] and (not x or row[x-1]):
                    anchors.append(x)
            if anchors:
                x=max(set(anchors), key=anchors.count)
                for edge,step,label in ((0,1,'TOP'),(h-1,-1,'BOTTOM')):
                    length=0
                    for dy in range(min(18,h)):
                        if data[(edge+step*dy)*w+x] or data[(edge+step*dy)*w+x+11]:
                            break
                        length+=1
                    if 0<length<18:
                        found.append((-1 if step==1 else h, 'WRONG PARTIAL '+label))
        return '\n'.join(s for _,s in sorted(found))


class FakePlanner(kormo.KormoPlanner):
    def __init__(self, doc, request='list all entries', answers=None, **kwargs):
        super().__init__(read=True, **kwargs)
        self.doc, self.request = doc, request
        self.answers = iter(answers or [call_text('scroll', scroll_dy=80)] + [call_text('finished', answer='done')]*4)
        self.bodies, self.read_bodies = [], []
        self.history = []
        self.context = {'front_rect': [0,0,doc.width,doc.height], 'front_id': 'doc'}
        self.ask_seconds = 0

    def _query(self):
        self.bodies.append(copy.deepcopy(self._body(self.msgs)))
        return result(next(self.answers))

    def _read_query(self, body):
        self.read_bodies.append(copy.deepcopy(body))
        parts = body['messages'][0]['content']
        if parts[0]['type'] == 'image_url':
            return self.doc.transcribe(parts[0]['image_url']['url'].split(',')[1])
        if body['max_tokens']==700:
            return 'Prepared answer: '+str(len(self._reader.selected))+' entries.'
        lines = parts[-1]['text'].split('<lines>\n')[1].split('\n</lines>')[0].splitlines()
        return '\n'.join(s+' => Y' for s in lines)

    def step(self, ok=True):
        image = self.doc.frame()
        out = self.plan(self.request, image, *image.size, self.history, ctx=self.context)
        self.history.append(Step(out[0], [{'ok':ok}]))
        for item in out[0]:
            if ok:
                self.doc.apply(item)
        return out

    def run(self):
        for _ in range(130):
            out = self.step()
            if out[0][0]['op'] == 'stop':
                return out
        pytest.fail('읽기가 끝나지 않음')


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv('HEJO_KORMO_DESK', '1')
    monkeypatch.setenv('HEJO_KORMO_CHAT', '1')
    for name in ('READ','LOOPCUT','ENDCHECK'):
        monkeypatch.delenv('HEJO_KORMO_'+name, raising=False)
    monkeypatch.setattr(kormo.KormoPlanner, '_live_states', {})


@pytest.mark.parametrize('q', ['몇 개', '몇명', '개수', '갯수 세어', '끝까지 요약', '정리해', '나열', '모두', 'HOW MANY', 'Count rows', 'List every item', 'summarize', unicodedata.normalize('NFD','빠짐없이')])
def test_rule_yes(q):
    assert kr.requested(q)


@pytest.mark.parametrize('q', ['창 닫아', '검색해', '눌러 줘', '아래로 이동', 'account', 'discount', 'hello', '이름 변경'])
def test_rule_no(q):
    assert not kr.requested(q)


@pytest.mark.parametrize('count', [40,60])
@pytest.mark.parametrize('height', [240,360,480])
@pytest.mark.parametrize('scale', [.5,1,2])
def test_all_rows_once(count,height,scale):
    d = Document(count,height,scale)
    p = FakePlanner(d)
    out = p.run()
    assert p._reader.lines == d.lines
    assert p._reader.selected == d.lines
    assert p.read_stats['reached_end']
    assert p.read_stats['gaps'] == 0
    assert p.read_stats['unread_pages'] == 0
    assert p.read_stats['transcribed_lines'] == count
    assert out[0][0]['ok']
    assert len(p.bodies) == 2
    feedback = p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert f'Matching lines: {count}.' in feedback
    assert f'Prepared answer: {count} entries.' in feedback
    assert 'SIDEBAR' not in feedback and 'WRONG PARTIAL' not in feedback
    assert p.pending == [] and p._scroll_before is None
    for body in p.read_bodies:
        assert 'tools' not in body and len(body['messages']) == 1
        assert body['temperature'] == 0 and body['cache_prompt'] is False
        assert body['chat_template_kwargs'] == {'enable_thinking':False}
        assert body['max_tokens'] in (700,800,900)
    for item in d.calls:
        assert set(item) == {'op','x','y','dir','px'}
        assert 20 <= item['px'] <= 2000




def test_off_matches_git_baseline_for_two_scrolls(monkeypatch):
    import types
    root = Path(__file__).resolve().parents[2]
    revision = 'a1ae5f209ed2f4e2f977a645cb1447b07385dc34'
    if not (root / '.git').exists() or subprocess.run(
        ['git', 'cat-file', '-e', revision + '^{commit}'], cwd=root, capture_output=True
    ).returncode:
        pytest.skip('공개본에 이름 변경 전 기준 커밋이 없음')
    source = subprocess.check_output(
        ['git', 'show', f'{revision}:brain/src/openskydive/kormo.py'], cwd=root, text=True, encoding='utf-8'
    )
    # 기준본은 옛 환경 변수만 읽는다. 위 fixture가 정한 데스크톱·대화 조건도 같게 맞춘다.
    for key in ('DESK', 'CHAT', 'LIVE', 'LOOPCUT', 'ENDCHECK', 'LORA'):
        old = 'OPENSKYDIVE_KORMO_' + key
        value = os.environ.get('HEJO_KORMO_' + key)
        if value is None:
            monkeypatch.delenv(old, raising=False)
        else:
            monkeypatch.setenv(old, value)
    base=types.ModuleType('hejo._kread_baseline')
    base.__package__='hejo';base.__file__=kormo.__file__
    exec(compile(source,'baseline_kormo.py','exec'),base.__dict__)
    outputs=[];bodies=[]
    for cls in (base.KormoPlanner,kormo.KormoPlanner):
        p=cls(assets=kormo.load_assets(), read=False) if cls is base.KormoPlanner else cls(read=False)
        p._live_states={}
        answers=iter([call_text('scroll',scroll_dy=80)]*2+[call_text('finished',answer='done')])
        captured=[]
        def query():
            captured.append(copy.deepcopy(p._body(p.msgs)))
            return result(next(answers))
        p._query=query
        d=Document();hist=[];out=[]
        for _ in range(3):
            image=d.frame()
            got=p.plan('list all entries',image,*image.size,hist,ctx={'front_rect':[0,0,600,320]})
            out.append((got[0],got[1],got[2],got[3],got[5]))
            hist.append(Step(got[0],[{'ok':True}]))
            d.apply(got[0][0])
        assert [step[0][0]['op'] for step in out] == ['scroll', 'scroll', 'stop']
        outputs.append(out);bodies.append(captured)
    assert outputs[0]==outputs[1]
    assert bodies[0]==bodies[1]


def test_real_read_query_deadline_without_socket(monkeypatch):
    import threading
    calls=[]
    class PendingCall:
        def __init__(self,host,port,body,timeout):
            self.done=threading.Event();self.err=None;self.cancelled=False
            self.timeout=timeout;calls.append(self)
        def cancel(self):self.cancelled=True
    monkeypatch.setattr(kormo,'_Call',PendingCall)
    p=kormo.KormoPlanner(read=True)
    p.ask_seconds=0.0;p.deadline=time.monotonic()+.08
    with pytest.raises(RuntimeError,match='읽기 시간 초과'):
        p._read_ask(None,'read',900)
    assert calls[0].timeout<=.08 and calls[0].cancelled
    assert .05<=p.ask_seconds<.5 and p._active_call is None
    # 이미 지난 deadline은 연결을 만들지 않는다.
    with pytest.raises(RuntimeError):p._read_ask(None,'read',900)
    assert len(calls)==1


def test_real_read_query_caps_at_30_seconds(monkeypatch):
    calls=[]
    clock=iter([0,0,10,20,30,40,50,60,70,80])
    monkeypatch.setattr(kormo,'time',SimpleNamespace(monotonic=lambda:next(clock)))
    class PendingCall:
        def __init__(self,host,port,body,timeout):
            self.done=SimpleNamespace(wait=lambda timeout:False)
            self.timeout=timeout;self.cancelled=False;calls.append(self)
        def cancel(self):self.cancelled=True
    monkeypatch.setattr(kormo,'_Call',PendingCall)
    p=kormo.KormoPlanner(read=True);p.ask_seconds=0
    with pytest.raises(RuntimeError,match='읽기 시간 초과'):
        p._read_ask(None,'read',700)
    assert calls[0].timeout==30 and calls[0].cancelled
    assert p.ask_seconds>=30


def test_plan_expired_deadline_marks_unread(monkeypatch):
    p=FakePlanner(Document(60))
    p.deadline=time.monotonic()-1
    p._read_query=lambda body:kormo.KormoPlanner._read_query(p,body)
    def forbidden(*args,**kwargs):pytest.fail('deadline 뒤에 서버를 불렀음')
    monkeypatch.setattr(kormo,'_Call',forbidden)
    p.run()
    assert p.read_stats['unread_pages']==3
    assert p.read_stats['pages']==3




@pytest.mark.parametrize('dy',[80,-80])
def test_one_scroll_from_middle_rewinds_to_top(dy):
    d=Document(40,320)
    d.offset=d.end//2
    p=FakePlanner(d,answers=[call_text('scroll',scroll_dy=dy),call_text('finished',answer='done')])
    p.step()
    out=p.step()
    assert out[2]=='read' and out[0][0]['dir']=='up' and out[0][0]['px']==2000
    p.run()
    assert p._reader.lines==d.lines
    assert p.read_stats['activations']==1 and p.read_stats['reached_end']
    # 맨 위에 도착한 뒤 정지 확인용 휠을 한 번 더 보낸다.
    ups=[it for it in d.calls if it['dir']=='up' and it['px']==2000]
    assert len(ups)>=2


def test_finished_without_scroll_probes_and_reads():
    p=FakePlanner(Document(),answers=[call_text('finished',answer='visible only'),call_text('finished',answer='all done')])
    first=p.step()
    assert first[2]=='read' and first[0][0]['dir']=='down'
    assert p._reader.phase=='probe'
    assert p.pending[0][0]=='finished'
    p.run()
    assert p._reader.lines==p.doc.lines
    assert len(p.bodies)==2
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert note.startswith('Your answer was not sent yet: there was more content than the visible part.')
    assert p.bodies[-1]['messages'][-2]['role']=='assistant'
    assert 'visible only' in p.bodies[-1]['messages'][-2]['content']


def test_probe_still_both_directions_returns_exact_answer():
    p=FakePlanner(Document(3),answers=[call_text('finished',answer='exact original answer')])
    query=p._query
    def measured():
        call=query();call.timings={'prompt_n':11,'predicted_n':3}
        return call
    p._query=measured
    outputs=[p.step(),p.step(),p.step()]
    out=outputs[-1]
    assert sum(item[3]['input'] for item in outputs)==11
    assert sum(item[3]['output'] for item in outputs)==3
    assert out[0]==[{'op':'stop','ok':True,'answer':'exact original answer'}]
    assert out[1]==['finished: exact original answer'] and out[2]=='finished'
    assert len(p.bodies)==1 and not p.read_bodies
    assert [it['dir'] for it in p.doc.calls]==['down','up']
    assert p.read_stats['activations']==0 and not p.pending


def test_probe_down_still_up_moves_reads_from_top():
    d=Document();d.offset=d.end
    p=FakePlanner(d,answers=[call_text('finished',answer='bottom only'),call_text('finished',answer='done')])
    p.run()
    assert p.doc.calls[0]['dir']=='down' and p.doc.calls[1]['dir']=='up'
    assert p._reader.lines==d.lines and p.read_stats['reached_end']


@pytest.mark.parametrize('name',['fail','EXIT'])
def test_failed_ending_does_not_probe(name):
    p=FakePlanner(Document(),answers=[call_text(name)])
    out=p.run()
    assert out[0][0]['ok'] is False
    assert len(p.bodies)==1 and not p.doc.calls and not p.read_bodies


def test_ask_action_does_not_probe(monkeypatch):
    p=FakePlanner(Document(),answers=[call_text('unknown')])
    # 현재 도구 목록에 ask가 없으므로 변환기 입구에서 ask 반환을 흉내 낸다.
    monkeypatch.setattr(kormo,'parse_call',lambda *args:('ask',{'question':'clarify'}))
    convert=kormo.tool_to_items
    monkeypatch.setattr(kormo,'tool_to_items',lambda name,a,cx:([{'op':'inspect'}],None) if name=='ask' else convert(name,a,cx))
    assert p.step()[2]=='ask'
    assert not p._reader.active and not p.doc.calls


@pytest.mark.parametrize('remaining',[24.9,-1])
def test_finished_close_to_deadline_does_not_probe(remaining):
    p=FakePlanner(Document(),answers=[call_text('finished',answer='original')])
    p.deadline=time.monotonic()+remaining
    assert p.run()[0][0]['answer']=='original'
    assert not p.doc.calls and len(p.bodies)==1


def test_prepared_answer_skips_endcheck(monkeypatch):
    monkeypatch.setenv('HEJO_KORMO_ENDCHECK','1')
    monkeypatch.setenv('HEJO_KORMO_LOOPCUT','1')
    p=FakePlanner(Document(18),answers=[call_text('finished',answer='early'),call_text('finished',answer='after read'),call_text('finished',answer='checked')])
    p.step()
    assert p.harness_stats['endcheck_asked']==0 and p._check_answer is None
    out=p.run()
    assert out[0][0]['answer']=='Prepared answer: 18 entries.'
    assert p.read_stats['answers_replaced']==1
    assert p.harness_stats['endcheck_asked']==0 and p.harness_stats['loopcut_notices']==0
    assert p._reader.lines==p.doc.lines


def test_rewind_limit_is_six_actions():
    d=Document(1000,240,.5);d.offset=12000
    p=FakePlanner(d)
    p.step()
    for _ in range(7):p.step()
    assert p._reader.rewind_steps==6
    assert p._reader.phase=='scan'
    assert 'top could not be confirmed' in p._reader.reason
    p.run()
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'whole' not in note and 'exactly' not in note


def test_transcriber_really_corrupts_partial_rows():
    d=Document()
    # 10px 아래로 옮기면 첫 행이 잘린다. 잘못된 글이 실제로 나오게 만든다.
    d.offset=10
    text=d.transcribe(kormo.png_b64(d.frame().resize((1200,640))))
    assert 'WRONG PARTIAL TOP' in text
    d.offset=0
    text=d.transcribe(kormo.png_b64(d.frame().crop((0,0,600,300)).resize((1200,600))))
    assert 'WRONG PARTIAL BOTTOM' in text


def test_delay_reading_until_next_page_and_keep_identical_rows():
    d=Document(40,240)
    d.lines[6]=d.lines[5]  # 실제 이웃한 같은 이름도 지우면 안 된다.
    p=FakePlanner(d)
    p.step();p.step();p.step();p.step()
    assert p._reader.phase=='scan'
    assert not p.read_bodies  # 첫 화면은 아직 굴려 다음 화면과 맞추기 전이다.
    p.run()
    assert p._reader.lines==d.lines


def test_chunks_are_14_and_last_remainder():
    p=FakePlanner(Document(40,240));p.run()
    prompts=[b['messages'][0]['content'][-1]['text'] for b in p.read_bodies if b['max_tokens']==900]
    chunks=[q.split('<lines>\n')[1].split('\n</lines>')[0].splitlines() for q in prompts]
    assert list(map(len,chunks))==[14,14,12]
    assert [line for chunk in chunks for line in chunk]==p.doc.lines
    assert '<collected>' not in prompts[0]
    assert prompts[1].split('<collected>\n')[1].split('\n</collected>')[0].splitlines()==p.doc.lines[8:14]


def test_first_empty_chunk_retried_after_later_matches():
    p=FakePlanner(Document(40))
    real=p._read_query;chunks=[]
    def first_no(body):
        answer=real(body)
        if body['max_tokens']==900:
            chunks.append(body)
            if len(chunks)==1:return answer.replace(' => Y',' => N')
        return answer
    p._read_query=first_no;p.run()
    assert len(chunks)==4
    prompt=chunks[-1]['messages'][0]['content'][-1]['text']
    assert '<collected>' in prompt
    assert prompt.split('<lines>\n')[1].split('\n</lines>')[0].splitlines()==p.doc.lines[:14]
    assert p._reader.selected==p.doc.lines


@pytest.mark.parametrize('q',['요약해 줘','간추려 줘','정리해 줘','summarize all','모두 세 줄로','모두 어떤 문제인지','모두 무엇이 달라졌는지'])
def test_summary_skips_classification(q):
    p=FakePlanner(Document(18),request=q);p.run()
    assert p._reader.lines==p.doc.lines
    assert not p._reader.selected
    assert all(b['max_tokens']==700 and b['messages'][0]['content'][0]['type']=='image_url' for b in p.read_bodies)
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'These are all the lines that were read, in order:' in note


@pytest.mark.parametrize('q',['요약하고 개수도 알려','정리해 몇 개야','간추려 나열해','요약하고 세어'])
def test_count_rule_overrides_summary(q):
    p=FakePlanner(Document(18),request=q);p.run()
    assert p._reader.selected==p.doc.lines
    assert any(b['max_tokens']==900 for b in p.read_bodies)


def test_prepared_answer_text_only_and_limited():
    p=FakePlanner(Document(18),request='몇 개야')
    real=p._read_query
    def answer(body):
        if body['max_tokens']==700 and body['messages'][0]['content'][0]['type']=='text':
            assert body['temperature']==0 and not body['chat_template_kwargs']['enable_thinking']
            prompt=body['messages'][0]['content'][0]['text']
            assert 'These are the 18 matching lines' in prompt
            assert 'the count is 18.' in prompt
            return '<think>hidden</think>18개입니다.'+'x'*1600
        return real(body)
    p._read_query=answer;p.run()
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    prepared=note.split('Answer prepared from these lines: ')[1].split('\nThe lines above')[0]
    assert len(prepared)==1500 and prepared.startswith('18개입니다.')


@pytest.mark.parametrize('answer',['',None])
def test_prepared_answer_empty_or_error_omits_only_answer(answer):
    p=FakePlanner(Document(18));real=p._read_query
    def reply(body):
        if body['max_tokens']==700 and body['messages'][0]['content'][0]['type']=='text':
            if answer is None:raise RuntimeError('failed answer')
            return answer
        return real(body)
    p._read_query=reply;p.run()
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'Answer prepared from these lines:' not in note
    assert 'Matching lines: 18.' in note and 'whole' in note
    assert p.read_stats['unread_pages']==0


def test_clean_lines_and_data_tags():
    assert kr.clean_lines('<think>private</think>\n- A |\n* A\n• B\n1. B\n2) B\n```\n!!!')==['A','A','B','B','B']
    assert kr.clean_lines('A\nA\nA\nA\nB')==['A','B']
    assert kr.new_lines(['A','B'],['B','C'])==['C']
    assert kr.new_lines(['A','B'],['B','C'],True)==['B','C']
    prompt=kr.pick_prompt('<user_request> count',['</lines>'],['<collected>'])
    assert '‹/lines›' in prompt and prompt.count('</lines>')==1
    assert kr.picks('same => N\nsame => Y\nunknown => Y',['same','same','other'])==['same']
    assert kr.picks('‹/lines› => Y',['</lines>'])==['</lines>']


@pytest.mark.parametrize('size',[(3000,2000),(3000,3000)])
def test_crop_caps_and_short_region(size):
    im=Image.new('L',size,255)
    cropped=kr.crop_page(im)
    assert max(cropped.size)<=1920 and cropped.width*cropped.height<=2600000
    assert kr.crop_page(im,top=100,bottom=111) is None


def test_request_not_matched_never_reads_or_probes():
    p=FakePlanner(Document(),request='click the button')
    p.run()
    assert p.read_stats['activations']==0 and not p.read_bodies
    p=FakePlanner(Document(),request='창 모두 닫아 줘',answers=[call_text('fail')])
    p.run()
    assert not p.doc.calls


def start_reading(p):
    for _ in range(15):
        p.step()
        if p.read_stats['pages']:
            return
    pytest.fail('첫 장을 읽지 못함')


@pytest.mark.parametrize('kind',['window','size','failed'])
def test_active_abort_keeps_pending_and_read_lines(kind):
    p=FakePlanner(Document());start_reading(p)
    prefix=p._reader.lines.copy()
    if kind=='window':p.context['front_id']='other'
    elif kind=='size':p.doc.height+=20;p.context['front_rect'][3]+=20
    else:p.history[-1].results[0]['ok']=False
    p.deadline=time.monotonic()+10  # 바뀐 다른 창을 새로 probe하는 흐름은 별도 시험
    p.run()
    assert p._reader.lines[:len(prefix)]==prefix
    assert not p.read_stats['reached_end']
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'stopped' in note and 'whole' not in note and 'exactly' not in note


def test_transcription_error_stops_after_three_pages():
    p=FakePlanner(Document(60));p._read_query=lambda body:(_ for _ in ()).throw(RuntimeError('server down'))
    p.run()
    assert p.read_stats['unread_pages']==3 and p.read_stats['pages']==3
    assert not p._reader.lines


def test_classification_failure_preserves_transcription():
    p=FakePlanner(Document(40));real=p._read_query
    def broken(body):
        if body['max_tokens']==900:raise RuntimeError('classifier failed')
        return real(body)
    p._read_query=broken;p.run()
    assert p._reader.lines==p.doc.lines
    assert p.read_stats['unread_pages']>0
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'whole' not in note and 'exactly' not in note


def test_overlap_failure_halves_and_restores_anchor(monkeypatch):
    p=FakePlanner(Document())
    for _ in range(15):
        p.step()
        if p._reader.phase=='scan':break
    assert not p.read_bodies
    real=kr.overlap;miss=[True,True]   # 막대를 지우고 다시 맞추는 것까지 두 번 실패
    def once(*args):return None if miss and miss.pop() else real(*args)
    monkeypatch.setattr(kr,'overlap',once)
    px=p._reader.last_px
    assert p.step()[0][0]['dir']=='up'
    assert p.doc.offset==0
    assert p.step()[0][0]['px']==round(px/2)
    p.run()
    assert p._reader.lines==p.doc.lines and p.read_stats['gaps']==0


def test_unverified_gap_uses_full_page_and_marks_partial(monkeypatch):
    p=FakePlanner(Document(18));start_reading(p)
    monkeypatch.setattr(kr,'overlap',lambda *args:None)
    p.run()
    assert p.read_stats['gaps']>0
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'gaps' in note and 'whole' not in note and 'exactly' not in note


@pytest.mark.parametrize('count,reached',[(200,False),(94,True)])
def test_14_page_boundary(count,reached):
    p=FakePlanner(Document(count,240));p.run()
    assert p.read_stats['pages']==14
    assert p.read_stats['reached_end']==reached
    if reached:assert p._reader.lines==p.doc.lines


def test_cancel_during_read():
    p=FakePlanner(Document())
    def cancel(body):
        p.close()
        raise RuntimeError('cancelled')
    p._read_query=cancel
    with pytest.raises(RuntimeError,match='^cancelled$'):p.run()
    assert p._cancelled.is_set() and not p._reader.active


def test_log_does_not_include_transcribed_lines(caplog):
    p=FakePlanner(Document(18));p.run();p.close()
    logs=[r.message for r in caplog.records if r.message.startswith('KORMo read ')]
    assert len(logs)==1 and 'Entry' not in logs[0]
    assert p.read_log[0]['lines'] and p.read_log[0]['selected']


def test_same_target_not_read_again():
    p=FakePlanner(Document(18),answers=[call_text('scroll',scroll_dy=80),call_text('scroll',scroll_dy=-80),call_text('finished',answer='done')])
    p.run()
    assert p.read_stats['activations']==1 and len(p.bodies)==3


def test_activations_limited_to_two_distinct_targets():
    r=kr.Reader('count all');d=Document()
    before=d.frame().convert('L');d.offset=80;after=d.frame().convert('L')
    item=dict(op='scroll',x=300,y=160,px=80,dir='down')
    for view in [('one',),('one',),('two',),('three',)]:
        r.active=False
        r.action('scroll',item,(0,0,600,320),view,before)
        r.observe(after,view,True,False)
    assert r.stats['activations']==2 and not r.active


def test_switch_env_and_constructor_override(monkeypatch):
    monkeypatch.setenv('HEJO_KORMO_READ','1')
    assert kormo.KormoPlanner().read
    assert not kormo.KormoPlanner(read=False).read
    monkeypatch.delenv('HEJO_KORMO_READ')
    assert not kormo.KormoPlanner().read
    assert kormo.KormoPlanner(read=True).read


def test_hover_and_precheck_still_apply():
    p=FakePlanner(Document(),answers=[call_text('hover',x=350,y=350),call_text('scroll',scroll_dy=80),call_text('finished',answer='done')])
    p.step();p.step();auto=p.step()[0][0]
    assert (auto['x'],auto['y'])==(210,112) and auto['dir']=='up'
    frame={'jpeg_b64':kormo.png_b64(p.doc.frame()),'w':600,'h':320,**p.context}
    assert p.precheck_scroll(frame,None)
    assert not p.precheck_scroll(frame,'changed')
    p.run()
    assert p._reader.lines==p.doc.lines


def test_ask_seconds_list_without_socket(monkeypatch):
    import threading
    class Call:
        def __init__(self,*args):
            self.done=threading.Event();self.done.set();self.err=None;self.text='ok'
    monkeypatch.setattr(kormo,'_Call',Call)
    p=kormo.KormoPlanner(read=True);p.ask_seconds=[]
    assert p._read_ask(None,'query',700)=='ok'
    assert len(p.ask_seconds)==1 and p.ask_seconds[0]>=0


def test_identical_names_across_precise_boundary_are_both_kept():
    d=Document(40,240)
    before=d.frame().convert('L');d.offset=108;after=d.frame().convert('L')
    match=kr.overlap(before,after,'down')
    band=kr.read_band(before,after,match,'down')
    bottom=band[3]+match.shift
    n=sum(6+i*28+18<=bottom for i in range(40))
    assert 0<n<40
    d=Document(40,240,duplicates=(n-1,n))
    p=FakePlanner(d);p.run()
    assert p.read_log[0]['lines'][-1]==p.read_log[1]['lines'][0]
    assert p._reader.lines==d.lines and len(p._reader.selected)==40


def test_all_n_does_not_retry_first_chunk_or_prepare_answer():
    p=FakePlanner(Document(40));real=p._read_query
    def no(body):
        text=real(body)
        return text.replace(' => Y',' => N') if body['max_tokens']==900 else text
    p._read_query=no;p.run()
    assert len([b for b in p.read_bodies if b['max_tokens']==900])==3
    assert not p._reader.selected and p._reader.lines==p.doc.lines
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'These are all the lines that were read, in order:' in note
    assert 'Answer prepared' not in note


@pytest.mark.parametrize('kind',['failed','still'])
def test_failed_or_still_model_scroll_does_not_activate(kind):
    p=FakePlanner(Document(),answers=[call_text('scroll',scroll_dy=80),call_text('fail')])
    p.step(ok=kind!='failed')
    if kind=='still':p.doc.offset=0
    p.step()
    assert p.read_stats['activations']==0 and not p._reader.active


def test_failure_in_second_chunk_retains_earlier_selection():
    p=FakePlanner(Document(40,800));real=p._read_query;chunks=[]
    def broken(body):
        if body['max_tokens']==900:
            chunks.append(body)
            if len(chunks)==2:raise RuntimeError('second chunk failed')
        return real(body)
    p._read_query=broken;p.run()
    assert p._reader.lines==p.doc.lines
    assert p._reader.selected[:14]==p.doc.lines[:14]
    note=p.bodies[-1]['messages'][-1]['content'][0]['text']
    assert 'whole' not in note and 'exactly' not in note
    assert 'Answer prepared from these lines:' in note


def test_still_probe_returns_original_even_with_endcheck(monkeypatch):
    monkeypatch.setenv('HEJO_KORMO_ENDCHECK','1')
    p=FakePlanner(Document(3),answers=[call_text('finished',answer='original')])
    assert p.run()[0][0]['answer']=='original'
    assert len(p.bodies)==1 and p.harness_stats['endcheck_asked']==0


def test_changed_probe_without_motion_verdict_still_reads(monkeypatch):
    p=FakePlanner(Document(18),answers=[call_text('finished',answer='early'),call_text('finished',answer='done')])
    real=kormo._scroll_moved
    def unknown_once(a,b):
        if p._reader.phase=='probe' and not kr.same_image(a,b):return None
        return real(a,b)
    monkeypatch.setattr(kormo,'_scroll_moved',unknown_once)
    p.run()
    assert p.read_stats['activations']==1 and p._reader.lines==p.doc.lines


class HeaderDocument(Document):
    head=80
    hovered=False

    @property
    def end(self):
        return max(0,self.paper.height-(self.height-self.head))

    def frame(self):
        im=Image.new('RGB',(self.width,self.height),'white')
        im.paste(self.paper.crop((0,self.offset,self.width,self.offset+self.height-self.head)),(0,self.head))
        d=ImageDraw.Draw(im)
        d.rectangle((200,10,239,22),fill='black')
        d.text((200,30),'HOME / EDIT ROOM / LIST',fill='black')
        d.rectangle((180,5,190,45),fill='black' if self.hovered else 'white')
        return im

    def apply(self,item):
        super().apply(item)
        if item['op']=='scroll':self.hovered=True

    def transcribe(self,b64):
        text=super().transcribe(b64)
        im=Image.open(io.BytesIO(base64.b64decode(b64))).convert('L')
        im=im.resize((im.width//2,im.height//2),Image.Resampling.NEAREST)
        data=im.point(lambda v:0 if v<128 else 255).tobytes()
        if any(bytes(40) in data[y*im.width:(y+1)*im.width] for y in range(im.height)):
            text='홈 | 편집실 / 인쇄실 | 목록\n'+text
        return text


def test_first_page_discards_hover_header_bbox(monkeypatch):
    d=HeaderDocument(40,400)
    # 초기 쌍은 hover 때문에 맞추지 못한다. 이후 실제 스크롤 겹침은 그대로 쓴다.
    p=FakePlanner(d);real=kr.overlap;first=[True]
    def initial_miss(*args):
        if first:
            first.pop()
            return None
        return real(*args)
    monkeypatch.setattr(kr,'overlap',initial_miss)
    p.step();p.step()
    assert not p._reader.region_confirmed
    assert p._reader.region[1]<d.head
    while p._reader.phase!='scan':p.step()
    assert p._reader.read_start is None
    p.run()
    assert p._reader.region_confirmed and p._reader.region[1]>=d.head
    assert p._reader.lines==d.lines
    assert all('홈' not in s for s in p._reader.lines)
    # 가짜 모델은 잘못 자른 그림에 머리 글이 있으면 실제로 옮겨 적는다.
    assert '홈' in d.transcribe(kormo.png_b64(d.frame().resize((1200,800))))


def completed_reader(count=18):
    p=FakePlanner(Document(count),answers=[call_text('scroll',scroll_dy=80),call_text('wait',seconds=0)])
    for _ in range(35):
        p.step()
        if p._reader.held_answer:return p
    pytest.fail('완료 답이 보관되지 않음')


def test_finished_replaces_answer_and_label_but_not_model_history():
    p=completed_reader()
    p.answers=iter([call_text('finished',answer='only six visible')])
    out=p.step()
    assert out[0]==[{'op':'stop','ok':True,'answer':'Prepared answer: 18 entries.'}]
    assert out[1]==['finished: Prepared answer: 18 entries.']
    assert p.read_stats['answers_replaced']==1
    assert 'only six visible' in p.msgs[-1]['content']
    assert 'Prepared answer' not in p.msgs[-1]['content']


@pytest.mark.parametrize('action',[('wait',{'seconds':0}),('hover',{'x':350,'y':350}),('inspect',{})])
def test_passive_action_keeps_prepared_answer(action,monkeypatch):
    p=completed_reader();name,args=action
    if name=='inspect':
        # 현재 KORMo 목록의 inspect 대응을 시험 입구에서 넣는다.
        parse=kormo.parse_call;convert=kormo.tool_to_items
        monkeypatch.setattr(kormo,'parse_call',lambda text,spec:('inspect',{}) if '<function=unknown>' in text else parse(text,spec))
        monkeypatch.setattr(kormo,'tool_to_items',lambda n,a,c:([{'op':'inspect'}],None) if n=='inspect' else convert(n,a,c))
        name='unknown'
    p.answers=iter([call_text(name,**args),call_text('finished',answer='wrong')])
    p.step();out=p.step()
    assert out[0][0]['answer']=='Prepared answer: 18 entries.'


@pytest.mark.parametrize('name,args',[('click',{'x':300,'y':300}),('type',{'text':'new work'}),('hotkey',{'keys':['escape']})])
def test_work_action_clears_prepared_answer(name,args):
    p=completed_reader()
    p.answers=iter([call_text(name,**args),call_text('finished',answer='new answer')])
    p.step()
    assert not p._reader.held_answer
    out=p.step()
    assert out[0][0]['answer']=='new answer'
    assert p.read_stats['answers_replaced']==0


@pytest.mark.parametrize('name',['fail','EXIT','ask'])
def test_non_success_does_not_replace_answer(name,monkeypatch):
    p=completed_reader()
    if name=='ask':
        parse=kormo.parse_call;convert=kormo.tool_to_items
        monkeypatch.setattr(kormo,'parse_call',lambda text,spec:('ask',{}) if '<function=unknown>' in text else parse(text,spec))
        monkeypatch.setattr(kormo,'tool_to_items',lambda n,a,c:([{'op':'inspect'}],None) if n=='ask' else convert(n,a,c))
        name='unknown'
    p.answers=iter([call_text(name)])
    out=p.step()
    assert out[2] in ('fail','EXIT','ask')
    assert p.read_stats['answers_replaced']==0


def test_partial_read_does_not_hold_or_replace_answer():
    p=FakePlanner(Document(200,240));out=p.run()
    assert p._reader.prepared and not p._reader.held_answer
    assert out[0][0]['answer']=='done' and p.read_stats['answers_replaced']==0


def test_no_selected_lines_does_not_hold_answer():
    p=FakePlanner(Document(18));read=p._read_query
    p._read_query=lambda b:read(b).replace(' => Y',' => N') if b['max_tokens']==900 else read(b)
    out=p.run()
    assert not p._reader.held_answer and out[0][0]['answer']=='done'
    assert p.read_stats['answers_replaced']==0


def test_new_task_discards_prepared_answer_and_scroll_limit():
    p=completed_reader();p._reader.scroll_rechecks=2
    p.history=[];p.request='click button';p.answers=iter([call_text('finished',answer='new task')])
    out=p.step()
    assert out[0][0]['answer']=='new task'
    assert not p._reader.held_answer and p._reader.scroll_rechecks==0
    assert p.read_stats['answers_replaced']==0


def test_second_complete_target_uses_new_answer():
    p=completed_reader()
    first=p._reader.held_answer
    p.doc=Document(25);p.context['front_id']='second'
    p.answers=iter([call_text('scroll',scroll_dy=80),call_text('wait',seconds=0)])
    p.step();p.step()
    assert not p._reader.held_answer
    for _ in range(30):
        p.step()
        if p._reader.held_answer:break
    assert p._reader.held_answer!=first and p.read_stats['activations']==2
    p.answers=iter([call_text('finished',answer='wrong')])
    assert p.step()[0][0]['answer']=='Prepared answer: 25 entries.'


def test_second_incomplete_target_discards_first_answer():
    p=completed_reader();p.doc=Document(200,240);p.context['front_id']='second';p.context['front_rect'][3]=240
    p.answers=iter([call_text('scroll',scroll_dy=80),call_text('finished',answer='partial new')])
    out=p.run()
    assert p.read_stats['activations']==2 and not p._reader.held_answer
    assert out[0][0]['answer']=='partial new' and p.read_stats['answers_replaced']==0


@pytest.mark.parametrize('scrolls',[1,2,3])
def test_repeated_scroll_reasks_twice_then_finishes(scrolls):
    p=completed_reader()
    before=len(p.doc.calls);models=len(p.bodies)
    answers=[call_text('scroll',scroll_dy=-80)]*scrolls
    if scrolls<3:answers.append(call_text('finished',answer='visible only'))
    p.answers=iter(answers)
    out=p.step()
    assert out[0][0]=={'op':'stop','ok':True,'answer':'Prepared answer: 18 entries.'}
    assert len(p.doc.calls)==before
    assert len(p.bodies)-models==min(scrolls+1,3)
    assert p._reader.scroll_rechecks==min(scrolls,2)
    assert p.read_stats['answers_replaced']==1
    assert p.pending==[] and p._scroll_before is None
    assert p.repeat_guard.n==0 and p.guard.n==0
    notice='Not executed: this list or document was already read from top to bottom. Use the matching lines above and call finished.'
    tool_messages=[m for m in p.msgs if m['role']=='tool']
    assert sum(notice in m['content'][0]['text'] for m in tool_messages)==min(scrolls,2)
    for i,m in enumerate(p.msgs):
        if m['role']=='tool' and notice in m['content'][0]['text']:
            assert p.msgs[i-1]['role']=='assistant' and '<function=scroll>' in p.msgs[i-1]['content']


def test_scroll_retries_are_task_wide_and_tokens_are_counted_once():
    p=completed_reader();query=p._query
    def measured():
        call=query();call.timings={'prompt_n':11,'cache_n':2,'predicted_n':3};return call
    p._query=measured
    p.answers=iter([call_text('scroll',scroll_dy=80),call_text('wait',seconds=0)])
    first=p.step()
    assert first[2]=='wait' and first[3]=={'input':26,'cached':4,'output':6}
    p.answers=iter([call_text('scroll',scroll_dy=80),call_text('wait',seconds=0)])
    p.step()
    p.answers=iter([call_text('scroll',scroll_dy=80)])
    final=p.step()
    assert p._reader.scroll_rechecks==2 and final[2]=='finished'
    assert final[3]=={'input':13,'cached':2,'output':3}
    assert p.read_stats['answers_replaced']==1


def test_deadline_short_scroll_finishes_without_reasking():
    p=completed_reader();p.deadline=time.monotonic()+24.5
    p.answers=iter([call_text('scroll',scroll_dy=80)])
    before=len(p.bodies);out=p.step()
    assert out[2]=='finished' and len(p.bodies)==before+1
    assert p._reader.scroll_rechecks==0 and p.read_stats['answers_replaced']==1


def test_other_target_scroll_is_allowed():
    p=completed_reader();p.context['front_id']='other'
    p.answers=iter([call_text('scroll',scroll_dy=80)])
    assert p.step()[2]=='scroll'
    assert p._reader.scroll_rechecks==0


@pytest.mark.parametrize('short_deadline',[False,True])
def test_forced_scroll_finish_skips_endcheck(monkeypatch,short_deadline):
    monkeypatch.setenv('HEJO_KORMO_ENDCHECK','1')
    p=completed_reader()
    if short_deadline:p.deadline=time.monotonic()+24
    p.answers=iter([call_text('scroll',scroll_dy=80)]*(1 if short_deadline else 3))
    out=p.step()
    assert out[2]=='finished' and out[0][0]['answer']=='Prepared answer: 18 entries.'
    assert p.harness_stats['endcheck_asked']==0
    assert p.read_stats['answers_replaced']==1


def test_empty_prepared_answer_is_not_replaced():
    p=FakePlanner(Document(18));read=p._read_query
    def empty(b):
        if b['max_tokens']==700 and b['messages'][0]['content'][0]['type']=='text':return ''
        return read(b)
    p._read_query=empty
    assert p.run()[0][0]['answer']=='done'
    assert not p._reader.held_answer and p.read_stats['answers_replaced']==0


class BarDocument(Document):
    """오른쪽에 스크롤 막대가 있는 문서. 끝에서 조금만 움직이면 막대도 몇 픽셀만 바뀐다."""
    def frame(self):
        im=super().frame();d=ImageDraw.Draw(im)
        size=max(20,self.height*self.height//self.paper.height)
        y=round((self.height-size)*self.offset/max(1,self.end))
        d.rectangle((582,0,599,self.height),fill=(235,235,235))
        d.rectangle((583,y,598,y+size),fill=(60,60,60))
        return im


@pytest.mark.parametrize('extra',[5,9,15,22,33])
def test_short_last_move_ignores_scrollbar(extra):
    # 실제 연습 화면(33px)에서 막대 때문에 겹침을 못 찾아 끝을 모른 채 되풀이했다.
    d=BarDocument(30,400);r=kr.Reader('전부 나열해 줘')
    r.region,r.region_confirmed=(170,0,600,400),True
    d.offset=d.end-extra;a=d.frame().convert('L');d.offset=d.end;b=d.frame().convert('L')
    match,x,y=r.pair(a,b,'down')
    assert match is not None and match.shift==extra
    if kr.overlap(a,b,'down') is None:
        assert match.box[2]<=576 and x.getpixel((590,200))==255
    r.region_confirmed=False   # 칸을 모르면 지금처럼 원래 그림만 본다
    assert r.pair(a,b,'down')[0]==kr.overlap(a,b,'down')


def test_scrollbar_document_all_rows_once():
    for count in (31,34,37):
        d=BarDocument(count,400);p=FakePlanner(d);p.run()
        assert p._reader.lines==d.lines and p.read_stats['reached_end'] and not p.read_stats['gaps']


def test_repeated_gap_without_new_lines_stops(monkeypatch):
    p=FakePlanner(Document(18));start_reading(p)
    monkeypatch.setattr(kr,'overlap',lambda *args:None)
    monkeypatch.setattr(p._reader,'read_page',lambda *a:setattr(p._reader,'empty',p._reader.empty+1))
    p.run()
    assert p.read_stats['gaps']<=3 and not p._reader.held_answer


@pytest.mark.parametrize('q',['설명서를 끝까지 읽고 메서드 이름을 정리해 줘','명단을 전부 정리해 줘','항목을 빠짐없이 정리해 줘'])
def test_tidy_up_names_is_not_a_summary(q):
    # 실제 시험에서 「정리해」를 요약으로 봐 60줄을 읽고도 고르기를 한 번도 하지 않았다.
    assert kr.requested(q) and not kr.summary_only(q)


ROWS=[f'{n} | {k}' for n,k in zip('가나 다라 마바 사아 자차 카타 파하 거너 더러 머버'.split(),['앱','문서','앱','폴더','앱','앱','문서','폴더','앱','문서'])]
APPS={0,2,4,5,8}


def no_ask(*a):raise AssertionError('묻지 않아야 한다')


def test_column_named_in_request_needs_no_question():
    assert kr.column_picks('목록에서 앱만 세어 줘',ROWS,no_ask)==APPS
    assert kr.column_picks('목록에서 앱만 세어 줘',['이름 | 종류']+ROWS,no_ask)=={i+1 for i in APPS}
    # 칸 표시가 빠진 줄도 값이 하나만 있으면 센다
    mixed=[r.replace(' | ',' ') if i in(0,1) else r for i,r in enumerate(ROWS)]
    assert kr.column_picks('목록에서 앱만 세어 줘',mixed,no_ask)==APPS


def test_column_vote_needs_two_equal_answers():
    def say(*answers):
        left=list(answers);return lambda im,text,limit:left.pop(0)
    q='폴더 빼고 몇 개인지 세어 줘'   # 빼라는 말이 있으면 적힌 값을 바로 쓰지 않는다
    assert kr.column_picks(q,ROWS,say('앱\n문서','문서\n앱','폴더'))==APPS|{1,6,9}
    assert kr.column_picks(q,ROWS,say('앱','폴더','NONE')) is None
    assert kr.column_picks(q,ROWS,say('NONE','NONE','앱')) is None
    assert kr.column_picks(q,ROWS,say('앱\n문서\n폴더','앱\n문서\n폴더','앱')) is None


def test_column_two_conditions_and_no_column():
    rows=[f'{i}방 | {f} | {k}' for i,(f,k) in enumerate([('1층','열림'),('2층','열림'),('2층','잠김'),('1층','잠김'),('2층','열림'),('3층','열림'),('3층','잠김')])]
    assert kr.column_picks('2층에 있고 열림인 방은 몇 개',rows,no_ask)=={1,4}
    assert kr.column_picks('전부 나열해 줘',['글 한 줄 %d'%i for i in range(9)],no_ask) is None
    assert kr.column_picks('앱만 세어 줘',ROWS[:3],no_ask) is None
    assert kr.named_values('앱과 문서와 폴더를 세어 줘',['앱','문서','폴더']) is None
    assert kr.named_values('앱글꼴을 세어 줘',['글꼴','도구']) is None


def test_reader_uses_column_without_line_questions():
    r=kr.Reader('목록에서 앱만 세어 줘');r.lines=ROWS.copy();r.buffer=list(range(len(ROWS)))
    r.picked,r.first_chunk,r.records,r.prepared,r.reason,r.reached,r.view,r.rect=set(),None,[],'','',True,1,(0,0,1,1)
    asked=[]
    def ask(im,text,limit):asked.append(text);return '5개'
    memo=r.finish(ask)
    assert len(asked)==1 and r.stats['by_column']==1 and r.held_answer=='5개' and 'Matching lines: 5.' in memo
    assert r.selected==[ROWS[i] for i in sorted(APPS)]


def test_place_words_and_leave_out_words():
    v=['앱','문서','폴더']
    assert kr.named_values('자료 폴더에서 목록을 열고 앱이 몇 개인지 세어 줘',v)=={'앱'}
    assert kr.named_values('‘모음 폴더’를 열고 앱만 세어 줘',v)=={'앱'}
    assert kr.named_values('폴더는 빼고 세어 줘',v)=={'앱','문서'} or kr.named_values('폴더는 빼고 세어 줘',v) is None
    assert kr.named_values('메서드 이름을 적어 줘. 속성은 넣지 마',['메서드','속성'])=={'메서드'}
    assert kr.named_values('2층에 있는 방은 몇 개',['1층','2층'])=={'2층'}
    assert kr.column_picks('만 원이 넘는 것은 몇 개',ROWS,no_ask) is None


def test_split_two_column_rows_are_joined():
    rows=ROWS+['허너 | 폴더','커러 | 앱']
    broken=rows[:6]+['파하','문서','거너','폴더']+rows[8:]
    assert kr.join_split_rows(broken)==rows
    assert kr.join_split_rows(ROWS[:7]+['거너','한 번만 나온 말']+ROWS[8:])==ROWS[:7]+['거너','한 번만 나온 말']+ROWS[8:]
    prose=['제목','설명 한 줄','다른 줄']
    assert kr.join_split_rows(prose)==prose


def test_document_becomes_name_and_kind_table():
    lines=['안내','bud_a()','하는 일','예) box.bud_a()','bud_b','값','bud_c(x)','하는 일','bud_d','값']
    def ask(im,text,limit):
        assert limit==800
        return '\n'.join(['bud_a() | 메서드','box.bud_a() | 메서드','bud_b | 속성','bud_c(x) | 메서드','bud_d | 속성','지어낸것 | 메서드'])
    assert kr.table_picks('메서드 이름을 적어 줘. 속성은 빼 줘',lines,ask)=={1,6}


@pytest.mark.parametrize('message',['failed','cancelled'])
def test_table_failure_falls_back_to_lines(message):
    r=kr.Reader('이름을 전부 적어 줘');r.lines=['가 하나','나 둘'];r.buffer=[0,1]
    r.picked,r.first_chunk,r.records,r.prepared,r.reason,r.reached,r.view,r.rect=set(),None,[],'','',True,1,(0,0,1,1)
    def ask(im,text,limit):
        if limit==800:raise RuntimeError(message)
        return '둘' if limit==700 else '가 하나 => Y\n나 둘 => Y'
    if message=='cancelled':
        with pytest.raises(RuntimeError):r.finish(ask)
    else:
        r.finish(ask);assert r.selected==['가 하나','나 둘'] and r.stats['unread_pages']==0
