# Kế hoạch triển khai Accor qua Edge CDP · B17–B19

**Kế hoạch và nhật ký triển khai · 23/12/2026**

- A đạt qua Edge CDP với hồ sơ thử nghiệm mới. Python tự mở tab, thao tác và xác nhận đúng kỳ 07–09/01/2027, 2 người lớn, 1 phòng. Vòng điều khiển 7,98 giây, 0 Groq, 0 Tavily, tab còn mở.
- B18 đạt cùng kỳ ở. Groq chọn 4 bước trong 4 lượt, dùng 1.518 token vào và 375 token ra, 0 Tavily. Vòng điều khiển 10,81 giây, đúng bộ lọc và tab còn mở.
- B19 Learn, Replay và Research → Accor đã kiểm chứng qua Edge CDP cho cơ sở 1937. Biên bản và giới hạn còn lại nằm ở cuối [SPEC.md](SPEC.md).

Mục tiêu là chạy một lệnh Python từ dự án để mở Accor trong Edge, tự tra phòng từ ứng viên Research, kiểm chứng báo giá công khai và bàn giao tab. Lần đầu học cách thao tác, lần sau đổi ngày và dùng lại Guide với 0 lượt Groq và 0 lượt Tavily. Dừng trước mọi thao tác tạo đặt chỗ, nhập thông tin cá nhân hoặc thanh toán.

| Thứ tự | Kết quả phải trình diễn | Điều kiện chuyển bước |
|---|---|---|
| A · Controller và B17 Accor | Từ Edge đang chạy CDP, Python tự mở khách sạn, thao tác biểu mẫu bằng Policy và gửi một tìm kiếm xác định trước | Xác nhận trang kết quả thật đúng cơ sở, ngày, phòng và khách. Ngắt CDP vẫn giữ tab |
| B · B18 Accor | Groq chọn thao tác trong vòng lặp thật trên biểu mẫu mới | Một lượt chạy liền mạch từ đầu, không điền hộ, có bằng chứng đọc lại kết quả |
| C · B19 Accor | Learn, kiểm tra phòng và giá, mở lại phiên sạch, lưu Guide, Replay đổi ngày | Hai kỳ ở đạt bằng code dự án, Guide độc lập với Eurostar và có bằng chứng nguồn Research |

Làm lần lượt A → B → C. Có thể làm fixture độc lập khi website bị chặn. Giữ mốc live tương ứng ở trạng thái mở. B18 Eurostar đã đạt riêng. Không đánh dấu B19 toàn dự án hoặc B20 hoàn tất khi chỉ xong Accor.

## 0. Chuẩn bị và mốc đối chiếu

- Checkout chính là `/home/quy/projects/travel-planner` trên Ubuntu-22.04. Từ PowerShell dùng `\\wsl.localhost\Ubuntu-22.04\home\quy\projects\travel-planner`. Bản trên ổ D kết thúc ở Task 14. Đọc `rule.md`, `README.md`, `PLAN.md` B07, B12–B20 và phần Browser Agent cuối `SPEC.md`. Kiểm tra `git status --short --branch`, `git diff` và file chưa theo dõi. Nhiều module, script, test và Guide Eurostar đang nằm ngoài Git. Làm trên checkout có đủ chúng, ghi mốc HEAD và hash Guide Eurostar trước khi sửa. Giữ các thay đổi đang có, để người dùng quyết định commit.
- Các đường dẫn module Browser bên dưới tính từ `src/travel_planner/browser/`. Đọc `controller.py`, `observe.py`, `policy.py`, `accor.py`, `eurostar_loop.py`, `eurostar_workflow.py`, `guide_storage.py`, `validation.py`, `link_verification.py`, `reopen.py` và hai CLI Eurostar. Chạy hồi quy mục 5 trước sửa. Ghi lỗi môi trường riêng.
- B15 đã có `extract_accor_hotel`, `build_accor_search`, `parse_accor_booking_url`, `replay_accor_search`. Request luôn có `dom_state_verified=False`. Lần kiểm tra WSL headless gần nhất có lúc đọc ngay ra 0 điều khiển, sau chờ đọc được 115. Đã thấy hai “See rates”, “Check-In”, “Check-out”, “1 Room, 1 Adult”. Đây là gợi ý khảo sát. Xác định lại locator và hành vi điều hướng trên Edge. Số phần tử không phải tiêu chí sẵn sàng.
- Ca chuẩn là [ibis Paris Gare de Lyon Ledru Rollin 12th, mã 1937](https://all.accor.com/hotel/1937/index.en.shtml), 41/43 avenue Ledru Rollin, 75012 Paris, tiếng Anh, EUR, 1 phòng, 2 người lớn, 2 đêm. Kỳ A 07–09/01/2027, kỳ B 14–16/01/2027. Nếu đã qua hoặc hết phòng, ghi kết quả gốc rồi chọn hai kỳ tương lai cách nhau 7 ngày có phòng. Giá B15 263,11 và 341,41 EUR chỉ là lịch sử. Đối chiếu giá trong cùng lượt chạy.
- Dùng Windows Python có Playwright 1.57 và môi trường Groq đã dùng cho Eurostar, trực tiếp hoặc qua WSL interop. Edge chạy với hồ sơ thử nghiệm riêng trên loopback. Lấy cổng hiện hành từ phiên này, không mặc định 63001. Phân biệt khởi động Edge với tự mở trang trong Edge đã bật CDP. Không yêu cầu người dùng mở sẵn trang khách sạn cho ca nghiệm thu tự mở.

## A. Sửa BrowserController trước khi chạy AI

### A1. Hợp đồng đầu vào và quyền phiên

1. Trong `controller.py`, giữ mặc định chỉ đọc của `attach_provider()` và các tham số Eurostar hiện tại. Thêm tham số riêng dạng `accor_request: AccorSearchRequest | None` hoặc entry point tương đương. Chỉ mở quyền Accor khi caller bật `allow_actions=True`, có request hợp lệ, provider và URL cùng khách sạn. Dựng lại request từ dữ liệu đã kiểm tra. Từ chối tham số lẫn giữa các hãng, ngày quá khứ, khoảng ngày sai và số phòng ngoài phạm vi. Giữ BlaBlaCar ở quyền hiện có.
2. Đề xuất hai chế độ rõ ràng. `new` tạo trang riêng trong đúng context Edge thử nghiệm, gắn kiểm soát trước khi tải URL chuẩn, giữ tham chiếu trang đó suốt phiên. `attach` chỉ chấp nhận đúng một tab phù hợp, kiểm tra URL đầy đủ, từ chối khi 0 hoặc nhiều tab khớp. Nếu không xác định duy nhất context để tạo trang, dừng. Không lấy tab đang active theo vị trí. Kết thúc chỉ giải phóng listener, route, CDP session và client, giữ Edge và tab bàn giao.
3. Controller sở hữu vòng đời, kiểm tra tab, snapshot, quyền, điều hướng và B07. Đặt logic nhận diện form, ngày, khách, kết quả trong adapter Accor riêng, chẳng hạn `accor_controls.py`. Giữ `accor.py` dùng được cho xử lý URL thuần. Chỉ tách phần dùng chung cần thiết từ Eurostar. Không chuyển quyền truy cập Page thô cho Groq, CLI hoặc Guide.

### A2. Bảo vệ điều hướng và thao tác

- Kiểm tra các điểm `_configure_provider`, `_arm_cdp_routes`, `_guard_cdp_document`, `observe`, `preview_action`, `act`, `_on_navigation`, `return_control` và dọn phiên. Hiện tại có nhánh chặn provider khác Eurostar, origin Accor chỉ cho /hotel và logic điều khiển CDP chuyên cho tàu. Chỉ bỏ điều kiện chặn sau khi từng điểm có nhánh Accor và test từ chối.
- Khảo sát chỉ đọc trên trang thật trước. Ghi loại điều hướng, đường dẫn và tên tham số đã lọc. Trang đầu chỉ chấp nhận HTTPS all.accor.com đúng /hotel/{id}/index.{locale}.shtml. Khi gửi, chỉ mở quyền một lần cho tìm kiếm ở khung chính đã duyệt. Dùng parser B15 so mã, locale, dateIn, nights và compositions với request. Kiểm tra tham số trùng, chuyển hướng, mã hóa và các cờ ảnh hưởng giá. Chặn host khác, sai cơ sở, iframe điều hướng thay khung chính, popup, POST chưa duyệt, điều hướng lặp và đường dẫn đặt chỗ/thanh toán. Kiểm từng hop trước khi gửi. Không cho phép toàn bộ /booking/.
- Nếu website dùng SPA, kiểm lại URL, trạng thái form và nội dung mới sau thay đổi trong cùng tài liệu. Nếu cơ chế thật khác giả định GET, dừng để bổ sung fixture và quy tắc hẹp trước khi thử tiếp. Không log query chứa token. Không đưa dữ liệu phiên vào URL Replay.
- Chờ có giới hạn theo điều kiện DOM. Khảo sát banner cookie trước, từ chối cookie tùy chọn nếu có nút phù hợp. Giới hạn thao tác vào form đặt phòng và hộp thoại đang mở. Mỗi bước chỉ chọn một phần tử hiển thị, bật, đúng vai trò, thuộc form mong đợi. Phân biệt liên kết cuộn tới khu phòng và nút gửi “See rates”. Chọn ngày bằng đủ năm/tháng/ngày, xử lý qua tháng, ngày vô hiệu, ngày trùng trên hai lịch. Đọc lại sau mỗi click, tính số lần tăng hoặc giảm từ giá trị hiện tại, xác nhận 1 phòng, 2 người lớn, 0 trẻ em.
- Trước submit, đọc lại cơ sở, hai ngày, số đêm, phòng và khách từ DOM. Sai hoặc thiếu thì dừng. Sau submit chỉ chờ kết quả mới, không bấm lại nếu chậm. Phân biệt skeleton, kết quả, thông báo hết phòng rõ ràng, lỗi đọc và bị chặn. Xóa snapshot cũ khi trạng thái đổi.
- B07 có ưu tiên cao nhất ở mọi bước, gồm lúc chờ, đọc chi tiết và mở lại. CAPTCHA hiển thị, đăng nhập bắt buộc, 2FA hay trường nhạy cảm cần thao tác thì thu hồi quyền, ngừng đọc và gọi model, giữ tab để người dùng tiếp quản. Chỉ tiếp tục sau trả quyền rõ ràng và kiểm tra lại tab, URL, trạng thái. HTTP 403 hoặc phiên tạm dừng thì kết thúc lượt tự động. Dừng trước đặt chỗ, thanh toán. Phân biệt iframe ẩn và đường dẫn đăng nhập tùy chọn với yêu cầu bắt buộc.

### A3. Nghiệm thu Controller với 0 Groq, 0 Tavily

- Mở rộng `scripts/check_edge_cdp.py` bằng cờ tường minh cho ca Accor, mặc định vẫn chỉ đọc. Thử từ Edge chưa có tab khách sạn. Python tự mở, từ chối cookie nếu cần, chọn kỳ A và nhóm khách, gửi đúng một lần, đọc lại tóm tắt kết quả. Dùng cùng API Controller mà B18 sẽ gọi.
- Test fixture và CDP giả trong `tests/test_browser_controller.py` hoặc module Accor riêng. Bao phủ hai tab giống nhau, sai cổng/host, snapshot hết hạn, DOM thay đổi, nút giả ngoài form, ngày bị khóa, sai khách, redirect sai đích, gửi hai lần, trả quyền quá sớm. Đích bị cấm nhận 0 request trong harness cục bộ. Sau disconnect kiểm tra lại tab gốc và một tab ngoài phạm vi.
- Qua A khi ca live có bằng chứng trước và sau submit khớp kỳ A, tab còn mở và kiểm thử quyền Eurostar đạt. Nếu chỉ mở được trang hoặc thấy controls, ghi rõ bước dừng.

## B. B18 Accor · Vòng lặp AI trên website thật

1. Thêm `accor_loop.py`, `scripts/run_accor_b18.py`, `tests/test_browser_accor_loop.py`. Tham chiếu `run_eurostar_search()`, dùng lại `decision.py`, `integrations/groq_browser.py` và prompt đã lọc trong `prompts/`. Tách hàm xây danh sách thao tác để B19 Learn dùng lại.
2. Mỗi vòng quan sát → kiểm B07 → xác định trạng thái → liệt kê hành động được Policy duyệt → Groq chọn ID hợp lệ → Python xác thực schema, snapshot và quyền ngay trước thao tác → thực hiện → đọc lại và so với hậu điều kiện. Chỉ gửi mục tiêu tối thiểu và mô tả do Python tạo. Python giữ ngày, số khách, URL và locator. Từ chối ID ngoài danh sách, trường dư, JSON lỗi, chỉ dẫn chèn từ trang.
3. Groq chọn bước có ý nghĩa như mở lịch, mở bộ chọn khách, gửi tìm kiếm. Python xử lý phần tất định như ngày cụ thể, số lần tăng khách và xác nhận. Chỉ đề xuất submit nếu form khớp. Không ép thứ tự cố định giữa các thao tác độc lập. Ghi thứ tự thành công thực tế để chuẩn bị B19.
4. Theo giới hạn B18 Eurostar, tối đa 20 bước, 20 lượt model, 120 giây cho vòng lặp. Dùng đồng hồ monotonic, giới hạn timeout từng lần theo thời gian còn lại, tắt retry ngầm. Dừng khi lặp trạng thái không tiến triển, hết ngân sách, lỗi model, HTTP 429 hoặc mất tab. Chờ trang tải không tiêu tốn lượt model. Tách thời gian chờ kết quả nếu có và báo tổng thời gian thực.
5. Offline dùng Groq giả với hai thứ tự hợp lệ, thao tác sai, phản hồi muộn, form giữ 1 khách sau click, kết quả cũ, 429, B07 và timeout. Live chạy kỳ A từ tab mới với Groq thật. Chỉ đạt khi có lượt Groq thành công, tìm đúng một lần, DOM xác nhận đủ bộ lọc và trạng thái kết quả, 0 Tavily, exit 0 và tab còn mở. Báo riêng lượt cần tiếp quản hoặc resume. Mốc này xác minh tìm kiếm, giá thuộc C.

## C. B19 Accor · Hoàn thiện workflow

### C1. Nối đầu vào Research và chuẩn hóa phần dùng chung

- Entry point đề xuất `run_accor_b19` trong `accor_workflow.py` nhận `StayCandidate`, kỳ ở yêu cầu, nhóm khách, endpoint và mode. Lấy `str(candidate.source.url)`, kiểm tra lại qua B15 mỗi lần. Lấy ngày và nhóm từ yêu cầu hiện hành. Phát hiện mâu thuẫn về cơ sở hoặc điều kiện của báo giá cũ, không tái sử dụng giá Research. URL ngoài phạm vi hoặc thiếu ứng viên hợp lệ phải có lý do và 0 thao tác web.
- Tách hai phép thử. Dùng URL 1937 cố định để tái lập độc lập. Với B15 end-to-end, lấy một ứng viên từ `research_trip(...).stays` thực hoặc bản xuất có nguồn từ lần Research thật, ghi rõ nguồn và thời điểm. Chạy trực tiếp ứng viên đó qua entry point. Nếu chỉ có URL nhập tay, B15 Research vẫn mở. Đếm chi phí Research riêng. Replay dùng lại đầu vào đã lưu hợp lệ, không khởi chạy Research.
- Chốt giao diện chung theo những gì A và B đã chứng minh. Mỗi provider tự xác định hành động, xác minh form, đích điều hướng và kết quả. Controller dùng cùng cơ chế cấp quyền, dừng và bàn giao. Chạy lại CLI và test Eurostar sau mỗi lần tách logic.

### C2. Guide Storage và Learn

- `guide_storage.py` đã có `guide_path` và `next_guide_version` cho nhiều provider. Dùng chung đọc phiên bản theo số, kiểm tra đường dẫn và ghi độc quyền. Giữ các hàm Eurostar hiện có và khả năng đọc Guide v1. Dùng schema Accor riêng, strict, cấm trường dư, kiểm tra provider, phiên bản file và thứ tự hợp lệ. Không nới tập thao tác Eurostar.
- Guide tại `guide_storage/accor/workflow_vN.json`. Ghi bước thành công theo thứ tự thật, nguồn quyết định Groq/Python, điều kiện áp dụng và hậu điều kiện. Tham số hóa hotel_id, locale, check_in, check_out, adults, rooms qua tên trường. URL lấy từ request đã kiểm tra. Bước cookie có điều kiện kể cả khi Learn không gặp banner. Không lưu ngày, khách sạn, giá cố định, ID snapshot, selector tùy ý, URL, cookie, token, mã thực thi hoặc dữ liệu cá nhân.
- `learn` tối đa 9 lần gọi Groq thực tế, 0 Tavily trong Browser Agent. `replay` chỉ chạy Python, không khởi tạo Groq, chạy được khi thiếu key. `auto` dùng Guide hợp lệ nếu có, chỉ học khi chưa có Guide. Guide hỏng hoặc không tương thích phải trả lỗi cụ thể. Không tự chuyển Replay thành Learn.
- Chỉ xuất Guide chính thức sau khi C3–C5 xác minh thành công phần tra và báo giá, đã phân loại mở lại và bàn giao an toàn. Thiếu bằng chứng phiên sạch thì ghi riêng, không suy ra link đặt được. Không lưu từ lượt bị chặn giữa quy trình, thiếu tổng, sai dữ liệu hoặc hết phòng. Khi trùng phiên bản, tránh ghi đè, kiểm tra lại trước khi cấp phiên bản mới. Test ghi lỗi giữa chừng, hai writer, file hỏng và rollback bằng chọn bản hợp lệ trước đó. Đảm bảo reader không nhận bản dở dang.

### C3. Đọc phòng và chọn giá bằng Python

- Đề xuất `accor_results.py` với bộ đọc DOM và parser thuần tách biệt. Khảo sát DOM thật bằng Controller đã được cấp quyền. Lưu fixture tối giản đã loại dữ liệu phiên. Đọc ID, tên, địa chỉ, kỳ ở, số đêm, phòng, khách từ phần tóm tắt. Giữ bằng chứng độc lập với request. Chỉ mở chi tiết có thể xem công khai, dừng nếu bước kế tiếp tạo giao dịch.
- Ghép theo cây DOM khách sạn → thẻ phòng → mức giá → chi tiết. Mỗi phương án giữ mã hoặc tên phòng, sức chứa, mã hoặc tên mức giá, công khai/thành viên, bữa sáng, hoàn hủy, thời điểm trả tiền, đơn vị, tiền tệ, tổng, thuế/phí, tình trạng, URL sạch và giờ UTC. Không ghép theo vị trí hai danh sách rời. Đọc lại đúng phòng sau khi mở chi tiết.
- Ưu tiên Standard một giường đôi cho ca chuẩn. Chọn mức công khai thấp nhất đủ điều kiện trong chính loại phòng đó, ghi lý do và quy tắc phá hòa ổn định. Loại giá thành viên, thiếu sức chứa hoặc thiếu căn cứ so sánh. Nếu hết loại phòng mục tiêu ghi rõ, không âm thầm đổi sang hạng khác.
- Phân biệt đang tải, còn phòng phù hợp, hết phòng được website xác nhận, không khớp nhóm khách, chỉ có giá thành viên, timeout và lỗi đọc. Trang trống hoặc giá chưa tải không chứng minh hết phòng. Ánh xạ vào ba giá trị availability của B12, lưu lý do chi tiết riêng.

### C4. B12 kiểm chứng báo giá

- Dùng `StayDetails`, `OfferQuote`, `OfferFee`, `validate_stay()`. Kiểm riêng hotel_id, loại phòng, mức giá, số đêm và tổng kỳ ở. `StayCandidate` có area, thiếu trường địa chỉ đầy đủ. Nếu thiếu địa chỉ đối chiếu, giữ check tương ứng unverified. Không sao chép giá trị quan sát sang yêu cầu để tự xác nhận.
- B12 kiểm tra đủ amount/currency/unit, chưa chứng minh tổng đúng. Dùng Decimal đọc cả dấu phẩy, dấu chấm và khoảng trắng. Đối chiếu tổng cho 1 phòng, 2 khách, 2 đêm ở thẻ và chi tiết cùng mức giá, hoặc cộng từng đêm và phí bắt buộc chưa gồm nếu có đủ căn cứ. Không nhân lại tổng kỳ ở, không dùng giá trung bình làm tổng chính xác. Chỉ có một tổng hiển thị thì ghi nhận là báo giá quan sát, để phép đối chiếu độc lập unverified.
- Tách thuế đã gồm, phí phải trả thêm, khoản trả tại khách sạn, tùy chọn và phí hủy có điều kiện. Tránh tính hai lần khoản đã nằm trong tổng. `fees=None` khi thiếu căn cứ, tuple rỗng chỉ khi nguồn xác nhận không phát sinh. Nếu chỉ có dòng đã gồm thuế/phí, ghi bằng chứng và để số từng khoản chưa xác minh. Thiếu phí bắt buộc chưa gồm thì chưa kết luận tổng cuối cùng.
- Báo từng check cùng trạng thái tổng hợp B12 nguyên gốc. Đạt phần giá khi đúng khách sạn, ngày, nhóm, phòng, mức giá công khai, còn phòng và tổng đối chiếu khớp. Sai dù chỉ một cent hoặc lệch phương án thì mismatch, không lưu Guide. Thiếu bằng chứng thì báo phần còn mở.

### C5. B13 mở lại và B07 bàn giao

Mở URL tìm kiếm đã loại token trong BrowserContext mới, chặn service worker và download, áp dụng Policy trước điều hướng, đóng riêng context thử trong finally. Kiểm lại tab gốc sau probe. Dùng logic `link_verification.py` và `classify_reopen(target="room", ...)`. Kiểm thử nhánh identity có reselection vì hiện có thể trả nhãn đặt phòng. Áp dụng quy tắc Accor chặt hơn tại adapter, giữ hành vi caller khác.

| Bằng chứng quan sát | Kết quả |
|---|---|
| Phiên sạch khôi phục đúng khách sạn, ngày, phòng, khách và lựa chọn thực sự của đúng loại phòng, mức giá, điều kiện, tổng hiện hành | Đặt phòng. Chỉ là nhãn link |
| Phiên sạch thiếu lựa chọn, tab cũ còn mở và đọc lại đúng chi tiết | Tiếp tục trong tab đang mở |
| Chỉ khôi phục bộ lọc, cần chọn lại và tab cũ không giữ lựa chọn | Tra cứu, liệt kê phần cần chọn lại |
| 403, CAPTCHA, timeout hoặc chưa xác minh được đích | reopen unverified, ghi riêng khả năng tiếp tục tab gốc nếu đã xác nhận |
| Sai cơ sở, sai ngày, đổi giá hoặc điều kiện | Báo sai khác, không gắn nhãn Đặt phòng |

Một thẻ cùng tên hoặc tổng tiền trùng không chứng minh lựa chọn được khôi phục. Khi không có bước chọn an toàn, bàn giao ở chi tiết đang xem.

### C6. Replay, Repair và độc lập

- Replay kỳ B từ form mới bằng đúng Guide vừa lưu. Kiểm hash trước và sau, đối chiếu ngày mới trên DOM. Test cả trường hợp giá bằng kỳ A. Cấm lấy giá cũ từ cache. Đổi khách sạn cùng giao diện bằng fixture để kiểm tra tham số hóa, chỉ kết luận độ phủ live cho cơ sở đã chạy.
- Thiếu điều khiển sau chờ hoặc sai hậu điều kiện do giao diện đổi thì `repair_needed`, giữ tab, giữ Guide, 0 Groq trong Replay. Không gán drift cho CAPTCHA, 403, hết phòng hay mạng lỗi. Dùng B11 cho lượt Repair riêng có giới hạn, chỉ chấp nhận đề xuất qua Policy và hồi quy giao diện cũ/mới trước lưu vN+1. Ghi rõ nếu chỉ thử được trên fixture.
- Chạy xen kẽ Eurostar → Accor → Eurostar → Accor với Guide riêng, trước hết offline rồi live Replay trên Edge khi khả dụng. Kiểm tra tab, provider, tham số, kết quả, hash Guide và số lượt API từng lần. Kết quả độc lập ba website thuộc B20.

## 5. Lệnh chạy và ma trận nghiệm thu

### Lệnh hiện có

Tại gốc WSL, dùng cache thư viện bên dưới khi Chromium thiếu libnspr4.so. Chỉ đặt cho terminal kiểm thử. Loại script API thủ công khỏi hồi quy offline.

```bash
export LD_LIBRARY_PATH="$HOME/.cache/travel-planner-chromium-libs/root/usr/lib/x86_64-linux-gnu:$HOME/.cache/travel-planner-chromium-libs/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PYTHONPATH=src:.:tests
.venv/bin/python -B -m unittest test_accor_browser test_browser_controller test_browser_eurostar_loop test_browser_eurostar_b19 test_browser_validation test_browser_reopen test_browser_link_verification test_browser_handoff
.venv/bin/python -B -m unittest discover -s tests -p 'test_browser*.py'
.venv/bin/python -B -m unittest discover -s tests -p 'test_accor*.py'
git diff --check
```

Windows PowerShell tại gốc checkout WSL, kích hoạt venv Windows trước. Nhập cổng Edge thử nghiệm hiện hành. Lệnh cuối chỉ dành cho kiểm tra đọc khi đã có đúng một tab khách sạn mở sẵn.

```powershell
$env:PYTHONPATH = 'src'
$env:PYTHONUTF8 = '1'
$endpoint = 'http://127.0.0.1:' + (Read-Host 'Edge CDP port')
$hotel = 'https://all.accor.com/hotel/1937/index.en.shtml'
python -B scripts/check_edge_cdp.py $endpoint accor --hotel-url $hotel
```

### Hợp đồng CLI cần triển khai trong A, B và C

Các lệnh sau là mục tiêu bàn giao. Dùng biến PowerShell ở trên. Nạp key qua cấu hình bảo mật cho B18 và Learn. Chạy Replay trong tiến trình không có key. Nếu thay ngày thì đổi cả ngày đến và ngày đi. CLI B19 cần hỗ trợ thêm `--stay-json` thay cho `--hotel-url`, nhận JSON của một StayCandidate đã kiểm tra, hai cờ loại trừ nhau.

```powershell
$party = @('--tab', 'new', '--adults', '2', '--rooms', '1')
$first = @('--check-in', '2027-01-07', '--check-out', '2027-01-09')
$second = @('--check-in', '2027-01-14', '--check-out', '2027-01-16')
python -B scripts/check_edge_cdp.py $endpoint accor --hotel-url $hotel --check-form @party @first
python -B scripts/run_accor_b18.py $endpoint --hotel-url $hotel @party @first
python -B scripts/run_accor_b19.py $endpoint --hotel-url $hotel --mode learn @party @first
python -B scripts/run_accor_b19.py $endpoint --hotel-url $hotel --mode replay @party @second
```

| Ca | Bằng chứng cần thu | Tiêu chí đạt |
|---|---|---|
| A · CDP | Mở từ 0 tab Accor, trạng thái form và kết quả | Đúng yêu cầu, 1 submit, 0 API AI, giữ tab |
| B · B18 | Trace Groq thật, thời gian, bước, kết quả DOM | Chạy liền mạch trong giới hạn, không cần resume |
| C · Learn A | Trình tự thật, báo giá và chi tiết, B12, B13, Guide | 1–9 Groq, 0 Tavily, đúng tổng, Guide đọc lại được |
| C · Replay B | Cùng Guide, ngày mới, báo giá mới, B12, B13 | 0 Groq, 0 Tavily, 0 token, tab mở |
| C · Research | Nguồn StayCandidate, ID, đầu vào và đầu ra live | Chứng minh đi từ ứng viên đến báo giá. Ghi riêng live Research hoặc phát lại dữ liệu đã lưu |
| Hồi quy | Test lỗi, Guide hỏng, drift, bàn giao, xen kẽ hai hãng | Không thao tác nhầm tab, không đổi Guide của hãng kia, không tăng quyền |

**Biên bản cho agent tiếp theo.** Cập nhật `PLAN.md` và `SPEC.md` sau khi thực hiện từng mốc. Ghi thời điểm và múi giờ, môi trường, lệnh đã lọc, input, mode, provider, phiên bản Guide, số bước, thời lượng, số request/token thực, trạng thái và lý do dừng. Ghi giá trang so với Python, cơ sở, phòng, mức giá, điều kiện, khoản chưa rõ, kết quả phiên sạch, nhãn, tab còn mở và can thiệp thủ công. Bằng chứng chỉ gồm trường cần đối chiếu, không lưu DOM thô, khóa, cookie hay token. Ghi số test đã chạy và lỗi còn mở. Chỉ chốt B19 Accor khi các ca bắt buộc có bằng chứng. Ghi riêng giới hạn của Repair live và B20.


## Kiểm tra bổ sung qua Edge CDP ngày 24/12/2026

- **Hết phòng.** Đã chạy bộ đọc trên tab kết quả thật với thông báo hết phòng được mô phỏng trong DOM cục bộ. Kết quả là `sold_out`. Chưa bắt gặp Accor tự trả trạng thái này.
- **Chỉ có giá thành viên.** Đã bỏ phần giá công khai trong DOM cục bộ của tab kết quả thật và xác nhận bộ đọc trả `member_rate_only`. Ba lượt tra tự nhiên đọc được cả giá công khai và giá thành viên.
- **Repair.** Khi harness đổi thứ tự thao tác có thể chọn, Guide v1 trả `repair_needed` với 0 Groq. Đây là mô phỏng thay đổi giao diện trên Edge CDP. Xem [biên bản](SPEC.md#kiểm-tra-bổ-sung-các-ca-accor-qua-edge-cdp-ngày-24122026) để đối chiếu kết quả Repair và phạm vi kiểm tra.
