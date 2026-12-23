# AirTaiko 空氣太鼓

**EE3021 電工實驗（嵌入式系統）期末專題**　李健誌、黃琮堡、莊景皓

兩塊 STM32 B-L475E-IOT01A 開發板當作左右鼓棒，在空中揮動、急停就是一次敲擊。板子用 FreeRTOS 即時讀取 LSM6DSL 加速度計與陀螺儀，在板上偵測敲擊、記下微秒級時間戳並分出咚（往下打）或咔（往側邊打），經 BLE 傳到電腦上自製的太鼓遊戲判定「良／可／不可」。

| 咚咔分類準確率 | 打擊時間誤差 | BLE 抖動（95 百分位） |
|:---:|:---:|:---:|
| 79 %（第一版）→ **93 %** | 中位數 **+4 ms**，88 % 在 ±50 ms 內 | **12.4 ms**，不影響判定 |

數據來自 147 場實際遊戲、13275 下打擊，由 `tools/analyze_logs.py` 自動計算，見 [`docs/figures/summary.md`](docs/figures/summary.md)。

## 期末文件

| 文件 | PDF | 可編輯版 |
|---|---|---|
| 書面報告（動機、作法、成果、參考資料） | [AirTaiko_report.pdf](docs/final/report/AirTaiko_report.pdf) | `.docx`、`.tex` |
| 期末簡報（32 頁） | [AirTaiko_slides.pdf](docs/final/slides/AirTaiko_slides.pdf) | `.pptx`（備忘稿就是講稿）、`.tex` |
| 講稿 | [AirTaiko_script.pdf](docs/final/script/AirTaiko_script.pdf) | `.docx`、`.tex` |
| 問答整理 | [FAQ.md](docs/FAQ.md) | 也收在報告附錄 B |

其他版本（64 頁詳細版、14 頁初版）、提案與每週計畫見 [`docs/`](docs/README.md)。

## 怎麼玩

1. 兩支鼓棒開機：行動電源接 CN9、JP4 跳 5–6（或直接接 USB），開機後自動 BLE 廣播。
2. 在 Mac 的 Finder 雙擊 **`AirTaiko.command`**。第一次會自動建立 Python 環境（約 1 分鐘），之後直接開遊戲並連上兩支鼓棒。macOS 擋下來的話，改按右鍵 → 打開。
3. 選歌（↑ ↓ 或滑鼠點）→ 空白鍵 → 靜止 3 秒 → 每支鼓棒各打 5 下咚、5 下咔（個人校準）→ 開始。

鍵盤也能玩：F／J 咚、D／K 咔。左右手拿反了在選歌畫面按 S。

## 資料夾

```
AirTaiko.command        雙擊開遊戲（建立 Python 環境、啟動 game/taiko_game.py）
firmware/
  AirTaiko/             鼓棒韌體：STM32CubeIDE 專案（FreeRTOS、BLE、敲擊偵測）
  test/                 在電腦上測試偵測演算法：單元測試、重跑錄下的資料
game/                   太鼓遊戲（pygame）、判定、個人校準、譜面與自動產生譜面
tools/                  BLE 監看、序列埠紀錄、成果分析（analyze_logs.py）
docs/
  final/                期末報告、簡報、講稿
  proposal/             提案、提案簡報、每週計畫
  figures/              成果圖與 UI 截圖（報告與簡報共用）
  build/                文件建置腳本：LaTeX → PDF／PowerPoint／Word
  FAQ.md                問答整理
```

各資料夾的詳細說明：[韌體](firmware/AirTaiko/README.md)、[遊戲](game/README.md)、[文件](docs/README.md)。

## 開發

| 做什麼 | 怎麼做 |
|---|---|
| 燒錄韌體 | STM32CubeIDE 匯入 `firmware/AirTaiko`，JP4 跳 1–2、USB 接 CN7，Run As → STM32 C/C++ Application。兩塊燒同一份 |
| 測試偵測演算法 | `sh firmware/test/build.sh`（26 個單元測試） |
| 測試判定邏輯 | `python game/test_judge.py` |
| 重算成果數據與圖 | `python tools/analyze_logs.py`（讀 `game/logs/`，輸出到 `docs/figures/`） |
| 重建所有文件 | `sh docs/build/build_all.sh` |

歌曲因版權沒有放進 repo，只有程式合成的 `game/music/demo.ogg`；其他歌可以用 `game/auto_chart.py` 從自己的音樂檔產生譜面。遊戲紀錄（`game/logs/`）與左右手設定（`game/sticks.json`）只存在本機。
