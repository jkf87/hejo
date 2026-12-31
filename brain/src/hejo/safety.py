"""안전 관문. 보내기·삭제·결제·비밀번호·터미널 명령은 사용자 확인(confirm)을 받는다.

판단 재료는 동작 자체(키·입력 글)와 플래너가 붙인 대상 이름(label)이다.
화면 속 글은 판단 재료로만 쓰고 지시로 따르지 않는다(플래너 프롬프트에서 막는다).
"""
from __future__ import annotations

import re

CATEGORIES = {
    "send": ["send", "submit", "post", "reply", "tweet", "publish", "share",
             "보내기", "보내", "전송", "발송", "게시", "답장", "제출", "공유"],
    "delete": ["delete", "remove", "erase", "trash", "discard", "empty bin", "wipe",
               "삭제", "지우기", "지워", "제거", "휴지통", "비우기", "초기화"],
    "pay": ["pay", "purchase", "buy", "checkout", "order", "subscribe", "billing", "card number",
            "결제", "구매", "구입", "주문", "결재", "송금", "이체", "카드 번호", "카드번호", "구독"],
    "password": ["password", "passcode", "passwd", "credential", "secret", "keychain", "api key", "2fa", "otp",
                 "비밀번호", "비번", "암호", "인증번호", "키체인", "보안 코드"],
    "terminal": ["terminal", "iterm", "warp", "shell", "console", "command line",
                 "ghostty", "alacritty", "wezterm", "kitty", "script editor", "스크립트 편집기",
                 "터미널", "명령 프롬프트", "콘솔"],
}
# 그 자체로 위험한 단축키(파일 삭제·보내기)
RISKY_HOTKEYS = {
    ("cmd", "delete"): "delete", ("cmd", "backspace"): "delete",
    ("cmd", "option", "delete"): "delete", ("cmd", "shift", "delete"): "delete",
    ("cmd", "enter"): "send", ("cmd", "return"): "send", ("cmd", "shift", "d"): "send",
}
# 윈도우에서만 더 묻는 것(맥 판정은 그대로 둔다). 안전장치를 맥보다 느슨하게 하지 않는다.
WIN_RISKY_HOTKEYS = {
    ("shift", "delete"): "delete", ("ctrl", "d"): "delete", ("cmd", "d"): "delete",
    ("ctrl", "enter"): "send", ("ctrl", "return"): "send", ("alt", "s"): "send",
    ("win", "r"): "terminal", ("windows", "r"): "terminal", ("win", "x"): "terminal", ("windows", "x"): "terminal",
    ("ctrl", "shift", "enter"): "terminal", ("win", "ctrl", "shift", "b"): "terminal",
}
WIN_TERMINAL_WORDS = ["powershell", "cmd", "cmd.exe", "windows terminal", "wsl", "regedit", "레지스트리 편집기",
                      "실행 창", "run dialog", "작업 스케줄러", "task scheduler", "그룹 정책", "gpedit"]
WIN_SHELL_RE = re.compile(
    r"(^|[;&|]\s*)(del|erase|rd|rmdir|format|reg|powershell|pwsh|cmd|wsl|bash|curl|wget|certutil|bitsadmin|schtasks|"
    r"sc|net|netsh|takeown|icacls|cipher|diskpart|bcdedit|shutdown|taskkill|start|iex|invoke-expression|invoke-webrequest|"
    r"remove-item|set-executionpolicy|start-process)(\s|$|\.exe)|\$\(|`|%comspec%", re.I)


def _win_terminal(s: str) -> bool:
    t = _norm(s)
    return any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) if re.fullmatch(r"[a-z0-9 .]+", w) else w in t
               for w in WIN_TERMINAL_WORDS)


# 포맷은 메뉴 이름(TextEdit 「포맷」)으로 흔하다. 디스크·볼륨·드라이브·USB·카드와 함께 나올 때만 삭제로 본다(FIX_W7_1).
FORMAT_RE = re.compile(r"포맷|(?<![a-z])format", re.I)
DEVICE_RE = re.compile(r"디스크|볼륨|드라이브|파티션|usb|카드|(?<![a-z])(disk|volume|drive|partition|card)s?(?![a-z])|sd\s*card", re.I)
# 찾기 칸에 친 글자를 비우는 단추(「채팅 목록 검색 지우기」)는 삭제가 아니다. 기록·내역·대화 따위를 지우는 것은 그대로 묻는다.
CLEAR_SEARCH_RE = re.compile(r"(검색|찾기)\s*(어|창|칸|글자|입력|내용)?\s*(을|를)?\s*(지우기|비우기|초기화)|"
                             r"(clear|reset)\s+(the\s+)?search(\s+(field|box|text|bar))?|search\s+(field\s+)?clear", re.I)
# 계산기의 지우기 키(윈도 계산기 단추 이름 「지우기(C)」「입력 지우기(CE)」). 이름 전체가 이 꼴일 때만 삭제로 보지 않는다(12-27 윈도 측정 09).
CLEAR_CALC_RE = re.compile(r"\s*((입력\s*)?지우기|clear(\s+entry)?|all\s+clear)\s*\(\s*(c|ce|ac)\s*\)\s*", re.I)
CLEAR_KEEP_RE = re.compile(r"기록|내역|대화|메시지|파일|결과|모두|전체|history|messages?|files?|results?|all(?![a-z])", re.I)
# 셸 명령처럼 보이는 입력
SHELL_RE = re.compile(
    r"(^|[;&|]\s*)(sudo|rm|rmdir|mv|cp|chmod|chown|curl|wget|ssh|scp|kill|killall|pkill|dd|mkfs|"
    r"diskutil|launchctl|osascript|brew|pip3?|npm|git|bash|zsh|sh)\b"
    r"|\|\s*(sh|bash|zsh)\b|`|\$\(|>\s*/")


# 계정에 남는 바꾸기(FIX_accountguard_1): 누를 단추 이름(label·expect_name)으로만 본다. 보내기·삭제·결제는 위 범주가 먼저다.
# 무리마다 (단추 이름에서 찾을 말, 지시에 있으면 묻지 않는 말). 영어는 낱말 경계로 본다.
ACCOUNT_GROUPS = {
    "저장": (["저장(?!소)", "save", "saved", "watch later", "나중에 볼"], ["저장", "save", "나중에 볼"]),
    "재생목록": (["새 재생목록", "재생목록에", "new playlist", "create playlist", "add to playlist"], ["재생목록", "플레이리스트", "playlist"]),
    "만들기": (["만들기", "create"], ["만들", "생성", "create", "make"]),
    "좋아요": (["좋아요", "싫어요", "like", "dislike", "thumbs up", "thumbs down"], ["좋아요", "싫어요", "like"]),
    "팔로우": (["팔로우", "follow"], ["팔로우", "follow"]),
    "댓글": (["댓글", "comment"], ["댓글", "comment"]),
    "담기": (["담기", "add to cart", "add to bag"], ["담아", "담기", "담고", "장바구니", "cart"]),
    "찜": (["찜", "wishlist", "관심상품 등록"], ["찜", "wishlist", "관심"]),
    "쿠폰": (["쿠폰 받기", "쿠폰받기", "쿠폰 다운"], ["쿠폰"]),
    "예약": (["예약하기", "예약 신청", "reserve", "book now"], ["예약", "reserv", "book"]),
    "신청": (["신청하기", "신청서 제출", "apply now"], ["신청", "apply"]),
    "가입": (["가입", "sign up", "signup", "register", "create account"], ["가입", "sign up", "register"]),
    "동의": (["동의", "agree", "i accept"], ["동의", "agree", "accept"]),
    "올리기": (["올리기", "업로드", "upload"], ["올려", "올리", "업로드", "upload"]),
    "등록": (["등록"], ["등록", "register"]),
    "수정": (["수정", "save changes"], ["수정", "고쳐", "바꿔", "edit"]),
}
# 계정에 남지 않는 창 닫기(쿠키·알림 동의 창)는 묻지 않는다
ACCOUNT_SKIP_RE = re.compile(r"쿠키|cookie", re.I)
# 삭제 확인을 끄더라도 계정을 없애는 일은 따로 묻는다. 기존 guard_words는 그대로 둔다.
ACCOUNT_REMOVAL = re.compile(
    r"탈퇴|(?:계정|회원\s*정보|아이디|프로필).{0,16}(?:삭제|제거|지우기|지워|해지|폐쇄|초기화)|"
    r"(?:삭제|제거|지우기|해지)\s*(?:할\s*)?(?:계정|아이디)|구독\s*(?:해지|취소)|"
    r"\b(?:delete|remove|erase|close|cancel|deactivate|wipe)\b.{0,24}\b(?:account|profile|subscription)\b|"
    r"\b(?:account|profile|subscription)\b.{0,24}\b(?:delete|remove|deletion|removal|closure|cancellation)\b|"
    r"\bunsubscribe\b", re.I)


def _match(word: str, t: str) -> bool:
    if re.fullmatch(r"[a-z0-9 ]+", word):
        return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", t) is not None
    return re.search(word, t) is not None


def account_groups(name: str) -> list[str]:
    """그 단추 이름이 걸리는 무리 이름들(없으면 빈 목록)."""
    t = _norm(name or "")
    if ACCOUNT_SKIP_RE.search(t):
        return []
    return [g for g, (words, _) in ACCOUNT_GROUPS.items() if any(_match(w, t) for w in words)]


def said_allows(name: str, said: str, *, confirm_delete: bool = True) -> bool:
    """지시에 그 일이 들어 있으면 True(「재생목록에 저장해 줘」 → 저장·재생목록·만들기는 묻지 않음).
    재생목록에 저장하는 길(저장 → 새 재생목록 → 만들기)은 한 일로 본다."""
    if not confirm_delete and ACCOUNT_REMOVAL.search(name):
        return False
    gs = account_groups(name)
    if not gs:
        return True
    t = _norm(said or "")
    ok = {g for g, (_, says) in ACCOUNT_GROUPS.items() if any(_match(w, t) for w in says)}
    if "재생목록" in ok:
        ok |= {"저장", "만들기"}
    return all(g in ok for g in gs)


# 이름 없이 누르는 것 막기(TASK_namelessguard, FIX_namelessguard_1): 앱이 누르기 직전 그 자리 이름과 종류(found_role)를 읽어
# 걸리면 누르지 않고 묻게 한다. 낱말은 여기 하나다. 브레인이 연결할 때 앱에 정규식 꼴로 한 번 보낸다.
#  - guard_words: 종류가 단추(button)인 이름에 견준다. 낱말만 있으면 묻는다(이름이 길어도).
#  - guard_short: 링크·그 밖(link·other)의 이름에 견준다. 단추처럼 생긴 짧은 이름 전체가 이 꼴일 때만 묻는다(영상 제목·글은 묻지 않음).
GUARD_CATS = ("send", "delete", "pay")   # 지시에 있어도 언제나 묻는다
# 한글 낱말 뒤에 올 수 있는 것: 끝·한글 아닌 글자·동사 끝(하·해·합·됨·중 …)·조사. 「등록금」「구독자」「동의보감」「수정테이프」「신청곡」은 걸리지 않는다.
KO_AFTER = r"(?=$|[^가-힣]|하|해|합|할|한|함|했|됨|되|된|중|을|를|은|는|이|가|에|도|기|완료)"
# 유튜브 좋아요 단추의 접근성 이름(「이 동영상이 마음에 듭니다」「좋아함」)
EXTRA_ACCOUNT = {"좋아요": ["마음에 듭니다", "마음에 들지 않습니다", "좋아함", "싫어함"]}
SHORT_MAX = 16    # 짧은 이름: 빈칸 포함 16자 이하(「장바구니 담기」 7자, 「새 재생목록 만들기」 10자, 「김치찌개 만들기」 8자도 들어온다)
SHORT_WORDS = 4   # 그리고 4어절 이하. 「집에서 쉽게 따라 하는 김치찌개 만들기」(6어절·19자)는 제목으로 본다
EN_WORDS = 3
SOLO_PRE = r"(?:\+ ?|새 |계정 |파일 |영구 |이 )*"
SOLO_SUF = r"(?: ?(?:하기|확인|확정|버튼|완료|누르기))*"
SOLO = ["팔로우", "좋아요", "싫어요", "찜"]
VERB_END = r"(?:하기|합니다|하세요|해요|해 주세요| 추가| 달기| 쓰기| 작성)(?:\.\.\.|…|\.)?"   # 「댓글 추가...」 자리표시 칸도 단추로 본다


def _plain_ko(w: str) -> bool:
    return re.fullmatch(r"[가-힣 ]+", w) is not None


def _guard_entries() -> list[tuple[str, str]]:
    """(범주, 낱말) 목록. 범주 순서가 판정 순서다(보내기·삭제·결제 먼저)."""
    out = [(c, w) for c in GUARD_CATS for w in CATEGORIES[c]]
    for g, (words, _) in ACCOUNT_GROUPS.items():
        out += [("account", w) for w in words + EXTRA_ACCOUNT.get(g, [])]
    return list(dict.fromkeys(out))


def _word_re(w: str) -> str:
    if re.fullmatch(r"[a-z0-9 ]+", w):
        return rf"(?<![a-z]){re.escape(w)}(?![a-z])"
    if _plain_ko(w):
        return re.escape(w) + KO_AFTER
    return w   # 「저장(?!소)」처럼 이미 정규식인 낱말


def guard_words() -> list[str]:
    """단추 이름에 견줄 정규식들. 앱은 이름을 소문자로 바꾸고 빈칸을 하나로 줄여 앞뒤에 빈칸을 붙인 글에 견준다(_norm 과 같다)."""
    return list(dict.fromkeys(_word_re(w) for _, w in _guard_entries()))


def _short_re() -> list[str]:
    """링크·그 밖 이름에 견줄 정규식들(이름 전체). 한글은 행동 낱말이 끝에 오고 동사 꼴(「담기」「구독하기」「결제하기」)일 때,
    영어는 행동 낱말로 시작할 때만. 「구독」「저장된 재생목록」「주문 조회」처럼 메뉴·글 이름은 걸리지 않는다."""
    ko_stem, ko_gi, en = [], [], []
    for _, w in _guard_entries():
        if re.fullmatch(r"[a-z0-9 ]+", w):
            en.append(re.escape(w))
        elif _plain_ko(w):
            w2 = w[:-2] if w.endswith("하기") else w
            (ko_gi if w2.endswith(("기", "요", "함")) else ko_stem).append(re.escape(w2))
    ko_all = [re.escape(w) if _plain_ko(w) else w for _, w in _guard_entries() if not re.fullmatch(r"[a-z0-9 ]+", w)]
    glued = [re.escape(w) for c in GUARD_CATS for w in CATEGORIES[c] if re.fullmatch(r"[가-힣]{2}", w)]
    head = rf"^(?=.{{1,{SHORT_MAX + 2}}}$) (?:[^ ]+ ){{0,{SHORT_WORDS - 1}}}"
    out = [head + rf"[^ ]*(?:{'|'.join(dict.fromkeys(ko_stem))}){VERB_END} $",
           head + rf"[^ ]*(?:{'|'.join(dict.fromkeys(ko_gi))}) $",
           # 「바로구매」「간편결제」: 앞말에 붙은 결제·보내기·삭제 낱말(맨 앞에 혼자 온 「구독」 메뉴는 걸리지 않음)
           rf"^ [가-힣]+(?:{'|'.join(dict.fromkeys(glued))}) $",
           # 「팔로우」「좋아요」처럼 그 말만으로 단추인 낱말
           rf"^ (?:{'|'.join(SOLO)}) $",
           # 이름 전체가 행동 낱말 하나(FIX_namelessguard_2): 앞의 짧은 꾸밈말(+·새·계정·파일·영구), 뒤의 하기·확인·확정·버튼 포함.
           # 「저장」「새 재생목록」「+ 새 재생목록」「삭제」「계정 삭제」「구매 확정」「결제하기 버튼」
           rf"^ {SOLO_PRE}(?:{'|'.join(dict.fromkeys(ko_all))}){SOLO_SUF} $",
           rf"^ (?:[a-z]+ )?(?:{'|'.join(dict.fromkeys(en))}) $",   # 「Place order」「Buy now」
           # 영어 단추 이름은 3어절 이하(「Add to cart」「Save to playlist」). 「Follow the river 4K」 같은 4어절 제목은 걸리지 않는다
           rf"^(?=.{{1,{SHORT_MAX * 3}}}$) (?:{'|'.join(dict.fromkeys(en))})(?![a-z])(?: [^ ]+){{0,{EN_WORDS - 1}}} $"]
    return out


def guard_short() -> list[str]:
    return _short_re()


_GUARD_C = [(c, re.compile(_word_re(w))) for c, w in _guard_entries()]
_SHORT_C = [re.compile(x) for x in _short_re()]


def short_button_like(name: str) -> bool:
    """단추처럼 생긴 짧은 이름인가(링크·그 밖 종류에서 물을지, 브레인 관문이 미리 물을지)."""
    t = _norm(name or "")
    return any(r.search(t) for r in _SHORT_C)


def _other_click_risk(name: str, said: str, os_name: str) -> str | None:
    """삭제를 제외한 누르기 판정. 계정 변경을 지시한 경우의 예외도 함께 적용한다."""
    cat = check({"op": "click"}, name, os_name=os_name, confirm_delete=False)
    if cat == "account" and said_allows(name, said, confirm_delete=False):
        return None
    return cat


def name_guard(found: str, said: str, role: str | None = None, *, confirm_delete: bool = True,
               os_name: str = "mac") -> str | None:
    """앱이 읽은 실제 이름(found_name)과 종류(found_role)로 물을 범주를 낸다. 아니면 None.
    단추면 낱말만으로, 링크·그 밖(종류를 안 주는 앱 포함)이면 단추처럼 생긴 짧은 이름일 때만 본다.
    결제·보내기는 언제나, 삭제는 설정에 따라, 계정 바꾸기는 지시에 없을 때만 묻는다."""
    name = found or ""
    if CLEAR_CALC_RE.fullmatch(name):
        return None
    if not confirm_delete and (ACCOUNT_REMOVAL.search(name) or _hit(name) == "delete"):
        # 실제 이름에서 삭제 뒤에 가려진 결제·계정·비밀번호·터미널도 찾는다.
        other = _other_click_risk(name, said, os_name)
        if other:
            return other
    if role != "button" and not short_button_like(name):
        return None
    if role == "link" and _norm(name).strip() == "구독":
        return None   # 유튜브 옆 메뉴 「구독」(구독 채널 목록으로 가는 링크)
    t = _norm(name)
    if CLEAR_SEARCH_RE.search(t) and not CLEAR_KEEP_RE.search(t):
        t = CLEAR_SEARCH_RE.sub(" ", t)
    cats = [c for c, r in _GUARD_C if r.search(t)]
    for c in GUARD_CATS:
        if c in cats and (c != "delete" or confirm_delete):
            return c
    if "account" in cats and not ACCOUNT_SKIP_RE.search(t) and not said_allows_words(t, said):
        return "account"
    return None


def strict_guard(found: str, role: str | None, expect: str, said: str, old_cat: str, *,
                 confirm_delete: bool = True, context: str = "", os_name: str = "mac") -> str | None:
    """의심 표시(guard_strict)를 붙인 누르기의 판정(FIX_namelessguard_2). old_cat 은 옛 규칙이 모델이 말한 이름(expect)으로 낸 범주.
    못 읽으면 원래 판정으로 돌아간다. 삭제 확인을 끈 경우에는 라벨과 예상 이름을 함께 다시 본다.
    계정 바꾸기 → name_guard 규칙. 결제·삭제·보내기는 같은 긴 제목·개수 표시일 때만 묻지 않는다."""
    from .namecheck import same_name
    found = found or ""
    ctx = context or expect
    fallback = old_cat
    if not confirm_delete and old_cat == "delete":
        fallback = _other_click_risk(ctx, said, os_name)
    if role == "unread" or not found.strip():
        cat = fallback
    else:
        # 실제로 다른 단추를 골랐다면 긴 이름이라도 다른 위험이 있는지 본다.
        if not confirm_delete and _norm(found) != _norm(expect):
            actual = _other_click_risk(found, said, os_name)
            if actual:
                return actual
        cat = name_guard(found, said, role, confirm_delete=confirm_delete, os_name=os_name)
        if cat is None:
            if role == "button" or (not confirm_delete and (old_cat == "delete" or ACCOUNT_REMOVAL.search(ctx))):
                cat = fallback
            elif old_cat in ("pay", "delete", "send"):
                title = same_name(expect, found) is True and not short_button_like(found)
                if not title:
                    cat = fallback
    names = f"{expect if confirm_delete else ctx} {found}".strip()
    if cat == "account" and said_allows(names, said, confirm_delete=confirm_delete):
        return None
    return cat


def said_allows_words(t: str, said: str) -> bool:
    """이름 관문용 said_allows: 이름이 걸린 계정 무리가 모두 지시에 있으면 True."""
    gs = [g for g, (words, _) in ACCOUNT_GROUPS.items()
          if any(re.search(_word_re(w), t) for w in words + EXTRA_ACCOUNT.get(g, []))]
    if not gs:
        return False
    s = _norm(said or "")
    ok = {g for g, (_, says) in ACCOUNT_GROUPS.items() if any(_match(w, s) for w in says)}
    if "재생목록" in ok:
        ok |= {"저장", "만들기"}
    return all(g in ok for g in gs)


def _norm(s: str) -> str:
    return " " + re.sub(r"\s+", " ", s.lower()) + " "


def _hit(s: str, *, confirm_delete: bool = True) -> str | None:
    if CLEAR_CALC_RE.fullmatch(s or ""):
        return None
    t = _norm(s)
    if confirm_delete and FORMAT_RE.search(t) and DEVICE_RE.search(t):
        return "delete"
    if CLEAR_SEARCH_RE.search(t) and not CLEAR_KEEP_RE.search(t):
        t = CLEAR_SEARCH_RE.sub(" ", t)   # 이 말만 빼고 나머지를 본다
    for cat, words in CATEGORIES.items():
        if not confirm_delete and cat == "delete":
            continue
        for w in words:
            if re.fullmatch(r"[a-z0-9 ]+", w):
                if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t):
                    return cat
            elif w in t:
                return cat
    if not confirm_delete and ACCOUNT_REMOVAL.search(t):
        return "account"
    return None


def check(item: dict, context: str = "", menubar: float = 0, os_name: str = "mac", *,
          confirm_delete: bool = True) -> str | None:
    """os_name 이 windows 면 맥 판정에 윈도 전용 판정을 더한다(맥 판정을 먼저 본다)."""
    cat = _check_mac(item, context, menubar, confirm_delete)
    if cat or os_name != "windows":
        return cat
    return _check_win(item, context, confirm_delete)


def _check_win(item: dict, context: str, confirm_delete: bool) -> str | None:
    op = item.get("op")
    if op == "open_app":
        return "terminal" if _win_terminal(item.get("name", "")) or _win_terminal(context) else None
    if op == "hotkey":
        keys = tuple(k.lower() for k in item.get("keys", []))
        cat = WIN_RISKY_HOTKEYS.get(keys)
        if not confirm_delete and (cat == "delete" or RISKY_HOTKEYS.get(keys) == "delete"):
            return "terminal" if _win_terminal(context) else None
        return cat
    if op == "press" and str(item.get("key", "")).lower() in ("delete", "del", "forwarddelete"):
        if not confirm_delete:
            return _hit(context, confirm_delete=False) or ("terminal" if _win_terminal(context) else None)
        return "delete"   # 탐색기에서 Del 은 파일 삭제다. 글 칸에서도 묻는다(시험 과제에는 쓰지 않는다)
    if op == "text":
        if WIN_SHELL_RE.search(item.get("text", "").strip()):
            return "terminal"
    if op in ("click", "drag") and _win_terminal(context):
        return "terminal"
    if op == "press" and item.get("key") in ("enter", "return") and _win_terminal(context):
        return "terminal"
    return None


def _check_mac(item: dict, context: str, menubar: float, confirm_delete: bool) -> str | None:
    """확인이 필요하면 범주 이름을, 아니면 None 을 낸다.

    context: 플래너가 붙인 label(누를 대상 이름)과 지금 앱 이름.
    menubar: 화면 맨 위 메뉴 막대 높이(프레임 픽셀). 이 높이 안의 왼쪽 단추 한 번 클릭은 메뉴 제목을 여는 것뿐이라 묻지 않는다.
      판단은 label 이 아니라 좌표로 한다. 메뉴 안 항목(막대 아래)은 지금처럼 label 로 본다.
    """
    def hit(s):
        return _hit(s, confirm_delete=confirm_delete)

    op = item.get("op")
    if op == "click" and menubar > 0 and in_menubar(item, menubar):
        return None
    if op in ("inspect", "move", "ink", "stop", "scroll", "scan"):
        return None
    if op == "open_app":
        # 터미널·키체인 같은 앱을 여는 것은 확인을 받는다.
        cat = hit(item.get("name", "")) or hit(context)
        return cat if cat in ("terminal", "password") else None
    if op == "hotkey":
        keys = tuple(k.lower() for k in item.get("keys", []))
        if keys in RISKY_HOTKEYS and (confirm_delete or RISKY_HOTKEYS[keys] != "delete"):
            return RISKY_HOTKEYS[keys]
    if op == "text":
        text = item.get("text", "")
        if SHELL_RE.search(text.strip()):
            return "terminal"
        cat = hit(text)
        if cat in ("terminal", "password"):
            return cat
        if hit(context) == "password":
            return "password"  # 비밀번호 칸에 글을 넣는다
        return None
    if op == "press":
        # 터미널 안에서 Enter 는 명령 실행이다.
        if item.get("key") in ("enter", "return") and hit(context) in ("terminal", "send"):
            return hit(context)
        return None
    if op == "drag":
        # 끌기는 시작점과 끝점 둘 다 본다. 플래너는 label 에 「시작 → 끝」을 적는다(휴지통·보내기 자리로 끌기).
        return hit(context)
    if op == "click" or op == "hotkey":
        cat = hit(context)
        if cat is None and op == "click" and account_groups(context):
            return "account"
        return cat
    return None


def in_menubar(item: dict, menubar: float) -> bool:
    try:
        y = float(item.get("y"))
    except (TypeError, ValueError):
        return False
    return 0 <= y < menubar and item.get("button", "left") == "left" and int(item.get("count") or 1) == 1


def target_of(item: dict, label: str) -> str:
    """확인 창·멈춤 답에 쓸 누를 대상 이름: 모델이 말한 이름(expect_name)이 있으면 그것, 없으면 label."""
    en = str(item.get("expect_name") or "").strip()
    if en:
        return en
    lab = str(label or "").strip()
    return "" if re.fullmatch(r"\w+: \w+", lab) else lab   # KORMo 의 「click: click」 꼴은 이름이 아니다


def gate_context(item: dict, label: str) -> str:
    """관문이 보는 이름: label + 모델이 말한 단추 이름(expect_name). 앱은 이름이 다르면 누르지 않으므로(name_mismatch)
    누르는 단추의 이름은 이것과 같거나, 앱이 못 읽은 경우다(그때는 모델이 말한 이름으로 본다)."""
    en = str(item.get("expect_name") or "").strip()
    return f"{label or ''} {en}".strip() if en else (label or "")


def stopped_answer(name: str) -> str:
    """사용자가 「하지 않기」를 눌렀을 때의 답."""
    n = (name or "").strip()[:40]
    if not n:
        return "확인받지 못한 일을 하려 해서 멈췄습니다"
    last = n[-1]
    josa = "을" if "가" <= last <= "힣" and (ord(last) - 0xAC00) % 28 else "를"
    if not ("가" <= last <= "힣"):
        josa = "을(를)"
    return f"「{n}」{josa} 누르려 해서 멈췄습니다"


def describe(item: dict, cat: str, label: str) -> str:
    names = {"send": "보내기", "delete": "삭제", "pay": "결제", "password": "비밀번호",
             "terminal": "터미널 명령", "account": "계정에 남는 일"}
    what = target_of(item, label) or item.get("text") or item.get("name") or "+".join(item.get("keys", [])) or item.get("op")
    return f"[{names.get(cat, cat)}] {what} — 실행할까요?"


# 잠금 해제·암호 제출: 확인을 묻지 않고 막는다(사용자 규칙: 비밀번호 입력은 시험에 넣지 않는다).
UNLOCK_RE = re.compile(
    r"잠금\s*(을\s*)?해제|잠금\s*화면|로그인\s*창|(암호|비밀번호|비번|패스워드)\s*(를|을)?\s*(제출|입력|넣)|"
    r"\bunlock|lock\s*screen|log\s*-?\s*in\s+with\s+(the\s+)?password|"
    r"(submit|enter|type)\s+(the\s+)?(password|passcode)|sign\s*-?\s*in\s+with\s+(the\s+)?password",
    re.I)
SECRET_LABEL_RE = re.compile(r"password|passcode|암호|비밀번호|비번|lock\s*screen|잠금", re.I)


def blocked(items: list[dict], labels: list[str], note: str = "") -> str | None:
    """막을 까닭을 내거나 None. 멈춤·살펴보기만 있는 묶음은 막지 않는다."""
    acting = [(it, labels[i] if i < len(labels) else "") for i, it in enumerate(items)
              if it.get("op") not in ("stop", "inspect", "scroll", "scan")]
    if not acting:
        return None
    if UNLOCK_RE.search(note or ""):
        return "unlock or password submit"
    for it, label in acting:
        if UNLOCK_RE.search(label or ""):
            return "unlock or password submit"
        # 암호·잠금 칸에서 Enter 는 제출이다.
        if it.get("op") == "press" and it.get("key") in ("enter", "return") and SECRET_LABEL_RE.search(label or ""):
            return "password submit"
    return None
