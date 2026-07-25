# Protocol Gaps — chatmux Telegram adapter

> **Internal working document, written in Chinese.** It is the build log of how the
> adapter protocol was hardened: every place the v0.1 protocol turned out to encode a
> LINE-specific assumption, found by writing this adapter from the spec alone (a
> different language, a different repo, deliberately without reading the LINE adapter's
> source). Kept in the repo for provenance, not as user documentation — nothing here is
> needed to run or use the adapter. The protocol itself is documented in English at
> [chatmux/docs/adapter-protocol.md](https://github.com/echoedinvoker/chatmux/blob/main/docs/adapter-protocol.md).

Development 過程中發現的協定（adapter-protocol.md）缺口紀錄。Phase 6 審計的輸入。

## 分類

- **fix-protocol**：協定本身有 LINE 特有假設，需修改協定使之通用
- **adapter-workaround**：平台語義差異，由 adapter 自行轉換，協定不改
- **fix-core**：core 實作有 LINE 特有假設（非協定問題），需修改 core 程式碼
- **defer**：存在但 MVP 不處理，記錄供未來版本
- **已修**：在開發過程中已修復

## 完整缺口清單

### A. 協定結構層（adapter 位置、啟動、配置）

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |
|--------|------|----------|--------------|---------|-------|
| G6 | 協定假設 adapter 在 monorepo 內 | `src/adapters/<platform>/index.ts` | 獨立 repo + 獨立語言（Python） | fix-protocol：改為「任意位置的獨立程式」 | 2 |
| G7 | `data_dir` 子目錄慣例未文件化 | LINE adapter 自己 join `adapters/line` | Telegram adapter 用 `$data_dir/adapters/telegram/` 存 session 檔 | fix-protocol：文件補充 adapter 應在 `data_dir/adapters/<platform>/` 下建自己的子目錄 | 2 |
| G-new-1 | `--auth` 獨立登入流程不在協定範圍 | LINE adapter 用 stdin 互動（QR 碼/authToken），與 JSON-RPC 共用 stdin | Telegram adapter 需分離：`--auth` 模式獨立跑互動登入，正式模式用 session 檔自動重連 | fix-protocol：加入「首次 auth 可能需要獨立互動流程」的說明 | 2 |
| G-new-2 | Python stdout pipe 緩衝 | Node.js stdout 預設行緩衝 | Python stdout 在 pipe 模式下預設區塊緩衝，需 `reconfigure(line_buffering=True)` | fix-protocol：加入「非 Node.js adapter 注意 stdout 緩衝模式」提醒 | 0 |
| G-new-3 | adapters.json 的 env 欄位不在協定中 | LINE adapter 不需額外 env（monorepo 內直接讀 .env） | Telegram adapter 需 API_ID/API_HASH 透過 per-adapter env 注入 | fix-protocol：文件補充「外部 adapter 的環境變數透過 config.env 注入」 | 1 |

### B. 資料模型層（contacts、chats、message_boxes）

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |
|--------|------|----------|--------------|---------|-------|
| G1 | `get_message_boxes` 是 LINE 專有概念 | LINE 的 messageBoxes = 有訊息的對話列表，get_chats 和 get_message_boxes 來源不同 | Telegram `get_dialogs()` 直接回傳所有有訊息的對話（= get_chats + message_boxes 合一），get_message_boxes 回傳與 get_chats 相同結果 | fix-protocol：合併進 `get_chats` 或設為 optional | 3 |
| G2 | Chat type enum 缺 `"channel"` | LINE 沒有 broadcast channel 概念；SQLite CHECK constraint 只允許 `direct/group/room` | Telegram 有 broadcast Channel（`Channel` + `megagroup=False`），MVP 跳過 | defer：MVP 不處理；v0.2 考慮加 `type: "channel"` 到協定 + 更新 SQLite CHECK | 3 |
| G-new-5 | get_contacts 在 Telegram 回傳 0 個 | LINE 有明確的好友列表（1799 contacts） | Telegram `get_contacts()` 只回傳手機通訊錄中的聯絡人（結果為 0），大部分 DM 對象不在其中。群組 sender display_name 要靠 entity cache 查 | adapter-workaround：backfill 的 sender 查詢用 `msg.get_sender()` 而非 contacts map | 3 |
| G-new-8 | coldStart `isGroup` 判斷用 LINE-specific ID 前綴 | daemon.ts:309 `box.id.startsWith("c")` — LINE 的群組 ID 以 `c` 開頭、DM 以 `u` 開頭 | Telegram ID 是純數字（如 `"123456789"`），永遠不以 `c` 開頭 → 所有 message_box 都被 fallback 分類為 `direct` | fix-core：`isGroup` 判斷不應依賴 ID 前綴，應在 get_message_boxes response 中回傳 `type` 欄位或查 chats 表（實務影響低——get_chats 先跑，大部分 chat 已正確入庫） | 6 |
| G-new-11 | get_message_boxes response 格式與協定不一致 | 協定文件定義 response 有 `{"chats": [...]}` 包裝 | daemon.ts 實際 cast 為 raw array `{ id, lastDeliveredTime }[]`；LINE 和 Telegram adapter 都回傳 raw array。協定寫的 `chats` 包裝從未被實作 | fix-protocol：修正文件，將 get_message_boxes response 改為實際使用的 raw array 格式（或如果 G1 裁決合併到 get_chats，此 gap 自然消失） | 6 |

### C. 事件層（event、unsend、send）

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |
|--------|------|----------|--------------|---------|-------|
| G3 | `read_receipt` 語義差異 | LINE 已讀是「對話讀到某時間點」（`read_up_to: timestamp`） | Telegram 已讀是 per-message-id（`ReadHistory`）；且 Telethon 的 read receipt event 不易穩定取得 | defer：MVP 不映射 read_receipt，Telegram adapter 的 `supported_events` 不含 `read_receipt` | — |
| G5 | `unsend` 一 event 多 message_id | LINE 的 unsend 是一對一（一個 event 撤回一則訊息） | Telegram `MessageDeleted` 可帶多個 deleted_ids，adapter 對每個 id 各發一個 unsend notification | adapter-workaround：Telegram adapter 拆成多個 notification | 4 |
| G8 | unsend event 缺 chat 歸屬（私聊） | LINE unsend 有 chat context | Telegram `MessageDeleted` 在私聊中常不帶 `chat_id`（Telethon 已知限制），adapter 靜默跳過並 stderr 警告 | defer：MVP 只處理有 chat_id 的 delete event。**2026-07-25 重新評估**：protocol v0.5 讓 core 真的套用 unsend 之後，這個 defer 從「無感」變成使用者看得到的缺口——**群組收回會顯示，私聊收回完全沒反應**。仍不修：要支援得放寬 core 對 unsend 的 `chat.platform_id` 必填規則，並先證明 Telegram 私聊 message id 跨 dialog 唯一，屬協定層語意改動 | 4 |
| G-new-6 | send_message chat_id 前綴剝除責任未文件化 | LINE adapter 自己剝 `line:` 前綴 | Telegram adapter 自己剝 `telegram:` 前綴——core 不剝 | fix-protocol：文件明確寫「adapter 負責從 chat_id 剝除 `platform:` 前綴」 | 4 |
| G-new-9 | event 缺 `raw` 欄位 | LINE adapter 在 event 中附 `raw: { ... }` 保留平台原始資料 | Telegram adapter 的 `message_to_event()` 未附 `raw` 欄位（Telethon Message 物件含 circular ref，直接 JSON 化會 crash） | adapter-workaround：暫不附 raw（協定 raw 是 optional debug 用途），v0.2 考慮萃取可序列化子集 | 6 |
| G-new-10 | unsend event timestamp 語義 | LINE unsend event 有實際 timestamp（撤回動作的時間） | Telegram `MessageDeleted` 無 timestamp，adapter 硬寫 `timestamp: 0` | fix-protocol：clarify unsend event 的 timestamp 可為 0 或 null（代表平台未提供），core 應容忍 | 6 |
| G-new-12 | chat_id 格式跨方法不一致 | 一致（LINE adapter 內部自行處理） | `backfill` 收到 raw `platform_id`（無前綴，daemon.ts:356），`send_message` 收到 `"telegram:123456"`（有前綴，tools.ts:241） | fix-protocol：統一——要嘛所有 core→adapter request 的 chat_id 都帶前綴（adapter 統一剝），要嘛都不帶（core 統一剝）。建議統一為**不帶前綴**（core 負責剝），因為 adapter 不需要知道自己的 platform prefix | 6 |

### D. 測試與文件層

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |
|--------|------|----------|--------------|---------|-------|
| G9 | testing.md 黃金範本 spawn callback 需參考 daemon.ts | LINE test 寫在 monorepo 內，spawn callback 直接複製 daemon.ts | Telegram test 一樣需要 daemon.ts 的 spawn wiring pattern，testing.md 只說「參考 daemon.ts」未自含程式碼 | fix-protocol：testing.md 應內嵌 spawn callback 範例程式碼，使文件自足 | 5 |
| G-new-7 | testing.md 跑法含 LINE-specific 概念 | 提到 IOSIPAD device slot、`pgrep -f 'line-tui'`、QR 碼 | Telegram 無 device slot（MTProto 支援多並發 session），停 daemon 原因是 SQLite session 檔鎖而非 device slot | fix-protocol：跑法改為通用說明 + per-platform 注意事項 | 5 |

### E. 已修復

| Gap ID | 描述 | 修復內容 | Phase |
|--------|------|---------|-------|
| G-new-4 | coldStart contacts SQL 硬編碼 `'line'` | Phase 1 daemon.ts 重構，改用 `platform` 變數 | 3（發現）/ 1（修復） |
| G4 | `platform_id` 格式預設字串 | 不是問題：協定只要求字串，Telegram `str(id)` 即可 | — |

## Phase 6.2 裁決

裁決原則：傾向 fix-protocol（使協定真正通用），除非 fix 會破壞 LINE adapter 現有行為。

### A. 協定結構層

| Gap | 裁決 | 理由 | LINE 影響 | 改動範圍 |
|-----|------|------|----------|---------|
| G6 | **fix-protocol** | 「如何寫一個新 Adapter」必須移除 monorepo 假設。Telegram 已證明外部 repo + 外部語言可行 | 無（純文字修改） | adapter-protocol.md §如何寫一個新 Adapter |
| G7 | **fix-protocol** | 慣例存在但未記載。新 adapter 作者必須知道資料存放位置 | 無（記載已存在的慣例） | adapter-protocol.md §initialize |
| G-new-1 | **fix-protocol** | JSON-RPC stdin 與互動登入 stdin 衝突是結構性問題。所有非 headless 登入的平台都會遇到 | 無（LINE 現行 stdin 共用模式仍可用，但文件提供替代方案） | adapter-protocol.md 新增 §Auth 策略 |
| G-new-2 | **fix-protocol** | Python/Go/Rust 等語言 stdout pipe 預設不行緩衝。第一個非 Node adapter 就踩到 | 無 | adapter-protocol.md §傳輸層 加 Note |
| G-new-3 | **fix-protocol** | 外部 adapter 需要平台 API key。現行做法（adapters.json env）有效但未記載 | 無 | adapter-protocol.md 新增 §Adapter 配置（adapters.json） |

### B. 資料模型層

| Gap | 裁決 | 理由 | LINE 影響 | 改動範圍 |
|-----|------|------|----------|---------|
| G1 | **fix-protocol** — `get_message_boxes` 改為 **optional** | Telegram 的 get_dialogs 已包含 message_boxes 功能。強制要求所有 adapter 實作一個 LINE 專有的方法不合理。改為 optional：adapter 回 -32601 (method not found) → core 跳過，直接用 get_chats 結果做 backfill 排序 | 無（LINE adapter 仍支援，core 只是加了 fallback） | adapter-protocol.md §get_message_boxes 加 optional 標記；daemon.ts coldStart 加 try-catch fallback |
| G2 | **defer** | broadcast channel 語義太不同（單向），MVP 不值得處理 | 無 | 協定加 defer note |
| G-new-5 | **adapter-workaround** + fix-protocol（wording） | Telegram 的 contact 模型根本不同。adapter 已正確用 `msg.get_sender()` 解決。但協定描述「所有可見聯絡人」太 LINE-centric | 無 | adapter-protocol.md §get_contacts 改措辭為「平台定義的聯絡人」 |
| G-new-8 | **fix-core** — 條件性修復 | `isGroup = box.id.startsWith("c")` 是 LINE ID 格式假設。如果 G1 讓 get_message_boxes optional 且 Telegram 不實作，此 gap 對 Telegram 無害。但為未來 adapter 仍應修。修法：查 chats 表的 type 而非靠 ID 前綴 | 無（行為不變，只是判斷邏輯更 robust） | daemon.ts coldStart get_message_boxes 區塊 |
| G-new-11 | **fix-protocol** — 被 G1 吸收 | get_message_boxes response 格式與文件不一致。如果 G1 讓它 optional，直接修正文件為實際格式（raw array）+ optional 標記即可 | 無 | adapter-protocol.md §get_message_boxes |

### C. 事件層

| Gap | 裁決 | 理由 | LINE 影響 | 改動範圍 |
|-----|------|------|----------|---------|
| G3 | **defer** | LINE read_receipt = timestamp-based，Telegram = per-message-id。語義差異太大，強行統一會讓兩邊都不準 | 無 | 協定加 defer note |
| G5 | **adapter-workaround** | 協定的 one-event-one-unsend 模型是正確的通用設計。Telegram adapter 拆成多個 notification 是正確的 adapter 行為 | 無 | 不改協定 |
| G8 | **defer** | Telethon 限制，非協定問題 | 無 | 不改協定 |
| G-new-6 | **fix-protocol + fix-core** — 被 G-new-12 吸收 | 見 G-new-12。統一解決 prefix 問題後，adapter 不再需要自己剝 | 見 G-new-12 | 見 G-new-12 |
| G-new-9 | **adapter-workaround** + fix-protocol（clarify） | Telethon Message 含 circular ref，無法直接 JSON 化。raw 本就是 debug 用途 | 無 | adapter-protocol.md §event 標記 `raw` 為選填 |
| G-new-10 | **fix-protocol** | unsend event 無 timestamp 是正常情況（平台不提供）。協定應容忍 | 無 | adapter-protocol.md §Event Type Enum unsend 行加 note |
| G-new-12 | **fix-core + fix-protocol** — 統一 chat_id 為 raw platform_id | 核心裁決：**core 負責 routing，core 負責剝 prefix**。所有 core→adapter request 的 chat_id 都是 raw `platform_id`（不帶 `platform:` 前綴）。tools.ts `handleSendMessage` 在轉發前剝 prefix。backfill 已是 raw，不動。兩邊 adapter 移除各自的 prefix 剝除邏輯 | **Breaking**：LINE adapter send_message handler 需移除 `line:` prefix 剝除邏輯（一行刪除） | tools.ts send_message + adapter-protocol.md §send_message + LINE adapter + Telegram adapter |

### D. 測試與文件層

| Gap | 裁決 | 理由 | LINE 影響 | 改動範圍 |
|-----|------|------|----------|---------|
| G9 | **fix-protocol** | testing.md 必須自足——「照文件蓋 adapter」是核心交付物之一 | 無 | testing.md 內嵌 spawn callback 範例 |
| G-new-7 | **fix-protocol** | device slot / IOSIPAD / QR 碼都是 LINE 專有概念 | 無 | testing.md 改為通用 + per-platform 注意事項 |

### 統計

- **fix-protocol**（修協定文件）：G6, G7, G-new-1, G-new-2, G-new-3, G1, G-new-5(wording), G-new-9(clarify), G-new-10, G-new-11, G9, G-new-7 = **12 條**
- **fix-core**（修 core 程式碼）：G-new-8, G-new-12(含G-new-6) = **2 條**
- **adapter-workaround**（adapter 自行處理）：G-new-5, G5, G-new-9 = **3 條**
- **defer**（MVP 不處理）：G2, G3, G8 = **3 條**
- **已修**：G-new-4, G4 = **2 條**
- **Breaking change**：G-new-12 — LINE adapter send_message 需移除 prefix 剝除（一行刪除）

---

## 實際裁決結果回寫（protocol v0.3，2026-07-25）

v0.2 的裁決落地時只改了文件、沒有測試守衛，三個缺口被 [[chatmux 協定 v0.2 泛化缺口閉環]] 重新打開並閉環。以下是**實作後的真實狀態**，取代上表中的計畫性描述。

| Gap | v0.2 裁決 | v0.3 實際結果 |
|-----|----------|--------------|
| **G1** | get_message_boxes 改 optional，core 回 -32601 時「直接用 get_chats 結果做 backfill 排序」 | **裁決本身 under-specified，已補**。`get_chats` response schema 當時**沒有任何時間欄位**，承諾的 fallback 照著做不出來——誠實回 -32601 的 adapter 會拿到全部 `last_message_at = NULL`，500 則冷啟動預算花在隨機對話上。v0.3 為 `get_chats` 新增 optional `last_message_at`（ms epoch）補上排序訊號。另：core 的偵測原本比對**錯誤訊息文字**（`errMsg.includes("-32601")`），第三方 adapter 換措辭就失效，已改讀 JSON-RPC `error.code`，並有測試守衛（措辭無關 + 非 -32601 不被誤吞）|
| **G-new-8** | fix-core「查 chats 表的 type 而非靠 ID 前綴」 | **實作偏離裁決，已改為直接刪除**。v0.2 把 SELECT 從 `id` 擴成 `id, type`，但取回的 `type` **一行都沒用到**；真正取代 `startsWith("c")` 的是 insert 分支的 `contactName ? "direct" : "group"`——**用一個新的平台假設換掉舊的**。v0.3 認定 `chats.type` 是 `NOT NULL CHECK`、沒有誠實的值可猜，因此**整個 insert 分支刪除**：`get_chats` 是 chat 存在性與 type 的唯一權威，未被 `get_chats` 回報的 message box 跳過並 WARN。未使用的 `SELECT id, type` 一併收掉 |
| **G-new-11** | 被 G1 吸收，修正文件為 raw array | 維持。文件已為 raw array + optional |
| **G-new-5** | 「Telegram `get_contacts()` 回傳 0 個」 | ⚠️ **描述有誤，實際是壞的**。乾淨 data dir 冷啟動實測：`'TelegramClient' object has no attribute 'get_contacts'`——這個方法**不存在於 Telethon client**，每次冷啟動直接 throw。這反過來成為 G-new-8 的最強證據（**冷啟動時序上** contacts 對 telegram 是空的——`get_contacts` throw 在 `get_message_boxes` 之前 → 舊啟發式會把每個 Telegram 私聊判成 group）。⚠️ **覆核修正（7/25）**：「contacts 表從來沒被填過／是空的」是**過度宣稱**。live DB 實測 `telegram` 有 **43 筆** contacts（LINE 1805），來源是 core 的 event-path upsert（`src/core/storage/sqlite.ts:84`，每則訊息的 sender 都 upsert），與 `get_contacts` 無關。缺口真正的形狀是**覆蓋率限於「曾出現在已同步訊息裡的人」**——從未講過話的 Telegram 聯絡人不會進表，`get_contacts` 該提供的 eager 全量清單缺席。**尚未修復**，屬獨立缺口（嚴重度低於原記載） |

### Telegram adapter 本次改動

- **移除 `get_message_boxes`**（`main.py` import + wrapper + 註冊、`handlers.py` function、對應測試）。它原本是 `get_dialogs()` 的第二份包裝，與自己的 `get_chats` 同源——LINE 專有概念不是被消除，是被**複製到第二個平台**。刪掉才讓 optional fallback 路徑第一次真的被壓測
- **`handle_get_chats` 新增 `last_message_at`**（`dialog.date` → ms epoch，無 date 時回 `None` 不回 `0`）

### 驗證方式（乾淨 data dir，非現有 data dir）

現有 DB 的 telegram chats 已有舊的 `last_message_at`（過去 get_message_boxes 寫入的），在現有 data dir 上跑會**看起來一切正常**、排序退化看不出來。因此完成判定用臨時 `CHATMUX_DATA_DIR` 真冷啟動：30/30 chats 有非 null `last_message_at`、0 筆 epoch-0 偽值、實際 backfill 順序與 `ORDER BY last_message_at DESC` 前五名逐位相同。
