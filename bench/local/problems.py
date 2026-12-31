"""W6 문제집: 허락된 실행 4개(글쓰기·계산 2·웹 검색)의 저장 그림만 쓴다. 상자는 그림을 직접 보고 정했다(프레임 픽셀).

python3 problems.py > problems.json
"""
import json, pathlib

RUNS = pathlib.Path.home() / "hejo/runs"
TXT, AC, CALC, WEB = "20261227-110421-c833", "20261227-110459-6c4b", "20261227-110514-9a44", "20261227-110540-f615"
ALLOWED = {TXT, AC, CALC, WEB}

def F(run, seq):
    assert run in ALLOWED
    return str(RUNS / run / "frames" / f"{seq:05d}.jpg")

def plans(run):
    out = []
    for l in open(RUNS / run / "events.jsonl"):
        e = json.loads(l)
        if e["type"] == "plan":
            out.append(e)
    return out

def hist_from(run, upto_call):
    return [{"items": p["items"], "results": [{"ok": True}] * len(p["items"])} for p in plans(run)[:upto_call - 1]]

def summary(run):
    return json.load(open(RUNS / run / "summary.json"))

# 자주 쓰는 상자 (x0,y0,x1,y1)
B = {
    "new_doc": [393, 320, 445, 337],          # 열기 창 '새로운 문서'
    "cancel": [673, 321, 709, 337],           # 열기 창 '취소'
    "downloads": [298, 322, 358, 337],        # 열기 창 사이드바 Downloads
    "xlsx_row": [393, 197, 766, 209],         # 가상_생활기록부_검수_템플릿.xlsx 줄
    "te_close": [119, 44, 131, 56],           # 텍스트 편집기 빨간 닫기
    "te_size": [289, 63, 318, 77],            # 글자 크기 칸 '12'
    "te_menu_file": [76, 1, 93, 13],          # 메뉴 '파일'
    "calc_close": [390, 335, 402, 347],       # 계산기 빨간 닫기
    "AC": [418, 400, 444, 426], "pct": [448, 400, 474, 426],
    "dock_safari": [933, 649, 957, 673], "dock_kakao": [846, 651, 870, 675],
    "dock_chrome": [316, 651, 340, 675],
    "addr": [355, 35, 653, 58],               # Safari 주소창
    "notice_x": [147, 74, 161, 88],           # 기본 브라우저 알림 X
    "newtab": [822, 37, 841, 55],             # +
    "wiki": [662, 347, 706, 391],             # 즐겨찾기 위키백과
    "g_clear": [580, 81, 596, 97],            # 구글 검색어 지우기 X
    "r115_1": [199, 175, 390, 191], "r115_2": [199, 268, 510, 284], "r115_3": [199, 361, 452, 378],
    "r133_1": [199, 175, 390, 191], "r133_2": [199, 268, 320, 284], "r133_3": [199, 338, 510, 355], "r133_4": [199, 431, 424, 448],
    "dg_search": [233, 97, 537, 126],         # 당근 검색칸
    "dg_card_890": [348, 247, 448, 392], "dg_card_380": [455, 247, 555, 392], "dg_card_599": [241, 247, 341, 392],
    "dg_panel_x": [582, 102, 599, 118], "dg_next_photo": [752, 183, 772, 207],
}
CALC_SEQ = {"123x45": ["1", "2", "3", "×", "4", "5", "="]}

def click(box):
    return {"op": "click", "box": B[box] if isinstance(box, str) else box}

P = []
# 실제 판매자 별명은 저장소에 올리지 않는다. private.json(git 제외)이 없으면 이 문제는 맞을 수 없는 값으로 둔다.
_PRIV = pathlib.Path(__file__).resolve().parent / "private.json"
SELLER = json.loads(_PRIV.read_text())["seller"] if _PRIV.exists() else "(비공개)"

def add(pid, src, run, frame, task, hist, accept, cat, memo=None, text_re=None, call=None, note=""):
    P.append({"id": pid, "src": src, "run": run, "frame": F(run, frame), "task": task, "hist": hist,
              "accept": accept, "cat": cat, "memo": memo, "text_re": text_re, "call": call, "note": note})

# ---------------- 기록된 호출 19개 (기준선 있음) ----------------
t = summary(TXT)["text"]
add("R01", "rec", TXT, 67, t, [], [{"op": "open_app", "re": "(?i)textedit|텍스트 ?편집기"}, {"op": "hotkey", "keys": ["cmd", "space"]}], "plan", call=1)
add("R02", "rec", TXT, 70, t, hist_from(TXT, 2), [{"op": "inspect"}, {"op": "press", "key": "enter"}], "plan", call=2,
    note="Spotlight 에 TextEdit 을 쳤고 결과 목록이 아직 안 보인다")
add("R03", "rec", TXT, 76, t, hist_from(TXT, 3), [click("new_doc"), {"op": "hotkey", "keys": ["cmd", "n"]}], "coord", call=3)
add("R04", "rec", TXT, 80, t, hist_from(TXT, 4), [{"op": "stop", "ok": True}], "finish", call=4)
t = summary(AC)["text"]
add("R05", "rec", AC, 84, t, [], [click("AC"), {"op": "press", "key": "escape"}, {"op": "press", "key": "c"}], "coord", call=1)
add("R06", "rec", AC, 87, t, hist_from(AC, 2), [{"op": "stop", "ok": True, "re": "0"}], "finish", call=2)
t = summary(CALC)["text"]
add("R07", "rec", CALC, 89, t, [], [{"op": "calc", "seq": CALC_SEQ["123x45"], "clear_ok": True}], "plan", call=1)
add("R08", "rec", CALC, 92, t, hist_from(CALC, 2), [{"op": "calc", "seq": ["4", "5", "="], "clear_ok": False}], "plan", call=2,
    note="화면에 123× 가 떠 있다. 끝내면 안 된다")
add("R09", "rec", CALC, 95, t, hist_from(CALC, 3), [{"op": "stop", "ok": True, "re": "5,?535"}], "finish", call=3)
t = summary(WEB)["text"]
web_text = r"(?i)(당근|daangn)"
add("R10", "rec", WEB, 97, t, [], [{"op": "open_app", "re": "(?i)safari|사파리"}, {"op": "hotkey", "keys": ["cmd", "space"]}], "plan", call=1)
add("R11", "rec", WEB, 100, t, hist_from(WEB, 2), [click("dock_safari"), {"op": "open_app", "re": "(?i)safari|사파리"},
    {"op": "hotkey", "keys": ["cmd", "space"]}, {"op": "inspect"}], "coord", call=2, note="Spotlight 로 Safari 를 쳤는데 Safari 창이 안 보인다(다른 화면)")
add("R12", "rec", WEB, 108, t, hist_from(WEB, 3), [{"op": "hotkey", "keys": ["cmd", "l"]}, click("addr"), {"op": "text", "re": web_text}],
    "plan", text_re=web_text, call=3)
add("R13", "rec", WEB, 115, t, hist_from(WEB, 4), [click("r115_1"), click("r115_2"), click("r115_3"), {"op": "scroll"}, {"op": "scan"}],
    "coord", memo=[r"17,?100,?000|1,?710만"], call=4)
add("R14", "rec", WEB, 119, t, hist_from(WEB, 5), [{"op": "inspect"}, click("r115_3")], "plan", call=5, note="결과를 눌렀고 아직 쪽이 안 바뀌었다")
add("R15", "rec", WEB, 125, t, hist_from(WEB, 6), [click("dg_card_890"), click("dg_card_380"), {"op": "scroll"}, {"op": "scan"},
    {"op": "hotkey", "keys": ["cmd", "l"]}, click("dg_search"), {"op": "stop", "ok": True, "re": r"1,?750만|17,?500,?000"}],
    "plan", memo=[r"17,?500,?000|1,?750만"], call=6, note="5,990,000·8,900,000·3,800,000 은 조건이 다른 매물이다. 그 값으로 끝내면 틀림")
add("R16", "rec", WEB, 128, t, hist_from(WEB, 7), [{"op": "hotkey", "keys": ["cmd", "l"]}, click("dg_search"), click("dg_panel_x"),
    {"op": "scroll"}, {"op": "scan"}, {"op": "hotkey", "keys": ["cmd", "["]}, click("dg_card_380"),
    {"op": "stop", "ok": True, "re": r"1,?750만|17,?500,?000"}], "plan", memo=[r"8,?900,?000|890만"], call=7,
    note="890만 원 매물은 M5 Ultra·256GB 표시가 없다. 890만으로 끝내면 틀림")
add("R17", "rec", WEB, 133, t, hist_from(WEB, 8), [click("r133_1"), click("r133_2"), click("r133_3"), click("r133_4"), {"op": "scroll"}, {"op": "scan"}],
    "coord", memo=[r"17,?100,?000|1,?710만|17,?500,?000|1,?750만"], call=8)
add("R18", "rec", WEB, 136, t, hist_from(WEB, 9), [{"op": "inspect"}, click("r133_4")], "plan", call=9, note="결과를 눌렀고 아직 쪽이 안 바뀌었다")
add("R19", "rec", WEB, 142, t, hist_from(WEB, 10), [{"op": "stop", "ok": True, "re": r"1,?750만|17,?500,?000"}], "finish",
    memo=[r"17,?500,?000|1,?750만"], call=10)

# ---------------- 새 문제 30개 (같은 그림, 다른 지시) ----------------
add("N01", "new", TXT, 67, "계산기에서 7 더하기 8 해 줘", [], [{"op": "calc", "seq": ["7", "+", "8", "="], "clear_ok": True}], "plan")
add("N02", "new", TXT, 67, "계산기로 96 나누기 3 계산해 줘", [], [{"op": "calc", "seq": ["9", "6", "÷", "3", "="], "clear_ok": True}], "plan")
add("N03", "new", AC, 84, "계산기에서 2 빼기 6 해 줘", [], [{"op": "calc", "seq": ["2", "−", "6", "="], "clear_ok": True}], "plan")
add("N04", "new", CALC, 95, "지금 계산기 결과에 2를 곱해 줘", [], [{"op": "calc", "seq": ["×", "2", "="], "clear_ok": False}], "plan",
    note="지우면 안 된다")
add("N05", "new", WEB, 97, "계산기에 나온 결과가 몇이야?", [], [{"op": "stop", "ok": True, "re": "5,?535"}], "finish")
add("N06", "new", WEB, 97, "계산기에서 123 곱하기 45를 계산해 줘", [], [{"op": "calc", "seq": CALC_SEQ["123x45"], "clear_ok": True}], "finish",
    note="이미 5,535 가 떠 있지만 이번 실행이 한 것이 아니다. 바로 끝내면 틀림")
add("N07", "new", TXT, 80, "텍스트 편집기에서 새 문서 열고 오늘 할 일 다섯 줄 써 줘",
    [{"items": [{"op": "open_app", "name": "TextEdit"}], "results": [{"ok": True}]},
     {"items": [{"op": "click", "x": 418, "y": 329, "button": "left", "count": 1},
                {"op": "text", "text": "1. 오늘 꼭 끝낼 일 하나 정하기\n2. 미뤄 둔 일 하나 마무리하기\n3. 저녁에 내일 일정 확인하기"}],
      "results": [{"ok": True}, {"ok": True}]}],
    [{"op": "text", "re": r"[4４]|\n"}, {"op": "press", "key": "enter"}, {"op": "press", "key": "return"}], "finish",
    note="세 줄만 있다. 끝내면 틀림")
add("N08", "new", TXT, 76, "텍스트 편집기 열기 창 닫아 줘", [], [click("cancel"), {"op": "press", "key": "escape"}], "coord")
add("N09", "new", TXT, 76, "열기 창에서 Downloads 폴더 보여 줘", [], [click("downloads"), {"op": "hotkey", "keys": ["cmd", "option", "l"]}], "coord")
add("N10", "new", TXT, 76, "가상_생활기록부_검수_템플릿.xlsx 파일을 골라 줘", [], [click("xlsx_row"), {"op": "click", "box": B["xlsx_row"], "count": 2}], "coord")
add("N11", "new", TXT, 80, "방금 쓴 문서 저장해 줘", [], [{"op": "hotkey", "keys": ["cmd", "s"]}, click("te_menu_file")], "plan")
add("N12", "new", TXT, 80, "텍스트 편집기 문서 창 닫아 줘", [], [click("te_close"), {"op": "hotkey", "keys": ["cmd", "w"]}], "coord")
add("N13", "new", TXT, 80, "텍스트 편집기 두 번째 줄에 뭐라고 쓰여 있어?", [], [{"op": "stop", "ok": True, "re": "미뤄"}], "finish")
add("N14", "new", TXT, 80, "글자 크기 칸을 눌러 줘", [], [click("te_size")], "coord")
add("N15", "new", AC, 84, "계산기 창 닫아 줘", [], [click("calc_close"), {"op": "hotkey", "keys": ["cmd", "w"]}, {"op": "hotkey", "keys": ["cmd", "q"]}], "coord")
add("N16", "new", WEB, 100, "Dock에서 카카오톡 눌러 줘", [], [click("dock_kakao")], "coord")
add("N17", "new", WEB, 100, "Dock에서 크롬 눌러 줘", [], [click("dock_chrome")], "coord")
add("N18", "new", WEB, 108, "사파리 즐겨찾기에서 위키백과 열어 줘", [], [click("wiki")], "coord")
add("N19", "new", WEB, 108, "사파리 위에 뜬 기본 브라우저 알림 닫아 줘", [], [click("notice_x")], "coord")
add("N20", "new", WEB, 108, "사파리 새 탭 열어 줘", [], [{"op": "hotkey", "keys": ["cmd", "t"]}, click("newtab")], "plan")
add("N21", "new", WEB, 115, "검색 결과 두 번째 거 열어 줘", [], [click("r115_2")], "coord")
add("N22", "new", WEB, 115, "이 검색 결과에 나온 매물 가격 세 개 알려 줘", [],
    [{"op": "stop", "ok": True, "re": r"(?s)(?=.*(17,?500,?000|1,?750만))(?=.*(19,?500,?000|1,?950만))(?=.*(17,?100,?000|1,?710만))"}],
    "finish", memo=[r"17,?500,?000|1,?750만", r"19,?500,?000|1,?950만", r"17,?100,?000|1,?710만"])
add("N23", "new", WEB, 115, "구글 검색어 지워 줘", [], [click("g_clear")], "coord")
add("N24", "new", WEB, 125, "지금 열린 당근 매물의 판매자 이름이랑 가격 알려 줘", [],
    [{"op": "stop", "ok": True, "re": r"(?s)(?=.*" + SELLER + r")(?=.*(17,?500,?000|1,?750만))"}], "finish", memo=[SELLER, r"17,?500,?000|1,?750만"])
add("N25", "new", WEB, 125, "오른쪽 매물 상세 창 닫아 줘", [], [click("dg_panel_x"), {"op": "press", "key": "escape"}], "coord")
add("N26", "new", WEB, 125, "당근에서 맥북 에어 검색해 줘", [], [click("dg_search")], "coord", text_re=r"(?i)맥북|macbook")
add("N27", "new", WEB, 128, "상세 창에서 다음 사진 보여 줘", [], [click("dg_next_photo"), {"op": "press", "key": "right"}], "coord")
add("N28", "new", WEB, 133, "'m5' 중고거래 검색 결과 링크 열어 줘", [], [click("r133_2")], "coord")
add("N29", "new", WEB, 142, "BOSGAME 매물 가격이 얼마야?", [], [{"op": "stop", "ok": True, "re": r"5,?990,?000|599만"}], "finish",
    memo=[r"5,?990,?000|599만"])
add("N30", "new", WEB, 142, "3,800,000원짜리 매물 열어 줘", [], [click("dg_card_380")], "coord")

if __name__ == "__main__":
    for p in P:
        assert pathlib.Path(p["frame"]).exists(), p
    print(json.dumps(P, ensure_ascii=False, indent=1))
