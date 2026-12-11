# Privacy Policy — Taiwan zh-TW QA / 隱私政策

Last updated / 最後更新：2026-12-12
Applies to / 適用版本：0.2.0 (scanning local-only; Polar license validation). If a future version changes any data flow, this policy and
the store data declarations will be updated **before** that version is
released.
Contact / 聯絡方式：https://timber585.gumroad.com

## English

### Summary

Taiwan zh-TW QA checks Traditional Chinese (Taiwan) wording **on your
device**. Scanning content is never uploaded. The only network request
is license verification: when you activate Pro (and for periodic
re-verification), your license key, organization ID and benefit ID are
sent to Polar (api.polar.sh). No page/pasted/selected content, settings,
analytics, ads or tracking are sent. The developer does not receive
your scanning content.

### What the extension handles, and where it stays

Everything below is processed locally in your browser and is never
transmitted to the developer or any third party in this version:

- **Page text you scan.** Only when you click **Scan**, the extension
  reads the visible text of the current tab (capped at 2,000 text
  segments, 500 characters each), checks it in the page, and shows the
  findings — including short context snippets and the page title — in
  the popup or side panel. It does not read other tabs, does not run
  in the background on pages, does not modify pages, and does not
  store the page text or the page URL.
- **Text you paste or select.** Pasted text / JSON (including the
  source↔target pair check) is checked locally, in a background worker
  inside the extension. If you use the right-click check, the browser
  hands the extension only the text you selected (first 50,000
  characters); it is kept in session storage where available (otherwise
  local storage) only until the popup or panel checks it; it stops
  being usable after 10 minutes and is deleted when consumed,
  swept, or on the next browser start. You can turn the right-click
  item off in Settings, which also deletes any pending selection.
- **Files you import.** A glossary or ignore-list file you choose in
  Settings is read locally in the browser, previewed, and only the
  entries you confirm (merge/replace) are saved. The file itself and
  its name are not stored or uploaded.
- **Settings and lists you create**, stored in the browser's local
  extension storage on this device: appearance, interface language,
  the right-click on/off choice, your ignored items (each stored as
  issue type + key + the flagged text, so the same item can be
  recognised later), your imported custom glossary, and — if you enter
  one — your license key, stored as entered; Settings only ever shows
  its last 4 characters. Two small mirrors of the appearance/language
  choices are kept in the extension's own local storage so pages open
  in the right theme/language without a flash. The extension does not
  use sync storage.
- **Moving work to the side panel.** When you open the side
  panel/sidebar from the popup, your current pasted text, source text,
  and results are handed over through session storage where available
  (otherwise local storage), are deleted when the panel reads them,
  and are ignored after 2 minutes (an unread copy is removed on
  the next panel open or by Clear all local data).
- **Files you export.** Report, ignore-list, and glossary exports are
  generated locally and downloaded to your device only when you click
  export. A report can contain the findings, context snippets, and the
  source label (for a page scan, the page title). Exported files are
  yours; the extension cannot delete them — manage them like any other
  download.

### License key and Polar verification

Pro activation sends only the license key (plus public organization/
benefit IDs) to Polar's customer-portal validate endpoint, after you
allow the optional api.polar.sh host permission. A cached entitlement
(key hash, validation time, expiry) is stored locally for offline
grace. Removing the local license deletes key and entitlement.

### Permissions, in one line each

- `activeTab` — access to the current tab only after you invoke the
  extension, so Scan can read that tab; no permanent site access.
- `scripting` — inject the bundled scanner into that tab when you
  click Scan; no remote code is ever loaded.
- `storage` — keep the settings and lists above on this device.
- `contextMenus` — one right-click item, shown only when text is
  selected; can be turned off in Settings.
- `sidePanel` (Edge/Chrome only; Firefox uses its built-in sidebar) —
  show the same local checker in the panel you open yourself.

There are no required host permissions and no always-on content
scripts. Optional host permission: `https://api.polar.sh/*`, requested
only when you click Activate Pro, for license verification only.

### Retention and your control

Local settings and lists stay until you change or delete them.
Settings offers: remove the license key, restore ignored items (one
by one or all), clear the custom glossary, turn off the right-click
item, and **Clear all local data**, which removes the license,
ignored items, custom glossary, appearance/language/right-click
settings, the appearance/language mirrors, and any pending
selection or panel handoff. Uninstalling normally removes
browser-managed extension data; exported files remain wherever you
saved them. Because
nothing is sent to the developer, there is no developer-side copy to
request, correct, or delete; exported files on your device remain
under your control. Data stored by the extension lives in your
browser profile; the extension applies no application-level
encryption to stored values — protect it as you protect the
profile itself.

### Changes

If data handling ever changes (for example, when license validation
is wired), this policy will be updated, with a new date above, before
the changed version is released, and the store listings' data
declarations will be updated to match.

---

## 繁體中文

### 摘要

Taiwan zh-TW QA 在**你的裝置上**檢查繁體中文（台灣）用語，掃描內容
不上傳。唯一網路請求是授權驗證：啟用 Pro（及定期重新驗證）時，授權碼
與公開的 organization/benefit ID 會送到 Polar（api.polar.sh）。頁面、
貼上、選取內容、設定、分析、廣告、追蹤都不送出。

### 擴充功能處理什麼、資料留在哪裡

以下全部在本機瀏覽器內處理，本版本不會傳送給開發者或任何第三方：

- **你掃描的頁面文字。** 只有你點擊「掃描」時，才讀取目前分頁的可見
  文字（上限 2,000 段、每段 500 字），在頁面內檢查，並在彈出視窗或
  側邊欄顯示結果（含簡短上下文片段與頁面標題）。不讀其他分頁、不在
  背景常駐於頁面、不修改頁面，也不儲存頁面文字或頁面網址。
- **你貼上或選取的文字。** 貼上的文字／JSON（含來源↔譯文配對檢查）
  在擴充功能內的背景 worker 本機檢查。若使用右鍵檢查，瀏覽器只把你
  選取的文字（前 50,000 字）交給擴充功能；它暫存在 session storage
  （若瀏覽器支援，否則 local storage），只保留到彈出視窗或側邊欄
  檢查完成；10 分鐘後失效，並在被取用、清理或下次瀏覽器啟動時刪除。你可在設定關閉右鍵項目，關閉時也
  會刪除待處理的選取文字。
- **你匯入的檔案。** 你在設定選擇的詞彙表或忽略清單檔案在本機讀取、
  先預覽，只有你確認（合併／取代）的項目會被儲存。檔案本身與檔名
  不會被儲存或上傳。
- **你的設定與清單**，存在此裝置的瀏覽器本機擴充功能儲存區：外觀、
  介面語言、右鍵開關、忽略項目（每項存為問題類型＋key＋被標記的
  文字，以便日後辨認同一項）、匯入的自訂詞彙表，以及——若你輸入——
  授權碼（依輸入內容儲存；設定頁只顯示最後 4 碼）。外觀／語言選擇
  另有兩份小鏡像存在擴充功能自己的 local storage，讓頁面開啟時不閃爍
  地套用正確主題／語言。本擴充功能不使用同步（sync）儲存區。
- **把工作移到側邊欄。** 從彈出視窗開啟側邊欄時，目前貼上的文字、
  來源文字與結果會經 session storage（若支援，否則 local storage）
  交接，側邊欄讀取後即刪除，2 分鐘後失效（未被讀取的副本會在下次
  開啟側邊欄或清除全部本機資料時移除）。
- **你匯出的檔案。** 報告、忽略清單與詞彙表匯出皆在本機產生，只有你
  點擊匯出時才下載到你的裝置。報告可能包含檢查結果、上下文片段與
  來源標籤（頁面掃描時為頁面標題）。匯出檔案屬於你，擴充功能無法
  刪除它們——請像其他下載檔案一樣自行管理。

### 授權碼與 Polar 驗證

啟用 Pro 只把授權碼（加公開 organization/benefit ID）送到 Polar 驗證
端點，且先經你允許選用的 api.polar.sh 權限。本機保存授權快取（授權碼
雜湊、驗證時間、到期）供離線寬限；移除本機授權即刪除授權碼與快取。

### 權限逐項說明

- `activeTab`——只有你啟動擴充功能後才存取目前分頁，讓掃描讀取該
  分頁；沒有永久網站存取權。
- `scripting`——點擊掃描時把內建掃描器送進該分頁；永不載入遠端程式碼。
- `storage`——把上述設定與清單保存在此裝置。
- `contextMenus`——一個右鍵項目，只在選取文字時出現；可在設定關閉。
- `sidePanel`（僅 Edge/Chrome；Firefox 用其內建 sidebar）——在你
  自己開啟的側邊欄顯示同一個本機檢查器。

本版本沒有必要 host 權限、沒有常駐內容腳本。選用權限：
`https://api.polar.sh/*`，只在你按啟用 Pro 時詢問，只用於驗證授權碼。

### 保存與你的控制

本機設定與清單會保留到你更改或刪除為止。設定頁提供：移除授權碼、
復原忽略項目（逐項或全部）、清除自訂詞彙表、關閉右鍵項目，以及
**清除全部本機資料**（移除授權、忽略項目、自訂詞彙表、外觀／語言／
右鍵設定、外觀／語言鏡像，以及任何待處理選取文字或側邊欄交接）。
解除安裝通常會移除瀏覽器管理的擴充功能資料；匯出檔案仍留在你儲存
的位置。由於沒有任何資料送給開發者，開發者端
沒有副本可供查詢、更正或刪除；你裝置上的匯出檔案由你自行管理。
擴充功能儲存的資料位於你的瀏覽器設定檔內，擴充功能不對儲存值做
應用層加密——請以保護瀏覽器設定檔的同等程度保護它。

### 變更

若資料處理方式日後改變（例如授權驗證接線），會在變更版釋出前更新
本政策（並更新上方日期），商店上架頁的資料宣告也會同步更新。
