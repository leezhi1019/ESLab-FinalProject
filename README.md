# AirTaiko 空氣太鼓

EE3021 電工實驗（嵌入式系統）期末專題。兩塊 STM32 B-L475E-IOT01A 板子當作鼓棒，在空中揮動就能玩太鼓：板子用 LSM6DSL 加速度計＋陀螺儀偵測每一下敲擊、分出咚（DON）或咔（KA），透過 BLE 傳到電腦上的節奏遊戲判定。

成員：李健誌、黃琮堡、莊景皓

## 期末文件

- 書面報告：[`docs/final/report.pdf`](docs/final/report.pdf)（動機、作法、成果、參考資料）
- 簡報（三個版本，各有 `.tex`／`.pdf`／`.pptx`；`.pptx` 的備忘稿就是講稿）：
  - 最終版 32 頁：[`slides_v3_32p.pdf`](docs/final/slides_v3_32p.pdf)，講稿 [`script_v3_32p.pdf`](docs/final/script_v3_32p.pdf)
  - 詳細版 64 頁（含程式碼與完整 Q&A）：[`slides_v2_64p.pdf`](docs/final/slides_v2_64p.pdf)，講稿 [`script_v2_64p.pdf`](docs/final/script_v2_64p.pdf)
  - 初版 14 頁：[`slides_v1_14p.pdf`](docs/final/slides_v1_14p.pdf)
- 報告與講稿另有 Word 版（`.docx`）方便修改；LaTeX 是主要版本，轉檔工具在 `tools/beamer2pptx/`。
- 問答整理：[`docs/FAQ.md`](docs/FAQ.md)（也收在報告附錄 B）

## 怎麼玩

1. 兩支鼓棒開機（行動電源接 CN9、JP4 跳 5–6，或接 USB）。開機後會自動開始 BLE 廣播。
2. 在 Finder 雙擊 **`AirTaiko.command`**。第一次會自動建立 Python 環境（約 1 分鐘），之後直接開遊戲，並自動搜尋、連上兩支鼓棒。
   第一次雙擊如果 macOS 擋下來，改成按右鍵 → 打開。
3. 選歌（↑ ↓ 或滑鼠點），按空白鍵 → 靜止 3 秒 → 每支鼓棒各打 5 下咚、5 下咔（個人校準）→ 開始。

鍵盤也能玩：F / J 咚，D / K 咔。

## 資料夾

| 路徑 | 內容 |
|---|---|
| `firmware/AirTaiko/` | 鼓棒韌體（STM32CubeIDE 專案，FreeRTOS）。說明見其中的 README |
| `firmware/test/` | 在電腦上測試敲擊偵測演算法（`sh build.sh`） |
| `game/` | 遊戲（pygame）、判定、個人校準、自動產生譜面工具。說明見其中的 README |
| `tools/` | BLE 監看、序列埠資料紀錄、成果分析（`analyze_logs.py`） |
| `docs/` | 提案、簡報、報告；`docs/figures/` 是從遊戲紀錄算出的成果圖 |

歌曲因版權沒有放進 repo（只有自製的 `game/music/demo.ogg`）。其他歌可以用 `game/auto_chart.py` 從自己的音樂檔產生譜面。

## 成果（摘要，詳見 `docs/figures/summary.md`）

- 咚／咔分類準確率：71 %（第一版）→ **93 %**（加入個人校準後，4808 下）
- 打擊時間誤差：中位數 +4 ms，**88 %** 在 ±50 ms（良）內
- BLE 傳送抖動：中位數 0 ms，95 % 在 12.5 ms 內；遊戲使用板子的時間戳，抖動不影響判定
