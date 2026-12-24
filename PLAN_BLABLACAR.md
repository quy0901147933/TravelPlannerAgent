# Kế hoạch triển khai BlaBlaCar Bus qua Edge CDP · B08, B10, B12–B13, B16–B19 (chuẩn bị B20)

**Kế hoạch triển khai chi tiết · 24/12/2026**

- **Trạng thái đầu vào hiện tại (đã kiểm chứng ngày 24/12/2026 trên Edge CDP `http://127.0.0.1:63127`):**
  - Windows Python (`travel-planner-edge` venv) mở tab mới tới `https://www.blablacar.fr/bus/routes/bruxelles-1/paris-2` nhận **`HTTP 200`**, không redirect bất thường.
  - `BrowserController.attach_provider()` đọc `state=active`, `controls=138`, `handoff=none`, `tab_open=True`.
  - Không gặp `HTTP 403`, không có CAPTCHA hiển thị, không có thông báo tạm dừng phiên (`unusual activity`). Có 2 iframe ẩn/trong suốt (`__tcfapiLocator` `0×0` và 1 iframe `opacity:0`) và banner cookie (*"Your privacy is important to us"*). Lượt kiểm tra dùng **0 Groq, 0 Tavily**.
- ** Eurostar và Accor đã hoàn tất B16–B19.** BlaBlaCar Bus là mảnh ghép cuối cùng của B19 trước khi chạy nghiệm thu liên hoàn **B20** (`Eurostar → Accor → BlaBlaCar → Eurostar → BlaBlaCar`) và chuyển sang **Task 16 (Supervisor)**.

Mục tiêu của kế hoạch này là dùng chính code dự án để điều khiển BlaBlaCar Bus qua Edge CDP từ đầu đến cuối: tự mở hoặc gắn tab được duyệt, từ chối cookie tùy chọn, điền tuyến/ngày/khách qua Policy, tra cứu **hai chiều** (`outbound` và `inbound`), lọc đúng hãng **`OUIBUS` (`BlaBlaCar Bus`)**, mở trang chi tiết chuyến để kiểm chứng giá nhóm và điều kiện theo **B12**, thử mở lại trong phiên sạch theo **B13**, lưu Guide tại `guide_storage/blablacar/workflow_v1.json`, chạy **Replay đổi ngày và đảo chiều với 0 Groq / 0 Tavily**, kiểm chứng **Repair** an toàn, và dừng tuyệt đối trước mọi bước đặt chỗ, nhập thông tin hành khách hoặc thanh toán (**B07**).

| Thứ tự | Mốc triển khai | Kết quả phải chứng minh | Điều kiện chuyển bước |
|---|---|---|---|
| **0 · Chuẩn bị & Khảo sát DOM (A0)** | Chốt baseline Git/test & khảo sát chỉ đọc trên tab Edge đang mở | Nắm chính xác DOM thật của banner cookie, form tìm kiếm, cơ chế điều hướng (`/search`), thẻ `#content-BUS` và trang chi tiết (`/trip`), **0 Groq / 0 Tavily** | Có đặc tả selector/URL thật đã loại token và fixture HTML sát DOM thật; không kích hoạt CAPTCHA/403 |
| **A · Controller, Policy & B16/B17** | Mở rộng `BrowserController`, Policy và bộ đọc `blablacar.py` / `blablacar_results.py` | Python + Policy tự mở trang, từ chối cookie, chọn gợi ý hai đầu tuyến, ngày, số người lớn, gửi tìm kiếm, phân loại đủ 5 trạng thái kết quả (gồm `no_matching_carrier`), mở chi tiết `/trip`, **0 Groq / 0 Tavily** | 1 lượt tra live qua Edge CDP khớp tuyến/ngày/khách, giữ tab mở, toàn bộ test offline (325+ test cũ + test mới) đạt |
| **B · Vòng lặp AI B18 BlaBlaCar** | `blablacar_loop.py` + `scripts/run_blablacar_b18.py` | Groq chọn thao tác trên form thật từ tập hành động đã lọc của Policy; Python điền giá trị tất định và đọc lại từng bước | 1 lượt live liền mạch đạt `verified` trong giới hạn bước/thời gian, **0 Tavily**, tab còn mở |
| **C · Workflow B19 Khứ hồi (Learn & Replay)** | `guide_storage.py` (`BlaBlaCarGuide`), `blablacar_workflow.py`, `scripts/run_blablacar_b19.py` | Tra đủ 2 chiều (`outbound` + `inbound`), đối chiếu giá thẻ `/search` với chi tiết `/trip` bằng `Decimal` (**tránh nhân đôi giá nhóm**), kiểm tra B12 & B13 phiên sạch, lưu `workflow_v1.json` | Learn **≤ 9 lượt Groq / 0 Tavily**; Replay #1 (đổi ngày) và Replay #2 (đảo chiều) đạt `verified` với **0 Groq / 0 Tavily / 0 token** |
| **D · Repair & Ca biên** | Kiểm chứng `repair_needed`, Repair có hồi quy 2 bố cục & các ca biên kết quả | Drift giao diện trong Replay dừng ngay với `repair_needed` (**0 Groq**); Repair học lại trong thư mục tạm, vượt qua hồi quy bố cục cũ + mới trước khi xuất `v2` (và giữ `v1` khi fail-closed) | Đủ bằng chứng offline + live/mô phỏng DOM trên tab thật; `guide_storage/blablacar/workflow_v1.json` chính thức giữ nguyên |
| **E · Bàn giao sang B20** | Biên bản `SPEC.md`, `PLAN.md` & kiểm tra tính độc lập Guide | Sẵn sàng chạy chuỗi `Eurostar → Accor → BlaBlaCar → Eurostar → BlaBlaCar` ở B20 | Không rò rỉ dữ liệu nhạy cảm, `git diff --check` sạch, không phá vỡ Eurostar/Accor và workflow B09–B11 cũ |

---

## 1. Các điểm quan trọng cần bổ sung (so với phác thảo 4 bước ban đầu)

Qua đối chiếu trực tiếp mã nguồn hiện tại (`controller.py`, `blablacar.py`, `workflow.py`, `replay.py`, `guide_storage.py`, `eurostar_workflow.py`, `accor_workflow.py`), có **8 điểm kỹ thuật cốt lõi** bắt buộc phải đưa vào kế hoạch để không gặp lỗi khi triển khai:

1. **Phân định ranh giới cứng Groq vs Python + Policy và cơ chế khứ hồi 2 chiều:**
   - **Ranh giới trách nhiệm (đồng nhất với Eurostar & Accor đã chốt):**
     - **Pha Biểu mẫu (Form — phạm vi duy nhất có Groq khi `learn`/`repair`):** Groq **chỉ** chọn thứ tự thao tác trên biểu mẫu tìm kiếm (điểm đi/đến khi chưa khớp yêu cầu, chọn ngày đi / ngày về tùy cấu trúc form thực tế khảo sát ở A0, chọn số hành khách, và bấm `submit_search`). Vai trò của Groq **kết thúc ngay tại `submit_search`**. Ngay trong pha biểu mẫu, các bước con tất định (từ chối cookie, chọn gợi ý khớp thành phố đã duyệt, bấm đúng ô ngày, bấm `+` đủ số người lớn, xác nhận đóng hộp thoại) do Python + Policy thực hiện (`learned_by: "python"`).
     - **Pha Kết quả & Chi tiết (Sau `submit_search` — 100% Python + Policy, 0 Groq ở mọi chế độ):** Toàn bộ các bước chờ và đọc `#content-BUS` trên `/search`, lọc hãng `OUIBUS`, chọn chuyến tối ưu, mở trang chi tiết `/trip`, đối chiếu giá nhóm/bến/giờ theo **B12**, thử phiên sạch theo **B13** và bàn giao tab theo **B07** đều do **Python + Policy** thực thi tất định, **tuyệt đối không gọi Groq để xem kết quả hay chọn chuyến**.
   - **Cơ chế khứ hồi 2 chiều của BlaBlaCar Bus:** Khác Eurostar (gom cả đi và về trong một giỏ vé trên `/search/fr-fr`), trên BlaBlaCar Bus (đối chiếu B08 và `workflow.py`), mỗi trang `/search?...&transport_type=BUS` và chi tiết `/trip?...` biểu diễn **một chiều di chuyển**. Ở bước A0 sẽ xác nhận trên form thật:
     - Nếu form tìm từng chiều một: ở lượt `Learn`, Groq học biểu mẫu ở chiều đi (`outbound`, dự kiến 3–6 lượt Groq, **≤ 9 lượt Groq**); chiều về (`inbound`) tái dùng ngay chuỗi bước biểu mẫu vừa học với tham số đảo tuyến + ngày về (**0 lượt Groq thêm**).
     - Nếu form trên `/bus/routes/...` hỗ trợ chọn cả ngày đi + ngày về trực tiếp trên 1 biểu mẫu: Groq chọn thao tác khách, ngày đi/về và bấm `submit_search` trong cùng 1 form (**≤ 9 lượt Groq**), sau đó Python + Policy đảm nhiệm toàn bộ phần đọc kết quả và mở chi tiết hai chiều.
     - Trong cả hai trường hợp, `run_blablacar_b19()` chỉ lưu `guide_storage/blablacar/workflow_v1.json` khi **cả hai chiều** (`outbound` và `inbound`) đều vượt qua kiểm chứng B12 + B13.
2. **Quy tắc giá nhóm — tuyệt đối tránh lỗi nhân đôi (`party_price * adults`):**
   - Khác với Eurostar (hiển thị đơn giá `per_adult` trên thẻ rồi nhân `adults`), thẻ kết quả `#content-BUS` của BlaBlaCar Bus hiển thị **tổng giá cho cả nhóm hành khách** (`party_eur_in_same_card`, ví dụ `39,98 EUR`, `49,98 EUR`, `99,98 EUR` cho 2 người lớn — đã xác nhận ở B08 và B12).
   - Trang chi tiết `/trip` thường hiển thị phân rã theo hành khách (ví dụ 2 dòng `49,99 EUR` hoặc `2 × 49,99 €`) cùng tổng thanh toán trước bước đặt chỗ.
   - Python phải đối chiếu bằng `Decimal`:
     - Chiều đi: `outbound_card_party_total == outbound_detail_party_total`.
     - Chiều về: `inbound_card_party_total == inbound_detail_party_total`.
     - Tổng khứ hồi cả nhóm: `round_trip_party_total = outbound_detail_party_total + inbound_detail_party_total` (+ phí bắt buộc chưa gồm nếu có). **Không bao giờ nhân `adults` lên trên một con số đã có `unit="per_party"` / `for_party`.**
3. **Bổ sung trạng thái `no_matching_carrier` và lọc chuyến nhiều chặng trong `blablacar.py`:**
   - Hiện tại `classify_bla_bus_panel()` chỉ trả `"results" | "no_trips" | "sold_out" | "read_error"`. Khi trang có 14 thẻ `BUSFOR` (như ca `Bruxelles → Lyon` ở B10) hoặc hãng khác mà không có `pro_partner_id=OUIBUS`, hàm hiện trả `"read_error"`, gây nhầm lẫn với lỗi hỏng DOM.
   - Cần mở rộng phân loại rõ 5 trạng thái sau khi trang hết `busy`:
     - `results`: có ít nhất 1 thẻ `OUIBUS` trực tiếp (1 chặng), khớp thành phố đi/đến, ngày và `requested_seats == adults`, trạng thái `listed` và có giá hợp lệ.
     - `sold_out`: có thẻ `OUIBUS` trực tiếp khớp điều kiện nhưng tất cả đều `complet` / `épuisé`.
     - `no_matching_carrier`: đọc được thẻ `/trip` hợp lệ trên `#content-BUS` (ví dụ `BUSFOR`, `FLiXBUS`, hoặc chỉ có chuyến nối chặng/khác điểm đầu-cuối) nhưng không có chuyến `OUIBUS` trực tiếp nào khớp yêu cầu.
     - `no_trips`: `link_count == 0` và văn bản panel khẳng định không có chuyến (`Aucun bus/trajet disponible/trouvé`).
     - `read_error`: thiếu `#content-BUS`, còn `busy` sau timeout, hoặc có link `/trip` nhưng không trích xuất được cấu trúc thẻ nào.
4. **Mở rộng `OriginRule` và cổng điều hướng CDP theo từng pha (thay vì chỉ `/bus`):**
   - Trong `controller.py` hiện tại, `_PROVIDER_ORIGINS["blablacar"]` mới chỉ cho phép `allowed_path_prefixes=("/bus",)`.
   - Luồng thật của BlaBlaCar đi qua 3 đường dẫn công khai trên cùng host `https://www.blablacar.fr`:
     1. Trang đầu vào: `/bus` hoặc `/bus/routes/...` (đã duyệt).
     2. Trang kết quả: `/search?...` (chỉ mở khóa đúng 1 lần khi form đã khớp điểm đi, điểm đến, ngày và số người lớn; kiểm tra `transport_type=BUS` hoặc tab/panel `#content-BUS`, ngày `db` và `seats` / `p{i}[ac]=adult`).
     3. Trang chi tiết chuyến: `/trip?...` (chỉ mở khóa đúng 1 lần cho đúng `trip_id` đã chọn, `pro_partner_id=OUIBUS`, `requested_seats=str(adults)`).
   - Chặn cứng mọi đường dẫn ngoài 3 pha trên: `/checkout`, `/payment`, `/booking`, `/passenger`, `/login`, `/register`, `/connect`, mọi request điều hướng `POST`, popup ngoài ý muốn, redirect sang domain khác và mọi nút mang nhãn đặt vé/thanh toán (*"Continuer"*, *"Réserver"*, *"Payer"*, *"Aller au paiement"*).
5. **Bảo toàn 100% tương thích ngược với code B09–B11:**
   - Không sửa phá hợp đồng của `data/browser_workflows/blablacar_bus.v1.json`, `v2.json`, `workflow.py`, `replay.py`, `repair.py` và các bộ test Chặng 3–4 đang chạy xanh.
   - Guide B19 mới đặt tại `guide_storage/blablacar/workflow_v1.json` thông qua `BlaBlaCarGuide` trong `guide_storage.py`, đồng bộ kiến trúc với `guide_storage/eurostar/` và `guide_storage/accor/`.
6. **Áp dụng ngay 4 bản vá ổn định vừa nghiệm thu ở Accor B19 (24/12/2026):**
   - Chạy `repair_regression()` và `save_blablacar_guide()` **bên ngoài khối `with BrowserController()`** (sau khi đã `handoff()` và đóng kết nối CDP) để triệt tiêu lỗi lồng Playwright Sync và tranh chấp tab CDP.
   - Gọi `wait_for_load_state("load", timeout=6000)` + chờ điều khiển biểu mẫu sẵn sàng sau `HTTP 200` trước khi Replay 0 Groq thao tác, tránh bấm hụt khi JS/React chưa hydrate xong.
   - Luôn lọc phần tử `is_visible()` khi xử lý cookie banner, gợi ý thành phố/bến, ô ngày trên lịch 2 tháng và nút tăng/giảm hành khách; kiểm tra popover đã mở hay chưa trước khi click để tránh bẫy toggle đóng ngược hộp thoại.
   - Dùng ngoại lệ có mã lỗi định danh `BlaBlaCarActionError(code)` (không ghi URL, DOM thô hay PII vào thông điệp lỗi) và luôn đặt `sys.stdout.reconfigure(encoding="utf-8")` ở đầu mọi CLI chạy trên Windows Python.
7. **Siết chặt B13 / B19.5 cho phiên sạch trên BlaBlaCar (kể cả khi phiên sạch bị `HTTP 403`):**
   - Phiên Playwright Chromium sạch (không mang hồ sơ Edge của người dùng) rất dễ nhận `HTTP 403` từ BlaBlaCar (đã gặp ở B10 và B16).
   - Phải xử lý giống chuẩn B19.5 Eurostar:
     - Phiên sạch gặp `HTTP 403`, `429`, CAPTCHA hoặc phiên tạm dừng → ghi `reopen_probe = "access_blocked"` / `reopen = "unverified"`, **tuyệt đối không đoán mò là `Đặt vé`**, đồng thời kiểm tra tab Edge gốc (`tab_open` & `tab_matches`) để trả quyết định bàn giao an toàn **`Tiếp tục trong tab đang mở`** (hoặc ghi rõ khả năng tiếp tục trên tab gốc).
     - Chỉ gắn **`Đặt vé`** khi `BrowserContext` sạch nhận `HTTP 200` trên URL `/trip` đã loại token phiên và xác nhận đầy đủ: đúng `trip_id` / giờ chạy, đúng thứ tự bến đi → bến đến, đúng ngày, đúng hãng `BlaBlaCar Bus` (`OUIBUS`), đúng số người lớn và đúng tổng giá nhóm mà không phải chọn lại.
8. **Kỷ luật vận hành chống kích hoạt Anti-bot / Unusual Activity trên Edge CDP:**
   - Không chạy vòng lặp thử-sai mù quáng trên website thật. Khảo sát DOM chỉ đọc **1 lần gọn gàng** trên tab đang mở, dựng fixture HTML cục bộ trên WSL để viết và test xong toàn bộ logic trước, rồi mới chạy các lượt nghiệm thu live có chủ đích (A → B18 → B19 Learn → Replay đổi ngày → Replay đảo chiều).
   - Ở bất kỳ bước nào nếu xuất hiện CAPTCHA hiển thị, `HTTP 403` hoặc thông báo tạm dừng phiên: dừng ngay lập tức theo **B07**, xóa snapshot thao tác, không gọi Groq, giữ nguyên tab mở cho Quý xử lý/xác nhận và chỉ tiếp tục khi được phép.

---

## 2. Chuẩn bị môi trường và mốc đối chiếu (Bước 0 & A0)

### 0.1. Baseline repository và môi trường chạy
- **Repository chính (WSL Ubuntu-22.04):** `/home/quy/projects/travel-planner` (UNC từ Windows: `\\wsl.localhost\Ubuntu-22.04\home\quy\projects\travel-planner`). Không sửa bản cũ tại `/mnt/d/Project Agent Travel Planner`.
- **Trước khi viết code:**
  - Ghi nhận `git status --short --branch`, commit `HEAD` (`6e1ed63`) và hash SHA-256 của `guide_storage/eurostar/workflow_v1.json` cùng `guide_storage/accor/workflow_v1.json` để đảm bảo cuối chặng không làm thay đổi tài sản của hai hãng đã nghiệm thu.
  - Chạy bộ test hồi quy offline hiện có trên WSL `.venv` (kèm `LD_LIBRARY_PATH` cho Chromium cục bộ) để xác nhận mốc **325/325 test xanh** trước khi sửa.
- **Môi trường live:** Windows Python trong venv `travel-planner-edge` gọi qua WSL interop tới cổng Edge CDP hiện hành (ví dụ `http://127.0.0.1:63127`, truyền qua tham số dòng lệnh, không hardcode cổng trong code).
- **Tuyến và bộ đầu vào nghiệm thu chuẩn (tất cả ngày phải lớn hơn ngày chạy thực tế):**
  - **Tuyến chuẩn:** `Bruxelles` ⇄ `Paris`, **2 người lớn** (`adults = 2`).
  - **Kỳ A (dùng cho bước A, B18 và B19 Learn):** Chiều đi `2027-01-07`, chiều về `2027-01-09` (khớp khung ngày đã nghiệm thu Eurostar/Accor để thuận tiện chạy liên hoàn ở B20).
  - **Kỳ B (dùng cho B19 Replay #1 — đổi ngày):** Chiều đi `2027-01-14`, chiều về `2027-01-16`, `Bruxelles` ⇄ `Paris`, 2 người lớn.
  - **Kỳ C (dùng cho B19 Replay #2 — đảo chiều):** Chiều đi `2027-01-14`, chiều về `2027-01-16`, `Paris` ⇄ `Bruxelles`, 2 người lớn.
  - *(Dự phòng thực tế: nếu một ngày cụ thể trên website thật hết chuyến `OUIBUS`, ghi biên bản trung thực trạng thái `no_trips` / `no_matching_carrier` / `sold_out` của ngày đó rồi chọn cặp ngày tương lai gần nhất có chuyến `OUIBUS` để hoàn tất kiểm chứng giá và mở lại.)*

### 0.2. Khảo sát DOM thật chỉ đọc trên tab đang mở (A0 — 0 Groq, 0 Tavily)
Thực hiện đúng một lượt đọc cấu trúc DOM đã lọc (không lấy cookie, storage hay token) trên tab `https://www.blablacar.fr/bus/routes/bruxelles-1/paris-2` đang mở sẵn ở cổng `63127` để chốt 5 thông tin thực tế trước khi code:
1. **Banner cookie:** Văn bản chính xác, role, `id`/`data-testid` của nút từ chối cookie tùy chọn (ví dụ *"Continue without accepting"* / *"Continuer sans accepter"* — chú ý trang đang hiển thị banner tiếng Anh dù đường dẫn `.fr`, nên danh sách nhãn cookie của BlaBlaCar phải bao phủ cả tiếng Anh và tiếng Pháp).
2. **Biểu mẫu tìm kiếm trên `/bus/routes/...`:**
   - Cấu trúc container giới hạn phạm vi form (tránh bấm nhầm link ở header/footer).
   - Các ô `Départ` / `Leaving from`, `Destination` / `Going to`: là `<input>` trực tiếp hay nút mở combobox/modal nhập chữ rồi chọn `role="option"` trong listbox gợi ý; chuỗi gợi ý chuẩn cho `Bruxelles` và `Paris` (thành phố chung hay bến cụ thể).
   - Ô ngày đi (và kiểm tra xem form bus có ô ngày về hay chỉ tìm 1 chiều/lượt): cấu trúc lịch, `aria-label` hoặc `data-date` của từng ngày, nút chuyển tháng.
   - Bộ chọn hành khách: nhãn mặc định (`1 passager` / `1 adult`...), nút tăng/giảm người lớn, nút xác nhận/đóng popover (nếu có).
   - Nút gửi tìm kiếm (`Rechercher` / `Search`) và cơ chế điều hướng khi bấm (full GET sang `/search?...` hay SPA `pushState`, danh sách query param thực tế mà form sinh ra như `fn`, `tn`, `fc`, `tc`, `db`, `seats`, `transport_type`, `p0[ac]`...).
3. **Trang kết quả `/search`:**
   - Kiểm tra xem khi đi từ form `/bus/routes/...`, trang đích mở thẳng tab `BUS` (`#content-BUS`) hay mặc định tab tổng hợp (`All` / `Covoiturage` + `Bus`) cần bấm chọn tab `Bus` hoặc lọc `#content-BUS`.
   - Kiểm tra cấu trúc thẻ chuyến hiện hành so với `_READ_BUS_PANEL` trong `blablacar.py` (`a[href*="/trip?"]`, `[id^="pricing-"]`, nhãn hãng `BlaBlaCar Bus` / `pro_partner_id=OUIBUS`, dấu hiệu chuyến trực tiếp vs có chuyển chặng, dấu hiệu `Complet`/`Épuisé`).
4. **Trang chi tiết chuyến `/trip`:**
   - Khi mở link `/trip?...` của một thẻ `OUIBUS` (hoặc click vào thẻ): cấu trúc DOM hiển thị **tên hãng**, **mã chuyến** (nếu hiển thị trên DOM ngoài URL `id=50326|...`), **ngày đi**, **giờ đi – bến đi**, **giờ đến – bến đến** (đúng thứ tự chiều đi), **số hành khách**, **chi tiết giá từng người / tổng nhóm**, **dòng thuế/phí hoặc điều kiện vé**, và **nút tiếp theo cần chặn trước đặt chỗ/thanh toán** (ví dụ *"Continuer"*).
5. **Trích xuất mẫu cấu trúc tối giản** để tạo bộ fixture HTML cục bộ trong `tests/fixtures/browser/` (đã loại sạch mọi script ngoài, URL tracking, session/token) phục vụ kiểm thử offline trên WSL.

---

## 3. Giai đoạn A — Mở rộng BrowserController, Policy và Bộ đọc BlaBlaCar (0 Groq, 0 Tavily)

### A1. Phân tách module đúng kiến trúc dự án
Giữ `controller.py` làm nơi duy nhất sở hữu vòng đời phiên, quyền tab, cổng mạng CDP và bàn giao B07; tách logic đặc thù của BlaBlaCar sang module riêng (tương tự `accor_controls.py` / `accor_results.py` và `eurostar.py`):
- **`src/travel_planner/browser/blablacar_controls.py` (mới):**
  - Định nghĩa `BlaBlaCarSearchRequest` (Pydantic/dataclass strict: `origin`, `destination` trong danh sách thành phố được duyệt `Bruxelles` / `Paris` / `Lyon` / `Strasbourg` hoặc bảng ánh xạ đã kiểm chứng cho MVP, `departure: date` tương lai, `adults: int` từ `1..9`).
  - Nhận diện form, từ chối cookie tùy chọn (hỗ trợ cả nhãn Pháp/Anh), điền và chọn gợi ý điểm đi/đến, chọn ngày trên lịch theo đúng `(year, month, day)`, tăng/giảm đúng số người lớn với kiểm tra `is_visible()` và đọc lại giá trị DOM sau mỗi thao tác.
  - Hàm `verify_blablacar_form_ready()` kiểm tra đủ 4 trường khớp request trước khi cho phép xuất hiện hành động `submit_search`.
  - Định nghĩa `BlaBlaCarActionError(code)` với các mã lỗi sạch, không chứa DOM/URL/PII.
- **`src/travel_planner/browser/blablacar.py` (nâng cấp tương thích ngược):**
  - Giữ nguyên chữ ký và hành vi đang được `test_blablacar_results.py` và `replay.py` gọi.
  - Nâng cấp bộ phân loại kết quả để hỗ trợ thêm `no_matching_carrier` (có cờ hoặc hàm mới `read_blablacar_bus_offers()` cho luồng B19 để không làm gãy kỳ vọng cũ nếu test cũ truyền dữ liệu biên), đồng thời lọc bỏ chặt các thẻ **nhiều chặng (correspondance / chuyển tuyến)** và thẻ **lệch thành phố đi/đến**.
  - Bổ sung:
    - `pick_blablacar_ouibus_offer(offers)`: chỉ xét chuyến `OUIBUS` trực tiếp có `availability == "listed"` và `party_price_cents is not None`; chọn **tổng giá nhóm thấp nhất**, phá hòa tất định theo **giờ khởi hành sớm nhất** rồi **`trip_id` tăng dần**.
    - `parse_blablacar_trip_detail(...)` & `read_blablacar_trip_detail(page, ...)`: bộ đọc DOM và parser thuần tách biệt cho trang chi tiết `/trip`, trích xuất độc lập: `carrier`, `trip_id`, `departure_date`, `departure_time`, `arrival_time`, `origin_station`, `destination_station`, `adults`, `party_total_eur` (`Decimal`), `per_passenger_amounts` (`tuple[Decimal, ...]`), `fee_notes`, `availability`, và xác nhận trang đang dừng trước nút đặt chỗ/thanh toán.

### A2. Cổng điều hướng CDP, quản lý tab và Policy trong `controller.py`
1. **Hợp đồng gắn/mở tab (`attach_blablacar` hoặc mở rộng `attach_provider`):**
   - Hỗ trợ rõ hai chế độ:
     - `new_tab=True` (mặc định cho chạy tự động từng chiều): tạo tab mới trong context Edge CDP duy nhất, gắn route/navigation guard **trước** khi `goto()` URL đầu vào đã duyệt, chờ `HTTP 200` + `wait_for_load_state("load", timeout=6000)`, giữ tham chiếu đúng tab đó suốt phiên.
     - `new_tab=False` (`attach` chỉ đọc hoặc thao tác trên tab chỉ định): chỉ nhận khi có **đúng 1 tab** khớp phạm vi BlaBlaCar đã duyệt; nếu 0 hoặc ≥ 2 tab khớp thì từ chối rõ ràng, không bao giờ chọn mù tab đang active.
   - Khi kết thúc hoặc bàn giao: chỉ gỡ route/listener của phiên Python và ngắt client CDP, **giữ nguyên cửa sổ Edge và các tab đã mở của người dùng**.
2. **Cổng điều hướng theo pha (`_guard_cdp_document` cho BlaBlaCar):**
   - **Pha Form (`/bus...`):** Không cho phép điều hướng tài liệu khung chính cho tới khi form đã được Python xác nhận khớp `origin`, `destination`, `departure`, `adults` và hành động hiện tại là `submit_search` (hoặc chọn tab `BUS` nếu website yêu cầu).
   - **Pha Kết quả (`/search`):** Chỉ cho phép **đúng 1 điều hướng GET** ở khung chính tới `https://www.blablacar.fr/search?...` khớp ngày, số khách và tuyến; nếu gặp SPA cập nhật trong cùng tài liệu thì kiểm tra lại URL + trạng thái panel `#content-BUS` đã render mới (không đọc kết quả cũ).
   - **Pha Chi tiết (`/trip`):** Sau khi Python đã chọn 1 chuyến `OUIBUS` hợp lệ, chỉ mở quyền **đúng 1 lần** để vào URL `/trip?...` của chính thẻ đó (`pro_partner_id=OUIBUS`, `requested_seats=str(adults)`, khớp `trip_id`). Ngay khi vào `/trip`, khóa hoàn toàn mọi điều hướng tiếp theo.
   - **Danh sách chặn tuyệt đối:** Mọi host ngoài `www.blablacar.fr` cho tài liệu chính, mọi phương thức khác `GET` cho điều hướng tài liệu, mọi đường dẫn đặt chỗ/hành khách/thanh toán/đăng nhập, mọi iframe cố điều hướng khung chính, mọi popup ngoài phạm vi.
3. **Ưu tiên B07 ở mọi điểm chạm:**
   - Kiểm tra `handoff_reason(observation)` trước mỗi thao tác, sau khi submit chờ `/search`, khi mở `/trip`, và trong probe mở lại.
   - Phân biệt rạch ròi **iframe ẩn/trong suốt** (như 2 iframe đã ghi nhận ở cổng `63127` → `handoff=none`, cho phép làm việc bình thường) với **CAPTCHA hiển thị, màn hình tạm dừng phiên (`unusual activity`), yêu cầu đăng nhập bắt buộc hoặc trường thanh toán/nhạy cảm** (→ khóa thao tác ngay lập tức, xóa snapshot, không gọi model, giữ tab mở bàn giao cho người dùng).

### A3. Nghiệm thu Giai đoạn A (0 Groq, 0 Tavily)
- Mở rộng `scripts/check_edge_cdp.py` (hoặc cờ `--check-form` cho `blablacar`, mặc định không có cờ vẫn là **chỉ đọc**).
- **Kiểm thử offline trên WSL:** Thêm test trong `tests/test_browser_controller.py` và `tests/test_blablacar_results.py`:
  - Điền & đọc lại trên fixture form sát DOM thật; từ chối cookie; chặn 2 tab trùng, snapshot cũ, sai ngày, sai số khách, redirect trung gian ra ngoài phạm vi, gửi submit 2 lần, click nhầm nút `"Continuer"` / `"Payer"`.
  - Kiểm tra đủ 5 trạng thái kết quả: `results`, `sold_out`, `no_matching_carrier` (ca toàn thẻ `BUSFOR`/`FLiXBUS`), `no_trips`, `read_error`, loại thẻ nhiều chặng và thẻ khác thành phố (`Anvers`).
  - Parser trang chi tiết `/trip` đối chiếu đúng thứ tự bến đi → bến đến, giờ chạy, `trip_id`, hãng `OUIBUS` và tổng nhóm.
- **Kiểm thử live qua Edge CDP (`0 Groq, 0 Tavily`):**
  - Chạy 1 chiều chuẩn `Bruxelles → Paris`, ngày `2027-01-07`, `2 người lớn`: tự mở tab mới → từ chối cookie → chọn tuyến, ngày, 2 người lớn → bấm tìm kiếm → đọc danh sách thẻ `OUIBUS` → mở chi tiết `/trip` chuyến được chọn → dừng trước nút đặt chỗ và giữ tab mở.

---

## 4. Giai đoạn B — Vòng lặp AI trên web thật (B18 BlaBlaCar)

1. **Triển khai:**
   - `src/travel_planner/browser/blablacar_loop.py`
   - `scripts/run_blablacar_b18.py`
   - `tests/test_browser_blablacar_loop.py`
2. **Cơ chế vòng lặp an toàn — Groq chỉ thao tác biểu mẫu, dừng ngay tại `submit_search`:**
   - Tái dùng `decision.py`, `groq_browser.py` và prompt trong `prompts/`.
   - Mỗi bước trên biểu mẫu: `observe` → kiểm tra **B07** → xử lý cookie tùy chọn bằng Python nếu có → liệt kê các hành động biểu mẫu cấp cao được Policy cho phép ở trạng thái hiện tại (điểm đi/đến nếu chưa khớp yêu cầu, chọn ngày đi / ngày về theo form thực tế, chọn số khách, và `submit_search` — chỉ xuất hiện `submit_search` khi Python đã xác nhận đủ tuyến, ngày, số khách trên DOM) → gửi payload tối giản cho Groq JSON mode (chỉ gồm mục tiêu và ID/mô tả do Python sinh, **không gửi HTML/DOM thô của website vào Groq**) → Pydantic strict xác thực lựa chọn → Python thực hiện thao tác cùng bước theo sau tất định (chọn đúng option gợi ý đã duyệt, bấm đúng ngày, bấm `+` đủ số người lớn, xác nhận đóng popover) → đọc lại DOM để kiểm hậu điều kiện và ghi vào `recorded_steps` kèm nhãn `learned_by: "groq" | "python"`.
   - **Ranh giới dừng của Groq:** Ngay sau khi `submit_search` được bấm và điều hướng sang `/search`, vòng lặp gọi Groq kết thúc hoàn toàn. Mọi bước chờ trang kết quả, đọc thẻ `#content-BUS`, lọc `OUIBUS`, chọn vé và mở chi tiết `/trip` đều do **Python + Policy** thực hiện (**0 Groq**).
3. **Ngân sách & Bảo vệ vòng lặp:**
   - Giới hạn cứng giống B18 Eurostar/Accor: tối đa **20 bước**, **20 lượt Groq**, đồng hồ `monotonic` **120 giây**, tắt retry ngầm khi hết thời gian còn lại.
   - Dừng và bàn giao ngay nếu lặp trạng thái không tiến triển, Groq trả `HTTP 429` / timeout / JSON sai schema / chọn ID ngoài danh sách, hoặc gặp B07.
4. **Nghiệm thu B18:**
   - **Offline:** Test với mock Groq cho ≥ 2 thứ tự thao tác hợp lệ khác nhau (ví dụ chọn hành khách trước chọn ngày và ngược lại), từ chối ID lạ/trường dư, dừng khi form không lên đủ 2 người lớn, xử lý `429`/timeout và dừng trước khi gọi Groq nếu có CAPTCHA.
   - **Live trên Edge CDP:** Chạy 1 lượt liền mạch từ tab mới cho `Bruxelles → Paris`, `2027-01-07`, `2 người lớn` với model Groq cấu hình hiện hành (`openai/gpt-oss-20b`), **0 Tavily**, đạt `verified` trên trang kết quả `/search`, giữ tab mở.

---

## 5. Giai đoạn C — Hoàn thiện Workflow B19 Khứ hồi (Guide Storage, B12, B13, Learn & Replay)

### C1. `BlaBlaCarGuide` trong `guide_storage.py`
- Lưu tại `guide_storage/blablacar/workflow_vN.json` (bản đầu `workflow_v1.json`).
- Định nghĩa `BlaBlaCarGuide` và `BlaBlaCarStep` bằng Pydantic `ConfigDict(strict=True, frozen=True, extra="forbid")`:
  - Kiểm tra `provider == "blablacar"`, `version >= 1` khớp tên file `workflow_v{version}.json`.
  - Ghi lại **đúng thứ tự thực tế** mà Groq đã chọn ở phiên Learn (`steps` kèm `learned_by: "groq" | "python"`), kết thúc bằng `submit_search`.
  - Tham số hóa hoàn toàn theo tên trường (`origin`, `destination`, `date`, `adults`); dùng chung bộ lọc `_check_safe_text()` chặn tuyệt đối cookie, token, session, URL, mã thực thi và từ khóa đặt chỗ/thanh toán.
  - Ghi file nguyên tử + khóa `.lock` (`os.O_CREAT | os.O_EXCL`) an toàn qua đường dẫn UNC WSL, giống `save_accor_guide()` / `save_eurostar_guide()`.
  - **Quy tắc xuất bản Guide:** Chỉ lưu `workflow_v1.json` khi toàn bộ quy trình khứ hồi hoàn tất, cả chiều đi lẫn chiều về đều đạt kiểm chứng giá B12 (không có `mismatch`, không bị chặn giữa chừng), đã hoàn thành phân loại mở lại B13 và đã đóng/bàn giao phiên `BrowserController` an toàn.

### C2. Điều phối khứ hồi `run_blablacar_b19()` trong `blablacar_workflow.py`
Hỗ trợ 4 chế độ rõ ràng: `auto | learn | replay | repair`:
- `replay`: **không khởi tạo client Groq**, chạy hoàn toàn không cần `GROQ_API_KEY` (**0 Groq, 0 Tavily, 0 token**). Nếu chưa có Guide thì trả `missing_guide`. Nếu giao diện lệch khỏi Guide thì dừng ngay với `repair_needed` và bàn giao tab (**không tự chuyển sang gọi Groq**).
- `learn`: giới hạn cứng tổng số lượt gọi Groq thực tế **≤ 9 lượt** (**0 Tavily**).
- `auto`: nếu đã có Guide hợp lệ mới nhất thì chạy `replay`, chỉ chạy `learn` khi chưa có Guide. Guide bị hỏng schema trả lỗi rõ ràng, không âm thầm ghi đè.

**Quy trình 2 pha tách biệt rõ Groq (Form) và Python + Policy (Kết quả & Chi tiết):**
- **Pha 1 — Điền biểu mẫu tìm kiếm (`run_blablacar_form`):**
  - Chế độ `learn` / `repair`: Groq chỉ quyết định các bước trên biểu mẫu (tuyến khi cần đổi, khách, ngày đi/về theo cấu trúc form thực tế, và bấm `submit_search`), tổng cộng **≤ 9 lượt Groq**.
  - Chế độ `replay`: thực thi lại đúng `guide.steps` bằng Python (**0 Groq**).
- **Pha 2 — Đọc kết quả, chọn chuyến, mở chi tiết `/trip` và kiểm chứng (`100% Python + Policy, 0 Groq` ở mọi chế độ):**
  1. **Chiều đi (`origin → destination`, ngày `outbound`, `adults`):**
     - Sau `submit_search`, Python chờ và đọc panel `#content-BUS` trên `/search`.
     - Nếu trạng thái là `no_trips`, `no_matching_carrier`, `sold_out` hoặc `read_error`: ghi nhận chính xác trạng thái và dừng an toàn (không lưu Guide nếu đang `learn`).
     - Python chọn chuyến `OUIBUS` tốt nhất theo `pick_blablacar_ouibus_offer()`, giữ `card_party_total` và qua Policy mở chi tiết `/trip` ngay trên tab chiều đi → đọc `outbound_detail` và giữ tab chiều đi mở ở màn hình chi tiết trước nút đặt chỗ.
  2. **Chiều về (`destination → origin`, ngày `inbound`, `adults`):**
     - Mở tab mới thứ hai trên Edge CDP (hoặc đi theo luồng khứ hồi nếu form A0 hỗ trợ sẵn) → thực thi biểu mẫu chiều về với **0 lượt Groq** (kể cả trong phiên `learn`, tái dùng ngay `recorded_steps` vừa học ở chiều đi!) → Python đọc `/search` → chọn chuyến `OUIBUS` chiều về → qua Policy mở chi tiết `/trip` trên tab chiều về → đọc `inbound_detail` và giữ tab chiều về mở trước nút đặt chỗ.

### C3. Kiểm chứng báo giá, danh tính chuyến và phí theo B12 (`validation.py`)
Với **từng chiều** (`outbound` và `inbound`) và **tổng khứ hồi**:
1. **Gọi `validate_ticket(requested, observed, quote)` độc lập cho từng chiều:**
   - `carrier`: yêu cầu `"OUIBUS"` / `"BlaBlaCar Bus"` (chuẩn hóa nhất quán ánh xạ thương hiệu `OUIBUS` ↔ `BlaBlaCar Bus` từ dữ liệu thật, không nhận hãng khác).
   - `departure`: ngày khởi hành của chiều đang xét (`outbound` hoặc `inbound`).
   - `origin_station`, `destination_station`: kiểm tra bến khởi hành thuộc đúng thành phố đi, bến đến thuộc đúng thành phố đến **theo đúng thứ tự đi → đến** (chặn lỗi đảo ngược bến hoặc chuyến đi từ thành phố lân cận như `Anvers`).
   - `trip_id` và `departure_time`: đối chiếu giữa thẻ được chọn trên `/search` và thông tin hiển thị trên trang chi tiết `/trip`.
   - `adults`: đối chiếu số khách yêu cầu với `requested_seats` và số lượng hành khách hiển thị trên `/trip`.
2. **Kiểm chứng giá nhóm bằng `Decimal` (chống nhân đôi & chống lệch ngầm):**
   - Kiểm tra 1 (từng chiều): `card_party_total == detail_party_total`. Nếu trang chi tiết liệt kê giá từng hành khách `p_1, ..., p_k` (với `k == adults`), kiểm tra thêm `sum(p_i) (+ priced_mandatory_unincluded_fees) == detail_party_total`.
   - Kiểm tra 2 (tổng khứ hồi cả nhóm): `round_trip_total = outbound_detail_party_total + inbound_detail_party_total` (đơn vị `unit="per_party"`, `currency="EUR"`).
   - Nếu bất kỳ phép so sánh nào lệch dù `0.01 EUR` → gắn `total_check = "mismatch"`, `status = "mismatch"`, **không lưu Guide**.
3. **Phí (`fees`) và Tình trạng chỗ (`availability`):**
   - Chỉ đặt `fees = ()` hoặc `OfferFee(..., included=True)` khi văn bản trên `/trip` nêu rõ đã bao gồm thuế/phí hoặc không thu thêm phí đặt vé; nếu website không nêu rõ điều kiện phí đặt vé → giữ `fees = None` (`checks["fees"] = "unverified"`). Các điều kiện đổi/hoàn vé có điều kiện tách riêng vào `conditional_fees`, không cộng vào tổng mua vé.
   - Nếu trang `/trip` cho phép tiến tới bước đặt cho đúng `adults` khách (chưa bị báo hết chỗ) nhưng không công bố tổng số ghế trống còn lại trên xe: `quote.availability = "available"` cho nhóm khách đang tra (hoặc `"unverified"` cho `remaining_seats_count` ghi tách riêng theo đúng chuẩn B12).

### C4. Kiểm chứng mở lại link trong phiên sạch theo B13 / B19.5 (`reopen.py`)
Sau khi hai tab Edge gốc (`outbound` và `inbound`) đã dừng an toàn ở màn hình chi tiết `/trip`:
1. Khởi tạo `BrowserContext` sạch riêng (`service_workers="block"`, `accept_downloads=False`, gắn guard chỉ đọc, chặn mọi redirect ngoài `www.blablacar.fr` và đóng sạch context trong `finally`).
2. Probe URL chi tiết `/trip` đã loại bỏ mọi tham số phiên/tracking (chỉ giữ tham số định danh chuyến công khai và số ghế) cho từng chiều:

| Kết quả quan sát trong `BrowserContext` sạch | Trạng thái tab Edge gốc | Kết quả phân loại B13 & Nhãn bàn giao |
|---|---|---|
| Cả 2 chiều trả `HTTP 200`, hiển thị đúng `trip_id`/giờ chạy, đúng thứ tự bến, ngày, hãng `BlaBlaCar Bus` (`OUIBUS`), đúng `adults` và đúng tổng giá nhóm mà không cần chọn lại | Còn mở & khớp | `reopen_status = "verified"`, `kind = "booking"`, nhãn **`Đặt vé`** (chỉ là nhãn mô tả đích mở lại; agent không bấm đặt vé) |
| Phiên sạch trả `HTTP 200` nhưng mất số khách, đòi chọn lại chuyến hoặc rơi về trang tìm kiếm chung | 2 tab gốc còn mở & đọc lại vẫn khớp chi tiết chuyến | `reopen_status = "verified"`, `kind = "current_tab"`, nhãn **`Tiếp tục trong tab đang mở`** |
| Phiên sạch chỉ khôi phục được bộ lọc tìm kiếm trên `/search` | Tab gốc đã đóng hoặc không còn giữ chi tiết | `reopen_status = "verified"`, `kind = "search"`, nhãn **`Tra cứu`** |
| Phiên sạch bị chặn (`HTTP 403`, `429`, CAPTCHA, tạm dừng phiên hoặc timeout) | 2 tab gốc còn mở & đã xác minh chi tiết | `reopen_status = "unverified"` (ghi rõ `clean_probe = "http_403"` / `"blocked"`), bàn giao người dùng qua **`Tiếp tục trong tab đang mở`** trên 2 tab Edge gốc |

### C5. Hợp đồng CLI `scripts/run_blablacar_b19.py`
Thiết kế đồng nhất với `run_eurostar_b19.py` và `run_accor_b19.py`:
- Tham số: `endpoint`, `--origin` (mặc định `"Bruxelles"`), `--destination` (mặc định `"Paris"`), `--outbound YYYY-MM-DD`, `--inbound YYYY-MM-DD`, `--adults` (mặc định `2`), `--mode auto|learn|replay|repair`, `--guide-root` (tùy chọn cho kiểm thử Repair trong thư mục tạm), `--version` (tùy chọn).
- Luôn cấu hình `sys.stdout.reconfigure(encoding="utf-8")`.
- Ở chế độ `replay`, chạy trong tiến trình **không nạp `GROQ_API_KEY` và `TAVILY_API_KEY`** để chứng minh cứng 0 phụ thuộc API.
- JSON xuất ra stdout gồm: `mode`, `status`, `guide_version`, `steps` / `step_trace` (đã khử dữ liệu nhạy cảm), `model_calls`, `prompt_tokens`, `completion_tokens`, `tavily_calls` (`0`), `elapsed_seconds`, `outbound` (thông tin chuyến + giá thẻ + giá chi tiết + kết quả B12), `inbound` (thông tin chuyến + giá thẻ + giá chi tiết + kết quả B12), `round_trip_party_total_eur`, `total_check`, `fees_check`, `reopen`, `tabs_open`.

---

## 6. Giai đoạn D — Kiểm tra Repair, Guide Versioning và Các ca biên

Thực hiện đầy đủ mục 4 của `PLAN.md` theo đúng chuẩn vừa nghiệm thu trên Accor:

1. **Phát hiện Drift trong Replay (`repair_needed` với 0 Groq):**
   - Mô phỏng thay đổi giao diện (đổi nhãn điều khiển hoặc đổi thứ tự/ẩn điều khiển mong đợi trên fixture và trên DOM cục bộ của tab BlaBlaCar thật trước khi thao tác).
   - Xác nhận `--mode replay` dừng ngay lập tức với `status = "repair_needed"`, `model_calls = 0`, `tavily_calls = 0`, giữ nguyên `workflow_v1.json` (so khớp SHA-256 trước/sau) và giữ tab mở.
   - Xác nhận các lỗi truy cập (`HTTP 403`, CAPTCHA, `unusual activity`, mất mạng) hoặc hết chuyến (`no_trips`, `sold_out`, `no_matching_carrier`) **không bao giờ bị gán nhầm thành `repair_needed`**.
2. **Thực thi Repair có giới hạn và Hồi quy hai bố cục (trong thư mục Guide tạm):**
   - Sao chép `workflow_v1.json` sang thư mục tạm `--guide-root` để bảo vệ tuyệt đối bản `guide_storage/blablacar/workflow_v1.json` chính thức.
   - Pha Repair gọi Groq (giới hạn **≤ 9 lượt Groq**, **0 Tavily**), mọi đề xuất đều đi qua `BrowserPolicy`.
   - Sau khi đóng phiên `BrowserController`, chạy `repair_regression(proposed)` với **0 Groq** trên **cả hai bố cục** (Hồi quy #1: bố cục gốc; Hồi quy #2: bố cục drift):
     - **Nhánh fail-closed:** Nếu 1 trong 2 lượt hồi quy thất bại → trả `status = "repair_regression_failed"`, **không tạo `workflow_v2.json`**, giữ nguyên `v1`.
     - **Nhánh thành công:** Cả 2 lượt hồi quy đều `verified` → lưu `workflow_v2.json` bên cạnh `workflow_v1.json` (giữ bản `v1` để rollback).
   - Ghi rõ trong `SPEC.md` đâu là ca drift mô phỏng và đâu là ca tự nhiên trên website thật.
3. **Kiểm chứng các ca biên kết quả:**
   - `no_matching_carrier` (ví dụ tuyến/bộ thẻ chỉ có `BUSFOR` hoặc hãng khác ngoài `OUIBUS`).
   - `sold_out` (tất cả thẻ `OUIBUS` đều `Complet`/`Épuisé`).
   - `no_trips` (`Aucun bus/trajet disponible`).
   - Lệch tổng giá giữa thẻ `/search` và trang chi tiết `/trip` → `mismatch`, từ chối lưu Guide.

---

## 7. Ma trận kiểm thử, Lệnh tái lập và Bàn giao sang B20 (Giai đoạn E)

### 7.1. Kiểm thử hồi quy offline trên WSL (bắt buộc 100% xanh sau mỗi chặng A, B, C, D)

```bash
export LD_LIBRARY_PATH="$HOME/.cache/travel-planner-chromium-libs/root/usr/lib/x86_64-linux-gnu:$HOME/.cache/travel-planner-chromium-libs/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONPATH=src:.:tests

# Chạy riêng bộ test BlaBlaCar mới và cũ (0 API key)
env -u GROQ_API_KEY -u TAVILY_API_KEY .venv/bin/python -B -m unittest \
  test_blablacar_results test_browser_workflow test_browser_search_loop \
  test_browser_repair_decision test_browser_blablacar_loop test_browser_blablacar_b19 -v

# Chạy toàn bộ test Browser Agent (Eurostar + Accor + BlaBlaCar + Controller/Policy/B07/B12/B13)
env -u GROQ_API_KEY -u TAVILY_API_KEY .venv/bin/python -B -m unittest discover -s tests -p 'test_browser*.py'
env -u GROQ_API_KEY -u TAVILY_API_KEY .venv/bin/python -B -m unittest discover -s tests -p 'test_*browser*.py'

# Chạy toàn bộ bộ test offline của dự án (trừ test_api.py thủ công) và kiểm tra định dạng diff
git diff --check
```

### 7.2. Lệnh chạy live qua Windows Python + Edge CDP

```bash
WIN_PY="/mnt/c/Users/ngocp/AppData/Local/Temp/travel-planner-edge-4f342a5068794a5aa71658aa90dfcb3b/Scripts/python.exe"
REPO_UNC="//wsl.localhost/Ubuntu-22.04/home/quy/projects/travel-planner"
ENDPOINT="http://127.0.0.1:63127"

# 1. Kiểm tra chỉ đọc tab đang mở (0 Groq, 0 Tavily)
"$WIN_PY" -B "$REPO_UNC/scripts/check_edge_cdp.py" "$ENDPOINT" blablacar

# 2. Mốc A — Kiểm tra form + Policy + đọc chi tiết 1 chiều (0 Groq, 0 Tavily)
"$WIN_PY" -B "$REPO_UNC/scripts/check_edge_cdp.py" "$ENDPOINT" blablacar \
  --check-form --origin Bruxelles --destination Paris --date 2027-01-07 --adults 2

# 3. Mốc B — Vòng lặp B18 với Groq thật (≤ 20 bước, 0 Tavily)
"$WIN_PY" -B "$REPO_UNC/scripts/run_blablacar_b18.py" "$ENDPOINT" \
  --origin Bruxelles --destination Paris --date 2027-01-07 --adults 2

# 4. Mốc C — B19 Learn khứ hồi và lưu guide_storage/blablacar/workflow_v1.json (≤ 9 Groq, 0 Tavily)
"$WIN_PY" -B "$REPO_UNC/scripts/run_blablacar_b19.py" "$ENDPOINT" \
  --origin Bruxelles --destination Paris --outbound 2027-01-07 --inbound 2027-01-09 --adults 2 --mode auto

# 5. Mốc C — B19 Replay #1 đổi ngày (chạy không có GROQ_API_KEY/TAVILY_API_KEY -> 0 Groq, 0 Tavily)
env -u GROQ_API_KEY -u TAVILY_API_KEY "$WIN_PY" -B "$REPO_UNC/scripts/run_blablacar_b19.py" "$ENDPOINT" \
  --origin Bruxelles --destination Paris --outbound 2027-01-14 --inbound 2027-01-16 --adults 2 --mode replay

# 6. Mốc C — B19 Replay #2 đảo chiều (0 Groq, 0 Tavily)
env -u GROQ_API_KEY -u TAVILY_API_KEY "$WIN_PY" -B "$REPO_UNC/scripts/run_blablacar_b19.py" "$ENDPOINT" \
  --origin Paris --destination Bruxelles --outbound 2027-01-14 --inbound 2027-01-16 --adults 2 --mode replay
```

### 7.3. Tiêu chí nghiệm thu từng mốc và kết nối sang B20

| Mốc | Bằng chứng bắt buộc ghi vào `SPEC.md` & `PLAN.md` | Tiêu chí đạt |
|---|---|---|
| **A · Controller & B16/B17** | HTTP status từng pha (`/bus...`, `/search`, `/trip`), số controls, xử lý cookie, bến/giờ/mã chuyến/giá đọc được, trạng thái tab | `HTTP 200`, **0 Groq / 0 Tavily**, dừng trước đặt chỗ, giữ tab mở, đóng được mục mở của B16 & B17 cho BlaBlaCar |
| **B · B18 Live Loop** | Model Groq, số bước, số lượt gọi, token vào/ra, thời lượng, kết quả xác minh DOM | Chạy liền mạch 1 phiên tới `verified`, trong giới hạn, **0 Tavily**, tab mở |
| **C · B19 Learn** | Thứ tự bước thực tế trong `guide_storage/blablacar/workflow_v1.json`, cặp chuyến `OUIBUS` đi/về, giá thẻ vs giá `/trip`, tổng nhóm `Decimal`, B12, B13 | **1–9 lượt Groq**, **0 Tavily**, tổng khớp từng cent (không nhân đôi), Guide sạch không chứa dữ liệu phiên |
| **C · B19 Replay #1 & #2** | Kết quả đổi ngày & đảo chiều, hash SHA-256 Guide trước/sau, giá mới trên DOM, B12, B13, Quý đối chiếu mắt trên trang thật | **0 Groq, 0 Tavily, 0 token**, hash Guide không đổi, 2 tab chi tiết bàn giao đúng chuyến |
| **D · Repair & Ca biên** | Log `repair_needed` (0 Groq), log Repair thư mục tạm (fail-closed + xuất `v2` sau 2 lượt hồi quy 0 Groq), bằng chứng `no_matching_carrier` / `sold_out` / `no_trips` | Không làm đổi `workflow_v1.json` chính thức; phân loại đúng 100% ca biên |
| **E · Sẵn sàng B20** | Hash cả 3 Guide (`eurostar`, `accor`, `blablacar`), tổng số test offline xanh, danh sách lệnh B20 | Chuyển sang chạy nghiệm thu liên hoàn **B20**: `Eurostar → Accor → BlaBlaCar → Eurostar → BlaBlaCar` + kiểm tra lại B19.5 Eurostar phiên sạch |

### 7.4. Phân công phối hợp Quý & Antigravity (theo `rule.md` và `PLAN.md`)
- Làm từng bước nhỏ theo đúng thứ tự **A0 → A → B → C → D → E**; hoàn thành và kiểm tra xong bước hiện tại mới sang bước tiếp theo.
- Quý giám sát cửa sổ Edge CDP, đối chiếu bằng mắt kết quả vé/giá trên tab thật ở mốc C & B20, tiếp quản nếu BlaBlaCar bật CAPTCHA hiển thị hoặc tạm dừng phiên (**B07**), và chủ động quyết định thời điểm `git commit`.
- Antigravity không tự commit khi chưa được yêu cầu, không lưu DOM thô/cookie/token/API key vào code, Guide hay tài liệu, và cập nhật biên bản đầy đủ vào `SPEC.md` + checklist `PLAN.md` sau mỗi mốc hoàn thành.
