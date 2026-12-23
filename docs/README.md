# 文件

所有文件都以 LaTeX 為主要版本（中文標楷體、英文 Times New Roman），PDF、PowerPoint、Word 都由它產生。

## 期末（`final/`）

| 文件 | 說明 | 檔案 |
|---|---|---|
| **書面報告** | 動機、系統、作法、成果、設計變更、討論、參考資料；附錄為使用方式與常見問題 | `report/AirTaiko_report` `.pdf` `.docx` `.tex` |
| **簡報（32 頁）** | 上台用的版本，第 30–32 頁為備用問答 | `slides/AirTaiko_slides` `.pdf` `.pptx` `.tex` |
| 簡報詳細版（64 頁） | 含名詞解釋、9 頁程式碼與完整問答 | `slides/AirTaiko_slides_detailed` `.pdf` `.pptx` `.tex` |
| 簡報初版（14 頁） | 第一次上台的版本，保留原樣作紀錄 | `slides/AirTaiko_slides_v1` `.pdf` `.pptx` `.tex` |
| **講稿** | 對照 32 頁簡報，逐頁可照念，標明三人分段 | `script/AirTaiko_script` `.pdf` `.docx` `.tex` |
| 講稿詳細版 | 對照 64 頁簡報 | `script/AirTaiko_script_detailed` `.pdf` `.docx` `.tex` |

`.pptx` 的備忘稿就是對應的講稿。`.pptx`／`.docx` 由 LaTeX 轉出，直接修改它們之後就和 `.tex` 不同步了。

## 提案（`proposal/`）

| 檔案 | 說明 |
|---|---|
| `proposal.pdf` | 期末專題提案書 |
| `proposal_slides.pdf` | 提案簡報（LaTeX 版） |
| `proposal_slides_google.pdf` | 提案簡報（Google Slides 版） |
| `weekly_plan.pdf` | 每週工作計畫 |

## 其他

- `figures/`：成果圖（`tools/analyze_logs.py` 產生）、`summary.md`（所有數字）、遊戲畫面截圖。
- `FAQ.md`：問答整理，也收在報告附錄 B。
- `build/`：建置腳本。

## 重建文件

```bash
sh docs/build/build_all.sh          # 全部
sh docs/build/build_all.sh pdf      # 只有 PDF（需要 XeLaTeX，以及標楷體 BiauKaiTC、Times New Roman）
sh docs/build/build_all.sh office   # 只有 PowerPoint／Word（需要 node + pptxgenjs + jszip、pandoc）
```

| 檔案 | 用途 |
|---|---|
| `fonts.tex` | 字型設定：有 xeCJK 時用 xeCJK，沒有時以字元類別切換字型 |
| `parse_beamer.py` | 讀 beamer 投影片，轉成每頁的內容結構 |
| `render_tikz.py` | 把投影片裡的 tikz 圖畫成 PNG |
| `script_notes.py` | 把講稿每一段放進對應投影片的備忘稿 |
| `render_pptx.js` | 產生可編輯的 PowerPoint |
| `tex2docx.py` | 報告、講稿轉 Word（pandoc） |
