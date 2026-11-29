# SPEC — Chặng 1: đầu vào và nền tảng Python

Ngày đối chiếu code và kiểm thử: **13/11/2026**. Phạm vi: **Task 01–04**, trọng tâm `TravelPreferences` (Task 03) và kiểm thử đầu vào (Task 04).

Đây là đặc tả hành vi đã triển khai, kèm giới hạn chưa triển khai; không phải cam kết toàn bộ MVP đã hoạt động. Code hiện có thêm Chặng 2 (Task 05–08), nhưng các model lịch trình, Groq và CLI của Chặng 2 không thuộc tiêu chí nghiệm thu tài liệu này.

**Tra cứu Task 01–02:** quy ước đầu vào ở tài liệu này; thông số WSL/Python/Git, cách mở lại dự án và khôi phục môi trường ở mục 2–3 của [bản tổng hợp hai chặng](SPEC_STAGE_2.md). Bản tổng hợp cũng giữ nguyên đặc tả chi tiết Task 05–08 và kết quả 64 test offline ngày 13/11/2026.

## 1. Bảng đặc tả tổng quan

| Thành phần | Đặc tả Chặng 1 | Bằng chứng / giới hạn |
| --- | --- | --- |
| **Goal — mục tiêu cấp cao** | Biến yêu cầu chuyến đi thành dữ liệu có cấu trúc, chuẩn hóa và kiểm tra được bằng Python trước khi chuyển cho LLM hoặc agent. Người học hiểu đầu vào, validation và kiểm thử tự động. | Task 01 xác định yêu cầu; Task 02 chuẩn bị môi trường; Task 03 xây model; Task 04 kiểm chứng hành vi. |
| **Inputs — định dạng đầu vào** | Dictionary Python truyền bằng `TravelPreferences(**data)`; sáu trường bắt buộc và một trường tùy chọn. Ngày nhận `date` hoặc chuỗi ISO hợp lệ `YYYY-MM-DD`. | Bảng trường chi tiết ở mục 3. Tên thực tế là `departure_day`, không phải `departure_date`. |
| **Outputs — định dạng đầu ra** | Thành công: đối tượng `TravelPreferences` đã chuẩn hóa, có `return_date` được tính khi truy cập. Thất bại: `pydantic.ValidationError` có vị trí và loại lỗi. | Không trả lịch trình, giá vé, phòng hay ba phương án du lịch trong Chặng 1. |
| **Edge cases — trường hợp biên** | Ngày hôm nay/quá khứ, 1–2–7–8 ngày, số người và ngân sách bằng 0/âm/tối thiểu 1, chuỗi rỗng/khoảng trắng, sở thích 1.000/1.001 ký tự, cùng thành phố khác hoa–thường, ngày về qua tháng/năm. | 20 phương thức kiểm thử của `TestTravelPreferences`; một phương thức có thể chứa nhiều `subTest`. |
| **Performance constraints — ràng buộc hiệu năng** | Validation và tính ngày về chạy cục bộ; không cần key, mạng, LLM hoặc dịch vụ ngoài. Không retry, tìm kiếm hay vòng lặp agent trong Chặng 1. Sở thích sau chuẩn hóa tối đa 1.000 ký tự. | Chưa đặt hoặc đo SLA latency, throughput, RAM hay tải đồng thời; không coi thời gian chạy test là benchmark. Chưa có giới hạn độ dài tên thành phố, số người hoặc ngân sách tối đa. |
| **Acceptance criteria — tiêu chí nghiệm thu** | Toàn bộ AC01–AC20 ở mục 6 phải đạt bằng test offline. Môi trường và lệnh chạy được ghi để có thể kiểm tra lại. | Ngày 13/11/2026: 20/20 test đầu vào đạt; 46 test model và 18 test CLI/tạo lịch trình cũng đạt, nhưng 44 test còn lại thuộc Chặng 2. |

## 2. Kết quả từng task

| Task | Mục tiêu | Sản phẩm đã có | Trạng thái |
| --- | --- | --- | --- |
| 01 — Thiết kế đầu vào | Xác định dữ liệu cần hỏi, quy tắc hợp lệ và phạm vi chuyến đi. | Bảy trường đầu vào, ngân sách EUR cho cả nhóm, thời lượng gồm ngày đi và ngày về; ngày về không nhập riêng. | Hoàn thành thiết kế; quy tắc xuất phát trong châu Âu chưa được xác minh bằng code. |
| 02 — Chuẩn bị dự án | Có môi trường Python và quản lý phiên bản để học và phát triển. | Dự án `/home/quy/projects/travel-planner`, Ubuntu WSL 2, `.venv`, Git, `.gitignore`, README, rule và dependency đã ghi trong `requirements.txt`. | Đã thiết lập; trạng thái push cần kiểm tra qua Git, không suy ra từ việc có commit cục bộ. |
| 03 — Xây TravelPreferences | Mô hình hóa, chuẩn hóa và từ chối dữ liệu vi phạm quy tắc. | `src/travel_planner/models.py`: fields, field validators, model validator và property `return_date`. | Hoàn thành trong giới hạn mục 8. |
| 04 — Kiểm thử đầu vào | Chứng minh dữ liệu đúng/sai và các giá trị biên được xử lý như mong muốn. | `tests/test_models.py`, class `TestTravelPreferences`: 20 test offline bằng `unittest`. | 20/20 đạt khi đối chiếu 13/11/2026. |

Phạm vi MVP làm bối cảnh: Paris/Lyon/Strasbourg, một điểm đến mỗi chuyến, 2–7 ngày, người lớn, ngân sách EUR cho cả nhóm gồm đi/về và chi phí trong chuyến. Ba phương án Tiết kiệm/Cân bằng/Trải nghiệm, giá có nguồn, không đặt vé/phòng/thanh toán là mục tiêu sản phẩm về sau, chưa phải đầu ra Chặng 1.

## 3. Inputs — hợp đồng dữ liệu

| Trường | Kiểu sau validation | Bắt buộc / mặc định | Quy tắc đã thực thi |
| --- | --- | --- | --- |
| `origin_city` | `str` | Bắt buộc | Bỏ khoảng trắng hai đầu bằng `strip()`; độ dài ít nhất 1; không trùng điểm đến khi so sánh bằng `casefold()`. Chưa xác minh thành phố có thật hoặc thuộc châu Âu. |
| `destination_city` | `Literal["Paris", "Strasbourg", "Lyon"]` | Bắt buộc | Bỏ khoảng trắng hai đầu, sau đó phải đúng một trong ba tên và đúng chữ hoa–thường. |
| `departure_day` | `datetime.date` | Bắt buộc | Pydantic kiểm tra/chuyển kiểu trước; validator từ chối ngày nhỏ hơn `date.today()`. Ngày hôm nay hợp lệ. |
| `duration_days` | `int` | Bắt buộc | Từ 2 đến 7, gồm cả hai biên. Đếm ngày đi là ngày đầu. |
| `num_adults` | `int` | Bắt buộc | Lớn hơn 0, tức ít nhất 1 người lớn. |
| `total_budget_eur` | `int` | Bắt buộc | Lớn hơn 0; EUR nguyên cho cả nhóm. 1 EUR hợp lệ về cấu trúc, chưa chứng minh đủ chi phí chuyến đi. |
| `additional_preferences` | `str` hoặc `None` | Tùy chọn, mặc định `None` | Bỏ khoảng trắng hai đầu; chuỗi rỗng sau chuẩn hóa trở thành `None`; chuỗi còn nội dung dài tối đa 1.000 ký tự sau chuẩn hóa. |

**Ví dụ đầu vào** (ngày tạo tương đối để không hết hạn):

```python
from datetime import date, timedelta
from travel_planner.models import TravelPreferences

data = {
    "origin_city": "  Bourges  ",
    "destination_city": "  Paris  ",
    "departure_day": (date.today() + timedelta(days=10)).isoformat(),
    "duration_days": 3,
    "num_adults": 2,
    "total_budget_eur": 300,
    "additional_preferences": "  Thích bảo tàng và đi bộ  ",
}
trip = TravelPreferences(**data)
```

Đầu vào là dictionary Python; ngày dạng chuỗi ISO ở ví dụ mô phỏng dữ liệu văn bản. Chặng 1 chưa cung cấp HTTP endpoint hoặc form UI. Không bật strict mode: không được suy diễn rằng mọi giá trị sai kiểu ban đầu đều bị từ chối; Pydantic có thể ép một số kiểu sang kiểu đầu ra.

## 4. Outputs — kết quả và lỗi

| Tình huống | Định dạng / cách đọc | Ý nghĩa |
| --- | --- | --- |
| Hợp lệ | Đối tượng `TravelPreferences`; đọc `trip.origin_city`, `trip.departure_day`, v.v. | Bảy trường đã chuẩn hóa và kiểm tra. Với ví dụ trên, tên thành phố là `Bourges`/`Paris`, sở thích bỏ khoảng trắng và ngày có kiểu `date`. |
| Ngày về | `trip.return_date` có kiểu `date` | `departure_day + timedelta(days=duration_days - 1)`. Đi 3 ngày thì ngày về cách ngày đi 2 ngày. Không cần gọi `()` hoặc nhập ngày về. |
| Dictionary đầu ra | `trip.model_dump()` | Bảy trường của model; ngày vẫn là đối tượng Python `date`. Property `return_date` không tự được đưa vào dictionary. |
| JSON đầu ra nếu cần | `trip.model_dump_json()` | Pydantic có thể serialize các trường sang chuỗi JSON; ngày thành chuỗi. Đây không phải API riêng của ứng dụng và chưa có test serialize riêng cho TravelPreferences trong 20 test Chặng 1. |
| Không hợp lệ | `ValidationError`; đọc `.errors()` | Danh sách thông tin lỗi. Kiểm thử tập trung vào `loc` và một số `type`, không cố định toàn bộ thông báo tiếng Anh của thư viện. |

| Ví dụ lỗi | `loc` mong đợi | Loại lỗi / giải thích |
| --- | --- | --- |
| 9 ngày | `("duration_days",)` | Vi phạm giới hạn lớn nhất 7. |
| Ngày đã qua, kể cả chuỗi ISO | `("departure_day",)` | `type="value_error"` khi validator chủ động `raise ValueError(...)`. |
| Chuỗi không phải ngày, ngày không tồn tại hoặc `None` | `("departure_day",)` | Pydantic phải trả ValidationError về ngày; không để TypeError do so sánh chuỗi/None với date thoát ra. |
| Điểm đến Berlin | `("destination_city",)` | Không thuộc Literal ba điểm đến. |
| Xuất phát PARIS, đến Paris | `()` | Lỗi toàn model do quan hệ giữa hai trường, không gán cho riêng một trường. |

Luồng ngày: đầu vào → Pydantic chuyển thành `date` → field validator kiểm tra không trong quá khứ → model validator kiểm tra hai thành phố. Model validator `mode="after"` chỉ chạy khi các trường đã hợp lệ.

## 5. Edge cases — bảng trường hợp biên

| Nhóm | Đầu vào / trường hợp | Kết quả mong đợi | Đã kiểm thử |
| --- | --- | --- | --- |
| Thời lượng | 1 và 8 | Từ chối tại duration_days | Có |
| Thời lượng | Mọi giá trị nguyên 2–7 | Chấp nhận; ngày về đúng | Có |
| Số người | 0, -1 / 1 | Từ chối / chấp nhận | Có |
| Ngân sách | 0, -100 / 1 | Từ chối / chấp nhận | Có |
| Ngày | Hôm nay | Chấp nhận | Có |
| Ngày | Ngày quá khứ dạng date và ISO | Từ chối tại departure_day | Có |
| Ngày | ISO hợp lệ trong tương lai | Chuyển sang date và chấp nhận | Có |
| Ngày | `not-a-date`, `2030-02-30`, chuỗi rỗng, None | ValidationError tại departure_day | Có |
| Điểm xuất phát | Chuỗi rỗng hoặc chỉ dấu cách | Từ chối sau strip | Có |
| Điểm đến | Paris, Lyon, Strasbourg | Chấp nhận | Có |
| Điểm đến | Berlin, Moscow, London, chuỗi rỗng, dấu cách | Từ chối | Có |
| Trùng thành phố | Paris / PARIS / Paris có khoảng trắng so với Paris | Từ chối toàn model | Có |
| Chuẩn hóa thành phố | Bourges/Paris có khoảng trắng hai đầu | Giữ tên sau strip | Có |
| Sở thích | Bỏ trường / None / rỗng / dấu cách / tab, xuống dòng | None | Có |
| Sở thích | Văn bản có khoảng trắng hai đầu | Bỏ khoảng trắng, giữ nội dung | Có |
| Sở thích | 1.000 / 1.001 chữ a | Chấp nhận / từ chối | Có |
| Ngày về | 31/01, chuyến 3 ngày | 02/02 cùng năm | Có, năm tương lai |
| Ngày về | 31/12, chuyến 3 ngày | 02/01 năm sau | Có, năm tương lai |

## 6. Acceptance criteria — tiêu chí nghiệm thu và test tương ứng

Mỗi hàng dưới đây tương ứng một phương thức thuộc `TestTravelPreferences` trong `tests/test_models.py`. Trạng thái khi đối chiếu: **tất cả đạt**.

| ID | Tiêu chí nghiệm thu | Test bằng chứng |
| --- | --- | --- |
| AC01 | Tạo được chuyến hợp lệ, giữ đúng dữ liệu, sở thích mặc định None, ngày về đúng. | `test_valid_input` |
| AC02 | Từ chối 1 và 8 ngày; lỗi chỉ tại duration_days. | `test_rejection_invalid_duration` |
| AC03 | Chấp nhận từng số ngày 2–7, tính đúng ngày về từng lượt subTest. | `test_accept_valid_duration` |
| AC04 | Từ chối 0 và -1 người; lỗi chỉ tại num_adults. | `test_reject_invalid_num_adults` |
| AC05 | Từ chối ngân sách 0 và -100; lỗi chỉ tại total_budget_eur. | `test_reject_invalid_budget` |
| AC06 | Từ chối ngày quá khứ dạng date. | `test_reject_past_departure` |
| AC07 | Từ chối cùng thành phố, không phân biệt hoa–thường và khoảng trắng hai đầu; lỗi toàn model. | `test_reject_same_cities` |
| AC08 | Từ chối điểm xuất phát rỗng hoặc chỉ dấu cách. | `test_empty_origin_city` |
| AC09 | Từ chối điểm đến ngoài phạm vi và điểm đến rỗng. | `test_reject_invalid_destination` |
| AC10 | Sở thích rỗng, dấu cách, tab/xuống dòng hoặc None thành None. | `test_normalize_empty_additional_preferences` |
| AC11 | Sở thích 1.000 ký tự được giữ, 1.001 ký tự bị từ chối đúng trường. | `test_preferences_limit_length` |
| AC12 | Ngày đi hôm nay hợp lệ và ngày về đúng. | `test_accept_departure_today` |
| AC13 | Cả Paris, Lyon và Strasbourg đều được chấp nhận. | `test_accept_supported_destinations` |
| AC14 | Bỏ khoảng trắng hai đầu tên xuất phát và điểm đến. | `test_strip_city_names` |
| AC15 | Bỏ khoảng trắng hai đầu sở thích và giữ nội dung. | `test_strip_preferences` |
| AC16 | Chấp nhận 1 người và tổng ngân sách 1 EUR. | `test_accept_minimum_adults_and_budget` |
| AC17 | Ngày về đúng khi đi qua cuối tháng và cuối năm. | `test_return_date_across_boundaries` |
| AC18 | Chuyển ngày tương lai dạng ISO sang date, giữ đúng ngày và ngày về. | `test_accept_departure_iso_string` |
| AC19 | Ngày sai/rỗng/None tạo ValidationError đúng trường. | `test_reject_invalid_departure_values` |
| AC20 | Chuỗi ISO ngày quá khứ tạo lỗi tại departure_day với type value_error. | `test_reject_past_departure_iso_string` |

## 7. Cách xác minh và ràng buộc hiệu năng

Chạy trong Ubuntu WSL tại dự án chính, không cần API key:

```bash
cd /home/quy/projects/travel-planner
source .venv/bin/activate
PYTHONPATH=src:.:tests python -m unittest test_models.TestTravelPreferences -v
```

Lệnh này chọn đúng **20 test Chặng 1**, kể cả khi file test_models.py có thêm test Chặng 2. Kết quả nghiệm thu mong đợi: `Ran 20 tests` và `OK`.

Kiểm tra hồi quy offline hiện có của cả dự án:

```bash
PYTHONPATH=src:. python -m unittest discover -s tests -p test_models.py -v
PYTHONPATH=src:. python -m unittest discover -s tests -p test_generate_itinerary.py -v
python -m pip check
```

Kết quả đối chiếu 13/11/2026: 46 test model + 18 test tạo lịch trình/CLI = **64 test offline đạt**. Không chạy discovery không lọc: `tests/test_api.py` là script mạng thủ công và chạy khi import; không thuộc test offline Chặng 1. Không gọi Groq/Tavily để nghiệm thu Chặng 1.

| Ràng buộc | Tình trạng |
| --- | --- |
| Không phụ thuộc dịch vụ ngoài khi kiểm tra đầu vào | Đã đáp ứng; 20 test chạy cục bộ không cần API key. |
| Không phát sinh chi phí LLM từ Chặng 1 | Không có lời gọi LLM trong model và test đầu vào. |
| Chặn sở thích sau chuẩn hóa vượt 1.000 ký tự | Đã có Field max_length và test hai biên; không phải giới hạn kích thước request thô trước xử lý. |
| Thời gian phản hồi, RAM, tải đồng thời | Chưa có mục tiêu định lượng hoặc benchmark; không công bố số hiệu năng từ thời gian unittest. |
| Khả năng tái chạy | Dependency ghi trong requirements.txt; test ngày dùng thời gian tương đối. Kết quả vẫn phụ thuộc ngày/múi giờ hệ điều hành. |

## 8. Giới hạn và phần chưa nghiệm thu

| Nội dung | Trạng thái / tác động |
| --- | --- |
| Xác minh điểm xuất phát trong châu Âu | Chưa có dữ liệu địa lý hoặc validator thực thi. Tên không rỗng không đồng nghĩa là thành phố hợp lệ. |
| Kiểm tra ngân sách đủ cho chuyến đi | Chưa làm ở Chặng 1. Chưa cộng vé, lưu trú, ăn uống, dự phòng 10% hoặc kiểm chứng giá. |
| Ba phương án, tìm kiếm nguồn, agent, web, đặt dịch vụ | Ngoài phạm vi nghiệm thu Chặng 1. |
| Tên departure_date trong thiết kế cũ | Code dùng departure_day. Không có alias; người dùng code phải dùng tên thực tế. |
| Kiểu dữ liệu nghiêm ngặt | Chưa bật strict mode; chưa có test phủ mọi trường hợp bool, số thực, chuỗi số hoặc ép kiểu. |
| Trường dư, thay đổi thuộc tính sau khi tạo | Chưa định nghĩa chính sách riêng hoặc có test nghiệm thu; không cam kết cấm sửa hay tự validation lại mỗi lần gán. |
| Ngày giới hạn datetime, múi giờ nghiệp vụ | Chưa xử lý date.max/overflow và chưa cố định timezone riêng cho ứng dụng. date.today() lấy ngày hệ điều hành. |
| Bao phủ còn thiếu | Chưa có test đầu vào thiếu từng trường bắt buộc, serialize riêng TravelPreferences, năm nhuận hoặc fuzz/property-based. 20 test đạt không có nghĩa bao phủ mọi dữ liệu có thể nhập. |
| Chặng 2 trong cùng repo | Activity/TripDay/Itinerary, Groq và CLI có đặc tả/kiểm thử riêng; không được tính là thành quả Task 03–04. |

## 9. Kết luận nghiệm thu Chặng 1

Task 03 tạo được lớp dữ liệu đầu vào có chuẩn hóa và ràng buộc rõ; Task 04 cung cấp 20 test hồi quy kiểm chứng các quy tắc và trường hợp biên đã liệt kê. Có thể dùng TravelPreferences làm đầu vào cho các chặng tiếp theo trong các giới hạn trên. SPEC ghi hành vi hiện có, không tự mở rộng kiến trúc hoặc bổ sung tính năng chưa được triển khai.

Đặc tả Chặng 2 được giữ riêng tại [SPEC_STAGE_2.md](SPEC_STAGE_2.md).

## 10. Chặng 3 — Task 09: Tool tìm kiếm Tavily

### Hợp đồng của tool

- `SearchInput` dùng `query` (1–1.000 ký tự sau khi bỏ khoảng trắng hai đầu) và `max_input` (số nguyên nghiêm ngặt từ 1 đến 5, mặc định 3). Hàm `search_travel_info(query, api_key, max_results=3)` nhận tham số `max_results` rồi ánh xạ sang `SearchInput.max_input`. Thiếu key hoặc input sai thì dừng trước khi gọi Tavily.
- `SearchResponse` xuất JSON với `query`, `searched_at` (UTC, ghi trước khi gọi SDK) và `results` (danh sách đã chuẩn hóa). Mỗi kết quả có `title`, `url` HTTP/HTTPS và `content` tối đa 3.000 ký tự.
- Tavily dùng khóa `results` trong phản hồi HTTP. Danh sách rỗng hợp lệ được trả thành `results=[]`. Tool giữ thứ tự nguồn, loại mục hỏng và URL trùng, dùng tiêu đề rỗng khi thiếu và trả tối đa số kết quả đã yêu cầu. Nếu phản hồi sai cấu trúc hoặc danh sách có dữ liệu nhưng toàn bộ mục hỏng, tool báo `SearchResponseDataError`.

### Lỗi, retry và thời gian

- SDK tự thêm `results=[]` khi phản hồi thiếu trường. Tool kiểm tra JSON ở tầng HTTP trước bước đó. Phản hồi HTTP 200 thiếu `results` hoặc có `results` sai kiểu gây lỗi dữ liệu, khác với danh sách rỗng hợp lệ. Test offline thực thi SDK thật với HTTP giả để kiểm chứng.
- Lỗi cấu hình, xác thực, quota và dữ liệu dừng ngay. Timeout, mất kết nối và HTTP 500/502/503/504 có thể thử lại tối đa một lần sau 1 giây nếu còn thời gian. Mỗi lần thử tối đa 10 giây và bị giới hạn bởi ngân sách còn lại. Thời hạn tổng là 22 giây, kể cả thời gian chờ và xử lý kết quả.
- Cơ chế timer hiện chạy trong **Ubuntu WSL, trên main thread**, bằng `SIGALRM` và `setitimer`. Nếu thời hạn tổng đến trước khi lần thử kết thúc, tool phát sinh `SearchDeadlineExceeded` và dừng retry. Cần xem lại cơ chế này khi chạy tool từ luồng phụ, ví dụ trong UI.

### Kết quả đã kiểm chứng trong phiên

- Đã tích hợp Tavily, chuẩn hóa dữ liệu bằng Pydantic, ánh xạ lỗi SDK, thêm retry và thời hạn tổng. Script `scripts/try_tavily.py` đọc cấu hình từ `.env` và in JSON của `search_travel_info()`.
- Lần chạy offline đã ghi nhận **68 test đạt** (38 test model và 30 test Tavily). Bộ test bao gồm 14 tình huống ánh xạ lỗi SDK, kiểm tra số lần retry và kiểm tra key giả không xuất hiện trong thông báo lỗi, traceback hiển thị, stdout, stderr hoặc log thu được. Ba kịch bản bổ sung kiểm tra HTTP 200 thiếu `results`, deadline ngắt lần gọi đang chờ và luồng thành công qua SDK thật với HTTP giả. Luồng thành công cũng kiểm tra key giả không có trong JSON đầu ra.
- Đã thấy Tavily thật trả kết quả có URL và nội dung ở lần chạy trước. Chưa xác nhận lần chạy thật sau khi sửa script in JSON và chưa đối chiếu nội dung với trang nguồn. Chạy lệnh dưới đây từ gốc dự án WSL, kiểm tra đủ ba trường đầu ra rồi mở một URL và đối chiếu nội dung để chốt nghiệm thu.
- Git đã được kiểm tra bằng `git ls-files --stage -- .env` và `git check-ignore -v -- .env`. File `.env` không được theo dõi và khớp quy tắc bỏ qua trong `.gitignore`.

```bash
source .venv/bin/activate
PYTHONPATH=src python scripts/try_tavily.py
```

Task 10–12 có đặc tả riêng khi bắt đầu triển khai.

### 6.2. Task 10 — Một vòng tool calling

#### Goal

Cho Groq quyết định khi nào cần tra cứu để trả lời một câu hỏi du lịch. Khi model yêu cầu tìm kiếm, ứng dụng phải thực hiện được đúng một vòng **model → `search_travel_info` → model**. Ví dụ, với câu hỏi “Bảo tàng nào ở Strasbourg mở cửa vào Chủ nhật?”, lượt đầu có thể yêu cầu tìm kiếm, lượt sau dùng dữ liệu tìm được để trả lời và dẫn nguồn. Vòng lặp tìm kiếm nhiều bước thuộc Task 11.

#### Input

| Đầu vào | Hợp đồng |
| --- | --- |
| Câu hỏi | Chuỗi có nội dung sau khi bỏ khoảng trắng hai đầu. Kiểm tra trước khi gọi Groq. |
| Tool khai báo cho model | Một function tên `search_travel_info`, mô tả mục đích tìm thông tin du lịch. Schema arguments là object chỉ nhận `query` (chuỗi bắt buộc) và `max_results` (số nguyên tùy chọn). |
| Arguments do model sinh | Parse JSON rồi kiểm tra ở phía ứng dụng. Áp dụng hợp đồng Task 09 cho query và max_results, kể cả mặc định 3, giới hạn 1–5 và từ chối boolean. |

Schema gửi trong `function.parameters`:

```json
{
  "type": "object",
  "properties": {
    "query": { "type": "string", "minLength": 1 },
    "max_results": { "type": "integer", "minimum": 1, "maximum": 5, "default": 3 }
  },
  "required": ["query"],
  "additionalProperties": false
}
```

Với phản hồi gọi tool, kiểm tra message có `role=assistant`, `tool_calls` là danh sách chứa đúng một phần tử loại `function`, có ID và tên hàm hợp lệ. Đọc chuỗi JSON từ `function.arguments`, parse rồi validate object theo chính schema đã gửi. Sau đó chuẩn hóa query, kiểm tra độ dài 1–1.000 ký tự sau chuẩn hóa và áp dụng mặc định của Task 09. Văn bản trả lời trực tiếp trong `content` không cần parse thành JSON.

#### Output

Trả về câu trả lời cuối dạng văn bản có nội dung hoặc lỗi có thể phân loại. Với câu trả lời dựa trên tra cứu, chỉ dẫn URL có trong kết quả tool. Nếu nguồn chưa đủ để xác nhận chi tiết được hỏi, nêu rõ chi tiết còn thiếu.

Trước lượt model thứ hai, kiểm tra kết quả tool theo schema output của Task 09. Nếu kết quả đã ở dạng chuỗi JSON, parse trước khi kiểm tra. Với object hợp lệ, serialize thành chuỗi JSON đúng một lần để làm `role=tool.content` (trường `content` của tool message). Một lần parse chuỗi này phải thu lại object kết quả. Nếu parse, validate hoặc serialize thất bại, trả lỗi dữ liệu đầu ra của tool ngay tại bước đó.

#### Kế hoạch triển khai

1. Khai báo schema của tool trong phần tích hợp Groq. Gửi câu hỏi cùng danh sách tool ở lượt đầu, cho phép model tự chọn gọi tool hoặc trả lời ngay.
2. Trong phần điều phối, đọc `tool_calls` trước khi xét văn bản. Nếu có yêu cầu gọi, kiểm tra số lượng, ID, tên và arguments trước khi chạy hàm Task 09.
3. Giữ nguyên assistant message chứa tool call trong lịch sử. Nối một message `role=tool` với `tool_call_id` khớp và nội dung là kết quả Task 09 đã serialize thành JSON. Nội dung từ web chỉ là dữ liệu tham khảo.
4. Gửi lịch sử trên đến Groq lần hai với quyền gọi tool đã tắt. Lấy câu trả lời cuối. Nếu lượt đầu đã trả lời trực tiếp thì kết thúc ngay ở lượt đầu.
5. Kiểm tra thứ tự message, số lần gọi và các nhánh lỗi bằng model và tool giả. Sau đó chạy thử một câu hỏi cần tra cứu với Groq và Tavily thật để xác nhận tích hợp.

#### Edge Case

| Tình huống | Xử lý |
| --- | --- |
| Thiếu ID, tool lạ, nhiều tool call trong một lượt, JSON hoặc arguments sai | Trả lỗi yêu cầu gọi tool. Kiểm tra toàn bộ lượt trước khi thực thi để tránh chạy một phần. |
| Task 09 trả danh sách rỗng | Vẫn gửi kết quả rỗng sang lượt hai để model báo thiếu thông tin. |
| Task 09 báo lỗi | Dừng, giữ loại lỗi của tool. Danh sách rỗng chỉ dùng khi tra cứu thành công. |
| Assistant message sai cấu trúc hoặc arguments sai | Dừng trước khi gọi tool. Ghi rõ lỗi nằm ở cấu trúc message, cú pháp JSON hay giá trị arguments. Serialize lại chuỗi sai không sửa được lỗi. |
| Tool trả JSON hỏng, object sai schema hoặc dữ liệu không serialize được | Dừng trước lượt model thứ hai, báo lỗi output của tool và không chạy lại tìm kiếm. |
| Groq lỗi ở một trong hai lượt | Trả lỗi model kèm giai đoạn xảy ra lỗi. Nếu tool đã chạy thì giữ nguyên số lần thực thi. |
| Model trả văn bản trống và không có tool call, hoặc yêu cầu thêm tool ở lượt cuối | Trả lỗi phản hồi model và kết thúc. |

#### Performance Constraints

| Giới hạn đề xuất cho một câu hỏi | Giá trị |
| --- | --- |
| Groq | Tối đa 2 request, timeout 20 giây mỗi request, tắt retry của SDK. |
| Tool | Tối đa 1 lần gọi hàm Task 09. Hàm tự quản lý retry Tavily và deadline 22 giây theo SPEC của nó. |
| Ngân sách chờ dịch vụ | Tối đa 62 giây theo tổng ba giới hạn 20 + 22 + 20. Thời gian xử lý cục bộ tính riêng. |

#### Acceptance Criteria

| Mã | Kiểm tra và kết quả mong đợi |
| --- | --- |
| AC10.01 | Với câu hỏi rỗng, trả lỗi input, số lần gọi model và tool đều bằng 0. Với phản hồi trực tiếp hợp lệ, trả đúng nội dung sau 1 lượt model và 0 lượt tool. |
| AC10.02 | Model giả yêu cầu tìm kiếm hợp lệ và bỏ qua max_results. Kiểm tra schema ở request đầu, tool nhận query và mặc định 3, thứ tự gọi là model → tool → model. Request cuối giữ câu hỏi, assistant message và tool message đúng ID, đúng JSON. Trả văn bản từ lượt hai. |
| AC10.03 | Thử từng trường hợp thiếu ID, sai tên, nhiều call, JSON hỏng, thừa trường, query rỗng và max_results ngoài miền. Mỗi trường hợp trả lỗi sau 1 lượt model và 0 lượt tool. |
| AC10.04 | Tool trả kết quả rỗng thì vẫn có lượt model thứ hai. Tool báo timeout hoặc quota thì giữ loại lỗi và dừng sau lượt đầu. |
| AC10.05 | Giả lập model timeout ở từng lượt, phản hồi trống và yêu cầu gọi tiếp ở lượt cuối. Xác nhận loại lỗi, giới hạn số lượt, timeout được truyền xuống và tool không bị chạy lại. |
| AC10.06 | Fixture có URL cùng chỉ dẫn giả nằm trong nội dung web. Kiểm tra dữ liệu chỉ xuất hiện trong tool message, lượt cuối tắt tool và câu trả lời mẫu dẫn đúng URL. |
| AC10.07 | Chạy thật và ghi nhận riêng kết quả: quan sát được một tool call từ Groq, một lần thực thi hàm tìm kiếm và câu trả lời cuối dựa trên kết quả vừa nhận. Đối chiếu URL và thông tin được trích. Một câu trả lời trực tiếp chưa xác minh được vòng này. |
| AC10.08 | Kiểm tra parameters của request đầu là object JSON Schema hợp lệ. Thử sai role, tool_calls sai kiểu, arguments bị cắt giữa chừng, rồi thử JSON đọc được nhưng là mảng, thiếu query hoặc max_results là chuỗi "3". Xác nhận đúng nguyên nhân lỗi và 0 lần chạy tool trong từng ca. |
| AC10.09 | Tool giả lần lượt trả văn bản thường, JSON bị cắt, object thiếu results và object có results sai kiểu. Xác nhận lỗi output, đúng 1 lượt model và 1 lần chạy tool. Giả lập serializer báo lỗi và kiểm tra cùng điều kiện dừng. Với object hợp lệ và chuỗi JSON tương ứng, parse content của tool message đúng một lần phải thu được cùng object hợp lệ. |

#### Kết quả triển khai và kiểm thử Task 10

- `src/travel_planner/integrations/groq_tool_calling.py` khai báo JSON Schema của `search_travel_info` và gửi yêu cầu tới Groq. Lượt đầu cho model tự quyết định có gọi tool hay không. Lượt hai tắt quyền gọi tool.
- `src/travel_planner/workflow.py` điều phối một vòng gọi. Workflow kiểm tra yêu cầu và tham số, chạy Tavily, kiểm tra kết quả rồi gửi lại JSON cùng `tool_call_id` để Groq trả lời. Nếu Groq trả lời trực tiếp, workflow dừng sau lượt đầu.
- `tests/test_tool_calling.py` có 13 test. Cả 13 đã pass trong lần chạy với module tích hợp giả. Trong WSL, người dùng xác nhận cả bốn bộ test hồi quy đến Task 09 đã pass sau khi đổi tên trường. `pip check` trong `.venv` không phát hiện dependency lỗi.
- Demo gọi API thật trong WSL đã hiện `PASS: Groq → Tavily → Groq`. Groq yêu cầu `search_travel_info` với `max_results=3` cho câu hỏi về giờ mở cửa Chủ nhật của Musée Alsacien tại Strasbourg. Tavily trả 3 kết quả, sau đó Groq trả lời tiếng Việt kèm URL. Lần chạy xác nhận thứ tự gọi và việc nhận câu trả lời. Việc đối chiếu giờ mở cửa và độ tin cậy của nguồn cần được xác minh riêng.

#### Các lỗi đã xử lý

| Vấn đề | Nguyên nhân và cách xử lý |
| --- | --- |
| `SearchResponse.resulted` lệch với `results` | Tavily trả kết quả thành công, nhưng workflow đọc khóa `results` và nhận `None`. Đã đổi 29 chỗ trong mã, test và script sang `results`, rồi chạy lại các test hồi quy. |
| Groq thiếu `GROQ_API_KEY` | Kích hoạt `.venv` chỉ chọn Python. Biến cần được nạp từ `.env` và export trong terminal đang chạy demo. Lỗi xảy ra khi tạo client Groq, trước lượt gọi model đầu tiên. |
| `search_travel_info()` thiếu đối số `api_key` | Đây là lỗi riêng ở bước Tavily. Schema tool chỉ có `query` và `max_results`. Demo đọc `TAVILY_API_KEY` từ môi trường và truyền trực tiếp vào hàm Python. Lần chạy thật đã xác nhận đường gọi qua demo. |
| Import Tavily sai đường dẫn | `tavily_search.py` nằm trong `integrations/`. Workflow dùng `from .integrations.tavily_search import search_travel_info`. |
| Sai kiểu tĩnh của danh sách `messages` | Pylance suy ra các giá trị trong dict chỉ là chuỗi từ tin nhắn đầu tiên. Khai báo kiểu cho danh sách để nhận cả `tool_calls` dạng danh sách và `content` có thể là `None`. |
| Gọi Groq lượt hai khi chưa có tool call hoặc mất câu trả lời | Chuyển việc tạo tool message và gọi lượt hai vào nhánh có tool call. Trả về nội dung qua cùng bước kiểm tra cho cả hai nhánh. |
| Phản hồi Groq hoặc output Tavily sai định dạng | Kiểm tra `role`, danh sách tool call, ID và kiểu arguments trước khi đọc JSON. Kiểm tra output Tavily trước lượt hai và gửi một chuỗi JSON chứa object kết quả. Dữ liệu sai dừng tại bước kiểm tra. |
| `unittest` báo `Ran 0 tests` | File test ban đầu nằm ở workspace Windows. Chạy discovery từ thư mục gốc WSL với `tests/test_tool_calling.py` đã có trong checkout. |

#### Dependency và cấu hình môi trường

- Đã đối chiếu phiên bản trong `.venv` WSL và cập nhật `requirements.txt` với `groq==1.7.0`, `tavily-python==0.8.5`, `pydantic==2.14.3` và `httpx==0.28.1`. `pip check` báo `No broken requirements found.`
- `git check-ignore -v -- .env` xác nhận quy tắc tại dòng 2 của `.gitignore`. `git ls-files -- .env` không in đường dẫn, xác nhận Git hiện không theo dõi `.env`.
