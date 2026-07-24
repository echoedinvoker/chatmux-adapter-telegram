# Protocol Gaps — chatmux Telegram adapter

Development 過程中發現的協定（adapter-protocol.md）缺口紀錄。Phase 6 審計的輸入。

## Format

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |

## Gaps

| Gap ID | 描述 | LINE 行為 | Telegram 行為 | 裁決方向 | Phase |
|--------|------|----------|--------------|---------|-------|
| G6 | 協定假設 adapter 在 monorepo 內 | `src/adapters/<platform>/index.ts` | 獨立 repo + 獨立語言（Python） | fix-protocol：改為「任意位置的獨立程式」 | 2 |
| G7 | `data_dir` 子目錄慣例未文件化 | LINE adapter 自己 join `adapters/line` | Telegram adapter 用 `$data_dir/adapters/telegram/` 存 session 檔 | fix-protocol：文件補充 adapter 應在 `data_dir/adapters/<platform>/` 下建自己的子目錄 | 2 |
| G-new-1 | `--auth` 獨立登入流程不在協定範圍 | LINE adapter 用 stdin 互動（QR 碼/authToken），與 JSON-RPC 共用 stdin | Telegram adapter 需分離：`--auth` 模式獨立跑互動登入，正式模式用 session 檔自動重連 | fix-protocol：加入「首次 auth 可能需要獨立互動流程」的說明 | 2 |
| G-new-2 | Python stdout pipe 緩衝 | Node.js stdout 預設行緩衝 | Python stdout 在 pipe 模式下預設區塊緩衝，需 `reconfigure(line_buffering=True)` | fix-protocol：加入「非 Node.js adapter 注意 stdout 緩衝模式」提醒 | 0 |
| G-new-3 | adapters.json 的 env 欄位不在協定中 | LINE adapter 不需額外 env（monorepo 內直接讀 .env） | Telegram adapter 需 API_ID/API_HASH 透過 per-adapter env 注入 | fix-protocol：文件補充「外部 adapter 的環境變數透過 config.env 注入」 | 1 |
| G1 | `get_message_boxes` 是 LINE 專有概念 | LINE 的 messageBoxes = 有訊息的對話列表，get_chats 和 get_message_boxes 來源不同 | Telegram `get_dialogs()` 直接回傳所有有訊息的對話（= get_chats + message_boxes 合一），get_message_boxes 回傳與 get_chats 相同結果 | fix-protocol：合併進 `get_chats` 或設為 optional | 3 |
| G-new-4 | coldStart 的 contacts SQL 用硬編碼 'line' | `VALUES ('line', ?, ?)` | Telegram 需要 parametrize platform 欄位——Phase 1 已修改 daemon.ts 使用 `platform` 變數 | 已修（Phase 1 daemon.ts 重構） | 3 |
| G-new-5 | get_contacts 在 Telegram 回傳 0 個 | LINE 有明確的好友列表（1799 contacts） | Telegram `get_contacts()` 只回傳手機通訊錄中的聯絡人（結果為 0），大部分 DM 對象不在其中。群組 sender display_name 要靠 entity cache 查 | adapter-workaround：backfill 的 sender 查詢用 `msg.get_sender()` 而非 contacts map | 3 |
| G5 | `unsend` 一 event 多 message_id | LINE 的 unsend 是一對一（一個 event 撤回一則訊息） | Telegram `MessageDeleted` 可帶多個 deleted_ids，adapter 對每個 id 各發一個 unsend notification | adapter-workaround：Telegram adapter 拆成多個 notification | 4 |
| G8 | unsend event 的 chat 歸屬資訊 | LINE unsend 有 chat context | Telegram `MessageDeleted` 在私聊中常不帶 `chat_id`（Telethon 已知限制），adapter 靜默跳過並 stderr 警告 | defer：MVP 只處理有 chat_id 的 delete event | 4 |
| G-new-6 | send_message 的 chat_id 前綴剝除責任 | LINE adapter 自己剝 `line:` 前綴 | Telegram adapter 自己剝 `telegram:` 前綴——core 不剝（協定設計：每個 adapter 自己負責） | 不是 gap，是設計——但文件未明確說明「adapter 負責剝前綴」 | 4 |
| G9 | testing.md 黃金範本 spawn callback 需參考 daemon.ts | LINE test 寫在 monorepo 內，spawn callback 直接複製 daemon.ts | Telegram test 一樣需要 daemon.ts 的 spawn wiring pattern，testing.md 只說「參考 daemon.ts」未自含程式碼 | fix-protocol：testing.md 應內嵌 spawn callback 範例程式碼，使文件自足 | 5 |
| G-new-7 | testing.md 跑法含 LINE-specific 概念 | 提到 IOSIPAD device slot、`pgrep -f 'line-tui'`、QR 碼 | Telegram 無 device slot（MTProto 支援多並發 session），停 daemon 原因是 SQLite session 檔鎖而非 device slot | fix-protocol：跑法改為通用說明 + per-platform 注意事項 | 5 |
