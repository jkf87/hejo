"""S1: 실제 _Call과 가짜 HTTP 스트림. 소켓을 열 수 있는 작업반장 셸에서 실행한다."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

from hejo.kormo import KormoPlanner


@pytest.fixture
def http_read():
    state = dict(status=200, delay=0, requests=[], started=threading.Event(), stop=threading.Event())

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state['requests'].append((self.path,body))
            self.send_response(state['status'])
            self.send_header('Content-Type','text/event-stream')
            self.end_headers()
            state['started'].set()
            if state['status'] != 200:
                return
            try:
                for chunk in ['first row\n','second row']:
                    if state['stop'].wait(state['delay']):
                        return
                    event={'choices':[{'delta':{'content':chunk}}]}
                    self.wfile.write(('data: '+json.dumps(event)+'\n\n').encode())
                    self.wfile.flush()
                self.wfile.write(b'data: [DONE]\n\n')
                self.wfile.flush()
            except OSError:
                pass

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    planner=KormoPlanner(read=True,base_url=f'http://127.0.0.1:{server.server_port}/v1')
    planner.ask_seconds=0.0
    try:
        yield planner,state
    finally:
        state['stop'].set()
        planner.close()
        server.shutdown()
        server.server_close()
        thread.join(1)


def test_read_real_call_stream_and_body(http_read):
    p,s=http_read
    assert p._read_ask(Image.new('RGB',(30,40),'white'),'copy',700)=='first row\nsecond row'
    path,body=s['requests'][0]
    assert path=='/v1/chat/completions'
    assert 'tools' not in body
    assert body['stream'] and body['cache_prompt'] is False
    assert body['max_tokens']==700 and body['temperature']==0
    assert body['chat_template_kwargs']=={'enable_thinking':False}
    assert len(body['messages'])==1
    assert p.msgs==[] and p.ask_seconds>0
    assert p._active_call is None


def test_read_http_server_error(http_read):
    p,s=http_read;s['status']=503
    with pytest.raises(RuntimeError,match='읽기 서버 오류'):
        p._read_ask(None,'choose',900)
    assert p._active_call is None and p.ask_seconds>0


def test_read_http_deadline(http_read):
    p,s=http_read;s['delay']=1
    p.deadline=time.monotonic()+.15
    start=time.monotonic()
    with pytest.raises(RuntimeError):p._read_ask(None,'choose',900)
    assert time.monotonic()-start<.7
    assert p.ask_seconds>0 and p._active_call is None


def test_read_http_cancellation(http_read):
    p,s=http_read;s['delay']=2
    errors=[]
    def run():
        try:p._read_ask(None,'choose',900)
        except RuntimeError as e:errors.append(str(e))
    thread=threading.Thread(target=run,daemon=True)
    thread.start()
    assert s['started'].wait(2)
    start=time.monotonic();p.close();thread.join(.7)
    assert not thread.is_alive()
    assert errors==['cancelled']
    assert time.monotonic()-start<.7
    assert p._active_call is None


def test_read_http_default_timeout_is_30(http_read,monkeypatch):
    from hejo import kormo
    p,s=http_read
    calls=[]
    real=kormo._Call
    def tracked(host,port,body,timeout):
        calls.append(timeout)
        return real(host,port,body,timeout)
    monkeypatch.setattr(kormo,'_Call',tracked)
    assert p._read_ask(None,'copy',700)=='first row\nsecond row'
    assert calls==[30]


def test_read_ask_seconds_list(http_read):
    """시험 도구(TimedPlanner)의 ask_seconds는 숫자가 아니라 목록이다."""
    p,_=http_read
    p.ask_seconds=[]
    p._read_ask(Image.new('RGB',(30,40),'white'),'copy',700)
    assert len(p.ask_seconds)==1 and p.ask_seconds[0]>=0
