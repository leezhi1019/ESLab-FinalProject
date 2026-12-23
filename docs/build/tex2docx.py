"""Convert our LaTeX report / speaker scripts to an editable Word file with pandoc.

The custom macros are rewritten to plain LaTeX first; tikz pictures are rendered to PNG.
usage: python tex2docx.py in.tex out.docx work_dir
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(__file__))
from parse_beamer import strip_comments, read_arg, find_env_end  # noqa: E402

STANDALONE = r"""\documentclass[12pt,border=3pt]{standalone}
\usepackage{fontspec}
@@FONTS@@
\usepackage{tikz,xcolor,amsmath}
\usetikzlibrary{positioning, arrows.meta, fit, backgrounds, calc}
\definecolor{taikored}{RGB}{200,45,35}
\definecolor{taikoblue}{RGB}{40,110,190}
\definecolor{ink}{RGB}{35,35,40}
\definecolor{quiet}{RGB}{110,110,118}
\definecolor{good}{RGB}{47,143,79}
\newcommand{\don}{{\color{taikored}\textbf{咚}}}
\newcommand{\ka}{{\color{taikoblue}\textbf{咔}}}
\begin{document}
@@BODY@@
\end{document}
""".replace('@@FONTS@@', open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts.tex'), encoding='utf-8').read())



def render_tikz(src_tex, png):
    """compile one tikzpicture (file content) to png with the deck fonts"""
    base = os.path.splitext(png)[0]
    open(base + '.tex', 'w', encoding='utf-8').write(STANDALONE.replace('@@BODY@@', src_tex))
    subprocess.run(['xelatex', '-interaction=nonstopmode', '-output-directory', os.path.dirname(base) or '.', base + '.tex'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(['pdftoppm', '-r', '300', '-png', '-singlefile', base + '.pdf', base], check=True)


def reference_docx(work):
    """pandoc's default reference.docx with 標楷體 (East Asian) + Times New Roman (Latin)"""
    import zipfile
    ref = os.path.join(work, 'reference.docx')
    data = subprocess.run(['pandoc', '--print-default-data-file', 'reference.docx'], capture_output=True, check=True).stdout
    open(ref + '.orig', 'wb').write(data)
    zin = zipfile.ZipFile(ref + '.orig')
    zout = zipfile.ZipFile(ref, 'w', zipfile.ZIP_DEFLATED)
    fonts = '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="標楷體" w:cs="Times New Roman" />'
    mono = '<w:rFonts w:ascii="Courier New" w:hAnsi="Courier New" w:eastAsia="標楷體" />'
    for item in zin.infolist():
        b = zin.read(item.filename)
        if item.filename == 'word/styles.xml':
            x = b.decode('utf-8')
            x = re.sub(r'<w:rFonts w:ascii="Consolas"[^>]*/>', mono, x)
            x = re.sub(r'<w:rFonts [^>]*Theme[^>]*/>', fonts, x)
            if '<w:rPrDefault><w:rPr>' in x:
                x = x.replace('<w:rPrDefault><w:rPr>', '<w:rPrDefault><w:rPr>' + fonts, 1)
            b = x.encode('utf-8')
        if item.filename == 'word/theme/theme1.xml':
            x = b.decode('utf-8')
            x = re.sub(r'<a:latin typeface="[^"]*"', '<a:latin typeface="Times New Roman"', x)
            x = re.sub(r'<a:ea typeface="[^"]*"', '<a:ea typeface="標楷體"', x)
            b = x.encode('utf-8')
        zout.writestr(item, b)
    zout.close()
    return ref


def replace_cmd(s, name, nargs, fn):
    out = ''
    i = 0
    pat = re.compile(r'\\' + name + r'(?![a-zA-Z])')
    while True:
        m = pat.search(s, i)
        if not m:
            return out + s[i:]
        out += s[i:m.start()]
        k = m.end()
        args = []
        for _ in range(nargs):
            a, k = read_arg(s, k)
            args.append(a)
        out += fn(*args)
        i = k


def main(src, dst, work):
    os.makedirs(work, exist_ok=True)
    s = strip_comments(open(src, encoding='utf-8').read())
    pre, body = s.split('\\begin{document}', 1)
    body = body.split('\\end{document}')[0]

    # tikz -> png
    n = 0
    while True:
        m = re.search(r'\\begin\{tikzpicture\}', body)
        if not m:
            break
        end, after = find_env_end(body, 'tikzpicture', m.end())
        n += 1
        name = os.path.join(work, 'fig%02d' % n)
        open(name + '.tex', 'w', encoding='utf-8').write(STANDALONE.replace('@@BODY@@', body[m.start():after]))
        subprocess.run(['xelatex', '-interaction=nonstopmode', '-output-directory', work, name + '.tex'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(['pdftoppm', '-r', '250', '-png', '-singlefile', name + '.pdf', name])
        body = body[:m.start()] + '\\includegraphics[width=\\linewidth]{%s.png}' % name + body[after:]
    body = re.sub(r'\\resizebox\{[^{}]*\}\{!\}\{%?\s*(\\includegraphics\[[^\]]*\]\{[^{}]*\})\s*\}', r'\1', body)

    # tables: pandoc cannot read >{..} / @{} column specs -> plain tabular
    def simple_tab(m):
        spec = m.group(2)
        spec = re.sub(r'@\{[^{}]*\}', '', spec)
        spec = re.sub(r'>\{(?:[^{}]|\{[^{}]*\})*\}', '', spec)
        spec = re.sub(r'p\{[^{}]*\}', 'l', spec)
        n = len(re.findall(r'[lcrXY]', spec))
        return '\\begin{tabular}{' + 'l' * n + '}'
    body = re.sub(r'\\begin\{tabularx\}\{([^{}]*)\}\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}', simple_tab, body)
    body = re.sub(r'\\begin\{tabular\}\{((?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*)\}',
                  lambda m: simple_tab(re.match(r'(.)(.*)', 'x' + m.group(1), re.S)), body)
    body = body.replace('\\end{tabularx}', '\\end{tabular}')

    # custom macros
    page = [0]

    def slide(title, time):
        page[0] += 1
        return '\n\\subsection*{第 %d 頁　%s（約 %s）}\n' % (page[0], title, time)
    body = replace_cmd(body, 'slide', 2, slide)
    body = replace_cmd(body, 'sect', 1, lambda a: '\n\\section*{%s}\n' % a)
    body = replace_cmd(body, 'look', 1, lambda a: '\n\n\\textit{【指著投影片】%s}\n\n' % a)
    body = replace_cmd(body, 'qa', 2, lambda q, a: '\n\n\\textbf{被問到「%s」}：%s\n\n' % (q, a))
    body = replace_cmd(body, 'faqq', 1, lambda q: '\n\n\\textbf{Q：%s}\n\n' % q)
    body = re.sub(r'\\don(?![a-zA-Z])\s*', r'\\textbf{咚}', body)
    body = re.sub(r'\\ka(?![a-zA-Z])\s*', r'\\textbf{咔}', body)
    body = re.sub(r'\\(tableofcontents|newpage|clearpage|appendix|sloppy|centering|thispagestyle\{[a-z]*\})', '', body)
    body = re.sub(r'\\begin\{figure\}\[[^\]]*\]', r'\\begin{figure}', body)
    body = re.sub(r'\\begin\{table\}\[[^\]]*\]', r'\\begin{table}', body)

    # title block (report uses a custom title page)
    meta = ''
    for key in ('title', 'author', 'date'):
        m = re.search('\\\\' + key + r'\{', pre)
        if m:
            arg, _ = read_arg(pre, m.end() - 1)
            arg = re.sub(r'\\\\\[[^\]]*\]', ' ', arg).replace('\\large', '').replace('\\small', '')
            meta += '\\%s{%s}\n' % (key, arg)
    doc = '\\documentclass{article}\n\\usepackage{graphicx}\n' + meta + '\\begin{document}\n' + body + '\n\\end{document}\n'
    tmp = os.path.join(work, 'clean.tex')
    open(tmp, 'w', encoding='utf-8').write(doc)
    figdir = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'figures'))
    subprocess.run(['pandoc', tmp, '-f', 'latex', '-o', dst, '--reference-doc', reference_docx(work), '--resource-path', '%s:%s:%s' % (figdir, work, os.path.dirname(src))],
                   check=True)


if __name__ == '__main__':
    main(*sys.argv[1:4])
