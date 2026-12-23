"""Add image sizes and speaker notes (from a script_*.tex) to a parsed deck JSON.

usage: python script_notes.py deck.json figures_dir [script.tex]
"""
import json
import os
import re
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
from parse_beamer import strip_comments, read_arg, inline, plain  # noqa: E402


def script_notes(path):
    s = strip_comments(open(path, encoding='utf-8').read())
    body = s.split('\\begin{document}', 1)[1]
    body = body.split('\\section*{附：快速問答', 1)[0]
    notes = []
    pending = ''
    pos = 0
    pat = re.compile(r'\\(slide|sect)\{')
    while True:
        m = pat.search(body, pos)
        if not m:
            break
        if m.group(1) == 'sect':
            arg, pos = read_arg(body, m.end() - 1)
            if notes:
                notes[-1] = notes[-1]  # sect belongs to the next slide
            pending += plain(inline(arg)).strip() + '\n\n'
            continue
        title, k = read_arg(body, m.end() - 1)
        _, k = read_arg(body, k)
        n = pat.search(body, k)
        end = n.start() if n else len(body)
        for stop in ('\\section*', '\\end{document}'):
            j = body.find(stop, k)
            if j != -1 and j < end:
                end = j
        txt = body[k:end]
        txt = re.sub(r'\\look\{([^{}]*)\}', r'\n\n【指著投影片】\1\n\n', txt)
        txt = re.sub(r'\\qa\{([^{}]*)\}\{', r'{被問到「\1」：', txt)
        paras = [plain(inline(p)).strip() for p in re.split(r'\n\s*\n', txt)]
        notes.append(pending + '\n\n'.join(p for p in paras if p))
        pending = ''
        pos = end
    return notes


if __name__ == '__main__':
    deck_json, fig_dir = sys.argv[1:3]
    d = json.load(open(deck_json, encoding='utf-8'))

    def walk(blocks):
        for b in blocks:
            if b['type'] == 'columns':
                for c in b['cols']:
                    walk(c['blocks'])
            elif b['type'] == 'image':
                p = b['file'] if os.path.isabs(b['file']) else os.path.join(fig_dir, b['file'])
                b['path'] = p
                with Image.open(p) as im:
                    b['px'] = im.size
                if b.get('tikz'):
                    pdf = p[:-4] + '.pdf'
                    out = os.popen('pdfinfo "%s"' % pdf).read()
                    w, h = re.search(r'Page size:\s+([\d.]+) x ([\d.]+)', out).groups()
                    # beamer page 453.5pt wide -> 10in slide
                    b['natural_in'] = [float(w) / 453.5 * 10, float(h) / 453.5 * 10]
    for s in d['slides']:
        walk(s['blocks'])
    if len(sys.argv) > 3:
        notes = script_notes(sys.argv[3])
        for s, n in zip(d['slides'], notes):
            s['notes'] = n
        print(len(notes), 'notes for', len(d['slides']), 'slides')
    json.dump(d, open(deck_json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
