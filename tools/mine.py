"""Scan a PGN for moments where the hero's move shows one of the taught ideas and the engine agrees.
   python3 tools/mine.py games.pgn "Fischer" out.json [minyear]"""
import sys, json, chess, chess.pgn
from multiprocessing import Pool
from enginelib import UCI

VAL = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}
D = 12

def material(b, color):
    return sum(VAL[p.piece_type] for p in b.piece_map().values() if p.color == color)

def home_half(sq, hero):
    r = chess.square_rank(sq)
    return r <= 3 if hero == chess.WHITE else r >= 4

def passed(b, sq, color):
    f = chess.square_file(sq); r = chess.square_rank(sq)
    for s, p in b.piece_map().items():
        if p.piece_type == chess.PAWN and p.color != color and abs(chess.square_file(s) - f) <= 1:
            rr = chess.square_rank(s)
            if (color == chess.WHITE and rr > r) or (color == chess.BLACK and rr < r): return False
    return True

def pawn_can_hit(b, sq, by):
    """can a pawn of colour 'by' ever attack sq (pawns on adjacent files that have not passed it)?"""
    f = chess.square_file(sq); r = chess.square_rank(sq)
    for s, p in b.piece_map().items():
        if p.piece_type == chess.PAWN and p.color == by and abs(chess.square_file(s) - f) == 1:
            rr = chess.square_rank(s)
            if (by == chess.WHITE and rr < r) or (by == chess.BLACK and rr > r): return True
    return False

def tags(b, m, prev):
    hero = b.turn; opp = not hero; t = {}
    pc = b.piece_at(m.from_square); cap = b.piece_at(m.to_square)
    recapture = prev is not None and b.is_capture(m) and m.to_square == prev[1]
    b2 = b.copy(); b2.push(m)
    # intruder neutralised
    if not recapture:
        for sq, p in b.piece_map().items():
            if p.color == opp and p.piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN) and home_half(sq, hero):
                if m.to_square == sq:
                    if VAL[pc.piece_type] <= VAL[p.piece_type] + 0 and b.attackers(opp, sq):
                        t['intr'] = chess.square_name(sq) + 'x'
                elif m.to_square in b2.attackers(hero, sq) and m.to_square not in b.attackers(hero, sq) and not b.is_capture(m):
                    if pc.piece_type == chess.PAWN or pc.piece_type == p.piece_type or VAL[pc.piece_type] < VAL[p.piece_type]:
                        if not any(b.piece_at(a).piece_type == chess.PAWN for a in b.attackers(hero, sq)):
                            t['intr'] = chess.square_name(sq) + ('p' if pc.piece_type == chess.PAWN else 't')
    # keeping the tension: an even trade was available, hero did not take
    if not b.is_capture(m):
        ev = []
        for c in b.legal_moves:
            if b.is_capture(c) and not b.is_en_passant(c):
                a = b.piece_at(c.from_square); v = b.piece_at(c.to_square)
                if VAL[a.piece_type] == VAL[v.piece_type] and b.attackers(opp, c.to_square) and not (prev and c.to_square == prev[1]):
                    ev.append(c.uci())
        if ev: t['keep'] = ev
    # counterattack: a new threat against a hero piece is ignored
    if prev is not None:
        for sq, p in b.piece_map().items():
            if p.color == hero and VAL[p.piece_type] >= 3:
                att = b.attackers(opp, sq)
                if prev[1] in att or prev[2]:
                    low = [a for a in att if VAL[b.piece_at(a).piece_type] < VAL[p.piece_type]]
                    hanging = att and not b.attackers(hero, sq)
                    if (low or hanging) and prev[1] in att and m.from_square != sq and m.to_square not in att:
                        if b2.piece_at(sq) and (not b2.attackers(hero, sq) or low) and not b.is_capture(m) or (b.is_capture(m) and not recapture and m.to_square not in att):
                            if b2.piece_at(sq) is not None:
                                t['counter'] = chess.square_name(sq)
    # rook to an open or half-open file
    if pc.piece_type == chess.ROOK and not b.is_capture(m):
        def openf(sq):
            f = chess.square_file(sq)
            return not any(p.piece_type == chess.PAWN and p.color == hero and chess.square_file(s) == f for s, p in b.piece_map().items())
        if openf(m.to_square) and not openf(m.from_square): t['file'] = 1
    # pawn break in the centre
    if pc.piece_type == chess.PAWN and not b.is_capture(m) and chess.square_file(m.to_square) in (2, 3, 4, 5):
        hits = [s for s in b2.attacks(m.to_square) if b2.piece_at(s) and b2.piece_at(s).color == opp and b2.piece_at(s).piece_type == chess.PAWN]
        hit_by = [a for a in b2.attackers(opp, m.to_square) if b2.piece_at(a).piece_type == chess.PAWN]
        if hits or hit_by: t['brk'] = 1
    # simplify when ahead
    lead = material(b, hero) - material(b, opp)
    if lead >= 3 and pc.piece_type == chess.QUEEN:
        oq = [s for s, p in b2.piece_map().items() if p.color == opp and p.piece_type == chess.QUEEN]
        if cap and cap.piece_type == chess.QUEEN and not recapture: t['simp'] = 'x'
        elif oq and (m.to_square in b2.attackers(opp, oq[0]) or oq[0] in b2.attacks(m.to_square)) and oq[0] in b2.attacks(m.to_square) and b2.attackers(hero, m.to_square): t['simp'] = 'o'
    if pc.piece_type == chess.KNIGHT and cap and cap.piece_type == chess.BISHOP and not recapture: t['nxb'] = 1
    if pc.piece_type == chess.KNIGHT and not cap:
        r = chess.square_rank(m.to_square); rel = r if hero == chess.WHITE else 7 - r
        if rel in (4, 5) and not pawn_can_hit(b2, m.to_square, opp) and any(b2.piece_at(a).piece_type == chess.PAWN for a in b2.attackers(hero, m.to_square)):
            t['outp'] = 1
        ahead = m.to_square + (-8 if hero == chess.WHITE else 8)
        if 0 <= ahead < 64:
            q = b2.piece_at(ahead)
            if q and q.color == opp and q.piece_type == chess.PAWN and passed(b2, ahead, opp): t['blk'] = 1
    # forcing sacrifice
    if (b.gives_check(m) or cap) and not recapture:
        got = VAL[cap.piece_type] if cap else 0
        if VAL[pc.piece_type] - got >= 2 and b2.attackers(opp, m.to_square): t['forc'] = 1
    return t

def work(args):
    gi, head, sans, hero = args
    eng = work.eng if hasattr(work, 'eng') else None
    if eng is None:
        eng = work.eng = UCI()
    b = chess.Board(); out = []; prev = None
    for ply, s in enumerate(sans):
        m = b.parse_san(s)
        if b.turn == hero and 9 <= b.fullmove_number <= 45:
            t = tags(b, m, prev)
            if t:
                res = eng.go(b.fen(), D, multipv=4)
                top = [(b.san(chess.Move.from_uci(u)), cp if cp is not None else (10000 if mt > 0 else -10000)) for u, (cp, mt, pv) in res.items()]
                ucis = list(res.keys())
                if m.uci() in ucis:
                    i = ucis.index(m.uci()); pcp = top[i][1]
                    others = [c for j, (sn, c) in enumerate(top) if j != i]
                    gap = pcp - max(others) if others else 999
                    rec = {'g': gi, 'head': head, 'ply': ply, 'fen': b.fen(), 'played': b.san(m), 'tags': t, 'top': top, 'rank': i + 1, 'cp': pcp, 'gap': gap,
                           'next': ' '.join(sans[ply:ply + 7])}
                    ok = i == 0 or top[0][1] - pcp <= 12
                    if ok and 'keep' in t:
                        r2 = eng.go(b.fen(), D, multipv=len(t['keep']), searchmoves=t['keep'])
                        caps = [(b.san(chess.Move.from_uci(u)), cp if cp is not None else (10000 if mt > 0 else -10000)) for u, (cp, mt, pv) in r2.items()]
                        rec['caps'] = caps
                        rec['caploss'] = pcp - max(c for _, c in caps)
                    if ok: out.append(rec)
        prev = (m.from_square, m.to_square, b.is_capture(m))
        b.push(m)
    return out

def main():
    path, name, outp = sys.argv[1], sys.argv[2], sys.argv[3]
    miny = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    jobs = []; gi = 0
    with open(path, encoding='latin-1') as f:
        while True:
            g = chess.pgn.read_game(f)
            if g is None: break
            gi += 1
            h = g.headers
            w, bl = h.get('White', ''), h.get('Black', '')
            hero = chess.WHITE if name in w else chess.BLACK if name in bl else None
            if hero is None: continue
            res = h.get('Result')
            if (hero == chess.WHITE and res == '0-1') or (hero == chess.BLACK and res == '1-0'): continue
            try: y = int(h.get('Date', '0')[:4])
            except: y = 0
            if y < miny: continue
            if g.errors: continue
            bd = g.board(); sans = []
            for m in g.mainline_moves():
                sans.append(bd.san(m)); bd.push(m)
            if len(sans) < 40: continue
            head = '%s – %s, %s %s' % (w.split(',')[0], bl.split(',')[0], h.get('Event', ''), y)
            jobs.append((gi, head, sans, hero))
    res = []
    with Pool(9) as p:
        for k, r in enumerate(p.imap_unordered(work, jobs)):
            res.extend(r)
            if k % 50 == 0: print(k, len(jobs), len(res), flush=True)
    games = {j[0]: {'head': j[1], 'sans': ' '.join(j[2]), 'hero': 'w' if j[3] else 'b'} for j in jobs}
    json.dump({'cands': res, 'games': games}, open(outp, 'w'), ensure_ascii=False)
    print('done', len(res))
if __name__ == '__main__':
    main()
