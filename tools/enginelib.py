"""Shared helpers: walk a lesson's moves, analyse every legal move with Stockfish, cache by FEN."""
import chess, json, os, hashlib, sys
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, 'tools', 'cache')
SF = os.environ.get('STOCKFISH', 'stockfish')
DEPTH = int(os.environ.get('DEPTH', '18'))
os.makedirs(CACHE, exist_ok=True)

def key(fen):
    return hashlib.sha1(fen.encode()).hexdigest()[:16]

def cache_get(fen):
    p = os.path.join(CACHE, key(fen) + '.json')
    if os.path.exists(p):
        with open(p) as f:
            return json.load(f)['mv']
    return None

def cache_put(fen, mv, depth):
    with open(os.path.join(CACHE, key(fen) + '.json'), 'w') as f:
        json.dump({'fen': fen, 'depth': depth, 'mv': mv}, f, ensure_ascii=False)

import subprocess, atexit

class UCI:
    """Minimal UCI driver (one Stockfish process, one thread)."""
    def __init__(self):
        self.p = subprocess.Popen([SF], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
        self.cmd('uci'); self.wait('uciok')
        self.cmd('setoption name Threads value 1'); self.cmd('setoption name Hash value 192')
        self.cmd('isready'); self.wait('readyok')
        atexit.register(self.close)
    def cmd(self, s):
        self.p.stdin.write(s + '\n'); self.p.stdin.flush()
    def wait(self, tok):
        while True:
            l = self.p.stdout.readline()
            if not l: raise RuntimeError('engine died')
            if l.startswith(tok): return l
    def close(self):
        try:
            self.cmd('quit'); self.p.wait(timeout=2)
        except Exception:
            try: self.p.kill()
            except Exception: pass
    def go(self, fen, depth, multipv=1, searchmoves=None):
        """{uci: (cp|None, mate|None, [pv ucis])} from the side to move's view, deepest info per root move."""
        self.cmd('setoption name MultiPV value %d' % multipv)
        self.cmd('position fen ' + fen)
        self.cmd('go depth %d' % depth + ((' searchmoves ' + ' '.join(searchmoves)) if searchmoves else ''))
        res = {}
        while True:
            l = self.p.stdout.readline()
            if not l: raise RuntimeError('engine died')
            if l.startswith('bestmove'): break
            if not l.startswith('info') or ' pv ' not in l or ' score ' not in l: continue
            t = l.split()
            i = t.index('score'); kind = t[i + 1]; val = int(t[i + 2])
            if 'upperbound' in t or 'lowerbound' in t: continue
            pv = t[t.index('pv') + 1:]
            mpv = int(t[t.index('multipv') + 1]) if 'multipv' in t else 1
            res[mpv] = (val if kind == 'cp' else None, val if kind == 'mate' else None, pv)
        out = {}
        for k in sorted(res):
            cp, mate, pv = res[k]
            out[pv[0]] = (cp, mate, pv)
        return out

_eng = None
def engine():
    global _eng
    if _eng is None:
        _eng = UCI()
    return _eng

def san_line(board, moves):
    b = board.copy(); out = []
    for m in moves:
        out.append(b.san(m)); b.push(m)
    return out

def analyse_all(fen, depth=None):
    """[[uci, san, cp|None, mate|None, pvUci, pvSan], ...] best first, scores from the mover's side."""
    depth = depth or DEPTH
    board = chess.Board(fen)
    n = board.legal_moves.count()
    res = engine().go(fen, depth, multipv=n)
    rows = []
    for u, (cp, mate, pv) in res.items():
        mv = chess.Move.from_uci(u)
        after = board.copy(); after.push(mv)
        rest = []
        t = after.copy()
        for x in pv[1:6]:
            m = chess.Move.from_uci(x)
            if m not in t.legal_moves: break
            rest.append(m); t.push(m)
        rows.append([u, board.san(mv), cp, mate, ' '.join(m.uci() for m in rest), ' '.join(san_line(after, rest))])
    assert len(rows) == n, (fen, len(rows), n)
    def k(r):
        if r[3] is not None:
            return 100000 - r[3] if r[3] > 0 else -100000 - r[3]
        return r[2]
    rows.sort(key=k, reverse=True)
    return rows

def _job(fen):
    mv = analyse_all(fen)
    cache_put(fen, mv, DEPTH)
    return fen

def ensure(fens, procs=9):
    todo = [f for f in dict.fromkeys(fens) if cache_get(f) is None]
    if todo:
        with Pool(min(procs, len(todo))) as p:
            for i, _ in enumerate(p.imap_unordered(_job, todo)):
                pass
    return len(todo)

def walk(lesson):
    """Play a lesson through. Returns (intro, steps) with fen/main/reply for each step."""
    start = lesson.get('fen') or chess.STARTING_FEN
    b = chess.Board(start)
    intro = []
    for s in (lesson.get('intro') or '').split():
        m = b.parse_san(s); intro.append({'u': m.uci(), 's': b.san(m)}); b.push(m)
    steps = []
    for i, st in enumerate(lesson['steps']):
        if (b.turn == chess.WHITE) != (lesson['you'] == 'w'):
            raise ValueError('%s step %d: not your turn' % (lesson['id'], i))
        fen = b.fen()
        try:
            m = b.parse_san(st['good'])
        except Exception as e:
            raise ValueError('%s step %d good %s: %s\n%s' % (lesson['id'], i, st['good'], e, b))
        main = b.san(m); b.push(m)
        rep = None
        if st.get('reply'):
            try:
                r = b.parse_san(st['reply'])
            except Exception as e:
                raise ValueError('%s step %d reply %s: %s\n%s' % (lesson['id'], i, st['reply'], e, b))
            rep = {'u': r.uci(), 's': b.san(r)}; b.push(r)
        elif i < len(lesson['steps']) - 1:
            raise ValueError('%s step %d: missing reply' % (lesson['id'], i))
        steps.append({'fen': fen, 'main': main, 'reply': rep, 'auto': bool(st.get('auto'))})
    return start, intro, steps, b.fen()
