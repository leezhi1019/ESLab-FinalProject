# beamer2pptx

把 `docs/final/` 的 LaTeX 簡報、講稿與報告轉成可以直接編輯的 PowerPoint／Word 檔。

- 字型：中文標楷體（BiauKaiTC／Windows 的「標楷體」）、英文 Times New Roman；字型檔不放在 repo。
- 簡報 → `.pptx`：文字、表格、程式碼都是可編輯的文字框；tikz 圖轉成圖片；講稿放在每頁的「備忘稿」。
- 報告、講稿 → `.docx`（pandoc）。

```bash
# 簡報（第二個參數是講稿，會放進備忘稿；14 頁版沒有講稿）
python tools/beamer2pptx/parse_beamer.py docs/final/slides_v3_32p.tex /tmp/v3.json /tmp/tikz
# 先把 /tmp/tikz/*.tikz 各自包成 standalone 編譯成同名 .png（見 tex2docx.py 的 STANDALONE）
python tools/beamer2pptx/script_notes.py /tmp/v3.json docs/figures docs/final/script_v3_32p.tex
PPTX_SKILL=... node tools/beamer2pptx/render_pptx.js /tmp/v3.json docs/final/slides_v3_32p.pptx "AirTaiko 期末簡報"

# 報告／講稿
python tools/beamer2pptx/tex2docx.py docs/final/report.tex docs/final/report.docx /tmp/work
```

LaTeX 原始檔是主要版本；改了 `.tex` 之後重新產生 `.pptx`／`.docx` 即可。直接改 `.pptx`／`.docx` 的話，記得那份就跟 `.tex` 分開了。
