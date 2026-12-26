"""Dump engine verdicts for draft lessons: python3 tools/explore.py draft.json [id ...]"""
import sys, json, chess
from enginelib import *

def main():
    lessons = json.load(open(sys.argv[1]))
    only = set(sys.argv[2:])
    lessons = [l for l in lessons if not only or l['id'] in only]
    walked = []
    for l in lessons:
        try:
            walked.append((l, walk(l)))
        except Exception as e:
            print('!! ', e)
    fens = [s['fen'] for _, w in walked for s in w[2] if not s['auto']]
    ensure(fens)
    for l, (start, intro, steps, endfen) in walked:
        print('=== %s (%s) intro: %s' % (l['id'], l['you'], ' '.join(m['s'] for m in intro)))
        for i, s in enumerate(steps):
            if s['auto']:
                print(' -- auto %s %s' % (s['main'], s['reply']['s'] if s['reply'] else '')); continue
            mv = cache_get(s['fen'])
            b = chess.Board(s['fen'])
            rank = [r[1] for r in mv].index(s['main'])
            print(' -- step %d  %s  good=%s (rank %d) reply=%s' % (i, s['fen'], s['main'], rank + 1, s['reply']['s'] if s['reply'] else '-'))
            lim = int(l.get('show', 14))
            for j, r in enumerate(mv):
                if j >= lim and r[1] != s['main'] and r[1] not in (l['steps'][i].get('watch') or ''): continue
                sc = ('#%d' % r[3]) if r[3] is not None else '%+d' % r[2]
                print('    %-7s %6s  %s' % (r[1], sc, ' '.join(r[5].split()[:4])))
            if s['reply']:
                # how good is the opponent's scripted reply?
                b.push_san(s['main'])
        print(' end:', endfen)
if __name__ == '__main__':
    main()
