# multisim-spice-mcp

**讓 AI 助理幫你設計、模擬、量測電路。任何作業系統都能用，不需要 Multisim 授權，做好的電路可以直接交給 NI Multisim。**

[![CI](https://github.com/Sharkeeeeeee/multisim-spice-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Sharkeeeeeee/multisim-spice-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-informational)
![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-informational)

[English](README.md) · 繁體中文

```
你：  幫我設計截止頻率 1 kHz 的 RC 低通濾波器，驗證一下，再給我可以貼進 Multisim 的東西。

AI：  get_template("rc_lowpass", {r: "1.6k", c: "100n"})
      simulate(..., {"type": "ac"})            -> -3 dB 在 995 Hz，該點相位 -45°
      sweep_parameter(C1 = 68n, 100n, 150n)    -> 1.46 kHz / 995 Hz / 663 Hz
      monte_carlo(R ±5 %, C ±10 %)             -> 995 Hz ± 38 Hz (1σ)，99 % 落在 900 Hz–1.1 kHz
      plot(...)                                -> 標出 -3 dB 點的波德圖圖片
      to_multisim(...)                         -> Arbitrary SPICE Block 文字 + .cir 檔
```

現有的 Multisim MCP 大多是直接操作 Multisim 介面，所以只能在裝了正版 Multisim 14 的 Windows 上用。這個專案改用開源的 SPICE 引擎 **[ngspice](https://ngspice.sourceforge.io/)** 來跑電路，Mac、Linux、CI、學校電腦都能用。要放進 Multisim 時，它會產生 Multisim 吃得下的網表。如果你的 Windows 有裝 Multisim，它也能開啟 `.ms14` 檔、改元件值，並把網表匯出回來。

- **SPICE 能跑的都能模擬：** 工作點（OP）、DC 掃描、AC（波德圖）、暫態。結果會整理成 AI 看得懂的摘要，而不是一萬筆原始資料。
- **像實驗室儀器一樣量測：** RMS、峰對峰值、上升/下降時間、過衝、安定時間、頻率、-3 dB 頻寬、指定頻率的增益/相位、單位增益頻率、相位邊限。
- **模擬前先抓錯：** 沒接地、浮接節點、節點沒有直流路徑到地、缺 `.model`/`.subckt`、元件名稱重複、電壓源並聯，還有「第一行一定是標題」這個經典陷阱。
- **13 個實驗課常見電路範本**，附課本公式手算結果可以對照：分壓器、RC/RLC 濾波器、運算放大器、整流器、稽納穩壓、LED 驅動、BJT 共射極放大器、弛張振盪器。
- **參數掃描：** 「C1 換成 10n、100n、1µ 時頻寬會怎樣？」一次呼叫就有答案，元件或 `.param` 都可以掃。
- **公差分析（蒙地卡羅）：** 電阻 ±5 %、電容 ±10 % 隨機變動，算出平均、標準差、百分位數，以及符合規格的良率。
- **直接看圖：** 波形圖、波德圖（標出 -3 dB 點），以圖片回傳給 AI 直接顯示。
- **Multisim 雙向互通：** 正確轉換 `4.7kΩ`、`10µF`、`1MΩ` 這類寫法（SPICE 會把 `1M` 當成 1 *毫*歐姆），`GND` 轉成節點 0，並產生可貼進 Multisim「Arbitrary SPICE Block」的網表。
- **預設安全：** 網表中的 `.control` 區塊會被移除，因為它可以執行 shell 指令。

> 本專案與 NI 無關，也未經 NI 背書。Multisim 是 National Instruments 的商標。

## 安裝

1. **安裝 ngspice**（免費）：

   | 系統 | 指令 |
   | --- | --- |
   | macOS | `brew install ngspice` |
   | Debian / Ubuntu | `sudo apt install ngspice` |
   | Fedora | `sudo dnf install ngspice` |
   | Windows | 從 [ngspice.sourceforge.io](https://ngspice.sourceforge.io/download.html) 下載 `ngspice-*_64.7z`，解壓到 `C:\Spice64`（會自動找到），或把 `NGSPICE_PATH` 設成 `ngspice_con.exe` 的路徑 |

2. **把 server 加進你的 MCP 用戶端。** 使用 [uv](https://docs.astral.sh/uv/) 就不用另外安裝任何東西。

   **Claude Code**

   ```sh
   claude mcp add multisim-spice -- uvx --from git+https://github.com/Sharkeeeeeee/multisim-spice-mcp multisim-spice-mcp
   ```

   **Claude Desktop、Cursor、Windsurf**（`claude_desktop_config.json`、`~/.cursor/mcp.json` 等）

   ```json
   {
     "mcpServers": {
       "multisim-spice": {
         "command": "uvx",
         "args": ["--from", "git+https://github.com/Sharkeeeeeee/multisim-spice-mcp", "multisim-spice-mcp"]
       }
     }
   }
   ```

   **VS Code**（`.vscode/mcp.json`）

   ```json
   {
     "servers": {
       "multisim-spice": {
         "command": "uvx",
         "args": ["--from", "git+https://github.com/Sharkeeeeeee/multisim-spice-mcp", "multisim-spice-mcp"]
       }
     }
   }
   ```

   要畫圖的話加上 `plot` extra：`uvx --from "multisim-spice-mcp[plot] @ git+https://github.com/Sharkeeeeeee/multisim-spice-mcp" multisim-spice-mcp`。

   也可以用 pip：`pip install "multisim-spice-mcp[plot] @ git+https://github.com/Sharkeeeeeee/multisim-spice-mcp"`，指令填 `multisim-spice-mcp`。Windows 上要用 Multisim 工具的話加上 `windows` extra：`pip install "multisim-spice-mcp[windows] @ git+https://github.com/Sharkeeeeeee/multisim-spice-mcp"`。

3. 請 AI 執行 `backend_status`，確認有找到 ngspice。

## 工具一覽

| 工具 | 功能 |
| --- | --- |
| `backend_status` | 顯示可用的模擬器（ngspice 路徑與版本、Multisim COM）。 |
| `list_templates` / `get_template` | 範本電路，附參數、建議的分析方式和課本公式手算值。 |
| `validate_netlist` | 找出會讓 SPICE 失敗的錯誤，每一項都附白話修正建議。 |
| `parse_netlist` | 把元件、節點、模型、分析指令轉成 JSON。 |
| `build_netlist` | 從 JSON 元件清單產生網表（元件編號自動處理）。 |
| `simulate` | 執行 `op`、`dc`、`ac`、`tran`、`tf`（增益與輸入/輸出阻抗）或 `noise`，回傳精簡摘要和 `result_id`。 |
| `measure` | 對模擬結果做精確量測（見下方）。 |
| `sweep_parameter` | 對單一元件或 `.param` 的多個數值重複模擬，並逐一量測。 |
| `monte_carlo` | 元件公差分析：平均、標準差、最小/最大、5%/95% 百分位、對規格的良率，以及最差的幾組情況。 |
| `plot` | 把結果畫成波形圖（tran/dc）或波德圖（ac）並以 PNG 回傳，也可存成 PNG/SVG。需要 `plot` extra。 |
| `export_csv` | 匯出完整解析度的 CSV，可直接回傳或寫入檔案。 |
| `to_multisim` | 產生 Multisim Arbitrary SPICE Block 用的文字、完整 `.cir` 檔與操作步驟。 |
| `from_multisim` | 把 Multisim 風格的網表（`kΩ`、`µF`、`MΩ`、`GND`）轉成乾淨的 SPICE。 |
| `convert_value` | 解讀 SPICE 或 Multisim 寫法的數值（`1M`、`1MEG`、`1MΩ` 的差別）。 |
| `multisim_open`、`multisim_components`、`multisim_get_value`、`multisim_set_value`、`multisim_export_netlist`、`multisim_save` | **僅限 Windows + Multisim，實驗性功能。** 透過 NI Automation API 操作 Multisim，只在 Windows 上註冊。 |

**量測項目：** `max`、`min`、`peak_to_peak`、`average`、`rms`、`value_at`、`cross`、`rise_time`、`fall_time`、`frequency`、`overshoot`、`settling_time`；AC 結果另有 `gain_db_at`、`phase_at`、`bandwidth_3db`、`unity_gain_frequency`、`phase_margin`。都可以用 `start`/`stop` 指定區間。

**分析設定**可以用 dict 或 SPICE 指令：

```json
{"type": "op"}
{"type": "dc",   "source": "V1", "start": 0, "stop": 5, "step": 0.1}
{"type": "ac",   "sweep": "dec", "points": 20, "fstart": 10, "fstop": "1meg"}
{"type": "tran", "stop": "5m", "step": "1u"}
".tran 1u 5m"
".tf v(out) V1"                      （小訊號增益、輸入與輸出阻抗）
".noise v(out) V1 dec 10 10 100k"   （輸出與等效輸入雜訊總量）
```

執行前 `simulate` 也會檢查分析設定本身：DC 掃描的電源不存在、或 AC 分析卻沒有任何電源設定 `AC`，都會直接回報，而不是回傳一堆沒有意義的 0。

## 電路範本

| 名稱 | 電路 | 預設分析 |
| --- | --- | --- |
| `voltage_divider` | 兩電阻分壓 | op |
| `rc_lowpass`、`rc_highpass` | 一階 RC 濾波器 | ac |
| `rlc_series` | 串聯 RLC 帶通 | ac |
| `rc_step_response` | 電容充電 | tran |
| `inverting_amplifier`、`non_inverting_amplifier` | 運算放大器（單極點模型，GBW 1 MHz） | ac |
| `half_wave_rectifier`、`full_wave_bridge_rectifier` | 二極體整流加濾波電容 | tran |
| `zener_regulator` | 稽納二極體穩壓 | dc 掃描 |
| `led_driver` | LED 加限流電阻 | op |
| `common_emitter` | 分壓偏壓 NPN 共射極放大器 | ac |
| `rc_astable_comparator` | 運算放大器弛張振盪器 | tran |

測試會模擬每一個範本，主要範本也會和理論值比對：截止頻率與相位、共振頻率、RC 時間常數、放大倍率、振盪頻率。

## 搭配 Multisim 使用

**SPICE → Multisim。** `to_multisim` 會回傳兩樣東西：

1. `arbitrary_spice_block`：貼進 **Arbitrary SPICE Block** 元件（Place › Component，群組 *Basic*，系列 *BASIC_VIRTUAL*，或直接搜尋）。Multisim 會用自己的引擎模擬這段網表，在 Simulate › Analyses and simulation 選擇分析方式。
2. `cir_file`：完整的 SPICE 檔，可以跟設計檔放在一起，也能用其他 SPICE 工具開啟。

**Multisim → SPICE。** 把 Multisim 匯出的網表（或用 Multisim 寫法寫的網表）交給 `from_multisim`，它會列出每一個修改：

```
R1: value '1MΩ' -> '1meg'      （SPICE 會把 1M 讀成 1 mΩ）
C1: value '10µF' -> '10u'
V1: ground node 'GND' -> 0
```

**直接操作 Multisim（Windows，實驗性）。** 安裝 Multisim 和 `pywin32` 後，`multisim_*` 工具會透過 NI Automation API（`MultisimInterface.MultisimApp`）開啟設計檔、列出元件、讀取和修改 R/L/C 值、存檔，以及匯出網表，並可在同一次呼叫中用 ngspice 模擬。NI 的 API 只涵蓋模擬功能，也沒有公開 Python 的函式簽名，所以這些工具是依照 NI 的成員列表和社群範例實作，目前只用模擬物件測試過，還沒在真正的 Multisim 上驗證。非常歡迎 Multisim 使用者回報問題。

## Server 幫你處理的 SPICE 陷阱

- **`M` 是毫（milli），`MEG` 才是百萬（mega）。** SPICE 裡 `1M` 等於 0.001。`convert_value` 和 `from_multisim` 會明確處理。
- **第一行永遠是標題。** 網表如果直接從 `R1 in out 1k` 開始，R1 會被默默吃掉；`validate_netlist` 會提醒你。
- **每個節點都要有直流路徑到地。** 只靠電容連接的節點會讓工作點計算失敗；驗證器會指出是哪個節點，並建議接一顆 100 MΩ 電阻到地。
- **模擬失敗會附提示。** 「singular matrix」、「timestep too small」、缺少模型等錯誤會用白話解釋，並附上 ngspice 記錄的最後幾行。

## 設定

| 環境變數 | 預設 | 說明 |
| --- | --- | --- |
| `NGSPICE_PATH` | 自動 | ngspice 執行檔路徑（Windows 上是 `ngspice_con.exe`）。 |
| `MULTISIM_SPICE_TIMEOUT` | `60` | 模擬逾時秒數。 |
| `MULTISIM_SPICE_COM` | 未設定 | 設成 `1` 可在非 Windows 系統註冊 Multisim 工具（僅供測試）。 |

`.include` 和 `.lib` 會直接交給 ngspice 處理；相對路徑以 `simulate` 的 `workdir` 參數為基準。請只引入你信任的檔案。

## 開發

```sh
git clone https://github.com/Sharkeeeeeee/multisim-spice-mcp
cd multisim-spice-mcp
pip install -e ".[dev]"
pytest              # 沒有 ngspice 時，需要它的測試會自動略過
ruff check src tests
```

CI 會在 Linux、macOS、Windows 上用 Python 3.10 和 3.13 執行測試，同時涵蓋 `mcp` 1.x 與 2.x，並包含一個透過 stdio 的端對端測試。

## 授權

[MIT](LICENSE)
