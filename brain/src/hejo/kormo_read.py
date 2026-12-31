"""긴 화면 읽기 상태. 화면 글은 자료로만 다루고 대화와 따로 묻는다."""
from __future__ import annotations

import re
import time
import unicodedata
from collections import Counter, defaultdict, deque
from itertools import groupby
from dataclasses import dataclass, field

from PIL import ImageChops, Image

from .scan import overlap, read_band

RULE = re.compile(r"몇\s*(개|명|건|통|줄|가지)|개수|갯수|세어|요약|정리해|나열|간추|끝까지|마지막까지|맨 아래까지|전부|모두|빠짐없이|다 (알려|적어|뽑아|읽어)|how many|\bcount\b|list (all|every)|summar", re.I)
COPY = "Copy the text in this picture from top to bottom, exactly as written. Write one line for each row. When a row has columns, join them on the same line with ' | '. Write every row once. Do not explain."


def requested(text):
    return bool(RULE.search(unicodedata.normalize("NFC", text)))


def key(text):
    return ''.join(c for c in unicodedata.normalize('NFC', text) if c.isalnum()).casefold()


def safe(text):
    return text.replace('<', '‹').replace('>', '›')


def clean_lines(text):
    lines = []
    for line in text.rsplit('</think>', 1)[-1].splitlines():
        line = re.sub(r'^\s*(?:[-*•]+\s*|\d+[.)]\s*)', '', line.replace('`', '')).strip().rstrip('|').strip()
        if key(line):
            lines.append(line)
    result = []
    for line, group in groupby(lines):
        n = sum(1 for _ in group)
        result.extend([line] * (1 if n >= 4 else n))
    return result


def new_lines(old, lines, precise=False):
    if precise:
        return lines
    for n in range(min(12, len(old), len(lines)), 0, -1):
        if [key(s) for s in old[-n:]] == [key(s) for s in lines[:n]]:
            return lines[n:]
    return lines


def pick_prompt(q, lines, collected):
    memory = ('Already collected from earlier parts, in the same way:\n<collected>\n' +
              '\n'.join(safe(s) for s in collected[-6:]) + '\n</collected>\n') if collected else ''
    return ('<user_request>\n' + safe(q) + '\n</user_request>\nThe document or list is read in parts. These are the lines of one part.\n<lines>\n' +
            '\n'.join(safe(s) for s in lines) + '\n</lines>\n' + memory +
            "Decide for every line whether the line itself is one of the things the request asks to list, count or report. Repeat each line exactly, then add ' => Y' or ' => N'. No other text.")


def pick_indices(text, lines):
    slots = defaultdict(deque)
    for i, line in enumerate(lines):
        slots[key(safe(line))].append(i)
    yes = set()
    for m in re.finditer(r'^\s*(.*?)\s*=>\s*([YN])', text.rsplit('</think>', 1)[-1], re.M):
        queue = slots[key(m[1])]
        if queue:
            i = queue.popleft()
            if m[2] == 'Y':
                yes.add(i)
    return yes


def picks(text, lines):
    yes = pick_indices(text, lines)
    return [line for i, line in enumerate(lines) if i in yes]


def crop_page(curr, region=None, top=None, bottom=None):
    w, h = curr.size
    x0, y0, x1, y1 = region or (0, 0, w, h)
    box = (max(0, x0-12), max(0, y0-6) if top is None else max(0, top),
           min(w, x1+12), min(h, y1+6) if bottom is None else min(h, bottom))
    if box[3]-box[1] < 12 or box[2] <= box[0]:
        return None
    image = curr.crop(box)
    scale = min(2, 1920/max(image.size), (2600000/(image.width*image.height))**.5)
    return image.resize((max(1, int(image.width*scale)), max(1, int(image.height*scale))), Image.Resampling.LANCZOS)


def summary_only(text):
    """줄을 고르지 않고 글 전체를 넘길 부탁. 「이름을 정리해 줘」처럼 모을 것이 적혀 있으면 요약이 아니다."""
    text = unicodedata.normalize('NFC', text)
    if re.search(r'요약|간추|[두세네한\d]\s*줄로|summar', text, re.I):
        return not re.search(r'세어|개수|갯수|몇\s*(개|명|건|통)|나열', text, re.I)
    return bool(re.search(r'정리해|어떤 문제|무엇이 달라', text)
                and not re.search(r'세어|개수|갯수|몇\s*(개|명|건|통)|나열|이름|목록|항목|제목|명단|메서드|함수|속성', text))


COLUMN = ('<user_request>\n{q}\n</user_request>\nThe request is answered from a list. One column of that list has only these values:\n{v}\n'
          'Example rows:\n{e}\nWhich of these values must a row have to be one of the things the request asks to list or count? '
          'Write only those values, one per line. If the request does not depend on this column, write NONE.')


PLACE = r'\s*(에서|에(?!\s*있)|의|로|으로|안|속|[을를]?\s*(열|들어|보|찾|눌|선택)|[’”"\'」』])'
LEAVE = r'\s*(이름|항목)?\s*(은|는|을|를)?\s*(모두|전부|다)?\s*(빼|말고|제외|넣지|적지|아닌)'


def named_values(q, values):
    """부탁이 세라고 적은 값(「앱만」의 앱). 「자료 폴더에서 앱만」의 폴더처럼 장소를 가리키는 말은 빼고 본다.
    「속성은 빼고」의 속성은 남길 값에서 뺀다. 정할 수 없으면 None."""
    q = unicodedata.normalize('NFC', q)
    only, hit, out = set(), set(), set()
    for v in values:
        for m in re.finditer(r'(?<![0-9A-Za-z가-힣])'+re.escape(unicodedata.normalize('NFC', v)), q, re.I):
            rest = q[m.end():]
            if re.match(LEAVE, rest):
                out.add(v)
            elif re.match(r'\s*(이름|항목)?\s*만', rest):
                only.add(v)
            elif not re.match(PLACE, rest):
                hit.add(v)
    hit = (only or hit)-out
    if not hit:
        if not out or re.search(r'except|without|\bnot\b', q, re.I):
            return None
        hit = set(values)-out if len(values) == len(out)+1 else set()
    elif not out and re.search(r'빼|말고|제외|아닌|않|except|without|\bnot\b', q, re.I):
        return None   # 무엇을 빼라는지 모르면 모델에 묻는다
    return hit if 0 < len(hit) < len(values) else None


COMPARE = re.compile(r'넘는|넘은|이상|이하|미만|초과|보다|(more|less|greater|over|under) ', re.I)


def join_split_rows(lines):
    """두 칸짜리 줄이 이름과 종류로 나뉘어 옮겨 적힌 곳을 다시 붙인다. 종류는 다른 줄에서 되풀이된 값이어야 한다."""
    rows = [[c.strip() for c in line.split('|')] for line in lines]
    two = [r for r in rows if len(r) == 2]
    if len(two) < 6 or len(two) < .5*len(rows):
        return lines
    values = {v for v, k in Counter(r[1] for r in two).items() if k >= 2}
    if not 2 <= len(values) <= 8:
        return lines
    out, i = [], 0
    while i < len(lines):
        if (i+1 < len(lines) and len(rows[i]) == len(rows[i+1]) == 1
                and rows[i][0] not in values and rows[i+1][0] in values):
            out.append(rows[i][0]+' | '+rows[i+1][0])
            i += 2
        else:
            out.append(lines[i])
            i += 1
    return out


def column_picks(q, lines, ask):
    """종류 칸이 있는 목록은 줄마다 묻지 않고 「어느 값을 세나」만 묻는다. 정할 수 없으면 None.
    값 순서를 바꿔 세 번 물어 두 번 이상 같은 답일 때만 쓴다."""
    rows = [[c.strip() for c in line.split('|')] for line in lines]
    if len(rows) < 4:
        return None
    width, n = Counter(len(r) for r in rows).most_common(1)[0]
    if width < 2 or n < .7*len(rows):
        return None
    body = [i for i, r in enumerate(rows) if len(r) == width]
    keep = None
    for c in range(width):
        count = Counter(rows[i][c] for i in body)
        values = [v for v, k in count.items() if k >= 2 and key(v)]
        if not 2 <= len(values) <= 8 or sum(count[v] for v in values) < .8*len(body):
            continue
        chosen = named_values(q, values)
        if chosen is None and COMPARE.search(q):
            continue   # 크기를 견주는 부탁은 종류 칸으로 정할 수 없다
        if chosen is None:
            votes = Counter()
            for turn in range(3):
                order = values[turn % len(values):]+values[:turn % len(values)]
                if turn == 2:
                    order.reverse()
                answer = ask(None, COLUMN.format(q=safe(q), v='\n'.join(map(safe, order)),
                                                 e='\n'.join(safe(lines[i]) for i in body[1:4])), 60)
                said = {key(x) for x in clean_lines(answer)}
                got = frozenset(v for v in values if key(v) in said)
                votes[got if 0 < len(got) < len(values) else frozenset()] += 1
            chosen, k = votes.most_common(1)[0]
            if k < 2 or not chosen:
                continue
        found = set()
        for i, row in enumerate(rows):
            if len(row) == width:
                value = row[c]
            else:   # 칸 표시 없이 옮겨 적힌 줄: 값이 하나만 들어 있을 때 그 값으로 본다
                inside = [v for v in values if re.search(r'(?<!\S)'+re.escape(v)+r'(?!\S)', lines[i])]
                value = inside[0] if len(inside) == 1 else None
            if value in chosen:
                found.add(i)
        keep = found if keep is None else keep & found
    return keep


TABLE = ('<user_request>\n{q}\n</user_request>\nThe request is about a document. These are consecutive lines of it.\n<lines>\n{n}\n</lines>\n'
         'Make a table of every named thing these lines introduce, both the things the request wants and the things it does not want. '
         'Write one row for each thing, in order: its name exactly as written | what kind of thing it is, in one word. '
         'Take the kind words from the request when they fit, and use the same word for things of the same kind.{m} '
         'Skip titles, explanations and usage examples. No other text.')


def table_picks(q, lines, ask, size=20):
    """글로 된 문서를 「이름 | 종류」 표로 바꾼 뒤 종류를 고른다. 정할 수 없으면 None.
    돌려주는 것은 그 이름이 처음 나온 줄의 번호다."""
    kinds, order, joined = {}, {}, [key(line) for line in lines]
    for start in range(0, len(lines), size):
        used = [v for v, _ in Counter(c.most_common(1)[0][0] for c in kinds.values()).most_common(6)]
        answer = ask(None, TABLE.format(q=safe(q), n='\n'.join(map(safe, lines[start:start+size])),
                                        m=' Kinds used so far: '+', '.join(map(safe, used))+'.' if used else ''), 800)
        for line in clean_lines(answer):
            cells = [c.strip() for c in line.split('|')]
            if len(cells) != 2 or not key(cells[1]) or len(cells[1]) > 20:
                continue
            name = re.sub(r'\(.*', '', cells[0]).strip()
            short = name.rsplit('.', 1)[-1]
            if short != name and key(short) in kinds:   # box.이름 은 앞에서 나온 이름과 같은 것이다
                name = short
            n = key(name)
            if not n:
                continue
            at = next((i for i in range(start, min(len(lines), start+size)) if n in joined[i]), None)
            if at is None:
                continue   # 글에 없는 이름은 지어낸 것이다
            kinds.setdefault(n, Counter())[cells[1]] += 1
            order.setdefault(n, at)
    names = sorted(order, key=order.get)
    picked = column_picks(q, [f'{n} | {kinds[n].most_common(1)[0][0]}' for n in names], ask)
    return {order[names[i]] for i in picked} if picked else None


def answer_prompt(q, lines):
    return ('<user_request>\n'+safe(q)+'\n</user_request>\nEverything needed was already opened and read. '
            f'These are the {len(lines)} matching lines, in order, without repeats:\n' +
            '\n'.join(f'{i}. {safe(line)}' for i, line in enumerate(lines, 1)) +
            "\nWrite only the final answer to the request in the user's language. "
            f'If a count is asked, the count is {len(lines)}.')


def union_boxes(boxes):
    boxes = [box for box in boxes if box is not None]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)) if boxes else None


def without_bar(im, box, bar=24):
    """읽는 칸의 글만 남기고 오른쪽 스크롤 막대와 칸 밖을 지운다."""
    out = Image.new(im.mode, im.size, 255)
    inner = box[0], box[1], max(box[0]+1, box[2]-bar), box[3]
    out.paste(im.crop(inner), inner[:2])
    return out


def same_image(a, b):
    return a is not None and b is not None and a.size == b.size and ImageChops.difference(a, b).getbbox() is None


def opposite(direction):
    return 'up' if direction == 'down' else 'down'


def stats():
    return dict(activations=0, pages=0, rewinds=0, gaps=0, unread_pages=0,
                transcribed_lines=0, selected_lines=0, seconds=0.0, reached_end=False, answers_replaced=0, by_column=0, by_table=0)


@dataclass
class Reader:
    request: str
    stats: dict = field(default_factory=stats)
    log: list = field(default_factory=list)
    seen: set = field(default_factory=set)
    awaiting: object = None
    active: bool = False
    phase: str = ''
    pages: int = 0
    failures: int = 0
    retries: int = 0
    lines: list = field(default_factory=list)
    selected: list = field(default_factory=list)
    reason: str = ''
    reached: bool = False
    started: float = 0
    restore: bool = False
    from_finished: bool = False
    held_answer: str = ''
    held_target: object = None
    scroll_rechecks: int = 0

    def clear_answer(self):
        self.held_answer, self.held_target = '', None

    def replace_answer(self):
        self.stats['answers_replaced'] += 1
        return self.held_answer

    def recheck_scroll(self, view, rect, item, remaining):
        if not self.held_answer or self.held_target != (view, tuple(rect)) or item.get('dir') not in ('up', 'down'):
            return None
        if remaining < 25 or self.scroll_rechecks >= 2:
            return 'finish'
        self.scroll_rechecks += 1
        return 'retry'

    def eligible(self, view, rect):
        return requested(self.request) and (view, tuple(rect)) not in self.seen and self.stats['activations'] < 2

    def action(self, name, item, rect, view, sample):
        if name not in ('scroll', 'wait', 'inspect', 'hover', 'finished'):
            self.clear_answer()
        if name == 'scroll' and item['dir'] in ('up', 'down') and sample is not None:
            self.awaiting = item.copy(), tuple(rect), view, sample.copy()
        elif name not in ('wait', 'inspect'):
            self.awaiting = None

    def start(self, rect, view, point, before, sample, direction, px, from_finished=False):
        self.clear_answer()
        self.active, self.phase = True, 'rewind'
        self.rect, self.view, self.point = tuple(rect), view, point
        self.from_finished, self.restore = from_finished, False
        self.direction = 'down'
        match = overlap(before, sample, direction)
        self.region_confirmed = match is not None
        self.region = match.box if match else ImageChops.difference(before, sample).getbbox()
        self.ratio = min(4, max(.25, match.shift/px)) if match else 1.0
        self.seen.add((view, tuple(rect)))
        self.gaps_before, self.unread_before = self.stats['gaps'], self.stats['unread_pages']
        self.stats['activations'] += 1
        self.pages = self.failures = self.retries = self.rewind_steps = self.empty = 0
        self.lines, self.selected, self.buffer, self.records = [], [], [], []
        self.picked, self.first_chunk = set(), None
        self.reason, self.reached, self.prepared = '', False, ''
        self.started = time.monotonic()
        self.previous, self.read_start, self.rewind_before = None, None, None

    def observe(self, sample, view, moved, failed):
        if self.active or self.awaiting is None:
            return False
        item, rect, old_view, before = self.awaiting
        self.awaiting = None
        if failed or moved is not True or old_view != view or sample is None or not self.eligible(view, rect):
            return False
        self.start(rect, view, (item['x'], item['y']), before, sample, item['dir'], item['px'])
        return True

    def probe(self, rect, view, sample, saved):
        self.clear_answer()
        self.active, self.phase = True, 'probe'
        self.rect, self.view = tuple(rect), view
        self.point = rect[0]+rect[2]//2, rect[1]+rect[3]//2
        self.direction, self.restore, self.from_finished = 'down', False, True
        self.saved = saved
        self.pages = self.failures = self.retries = self.empty = 0
        self.lines, self.selected, self.buffer, self.records = [], [], [], []
        self.picked, self.first_chunk = set(), None
        self.previous, self.read_start = None, None
        self.reason, self.reached, self.prepared = '', False, ''
        self.gaps_before, self.unread_before = self.stats['gaps'], self.stats['unread_pages']
        self.probe_before = sample.copy()
        self.started = time.monotonic()
        return self.item(sample.height*.45)

    def item(self, px, reverse=False):
        self.last_px = max(20, min(2000, round(px)))
        return dict(op='scroll', x=self.point[0], y=self.point[1], dir='up' if reverse else 'down', px=self.last_px)

    def pair(self, a, b, direction):
        """(겹침, 맞춘 두 그림). 끝에서 조금만 움직이면 스크롤 막대의 짧은 변화 때문에 겹침을 못 찾는다.
        칸이 확인된 뒤에는 막대를 지우고 한 번 더 맞춘다."""
        match = overlap(a, b, direction)
        if match is None and self.region_confirmed and a.size == b.size:
            a, b = without_bar(a, self.region), without_bar(b, self.region)
            match = overlap(a, b, direction)
        return match, a, b

    def gap(self):
        self.stats['gaps'] += 1
        self.reason = 'Overlap could not be verified; there may be gaps.'

    def update_selection(self):
        previous = len(self.selected)
        self.selected = [self.lines[i] for i in sorted(self.picked)]
        self.stats['selected_lines'] += len(self.selected)-previous
        for record, start, end in self.records:
            record['selected'] = [self.lines[i] for i in range(start, end) if i in self.picked]

    def classify(self, indices, ask):
        lines = [self.lines[i] for i in indices]
        if self.first_chunk is None:
            self.first_chunk = indices.copy()
        yes = pick_indices(ask(None, pick_prompt(self.request, lines, self.selected), 900), lines)
        self.picked.update(indices[i] for i in yes)
        self.update_selection()

    def unread(self):
        self.stats['unread_pages'] += 1
        self.reason = 'Some pages could not be read or classified.'

    def read_page(self, image, start, end, precise, ask):
        self.pages += 1
        self.stats['pages'] += 1
        fresh, first = [], len(self.lines)
        record = dict(activation=self.stats['activations'], page=self.pages, lines=[], selected=[])
        self.log.append(record)
        try:
            crop = crop_page(image, self.region, start, end)
            if crop is not None:
                fresh = new_lines(self.lines, clean_lines(ask(crop, COPY, 700)), precise)
            self.lines.extend(fresh)
            record['lines'] = fresh.copy()
            self.records.append((record, first, len(self.lines)))
            self.stats['transcribed_lines'] += len(fresh)
            if not summary_only(self.request):
                self.buffer.extend(range(first, len(self.lines)))
            self.failures = 0
            # 틈이 난 뒤에 새 줄이 없으면 같은 자리를 맴도는 것이다. 그림만 있는 쪽은 세지 않는다.
            self.empty = self.empty+1 if not fresh and self.stats['gaps'] > self.gaps_before else 0
        except RuntimeError as e:
            if str(e) == 'cancelled':
                raise
            self.failures += 1
            self.unread()

    def queue(self, sample, start=None, px=None):
        self.previous, self.read_start = sample.copy(), start
        self.retries, self.phase = 0, 'scan'
        return self.item(sample.height*.45 if px is None else px), None

    def advance(self, sample, view, failed, ask, moved=None):
        if failed or view != self.view or sample is None:
            self.reason = 'Reading stopped because an action failed or the window, screen or scroll target changed.'
            if getattr(self, 'previous', None) is not None:
                self.read_page(self.previous, self.read_start, None, self.read_start is not None, ask)
            return None, self.finish(ask)
        if self.phase in ('probe', 'probe_up'):
            if moved is True or (moved is None and not same_image(self.probe_before, sample)):
                self.start(self.rect, self.view, self.point, self.probe_before, sample,
                           'down' if self.phase == 'probe' else 'up', self.last_px, True)
            elif self.phase == 'probe':
                self.phase = 'probe_up'
                self.probe_before = sample.copy()
                return self.item(sample.height*.45, True), None
            else:
                self.active, self.restore = False, True
                return None, None
        if self.phase == 'rewind':
            if self.rewind_steps and (moved is False or same_image(self.rewind_before, sample)):
                # 그림을 전에 봤는지는 맨 위의 근거가 아니다. 직전 휠에서 정지해야 한다.
                return self.queue(sample)
            if self.rewind_steps >= 6:
                self.reason = 'The top could not be confirmed within six rewind actions.'
                return self.queue(sample)
            self.rewind_steps += 1
            self.stats['rewinds'] += 1
            self.rewind_before = sample.copy()
            return self.item(2000, True), None
        if self.phase in ('undo', 'align'):
            if same_image(sample, self.previous):
                self.phase = 'scan'
                return self.item(self.retry_px), None
            forward = self.pair(self.previous, sample, 'down')[0]
            backward = self.pair(self.previous, sample, 'up')[0]
            match = forward or backward
            if match is not None and self.alignments < 2:
                self.alignments += 1
                self.phase = 'align'
                self.stats['rewinds'] += 1
                return self.item(match.shift/self.ratio, reverse=forward is not None), None
            self.gap()
            self.read_page(self.previous, self.read_start, None, False, ask)
            if self.pages >= 14 or self.failures >= 3 or self.empty >= 2:
                return None, self.finish(ask)
            return self.queue(sample)
        if same_image(self.previous, sample) or moved is False:
            self.reached = True
            self.read_page(sample, self.read_start, None, self.read_start is not None, ask)
            return None, self.finish(ask)
        match, before, after = self.pair(self.previous, sample, 'down')
        if match is None and self.retries < 2:
            self.retries += 1
            self.retry_px = max(20, round(self.last_px/2))
            self.phase, self.alignments = 'undo', 0
            self.stats['rewinds'] += 1
            return self.item(self.last_px, True), None
        band = None
        if match is not None:
            self.region = union_boxes([self.region, match.box]) if self.region_confirmed else match.box
            self.region_confirmed = True
            band = read_band(before, after, match, 'down')
        else:
            self.gap()
        end = band[3]+match.shift if band else None
        self.read_page(self.previous, self.read_start if band else None, end,
                       band is not None and self.read_start is not None, ask)
        if self.pages >= 14 or self.failures >= 3 or self.empty >= 2:
            self.reason = ('Reading stopped at the 14-page limit before the end was confirmed.' if self.pages >= 14 else
                           'Reading stopped after three consecutive pages could not be read.' if self.failures >= 3 else
                           'Reading stopped because no new lines appeared.')
            return None, self.finish(ask)
        if match:
            self.ratio = min(4, max(.25, match.shift/self.last_px))
        px = match.height*.8/self.ratio if match else sample.height*.45
        return self.queue(sample, band[3] if band else None, px)

    def finish(self, ask=None):
        if ask is not None and hasattr(self, 'buffer'):
            try:
                joined = join_split_rows(self.lines) if self.buffer else self.lines
                if len(joined) != len(self.lines):   # 쪽마다의 기록은 그대로 두고 고르기는 붙인 줄로 한다
                    self.lines, self.records = joined, []
                    self.buffer = list(range(len(joined)))
                by_column = by_table = None
                try:
                    if self.buffer:
                        by_column = column_picks(self.request, self.lines, ask)
                        by_table = None if by_column else table_picks(self.request, self.lines, ask)
                except RuntimeError as e:   # 빠른 길이 실패하면 줄마다 묻는 길로 간다
                    if str(e) == 'cancelled':
                        raise
                if by_column or by_table:
                    self.buffer, self.picked = [], by_column or by_table
                    self.stats['by_column' if by_column else 'by_table'] += 1
                    self.update_selection()
                while self.buffer:
                    chunk, self.buffer = self.buffer[:14], self.buffer[14:]
                    self.classify(chunk, ask)
                if self.first_chunk and self.picked and not any(i in self.picked for i in self.first_chunk):
                    self.classify(self.first_chunk, ask)
            except RuntimeError as e:
                if str(e) == 'cancelled':
                    raise
                self.unread()
            if self.selected:
                try:
                    self.prepared = ask(None, answer_prompt(self.request, self.selected), 700).rsplit('</think>',1)[-1].strip()[:1500]
                except RuntimeError as e:
                    if str(e) == 'cancelled':
                        raise
                    self.prepared = ''
        self.active = False
        self.stats['seconds'] += time.monotonic()-self.started
        self.stats['reached_end'] = self.reached
        if self.stats['gaps'] > getattr(self, 'gaps_before', 0) and 'gaps' not in self.reason:
            self.reason += ' Overlap could not be verified; there may be gaps.'
        if self.stats['unread_pages'] > getattr(self, 'unread_before', 0) and 'could not be read' not in self.reason:
            self.reason += ' Some pages could not be read or classified.'
        complete = self.reached and not self.reason
        if complete and self.selected and self.prepared:
            self.held_answer, self.held_target = self.prepared, (self.view, self.rect)
        if self.selected:
            k = len(self.selected)
            head = (f'Matching lines: {k}. The whole document or list was scrolled from top to bottom and read for you; these are exactly the matching lines, without repeats:' if complete else
                    f'Matching lines: {k}. The document or list was partly read for you; these are the matching lines from the parts read:')
            result = head+'\n'+'\n'.join(f'{i}. {safe(s)}' for i, s in enumerate(self.selected, 1))
            if self.prepared:
                result += '\nAnswer prepared from these lines: '+safe(self.prepared)
            result += "\nThe lines above come from the parts that are no longer visible, so they do not need to be checked on the screen again. If the request only asks for these, finish now with the complete answer in the user's language. Do not scroll through it again."
        else:
            text = '\n'.join(safe(s) for s in self.lines)
            result = 'These are all the lines that were read, in order:\n'+text[:6000]
            if len(text) > 6000:
                result += '\nThe remaining text was truncated at 6000 characters.'
        if not complete:
            result += '\n'+(self.reason or 'Reading stopped before reaching the end.')
        if self.from_finished:
            result = 'Your answer was not sent yet: there was more content than the visible part.\n'+result
        return result
