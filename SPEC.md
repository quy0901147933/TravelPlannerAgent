# SPEC — Travel Planner Agent

Ngày tổng hợp: **13/11/2026**. Mục đích: tra cứu thiết kế, môi trường và hành vi đã triển khai của hai chặng đầu.

## 1. Phạm vi và bằng chứng

Phân biệt **Task 01–02** (thiết kế đầu vào và chuẩn bị dự án) với **Chặng 1–2** (Task 01–08). Tài liệu ghi đầy đủ Task 01–02 và thông số đã có của Task 03–08 để khớp repository hiện tại.

Nguồn đối chiếu: [rule.md](rule.md), [README.md](README.md), mã nguồn, dữ liệu mẫu, kiểm thử và lịch sử Git trong repository WSL. Mốc mã nguồn được đọc: `b53320f`.

| Mốc | Kết quả |
| --- | --- |
| Task 01 | Chốt yêu cầu, kiểu dữ liệu và quy tắc đầu vào |
| Task 02 | WSL, môi trường Python, VS Code, Git và script kiểm tra |
| Task 03–04 | Model đầu vào Pydantic và kiểm thử |
| Task 05–08 | Groq, model lịch trình, sinh từ dữ liệu mẫu và xử lý lỗi |

Chưa có tool tìm kiếm, vòng lặp agent, Supervisor, Budget Optimizer hoàn chỉnh hoặc web. Không coi lịch trình mẫu là kết quả nghiên cứu du lịch thực tế.

## 2. Task 01 — Đặc tả yêu cầu du lịch

### 2.1. Quy ước sản phẩm

- Một thành phố đích mỗi chuyến: Paris, Lyon hoặc Strasbourg.
- Xuất phát từ một thành phố trong châu Âu, khác điểm đến.
- Chuyến đi dài 2–7 ngày lịch, gồm ngày đi và ngày về.
- Đếm người lớn; không có thông số trẻ em hoặc phân bổ phòng ở đầu vào hiện tại.
- Ngân sách nhận số EUR nguyên, tính cho cả nhóm và toàn chuyến đi.
- Dự kiến gồm đi/về, lưu trú, ăn uống, đi lại nội thành, vé tham quan và dự phòng 10% nằm trong tổng ngân sách. Chưa triển khai tính đủ các khoản này.
- Đích MVP: ba phương án Tiết kiệm, Cân bằng, Trải nghiệm. Nếu không đủ dữ liệu hoặc phương án khả thi, báo giới hạn thay vì tạo thêm dữ kiện.
- Chưa hỗ trợ đặt vé, đặt phòng, thanh toán, tài khoản hoặc hành trình nhiều thành phố.

### 2.2. Hợp đồng đầu vào hiện tại

Model: `TravelPreferences` trong [src/travel_planner/models.py](src/travel_planner/models.py).

| Trường | Kiểu Python | Bắt buộc | Chuẩn hóa và ràng buộc |
| --- | --- | --- | --- |
| `origin_city` | `str` | Có | Bỏ khoảng trắng hai đầu; ít nhất một ký tự; khác điểm đến khi so sánh bằng `casefold()` |
| `destination_city` | `Literal["Paris", "Strasbourg", "Lyon"]` | Có | Bỏ khoảng trắng hai đầu; phải đúng một trong ba tên |
| `departure_day` | `date` | Có | Không trước `date.today()`; nhận được chuỗi ISO hợp lệ `YYYY-MM-DD` |
| `duration_days` | `int` | Có | `2 <= value <= 7` |
| `num_adults` | `int` | Có | `value > 0`; chưa có giá trị mặc định trong model |
| `total_budget_eur` | `int` | Có | `value > 0`; chưa kiểm tra ngân sách có đủ thực hiện chuyến đi |
| `additional_preferences` | `str \| None` | Không | Mặc định `None`; bỏ khoảng trắng hai đầu; rỗng thành `None`; tối đa 1.000 ký tự sau chuẩn hóa |

**Tên trường đang dùng là `departure_day`.** Thiết kế ban đầu gọi `departure_date`; code không khai báo alias cho tên cũ. Khi tạo model, dùng tên hiện tại.

Ngày về là property, không nhập riêng:

```python
return_date = departure_day + timedelta(days=duration_days - 1)
```

`trip.return_date` không tự xuất hiện trong `model_dump()` hoặc JSON của model. Ví dụ đi ngày 18/12 trong bốn ngày thì ngày về là 21/12.

### 2.3. Ví dụ và lỗi dự kiến

Ví dụ học tập ban đầu (ngày đi chỉ hợp lệ nếu chưa qua tại lúc chạy):

```json
{
  "origin_city": "Bourges",
  "destination_city": "Strasbourg",
  "departure_day": "2026-12-18",
  "duration_days": 4,
  "num_adults": 4,
  "total_budget_eur": 800,
  "additional_preferences": "I want to visit places with a Christmas atmosphere."
}
```

Giữ các trường khác hợp lệ, thay riêng từng trường để kiểm tra:

| Thay đổi | Lý do bị từ chối |
| --- | --- |
| `duration_days = 8` | Ngoài khoảng 2–7 |
| `num_adults = 0` | Phải có ít nhất một người lớn |
| `total_budget_eur = 0` | Ngân sách phải dương |
| `origin_city = "   "` | Sau chuẩn hóa là chuỗi rỗng |
| `destination_city = "Berlin"` | Ngoài danh sách hỗ trợ |
| Ngày đi trước hôm nay | Ngày đã qua |
| Điểm xuất phát và điểm đến cùng tên | Trùng thành phố, kể cả khác hoa/thường |

Khi có nhiều vi phạm trong cùng một yêu cầu, không cam kết chỉ trả một lỗi. Bộ test dùng ngày tương đối để tránh ví dụ hết hạn.

### 2.4. Giới hạn của validation

- Chưa xác minh thành phố xuất phát có thật hoặc thuộc châu Âu.
- Chưa tự sửa `paris` thành `Paris`.
- Ngày hôm nay phụ thuộc múi giờ hệ điều hành WSL; chưa có timezone ứng dụng riêng.
- Chưa bật strict mode: một số giá trị có thể được Pydantic chuyển kiểu. Không cam kết từ chối mọi đầu vào sai kiểu hoặc mọi trường dư.
- Đúng schema không đồng nghĩa chuyến đi khả thi hoặc giá đúng thực tế.

## 3. Task 02 — Môi trường và quản lý mã nguồn

### 3.1. Thông số

| Thành phần | Giá trị |
| --- | --- |
| Máy làm việc | Windows với VS Code |
| Linux | `Ubuntu-22.04` trên WSL 2, theo kết quả terminal người học cung cấp |
| Tài khoản Linux | `quy` |
| Repository chính | `/home/quy/projects/travel-planner` |
| Bản Windows ban đầu | `D:\Project Agent Travel Planner`; không phải repository chính |
| Môi trường chuẩn | `/home/quy/projects/travel-planner/.venv` |
| Python trong `.venv` | `3.10.12`, kiểm tra lại ngày 13/11/2026 |
| pip trong `.venv` | `22.0.2`, kiểm tra lại ngày 13/11/2026 |
| Git trong WSL | `2.34.1`, kiểm tra lại ngày 13/11/2026 |
| Nhánh | `main` |
| Remote `origin` | `https://github.com/quy0901147933/TravelPlannerAgent.git` |
| Commit thiết lập ban đầu | `58ea9a8` — `chore: complete initial project setup` |

VS Code dùng extension WSL và Python của Microsoft trong Remote Extension Host. Interpreter của workspace là `.venv/bin/python`, không phải Python global `/usr/bin/python3`.

### 3.2. Mở lại dự án

Trong terminal Windows:

```powershell
wsl -d Ubuntu-22.04
```

Trong Ubuntu:

```bash
cd /home/quy/projects/travel-planner
code .
```

Trong terminal WSL của VS Code:

```bash
source .venv/bin/activate
which python
python --version
python -m pip --version
```

Đường dẫn Python mong đợi: `/home/quy/projects/travel-planner/.venv/bin/python`. Chọn cùng interpreter qua `Python: Select Interpreter` nếu VS Code chưa nhận ra.

### 3.3. Tái tạo môi trường khi cần

Không cần tạo lại môi trường đang hoạt động. Trên Ubuntu 22.04 với Python 3.10, nếu thiếu `ensurepip`, cài `python3.10-venv`:

```bash
sudo apt update
sudo apt install python3.10-venv
```

Tại gốc repository, khi cần tạo môi trường mới:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
```

`requirements.txt` hiện đã có từ các task sau; chưa có ở thời điểm thiết lập ban đầu. File khóa phiên bản dependency ứng dụng, không khóa hệ điều hành hoặc bản Python.

Không copy `.venv` giữa Windows và Linux; tái tạo trên hệ điều hành sẽ chạy dự án. Repository có thêm `.venv-1` tại lúc kiểm tra; tài liệu này chỉ dùng `.venv`, không xác nhận hoặc thay đổi môi trường còn lại.

### 3.4. Script kiểm tra môi trường

[check_setup.py](check_setup.py) in thông báo và `sys.executable`:

```bash
python check_setup.py
```

Kết quả đã kiểm tra lại:

```text
Travel Planner: environment is ready
Python: /home/quy/projects/travel-planner/.venv/bin/python
```

Đây là smoke check interpreter, không phải kiểm thử chức năng agent. Lưu file bằng Ctrl+S trước khi chạy; dấu chấm cạnh tab VS Code báo thay đổi chưa lưu, còn `U` là trạng thái Git chưa theo dõi.

### 3.5. Git, bảo mật và rollback

`.gitignore` hiện có:

```gitignore
.venv/
.env
.env.*
!.env.example

__pycache__/
*.py[cod]
.pytest_cache/
```

Quy tắc hiện tại không ghi riêng `.venv-1/`. Nếu dùng thêm môi trường khác, cần kiểm tra và bổ sung quy tắc trước khi stage; không mặc định mọi môi trường ảo đều được bỏ qua.

- `README.md`: cách thiết lập, sử dụng và trạng thái dự án.
- `rule.md`: quy ước phát triển, bảo mật, kiểm thử và commit.
- Kiểm tra `git status`, `git diff` và diff đã stage trước commit; chọn đúng file, giữ nguyên thay đổi không liên quan.
- Không commit API key, `.env`, mật khẩu hoặc môi trường ảo. Gitignore không tự loại file đã từng được theo dõi.
- Sau task đã kiểm tra, tạo commit; trước thay đổi lớn, đánh dấu mốc ổn định bằng tag.
- Ưu tiên `git revert` cho commit đã chia sẻ; không force-push hoặc dùng reset phá hủy dữ liệu để rollback thông thường.
- Rollback code không khôi phục model/dữ liệu dịch vụ bên ngoài. Không khẳng định LLM sẽ trả kết quả giống hệt.

Lỗi từng gặp: gõ `Ubuntu-22.4` thay vì `Ubuntu-22.04`; thiếu gói venv; chọn Python global; chưa lưu file; Git thiếu tên/email; commit khi chưa `git add`. Các bước setup hiện tại đã vượt qua lỗi interpreter; lịch sử Git xác nhận commit ban đầu thực sự tồn tại.

## 4. Bổ sung: thông số Chặng 1–2 đã triển khai sau Task 02

### 4.1. Model đầu ra — Task 06

| Model | Trường / property | Kiểu và ràng buộc |
| --- | --- | --- |
| `Activity` | `name`, `location` | `str`, ít nhất một ký tự; chưa strip chuỗi trắng |
| `Activity` | `start_time` | `datetime.time` |
| `Activity` | `duration_minutes` | `int > 0` |
| `Activity` | `estimated_cost_eur` | `float >= 0`, từ chối NaN và infinity |
| `TripDay` | `date` | `datetime.date` |
| `TripDay` | `activities` | `list[Activity]`, ít nhất một hoạt động |
| `Itinerary` | `title` | `str`, ít nhất một ký tự |
| `Itinerary` | `destination_city` | Paris, Lyon hoặc Strasbourg |
| `Itinerary` | `days` | `list[TripDay]`, từ 2 đến 7 ngày |
| `Itinerary` | `total_estimated_cost_eur` | Property `float`, tính tổng chi phí mọi hoạt động; không tự serialize |

Tổng chi phí hiện tại chưa nhân số người và chưa gồm đủ lưu trú, vận chuyển hoặc dự phòng. Chưa kiểm tra chồng giờ, lịch ngày liên tiếp, giờ mở cửa, quãng đường hoặc đối chiếu với `TravelPreferences` trong luồng sinh lịch trình mẫu.

### 4.2. Tích hợp LLM — Task 05, 07, 08

| Thông số | Hiện trạng trong code |
| --- | --- |
| Provider | Groq, thay Gemini trong kế hoạch ban đầu |
| SDK / model | `groq`, `openai/gpt-oss-20b` |
| Biến môi trường | `GROQ_API_KEY`; chưa tự nạp `.env` |
| `check_groq.py` | Timeout 20 giây; `max_retries=0`; tối đa 250 completion tokens |
| `generate_itinerary.py` | Timeout 30 giây; `max_retries=0`; tối đa 2.048 completion tokens |
| Định dạng yêu cầu | `json_schema`, tên `itinerary`, `strict=False`, schema từ Pydantic |
| Xác minh đầu ra | `Itinerary.model_validate_json()` rồi đối chiếu dữ liệu mẫu bằng Python |

Đây là cấu hình đọc từ repository, không phải xác nhận quota hoặc chính sách hiện tại của dịch vụ. Không gọi API thật trong đợt tổng hợp SPEC này. README ghi nhận người học đã gọi API thành công trước đó.

Dữ liệu giả lập [tests/fixtures/paris_sample.json](tests/fixtures/paris_sample.json): Paris; ngày 20 và 21/12/2030; ba hoạt động dài 120, 60, 90 phút, giá tương ứng 30, 0, 15 EUR; tổng **45 EUR**.

Planner mẫu được phép chọn giờ bắt đầu và phân bổ hoạt động giữa ngày. Python yêu cầu đúng điểm đến, đúng danh sách ngày theo thứ tự và mỗi hoạt động xuất hiện đúng số lần, giữ nguyên tên, địa điểm, thời lượng và giá. Prompt yêu cầu không chồng giờ, nhưng code chưa thực thi kiểm tra đó.

`main()` ném lỗi cho dữ liệu sai; `cli()` chuyển các lỗi dự kiến thành thông báo stderr và mã thoát 1. Bao phủ thiếu key, file mẫu không tồn tại, JSON mẫu sai, timeout, lỗi kết nối, HTTP 401/403/429 và mã HTTP khác, JSON/schema đầu ra sai hoặc kết quả khác dữ liệu mẫu. Luồng thành công thoát bình thường.

## 5. Kiểm chứng và cách chạy lại

Xác minh trực tiếp ngày **13/11/2026** trong WSL, dùng `.venv`:

| Kiểm tra | Kết quả |
| --- | --- |
| `check_setup.py` | Chạy được; đúng interpreter của dự án |
| `tests/test_models.py` | 46 test, OK; gồm 20 phương thức test TravelPreferences |
| `tests/test_generate_itinerary.py` | 18 test, OK; mock API |
| Tổng offline | 64 test đạt; không phải 64 lời gọi API |
| `python -m pip check` | Không phát hiện dependency xung đột |
| `git diff --check` trước viết SPEC | Không báo lỗi |

Chạy lại từ gốc repository:

```bash
source .venv/bin/activate
python check_setup.py
PYTHONPATH=src:. python -m unittest discover -s tests -p test_models.py -v
PYTHONPATH=src:. python -m unittest discover -s tests -p test_generate_itinerary.py -v
python -m pip check
```

Không chạy discovery toàn bộ `tests/` khi chỉ muốn offline: `tests/test_api.py` là script gọi API thủ công, đang chưa được Git theo dõi tại thời điểm tổng hợp; không được đưa vào commit tài liệu này.

Các dependency chính được khóa hiện tại: Pydantic `2.14.3`, Groq SDK `1.7.0`, HTTPX `0.28.1`; toàn bộ phiên bản trực tiếp/gián tiếp xem [requirements.txt](requirements.txt). Không nâng phiên bản trong công việc viết SPEC.

SPEC này là bản ghi trạng thái, không tự tạo thêm tính năng. Khi thay tên trường, model, prompt, dependency hoặc quy tắc kiểm tra, cập nhật code, test, README và phần SPEC liên quan cùng nhau.

## 6. Chặng 3 — Tool calling và agent đầu tiên

Ngày chốt đặc tả Task 09: **13/11/2026**. Phần này ghi yêu cầu đã thống nhất, **không xác nhận đã triển khai hoặc kiểm thử**.

Mục tiêu: cho phép model yêu cầu tìm kiếm, chương trình Python thực thi tool và trả kết quả về model; sau đó xây vòng lặp có giới hạn. Làm bằng Python trước, chưa thêm LangGraph.

| Task | Phạm vi | Trạng thái đặc tả |
| --- | --- | --- |
| 09 | Tool tìm kiếm Tavily độc lập | Chi tiết bên dưới |
| 10 | Một vòng model → tool → model | Sẽ bổ sung sau |
| 11 | Vòng lặp agent và điều kiện dừng | Sẽ bổ sung sau |
| 12 | Kiểm thử agent bằng tool giả | Sẽ bổ sung sau |

### 6.1. Task 09 — Tool tìm kiếm

Tạo hàm `search_travel_info(query, max_results=3)` để tìm thông tin qua Tavily và chuẩn hóa kết quả. Tool chỉ tìm kiếm; không lập lịch trình, gọi LLM, tự mở từng URL đọc toàn trang hoặc tìm tiếp. Các giới hạn dưới đây là quyết định của ứng dụng, không phải mô tả giới hạn của Tavily.

#### Input

| Trường | Kiểu | Quy tắc |
| --- | --- | --- |
| `query` | `str` | Bắt buộc; bỏ khoảng trắng đầu/cuối; từ 1 đến 1.000 ký tự sau chuẩn hóa; biểu đạt nhu cầu tìm kiếm cụ thể |
| `max_results` | `int` | Mặc định 3; từ 1 đến 5; từ chối `bool`, số thực và chuỗi số |

Không tự chuyển kiểu input hoặc ép giá trị ngoài khoảng về biên hợp lệ. Không truyền toàn bộ `TravelPreferences` vào tool. API key và timeout thuộc cấu hình nội bộ, không phải tham số model được tự chọn. Input không hợp lệ phải bị từ chối trước khi gọi API.

#### Output

Định nghĩa cấu trúc bằng Pydantic; có thể chuyển thành JSON khi gửi cho model ở task sau.

| Trường | Kiểu/định dạng | Ý nghĩa |
| --- | --- | --- |
| `query` | `str` | Câu tìm kiếm sau chuẩn hóa |
| `searched_at` | Datetime có múi giờ; xuất JSON theo ISO 8601 UTC | Thời điểm bắt đầu tra cứu của lời gọi tool; không phải ngày nguồn được cập nhật |
| `results` | Danh sách kết quả | Có thể rỗng; không vượt `max_results` |
| `results[].title` | `str` | Tiêu đề; dùng chuỗi rỗng khi thiếu |
| `results[].url` | `str`, URL HTTP/HTTPS hợp lệ | Đường dẫn nguồn để đối chiếu |
| `results[].content` | `str` không rỗng sau kiểm tra khoảng trắng | Đoạn nội dung từ dịch vụ tìm kiếm; chưa mặc định là toàn bộ trang; tối đa 3.000 ký tự |

Ví dụ minh họa cấu trúc, không phải kết quả tìm kiếm thật:

```json
{
  "query": "Strasbourg cathedral opening hours official website",
  "searched_at": "2026-11-13T09:00:00Z",
  "results": [
    {
      "title": "Visitor information",
      "url": "https://example.org/visitor-information",
      "content": "Đoạn nội dung liên quan do dịch vụ tìm kiếm trả về."
    }
  ]
}
```

Giữ thứ tự nguồn; lọc kết quả hỏng và trùng trước khi lấy tối đa `max_results` kết quả hợp lệ. Không gọi thêm để bù số lượng. Thời điểm tra cứu và URL không bảo đảm nội dung đúng, giá còn hiệu lực hoặc nguồn vừa được cập nhật.

#### Edge cases

| Trường hợp | Hành vi yêu cầu |
| --- | --- |
| Query rỗng/toàn khoảng trắng, sai kiểu hoặc quá 1.000 ký tự | Lỗi input; không gọi API; không tự cắt query |
| `max_results` sai kiểu hoặc ngoài 1–5 | Lỗi input; không gọi API |
| Nguồn trả danh sách rỗng | Thành công với `results=[]` |
| Nguồn trả ít kết quả hơn yêu cầu | Trả số hợp lệ đang có; không tìm bổ sung |
| Một phần kết quả hỏng | Bỏ kết quả hỏng, giữ các kết quả hợp lệ còn lại |
| Thiếu tiêu đề | Dùng `title=""` |
| Thiếu nội dung, nội dung toàn khoảng trắng, thiếu URL hoặc URL không hợp lệ/không phải HTTP/HTTPS | Bỏ kết quả đó; không tự tạo nội dung hoặc URL |
| URL trùng | So sánh sau khi bỏ khoảng trắng đầu/cuối; giữ kết quả hợp lệ đầu tiên; chưa chuẩn hóa URL nâng cao |
| Danh sách nguồn không rỗng nhưng mọi kết quả đều hỏng | Lỗi dữ liệu phản hồi, không trả thành công với danh sách rỗng |
| Phản hồi không đọc được hoặc sai cấu trúc | Lỗi dữ liệu phản hồi; không retry |
| Thiếu API key | Lỗi cấu hình trước khi gọi API |
| API key không hợp lệ/không có quyền | Lỗi xác thực/quyền truy cập; không retry |
| Hết quota hoặc bị giới hạn tần suất | Báo lỗi có kiểm soát; phiên bản đầu không retry |
| Timeout, lỗi kết nối hoặc lỗi máy chủ tạm thời | Retry tối đa một lần trong thời hạn tổng; hết lượt/thời gian thì báo lỗi |
| Content dài hơn 3.000 ký tự | Giữ 3.000 ký tự đầu; giữ nguyên tiêu đề và URL |
| Nội dung cũ, mâu thuẫn hoặc không đúng trọng tâm | Trả dữ liệu nếu cấu trúc hợp lệ; Task 09 chưa xác minh sự thật hay tính khả thi |
| Nội dung nguồn chứa chỉ dẫn cho AI | Coi là dữ liệu tham khảo, không thực thi; Task 10 phải giữ ranh giới này khi gửi cho model |

Lỗi phải phân biệt được ít nhất: input, cấu hình, xác thực/quyền, quota/giới hạn tần suất, timeout/kết nối/dịch vụ tạm thời và dữ liệu phản hồi. Tên lớp lỗi cụ thể sẽ chốt khi triển khai. Không đưa API key vào output, thông báo lỗi hoặc log của ứng dụng.

#### Performance constraints

| Giới hạn | Giá trị | Mục đích và cách áp dụng |
| --- | --- | --- |
| Số kết quả | Mặc định 3, tối đa 5 | Giảm dữ liệu xử lý và gửi cho LLM |
| Timeout mỗi lần thử | Tối đa 10 giây | Giới hạn chờ dịch vụ; lần thử sau còn bị giới hạn bởi thời gian tổng còn lại |
| Retry | Tối đa 1 lần, tức tối đa 2 lần thử | Chỉ cho lỗi tạm thời nêu trên; tránh retry ngầm của SDK vượt giới hạn |
| Chờ trước retry | 1 giây | Tránh gửi lại tức thì; không retry nếu không còn đủ thời hạn |
| Thời hạn toàn bộ lời gọi tool | 22 giây | Bao gồm các lần thử, thời gian chờ và xử lý; phải kiểm soát thời hạn tổng |
| Độ dài query | Tối đa 1.000 ký tự sau chuẩn hóa | Vượt giới hạn thì báo lỗi, không tự cắt |
| Độ dài content | Tối đa 3.000 ký tự mỗi kết quả | Cắt phần vượt giới hạn; tối đa 15.000 ký tự content với 5 kết quả |

Hai lần thử 10 giây và một lần chờ 1 giây tạo ngân sách chờ 21 giây, còn khoảng 1 giây cho xử lý. Timeout là thời hạn ngừng chờ, không phải cam kết dịch vụ sẽ thành công. Giới hạn ký tự không tương đương giới hạn token; tiêu đề, URL và trường bao ngoài chưa nằm trong 15.000 ký tự content.

Một lời gọi tool chỉ thực hiện một câu tìm kiếm, cộng tối đa một lần retry. Không tự tìm bổ sung, crawl URL hoặc gọi LLM tóm tắt.

#### Acceptance criteria

Các kiểm tra giả dưới đây không gọi API thật. Dùng dữ liệu, đồng hồ và cơ chế chờ giả khi phù hợp để kiểm soát kết quả và tránh test chậm.

| Mã | Tiêu chí | Cách kiểm tra |
| --- | --- | --- |
| AC01 | Chuẩn hóa input và áp dụng mặc định đúng | Query `"  Strasbourg museums  "` thành `"Strasbourg museums"`; bỏ qua `max_results` thì dịch vụ giả nhận 3; chấp nhận hai biên 1 và 5 |
| AC02 | Từ chối input sai trước khi gọi API | Thử query rỗng/toàn khoảng trắng, số, 1.001 ký tự; thử max_results bằng 0, 6, 2.5, `"3"`, True và False; nhận lỗi input, số lần gọi API bằng 0; query 1.000 ký tự được chấp nhận |
| AC03 | Output đúng cấu trúc và thời điểm | Dữ liệu giả hợp lệ qua được model Pydantic; đồng hồ giả xác nhận searched_at tại lúc bắt đầu tra cứu; JSON dùng ISO 8601 UTC |
| AC04 | Không vượt số kết quả và không tìm bù | Nguồn có 5 kết quả, yêu cầu 3 thì trả tối đa 3; nguồn có 2 thì trả 2 và chỉ gọi API một lần |
| AC05 | Lọc hỏng, trùng và thiếu tiêu đề đúng | Trộn dữ liệu hợp lệ/hỏng/trùng; chỉ giữ kết quả hợp lệ, thứ tự nguồn và bản hợp lệ đầu tiên của URL trùng; thiếu title thành chuỗi rỗng |
| AC06 | Phân biệt không có kết quả với lỗi phản hồi | Danh sách rỗng trả thành công; danh sách toàn kết quả hỏng hoặc phản hồi sai cấu trúc báo lỗi dữ liệu |
| AC07 | Giới hạn content chính xác | Thử 2.999, 3.000 và 3.001 ký tự; trường hợp cuối giữ đúng 3.000 ký tự đầu; title và URL không đổi |
| AC08 | Xử lý cấu hình/quyền/quota đúng | Thiếu key: lỗi cấu hình và 0 lần gọi; lỗi xác thực, quyền, quota, tần suất từ dịch vụ: đúng loại lỗi và 1 lần gọi, không retry |
| AC09 | Retry đúng điều kiện và số lượt | Lỗi tạm thời rồi thành công: 2 lần thử; lỗi cả hai: 2 rồi báo lỗi; thành công ngay: 1; mỗi retry chờ 1 giây bằng cơ chế chờ giả |
| AC10 | Thực thi giới hạn thời gian | Kiểm tra timeout truyền xuống không quá 10 giây và không quá thời hạn còn lại; đồng hồ giả kiểm tra ngân sách tổng 22 giây; thêm dịch vụ giả phản hồi chậm để xác nhận thực sự ngừng chờ, cho phép sai số nhỏ do môi trường chạy |
| AC11 | Giữ phạm vi và bảo vệ bí mật | Theo dõi lời gọi: không gọi LLM/đọc thêm URL; dùng key giả dễ nhận diện và xác nhận key không xuất hiện trong output, lỗi hoặc log ứng dụng kể cả khi thất bại |

**Xác minh API thật:** sau khi test offline đạt, chạy một câu tìm kiếm thông thường qua Tavily với cấu hình hiện có. Xác nhận kết nối thành công, phản hồi được chuẩn hóa đúng, mở URL trả về để đối chiếu nội dung liên quan. Không yêu cầu kết quả giống fixture hoặc đủ đúng 3 kết quả. Lần chạy sử dụng quota; không tự kích hoạt dịch vụ trả phí.

**Điều kiện hoàn thành Task 09:** AC01–AC11 đạt và lần chạy Tavily thật thành công. Nếu chỉ test giả đạt, ghi rõ: “Đã kiểm tra logic offline, chưa xác minh kết nối Tavily thật”. Báo riêng kết quả offline và API thật; không coi việc viết SPEC là hoàn thành chức năng.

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

### 6.3. Task 11 — Vòng lặp agent

**Phương án A.** Thêm `answer_travel_question_multistep(client, question)` làm hàm riêng cho Task 11. Task 10 tiếp tục dùng `answer_travel_question(client, question)`. Dùng chung adapter Groq, Tavily và các hàm kiểm tra dữ liệu hiện có.

| Hạng mục | Yêu cầu |
| --- | --- |
| Goal | Sau khi đọc kết quả tìm kiếm, model có thể trả lời hoặc đặt truy vấn tiếp theo dựa trên thông tin vừa nhận. |
| Input | Groq client và câu hỏi du lịch dạng chuỗi. Báo lỗi cho giá trị sai kiểu, chuỗi rỗng hoặc toàn khoảng trắng trước khi gọi dịch vụ. |
| Output | Câu trả lời cuối dạng chuỗi có nội dung. Yêu cầu model dẫn URL từ kết quả tìm kiếm khi dùng dữ liệu web. |
| Edge cases | Trả lời ngay, kết quả tìm kiếm rỗng, tool call sai, kết quả sai cấu trúc, timeout, phản hồi cuối trống hoặc yêu cầu gọi tool khi hết lượt. |
| Performance constraints | Tối đa 2 lần gọi hàm tìm kiếm và 3 lượt Groq mỗi câu hỏi. Dừng ngay khi có câu trả lời. Dùng timeout hiện có của adapter. Retry HTTP nội bộ của Tavily theo chính sách của adapter. |

#### File cần chỉnh sửa

| File | Thay đổi |
| --- | --- |
| `SPEC.md` | Đặc tả Task 11 và tiêu chí nghiệm thu. |
| `src/travel_planner/workflow.py` | Thêm hàm nhiều bước. Dùng lại `send_groq_turn()`, `parse_search_tool_call()`, `search_travel_info()` và `serialize_search_result()`. |
| `tests/test_agent_loop.py` (mới) | Import hàm thật từ workflow và giả lập Groq, Tavily. Kiểm tra lịch sử message, số lượt gọi và lỗi trong cùng codebase. |
| `PLAN.md` | Ghi trạng thái và kết quả kiểm thử khi triển khai xong. |

#### Các bước triển khai

1. Chạy bộ test hiện có để lấy mốc hồi quy cho Task 10.
2. Viết test cho đầu vào sai và trường hợp Groq trả lời ngay. Sau khi xác nhận test thất bại, thêm hàm mới để các test đạt.
3. Viết test và triển khai luồng tìm một lần. Lưu yêu cầu gọi tool và kết quả vào lịch sử, ghép đúng `tool_call_id`.
4. Viết test và triển khai luồng tìm hai lần. Lượt Groq thứ hai nhận kết quả đầu trước khi tạo truy vấn tiếp theo. Lượt cuối nhận cả hai kết quả với `allow_tool=False`.
5. Viết test cho giới hạn, timeout, kết quả rỗng, dữ liệu sai và phản hồi cuối trống. Kiểm tra loại lỗi và số lượt gọi.
6. Chạy test riêng của Task 11 và toàn bộ suite từ cùng một checkout. Ghi kết quả thực tế vào `PLAN.md`. Đóng gói code, test và đặc tả Task 11 trong cùng một commit để dễ rollback.

#### Tiêu chí nghiệm thu

| ID | Kịch bản | Điều kiện đạt |
| --- | --- | --- |
| AC01 | Đầu vào sai | Báo lỗi trước mọi lượt gọi Groq hoặc Tavily. |
| AC02 | Trả lời ngay | Trả đúng nội dung với 1 lượt Groq và 0 lần tìm. |
| AC03 | Tìm một lần | 2 lượt Groq và 1 lần tìm. Lượt hai nhận đúng tool message và `tool_call_id`. |
| AC04 | Tìm hai lần | 3 lượt Groq và 2 lần tìm. Fixture tạo truy vấn thứ hai dựa trên kết quả đầu. Lượt cuối nhận đủ cả hai kết quả và tắt tool. |
| AC05 | Yêu cầu tool sau khi hết lượt | Báo lỗi và dừng ở 2 lần tìm, 3 lượt Groq. |
| AC06 | Kết quả rỗng hoặc dữ liệu sai | Gửi `results=[]` hợp lệ cho model. Chặn tool call sai và kết quả thiếu `results` tại bước kiểm tra tương ứng. |
| AC07 | Timeout hoặc câu trả lời cuối trống | Báo đúng loại lỗi theo quy ước workflow. Timeout ở lượt Groq sau tìm kiếm không kích hoạt lại lần tìm đã hoàn tất. |
| AC08 | Kiểm thử và hồi quy | Test Task 11 chạy offline, không cần API key thật. Toàn bộ test Task 10 và Task 11 đều đạt. |

```bash
python -m unittest discover -s tests -p "test_agent_loop.py" -v
python -m unittest discover -s tests -v
```

#### Kết quả triển khai và nghiệm thu Task 11 — 01/12/2026

- Đã triển khai `answer_travel_question_multistep()` theo phương án A. Hàm kiểm tra câu hỏi trước khi gọi dịch vụ và hỗ trợ trả lời trực tiếp, tìm một lần hoặc tìm hai lần. Mỗi kết quả Tavily được kiểm tra, chuyển thành JSON và thêm vào lịch sử cùng `tool_call_id` tương ứng. Lượt Groq thứ hai có thể dùng kết quả đầu để tìm tiếp. Sau hai lần tìm, lượt Groq thứ ba dùng `allow_tool=False` và báo lỗi nếu model vẫn yêu cầu tool.
- Đã bổ sung hai module tích hợp Groq và Tavily còn thiếu trong workspace Windows để chạy suite. Mốc trước Task 11 đạt 13/13 test. Bản Tavily trên Windows chưa được đối chiếu với bản WSL về retry và phân loại lỗi.
- Đã thêm `tests/test_agent_loop.py` theo TDD. Fixture xác nhận truy vấn thứ hai lấy tên bảo tàng từ kết quả đầu và lượt cuối nhận cả hai kết quả. Các ca lỗi kiểm tra loại lỗi và số lượt gọi khi đầu vào sai, dữ liệu tool sai, phản hồi cuối trống, timeout hoặc model cố tìm lần ba.
- Nghiệm thu từ cùng workspace Windows, Python 3.12.4 và `PYTHONPATH=src`. Suite Task 11 đạt **5/5**, toàn bộ suite đạt **18/18**, gồm 13 test hồi quy. Cả hai lệnh thoát với mã 0. Groq và Tavily được giả lập. Chi tiết lần chạy nằm trong `PLAN.md`.
- Commit Task 11 đang chờ đồng bộ vào repo Git trong WSL và chạy lại suite tại đó. Workspace Windows thiếu metadata Git, còn phiên Codex nhận `Wsl/E_ACCESSDENIED` khi truy cập WSL.

#### Hồi quy lỗi Groq `400 tool_use_failed`

- Demo API thật trên WSL gặp lỗi ở lượt chốt khi model sinh thêm yêu cầu gọi tool dù request gửi `tool_choice="none"`. API từ chối ngay tại `client.chat.completions.create()`. Tavily không chạy lần thứ ba.
- Adapter `send_groq_turn()` dùng chung cho Task 10 và Task 11. Khi `allow_tool=False`, request bỏ cả `tools` và `tool_choice`, giữ lịch sử tìm kiếm và thêm system message yêu cầu tổng hợp câu trả lời từ dữ liệu đã có. Các lượt được phép tìm vẫn dùng `tool_choice="auto"`.
- Test hồi quy Task 11 tái hiện lỗi 400 bằng mock ở mức `create()` trước khi sửa và đạt sau khi sửa. Test xác nhận lượt cuối nhận đủ hai kết quả cùng ID tương ứng và tổng số lượt gọi là 3 Groq, 2 Tavily. Test Task 10 cũng được cập nhật theo request mới.
- Kết quả mới nhất trên Windows với Groq và Tavily giả lập: **6/6 test Task 11 và 19/19 test toàn bộ đạt**. Bản sửa chưa được kiểm chứng với API Groq thật trên WSL.

### 6.4. Task 12 — Kiểm thử agent bằng tool giả

Task 12 bổ sung hai ca vào `tests/test_agent_loop.py` theo phương án A. Các ca chạy workflow thật với Groq và Tavily giả lập.

| Nhóm yêu cầu trong `PLAN.md` | Hành vi đã kiểm chứng |
| --- | --- |
| Trả lời trực tiếp | 1 lượt Groq, 0 lần gọi Tavily. |
| Tìm nhiều lượt | Tìm 1 hoặc 2 lần, giữ lịch sử và ghép đúng `tool_call_id`. |
| Tool lỗi | Ca mới mô phỏng timeout ở lần tìm thứ hai. Workflow truyền `TimeoutError` và dừng sau 2 lượt Groq, 2 lần gọi Tavily, tính cả lần timeout. Lần tìm đầu không bị gọi lại. |
| Tham số sai | Ca mới mô phỏng `max_results="3"` ở lượt hai. Workflow báo `ValueError` sau 2 lượt Groq và 1 lần gọi Tavily. |
| Hết lượt | Khi model vẫn yêu cầu tìm ở lượt cuối, workflow báo lỗi và dừng sau 3 lượt Groq, 2 lần gọi Tavily. |

#### Kết quả nghiệm thu ngày 02/12/2026

Chạy offline trên Windows với Python 3.12.4. Trong PowerShell, đặt `$env:PYTHONPATH = 'src'` tại thư mục gốc trước khi chạy.

| Lệnh | Số test đạt | Thời gian |
| --- | --- | --- |
| `python -B -m unittest discover -s tests -p test_agent_loop.py -v` | 8/8 | 0,009 giây |
| `python -B -m unittest discover -s tests` | 21/21 | 0,020 giây |

Cả hai lệnh thoát với mã 0. Mốc trước Task 12 là 19/19 test trong 0,027 giây.

### 6.5. Task 13 — Research theo phương án A

**Mục tiêu.** Thêm `research_trip(client, preferences: TravelPreferences, *, max_searches: int = 2) -> ResearchResult` để tìm chỗ ở, điểm tham quan và địa điểm ăn uống. Tái sử dụng dữ liệu chuyến đi hiện có gồm điểm đến, ngày, thời lượng, số khách, ngân sách và sở thích khi có. Đầu ra luôn có `stays`, `attractions`, `dining`. Mỗi ứng viên được giữ phải có tên và nguồn. Nhóm rỗng có lý do.

**Các bước triển khai**

1. Chạy test Task 10–12 và toàn bộ suite để lấy baseline. Ghi số lượt API, timeout, retry và hành vi kết thúc của luồng cũ.
2. Chỉ tách phần quản lý lượt, gọi tool và ghép lịch sử nếu làm được mà không thêm nhánh Research vào workflow cũ. Giữ prompt Research, xử lý nguồn và JSON trong module Research. Nếu cần, thêm `final_system_prompt` tùy chọn cho `send_groq_turn()` với mặc định giữ hành vi cũ và đưa tên model vào `TOOL_MODEL` mặc định `openai/gpt-oss-20b`. Kiểm tra test cũ trước khi thêm Research. Khi có refactor, để phần đó trong commit riêng để có thể hoàn tác Research độc lập.
3. Định nghĩa `PriceInfo`, schema ứng viên và `ResearchResult`. Lưu khu vực, nguồn, thời điểm tra cứu, giá hoặc khoảng giá, tiền tệ, đơn vị và điều kiện áp dụng nếu có. Với chỗ ở, lưu kỳ ở, số khách, loại phòng, sức chứa, số phòng trong báo giá và phí đã gồm hoặc chưa gồm nếu nguồn nêu.
4. Kiểm tra đầu vào và chỉ chấp nhận ngân sách tìm kiếm nguyên từ 0 đến 2. Với `max_searches=0`, Python trả ngay cả ba danh sách rỗng kèm lý do hết ngân sách, với **0 Groq và 0 Tavily**. Khi còn ngân sách, Groq dùng kết quả đầu để chọn truy vấn tiếp theo, ưu tiên nhóm còn thiếu. Giữ `max_results` mặc định 3, tối đa 5.
5. Gắn `source_id` vào từng kết quả Tavily trong tool message. Python lưu bảng tra cứu mã nguồn, URL, thời điểm và nội dung. Yêu cầu Groq trả JSON ngay ở lượt kết thúc, kể cả khi kết thúc sớm. Dùng system prompt, chấp nhận JSON thuần hoặc một Markdown fence bao trọn JSON, rồi kiểm tra bằng Pydantic. Python gắn URL và thời điểm từ bảng nguồn.
6. Kiểm tra giá và xử lý lỗi theo phạm vi. JSON hoặc cấu trúc gốc sai thì báo lỗi. Ứng viên thiếu tên hoặc mã nguồn sai bị loại riêng, kèm lý do. Ứng viên có nguồn nhưng thiếu căn cứ, tiền tệ hoặc đơn vị giá vẫn được giữ với giá `unverified`. Chỉ gắn `exact_trip_match` khi nguồn xác nhận **chính mức giá đó** cho đúng kỳ lưu trú và số khách hoặc cấu hình phòng tương ứng. Giá “từ” giữ `from_price`. Giá ước tính phải có căn cứ. Báo giá khác nhau giữ nguồn và điều kiện riêng. Khi thiếu nhóm, trả phần hợp lệ. Timeout, phản hồi tool sai và `tool_use_failed` dùng cơ chế báo lỗi hiện có.

**Hiệu năng.** Với ngân sách 1 hoặc 2, tối đa tương ứng 2 hoặc 3 lượt Groq và 1 hoặc 2 lượt Tavily. Không gọi thêm Groq để sửa JSON. Dùng mã nguồn ngắn và kiểm tra tại chỗ bằng Python. Đo riêng luồng cũ trước và sau trên cùng kịch bản, chốt ngưỡng hồi quy từ baseline và ghi p50/p95, token cùng số lượt API. Đo Research riêng.

**File triển khai.** `src/travel_planner/models.py` cung cấp đầu vào `TravelPreferences` trong repo WSL. Schema riêng của Research nằm trong `src/travel_planner/research_models.py`. Prompt nằm trong `src/travel_planner/prompts/research.py`. Entry point và kiểm tra nguồn nằm trong `src/travel_planner/agents/research.py`. Test nằm trong `tests/test_research.py`. Research tái sử dụng vòng lặp từ `workflow.py` và adapter từ `integrations/groq_tool_calling.py`.

**Tiêu chí nghiệm thu**

- **AC01.** Test Task 10–12 và toàn bộ suite pass. Chữ ký, kiểu trả về, cách báo lỗi, số lượt gọi và tham số API của caller cũ giữ đúng baseline.
- **AC02.** Fixture đủ dữ liệu trả ứng viên có nguồn cho cả ba nhóm. Fixture thiếu dữ liệu trả phần hợp lệ kèm lý do. Trên chuyến mẫu dùng API thật, ghi tỷ lệ chuyến có ít nhất một ứng viên có nguồn cho từng nhóm và tỷ lệ có đủ cả ba nhóm sau tối đa hai lượt Tavily.
- **AC03.** Test mã nguồn sai, trích dẫn sai, giá thiếu đơn vị, giá “từ”, báo giá sai ngày hoặc sai số khách và trường hợp nguồn xác nhận đúng giá cho chuyến đi.
- **AC04.** Test **0 Groq / 0 Tavily** khi ngân sách bằng 0, cùng các luồng **1/0**, **2/1**, **3/2**. Xác nhận tool bị tắt khi hết ngân sách.
- **AC05.** Phân biệt JSON lỗi, ứng viên lỗi, giá chưa xác minh, tìm kiếm rỗng, timeout và `tool_use_failed`.
- **AC06.** Luồng cũ đạt ngưỡng hồi quy đã chốt. Research có số liệu riêng và tuân thủ giới hạn lượt.
- **AC07.** Nếu có refactor vòng lặp, commit đó tự vượt qua test cũ. Phần Research có thể hoàn tác độc lập.


#### Baseline trước khi triển khai Task 13

Chạy trên workspace Windows với Python 3.12.4 và `PYTHONPATH=src`. Các lượt gọi trong test dùng mock.

| Lệnh | Kết quả | Thời gian test |
| --- | --- | --- |
| `python -B -m unittest discover -s tests -p test_tool_calling.py` | 13/13 | 0,014 s |
| `python -B -m unittest discover -s tests -p test_agent_loop.py` | 8/8 | 0,011 s |
| `python -B -m unittest discover -s tests -p "test*.py"` | 21/21 | 0,026 s |

| Luồng thành công | Groq | Tavily |
| --- | ---: | ---: |
| Trả lời trực tiếp, cả hai entry point | 1 | 0 |
| Dùng một lượt tìm kiếm, cả hai entry point | 2 | 1 |
| Dùng hai lượt tìm kiếm, chỉ luồng nhiều lượt | 3 | 2 |

- Groq nhận timeout 20 giây mỗi lần gọi. Tavily đặt timeout 10 giây tại `urlopen()`. Workflow và các adapter trong workspace không tự retry. Groq nhận client từ bên gọi, nên retry ở tầng SDK phụ thuộc cấu hình client. Các số trên là lượt gọi từ workflow.
- Luồng một lượt tắt tool sau lần tìm đầu. Luồng nhiều lượt tắt tool sau lần tìm thứ hai. Luồng trả về khi Groq gửi nội dung hợp lệ, không rỗng và không yêu cầu tool. Nếu Groq vẫn yêu cầu tool khi đã tắt, workflow báo lỗi trước khi gọi thêm Tavily. Phản hồi sai hoặc ngoại lệ API làm dừng luồng.
- Baseline này bao phủ toàn bộ test hiện có trong workspace Windows. WSL trả `E_ACCESSDENIED`. Chưa có số liệu p50/p95 hoặc token API thật.

#### Kết quả triển khai đến hết bước 6

| Thành phần | Hành vi đã triển khai |
| --- | --- |
| `workflow.py` | `run_search_loop()` quản lý ngân sách tìm kiếm, kiểm tra tool call, ghép yêu cầu và kết quả theo `tool_call_id`. `serialize_search_result()` kiểm tra payload Tavily trước khi đưa vào lịch sử. |
| `integrations/groq_tool_calling.py` | `send_groq_turn()` nhận `final_system_prompt` tùy chọn. Các lượt tìm dùng `tools` và `tool_choice="auto"`. Khi `allow_tool=False`, bản Windows bỏ cả hai tham số và chèn system prompt kết thúc trước lịch sử. Model hiện dùng là `openai/gpt-oss-20b`. |
| `research_models.py` | Định nghĩa `ResearchSource`, `PriceInfo`, schema cho ba nhóm ứng viên và `ResearchResult`. Schema chỗ ở có các trường tùy chọn cho ngày, khách, phòng và phí. Bước 6 kiểm chứng ngày và cấu hình phòng qua trích dẫn của từng báo giá. |
| `agents/research.py` | `research_trip()` chấp nhận ngân sách tìm kiếm nguyên từ 0 đến 2. Ngân sách 0 trả ngay ba nhóm rỗng kèm lý do. Với ngân sách lớn hơn 0, agent gọi vòng lặp dùng chung, gắn `source_id` cho từng kết quả và lưu bảng nguồn xuyên suốt các lượt tìm. |
| `prompts/research.py` | Yêu cầu Groq tìm ba nhóm, dùng kết quả đầu để ưu tiên nhóm thiếu và trả JSON. Mỗi báo giá có nguồn, trích dẫn, tiền tệ, đơn vị và điều kiện riêng. Prompt cuối đã được làm rõ sau lần chạy thật gặp lỗi 400. |
| `tests/test_research.py` | Kiểm tra ngân sách, lịch sử và số lượt gọi, JSON thuần hoặc có fence, nguồn, giá, kết quả một phần, tìm kiếm rỗng và lỗi dịch vụ. |

Ở bước 6, JSON sai hoặc thiếu một trong ba mảng gốc làm dừng Research bằng lỗi. Ứng viên thiếu tên hoặc có mã nguồn sai bị loại riêng, kèm lý do trong `rejected_candidates`. Python gắn URL và thời điểm tra cứu từ bảng nguồn Tavily. Nhóm thiếu dữ liệu có lý do trong `missing_reasons`.

Python đối chiếu báo giá với cả câu hoặc dòng trong nguồn, kiểm tra số tiền, tiền tệ và đơn vị. Ví dụ, để đánh dấu 120 EUR là `exact_trip_match` cho hai khách, đoạn trích phải gắn chính mức 120 EUR với kỳ nhận và trả phòng tương ứng và hai khách hoặc cấu hình phòng có số khách tương ứng. Giá “từ” giữ `from_price`. Giá ước tính phải có căn cứ. Báo giá thiếu bằng chứng hoặc có điều kiện không khớp vẫn có thể để lại ứng viên với trạng thái `unverified`. Các báo giá từ nhiều nguồn giữ điều kiện và nguồn riêng. Bộ kiểm chứng ngày hiện nhận mẫu ngày ISO `YYYY-MM-DD` trong một số mẫu câu tiếng Anh và tiếng Pháp. Báo giá ngoài mẫu có thể vẫn xuất hiện với `unverified`. Bước 6 dùng lại vòng lặp và adapter đã được chuẩn bị ở bước trước.

#### Nghiệm thu đã thực hiện

| Mốc | Kết quả |
| --- | --- |
| Windows trước Research | 21/21 test toàn bộ với API giả lập. |
| Windows trước bước 6 | 25/25 test toàn bộ với API giả lập. |
| Windows sau bước 6 | 8/8 test Research và 29/29 test toàn bộ với API giả lập. |
| Windows sau khi làm rõ prompt cuối | 29/29 test toàn bộ với API giả lập. |
| WSL sau khi chép đủ file và sửa import Python 3.10 | Người dùng xác nhận test Research chạy đạt. |
| WSL với Groq và Tavily thật | Có lượt trả `ResearchResult` hợp lệ, trong đó một lượt trả cả ba nhóm rỗng. Cũng có nhiều lượt gặp Groq `400 tool_use_failed`. Sau đó người dùng báo chạy thành công lại với script cũ, chưa thêm log `allow_tool` và chưa dùng bản thử tách riêng request cuối. |

Các lệnh offline chạy từ thư mục gốc repo WSL với môi trường ảo đã kích hoạt:

```bash
PYTHONPATH=src python -B -m unittest discover -s tests -p test_research.py -v
PYTHONPATH=src python -B -m unittest discover -s tests -v
```

#### Đồng bộ Windows sang WSL và lỗi chạy thử

Code bước 6 được làm tại `D:\Project Agent Travel Planner`. Repo chạy thật nằm tại `~/projects/travel-planner` trong Ubuntu WSL, nhìn thư mục Windows qua `/mnt/d/Project Agent Travel Planner`. Windows không có metadata Git, còn Codex nhận `Wsl/E_ACCESSDENIED` khi mở distro nên người dùng đồng bộ từ terminal WSL. Lần đầu chỉ chép ba file của bước 6, sau đó bổ sung các file phụ thuộc từ các bước trước.

| Lỗi hoặc dấu hiệu | Nguyên nhân và cách xử lý đã dùng |
| --- | --- |
| `cp: ... Not a directory` | Thư mục đích `src/travel_planner/agents/` chưa có trên WSL. Tạo `agents/`, `prompts/` và `tests/` bằng `mkdir -p`, rồi chép lại. Khi terminal hiện dấu `>` sau `&&`, Bash đang chờ lệnh kế tiếp. |
| `ModuleNotFoundError: travel_planner.research_models` | Ba file của bước 6 phụ thuộc `src/travel_planner/research_models.py` từ bước trước. Chép thêm file này qua WSL. |
| `ImportError: cannot import name 'Self' from 'typing'` | WSL dùng Python 3.10, còn file Windows dùng `typing.Self` có từ Python 3.11. Trên WSL đổi thành `from typing_extensions import Self`. Cần giữ chỉnh sửa tương thích này khi đồng bộ lại file. |
| `ImportError: cannot import name 'run_search_loop'` | WSL còn dùng `workflow.py` cũ. Sau khi kiểm tra diff của hai file, chép `workflow.py` có `run_search_loop()` và `serialize_search_result()` cùng `integrations/groq_tool_calling.py` hỗ trợ `final_system_prompt`. |
| `TypeError: search_travel_info() missing 1 required positional argument: 'api_key'` | Hàm Tavily ở bản WSL cần khóa truyền trực tiếp. Script demo kích hoạt `.venv`, nạp biến từ `.env` bằng `set -a; source .env; set +a`, kiểm tra sự hiện diện của hai khóa, rồi gọi Tavily với `api_key=os.environ["TAVILY_API_KEY"]`. Groq lấy `GROQ_API_KEY` từ môi trường. Chỉ log truy vấn và kết quả tra cứu. |
| Ba mảng rỗng, `No sourced candidates found.` và `rejected_candidates=[]` | Lần quan sát được có hai truy vấn đều về khách sạn, chưa phủ điểm tham quan và ăn uống. Log ban đầu chỉ có câu truy vấn, nên chưa biết Tavily trả gì hay Groq đã bỏ qua kết quả. Script chẩn đoán bổ sung số lượng, tiêu đề và URL kết quả Tavily, JSON thô từ Groq và JSON sau kiểm tra. Nhờ đó có thể xác định dữ liệu rỗng ở Tavily, ở Groq hay bị loại tại Python. |

#### Groq `400 tool_use_failed` và hướng xử lý khi Research có caller mới

Mã trong traceback là HTTP **400** (`groq.BadRequestError`), mã lỗi `tool_use_failed`, thông báo `Tool choice is none, but model called a tool`. `failed_generation` từng chứa yêu cầu `search_travel_info` cho bảo tàng ở trung tâm Paris và ở lần khác là nhà hàng ở Paris. Groq từ chối yêu cầu phát sinh đó trước khi workflow thực thi nó. Chữ `none` trong thông báo mô tả trạng thái mà Groq áp dụng. Adapter Windows hiện bỏ cả `tools` lẫn `tool_choice` ở lượt bị tắt tool.

Đã làm rõ `RESEARCH_FINAL_PROMPT` để nói hết ngân sách, cấm gọi tool, yêu cầu trả JSON từ dữ liệu đã có và cho phép mảng rỗng. Test offline đạt sau thay đổi, nhưng lỗi vẫn được báo lại trong demo, rồi cùng script cũ chạy được ở một lần sau. Vì vậy chưa xác nhận được nguyên nhân duy nhất hoặc hiệu quả ổn định của thay đổi prompt. Một giả thuyết từ code Windows là lượt cuối nhận prompt dừng tìm ở đầu, sau đó vẫn thấy prompt tìm ba nhóm ban đầu và lịch sử tool. Truy vấn trong lỗi phù hợp với việc model cố bổ sung nhóm còn thiếu. Traceback hiện có chưa ghi `allow_tool` hay hình dạng request WSL ngay trước lỗi.

Nếu lỗi tái diễn, nhất là khi task khác bắt đầu gọi Research:

1. **Xác định lượt lỗi.** Chạy lại vài lần với cùng đầu vào, model và ngân sách. Trong wrapper `log_groq_turn()` của script demo, thêm `print(f"[Groq] allow_tool={kwargs['allow_tool']}", flush=True)` trước lệnh gọi adapter. Ghi lượt, số lần Tavily, model, việc request có trường `tools` và `tool_choice` hay không, mã lỗi và tên tool đã sinh.
2. **Nếu lỗi ở `allow_tool=True`.** Kiểm tra adapter thực sự đang import trên WSL và request SDK thực tế. Lượt tìm phải gửi schema `search_travel_info` và `tool_choice="auto"`. Đối chiếu bản WSL với bản Windows trước khi sửa luồng.
3. **Nếu lỗi ở `allow_tool=False`.** So sánh bản hiện tại với script thử tách lượt tổng hợp đã soạn. Bản thử gửi một system prompt chỉ yêu cầu tổng hợp và một user message chứa dữ liệu chuyến đi cùng kết quả Tavily đã gắn `source_id`. Nó bỏ prompt tìm kiếm ban đầu và các message gọi tool cũ khỏi request cuối, nhưng giữ nội dung kết quả cần thiết để kiểm tra nguồn. Ghi tỷ lệ lỗi, tỷ lệ JSON hợp lệ và số nhóm có nguồn cho cả hai cách. Một lần API chạy được chỉ xác nhận lần đó.
4. **Nếu bản tách ổn định hơn, áp dụng trong Research.** Đặt việc chuẩn bị request cuối trong `agents/research.py`, dùng adapter hiện có. Thêm test cho request cuối chỉ chứa hướng dẫn tổng hợp và dữ liệu, giữ kết quả từ mọi lượt và `source_id`, tắt tool, trả được kết quả một phần và tuân thủ tối đa 3 lượt Groq và 2 lượt Tavily. Chạy lại toàn bộ suite để bảo vệ các luồng cũ.
5. **Đối với caller của Research.** Dùng `missing_reasons` khi Research trả kết quả hợp lệ nhưng thiếu nhóm. Xử lý riêng lỗi dịch vụ hoặc lỗi dữ liệu đầu ra để hiển thị đúng trạng thái, thay vì quy về không tìm thấy. Workflow hiện truyền lỗi ra caller và dừng trong ngân sách đã định.

Việc tách request cuối mới dừng ở script thử. Còn cần nghiệm thu API thật theo nhiều mẫu chuyến đi, ghi tỷ lệ phủ ba nhóm, p50/p95, token và số lượt gọi, chốt ngưỡng hồi quy và xác nhận lịch sử commit trong repo WSL trước khi đánh dấu hoàn tất toàn bộ tiêu chí Task 13.
