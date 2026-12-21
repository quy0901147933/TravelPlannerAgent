# PLAN.md — Travel Planner Agent

## Mở lại dự án

- Repository chính trong Ubuntu WSL 2 là `/home/quy/projects/travel-planner`. Mở thư mục này trong VS Code và dùng Python từ `.venv`.
- **Bắt đầu B01.** Task 15 đã có TripState và test ở commit `d1b9b09`. Luồng Browser Agent bên dưới là kế hoạch mới, chưa nghiệm thu. Giữ số task cũ để đối chiếu SPEC.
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

### Chặng 1 — Trình duyệt và giới hạn quyền

- [ ] **B01 — Kiểm tra link thủ công.** Chọn một ngày tương lai, Bruxelles → Paris, 2 người lớn trên BlaBlaCar Bus và một khách sạn tại Paris. Mở lại từng URL trong cửa sổ riêng tư. Ghi rõ trang giữ được chuyến/cơ sở, ngày, số khách hay chỉ giữ trong tab cũ.
- [x] **B02 — Browser Controller.** Cài và khóa phiên bản Playwright trong môi trường dự án. Mở trang mẫu ở cửa sổ riêng, thử dừng, chuyển quyền và đóng phiên. Khi bàn giao, tab vẫn mở và agent ngừng thao tác.
- [x] **B03 — Observe.** Đọc vai trò, nhãn, giá trị và trạng thái các ô, nút, thẻ kết quả. Trên trang mẫu, phân biệt được ô đi/về và hai chuyến có giá khác nhau. Loại dữ liệu nhạy cảm trước khi gửi model hoặc ghi log.
- [x] **B04 — Kiểm soát quyền.** Python chỉ cho phép tab, tên miền, trường và thao tác tra cứu đã định. Kiểm tra cả chuyển hướng. Thử trang chứa chỉ dẫn giả, nút thanh toán và URL ngoài phạm vi. Mọi hành động vượt quyền phải bị chặn.

Kết quả B01–B04 và kiểm thử tích hợp được ghi trong [SPEC.md](SPEC.md#browser-agent--kiểm-tra-b01b02).

### Chặng 2 — Vòng lặp và ca BlaBlaCar đầu tiên

- [ ] **B05 — Reason và Decide.** Cho Groq nhận yêu cầu, trạng thái đã lọc và danh sách thao tác hợp lệ. Pydantic kiểm tra đề xuất từng bước. Thử model trả sai phần tử, sai kiểu và hành động ngoài danh sách.
- [ ] **B06 — Act và Verify.** Playwright thực hiện một bước, đọc lại rồi Python so với mục tiêu. Thử đổi 1 thành 2 khách. Nếu trang vẫn hiện 1, chưa được bấm tìm. Dừng khi lặp trạng thái, hết bước hoặc timeout.
- [ ] **B07 — Bàn giao an toàn.** Gặp CAPTCHA, đăng nhập, 2FA hay trường nhạy cảm thì dừng thao tác, chụp và gửi dữ liệu. Chỉ tiếp tục khi người dùng trả quyền. Đến thanh toán thì kết thúc. Kiểm tra bằng trang mẫu.
- [ ] **B08 — Tra vé thật.** Tra một lần cho mỗi hãng, chiều, ngày và nhóm khách. Đọc các chuyến hiển thị, giữ giá cùng thẻ chuyến, chỉ mở chi tiết vài lựa chọn phù hợp. Phân biệt hết chuyến, hết chỗ và lỗi đọc trang. Đối chiếu bằng mắt rồi bàn giao đúng tab.

### Chặng 3 — Learn → Replay → Repair

- [ ] **B09 — Learn.** Lưu quy trình BlaBlaCar đã kiểm chứng vào JSON có phiên bản. Gồm cách tìm phần tử, thứ tự thao tác, biến đầu vào, quy tắc đọc giá và điều kiện kiểm tra. Loại cookie, token và thông tin hành khách.
- [ ] **B10 — Replay.** Đổi ngày và tuyến, chạy lại bằng Python + Playwright. Đối chiếu yêu cầu và kết quả mới. Đạt khi luồng quen thuộc chạy với 0 lượt Groq cho trình duyệt và 0 Tavily tìm vé.
- [ ] **B11 — Repair.** Đổi nhãn trên trang mẫu để gây lỗi. Groq đề xuất sửa bước hỏng trong giới hạn quyền. Chỉ lưu phiên bản mới sau khi chạy lại thành công và qua test cũ. Nếu thất bại, giữ bản cũ và bàn giao. Không sửa workflow khi chỉ hết vé.

### Chặng 4 — Kiểm chứng và mở rộng

- [ ] **B12 — Validation Engine.** Với vé, khớp hãng, chiều, ngày, bến, giờ hoặc mã chuyến và số khách. Với phòng, khớp tên, địa chỉ, kỳ ở, khách và phòng. Lưu giá, đơn vị, phí, tình trạng chỗ, nguồn và giờ kiểm tra. Thử sai ngày, sai khách và thiếu phí. Giữ trạng thái chưa xác minh cho phần thiếu.
- [ ] **B13 — Kiểm tra mở lại.** Mở link trong phiên sạch. Chỉ dùng “Đặt vé/Đặt phòng” khi đúng chuyến hoặc cơ sở, nêu điều kiện phải chọn lại. Nếu chỉ tab cũ giữ lựa chọn, dùng “Tiếp tục trong tab đang mở”. Trang chung dùng “Tra cứu”. Thử cả ba trường hợp và tab đã đóng.
- [ ] **B14 — Eurostar.** Áp dụng B08–B13 cho một tuyến hãng phục vụ. Kiểm tra cả hai chiều trên dữ liệu thật và chạy lại ca BlaBlaCar để chắc rằng hai quy trình độc lập.
- [ ] **B15 — Một website lưu trú.** Từ URL do Research tìm được, kiểm tra tên miền được phép rồi tra 1 phòng, 2 người, 2 đêm. Đối chiếu tổng kỳ ở, phí, tình trạng phòng và cách mở lại. Đổi ngày để thử Replay.

**Mốc demo trước tích hợp.** Bắt đầu với BlaBlaCar sau B13. Người dùng xem agent tra vé, kiểm tra giá, chọn chuyến và tiếp quản. Lần chạy thứ hai đổi đầu vào và đo số lượt Groq. Ghi riêng link mở lại thành công và trường hợp chỉ bàn giao được tab.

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
| 13 | Đã có Research và kiểm tra nguồn. Còn nối tra phòng qua trình duyệt ở B15 và 16b. |
| 14 | Đã có GTFS, giá tuyến tham khảo và vé nội thành. Còn đổi luồng mặc định ở 16c. |
| 15 ✅ | TripState và test offline đã có. Mở rộng tương thích ở 16a. |

## Sau B15 — tích hợp và nghiệm thu

### Task 16 — Supervisor

- [ ] **16a.** Bổ sung báo giá, mức xác minh và cách mở lại vào TripState. Đọc được JSON cũ, giữ khác biệt giữa chưa chạy, thiếu giá và giá 0. Giữ phiên trình duyệt riêng ngoài JSON.
- [ ] **16b.** Nối Research với tra phòng. Khi trình duyệt lỗi, vẫn trả chỗ ăn, chỗ chơi và nguồn hợp lệ.
- [ ] **16c.** Nối Transport với hai hãng và vé nội thành. Kiểm tra luồng mặc định gọi 0 Tavily tìm vé và 0 GTFS. Giữ đường chạy cũ để kiểm thử. Một hãng lỗi vẫn trả kết quả hãng kia.
- [ ] **16d.** Supervisor chạy tuần tự, giới hạn chung 6 lượt Tavily mỗi kế hoạch. Theo dõi riêng lượt Groq, bước trình duyệt và thời gian. Thử hết quota và hủy giữa chừng.

### Task 17–21 — Tính tiền trước khi lập lịch

Thứ tự thực hiện 18 → 21a → 17 → 19 → 20 → 21b. Giữ số task theo tài liệu cũ.

- [ ] **18a.** Chuẩn hóa giá vé và phòng cho cả nhóm. Thử giá theo người, theo nhóm, khứ hồi và hai đêm khác giá.
- [ ] **18b.** Cộng nội thành, ăn uống, hoạt động và dự phòng 10% trong ngân sách. Phí thẻ đã nằm trong `local_fare.total_cents`. Thử thiếu giá chiều về và giá bằng 0.
- [ ] **21a.** Ghép vé đi, về và phòng. Loại tổ hợp sai ràng buộc, xếp theo chi phí có thể so sánh. Chỉ tuyên bố rẻ nhất trong tập đã kiểm tra đủ dữ liệu.
- [ ] **17.** Planner dùng `PLANNER_MODEL` xếp lịch theo giờ đến/về, khu vực và sở thích. Giữ mã ứng viên, nguồn và giá đã chọn.
- [ ] **19.** Evaluator tính lại tổng theo lịch thật, kiểm tra ngày, trùng giờ, di chuyển và ngân sách. Phân biệt vi phạm với thiếu bằng chứng.
- [ ] **20.** Cho Planner sửa tối đa một lần, kiểm tra lại rồi báo ràng buộc còn vi phạm.
- [ ] **21b.** Trả tối đa ba phương án khác biệt. Thử trường hợp chỉ có hai phương án khả thi.

### Task 22–24 — Streamlit và nghiệm thu MVP

- [ ] **22.** Form tạo TravelPreferences. Xác nhận cấu hình phòng khi cần. Dữ liệu sai phải dừng trước khi gọi dịch vụ.
- [ ] **23a.** Hiển thị các sự kiện thật, nút Dừng và Tôi tiếp quản. Thử chuyển quyền giữa lúc tìm, tránh chạy lặp khi giao diện cập nhật.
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
