import sys, chess.pgn, io
path, white, black = sys.argv[1], sys.argv[2], sys.argv[3]
year = sys.argv[4] if len(sys.argv) > 4 else ''
with open(path, encoding='latin-1') as f:
    while True:
        g = chess.pgn.read_game(f)
        if g is None: break
        h = g.headers
        if white in h.get('White','') and black in h.get('Black','') and year in h.get('Date',''):
            b = g.board(); out = []
            for m in g.mainline_moves():
                out.append(b.san(m)); b.push(m)
            print(h.get('White'), '-', h.get('Black'), h.get('Event'), h.get('Date'), h.get('Result'), h.get('ECO'))
            print(' '.join(out))
