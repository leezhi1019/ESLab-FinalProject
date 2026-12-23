"""Parse our beamer decks (docs/final/slides_*.tex) into a JSON slide spec.

Only the LaTeX constructs used in our own decks are supported: frames, columns,
itemize/enumerate, tabular(x), includegraphics, lstlisting/semiverbatim, tikzpicture
(rendered to PNG separately), \\sub, \\Q, \\colorbox and simple inline formatting.

usage: python parse_beamer.py deck.tex out.json tikz_dir/
"""
import json
import os
import re
import sys

COLORS = {'taikored': 'C82D23', 'taikoblue': '286EBE', 'ink': '232328',
          'quiet': '6E6E76', 'good': '2F8F4F'}

# ---------------------------------------------------------------- helpers
def strip_comments(s):
    out = []
    for line in s.split('\n'):
        m = re.search(r'(?<!\\)%', line)
        out.append(line[:m.start()] if m else line)
    return '\n'.join(out)


def match_brace(s, i):
    """s[i] == '{' -> index of matching '}'"""
    depth = 0
    j = i
    while j < len(s):
        c = s[j]
        if c == '\\':
            j += 2
            continue
        if c == '{':
            depth += 1
        elif c == '}':
            depth -= 1
            if depth == 0:
                return j
        j += 1
    raise ValueError('unbalanced braces near: ' + s[i:i + 60])


def read_arg(s, i):
    """skip spaces, read {...} at i; return (content, next_index)"""
    while i < len(s) and s[i] in ' \t\n':
        i += 1
    if i < len(s) and s[i] == '{':
        j = match_brace(s, i)
        return s[i + 1:j], j + 1
    return '', i


def read_opt(s, i):
    while i < len(s) and s[i] in ' \t':
        i += 1
    if i < len(s) and s[i] == '[':
        depth = 0
        for j in range(i, len(s)):
            if s[j] == '[':
                depth += 1
            elif s[j] == ']':
                depth -= 1
                if depth == 0:
                    return s[i + 1:j], j + 1
    return None, i


def find_env_end(s, name, start):
    """start: index just after \\begin{name}; return (end_of_content, after_end)"""
    depth = 1
    pat = re.compile(r'\\(begin|end)\{' + re.escape(name) + r'\}')
    for m in pat.finditer(s, start):
        depth += 1 if m.group(1) == 'begin' else -1
        if depth == 0:
            return m.start(), m.end()
    raise ValueError('no end for ' + name)


# ---------------------------------------------------------------- math & inline
MATH = [(r'\pm', '±'), (r'\times', '×'), (r'\geq', '≥'), (r'\leq', '≤'),
        (r'\approx', '≈'), (r'\Rightarrow', '⇒'), (r'\rightarrow', '→'), (r'\leftarrow', '←'),
        (r'\cdot', '·'), (r'\cos', 'cos'), (r'\omega', 'ω'), (r'\mu', 'µ'), (r'\bullet', '•'),
        (r'\quad', ' '), (r'\,', ' '), (r'\!', ''), (r'\ ', ' ')]


def math_to_text(m):
    m = re.sub(r'\\frac\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}', r'(\1)/(\2)', m)
    m = re.sub(r'\\vec\{(\w)\}', r'\1⃗', m)
    m = re.sub(r'\\vec\{\\(\w+)\}', r'\\\1⃗', m)
    m = re.sub(r'\\text\{([^}]*)\}', r'\1', m)
    m = re.sub(r'\\mathrm\{([^}]*)\}', r'\1', m)
    for a, b in MATH:
        m = m.replace(a, b)
    m = re.sub(r'\^\{?2\}?', '²', m)
    m = re.sub(r'_\{([^}]*)\}', r'_\1', m)
    m = m.replace('{', '').replace('}', '')
    m = m.replace('\\%', '%').replace('\\|', '|')
    return m


SIZE_CMDS = ['tiny', 'scriptsize', 'footnotesize', 'small', 'normalsize', 'large', 'Large',
             'LARGE', 'huge', 'Huge', 'bfseries', 'itshape', 'ttfamily', 'selectfont', 'noindent',
             'centering', 'raggedright', 'relax', 'nopagebreak', 'smallskip', 'medskip', 'bigskip',
             'hfill', 'vfill', 'itemsep0pt', 'itemsep', 'arraybackslash', 'linewidth', 'textwidth']


def inline(s, style=None):
    """LaTeX inline -> list of runs {text, bold, mono, italic, color}"""
    style = dict(style or {})
    runs = []

    def emit(text, st):
        if not text:
            return
        if runs and all(runs[-1].get(k) == st.get(k) for k in ('bold', 'mono', 'italic', 'color')) \
                and not runs[-1].get('br'):
            runs[-1]['text'] += text
        else:
            r = {'text': text}
            r.update({k: v for k, v in st.items() if v})
            runs.append(r)

    i = 0
    buf = ''
    while i < len(s):
        c = s[i]
        if c == '$':
            j = s.index('$', i + 1)
            buf += math_to_text(s[i + 1:j])
            i = j + 1
            continue
        if c == '{':
            emit(buf, style); buf = ''
            j = match_brace(s, i)
            runs.extend(inline(s[i + 1:j], style))
            i = j + 1
            continue
        if c == '~':
            buf += ' '; i += 1; continue
        if s.startswith('``', i):
            buf += '“'; i += 2; continue
        if s.startswith("''", i):
            buf += '”'; i += 2; continue
        if c == '\n':
            buf += ' '; i += 1; continue
        if c == '\\':
            if i + 1 < len(s) and s[i + 1] == '\\':
                emit(buf, style); buf = ''
                runs.append({'text': '', 'br': True})
                i += 2
                _, i = read_opt(s, i)
                continue
            m = re.match(r'\\([a-zA-Z@]+)\*?', s[i:])
            if not m:  # escaped char
                ch = s[i + 1]
                buf += {'%': '%', '&': '&', '_': '_', '#': '#', '$': '$', '{': '{', '}': '}', ' ': ' ', ',': ' '}.get(ch, ch)
                i += 2
                continue
            name = m.group(1)
            i += m.end()
            if name in ('textbf', 'textit', 'emph', 'texttt', 'underline', 'textsc'):
                arg, i = read_arg(s, i)
                emit(buf, style); buf = ''
                st = dict(style)
                if name == 'textbf': st['bold'] = True
                elif name in ('textit', 'emph'): st['italic'] = True
                elif name == 'texttt': st['mono'] = True
                runs.extend(inline(arg, st))
            elif name == 'color':
                arg, i = read_arg(s, i)
                emit(buf, style); buf = ''
                style = dict(style)
                style['color'] = COLORS.get(arg.split('!')[0], '232328')
            elif name == 'textcolor':
                col, i = read_arg(s, i)
                arg, i = read_arg(s, i)
                emit(buf, style); buf = ''
                st = dict(style); st['color'] = COLORS.get(col.split('!')[0], '232328')
                runs.extend(inline(arg, st))
            elif name == 'don':
                emit(buf, style); buf = ''
                st = dict(style); st.update(bold=True, color=COLORS['taikored'])
                runs.extend(inline('咚', st))
            elif name == 'ka':
                emit(buf, style); buf = ''
                st = dict(style); st.update(bold=True, color=COLORS['taikoblue'])
                runs.extend(inline('咔', st))
            elif name == 'fontsize':
                _, i = read_arg(s, i); _, i = read_arg(s, i)
            elif name in ('vspace', 'hspace', 'setcounter', 'renewcommand'):
                if name == 'setcounter':
                    _, i = read_arg(s, i)
                _, i = read_arg(s, i)
                if name == 'renewcommand':
                    _, i = read_arg(s, i)
            elif name == 'rule':
                _, i = read_opt(s, i); _, i = read_arg(s, i); _, i = read_arg(s, i)
            elif name in ('label', 'ref'):
                _, i = read_arg(s, i)
            elif name == 'url':
                arg, i = read_arg(s, i); buf += arg
            elif name == 'textbackslash':
                buf += '\\'
            elif name == 'par':
                emit(buf, style); buf = ''
                runs.append({'text': '', 'br': True})
            elif name == 'ldots' or name == 'dots':
                buf += '…'
            elif name in SIZE_CMDS:
                pass
            else:
                rep = dict(MATH).get('\\' + name)
                if rep is not None:
                    buf += rep
                # unknown commands are dropped silently
            continue
        buf += c
        i += 1
    emit(buf, style)
    # trim whitespace
    for r in runs:
        r['text'] = re.sub(r'[ \t]+', ' ', r['text']).replace('✔', '●')
    cjk = r'[\u2e80-\u9fff\uff00-\uffef\u3000-\u303f]'
    for k, r in enumerate(runs):
        if r.get('br'):
            continue
        r['text'] = re.sub('(?<=' + cjk + ') (?=' + cjk + ')', '', r['text'])
        if k and not runs[k - 1].get('br') and runs[k - 1]['text'] and re.match(cjk, runs[k - 1]['text'][-1]) \
                and re.match(' ' + cjk, r['text']):
            r['text'] = r['text'][1:]
        if k + 1 < len(runs) and not runs[k + 1].get('br') and runs[k + 1]['text'] \
                and re.match(cjk, runs[k + 1]['text'][0]) and re.search(cjk + ' $', r['text']):
            r['text'] = r['text'][:-1]
    while runs and not runs[0].get('br') and not runs[0]['text'].strip():
        runs.pop(0)
    while runs and (runs[-1].get('br') or not runs[-1]['text'].strip()):
        runs.pop()
    if runs and not runs[0].get('br'):
        runs[0]['text'] = runs[0]['text'].lstrip()
    if runs and not runs[-1].get('br'):
        runs[-1]['text'] = runs[-1]['text'].rstrip()
    return runs


def plain(runs):
    return ''.join(r['text'] if not r.get('br') else '\n' for r in runs)


# ---------------------------------------------------------------- blocks
class Ctx:
    def __init__(self, tikz_dir, deck):
        self.tikz_dir = tikz_dir
        self.deck = deck
        self.tikz = []   # (filename, source)


def split_items(body):
    """split list body at top-level \\item"""
    parts = []
    depth = 0
    last = None
    i = 0
    pat = re.compile(r'\\(begin|end)\{(itemize|enumerate)\}|\\item\b')
    for m in pat.finditer(body):
        if m.group(1) == 'begin':
            depth += 1
        elif m.group(1) == 'end':
            depth -= 1
        elif depth == 0:
            if last is not None:
                parts.append(body[last:m.start()])
            last = m.end()
    pre = body[:body.find('\\item')] if '\\item' in body else body
    if last is not None:
        parts.append(body[last:])
    return pre, parts


def parse_list(body, kind, level, ctx, start=1):
    pre, items = split_items(body)
    m = re.search(r'\\setcounter\{enumi\}\{(\d+)\}', pre)
    if m:
        start = int(m.group(1)) + 1
    out = []
    n = start
    for it in items:
        # nested lists inside item
        sub = []
        text = it
        mm = re.search(r'\\begin\{(itemize|enumerate)\}', it)
        if mm:
            text = it[:mm.start()]
            rest = it[mm.start():]
            for b in parse_blocks(rest, ctx, level + 1):
                sub.append(b)
            # text after nested list (rare)
        out.append({'type': 'item', 'kind': kind, 'level': level, 'num': n, 'runs': inline(text)})
        n += 1
        for b in sub:
            if b['type'] == 'list':
                out.extend(b['items'])
            else:
                out.append(b)
    return {'type': 'list', 'items': out}


def parse_table(body):
    has_header = '\\midrule' in body
    body = re.sub(r'\\(toprule|midrule|bottomrule|hline)(\[[^\]]*\])?', '', body)
    rows = []
    # split rows on top-level \\
    depth = 0
    cur = ''
    i = 0
    while i < len(body):
        c = body[i]
        if c == '{': depth += 1
        elif c == '}': depth -= 1
        if c == '\\' and body[i:i + 2] == '\\\\' and depth == 0:
            rows.append(cur); cur = ''; i += 2; continue
        if c == '\\':
            cur += body[i:i + 2]; i += 2; continue
        cur += c
        i += 1
    if cur.strip():
        rows.append(cur)
    out = []
    for r in rows:
        if not r.strip():
            continue
        cells = []
        depth = 0
        cur = ''
        j = 0
        while j < len(r):
            c = r[j]
            if c == '\\':
                cur += r[j:j + 2]; j += 2; continue
            if c == '{': depth += 1
            elif c == '}': depth -= 1
            if c == '&' and depth == 0:
                cells.append(cur); cur = ''; j += 1; continue
            cur += c
            j += 1
        cells.append(cur)
        out.append([inline(c) for c in cells])
    return out, has_header


def parse_blocks(s, ctx, level=0):
    """sequence of blocks from a frame/column body"""
    blocks = []
    text = ''

    def flush():
        nonlocal text
        t = text
        text = ''
        # split paragraphs on blank lines / \par
        for para in re.split(r'\n\s*\n|\\par\b', t):
            runs = inline(para)
            if runs and plain(runs).strip():
                blocks.append({'type': 'para', 'runs': runs})

    i = 0
    while i < len(s):
        m = re.compile(r'\\begin\{(itemize|enumerate|tabularx|tabular|lstlisting|semiverbatim|tikzpicture|center|columns|column)\}'
                       r'|\\(sub|Q|colorbox|includegraphics|resizebox)\b').search(s, i)
        if not m:
            text += s[i:]
            break
        text += s[i:m.start()]
        i = m.end()
        env = m.group(1)
        cmd = m.group(2)
        if env:
            if env in ('center',):
                end, after = find_env_end(s, env, i)
                flush()
                inner = parse_blocks(s[i:end], ctx, level)
                for b in inner:
                    if b['type'] == 'para':
                        b['align'] = 'center'
                blocks.extend(inner)
                i = after
                continue
            if env == 'columns':
                _, i = read_opt(s, i)
                end, after = find_env_end(s, env, i)
                flush()
                cols = []
                inner = s[i:end]
                for cm in re.finditer(r'\\begin\{column\}', inner):
                    w, k = read_arg(inner, cm.end())
                    cend, _ = find_env_end(inner, 'column', k)
                    frac = float(re.match(r'([\d.]+)', w).group(1)) if re.match(r'[\d.]', w) else 0.5
                    cols.append({'width': frac, 'blocks': parse_blocks(inner[k:cend], ctx)})
                    # skip nested columns found inside (none in our decks)
                blocks.append({'type': 'columns', 'cols': cols})
                i = after
                continue
            if env == 'column':
                _, i = read_arg(s, i)
                continue
            if env in ('itemize', 'enumerate'):
                _, i = read_opt(s, i)
                end, after = find_env_end(s, env, i)
                flush()
                blocks.append(parse_list(s[i:end], 'bullet' if env == 'itemize' else 'number', level, ctx))
                i = after
                continue
            if env in ('tabularx', 'tabular'):
                if env == 'tabularx':
                    _, i = read_arg(s, i)
                spec, i = read_arg(s, i)
                end, after = find_env_end(s, env, i)
                flush()
                cols = re.findall(r'p\{([\d.]+)cm\}|([lcrXY])', spec)
                rows, hdr = parse_table(s[i:end])
                blocks.append({'type': 'table', 'rows': rows, 'header': hdr,
                               'spec': [a or b for a, b in cols]})
                i = after
                continue
            if env in ('lstlisting', 'semiverbatim'):
                opt, i = read_opt(s, i)
                end, after = find_env_end(s, env, i)
                flush()
                code = s[i:end].strip('\n')
                if env == 'semiverbatim':
                    code = code.replace('\\{', '{').replace('\\}', '}')
                    code = re.sub(r'\\[a-z]+size', '', code).strip('\n')
                lang = 'py' if opt and 'py' in opt else 'c'
                blocks.append({'type': 'code', 'code': code, 'lang': lang})
                i = after
                continue
            if env == 'tikzpicture':
                start = m.start()
                end, after = find_env_end(s, env, i)
                flush()
                src = s[start:after]
                fn = '%s_tikz%02d' % (ctx.deck, len(ctx.tikz) + 1)
                ctx.tikz.append((fn, src))
                blocks.append({'type': 'image', 'file': os.path.join(ctx.tikz_dir, fn + '.png'),
                               'width': None, 'tikz': True})
                i = after
                continue
        if cmd == 'sub':
            arg, i = read_arg(s, i)
            flush()
            blocks.append({'type': 'sub', 'runs': inline(arg)})
            continue
        if cmd == 'Q':
            arg, i = read_arg(s, i)
            flush()
            blocks.append({'type': 'q', 'runs': inline(arg)})
            continue
        if cmd == 'colorbox':
            _, i = read_arg(s, i)
            arg, i = read_arg(s, i)
            flush()
            blocks.append({'type': 'box', 'runs': inline(arg)})
            continue
        if cmd == 'includegraphics':
            opt, i = read_opt(s, i)
            arg, i = read_arg(s, i)
            flush()
            w = 1.0
            if opt:
                mm = re.search(r'width=([\d.]*)\\(linewidth|textwidth)', opt)
                if mm:
                    w = float(mm.group(1) or 1)
            blocks.append({'type': 'image', 'file': arg, 'width': w})
            continue
        if cmd == 'resizebox':
            w, i = read_arg(s, i)
            _, i = read_arg(s, i)
            arg, after = read_arg(s, i)
            flush()
            inner = parse_blocks(arg, ctx, level)
            frac = 1.0
            mm = re.match(r'([\d.]*)\\(textwidth|linewidth)', w.strip())
            if mm:
                frac = float(mm.group(1) or 1)
            for b in inner:
                if b['type'] == 'image':
                    b['width'] = frac
            blocks.extend(inner)
            i = after
            continue
    flush()
    return blocks


# ---------------------------------------------------------------- frames
def parse_deck(path, tikz_dir):
    src = strip_comments(open(path, encoding='utf-8').read())
    pre, body = src.split('\\begin{document}', 1)
    deck = os.path.splitext(os.path.basename(path))[0]
    ctx = Ctx(tikz_dir, deck)
    slides = []
    for m in re.finditer(r'\\begin\{frame\}', body):
        i = m.end()
        opt, i = read_opt(body, i)
        title = ''
        if i < len(body) and body[i] == '{':
            title, i = read_arg(body, i)
        end, _ = find_env_end(body, 'frame', i)
        content = body[i:end]
        plainfooter = '\\setbeamertemplate{footline}{}' in body[max(0, m.start() - 40):m.start()]
        if not title:
            # title / divider / demo frame: keep the text lines
            kind = 'cover'
            slides.append({'kind': kind, 'blocks': parse_blocks(content, ctx)})
            continue
        title = plain(inline(title))
        content = re.sub(r'^\s*\\relax', '', content)
        slides.append({'kind': 'content', 'title': title, 'blocks': parse_blocks(content, ctx)})
    return slides, ctx, pre


if __name__ == '__main__':
    deck, out, tikz_dir = sys.argv[1:4]
    os.makedirs(tikz_dir, exist_ok=True)
    slides, ctx, pre = parse_deck(deck, tikz_dir)
    json.dump({'slides': slides}, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    # write tikz sources for standalone rendering
    for fn, srcx in ctx.tikz:
        open(os.path.join(tikz_dir, fn + '.tikz'), 'w', encoding='utf-8').write(srcx)
    print(len(slides), 'slides,', len(ctx.tikz), 'tikz pictures')
