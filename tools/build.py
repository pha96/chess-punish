"""Build index.html data blocks from tools/src/*.json.
   python3 tools/build.py            -> analyse (cached), validate, inject into index.html
   python3 tools/build.py --check    -> validate only, print the engine's verdict on every noted move"""
import sys, json, os, re, chess
from enginelib import *

SRC = os.path.join(ROOT, 'tools', 'src')
FILES = [('open', 'open_old.json'), ('open', 'open_new.json'), ('mid', 'mid.json'), ('fis', 'fis.json')]

def walk2(lesson):
    """Play a lesson through. 'via' on a step is the game's own continuation from that step's position to the next step."""
    start = lesson.get('fen') or chess.STARTING_FEN
    b = chess.Board(start); intro = []
    for s in (lesson.get('intro') or '').split():
        m = b.parse_san(s); intro.append({'u': m.uci(), 's': b.san(m)}); b.push(m)
    steps = []
    n = len(lesson['steps'])
    for i, st in enumerate(lesson['steps']):
        if (b.turn == chess.WHITE) != (lesson['you'] == 'w'):
            raise ValueError('%s step %d: not your turn\n%s' % (lesson['id'], i, b))
        fen = b.fen()
        try:
            m = b.parse_san(st['good'])
        except Exception as e:
            raise ValueError('%s step %d good %s: %s\n%s' % (lesson['id'], i, st['good'], e, b))
        main = b.san(m)
        out = {'fen': fen, 'main': main, 'reply': None, 'auto': bool(st.get('auto')), 'mainU': m.uci()}
        if st.get('via'):
            via = []
            for s in st['via'].split():
                x = b.parse_san(s); via.append({'u': x.uci(), 's': b.san(x)}); b.push(x)
            out['via'] = via
        else:
            b.push(m)
            if st.get('reply'):
                try:
                    r = b.parse_san(st['reply'])
                except Exception as e:
                    raise ValueError('%s step %d reply %s: %s\n%s' % (lesson['id'], i, st['reply'], e, b))
                out['reply'] = {'u': r.uci(), 's': b.san(r)}; b.push(r)
            elif i < n - 1:
                raise ValueError('%s step %d: missing reply' % (lesson['id'], i))
        steps.append(out)
    return start, intro, steps

def num(r):
    return r[2] if r[2] is not None else (10000 if r[3] > 0 else -10000)

def grade(mv, good, st, row, near):
    by = {r[1]: r for r in mv}
    if row[1] == good: return 'best'
    if row[1] in (st.get('accept') or {}): return 'alt'
    note = (st.get('notes') or {}).get(row[1])
    if isinstance(note, dict) and note.get('cls'): return note['cls']
    if row[3] is not None and row[3] < 0: return 'mate'
    loss = num(by[good]) - num(row)
    if loss <= 0 and not note: return 'alt'
    if near is not None and loss <= near and not note: return 'alt'
    if num(row) >= 300 or loss <= 70: return 'ok'
    if loss <= 200: return 'inacc'
    return 'miss' if num(row) >= -50 else 'blunder'

def main():
    check = '--check' in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith('--')]
    lessons = []
    for sec, fn in FILES:
        p = os.path.join(SRC, fn)
        if not os.path.exists(p): continue
        for l in json.load(open(p)):
            l['sec'] = sec; lessons.append(l)
    walked = [(l, walk2(l)) for l in lessons]
    ensure([s['fen'] for l, w in walked for s in w[2] if not s['auto']])
    L = []; E = []; problems = 0
    sc = lambda r: ('#%d' % r[3]) if r[3] is not None else '%+d' % r[2]
    for l, (start, intro, steps) in walked:
        show = check and (not only or l['id'] in only)
        near = l.get('near')
        if show: print('=== %s [%s] %s' % (l['id'], l['sec'], l['title']))
        esteps = []; msteps = []
        for i, (st, s) in enumerate(zip(l['steps'], steps)):
            if s['auto']:
                esteps.append({'fen': s['fen'], 'main': s['main'], 'reply': s['reply'], 'mv': [[s['mainU'], s['main'], 0, None, '', '']]})
                msteps.append({'auto': True}); continue
            mv = cache_get(s['fen'])
            by = {r[1]: r for r in mv}
            e = {'fen': s['fen'], 'main': s['main'], 'reply': s['reply'], 'mv': mv}
            if s.get('via'): e['via'] = s['via']
            esteps.append(e)
            m = {k: v for k, v in st.items() if k not in ('good', 'reply', 'via', 'watch')}
            m['good'] = s['main']
            m.setdefault('piece', s['mainU'][:2]); m.setdefault('threats', []); m.setdefault('notes', {})
            msteps.append(m)
            g = by[s['main']]; rank = [r[1] for r in mv].index(s['main']) + 1
            if show: print(' -- %d %s rank %d %s | best %s %s | then %s' % (i, s['main'], rank, sc(g), mv[0][1], sc(mv[0]), s['reply']['s'] if s['reply'] else (' '.join(x['s'] for x in s['via']) if s.get('via') else '-')))
            if num(mv[0]) - num(g) > 70 and mv[0][1] not in (st.get('accept') or {}):
                print('  !! %s step %d: taught move %s is %d worse than %s' % (l['id'], i, s['main'], num(mv[0]) - num(g), mv[0][1])); problems += 1
            for kind in ('accept', 'notes'):
                for k, v in (st.get(kind) or {}).items():
                    if k not in by:
                        print('  !! %s step %d: %s move %s is not legal here' % (l['id'], i, kind, k)); problems += 1; continue
                    r = by[k]; gr = grade(mv, s['main'], st, r, near)
                    if show: print('    %s %-6s %6s [%s] %s' % ('A' if kind == 'accept' else 'N', k, sc(r), gr, r[5]))
            for t in m['threats']:
                if not re.match(r'^[a-h][1-8][a-h][1-8]$', t): print('  !! bad threat', l['id'], i, t); problems += 1
            for f in ('prompt', 'ask', 'idea', 'why', 'need'):
                if not m.get(f): print('  !! %s step %d: missing %s' % (l['id'], i, f)); problems += 1
            if show:
                extra = [r for r in mv[:8] if r[1] != s['main'] and r[1] not in (st.get('accept') or {}) and r[1] not in (st.get('notes') or {})]
                print('    top w/o note: ' + ', '.join('%s %s[%s]' % (r[1], sc(r), grade(mv, s['main'], st, r, near)) for r in extra[:6]))
        meta = {k: v for k, v in l.items() if k not in ('intro', 'fen', 'show', 'steps')}
        meta['steps'] = msteps
        for f in ('title', 'tag', 'end', 'take'):
            if not meta.get(f): print('  !! %s: missing %s' % (l['id'], f)); problems += 1
        L.append(meta)
        ent = {'id': l['id'], 'intro': intro, 'steps': esteps}
        if l.get('fen'): ent['start'] = l['fen']
        E.append(ent)
    ids = [l['id'] for l in L]
    assert len(ids) == len(set(ids)), 'duplicate ids'
    print('lessons:', {s: sum(1 for l in L if l['sec'] == s) for s in ('open', 'mid', 'fis')}, 'problems:', problems)
    if check: return
    html = open(os.path.join(ROOT, 'index.html'), encoding='utf-8').read()
    def block(html, tag, body):
        a = html.index('<script id="%s">' % tag); b = html.index('</script>', a)
        return html[:a] + '<script id="%s">\n%s\n' % (tag, body) + html[b:]
    lj = '[\n' + ',\n'.join(json.dumps(x, ensure_ascii=False, separators=(',', ':')) for x in L) + '\n]'
    ej = '[\n' + ',\n'.join(json.dumps(x, ensure_ascii=False, separators=(',', ':')) for x in E) + '\n]'
    html = block(html, 'lessons', '/* Lesson texts, generated by tools/build.py from tools/src/*.json. "good" is the taught move, "accept" equally strong moves, "notes" explain specific wrong moves. */\nvar LESSONS=' + lj + ';')
    html = block(html, 'engine', '/* Stockfish verdict on every legal move of every step: [uci, san, centipawns, mate, line (uci), line (san)]. Generated by tools/build.py. */\nvar ENGINE=' + ej + ';')
    open(os.path.join(ROOT, 'index.html'), 'w', encoding='utf-8').write(html)
    print('index.html written, %d bytes' % len(html.encode()))

if __name__ == '__main__':
    main()
