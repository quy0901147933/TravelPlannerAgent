# PLAN.md — Travel Planner Agent

## Mở lại dự án

- Repository chính trong Ubuntu WSL 2 là `/home/quy/projects/travel-planner`. Mở thư mục này trong VS Code và dùng Python từ `.venv`.
- **B20, 16a, 18a và 16a.1 đã xong. 16b–16d và 18b đã có code, chưa nghiệm thu đủ.** Codex làm Task 16 trên repo chính, Cursor làm Task 18 trên worktree `travel-planner-pricing`. Dùng SQLite local, hoãn Supabase đến giai đoạn nhiều người dùng. Dự phòng 10% ngân sách ban đầu của nhóm. Lượt Supervisor live 25/12/2026 đã chạy Research, vé nội thành, Eurostar và BlaBlaCar; Accor chưa tra được vì URL Research không thuộc `all.accor.com`; BlaBlaCar gặp HTTP 403 và bàn giao B07. Xem cuối [SPEC.md](SPEC.md).

- Đầu phiên đọc [rule.md](rule.md), xem `git status --short` và `git log -5 --oneline`. Dùng [README.md](README.md) để xem lệnh chạy và [SPEC.md](SPEC.md), [SPEC_STAGE_2.md](SPEC_STAGE_2.md) để tra cứu các chặng đã làm.
- Làm từng task. Người học viết, Codex hướng dẫn và review theo nhu cầu. Cuối task cập nhật tiến độ, ghi kết quả kiểm tra offline hoặc live cùng việc còn lại. Commit và push khi được yêu cầu.

## Mục tiêu MVP

Người dùng nhập thành phố xuất phát ở châu Âu, chọn Paris, Lyon hoặc Strasbourg, nhập ngày đi, 2–7 ngày, số người lớn, ngân sách EUR cho cả nhóm và sở thích tùy chọn. Ứng dụng nghiên cứu nguồn web, tạo lịch từng ngày và hiển thị tối đa ba phương án phù hợp để so sánh. Chi phí dự kiến gồm đi/về, nội thành, lưu trú, ăn uống, hoạt động và khoản dự phòng 10% trong tổng ngân sách. Giá và thời gian có thể là ước tính có ghi rõ căn cứ. Ghi giá và tình trạng chỗ mà website hiển thị tại thời điểm kiểm tra. Người dùng tự đặt và thanh toán trên trang nhà cung cấp. Tài khoản ứng dụng và chuyến nhiều thành phố để sau MVP.

**Mục tiêu chi phí dịch vụ 0 €.** Chạy Playwright có cửa sổ trên máy người dùng. Dùng hạn mức miễn phí, dừng phần cần API khi hết quota và giữ kết quả đã có. Không tự chuyển sang trả phí.

## Kiến trúc đã chốt

Streamlit → Supervisor (Python) → Research và Transport → kiểm tra kết quả → TripState → tối ưu chi phí → Planner → Evaluator → Streamlit.

- **Task 13 — Research.** Tavily tìm chỗ ăn, chỗ chơi và URL chỗ ở. Chỉ gửi các cơ sở phù hợp đến Browser Agent dùng chung để tra phòng.
- **Task 14 — Transport.** Mở URL cố định của BlaBlaCar Bus và Eurostar qua Browser Agent. Tắt Tavily tìm vé và GTFS trong luồng chính, giữ code, dữ liệu và test để đối chiếu. Giữ bộ tính vé nội thành `local_fare`. Việc tắt Tavily độc lập với quyền gọi Groq của trình duyệt.
- **Browser Agent.** Playwright quan sát DOM và cây trợ năng, thực hiện thao tác và đọc lại trang. Groq phân tích và đề xuất hành động khi học hoặc sửa quy trình. Python kiểm tra quyền, xác minh kết quả và quyết định lặp hay dừng.
- **Validation Engine.** Kiểm tra riêng lựa chọn, báo giá và cách người dùng mở lại. **Optimization Engine** dùng Python so sánh các tổ hợp hợp lệ. Groq lập lịch từ dữ liệu đã kiểm tra.

## Checklist Browser Agent — làm trước Task 16

Chặng 1 có thể làm song song từ mốc Git chung. Codex phụ trách B01–B02 và tích hợp, Antigravity phụ trách B03–B04. Chỉ bắt đầu B05 sau khi cả bốn mục và kiểm thử tích hợp đạt. Mỗi ô chỉ đánh dấu sau khi đạt tiêu chí trong dòng và ghi kết quả. Dùng trang mẫu và model giả trước, ghi riêng kết quả thử trên website thật.

**Phạm vi nghiệm thu.** B01 đạt thủ công. B02–B07, B09, B11 và B12 đạt trong phạm vi thành phần, trang mẫu hoặc workflow đã lưu. B15 đạt với Accor (xem B19). B08 và B10 đã có bằng chứng live trong B19. B13 còn giới hạn mở lại link BlaBlaCar. B14 đã kiểm tra qua chuỗi B20. Các mốc bên dưới ghi theo thời điểm thử.

### Chặng 1 — Trình duyệt và giới hạn quyền

- [x] **B01 — Kiểm tra link thủ công.** Chọn một ngày tương lai, Bruxelles → Paris, 2 người lớn trên BlaBlaCar Bus và một khách sạn tại Paris. Mở lại từng URL trong cửa sổ riêng tư. Ghi rõ trang giữ được chuyến/cơ sở, ngày, số khách hay chỉ giữ trong tab cũ.
  - **Kết quả B01.** Người dùng mở lại URL chi tiết trong Edge InPrivate. Ảnh xác nhận vẫn đúng chuyến BlaBlaCar Bus 50326 ngày 23/12/2026, Bruxelles Gare du Midi 06:40 → Paris Bercy-Seine 10:30, và 2 hành khách, tổng 59,98 € tại thời điểm kiểm tra. Link Accor cũng giữ đúng khách sạn, kỳ ở 23–25/12/2026 và 2 người lớn, 1 phòng trong phiên riêng tư.
- [x] **B02 — Browser Controller.** Cài và khóa phiên bản Playwright trong môi trường dự án. Mở trang mẫu ở cửa sổ riêng, thử dừng, chuyển quyền và đóng phiên. Khi bàn giao, tab vẫn mở và agent ngừng thao tác.
- [x] **B03 — Observe.** Đọc vai trò, nhãn, giá trị và trạng thái các ô, nút, thẻ kết quả. Trên trang mẫu, phân biệt được ô đi/về và hai chuyến có giá khác nhau. Loại dữ liệu nhạy cảm trước khi gửi model hoặc ghi log.
- [x] **B04 — Kiểm soát quyền.** Python chỉ cho phép tab, tên miền, trường và thao tác tra cứu đã định. Kiểm tra cả chuyển hướng. Thử trang chứa chỉ dẫn giả, nút thanh toán và URL ngoài phạm vi. Mọi hành động vượt quyền phải bị chặn.

Kết quả B01–B04 và kiểm thử tích hợp được ghi trong [SPEC.md](SPEC.md#browser-agent--kiểm-tra-b01b02).

### Chặng 2 — Vòng lặp và ca BlaBlaCar đầu tiên

- [x] **B05 — Reason và Decide.** Cho Groq nhận yêu cầu, trạng thái đã lọc và danh sách thao tác hợp lệ. Pydantic kiểm tra đề xuất từng bước. Thử model trả sai phần tử, sai kiểu và hành động ngoài danh sách.
- [x] **B06 — Act và Verify.** Playwright thực hiện một bước, đọc lại rồi Python so với mục tiêu. Thử đổi 1 thành 2 khách. Nếu trang vẫn hiện 1, chưa được bấm tìm. Dừng khi lặp trạng thái, hết bước hoặc timeout.
- [x] **B07 — Bàn giao an toàn.** Gặp CAPTCHA, đăng nhập, 2FA hay trường nhạy cảm thì dừng thao tác, chụp và gửi dữ liệu. Chỉ tiếp tục khi người dùng trả quyền. Đến thanh toán thì kết thúc. Kiểm tra bằng trang mẫu.
- [ ] **B08 — Tra vé thật.** Tra một lần cho mỗi hãng, chiều, ngày và nhóm khách. Đọc các chuyến hiển thị, giữ giá cùng thẻ chuyến, chỉ mở chi tiết vài lựa chọn phù hợp. Phân biệt hết chuyến, hết chỗ và lỗi đọc trang. Đối chiếu bằng mắt rồi bàn giao đúng tab.

B05–B07 đã chạy qua Controller trên trang mẫu, gồm một ca gọi Groq thật. B08 đã đối chiếu hai chiều BlaBlaCar Bus qua Edge. Còn kiểm chứng code tự tra, đọc thẻ, mở chi tiết và bàn giao đúng tab. Xem kết quả và phạm vi kiểm chứng trong [SPEC.md](SPEC.md#browser-agent--kiểm-tra-b05b08).

### Chặng 3 — Learn → Replay → Repair

- [x] **B09 — Learn.** Lưu quy trình BlaBlaCar đã kiểm chứng vào JSON có phiên bản. Gồm cách tìm phần tử, thứ tự thao tác, biến đầu vào, quy tắc đọc giá và điều kiện kiểm tra. Loại cookie, token và thông tin hành khách.
- [x] **B10 — Replay.** Đổi ngày và tuyến, chạy lại bằng Python + Playwright. Đối chiếu yêu cầu và kết quả mới. Đạt khi luồng quen thuộc chạy với 0 lượt Groq cho trình duyệt và 0 Tavily tìm vé.
- [x] **B11 — Repair.** Đổi nhãn trên trang mẫu để gây lỗi. Groq đề xuất sửa bước hỏng trong giới hạn quyền. Chỉ lưu phiên bản mới sau khi chạy lại thành công và qua test cũ. Nếu thất bại, giữ bản cũ và bàn giao. Không sửa workflow khi chỉ hết vé.

B09 lưu workflow v1 từ ca B08. B11 phát hành v2 sau khi chạy lại trang đổi nhãn, trang cũ và hồi quy. B10 đạt trên fixture Python + Playwright và được đối chiếu live qua Edge với 0 lượt Groq và 0 lượt Tavily. Bruxelles → Lyon ngày 07/01/2027 có 14 thẻ BUSFOR, không có OUIBUS. Paris → Bruxelles ngày 30/12/2026, 2 người lớn, có OUIBUS 52119 lúc 06:30–10:25, giá hiển thị 99,98 EUR cho cả hai. Replay Python + Playwright gặp HTTP 403 trên WSL và trên Windows với phiên Edge riêng. Cả hai lần đều dừng trước khi đọc kết quả. Chưa xác định nguyên nhân. Xem [kết quả Chặng 3](SPEC.md#browser-agent--kiểm-tra-b09b11).

### Chặng 4 — Kiểm chứng và mở rộng

- [x] **B12 — Validation Engine.** Với vé, khớp hãng, chiều, ngày, bến, giờ hoặc mã chuyến và số khách. Với phòng, khớp tên, địa chỉ, kỳ ở, khách và phòng. Lưu giá, đơn vị, phí, tình trạng chỗ, nguồn và giờ kiểm tra. Thử sai ngày, sai khách và thiếu phí. Giữ trạng thái chưa xác minh cho phần thiếu.
- [ ] **B13 — Kiểm tra mở lại.** Mở link trong phiên sạch. Chỉ dùng “Đặt vé/Đặt phòng” khi đúng chuyến hoặc cơ sở, nêu điều kiện phải chọn lại. Nếu chỉ tab cũ giữ lựa chọn, dùng “Tiếp tục trong tab đang mở”. Trang chung dùng “Tra cứu”. Thử cả ba trường hợp và tab đã đóng.
- [x] **B14 — Eurostar.** Áp dụng B08–B13 cho một tuyến hãng phục vụ. Kiểm tra cả hai chiều trên dữ liệu thật và chạy lại ca BlaBlaCar để chắc rằng hai quy trình độc lập.
- [x] **B15 — Một website lưu trú.** Từ URL do Research tìm được, kiểm tra tên miền được phép rồi tra 1 phòng, 2 người, 2 đêm. Đối chiếu tổng kỳ ở, phí, tình trạng phòng và cách mở lại. Đổi ngày để thử Replay.

**Kết quả B12.** Kiểm thử sai chiều, ngày, số khách, bến, mã chuyến và thiếu phí trên WSL. Đối chiếu lại BlaBlaCar Bus 52119 trên Edge, Paris Porte Maillot 06:30 → Bruxelles Midi 10:25 ngày 30/12/2026, 99,98 EUR cho hai người lớn. Engine xác minh thông tin chuyến và giá, giữ phí và tình trạng chỗ ở trạng thái chưa xác minh.

**B13 đạt trên trang mẫu.** Còn kiểm tra bằng code trong phiên sạch trên website thật. Antigravity viết logic chọn nhãn. Trên main, test Playwright mở từng link mẫu trong BrowserContext sạch và kiểm tra đủ nút Đặt vé, Tiếp tục trong tab đang mở, Tra cứu, điều kiện phải chọn lại và tab đã đóng. Tên cơ sở hoặc chuyến phải khớp với dữ liệu đã đối chiếu trước khi dùng nhãn đặt.

**B14 đối chiếu trên Edge.** Còn chạy tự động cả hai chiều và kiểm tra link trong phiên sạch. Eurostar Standard, 2 người lớn, tra trên Edge ngày 22/12/2026 theo giờ Việt Nam. Chiều đi Bruxelles-Midi → Paris Gare du Nord ngày 07/01/2027, tàu 9300, 06:03–07:35, 35 EUR/người (70 EUR). Chiều về ngày 09/01/2027, tàu 9311, 07:55–09:17, 59 EUR/người (118 EUR). Cả hai mức giá chọn được cho 2 người. Tổng hiển thị trước thanh toán là **188 EUR**. Điều kiện hoàn vé là 25 EUR/người/chặng nếu đủ điều kiện, tách khỏi giá mua. Mở lại URL kết quả trong tab Edge mới giữ tuyến, hai ngày và số khách nhưng trả về bước chọn lượt đi. Với cặp vé đã chọn, dùng **Tiếp tục trong tab đang mở**. URL kết quả dùng **Tra cứu**. B14 đối chiếu live có giám sát trên Edge, kiểm thử bộ đọc Python trên fixture Playwright và giữ hồi quy BlaBlaCar độc lập. Lượt tra dùng 0 Groq và 0 Tavily.

**B15 đối chiếu trên Edge.** Còn chạy từ URL do Research tìm được đến khi Python tự đọc và kiểm chứng báo giá của cả hai kỳ. Đối chiếu trên Edge tại ibis Paris Gare de Lyon Ledru Rollin 12th (Accor 1937), 41/43 avenue Ledru Rollin, 75012 Paris. Với 1 phòng Standard giường đôi, 2 người lớn, 2 đêm, giá công khai thấp nhất trong chi tiết phòng là **263,11 EUR** ngày 07–09/01/2027. Replay qua URL cùng khách sạn trong tab Edge mới ngày 14–16/01/2027 cho giá công khai **341,41 EUR**. Cả hai mức giá ghi đã gồm thuế và phí, chưa xác minh số tiền từng khoản. Sau khi tải xong, cả hai kỳ đều hiển thị phòng Standard còn đặt được và ba lựa chọn phòng. Link Replay khôi phục đúng khách sạn, ngày, số khách và số phòng trong tab mới cùng hồ sơ Edge, đồng thời mở danh sách phòng để chọn mức giá. Lượt Replay có giám sát, dùng 0 Groq và 0 Tavily.

### Chặng 5 — Code dự án tự thao tác trên website thật

- [x] **B16 — Mở rộng Browser Controller.** Cho Playwright mở trang thật của từng nhà cung cấp. Áp dụng Observe và Policy cho đúng tab, tên miền, trường, thao tác và từng chuyển hướng. Thử dừng, bàn giao và đóng phiên. Xác nhận tab bàn giao vẫn mở và agent ngừng thao tác.
  - Đã triển khai controller và lệnh kiểm tra [check_browser_provider.py](scripts/check_browser_provider.py). Fixture cục bộ xác nhận điền và đọc lại giá trị, click an toàn, chặn tab lạ, snapshot cũ, trường trùng nhãn, thanh toán và chuyển hướng ngoài phạm vi trước khi gửi yêu cầu.
  - Chạy Python Playwright có cửa sổ trong WSL theo thứ tự BlaBlaCar → Eurostar → Accor. BlaBlaCar và Eurostar trả HTTP 403, tab còn mở khi bàn giao. Accor mở được ibis Paris Gare de Lyon Ledru Rollin (1937), quan sát được trang, từ chối cookie tùy chọn và mở bộ chọn phòng/khách. Stop và handoff giữ tab mở, close đóng được tab.
  - Chạy từ thư mục gốc với `PYTHONPATH=src .venv/bin/python scripts/check_browser_provider.py <provider>`. Với Accor thêm `--hotel-url https://all.accor.com/hotel/1937/index.en.shtml --click-label 'Continue without Accepting →' --click-label '1 Room, 1 Adult'`. Nhấn Enter để đóng sau khi bàn giao. Dùng `--auto-close` khi thu log kiểm thử.
  - Tại thời điểm B16, còn thiếu bằng chứng cho các thao tác live trên BlaBlaCar và Eurostar. Chưa xác minh thao tác điền trên web thật. Theo dõi hai ca HTTP 403 ở B17.
- [x] **B17 — Chẩn đoán HTTP 403 và kiểm tra kết nối Edge.** Dùng cùng tuyến, ngày và số khách để so sánh phiên Playwright riêng với tab Edge được phép kết nối. Ghi riêng lỗi kết nối, HTTP, CAPTCHA và lỗi đọc DOM. Lần thử kết nối trước dừng vì Edge chưa mở cổng CDP. Xác minh riêng khả năng đọc tab có sẵn và khả năng tự mở trang tìm kiếm. Khi bị chặn, dừng và bàn giao.
  - **B17.1.** Windows Python + Playwright 1.57 kết nối Edge qua CDP ở cổng loopback của hồ sơ thử nghiệm riêng. Đọc được DOM trên tab mẫu có sẵn. Sau khi ngắt client, tab vẫn mở.
  - **B17.2.** Ubuntu WSL dùng mạng NAT. Python Linux nhận `ECONNREFUSED` khi gọi cổng loopback Windows. Gọi Windows Python qua WSL interop thì kết nối và đọc được tab mẫu.
  - **B17.3.** Trên fixture, `context.request.get()` và `page.goto()` đều trả đúng 200 và 403 theo endpoint. Khi chạy lại B16 trên WSL, BlaBlaCar và Eurostar đều trả 403 ở bước tải tài liệu trước khi đọc DOM. Controller chuyển sang bàn giao và tab vẫn mở cho tới khi lệnh kiểm thử đóng phiên.
  - **B17.4.** Trong Edge, Python mở cùng URL đầu vào với B16 và nhận HTTP 200 ở cả hai hãng. Sau khi ngắt rồi kết nối lại, Observe đọc được 132 điều khiển của BlaBlaCar và 109 của Eurostar. Observe gắn tín hiệu CAPTCHA cho cả hai và thêm tín hiệu đăng nhập/trường nhạy cảm cho Eurostar. Kết thúc kiểm thử ở bước quan sát. Chưa xác minh CAPTCHA đang chặn thao tác hay kết quả tra cứu với cùng ngày và số khách.
  - **B17.5.** 66 test Browser Agent đạt. Giữ nguyên Controller. Kết quả live khác nhau giữa các môi trường và cơ chế tải, nên chưa cô lập nguyên nhân 403. Nếu tiếp tục B18 với Edge, trước hết xác nhận một luồng tra cứu thực sự khả dụng trong phiên được phép và xác định nơi chạy client CDP.
  - **Thử tiếp ca tra cứu.** Mục tiêu Bruxelles → Paris ngày 06/01/2027, 2 người lớn. Qua Edge CDP, mở BlaBlaCar rồi Eurostar, cả hai URL đầu vào trả HTTP 200. Eurostar có tín hiệu CAPTCHA ở lần quan sát đầu. BlaBlaCar có tín hiệu CAPTCHA khi quan sát lại ngay trước thao tác chọn khách. Dừng cả hai ca ở bước quan sát theo quy tắc bàn giao. Chưa áp dụng ngày, số khách hoặc gửi tìm kiếm. Client CDP đã ngắt và hai tab Edge thử nghiệm còn mở để người dùng tiếp quản. B17 vẫn mở cho ca tra cứu đầy đủ.
  - **Nghiệm thu Eurostar qua Windows Python + Edge CDP.** Kết nối lại tab Edge được bàn giao. Đã chọn Bruxelles-Midi → Paris Gare du Nord, chiều đi 06/01/2027, 2 người lớn, xác minh đầu vào rồi bấm Rechercher. Trang kết quả trả HTTP 200 và hiển thị đúng tuyến, ngày, số khách. Playwright đọc 27 thẻ kết quả. Ví dụ Standard: tàu 9300, 06:03–07:35, 35 EUR/người (70 EUR cho 2 người theo giá hiển thị). Dừng ở danh sách chuyến và giữ tab kết quả mở. Không có CAPTCHA chặn lượt này. BlaBlaCar hiển thị thông báo tạm dừng phiên. Chưa rõ nguyên nhân kích hoạt. Giữ nguyên tab và để B17 mở cho lượt tra BlaBlaCar.
  - **B17.6 — Edge CDP trong dự án.** `BrowserController.attach_provider()` kết nối qua endpoint Windows loopback và chỉ nhận một tab khớp URL đã duyệt. Đã chạy `scripts/check_edge_cdp.py <endpoint> eurostar` bằng Windows Python trực tiếp và qua WSL interop. Từ WSL, truyền đường dẫn script kiểu Windows `//wsl.localhost/Ubuntu-22.04/home/quy/projects/travel-planner/scripts/check_edge_cdp.py`. Mặc định chỉ đọc. Bật `allow_actions=True` để nhập ga và mở lịch chiều đi qua Policy trên đúng tab biểu mẫu Eurostar. Controller giới hạn locator vào biểu mẫu chính và chặn điều hướng tài liệu trên tab được chọn khi đang điều khiển.
  - **B17.7 — Bàn giao theo B07.** Iframe CAPTCHA ẩn không tự kích hoạt bàn giao. CAPTCHA hiển thị và trang báo tạm dừng phiên được ghi riêng. Khi bàn giao, controller bỏ snapshot thao tác và trả quan sát không chứa phần tử hoặc kết quả. Với CAPTCHA, người dùng phải trả quyền rõ ràng và trang được kiểm tra lại trước khi chấp nhận. Phiên bị tạm dừng kết thúc quyền thao tác của agent.
  - **B17.8 — Kiểm thử.** 66 test Browser Agent đạt ở lượt hồi quy. Sau chỉnh sửa kiểm tra lại khi trả quyền, 8 test controller đạt, gồm CAPTCHA ẩn, CAPTCHA hiển thị, trả quyền quá sớm và tạm dừng phiên. Kiểm tra live qua CDP đọc được 126 điều khiển trên tab kết quả Eurostar và 127 trên tab Accor 1937 sau khi mở HTTP 200. Cả hai lần đọc báo active và tab còn mở. Giữ B17 mở cho ca tra BlaBlaCar vì nhà cung cấp đang tạm dừng phiên.
  - **Kiểm tra thao tác Edge CDP qua Policy.** Eurostar trả HTTP 200. Controller điền Bruxelles vào ô khởi hành, đọc lại giá trị ngay sau khi điền, rồi click mở lịch chiều đi. Đã xác nhận lịch hiển thị ngày 06/01/2027. Giá trị ô ga quay về ga đã chọn trước đó khi rời ô vì lượt này chưa chọn gợi ý ga. Snapshot đã dùng bị từ chối, bàn giao giữ tab mở và thu hồi quyền Observe. 68 test Browser Agent đạt. Sau điều chỉnh đưa tab được phép lên trước để click ổn định, chạy lại 8 test controller và ca live, tất cả đạt. Lượt kiểm tra này dừng ở bước mở lịch. Tab BlaBlaCar được giữ nguyên.
  - **Nghiệm thu tra Eurostar qua Policy trên Edge CDP.** `attach_provider(..., allow_actions=True, departure=date(2027, 1, 6))` cho phép chọn gợi ý Bruxelles-Midi và Paris Gare du Nord, chọn ngày 06/01/2027, đặt 2 người lớn và bấm Rechercher. Controller kiểm tra hai ga và số khách trước khi click. Cổng điều hướng CDP chỉ cho đi qua một yêu cầu GET của tab chính khi URL khớp đúng tuyến, ngày và số khách. Playwright đọc 27 thẻ kết quả. Tàu trực tiếp 9300, 06:03–07:35, Standard 35 EUR/người theo giá hiển thị. Giữ tab kết quả mở và bàn giao. Test cục bộ xác nhận chặn sai ngày, sai số khách, URL ngoài phạm vi, iframe, POST và yêu cầu lặp. Tab BlaBlaCar được giữ nguyên. B17 vẫn mở cho ca live BlaBlaCar.
  - **Kiểm tra lại BlaBlaCar qua Edge CDP.** Tab hiện lại biểu mẫu tuyến Bruxelles → Paris. Observe vẫn phát hiện tín hiệu CAPTCHA khi đọc trang. Controller dừng và bàn giao theo B07, giữ nguyên tab và chưa gửi tìm kiếm. Chưa xác minh được phần chọn gợi ý, ngày, số khách và request điều hướng cần để tích hợp Policy của BlaBlaCar.
- [x] **B18 — Chạy vòng lặp AI trên web thật.** Khi học hoặc sửa workflow, gửi cho Groq trạng thái đã lọc và thao tác hợp lệ. Python kiểm tra đề xuất, Playwright thực hiện từng bước rồi đọc lại. Kiểm tra ngày và số khách trước khi tìm. Áp dụng giới hạn bước, thời gian và quy tắc B07 khi cần người dùng tiếp quản.
  - **B18.1–B18.5.** Thêm vòng lặp Eurostar và lệnh `scripts/run_eurostar_b18.py <endpoint> 2027-01-06` chạy bằng Windows Python hoặc WSL interop. Phạm vi thử là Bruxelles-Midi → Paris Gare du Nord, một chiều, 2 người lớn. Groq chọn trong các thao tác Policy đã duyệt. Payload chỉ có mục tiêu, ID phần tử và mô tả do Python tạo. Python kiểm tra lại thao tác, URL tra cứu và kết quả. Giới hạn tối đa 20 bước, 20 lượt Groq và cửa sổ lên lịch 120 giây. Khi gặp CAPTCHA, yêu cầu xác minh, lỗi hoặc hết giới hạn, dừng và bàn giao tab theo B07.
  - **B18.6.** 72 test Browser Agent đạt trong lượt hồi quy. Sau khi thêm ca đọc lại khi trang kết quả đang render, chạy riêng 4 test vòng lặp và tất cả đạt. Các ca gồm model giả hoàn tất 10 bước, từ chối phần tử ngoài Policy, dừng trước khi gọi Groq nếu có CAPTCHA và chỉ đọc lại kết quả sau khi đã gửi tìm kiếm.
  - **B18.7.** Lượt live đầu dùng Groq openai/gpt-oss-20b thực hiện 10 thao tác và 10 lượt gọi trong 20,92 giây, dùng 3.954 token đầu vào và 904 token đầu ra. Eurostar hiển thị 27 thẻ đúng ca tra cứu, được kiểm tra riêng qua CDP, nhưng vòng lặp bàn giao với BROWSER_UNAVAILABLE khi đọc kết quả. Đã bổ sung đọc lại có giới hạn và kiểm thử offline. Lượt hai dừng ở bước 9 với MODEL_UNAVAILABLE. Lượt ba bàn giao sau 5 thao tác vì Groq trả HTTP 429 ở lượt gọi thứ 6. Giữ B18 mở đến khi vòng lặp live tự trả verified. Không có lượt Tavily.
  - **Kiểm chứng lại B18.7 qua Edge CDP và Groq.** API probe HTTP 200, header báo 100 request/ngày và 8.000 token/phút, còn 75 request và 7.863 token tại lúc kiểm tra. Sau khi bổ sung đọc lại điều khiển, ca Bruxelles-Midi → Paris Gare du Nord, 06/01/2027, 2 người lớn đi được 9 thao tác/9 lượt Groq trước khi bàn giao vì chưa thấy nút tìm kiếm. Tiếp tục trên cùng tab với `--resume-submit`. Vòng lặp kiểm tra B07 và xác minh lại biểu mẫu trước khi gọi Groq. Lượt tiếp tục tự trả `verified`, 1 thao tác/1 lượt Groq, 6,78 giây, 379 token đầu vào và 57 token đầu ra. Tab kết quả còn mở. Không có lỗi Groq ở lượt này. Đã xác minh đường tiếp tục sau bàn giao. Tại mốc này còn chờ một lượt liền mạch từ đầu tới `verified`.
  - **Nghiệm thu B18.7 liền mạch.** Chạy Eurostar qua Windows Python từ WSL, Edge CDP và Groq openai/gpt-oss-20b cho Bruxelles-Midi → Paris Gare du Nord, ngày 06/01/2027, 2 người lớn. Lượt đầu dừng và bàn giao ở bước 6 vì bộ chọn khách chưa được nhận diện. Sau khi giới hạn selector vào phần tử đang hiển thị và chờ giao diện cập nhật, chạy lại từ đầu trong một phiên xử lý. Vòng lặp tự trả `verified` sau 10 thao tác, 10 lượt Groq, 23,22 giây, 3.949 token đầu vào và 1.057 token đầu ra. Không dùng `--resume-submit`. B07 tiếp tục hoạt động và tab kết quả còn mở sau khi ngắt CDP. 6 test vòng lặp và 9 test controller đạt.
- **B18 Accor đạt qua Edge CDP (23/12).** Python tự mở tab và Groq thực hiện 4 lượt quyết định. Trang kết quả xác nhận 07–09/01/2027, 2 người lớn, 1 phòng. Xem [PLAN_ACCOR.md](PLAN_ACCOR.md).
- [x] **B19 — Hoàn thiện workflow cho từng website.** Với BlaBlaCar Bus và Eurostar, tự tra hai chiều, ghép giá đúng thẻ, mở chi tiết và kiểm tra tổng nhóm. Với Accor, nhận URL từ Research, kiểm tra tên miền, tra 1 phòng cho 2 người trong 2 đêm, đọc tổng kỳ ở, phí và tình trạng phòng. Dùng B12 để kiểm chứng và B13 để thử link trong phiên sạch. Dừng trước đặt chỗ và thanh toán.
  - **B19.1–B19.6 (Eurostar — đã triển khai và nghiệm thu offline + live).** Thêm `guide_storage.py` (`guide_storage/eurostar/workflow_vN.json` ghi lại đúng trình tự thao tác Groq đã chọn và bước tất định của Python, tham số hóa tuyến/ngày/khách, chặn cookie/token/URL/mã thực thi/thanh toán), mở rộng `BrowserController` và `eurostar.py` hỗ trợ khứ hồi (`outbound` + `inbound`), đảo chiều (`Bruxelles-Midi` ⇄ `Paris Gare du Nord`), cả layout desktop lẫn compact (`search-optimised-desktop-basket` / `search-optimised-mobile-basket` và `cta-btn` *"Suivant : choix retour"*), chọn vé `Eurostar Standard` hai chiều bằng Python + Policy dừng tại `/search/fr-fr`, đối chiếu tổng nhóm và phí độc lập theo B12, phân loại mở lại theo B13 (gồm ca phiên sạch HTTP 403 → `reopen = unverified`), và vòng lặp `eurostar_workflow.py` (Learn giới hạn ≤ 9 lượt Groq, Replay 0 lượt Groq / 0 lượt Tavily, phát hiện drift trả `repair_needed` không tự gọi Groq).
  - **Kiểm thử offline B19 Eurostar.** 11 test mới trong `tests/test_browser_eurostar_b19.py` (gồm kiểm thử Guide lưu đúng thứ tự Groq chọn và Replay lại) cùng 32 test hồi quy (43/43 OK trên cả WSL `.venv` và Windows Python). Các test khởi chạy Chromium cục bộ trên sandbox WSL báo thiếu `libnspr4.so`; Windows venv hiện dùng Edge CDP nên chưa tải `chrome-headless-shell`.
  - **Nghiệm thu live B19.7 Eurostar (Windows Python qua WSL interop + Edge CDP `http://127.0.0.1:63001`, ngày 23/12/2026).**
    - **Learn (Bruxelles-Midi ⇄ Paris Gare du Nord, 07–09/01/2027, 2 người lớn, `--mode auto`):** Hoàn tất toàn bộ 13 bước form với **8 lượt Groq (≤ 9)** và **0 lượt Tavily**, tự chọn cặp vé `Eurostar Standard` hai chiều, xác minh tổng tiền khớp website, kiểm tra mở lại trong phiên sạch và tự lưu `guide_storage/eurostar/workflow_v1.json` theo đúng thứ tự Groq đã chọn (`open_passengers` trước `open_outbound_calendar`, kết thúc bằng `submit_search`), bàn giao tab mở theo B07 trước nút *"Aller au paiement"*. *(Lần in JSON trên stdout gặp `cp1252` với ký tự tiếng Việt của nhãn mở lại; đã sửa `sys.stdout.reconfigure(encoding="utf-8")` trong `scripts/run_eurostar_b19.py` trước khi chạy Replay.)*
    - **Replay #1 — đổi ngày (Bruxelles-Midi ⇄ Paris Gare du Nord, 08–10/01/2027, 2 người lớn, `--mode replay`):** `status = verified`, **0 lượt Groq, 0 lượt Tavily, 0 token**, 13 bước theo đúng `workflow_v1.json`, 44,56 giây. Chiều đi tàu `9300` (39,00 €/người → 78,00 €), chiều về tàu `9395` (49,00 €/người → 98,00 €), tổng tính = tổng hiển thị = **176,00 €** (`total = verified`), `fees = unverified` (tách riêng điều kiện đổi miễn phí đến 1 giờ trước giờ chạy và phí hoàn 25 €/người/chặng trước J-7), phiên sạch HTTP 200 → `reopen = verified` (`Tiếp tục trong tab đang mở`), `tab_open = true`.
    - **Replay #2 — đảo chiều (Paris Gare du Nord ⇄ Bruxelles-Midi, 08–10/01/2027, 2 người lớn, `--mode replay`):** `status = verified`, **0 lượt Groq, 0 lượt Tavily, 0 token**, 13 bước theo đúng `workflow_v1.json`, 39,19 giây. Chiều đi tàu `9489` (39,00 €/người → 78,00 €), chiều về tàu `9316` (59,00 €/người → 118,00 €), tổng tính = tổng hiển thị = **196,00 €** (`total = verified`), `fees = unverified` (tách riêng điều kiện đổi/hoàn), phiên sạch HTTP 200 → `reopen = verified` (`Tiếp tục trong tab đang mở`), `tab_open = true`.
    - **Lệnh tái lập (Windows Python + Edge CDP):**
      - Learn: `python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --outbound 2027-01-07 --inbound 2027-01-09 --adults 2 --mode auto`
      - Replay đổi ngày: `python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --outbound 2027-01-08 --inbound 2027-01-10 --adults 2 --mode replay`
      - Replay đảo chiều: `python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --origin "Paris Gare du Nord" --destination "Bruxelles-Midi" --outbound 2027-01-08 --inbound 2027-01-10 --adults 2 --mode replay`
  - **Chốt Eurostar B19.1–B19.7.** Sau nghiệm thu live, siết B19.5 để chỉ gắn nhãn **Đặt vé** khi phiên sạch xác nhận đúng mã tàu và hạng Eurostar Standard ở từng chiều trong giỏ vé. Nếu thiếu bằng chứng, dùng kết quả xác minh tab cũ hoặc link tra cứu. Chạy lại 12 test B19 và 6 test mở lại trên WSL, đạt 18/18. Kết quả live ở trên thuộc lần chạy trước bản sửa này.
  - **B19 Accor — đã hoàn tất Learn, Replay, Research → Accor, ca biên và Repair qua Edge CDP (23–24/12/2026).**
    - **Learn & Replay tự nhiên (ibis Paris Gare de Lyon Ledru Rollin 12th, mã 1937, 1 phòng, 2 người lớn, 2 đêm):** Learn kỳ `07–09/01/2027` xác minh **274,42 EUR** ở cả thẻ giá và `Pricing conditions` (đã gồm thuế và phí), dùng **4 lượt Groq / 0 Tavily** (11,70 s vòng điều khiển), lưu `guide_storage/accor/workflow_v1.json`. Replay kỳ `14–16/01/2027` xác minh **344,02 EUR** với **0 Groq / 0 Tavily** (8,12 s). Phiên sạch khôi phục đúng bộ lọc, B13 gắn nhãn **Tiếp tục trong tab đang mở** trên tab gốc.
    - **Research → Accor & tính độc lập Guide:** Lượt Research thật (1 lượt Tavily) trả ứng viên `all.accor.com` mã 1937 (`src_1`), đưa vào `--stay-json` để Replay kỳ `07–09/01/2027` xác minh **274,42 EUR** với **0 Groq / 0 Tavily** ở pha Browser. Chuỗi chạy xen kẽ `Eurostar → Accor → Eurostar → Accor` qua Edge CDP đạt với Guide riêng của từng hãng, 0 Groq và 0 Tavily mỗi lượt.
    - **Ca biên trên tab Accor thật (24/12):** Các lượt tra tự nhiên (`31/12/2026`, `07/01/2027`, `31/12/2027`) đều còn giá công khai; các trạng thái `sold_out`, `member_rate_only` và `repair_needed` (0 Groq khi lệch thứ tự biểu mẫu) được xác nhận bằng mô phỏng DOM/thứ tự điều khiển trên tab Accor thật.
    - **Hoàn tất các bản vá ổn định và nghiệm thu Repair live (Groq thật, thư mục Guide tạm — Antigravity tiếp nối Codex, 24/12):**
      - *Bản vá trong code chính:* (1) chuyển `repair_regression(proposed)` và `save_accor_guide()` ra sau khi bàn giao và đóng phiên `BrowserController` trong `accor_workflow.py` để triệt tiêu lỗi lồng Playwright Sync và tranh chấp CDP; (2) tách mã lỗi chi tiết `AccorActionError(code)` theo từng bước trong `controller.py` và `accor_loop.py` thay cho `ACCOR_ACTION_FAILED` chung chung (không ghi URL/DOM/PII); (3) bổ sung `wait_for_load_state("load", timeout=6000)` trong `attach_accor()` sau HTTP 200 để JS kịp gắn sự kiện trước khi Replay 0 Groq thao tác ngay; (4) kiểm tra `is_visible()` cho nút tăng/giảm khách trong `act_accor()` và chỉ bấm mở lại `#compo-summary` tối đa 1 lần nếu hộp thoại chưa mở (tránh bấm nút ẩn hoặc bẫy toggle).
      - *Kết quả Repair live trên Edge CDP `http://127.0.0.1:63127`:* Đã xác nhận cả nhánh **fail-closed** (`repair_regression_failed`, giữ nguyên `v1`, không xuất `v2` khi một lượt hồi quy lỗi) và nhánh **xuất thành công `workflow_v2.json` trong thư mục tạm** (exit 0: pha Repair dùng **4 lượt Groq / 0 Tavily**, 1.400 prompt + 243 completion token, 10,86 s, học thứ tự mới `party → check_in → check_out → submit`, xác minh **274,42 EUR**; Hồi quy #1 bố cục gốc đạt `verified` **274,42 EUR** trong 7,31 s với **0 Groq**; Hồi quy #2 bố cục mô phỏng drift đạt `verified` **274,42 EUR** trong 7,42 s với **0 Groq**; bản `guide_storage/accor/workflow_v1.json` chính thức được giữ nguyên).
    - **Kiểm thử hồi quy & phần còn lại:** 325 test offline trên WSL đạt (gồm 96 test `test_browser*.py` chạy Chromium thật và 15 test Accor). Xem thêm [PLAN_ACCOR.md](PLAN_ACCOR.md) và cuối [SPEC.md](SPEC.md).
- [x] **B20 — Nghiệm thu từ đầu đến cuối.** Chạy từ lệnh Python của dự án trên cả ba website. Đối chiếu đầu ra với trang thật. Đổi tuyến hoặc ngày để Replay, xác nhận 0 Groq cho Replay và 0 Tavily tìm vé. Chạy lại BlaBlaCar sau Eurostar để kiểm tra tính độc lập. Ghi lệnh, đầu vào, kết quả, lượt API, cách mở lại và mọi bước cần người dùng can thiệp. Đánh dấu lại từng mục B08, B10, B13, B14 khi có đủ bằng chứng tương ứng.

**Mốc demo trước tích hợp.** Dùng ca BlaBlaCar trong B20. Người dùng xem agent tra vé, kiểm tra giá, chọn chuyến và tiếp quản. Lần chạy thứ hai đổi đầu vào và đo số lượt Groq. Ghi riêng link mở lại thành công và trường hợp chỉ bàn giao được tab.

## Năm quyết định triển khai

### 1. Tính chi phí lưu trú — Task 13, 18–19

- Có tổng giá cho đúng ngày và số khách thì dùng tổng đó, ghi rõ khoản chưa bao gồm. Nếu biết số tiền của khoản còn thiếu thì cộng đúng một lần.
- Có giá từng phòng theo từng đêm thì cộng từng mức giá và các phí áp dụng đúng một lần. Giữ đơn vị tính và phạm vi phí để tránh vừa cộng tổng báo giá vừa cộng các dòng đã nằm trong tổng.
- Chỉ có giá “từ” hoặc thiếu thông tin chia phòng thì ghi **ước tính** nếu đủ căn cứ, kèm giả định về ngày, khách, loại phòng, số phòng hay phí khi có liên quan. Không mặc định giá “từ” áp dụng cho cả kỳ lưu trú.
- Nếu chưa đủ căn cứ để tính, đánh dấu **chưa xác minh được chi phí lưu trú** và để ngân sách ở trạng thái **chưa xác nhận**. Không tính chi phí chưa biết là 0 hay dùng tổng thiếu khoản bắt buộc để kết luận trong ngân sách. Nếu đủ dữ liệu ước tính, gắn nhãn ngân sách **theo ước tính**.

### 2. Tạo phương án theo ưu tiên — Task 13–14, 17, 21

- Dùng chung tập ứng viên có nguồn cho ba phương án. Research và Transport dùng chung Browser Agent, mỗi website có quy trình riêng.
- **Tiết kiệm** giảm chi phí, **Cân bằng** dung hòa chi phí với trải nghiệm và nhịp độ, **Trải nghiệm** ưu tiên hoạt động đúng sở thích. Có thể giữ cùng khách sạn và thay cách phân bổ tiền. Đánh giá sự khác biệt bằng lựa chọn thực tế, chẳng hạn hoạt động, tuyến đi hoặc khoản chi, thay vì bằng tên phương án.
- Trả tối đa ba phương án đủ căn cứ và giải thích nếu ít hơn. Phương án còn thiếu giá hoặc thời gian thiết yếu có thể trình bày riêng với trạng thái chưa xác nhận.

### 3. Nguồn và phạm vi áp dụng của giá — Task 13–15, 18–19, 23

- Schema ứng viên lưu số tiền hoặc khoảng giá khi có, tiền tệ, đơn vị tính (ví dụ theo người, theo nhóm, theo phòng/đêm hoặc toàn kỳ), URL và thời điểm tra cứu. Ghi ngày áp dụng, số khách, khoản bao gồm/chưa bao gồm và giả định nếu nguồn cung cấp hoặc tính toán cần dùng.
- Phân biệt giá áp dụng cho ngày và số khách cụ thể, giá “từ”, giá ước tính và giá chưa biết. Nguồn chính thức có thể chỉ công bố giá “từ”. Hiển thị mức độ xác nhận ở bảng chi phí.
- `TripState` giữ yêu cầu, ứng viên, nguồn, trạng thái thiếu dữ liệu, lỗi và số lượt đã dùng. Mỗi bước trả phần cập nhật rõ ràng để dễ kiểm thử và chuyển sang LangGraph.

### 4. Nhóm khu vực và kiểm tra di chuyển — Task 13–14, 17, 19

- Ghi khu vực/quận khi có căn cứ, gom điểm gần nhau theo buổi và dành thời gian cho các chặng.
- Evaluator so khoảng trống giữa hai hoạt động với thời gian di chuyển có căn cứ. Khi thiếu thời gian đáng tin, gắn **chưa xác minh** cho chặng liên quan. Cùng khu vực hoặc khoảng cách đường chim bay chỉ hỗ trợ sắp xếp. Tích hợp API định tuyến để sau nếu cần.

### 5. Tách cấu hình model — Task 11, 17, 20–21, 24

- `TOOL_MODEL` dùng cho tool calling và vòng lặp tìm kiếm Chặng 3–4. Chọn model nhẹ, nhanh, rẻ và hỗ trợ gọi tool.
- `PLANNER_MODEL` dùng cho tạo và sửa lịch trình ở Chặng 5. Chọn model mạnh hơn về reasoning và structured output. Hai cấu hình độc lập ngay từ thiết kế, khai báo lựa chọn qua biến môi trường hoặc cấu hình ứng dụng.
- Chốt tên model khi triển khai dựa trên model khả dụng, khả năng đáp ứng schema và ngân sách. So sánh trên cùng bộ chuyến mẫu theo tỷ lệ vượt kiểm tra schema/ràng buộc, mức khác biệt giữa phương án, thời gian và chi phí. Tách kiểm thử mock khỏi lần xác minh API thật.

## Lộ trình gốc và mốc đã có

| Task | Kết quả hoặc tiêu chí hoàn thành |
| --- | --- |
| 01 ✅ | Thiết kế dữ liệu đầu vào và ví dụ hợp lệ/không hợp lệ. |
| 02 ✅ | Ubuntu WSL, Python, Git, VS Code và `.venv` chạy được; có commit setup. |
| 03 ✅ | Pydantic `TravelPreferences` chuẩn hóa và kiểm tra yêu cầu. Tên trường ngày đi là `departure_day`. |
| 04 ✅ | Kiểm thử ràng buộc đầu vào và ngày về. |
| 05 ✅ | Kết nối Groq với key qua môi trường; đã thử `openai/gpt-oss-20b`. |
| 06 ✅ | Schema `Activity`, `TripDay`, `Itinerary` và tổng chi phí hoạt động. |
| 07 ✅ | Tạo lịch trình có cấu trúc từ fixture Paris và đối chiếu dữ liệu nguồn. |
| 08 ✅ | Xử lý lỗi API, JSON/schema và CLI; có test offline. |
| 09 ✅ | Tool Tavily độc lập, trả kết quả có URL và thời điểm tìm. |
| 10 ✅ | Groq thực hiện một chu trình model → tool → model; có kiểm tra tên và tham số tool. |
| 11 ✅ | Mở rộng workflow Python thành vòng lặp có giới hạn; dùng `TOOL_MODEL`. Tái sử dụng hợp đồng tìm kiếm hiện có (`max_results` 1–5, mặc định 3). Dừng khi có câu trả lời, hết lượt hoặc lỗi cần báo. |
| 12 ✅ | Test offline bằng mock cho nhiều lượt, trả lời trực tiếp, tool lỗi, tham số sai và hết lượt. |
| 13 | Đã có Research và kiểm tra nguồn. Supervisor đã gọi Accor từ chỗ ở Research. Lượt live 25/12/2026 trả URL ngoài `all.accor.com` nên chưa có giá phòng. |
| 14 | Đã có GTFS, giá tuyến tham khảo và vé nội thành. Supervisor gọi Eurostar, BlaBlaCar và `local_fare` với 0 Tavily tìm vé. Luồng mặc định vẫn chạy GTFS. |
| 15 ✅ | TripState và test offline đã có. Mở rộng tương thích ở 16a. |

## Sau B20 — tích hợp và nghiệm thu

### Task 16 — Supervisor

- [x] **16a.** Bổ sung báo giá, mức xác minh và cách mở lại vào TripState. Đọc được JSON cũ, giữ khác biệt giữa chưa chạy, thiếu giá và giá 0. Giữ phiên trình duyệt riêng ngoài JSON.
- [x] **16a.1.** TripRepository dùng SQLite local cho một người, lưu và khôi phục TripState, kiểm tra revision khi sửa hoặc xóa. Khi nối Supervisor ở 16d, gọi checkpoint sau mỗi bước quan trọng.
- [ ] **16b.** Nối Research với tra phòng. Khi trình duyệt lỗi, vẫn trả chỗ ăn, chỗ chơi và nguồn hợp lệ.
  - Đã nối trong `supervisor.py` và `providers.py`. Replay Accor dùng Guide v1. Thiếu `room_count` thì mặc định 1 phòng. Live 25/12/2026 Research trả chỗ ở ngoài Accor nên bước Accor dừng `ValueError` trước khi mở tab. Còn lọc hoặc ưu tiên URL `all.accor.com` trước khi chốt 16b.
  - **16b.1–16b.2 (25/12/2026).** Đã thêm trace Research, giữ nguyên logic chọn chỗ ở. Live Research cùng hành trình Bruxelles → Paris: Groq hỏi Tavily `Paris hotel 2026-12-28 to 2026-12-31 budget 200 per night 2 adults`, không giới hạn Accor. Tavily trả 3 nguồn, không có `all.accor.com`. Groq chọn 2 bài viết khách sạn ngoài Accor. Lượt 2 tìm giá vé Eiffel Tower. 3 Groq, 2 Tavily, khoảng 4,9 giây. Chưa đổi prompt, domain Tavily hay bộ lọc URL.
- [ ] **16c.** Nối Transport với hai hãng và vé nội thành. Kiểm tra luồng mặc định gọi 0 Tavily tìm vé và 0 GTFS. Giữ đường chạy cũ để kiểm thử. Một hãng lỗi vẫn trả kết quả hãng kia.
  - Đã nối Eurostar, BlaBlaCar và `local_fare`. Live cùng ngày: Eurostar `partial` vì phí chưa xác minh, 82 € và 95 € mỗi người; BlaBlaCar HTTP 403 chiều đi, bàn giao B07, giữ kết quả Eurostar; nội thành ước tính 34,60 €. Transport dùng `max_searches=0` nên 0 Tavily tìm vé. GTFS vẫn chạy, 64 chuyến đi / 59 chuyến về. Còn chốt 0 GTFS hoặc sửa tiêu chí này.
- [ ] **16d.** Supervisor chạy tuần tự, giới hạn chung 6 lượt Tavily mỗi kế hoạch. Theo dõi riêng lượt Groq, bước trình duyệt và thời gian. Thử hết quota và hủy giữa chừng.
  - Đã có `run_trip()`, checkpoint SQLite, `completed_steps`, đếm Groq / Tavily / bước trình duyệt / thời gian. Live 25/12/2026 dùng 3 Groq, 2 Tavily, 19 bước trình duyệt. Còn kiểm tra tiếp tục chuyến đã lưu và hết quota trên live.

### Task 17–21 — Tính tiền trước khi lập lịch

Thứ tự thực hiện 18 → 21a → 17 → 19 → 20 → 21b. Giữ số task theo tài liệu cũ.

- [x] **18a.** Chuẩn hóa từng phương án cho cả nhóm, giữ cảnh báo phí chưa rõ. Thử giá theo người, theo nhóm, khứ hồi và hai đêm khác giá.
- [ ] **18b.** Cộng nội thành, ăn uống, hoạt động và dự phòng 10% ngân sách ban đầu của nhóm. Phí thẻ đã nằm trong `local_fare.total_cents`. Thử thiếu giá chiều về và giá bằng 0. Khi chỉ còn phí chưa rõ, giữ giá hiển thị, cảnh báo phí và để ngân sách chưa xác nhận.
  - Cursor đã viết `budget.py` và 15 test trên worktree. Bản repo chính đã tích hợp để chạy test. Còn đồng bộ đơn vị phí `"group"` từ worktree, rồi gọi hàm này từ Supervisor khi đã có giá vé và phòng.
- [ ] **21a.** Ghép vé đi, về và phòng. Loại tổ hợp sai ràng buộc, xếp theo chi phí có thể so sánh. Chỉ tuyên bố rẻ nhất trong tập đã kiểm tra đủ dữ liệu.
- [ ] **17.** Planner dùng `PLANNER_MODEL` xếp lịch theo giờ đến/về, khu vực và sở thích. Giữ mã ứng viên, nguồn và giá đã chọn.
- [ ] **19.** Evaluator tính lại tổng theo lịch thật, kiểm tra ngày, trùng giờ, di chuyển và ngân sách. Phân biệt vi phạm với thiếu bằng chứng.
- [ ] **20.** Cho Planner sửa tối đa một lần, kiểm tra lại rồi báo ràng buộc còn vi phạm.
- [ ] **21b.** Trả tối đa ba phương án khác biệt. Thử trường hợp chỉ có hai phương án khả thi.

### Task 22–24 — Streamlit và nghiệm thu MVP

- [ ] **22.** Form tạo TravelPreferences. Xác nhận cấu hình phòng khi cần. Dữ liệu sai phải dừng trước khi gọi dịch vụ.
- [ ] **23a.** Hiển thị các sự kiện thật, nút Dừng, Tôi tiếp quản và Trả quyền. Thử chuyển quyền giữa lúc tìm, tránh chạy lặp khi giao diện cập nhật.
- [ ] **23b.** So sánh phương án, nguồn, giờ tra, phí và giả định. Bấm thử từng loại nút ở B13 từ đúng phương án đã chọn.
- [ ] **24a.** Chạy hồi quy offline cho Paris, Lyon và Strasbourg. Bao gồm sai ngày, hết chỗ, link mất trạng thái, prompt injection, quá số bước và lỗi một hãng.
- [ ] **24b.** Chạy thật một hành trình khứ hồi và một khách sạn cho hai người. Đối chiếu từng chiều, tổng phòng, tổng chuyến và bàn giao. Ghi số link đúng / số thử, số ca chỉ tiếp quản được, thời gian, lượt API và lỗi. Chỉ đánh dấu đạt với phần đã quan sát.

**Sau MVP.** Task 25 chuyển sang LangGraph. Task 26 so sánh với workflow Python. Xem xét VLM khi DOM và cây trợ năng thiếu dữ liệu, extension Chrome/Edge khi cần thao tác trong trình duyệt cá nhân.

## Ca nghiệm thu cần giữ khi mở rộng

- Hai đêm giá 80 và 120 EUR cho một phòng phải ra 200 EUR trước phí chưa gồm. Báo giá tổng đã chứa phí thì không cộng lại. Giá “từ” thiếu căn cứ cho kỳ ở phải giữ ngân sách **chưa xác nhận**.
- Tập ứng viên chỉ đủ hai phương án hợp lệ thì hiển thị hai. Kiểm tra sự khác nhau về chi phí, lựa chọn hoạt động hoặc nhịp tham quan.
- Hai điểm cùng quận nhưng thiếu thời lượng đáng tin vẫn có chặng **chưa xác minh**. Nếu thời lượng có căn cứ vượt khoảng trống, báo vi phạm lịch.
- Kiểm thử model cấu hình độc lập và mỗi bước dùng đúng vai trò. Dùng mock để kiểm tra luồng và giới hạn, dùng bộ chuyến mẫu cho đánh giá chất lượng.

## Mốc kiểm thử trước Task 11 — 01/12/2026

- Windows, Python 3.12, PYTHONPATH=src. Lệnh: `python -m unittest discover -s tests -v`.
- Kết quả: exit code 1, một lỗi khi nạp `test_tool_calling`. Workspace thiếu `travel_planner.integrations`. Không có ca kiểm thử thực nào được chạy.
- Repo WSL: phiên làm việc nhận `Wsl/E_ACCESSDENIED`. Chưa xác nhận được mốc kiểm thử trên checkout đầy đủ.

- Chạy lại sau khi bổ sung hai module tích hợp và trước khi sửa code Task 11. Trên Windows, Python 3.12.4, với PYTHONPATH=src, lệnh `python -m unittest discover -s tests -v` chạy đủ 13 test hiện có trong `test_tool_calling.py`. Kết quả 13/13 đạt trong 0,018 giây, exit code 0. Test dùng mock Groq và Tavily. Kết quả áp dụng cho workspace Windows.
## Nghiệm thu Task 11 — 01/12/2026

Cả hai lệnh chạy offline từ cùng workspace Windows, với Python 3.12.4 và `PYTHONPATH=src`. Groq và Tavily được giả lập.

| Lệnh | Kết quả | Thời gian | Mã thoát |
| --- | --- | --- | --- |
| `python -B -m unittest discover -s tests -p test_agent_loop.py -v` | 5/5 đạt | 0,008 giây | 0 |
| `python -B -m unittest discover -s tests -v` | 18/18 đạt, gồm 13 test hồi quy | 0,029 giây | 0 |
