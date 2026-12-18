# AirTaiko 鼓棒韌體（STM32 B-L475E-IOT01A）

以 HW4（BLE GATT server）為基礎改寫。每塊板子是一支鼓棒：以 416 Hz 讀取 LSM6DSL 的加速度計和陀螺儀，在板子上偵測敲擊並分出咚或咔，再用 BLE notify 把打擊事件送到電腦。

```
LSM6DSL --INT1 資料就緒 (416 Hz)--> EXTI11 --semaphore--> TASK_SENSOR --queue--> TASK_DSP --queue--> TASK_BLE ~~BLE~~> 電腦
          <------------- I2C2 400 kHz（一次讀 12 bytes）-------------
```

> 狀態：程式已經對照專案裡的 HAL、BlueNRG、FreeRTOS 標頭檔做過完整的語法和型別檢查，敲擊偵測演算法也通過電腦上的合成資料測試。**還沒有在板子上實際燒錄跑過**，第一次燒錄請照下面「測試步驟」一步一步確認。

## 匯入 CubeIDE

1. File → Import → General → Existing Projects into Workspace，選 `repo/firmware/AirTaiko`。專案名稱是 `AirTaiko`，可以跟 HW4 放在同一個 workspace。
2. Build（槌子圖示），再用 Run 燒錄。第一次 Run 會自動產生 launch 設定。

## 左手還是右手

| 開機方式 | 鼓棒 | BLE 名稱 |
|---|---|---|
| 直接按 RESET | 左 | `TAIKO-L` |
| **按住藍色 USER 鍵**再按 RESET | 右 | `TAIKO-R` |

開機後再按一下 USER 鍵，可以切換 LOG 模式（把原始資料用 UART 串流出來）。

## 任務設計（FreeRTOS，CMSIS-RTOS v2）

| Task | 優先權 | 觸發 | 工作 |
|---|---|---|---|
| `TASK_SENSOR` | High | LSM6DSL 資料就緒中斷 → `drdySem` | 中斷裡用 DWT 記下時間（µs），task 讀 6 軸資料放進 `sampleQueue` |
| `TASK_DSP` | AboveNormal | `sampleQueue` | `hit_detect.c` 偵測敲擊，打擊事件放進 `hitQueue`；LOG 模式下輸出 CSV |
| `TASK_BLE` | Normal | `hitQueue`（最多等 5 ms） | 收到打擊事件立刻 notify；平常處理廣播、連線、CONFIG 寫入 |

只有 `TASK_BLE` 會操作 BlueNRG，所以不需要 HW4 的 `bleMutex`。這個 mutex 還留在 `.ioc` 和程式裡，但沒有使用。

## 敲擊偵測（`Core/Src/hit_detect.c`，v0）

1. 估計重力方向（哪邊是上面），扣掉後得到動態加速度 `|a − g|`。**只有板子真的靜止時才更新**（轉速 < 20 dps、|a| 在 1 g ± 60 mg 內，持續 0.24 秒）。**12/15 加上校正**：遊戲每首歌開始前會送校正指令，板子把接下來 0.3 秒的加速度平均當作「上面」，這段時間不偵測打擊。原因是板子只記得最後一次靜止時的方向（例如放在桌上時），拿起來沒有靜止就會整場用錯的方向，每次分錯的方式都不一樣。11/26 的紀錄發現，舊規則（轉速 < 50 dps 就更新）會把兩下之間手的移動算進重力，打一陣子後「上面」就歪掉，所有咚都變成咔，要停 2 秒才恢復。
2. 超過門檻就開始追這個尖峰，**用峰值的時間當作打擊時間**，所以輕敲和重敲的時間判定一致。DON 和 KA 各有門檻（預設 DON 2500 mg、KA 2100 mg），因為側揮停下的力道通常比較小。峰值之後 4 個樣本（約 10 ms）內就會確認。
3. 陀螺儀檢查：角速度要低於最近最大值的 75%，代表「旋轉正在停下來」。KA 另外要求停下前真的有揮（轉速超過 300 dps），否則隨便晃動也會被當成 KA。這樣可以排除「開始揮」時產生的尖峰。
4. **用陀螺儀的旋轉軸分咚咔**：看的是**敲擊那一刻被煞住的轉動**（停下前的角速度減停下後的角速度）。往下甩是繞水平軸轉（像點頭）→ **咚**；側揮是繞垂直軸轉（像搖頭），旋轉軸和垂直方向夾角在 60° 以內 → **咔**。咚咔交替時，咚常常是「從側邊收回」加「往下甩」同時發生；只看最快那一刻的轉動會混到收回的橫向轉動，被誤判成咔（11/26 的紀錄：28 個咚有 15 個被誤判）。看「被煞住的轉動」，持續中的橫向動作就會抵消。咚的旋轉軸但加速度往下推，是舉起鼓棒停在最高點，不算。
5. 不重複觸發的規則：咚之後 80 ms 內什麼都不算（回彈）；咔之後，咚只要隔 40 ms 就可以觸發（咔常常是咚的預備動作）；咔之後 600 ms 內，方向相反的咔是「手收回來」，不算。

所有參數都是初估值，要用 LOG 模式錄資料再調整。`../test/replay` 可以在電腦上用錄好的資料重跑偵測，不用重新燒錄（先執行 `sh ../test/build.sh` 編譯）。

## BLE GATT

| | UUID | 屬性 | 內容（little endian） |
|---|---|---|---|
| Service | `a17a0000-7a1c-4b2e-9f3d-5c6e7f8a9b00` | | 鼓棒服務 |
| HIT | `a17a0001-…` | Read、Notify | 19 bytes：`uint8 stick`（0 左 1 右）、`uint8 type`（1 咚 2 咔）、`uint16 peak_mg`、`uint32 t_us`（板子時間）、`uint16 seq`、`uint8 axis_cos`（被煞住的轉動軸和垂直方向夾角的 cos ×100，用來分類，255 = 不明）、`int16 wx wy wz`（被煞住的角速度，0.1 dps）、`uint8 swing_cos`（最快轉動的軸，參考用）、`int8 spike_cos`（停下時加速度方向和「往上」的夾角 cos ×100，有正負） |
| CONFIG | `a17a0002-…` | Read、Write | 9 bytes：`uint16 threshold_mg`（DON）、`uint16 refractory_ms`、`uint8 mode`（0 遊戲、1 LOG）、`uint16 ka_threshold_mg`（KA）、`uint16 ka_min_swing_dps`（KA 需要的揮動速度）。**只寫 1 byte `0xCA`** = 校正「上面」的方向（不改設定） |

連線後板子會要求 7.5–15 ms 的 connection interval。macOS 通常只給 15 ms，實際值會印在 UART 上。

## UART（ST-LINK 虛擬序列埠）

**鮑率 115200**（跟 HW4 一樣）。這塊板子的 ST-LINK 序列埠用 921600 會變亂碼，所以 LOG 模式的原始資料改用 19 bytes 的二進位封包傳送，要用 `tools/serial_logger.py` 接收，不能直接用 screen 看。

- 每次打擊：`#HIT,t_us,DON,peak_mg,seq,delay=…us,axis=…`，其中 delay 是從峰值到確認打擊的時間，axis 是旋轉軸和垂直方向夾角的 cos ×100（接近 0 是咚、接近 100 是咔）。
- 遊戲模式每 5 秒印一次狀態：取樣率、各佇列丟失的數量、被陀螺儀排除的尖峰數、連線狀態。
- LOG 模式：每個樣本一個二進位封包（`0xA5 0x5A`、`uint32 t_us`、6 個 `int16`、XOR 檢查碼），serial_logger.py 會轉成 CSV：`t_us,ax,ay,az,gx,gy,gz`，單位是 µs、mg、0.1 dps。

## 量延遲用的腳位

**Arduino D8（PB2）**：偵測到打擊時拉高，交給 BLE 送出後拉低。用邏輯分析儀量這段高電位的寬度，就是板上的處理延遲（延伸 HW5）。LED3/LED4（藍色 BLE 燈）每次打擊會閃 60 ms。

## 測試步驟（第一次燒錄）

1. 燒錄後用終端機開序列埠（鮑率 115200），例如 `screen /dev/cu.usbmodem* 115200`。應該看到：
   - `LSM6DSL WHO_AM_I = 0x6A`
   - `Advertising as "TAIKO-L"`
   - 每 5 秒一行 `[DSP] 416 Hz ...`。如果不是 416 Hz，表示資料就緒中斷有問題。
2. 揮動板子，看有沒有 `#HIT` 出現，咚和咔是否大致正確。
3. 安裝工具套件：`pip3 install -r ../../tools/requirements.txt`。
4. 執行 `python3 ../../tools/ble_monitor.py`，確認電腦收得到打擊事件，並看延遲抖動（jitter）有多大。
5. 按 USER 鍵進入 LOG 模式，執行 `python3 ../../tools/serial_logger.py --label don_你的名字`，錄一段揮擊資料，再用 `plot_log.py` 看波形、決定門檻。

## 從 HW4 改了什麼

- `acc_sensor.c/h` 換成 `imu_lsm6dsl.c/h`：416 Hz、±16 g、±2000 dps、資料就緒中斷改成脈衝模式。
- `hw4_app.h` 換成 `taiko_app.h`。
- 新增 `hit_detect.c/h`，`gatt_db`、`sensor`、`app_bluenrg_ms` 改成鼓棒服務。
- `main.c` 改成三個 task，I2C2 從 100 kHz 改成 400 kHz（`.ioc` 也一起改了）。
