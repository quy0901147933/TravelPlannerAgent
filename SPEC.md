# SPEC — Travel Planner Agent

Ngày tổng hợp: **13/11/2026**. Mục đích: tra cứu thiết kế, môi trường và hành vi đã triển khai của hai chặng đầu.

Bàn giao Task 14 cập nhật ngày **06/12/2026**. Xem [trạng thái bàn giao mới nhất](#transport-task-14-handoff) để tiếp tục công việc và [lịch sử triển khai Transport Agent](#transport-task-14) để đối chiếu kết quả cũ.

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


<a name="transport-task-14"></a>

### 6.6. Task 14 — Transport Agent, bàn giao ngày 03/12/2026

Các mốc bên dưới giữ theo trình tự triển khai. [Bàn giao ngày 06/12/2026](#transport-task-14-handoff) mô tả luồng hiện tại và các việc còn mở.

**Quyết định đã chốt.** Dùng **Eurostar GTFS cho tàu** và **BlaBlaCar Bus GTFS cho xe khách** làm nguồn lịch liên thành cho MVP. Python sẽ tra lịch có cấu trúc theo ngày, chiều và thứ tự điểm dừng. Tuyến nghiệm thu đầu tiên là Bruxelles → Paris ngày 02/01/2027 và Paris → Bruxelles ngày 04/01/2027, cho hai người lớn. Việc đọc GTFS và xác nhận chuyến thực tế cho hai ngày này còn ở bước kế hoạch.

#### Nguồn dữ liệu và phạm vi

| Nguồn | Dùng cho MVP | Giới hạn |
|---|---|---|
| Eurostar GTFS | Ga, tuyến, giờ đi/đến dự kiến. Eurostar công bố lịch cho 90 ngày tới và cập nhật hằng ngày. | Chỉ bao phủ mạng Eurostar. Giờ theo lịch chưa xác nhận còn ghế hoặc giá. [Nguồn chính thức](https://transport.data.gouv.fr/datasets/eurostar-gtfs-plan-de-transport-et-temps-reel?locale=fr) |
| BlaBlaCar Bus GTFS | Điểm dừng, chuyến và lịch xe khách của BlaBlaCar Bus. | Feed đã khảo sát không có bảng giá. SIRI-Lite cung cấp dự báo đến và độ trễ gần giờ chạy, để sau MVP. [GTFS và SIRI-Lite](https://transport.data.gouv.fr/datasets/blablacar-bus-horaires-theoriques-et-temps-reel-du-reseau-europeen?locale=fr) |
| Tavily | Nguồn bổ sung cho giá tham khảo, thông tin tuyến và nội thành khi có bằng chứng. | Phải giữ nguồn, chiều, tiền tệ, đơn vị và điều kiện giá. Trường chưa đủ căn cứ giữ `unverified`. |

Ngày 03/12/2026, danh mục công bố kỳ lịch Eurostar từ 03/12/2026 đến 02/03/2027 (Licence Ouverte 2.0), BlaBlaCar Bus từ 03/12/2026 đến 06/01/2027 (ODbL và điều kiện sử dụng riêng). Cả hai kỳ lịch chứa ngày 02 và 04/01/2027. Vẫn phải tra từng chiều trong bản feed tương ứng mới biết có chuyến nào chạy. [Eurostar](https://transport.data.gouv.fr/datasets/eurostar-gtfs-plan-de-transport-et-temps-reel?locale=fr) · [BlaBlaCar Bus](https://transport.data.gouv.fr/datasets/blablacar-bus-horaires-theoriques-et-temps-reel-du-reseau-europeen?locale=fr)

Hai feed chỉ phục vụ hai mạng liên thành trên. Độ phủ các tuyến tới Lyon và Strasbourg, các hãng khác và vận tải nội thành cần đánh giá riêng. Báo giá cho đúng chuyến, đúng ngày và số người cần nguồn bán vé phù hợp. Omio Meta Search là ứng viên khảo sát sau; quyền truy cập, phí và điều kiện đối tác cho dự án sinh viên chưa xác nhận. MVP cung cấp liên kết để khách tự kiểm tra vé. Ưu tiên chi phí 0 USD, khoản dự phòng 20 USD chỉ dùng khi được duyệt. [Phạm vi và ngân sách MVP](PLAN.md)

#### Luồng Task 14 đã có trước GTFS

- Entry point `find_transport(client, preferences, *, max_searches=2)` trong `src/travel_planner/agents/transport.py` trả `TransportResult` gồm `outbound`, `inbound`, `local`, lý do thiếu, lỗi tìm kiếm và lý do loại ứng viên. Schema ở `src/travel_planner/transport_models.py`; prompt và JSON Schema ở `src/travel_planner/prompts/transport.py`.
- Python điều phối tối đa hai lượt Tavily tuần tự. Truy vấn liên thành hiện dùng mẫu `{origin} {destination} round-trip return ticket train bus` với tối đa 5 nguồn; truy vấn nội thành tối đa 3 nguồn. Ngân sách 1 ưu tiên liên thành; ngân sách 0 bỏ qua cả Tavily và Groq. Mỗi nguồn có `source_id`, URL, thời điểm và đoạn trích. Adapter WSL nhận API key tường minh và có retry HTTP nội bộ.
- Khi có nguồn, Transport gọi Groq tối đa một lần, tắt tool và dùng `json_schema` với `strict: true`. Python xác minh riêng ứng viên, giá và thời lượng. Checker nhận một số alias ga như Bruxelles-Midi và Paris-Bercy, phân biệt chiều, đối chiếu câu trích hoặc khối metric liên tiếp cùng mục chuyến. Ví dụ, 4 giờ 05 phút thành 245 phút; giá 25–35 USD thiếu đơn vị vẫn chưa xác minh. Test ở `tests/test_transport.py`.

**Cách truy ngược từ kết quả về nguồn.** Truy vấn liên thành hiện bỏ ngày, truy vấn nội thành có điểm đến, khoảng ngày và số người lớn. Python gửi một gói gồm thông tin chuyến và danh sách nguồn có `source_id` duy nhất qua cả hai truy vấn, `url`, `searched_at`, `title`, `content`. Ngày, giá, đơn vị và hãng có thể xuất hiện trong văn bản. Checker đối chiếu câu trích với `content`.

| Quan sát ở lần chạy | Cách đọc kết quả |
|---|---|
| Tavily trả rỗng hoặc lỗi một truy vấn | Giữ nguồn dùng được từ truy vấn kia. Xem `search_errors` để biết lỗi adapter và `missing_reasons` để biết nhóm thiếu. Nếu cả hai không có nguồn dùng được, bỏ qua Groq. |
| Groq trả ba mảng hợp lệ, ví dụ `inbound=[]` | Chiều về đã rỗng **trước** checker. So đoạn trích Tavily với đầu ra thô để biết nguồn thiếu hay Groq bỏ sót. JSON sai cấu trúc, timeout hoặc HTTP 400 là lỗi của lượt gọi/xử lý và được trả về caller. Transport chỉ thử lại một lần khi gặp `json_validate_failed`; lỗi khác không thử lại. |
| Groq trả ứng viên nhưng kết quả sau lọc rỗng | Tra `rejected_candidates` theo nhóm và số thứ tự. Checker ghi lý do như `unknown source_id`, `mode not found in quote`, `reverse route found in quote` hoặc câu trích không khớp. Nếu chỉ giá hay thời lượng thiếu bằng chứng, ứng viên vẫn được giữ và trường tương ứng là `unverified`. |

**Quy tắc giá.** “Bruxelles → Paris từ 29 EUR/người” chỉ hỗ trợ `from_price` cho chiều đi. Khoảng giá có đơn vị rõ ràng có thể là `estimated`. Với checker hiện tại, `exact_trip_match` cần một báo giá đơn lẻ cho tuyến liên thành trên một dòng, có ngày dạng ISO và số người lớn khớp theo mẫu checker nhận diện. Giữ đơn vị gốc khi tính tổng, ví dụ 70 EUR/người × 2 = 140 EUR, còn giá cho cả nhóm chỉ tính một lần. Giá khứ hồi chưa tách chặng phải giữ đúng phạm vi. Trong ảnh Eurostar, cả ô 39 EUR ngày 04/01 cũng nằm dưới tiêu đề Brussels → Paris. Báo giá chiều **Paris → Bruxelles** cho hai người vẫn còn thiếu.

#### Bằng chứng thực nghiệm và việc còn mở

- Viết hai chiều trong cùng query từng chỉ trả nguồn cho chiều đứng trước. Query trung tính thêm “train bus” đã tìm được nguồn cho cả hai chiều tại Paris, nhưng không bảo đảm lặp lại được hay có giá đúng ngày. Các đoạn trích có thể trộn hai chiều, tách dòng hoặc dính giá với giờ.
- Trang đặt vé Eurostar trong ảnh người dùng hiển thị chuyến ngày 02/01, 07:13–08:35, 70 EUR/người lớn, tương ứng 140 EUR cho hai người tại thời điểm xem. Đây là quan sát trên trình duyệt. Tavily Search giới hạn vào Eurostar chỉ tìm được các trang thông tin chung; Extract nâng cao trên URL đặt vé báo `Failed to fetch url`. Nguyên nhân cụ thể chưa được xác định. Không dùng ảnh hay giá khởi điểm chung làm báo giá tự động.
- Live đã gặp Groq HTTP 400 `json_validate_failed` và HTTP 429. Sau khi bật strict schema, một lượt vẫn gặp 400; một lượt khác trả 2 ứng viên đi, 0 về và 2 nội thành, checker khi đó giữ 1 nội thành. Các thay đổi checker tên ga và nhiều dòng sau đó đã qua fixture, chưa đo lại độ phủ live. Giả thuyết model bỏ sót vì context dài chưa được chứng minh.
- Baseline WSL trước Task 14 tại `6552ba5`: 161 test pass và một lỗi import có sẵn ở `test_api.py` khi thiếu `GROQ_API_KEY`. Mốc offline gần nhất sau sửa checker: 19/19 test Transport, 180/180 toàn bộ suite offline. Ngày 03/12/2026 đã chạy lại 8 module offline trên WSL, **180/180 pass**. Có thể tái lập từ thư mục gốc của repo bằng lệnh sau. `test_api.py` là phép thử API riêng.

```bash
env -u GROQ_API_KEY -u TAVILY_API_KEY PYTHONPATH=src:tests .venv/bin/python -B -m unittest -q \
  test_agent_loop test_generate_itinerary test_models test_research \
  test_search_models test_tavily_search test_tool_calling test_transport
```

#### Bắt đầu phiên triển khai GTFS

1. Mở repo WSL `/home/quy/projects/travel-planner`, kiểm tra Git và đọc `rule.md`. Kiểm tra phiên bản feed, khoảng ngày hiệu lực, giấy phép và ghi nguồn/thời điểm tải. Dùng một bản feed cho nhiều lượt tra để tránh tải lại theo từng yêu cầu.
2. Làm fixture nhỏ cho hai chiều. Tra dịch vụ hoạt động đúng ngày qua `calendar.txt` và/hoặc `calendar_dates.txt`, kể cả ngày bổ sung/hủy. Ghép `trips.txt`, `routes.txt`, `stops.txt` và `stop_times.txt`; với chuyến trực tiếp, điểm lên phải đứng trước điểm xuống trên cùng `trip_id`. Kiểm tra hai ngày mẫu nằm trong feed đang dùng. Phân biệt ngoài kỳ lịch, thiếu điểm dừng và không tìm thấy chuyến.
3. Đưa kết quả vào `outbound` và `inbound` từ Python, kèm hãng, ga/bến, ngày, giờ theo lịch, thời lượng và nguồn. Đối chiếu schema hiện tại để bổ sung trường cần thiết tương thích với caller cũ. Để giá chưa xác minh nếu thiếu nguồn giá; một giờ chạy theo lịch cũng chưa đủ để kết luận còn hai chỗ. Phần nội thành tiếp tục xử lý riêng. `TransportCandidate` hiện chưa có trường riêng cho hãng, `trip_id`, điểm dừng hay giờ khởi hành/đến. Đề xuất giữ trường lịch tùy chọn để dữ liệu cũ vẫn đọc được. Mỗi chuyến cần truy về đúng feed, phiên bản hoặc thời điểm tải, `trip_id`, ngày dịch vụ và hai `stop_id`. Giữ nguồn giá riêng nếu giá đến từ Tavily hoặc hãng.
4. Chạy test offline và kiểm tra mẫu thật trên cả hai feed. Ghi số chuyến mỗi chiều, độ phủ lịch/giá/thời lượng, số lượt Tavily/Groq thực tế và p50/p95 khi đủ mẫu. Nếu chẩn đoán Groq/checker, lưu cùng bộ nguồn và JSON trả về để phát lại offline. Trước khi mở rộng, đối chiếu trên Paris, Lyon và Strasbourg. Giữ lại thông tin phiên bản feed khi so các lần chạy.

#### Nghiệm thu và rollback

- **Fixture GTFS.** Với từng hãng, kiểm tra hai chiều độc lập, ngày thường và ngày thêm/hủy trong `calendar_dates.txt`. Thử điểm dừng sai thứ tự, điểm cấm đón/trả và chuyến qua nửa đêm. Ví dụ, `24:15:00` của ngày dịch vụ 03/01 là 00:15 ngày 04/01 theo múi giờ lịch của hãng. Khi lọc theo ngày lên xe của khách, phải tính được trường hợp này. Khi một feed lỗi, ghi rõ hãng nào chưa tra được và giữ các chuyến hợp lệ từ feed kia. [Đặc tả GTFS Schedule](https://gtfs.org/documentation/schedule/reference/)
- **Ngân sách và tương thích.** Giữ chữ ký, đầu ra, cấu hình tool và số lượt gọi của các workflow cũ. Trần Transport là 2 Tavily + 1 Groq ở tầng workflow. Tách số request HTTP thực tế do adapter retry và thời gian tải/cập nhật GTFS khỏi số lượt tra cache. `max_searches=0` hiện trả ba nhóm rỗng. Trước khi nối GTFS, cần chốt ở đâu caller có thể tra lịch đã tải khi ngân sách web bằng 0 và thêm test cho cả hai hành vi.
- **Đo độ phủ và độ trễ.** Dùng cùng đầu vào, số lần chạy và ngân sách trên Paris, Lyon, Strasbourg. Mỗi nhóm ghi số ứng viên Groq trả, số còn sau lọc, lý do loại và số chuyến tìm được trực tiếp từ GTFS. Với mỗi trường lịch, giá và thời lượng, tính tỷ lệ bằng số lượt có ít nhất một kết quả có căn cứ chia cho tổng số lượt thử. Tách giá tham khảo và giá đúng chuyến. Báo riêng lỗi, lượt trả thành công nhưng rỗng, token, số lần gọi và p50/p95 kèm cỡ mẫu của các lượt thành công. Khi so phương án 1 và 2, giữ cùng ngân sách tìm kiếm. Một lượt Paris hoặc thời gian chạy test mock chưa đủ để kết luận hiệu năng.
- **Rollback ở Task 16.** Task 15 định nghĩa `TripState`. Theo kế hoạch, commit A nối Supervisor với Research. Commit B thêm lời gọi Transport, ghi kết quả vào state và tính lượt Tavily của Transport vào giới hạn **6 lượt tìm chung**. Nếu tích hợp gây lỗi, revert riêng B, chạy lại test của Supervisor với Research và test Transport độc lập. [Kế hoạch các task](PLAN.md)

#### Bàn giao 7 bước triển khai GTFS và ghép giá

| Bước | Trạng thái | Kết quả |
|---|---|---|
| 1. Chuẩn bị feed | Đã xong | Tải và kiểm tra hai ZIP Eurostar và BlaBlaCar Bus, đồng bộ vào `data/gtfs/` trên WSL. README ghi nguồn, kỳ lịch, SHA-256 và cách cập nhật. |
| 2. Cập nhật schema | Đã xong | `transport_models.py` lưu lịch và nguồn GTFS, giá khớp trên từng chuyến, giá tham khảo theo chiều và lỗi theo hãng. Giá chưa xác minh có trạng thái `unverified`. |
| 3. Viết bộ tra lịch | Đã xong | `gtfs.py` tra chuyến trực tiếp theo ngày và chiều. Bộ tra xét ngoại lệ lịch chạy, thứ tự ga/bến, quyền đón trả và chuyến qua nửa đêm. `test_gtfs.py` kiểm tra bằng fixture. |
| 4. Nối vào Transport | Đã xong | `find_transport()` tạo `outbound` và `inbound` từ GTFS trước. `max_searches=0` vẫn có lịch từ ZIP và gọi 0 Tavily, 0 Groq. Lỗi một feed vẫn giữ lịch từ feed còn lại. |
| 5. Nối Tavily/Groq và ghép giá | Đã xong phần triển khai | Tối đa một lượt Tavily tìm giá liên thành, thêm một lượt nội thành nếu ngân sách là 2 và tối đa một lượt Groq trích xuất khi có nguồn. Python đối chiếu báo giá theo chiều và chỉ gắn giá vào phương án GTFS xác định được duy nhất. Lỗi web vẫn trả lịch. |
| 6. Kiểm thử luồng kết hợp | Đã xong | 24/24 test GTFS và Transport đạt. Toàn bộ 185/185 test offline trên WSL đạt. Đã kiểm tra ngân sách 0/1/2, giá cùng số hiệu khác hãng, giá sai chiều, lỗi web và nguồn lịch/giá sau khi đọc lại JSON. |
| 7. Nghiệm thu với dữ liệu thật | GTFS đạt, web chưa đạt | Đã chạy hai ZIP thật và luồng Tavily/Groq thật. Đang khoanh vùng HTTP 400 `json_validate_failed`. Kết quả và giới hạn ở hai mục dưới. |

#### Nghiệm thu GTFS và luồng web ngày 05/12/2026

Ca chính dùng hai người lớn, Bruxelles → Paris ngày **02/01/2027**, Paris → Bruxelles ngày **04/01/2027**. Dùng hai ZIP tải ngày 04/12/2026 có SHA-256 trong [README](README.md#feed-gtfs-cho-task-14). Đã đối chiếu hash trước khi chạy.

| Hãng | Đi, số chuyến / số cặp ga bến | Về, số chuyến / số cặp ga bến |
|---|---:|---:|
| Eurostar | 21 / 21 | 30 / 30 |
| BlaBlaCar Bus | 26 / 33 | 18 / 23 |

Đếm chuyến theo hãng, `trip_id` và ngày dịch vụ. Cả 54 phương án đi và 53 phương án về có giờ và thời lượng. Phiên `max_searches=0` chạy với socket bị chặn, không có lỗi feed. Kết quả GTFS giữ nguyên qua cả ba phiên dưới đây.

| Phiên | Lượt SDK Tavily / Groq | Groq trước checker, đi / về / nội thành | Sau checker, giá tham khảo / giá đúng chuyến / nội thành | Thời gian toàn luồng |
|---|---:|---|---|---:|
| Live 1, nguồn đầy đủ | 2 / 1 | HTTP 400 `json_validate_failed` | 0 / 0 / 0 | 7,684 s |
| Live 2, lặp cùng truy vấn | 2 / 1 | HTTP 400 `json_validate_failed`, `failed_generation` rỗng | 0 / 0 / 0 | 3,763 s |
| Replay web, nguồn rút gọn | 0 / 1 | 1 / 0 / 3 | 0 / 0 / 0 | 2,714 s |

- **Tavily.** Hai lượt live trả cùng một bộ 5 nguồn liên thành và 3 nguồn nội thành, cùng thứ tự và nội dung. Truy vấn đã chứa hai ngày và hai chiều, nhưng cả năm đoạn liên thành nghiêng về chiều đi. Hai đoạn nhắc đến chiều về bằng mục điều hướng, chưa cung cấp báo giá chiều về. Không thấy báo giá liên thành xác nhận một trong hai ngày yêu cầu.
- **Groq.** Hai lượt đầy đủ cùng lỗi 400, dù dùng `json_schema` với `strict: true`. Không quan sát thấy 429 trong ba lượt. Lượt rút gọn dùng lại 8 nguồn của live 2, cùng model `openai/gpt-oss-20b`, schema và prompt. Chỉ bỏ dòng trống và một số dòng tiện ích, giảm phần `content` từ 8.203 xuống 7.439 ký tự. Lượt này trả JSON hợp lệ, dùng 4.199 prompt token và 1.535 completion token. Một lượt thành công chưa đủ để quy lỗi 400 cho độ dài đầu vào. Mẫu còn quá nhỏ để báo p50/p95. Thời gian replay không bao gồm tra Tavily thật.
- **Python checker.** Ở lượt replay, giá chiều đi 17,13 GBP nằm trong đoạn ghép nhiều dòng, thiếu cặp địa danh theo mẫu và thiếu đơn vị giá ghi rõ trong nguồn. Groq tự điền `per_ticket`. Ba ứng viên nội thành lấy từ bài giá năm 2026, đều thiếu Paris trong câu trích và cắt ngắn câu nguồn. Phát lại payload Tavily và JSON Groq từ bản chụp với socket bị chặn cho kết quả giống hệt, gồm lý do loại và các chuyến GTFS.

**Kết quả nghiệm thu.** Lịch GTFS đạt trên ca Bruxelles–Paris. Luồng web đã được chạy end-to-end nhưng chưa đạt về độ ổn định Groq và độ phủ giá/nội thành. Chưa nghiệm thu Lyon và Strasbourg. Bản chụp nguồn, request và phản hồi của các lần chạy được lưu cục bộ để phát lại.

#### Bước 7 đang xử lý — HTTP 400 `json_validate_failed`

Giả thuyết đang kiểm tra là nội dung đầu vào từ Tavily có thể ảnh hưởng đến lỗi 400. Bản rút gọn giữ nguyên 8 nguồn, thứ tự nguồn, model và schema, chỉ bỏ dòng trống và một số dòng tiện ích. Đã phát lại đúng hai request đã lưu, mỗi bản một lần, dùng cùng prompt và **0 lượt Tavily**.

| Request phát lại | Ký tự nội dung nguồn | Kết quả Groq trước checker |
|---|---:|---|
| Đầy đủ | 8.203 | JSON hợp lệ, 4 ứng viên chiều đi, 0 chiều về, 1 nội thành. Dùng 4.522 prompt token. |
| Rút gọn | 7.439 | HTTP 429 `rate_limit_exceeded`, không có đầu ra để chấm. |

Bản đầy đủ từng lỗi 400 nhưng cùng request đã chạy được ở lần phát lại. Bản rút gọn từng chạy được khi nghiệm thu, sau đó bị 429 ở lần phát lại. **Chưa xác định được nguyên nhân gốc của 400 và chưa xác nhận rút gọn giúp giảm lỗi.** Lỗi 429 là giới hạn sử dụng API. Task 13 từng gặp mã khác là HTTP 400 `tool_use_failed`. Số ứng viên của lần phát lại chỉ phản ánh đầu ra Groq, vì lần thử này dừng trước Python checker.

#### Kết luận và sửa lỗi HTTP 400 `json_validate_failed`

- **Đánh giá nguyên nhân.** Cùng một request đầy đủ (8.203 ký tự) lúc bị 400, lúc phát lại chạy được; bản rút gọn cũng có lần chạy được, có lần bị 429. Vì vậy độ dài hay dòng trống của nguồn Tavily **không phải nguyên nhân đã chứng minh**. Hướng giải thích phù hợp nhất với dữ liệu là lỗi ngẫu nhiên khi Groq kiểm tra đầu ra của `openai/gpt-oss-20b` ở chế độ `strict` (tài liệu và báo cáo công khai nêu hiện tượng tương tự, thường chạy lại là qua). `failed_generation` rỗng nên không biết model sinh gì. Đây là giả thuyết, chưa đo live.
- **Thay đổi.** (1) Mỗi nguồn được rút gọn trước khi gửi: bỏ dòng trống và khoảng trắng hai đầu dòng, giữ mọi dòng có nội dung; checker đối chiếu trên đúng văn bản đã gửi. (2) Request đặt `temperature=0`, `reasoning_effort="low"`, `max_completion_tokens=4096` để giảm biến thiên và chi phí suy luận. (3) Chỉ khi lỗi có mã `json_validate_failed` mới gọi lại đúng một lần; timeout, 429 và JSON sai không thử lại. (4) `search_errors["groq"]` ghi cả mã lỗi, ví dụ `BadRequestError: json_validate_failed`.
- **Kiểm thử.** Thêm 3 test offline (thử lại một lần thành công, lặp lại thì ghi mã lỗi và giữ GTFS, tham số request và nguồn rút gọn). Suite offline 8 module trên WSL hiện chạy **182/182 pass**.
- **Kiểm chứng live sau khi sửa (05/12/2026).** Chạy 6 lượt `find_transport` với ca Bruxelles–Paris (ngày 02 và 04/01/2027, 2 người lớn, `max_searches=2`). Cả 6 lượt đều thành công ngay lần gọi Groq đầu tiên (0,8–9,5 s), `search_errors` rỗng, giữ đủ 54/53 chuyến GTFS, không gặp lỗi 400 hay 429 nào. Vì không gặp 400, nhánh retry 1 lần và nhánh dừng khi lỗi vẫn chỉ mới kiểm chứng qua test offline. Ghi nhận thêm: `reference_prices` và `local` đều trống ở cả 6 lượt (vấn đề độ phủ nguồn/checker, chưa điều tra).

#### Tách tìm kiếm Tavily theo chiều và trả giá tham khảo (05/12/2026)

- `find_transport()` dùng `max_searches=0` cho GTFS, `1` để tìm giá chiều đi và `2` để tìm giá cả hai chiều. Mỗi lượt Tavily lấy tối đa 3 nguồn cho một chiều, một ngày và số người lớn đã chọn. Không tìm nội thành. Groq nhận nguồn có nhãn chiều và trả hai mảng bằng chứng. Nếu tìm một chiều thất bại, vẫn trả lịch và giá tìm được của chiều còn lại.
- Checker chỉ gắn giá vào chuyến khi nguồn xác định được đúng chiều, ngày, hãng, giờ khởi hành hoặc mã chuyến và đối tượng áp dụng giá. Chỉ ghi tổng cho nhóm khi nguồn xác nhận giá đó cho đúng số người lớn. Các mức “giá từ” ghi rõ tuyến được lưu ở `reference_prices`, kể cả khi Groq bỏ sót. Nếu nguồn không ghi đơn vị, giữ `unspecified`. Khi có giá, kết quả cung cấp `price_notice` (“Giá tham khảo, có thể thay đổi.”) và `price.source.url` để lớp hiển thị dẫn người dùng đến nguồn.
- Kiểm chứng lần cuối với cùng ca Bruxelles–Paris, 2 người lớn, đi 02/01/2027 và về 04/01/2027. Hai lượt Tavily và một lượt Groq hoàn thành không có lỗi. Bản chụp Tavily, JSON Groq và kết quả Python được lưu trong WSL tại `/tmp/tavily-two-directions-r64at9ya.json`.

| Chiều | Trang đúng chiều (theo tiêu đề và tuyến trang) | Giá tuyến được giữ | Chuyến GTFS có báo giá khớp / tổng phương án |
|---|---:|---|---:|
| Bruxelles → Paris | 3/3 | Từ 8 € ([Omio](https://www.omio.ie/buses/brussels/paris)) | 0 / 54 |
| Paris → Bruxelles | 3/3 | Từ 8,99 € ([BlaBlaCar](https://www.fr.blablacar.be/bus/routes/paris-5/bruxelles-4)) | 0 / 53 |

Hai lượt live trước dùng truy vấn chung đều có 5 đoạn trích nghiêng về chiều đi. Luồng mới tìm được trang bán vé riêng cho cả hai chiều và giữ một giá tham khảo mỗi chiều. Groq lần này đề xuất 3 trích dẫn mỗi chiều, checker loại cả 6 vì bằng chứng không đủ, chẳng hạn câu trích thiếu cặp thành phố hoặc ghép thông tin từ các đoạn rời nhau. Hai giá tham khảo trong bảng được đọc trực tiếp từ đoạn trích có cặp thành phố và mức giá khởi điểm. Cả 107 phương án GTFS giữ giá `unverified`. Bộ kiểm thử offline trên WSL đạt 189/189. Độ phủ live của các tuyến khác chưa được đo.

#### Nghiệm thu giá vé nội thành offline (06/12/2026)

Chạy `find_transport(max_searches=0)` với model `TravelPreferences`, file `data/local_tariffs.json` đã kiểm tra ngày 05/12/2026 và hai ZIP GTFS thật. Xuất phát từ Bruxelles. Chặn kết nối socket và phân giải DNS, kiểm tra không có lời gọi Tavily hoặc Groq. Qua cả 8 ca, kết quả khớp phép tính tay và giữ nguyên sau khi xuất rồi đọc lại JSON.

| Ca thử | Phép tính tay và kết quả |
|---|---|
| Paris, 06–07/12/2026, 1 người, 5 lượt métro mỗi ngày | 2 Navigo Jour × 12,30 € + 2 € phí thẻ = **26,60 €** |
| Paris, 06–12/12/2026, 1 người, 5 lượt métro mỗi ngày | 1 Navigo Jour cho Chủ nhật + 1 Navigo Semaine từ thứ Hai + phí hai loại thẻ theo cấu hình = 12,30 € + 32,40 € + 7 € = **51,70 €** |
| Paris, 06–07/12/2026, 2 người, chưa có số lượt | 8 vé métro × 2,55 € + 4 € phí thẻ = **24,40 €**, trạng thái `estimated` và nêu giả định |
| Lyon, 06/12/2026, 1 người, 1 lượt vùng 1–2 | Vé lượt 2,10 € + 0,20 € phí thẻ = **2,30 €** |
| Lyon, 06/12/2026, 1 lượt vùng 3 | `unavailable`, tổng tiền để trống vì bảng giá chỉ có vùng 1–2 |
| Strasbourg, 06/12/2026, 4 lượt tram, 2 người | 2 vé 24H SOLO × (4,60 € + 0,20 €) = **9,60 €** |
| Strasbourg, cùng 4 lượt tram, 3 người | 1 vé 24H TRIO dùng chung, 10,20 € + 0,20 € = **10,40 €** |
| Paris, 02–04/01/2027, 2 người | `unavailable`, tổng tiền để trống vì bảng chưa có biểu phí xác nhận cho 2027. GTFS vẫn trả **54 phương án đi và 53 phương án về** |

Bảng kê vé có đường dẫn nguồn. Với Lyon và Strasbourg, GTFS báo thiếu ánh xạ ga/bến ở cả hai feed. Kết quả giá nội thành vẫn khớp ca tính tay. Thời gian đo một lần mỗi ca là khoảng **0,23–0,60 giây cho toàn bộ `find_transport()`**, gồm đọc GTFS, nên chưa có số đo riêng cho hàm tính vé.

<a name="transport-task-14-handoff"></a>

#### Bàn giao Task 14 ngày 06/12/2026

##### Giao diện Transport hiện tại

- Entry point là [`find_transport(client, preferences, *, max_searches=2, local_rides=None)`](src/travel_planner/agents/transport.py). Hàm tra lịch liên thành từ GTFS và tính vé nội thành ở **thành phố đến** từ bảng giá cục bộ. Hai phần dùng chung thông tin chuyến đi. Giờ liên thành từ GTFS hiện chưa được dùng để suy ra các lượt đi nội thành.
- [`TransportResult`](src/travel_planner/transport_models.py) giữ lịch tại `outbound` và `inbound`, giá tuyến tại `reference_prices`, ghi chú hiển thị tại `price_notice` và kết quả vé nội thành tại `local_fare`. Trường `local` là danh sách ứng viên cũ. Kết quả tính tiền nội thành mới đọc từ `local_fare`.
- [`data/local_tariffs.json`](data/local_tariffs.json) có 15 loại vé người lớn cho Paris, Lyon vùng 1–2 và Strasbourg trong Eurométropole. [`estimate_local_fares()`](src/travel_planner/agents/local_fares.py) so sánh các lựa chọn đã có trong bảng. Kết quả gồm `status`, `total_cents` cho cả nhóm, `support_fee_cents`, danh sách vé và URL, cùng giả định hoặc lý do thiếu biểu phí. `total_cents` đã gồm `support_fee_cents`. Hàm dùng phí mua thẻ vật lý lần đầu theo cấu hình.
- Khi truyền `local_rides`, mỗi lượt cần vé có thời điểm, phương tiện và vùng. Đây là lượt đã xét quy tắc chuyển tuyến. Danh sách rỗng trả chi phí 0. Nếu bỏ qua `local_rides`, mặc định 2 lượt/người/ngày và trả `estimated` kèm giả định. Vùng hoặc ngày chưa có biểu phí phù hợp trả `unavailable` với `total_cents=null`. Theo bản dữ liệu nghiệm thu, giá Paris 2027 mới ghi trạng thái đề xuất. Cần xác minh công bố chính thức trước khi đưa giá 2027 vào bảng áp dụng. Lyon vùng 3 để sau khi có chặng cần vùng đó.
- `max_searches=0` vẫn thực hiện cả hai phép tra cục bộ và bỏ qua Tavily/Groq. Với `1`, Tavily tìm giá chiều đi. Với `2`, thêm truy vấn chiều về. Tavily hiện dùng tìm kiếm mở để tham khảo giá liên thành. PRIM chưa tích hợp. Nếu làm tìm đường nội thành Paris sau này, Research cung cấp địa chỉ hoặc tọa độ, Planner chọn thứ tự và giờ, Transport dùng PRIM để tra chặng. Phép tính vé vẫn dựa vào bảng giá và các lượt cần vé.

##### Thử nghiệm lọc website chính hãng

Một lần chạy live ca Bruxelles–Paris ngày 02 và 04/01/2027 cho 2 người, với **2 truy vấn Tavily Basic và 1 lượt Groq**, chỉ giới hạn tên miền trong lần thử vào `eurostar.com`, `blablacar.fr` và `blablacar.be`. Kết quả có 6 mục đều từ BlaBlaCar. Chiều đi có 3 mục đúng chiều, trong đó có 1 trang lặp. Chiều về có 2 mục đúng chiều và 1 mục ngược chiều. Groq trích câu giá thấp nhất 8,99 € nhưng câu trích thiếu tuyến. Checker loại cả 6 trích dẫn. Đoạn nguồn thiếu giá gắn với ngày và giờ của chuyến.

So với tìm kiếm mở, số giá tuyến giữ được giảm từ **1 mỗi chiều xuống 0**, còn giá khớp chuyến vẫn **0/54 đi, 0/53 về**. Bộ lọc chỉ áp dụng trong phép thử. Luồng mặc định tiếp tục tìm kiếm mở. Bản ghi phép thử nằm ở `/tmp/tavily-official-domains-n36ope_u.json` trên WSL, cùng bản đối chứng ở mục trên. Đây là các file tạm. Kiểm tra usage trong lần thử ghi **71/1.000 credit** trước và sau, và **0 credit tính phí ngoài gói**. Hai lượt Basic dự kiến dùng 2 credit nhưng bộ đếm trong lần đo chưa ghi nhận mức tăng.

Chưa có ca nào trong các bản ghi trên cho thấy một báo giá đủ căn cứ đã bị checker loại nhầm. Nếu gặp ca như vậy, đối chiếu đoạn Tavily, JSON Groq và lý do loại, sau đó phát lại offline để xác định chỗ cần sửa. Các lượt kiểm chứng sau thay đổi Groq chưa gặp lại 400 hoặc 429. Giới hạn sử dụng của nhà cung cấp vẫn có thể gây 429.

<a name="transport-task-14-gtfs-acceptance"></a>

##### Nghiệm thu GTFS cho sáu chiều MVP ngày 06/12/2026

Tra lịch offline bằng hai ZIP cục bộ trong WSL. Phiên bản nghiệm thu được nhận diện bằng SHA-256:

| File | SHA-256 |
|---|---|
| `blablacar-bus.zip` | `12938cae1ac2658e4dbbc9e5dafd1512ef73126f59d7d9ac35b9ce81e76f18ac` |
| `eurostar.zip` | `68586e8117434dc80f7e7777ec5dfe80c60a090c17031b18ade70287e55bafdc` |

**Phạm vi bến.** BlaBlaCar Bus ánh xạ Lyon Gerland (`XYL`) và Strasbourg L’Étoile (`XER`). Giữ nguyên ánh xạ Paris và Bruxelles. Trong kỳ kiểm tra, các bến Paris có chuyến với Lyon là Bercy (`XPB`), CDG (`CDG`), Orly (`ORY`), Massy (`MSY`) và Porte Maillot (`PPM`). Với Strasbourg, các bến có chuyến là Bercy và CDG. Sân bay Lyon (`LYS`) và Givors (`XGS`) thêm lựa chọn bến trên các chuyến đã có qua Gerland. ZIP Eurostar không có bến Lyon hoặc Strasbourg. Eurostar tiếp tục phục vụ Bruxelles–Paris theo ánh xạ hiện có.

**Ma trận BlaBlaCar Bus.** Quét 35 ngày từ 03/12/2026 đến 06/01/2027. Mỗi ô ngày ghi số `trip_id` duy nhất / số phương án lên–xuống. Ngày tính theo giờ lên xe tại Pháp, kể cả chuyến có giờ GTFS sau 24:00. Chỉ đếm hai bến trên cùng chuyến theo đúng thứ tự, với quyền đón/trả hợp lệ và dịch vụ có chạy sau khi áp dụng `calendar_dates.txt`.

| Chiều | 08/12 | 12/12 | 13/12 | Ngày có chuyến | Chuyến mẫu, ngày lên xe |
|---|---:|---:|---:|---:|---|
| Paris → Lyon | 2 / 4 | 6 / 9 | 6 / 9 | 34/35 | `2198569647`, 08/12, Bercy → Gerland |
| Lyon → Paris | 3 / 6 | 6 / 9 | 6 / 9 | 34/35 | `7745493899`, 08/12, Gerland → Orly |
| Paris → Strasbourg | 0 / 0 | 3 / 4 | 3 / 4 | 29/35 | `4837446290`, 12/12, Bercy → L’Étoile |
| Strasbourg → Paris | 1 / 2 | 3 / 4 | 3 / 4 | 33/35 | `4976295700`, 08/12, L’Étoile → Bercy |
| Lyon → Strasbourg | 1 / 1 | 1 / 1 | 1 / 1 | 23/35 | `4192617508`, 08/12, Gerland → L’Étoile |
| Strasbourg → Lyon | 0 / 0 | 0 / 0 | 1 / 1 | 22/35 | `3102295406`, 13/12, L’Étoile → Gerland |

Cả sáu chiều có chuyến trực tiếp trong kỳ quét. Các ô `0 / 0` là ngày trong kỳ lịch mà feed không có chuyến trực tiếp hợp lệ cho cặp bến đã chọn. Tra cứu phân biệt trường hợp này với ngoài kỳ lịch và thiếu ánh xạ.

**Kiểm tra qua `find_transport(max_searches=0)`.** Sáu ca MVP khớp ma trận ngày đi và tính vé theo thành phố đến. Các ca 12–13/12 có số phương án đi/về lần lượt là 9/9 cho mỗi chiều Paris–Lyon, 4/4 cho mỗi chiều Paris–Strasbourg và 1/1 cho Lyon → Strasbourg. Ca Strasbourg → Lyon ngày 13–14/12 trả 1/0 vì ngày 14/12 không có chuyến trực tiếp Lyon → Strasbourg trong phạm vi bến đã chọn.

| Ca hồi quy Bruxelles → Paris → Bruxelles | Phương án đi/về | Vé nội thành Paris |
|---|---:|---|
| 06–07/12/2026 | 60/55 | 26,60 € gồm phí thẻ, một người và năm lượt métro mỗi ngày |
| 02–04/01/2027 | 54/53 | `unavailable`, tổng tiền `null` vì bảng giá cục bộ chưa có mức giá 2027 áp dụng được |

**Kết quả WSL.** Nhóm GTFS, Transport và vé nội thành đạt **37/37**. Toàn bộ 12 module unittest offline đạt **216/216**, gồm cả `test_state` hiện diện trong checkout. Lần discovery ban đầu phát hiện `tests/test_api.py` là script kiểm tra Groq thật, nên lượt offline bỏ riêng script này. Các kết nối socket bị chặn và ghi nhận **0 lần thử kết nối**. Các ca Transport không gọi Tavily/Groq.

##### Đề xuất phạm vi tuyến trước nghiệm thu

Đề xuất tập trung MVP vào **Paris, Lyon và Strasbourg** làm cả điểm đi lẫn điểm đến. Ba thành phố tạo thành **3 cặp tuyến, 6 chiều**. Giữ Bruxelles → Paris → Bruxelles làm tuyến đã nghiệm thu và ca hồi quy. Với hành trình này, bảng giá nội thành vẫn dùng Paris. Chỉ cần thêm biểu phí Bruxelles khi mở cho khách chọn Bruxelles làm điểm đến. Phạm vi mới đang ở mức đề xuất, chưa đổi đầu vào hoặc cấu hình GTFS trong code.

| Tuyến | Bằng chứng hiện có | Việc còn lại |
|---|---|---|
| Bruxelles ↔ Paris | Đã chạy qua `find_transport()` với hai feed thật. Ca tháng 1 có 54/53 phương án GTFS đi/về. | Giữ làm ca hồi quy. |
| Paris ↔ Lyon, Paris ↔ Strasbourg, Lyon ↔ Strasbourg | ZIP BlaBlaCar Bus có bến ở cả ba thành phố. Bến Lyon có Gerland `XYL`, Saint-Exupéry `LYS` và Givors `XGS`. Strasbourg có L’Étoile `XER`. ZIP Eurostar đã kiểm tra chưa thấy Lyon hoặc Strasbourg trong `stop_times.txt`. | Kiểm tra cả 6 chiều trong lịch bus trước khi cam kết độ phủ. Chọn phạm vi bến, kiểm tra ngày chạy, thứ tự điểm dừng và quyền đón/trả trước khi thêm ánh xạ. |
| Bruxelles ↔ Lyon và Bruxelles ↔ Strasbourg | Đã thấy bến xuất hiện theo cả hai thứ tự trên cùng chuyến trong ZIP bus. Việc kiểm tra này chưa lọc ngày dịch vụ hoặc quyền đón/trả. | Để sau nhóm tuyến chính. |

1. **Kiểm tra offline trước.** Lập ma trận sáu chiều giữa Paris, Lyon và Strasbourg trên ngày mẫu nằm trong kỳ lịch. Ghi hãng, bến và số chuyến trực tiếp hợp lệ cho từng chiều. Bổ sung ánh xạ trong [`gtfs.py`](src/travel_planner/agents/gtfs.py) dựa trên kết quả, rồi phân biệt thiếu ánh xạ, ngoài kỳ lịch và không có chuyến phù hợp.
2. **Kiểm tra hồi quy.** Chạy lại Bruxelles ↔ Paris và giá nội thành. Mốc đã chạy trên WSL là **198/198 test offline đạt**, cùng **8/8 ca nghiệm thu nội thành** ở trên. Chạy từ thư mục gốc repo WSL:

   ```bash
   PYTHONPATH=src:tests .venv/bin/python -m unittest \
     test_agent_loop test_generate_itinerary test_gtfs test_models test_research \
     test_search_models test_tavily_search test_tool_calling test_transport test_local_fares
   ```

3. **Đo live sau khi kiểm tra GTFS.** Bắt đầu với 3 hành trình khứ hồi, một hành trình cho mỗi cặp tuyến chính. Dự kiến **6 truy vấn Tavily Basic, 6 credit** nếu không retry. Kiểm tra quota trước/sau và đếm lượt Groq thực tế. Với từng chiều, ghi số nguồn đúng chiều, giá tuyến có link, giá khớp chuyến, lỗi và độ trễ. Lưu đầu ra Tavily/Groq để phát lại offline. Mẫu đầu dùng để đo độ phủ, chưa đủ để kết luận p95. Đợt live này chưa chạy.

##### Phối hợp với Task 15–18

**Workspace chung.** Antigravity đã xác nhận đọc được `src/travel_planner/transport_models.py` tại `/home/quy/projects/travel-planner` trong WSL, gồm trường `TransportResult.local_fare: LocalFareEstimate | None = None`. Hai bên có thể làm ngay trong checkout này.

**Mốc Git chung cho Task 15.** Dùng commit `d5028264893af6a793bf275753ed89bdaf369ab5` (`d502826`) trong repo WSL. Commit chỉ gồm [model Transport](src/travel_planner/transport_models.py) và [test model](tests/test_transport_models.py). `research_models.py` đã có trong commit Task 13 và được kế thừa nguyên vẹn. Mốc này đủ để import và kiểm thử schema, còn luồng xử lý Transport thuộc phần triển khai Task 14 trong workspace.

`LocalFareEstimate` và `LocalFarePurchase` vẫn là dataclass. Model yêu cầu `unavailable` có tổng `None`; `calculated` và `estimated` có tổng theo cent là số nguyên không âm. JSON lưu `purchases` và `source_urls` dưới dạng mảng, khi đọc lại khôi phục thành tuple. Bộ kiểm thử offline trên WSL đạt **201/201**, gồm ba test model mới. Chạy riêng bằng `PYTHONPATH=src:tests .venv/bin/python -m unittest test_transport_models`.

- **Codex – Task 14:** phụ trách `find_transport()`, `TransportResult`, GTFS, giá liên thành và vé nội thành. Trao đổi với Antigravity trước khi đổi tên, kiểu, đơn vị hoặc ý nghĩa của trường mà Task 15 sử dụng.
- **Antigravity – Task 15:** định nghĩa `TripState` và test trong file của Task 15. Import `TransportResult` từ `travel_planner.transport_models` để khai báo trường đề xuất `transport: TransportResult | None = None`. Task 16 mới nối Supervisor với `find_transport()`; Task 18 mới cộng tổng chi phí chuyến đi. [Kế hoạch các task](PLAN.md)

| Trạng thái cần giữ khi đọc/ghi JSON của TripState | Ý nghĩa |
|---|---|
| `state.transport is None` | Chưa chạy Transport. |
| Có `TransportResult`, `local_fare is None` | Kết quả chưa có trường tính vé nội thành, ví dụ JSON cũ. |
| `local_fare.status == "unavailable"` | Đã tính nhưng thiếu dữ liệu. Giữ `total_cents=None` và `reason`. |
| `local_fare.status == "estimated"` | Giữ tổng tiền và `assumption` để người dùng biết căn cứ ước tính. |
| `local_fare.status == "calculated"`, `total_cents == 0` | Giá thực sự bằng 0, ví dụ đã truyền danh sách lượt đi rỗng. |

**Kiểm thử bàn giao.** Codex dự kiến xuất ba fixture JSON từ `find_transport(max_searches=0)` tại `tests/fixtures/transport/{priced,unavailable,zero}.json`. Ba fixture bàn giao này chưa được tạo. Task 15 có thể dùng dữ liệu mẫu trong test để kiểm tra xuất/đọc lại `TripState` ngay, giữ các nguồn, giả định và lý do thiếu. `local_fare.total_cents` là tổng theo cent EUR cho cả nhóm, đã gồm phí thẻ. Với liên thành, `PriceInfo.amount` là `Decimal` theo `currency` và `unit` của nguồn, ví dụ `8.99 EUR per_person`. Giữ riêng giá tuyến trong `reference_prices` và trạng thái giá từng chuyến trong `outbound`/`inbound`.

<a id="tripstate-task-15"></a>
### 6.7. Task 15 — TripState, bàn giao ngày 06/12/2026

- **Mốc nền:** triển khai trên commit schema chung `d502826` mà không sửa `research_models.py`, `transport_models.py` hay code agent của Task 13–14.
- **Commit Task 15:** `d1b9b09cf9db0e23ccbd9ab9da62bdc385f76925` (`d1b9b09`), chỉ chạm 3 file (`src/travel_planner/models.py`, `src/travel_planner/state.py`, `tests/test_state.py`).
- **File triển khai:**
  - [`src/travel_planner/state.py`](src/travel_planner/state.py): định nghĩa `TripState`, `StateUpdate` (cùng `ConfigDict(extra="forbid")`), `TripState.from_saved_json()` và hàm thuần `apply_update(state, update) -> TripState`.
  - [`src/travel_planner/models.py`](src/travel_planner/models.py): cập nhật `TravelPreferences.validate_departure_day` đọc `ValidationInfo.context` (`allow_past_departure=True`). Tạo mới `TravelPreferences` hoặc gọi `TripState.model_validate_json()` mặc định vẫn chặn ngày đi quá khứ; gọi `TripState.from_saved_json()` cho phép khôi phục state đã lưu từ ngày trước trong khi giữ nguyên toàn bộ ràng buộc khác.
  - [`tests/test_state.py`](tests/test_state.py): 15 unit test offline dùng dữ liệu mẫu nội bộ (nhường đường dẫn `tests/fixtures/transport/` cho Codex).
- **Quy ước cập nhật và bảo toàn trạng thái:**
  - `apply_update()` không sửa `state`/`update` tại chỗ, cộng dồn `searches_used += searches_used_delta` (`ge=0`; trần 6 lượt do Supervisor ở Task 16 kiểm soát), gộp `errors` theo key đã strip khoảng trắng và chỉ ghi đè `research`/`transport` khi trường tương ứng trong `update` khác `None`.
  - Xuất/đọc lại qua cả JSON (`model_dump_json` / `model_validate_json` / `from_saved_json`) và `dict` (`model_dump(mode="json")` / `model_validate`) giữ nguyên: `transport is None` (chưa chạy), `local_fare is None` (kết quả cũ), `unavailable` (`total_cents=None` + `reason`), `estimated` (`total_cents`, `support_fee_cents`, `assumption`), `calculated` (`0` và `> 0`), kiểu `tuple` của `purchases`/`source_urls`, kiểu `Decimal` của `PriceInfo.amount`, `UnverifiedTransportPrice` và `reference_prices`.
- **Kiểm chứng trên WSL:**
  - Chạy riêng không cần API key:
    ```bash
    GROQ_API_KEY= TAVILY_API_KEY= PYTHONPATH=src:tests .venv/bin/python -m unittest test_models test_transport_models test_state -v
    ```
    Kết quả: **64/64 pass** (`test_state`: **15/15**).
  - Toàn bộ 12 module offline:
    ```bash
    PYTHONPATH=src:tests .venv/bin/python -m unittest \
      test_agent_loop test_generate_itinerary test_gtfs test_models test_research \
      test_search_models test_tavily_search test_tool_calling test_transport \
      test_local_fares test_transport_models test_state
    ```
    Kết quả: **216/216 pass**.

## Browser Agent — kiểm tra B01–B02

Thử trên Ubuntu 22.04 WSL và Chromium 143 có cửa sổ vào 21–22/12/2026 theo giờ Việt Nam. Mỗi lần mở lại dùng một BrowserContext riêng tư mới, không mang cookie, storage hay trạng thái tab trước đó. Điều khiển biểu mẫu qua giao diện website. Luồng kiểm tra dừng trước đặt chỗ và thanh toán.

| Ca | Tab tra cứu | Phiên riêng tư mới | Kết luận |
| --- | --- | --- | --- |
| [BlaBlaCar Bus Bruxelles → Paris](https://www.blablacar.fr/bus/routes/bruxelles-1/paris-2), mục tiêu 23/12/2026, 2 người lớn | Trang tuyến hiển thị Bruxelles → Paris. Bộ chọn khách ban đầu bị vô hiệu hóa. Khi bộ chọn đã bật, khung xác minh CAPTCHA chặn tương tác với lịch. | Mở riêng URL một thẻ BlaBlaCar Bus từ danh sách mặc định, mã 50326, ngày 22/12/2026, Bruxelles Midi → Paris Bercy. Hai phiên sạch trả HTTP 403 trên `/trip`. | Trang tuyến giữ hai thành phố. Chưa xác minh được link của ca 23/12 cho 2 người lớn hoặc liệu tab cũ giữ đủ trạng thái. HTTP 403 không đủ căn cứ kết luận URL mất dữ liệu hay chuyến hết chỗ. B01 còn mở cho ca bus. |
| [ibis Paris Gare de Lyon Ledru Rollin](https://all.accor.com/hotel/1937/index.en.shtml), 23–25/12/2026, 2 người lớn, 1 phòng | Chọn ngày và khách trong biểu mẫu, bấm See rates. Trang kết quả hiển thị đúng khách sạn, hai ngày, 2 đêm, 2 người và 1 phòng. | URL tạo từ biểu mẫu và bản đã bỏ tham số token đều hiển thị đúng các giá trị trên sau khi tải xong. URL giới thiệu khách sạn chỉ xác nhận đúng cơ sở. | Link kết quả giữ được cơ sở, ngày và số khách ở lần thử này. [Bản URL đã thử sau khi bỏ token](https://all.accor.com/booking/en/accor/hotel/1937?dateIn=2026-12-23&nights=2&compositions=2&stayplus=false&snu=false&accessibleRooms=false&hideWDR=false&productCode=null&hideHotelDetails=true). |

**B02 đạt trên trang mẫu.** Playwright 1.57.0 được khóa trong `requirements.txt`. Ba test có cửa sổ đạt, gồm mở trang rồi dừng, chuyển quyền, đóng phiên, kiểm tra URL ngoài phạm vi và dọn phiên khi tải lỗi. Ca chuyển quyền xác nhận Controller từ chối thao tác agent và bài test vẫn điền 2 người lớn, bấm tìm trên đúng tab. Hồi quy headless đạt 219 test offline, loại `test_api.py` dành cho gọi API thật. WSL của lần chạy nạp libnspr4, libnss3 và libasound2 từ thư mục cache người dùng. B02 hiện giới hạn ở fixture loopback. Thực thi Observe/Policy trên cùng Controller sẽ được kiểm tra khi tích hợp.

**B03–B04 kiểm thử độc lập trên worktree Antigravity.** Mốc xuất phát `4445bcb`, branch `antigravity/browser-observe-policy`. Codex chạy lại 16/16 test riêng và 232/232 test offline trên worktree đó. Bộ test gồm Observe qua Chromium với trang mẫu, lọc dữ liệu và policy từ chối yêu cầu ngoài phạm vi. Harness loopback xác nhận đích bị cấm không nhận request từ luồng redirect thử nghiệm. Sáu file mới nằm ở worktree Antigravity. Khi tích hợp, dùng `observe_page()` để lấy observation và bản đồ target nội bộ, `evaluate_action()` để kiểm tra thao tác, và `preflight_navigate_with_policy()` để kiểm tra từng hop trước khi fetch. Cần xác minh lại toàn bộ chuỗi này trong Controller trước khi nghiệm thu Chặng 1.

### Tích hợp B02–B04 trên main

Đã merge phần Observe và Policy sau review. Các sửa đổi gồm từ chối URL lỗi hoặc đích thanh toán, nhận diện nút gắn với form ngoài cây DOM, đọc trạng thái ARIA của checkbox, lọc dữ liệu thường gặp trong nội dung observation và bỏ nhãn, giá trị, URL khỏi log. Controller kiểm tra tab, URL thật, snapshot và phần tử ở thời điểm thao tác. Trang tự điều hướng ngoài luồng Controller bị chặn và agent mất quyền thao tác. Controller hiện chỉ nhận fixture HTTP trên loopback với đúng cổng và đường dẫn cấu hình.

Tám test mở Chromium có cửa sổ đạt, gồm ba test vòng đời Controller và năm test tích hợp. Ca tích hợp xác nhận đọc đúng hai giá, đổi từ 1 lên 2 người lớn, bấm tìm và bàn giao. Các ca từ chối bao gồm sai tab, snapshot cũ hoặc DOM đã đổi, nút thanh toán, link ngoài phạm vi và trang tự điều hướng. Chuỗi HTTP 302 nội bộ hợp lệ hiển thị đúng URL cuối. Ở ca đích chuyển hướng bị từ chối, máy chủ đích nhận 0 request. Hồi quy headless đạt 243/243 test offline, loại script API thật `test_api.py`. `pip check` đạt.

B01 vẫn mở ở ca BlaBlaCar. Kết quả khách sạn đã xác minh trong phiên riêng tư theo bảng trên. Chặng 1 chưa đủ điều kiện chuyển B05 theo PLAN.md.

## Browser Agent — kiểm tra B05–B08

- **B05** Dùng Groq JSON mode và kiểm tra loại thao tác cùng ID bằng Pydantic. Model nhận trạng thái đã lọc và chỉ chọn thao tác trong tập được Python cấp. Giá trị nhập do Python cố định theo yêu cầu. Test từ chối phần tử lạ, sai kiểu, hành động ngoài danh sách, trường dư và khóa JSON trùng.
- **B06** Sau mỗi thao tác, Controller quan sát lại. Nút tìm chỉ được đề xuất khi các trường khớp yêu cầu. Test đã giữ trang ở 1 khách sau khi điền 2 và xác nhận vòng lặp dừng trước tìm kiếm. Có test cho trạng thái lặp, hết bước và phản hồi model về sau timeout. Ca Groq thật dùng fixture đã đặt trước ngày đi, kết thúc verified với 2 bước và 2 lượt Groq. Website thật không được gửi vào Groq.
- **B07** Antigravity tạo handoff.py và 5 test độc lập trên worktree riêng từ 6e1ed63. Codex review, đưa hai file vào main và nối Controller. Khi phát hiện CAPTCHA, đăng nhập, 2FA hay trường nhạy cảm, vòng lặp khóa thao tác trước khi gọi model và trả thông báo cùng ảnh PNG của thẻ tóm tắt. Ảnh sinh trong trang riêng từ thông báo cố định, không chứa DOM của nhà cung cấp. Caller giữ tab mở và chỉ gọi return_control sau khi người dùng trả quyền. Khi phát hiện thanh toán, phiên agent kết thúc và từ chối trả quyền. Chưa có UI Streamlit cho nút trả quyền.
- **B08** Codex tra BlaBlaCar Bus trên Edge ngày 22/12/2026 theo giờ Việt Nam, một lượt cho mỗi chiều với 2 người lớn. Chỉ mở một chi tiết mỗi chiều, đối chiếu bằng mắt với thẻ giá và bàn giao hai tab. Bộ đọc trong repo chỉ đọc trang kết quả đã mở và ghép giá theo thẻ. Logic lấy thẻ đã chạy trên DOM thật ở chiều về, đọc 10 thẻ của đợt hiển thị đầu. Giữ kết quả phù hợp và bỏ chuyến đi Anvers hoặc thẻ có nhiều chặng ở mốc này. Test mẫu kiểm tra riêng trạng thái hết chuyến, hết chỗ và lỗi đọc. Cả hai lượt thật đều có kết quả. Controller dùng cho vòng lặp Groq vẫn giới hạn ở fixture loopback, và hai lượt thật dùng Edge có giám sát. Chưa kiểm chứng Groq điều khiển website thật.

| Chiều và ngày | Chuyến chi tiết đã đối chiếu | Tổng hiển thị cho 2 người |
| --- | --- | --- |
| Bruxelles → Paris, 27/12/2026 | BlaBlaCar Bus 50326, Gare du Midi 06:40 → Bercy-Seine 10:30 | 39,98 EUR |
| Paris → Bruxelles, 29/12/2026 | BlaBlaCar Bus 1466, Bercy-Seine 09:30 → Gare du Midi 13:30 | 49,98 EUR |

Giá là số website hiển thị lúc tra. Hồi quy offline 260 test đạt, loại script gọi API thật test_api.py. Kiểm tra Groq thật ghi riêng ở B06.

## Browser Agent — kiểm tra B09–B11

- **B09** Lưu workflow BlaBlaCar Bus v1 vào data/browser_workflows/blablacar_bus.v1.json từ luồng công khai đã đối chiếu ở B08. JSON ghi thứ tự mở trang tìm kiếm, đọc các thẻ bus và kiểm tra yêu cầu. Workflow nhận điểm đi, điểm đến, ngày và số người lớn ở lúc chạy. Phần đọc giá giữ giá cả nhóm theo từng thẻ. Quyền mạng và selector thực thi vẫn được khóa bằng Python. File JSON loại dữ liệu phiên và thông tin định danh hành khách.
- **B10 offline đạt** Replay Python + Playwright điền tuyến Bruxelles → Lyon, ngày tương lai và 2 người lớn. Test kiểm tra kết quả trang mẫu mang đúng tuyến, ngày và nhóm khách mới. Nếu dữ liệu kết quả vẫn là tuyến cũ, Replay báo lỗi xác minh. Cả đường chạy fixture và đường chạy website thật đều dùng 0 Groq và 0 Tavily.
- **B10 live còn mở** Lượt Playwright có cửa sổ từ WSL tra Bruxelles → Lyon ngày 07/01/2027 cho 2 người lớn. BlaBlaCar trả HTTP 403 và Replay dừng. Chưa xác minh được kết quả của tuyến này trên website thật. Mã HTTP này không đủ để kết luận về lịch chạy hay số chỗ.
- **B11** Antigravity viết và test bộ kiểm tra JSON đề xuất nhãn trong worktree riêng. Codex tích hợp với Controller. Đổi “Người lớn” thành “Số người lớn” trên trang mẫu làm v1 dừng trước tra cứu. Một lượt Groq thật đề xuất nhãn đã được Python xác nhận thuộc đúng ô. v2 chạy lại thành công trên trang đổi nhãn và trang cũ, rồi mới được lưu bên cạnh v1. Test từ chối nhãn ngoài quyền, lỗi hồi quy và ca trống kết quả không đổi điều khiển. Khi sửa thất bại, bản cũ vẫn nguyên và phiên được bàn giao.

Hồi quy WSL đạt **270/270 test offline** trước khi lưu v2. Test API thủ công không nằm trong số này.

**B10 đối chiếu bổ sung trên Edge.** Đã tải đủ 14 thẻ Bruxelles → Lyon ngày 07/01/2027, tất cả là BUSFOR. Khi đổi sang Paris → Bruxelles ngày 30/12/2026 cho 2 người lớn, URL cùng workflow mở đúng bộ lọc và trả thẻ OUIBUS 52119, Paris Porte Maillot 06:30 → Bruxelles Midi 10:25, giá hiển thị 99,98 EUR cho nhóm. Lượt Edge dùng 0 Groq và 0 Tavily. Lần này xác minh kết quả live qua Edge, còn Python Playwright được kiểm chứng trên fixture.

## Browser Agent — kiểm tra Chặng 4

- **B12.** `validation.py` trả kết quả riêng cho danh tính và ngày, số khách, giá, phí và tình trạng chỗ. Báo giá giữ số tiền Decimal, tiền tệ, đơn vị, URL và giờ tra. Các mục còn thiếu giữ trạng thái `unverified`. Ca BlaBlaCar 52119 ngày 30/12/2026 khớp trên Edge với tổng 99,98 EUR cho hai người. Phần chi tiết hiển thị hai mức 49,99 EUR. Trạng thái phí và số chỗ vẫn `unverified`.
- **B13.** Antigravity viết `reopen.py` trong worktree `travel-planner-antigravity` từ `6e1ed63`. Codex review và nối `link_verification.py` trên main. Mỗi phép thử mở link dùng BrowserContext mới. Ca fixture kiểm tra khi link khôi phục đúng, khi chỉ tab cũ giữ số khách, khi phải chọn lại, khi tab cũ đổi số khách hoặc đã đóng, và khi link mở trang chung. Logic phân loại phòng được test riêng.
- **B14.** Tra Eurostar Bruxelles-Midi ↔ Paris Gare du Nord trên Edge. Cặp tàu Standard 9300 (07/01/2027, 06:03–07:35) và 9311 (09/01/2027, 07:55–09:17) hiển thị tổng 188 EUR cho 2 người lớn gồm 70 EUR chiều đi và 118 EUR chiều về. Tab mới cùng hồ sơ Edge giữ bộ lọc nhưng mở lại ở màn hình lượt đi. Tab gốc còn giữ cả hai lựa chọn. URL tìm kiếm mang nhãn Tra cứu. `eurostar.py` dựng URL tra cứu và đọc thẻ Standard từ trang mở sẵn. Đã đối chiếu selector trên DOM live hai chiều, kiểm thử module Python trên fixture và chạy hồi quy BlaBlaCar riêng. Lượt Eurostar dùng 0 Groq, 0 Tavily.
- **B15.** Adapter Accor lấy URL khách sạn từ `StayCandidate`, kiểm tra BrowserPolicy và dựng URL không có token. Đã tra thật trên Edge cho ibis Paris Gare de Lyon Ledru Rollin 12th, mã 1937. Phòng Standard giường đôi còn đặt được cho 2 người lớn, 1 phòng, 2 đêm ở cả hai kỳ. Giá công khai trong chi tiết phòng là 263,11 EUR (07–09/01/2027) và 341,41 EUR (14–16/01/2027). Accor ghi đã gồm thuế và phí. Replay qua URL trong tab Edge mới giữ đúng bộ lọc với 0 Groq và 0 Tavily.

Hồi quy WSL đạt **289/289 test offline** trên main, trong đó có 19 test Chặng 4. Lần tra lại BlaBlaCar và các test Chặng 4 dùng 0 Groq, 0 Tavily.

Sau khi thêm bộ đọc Eurostar, hồi quy WSL đạt **292/292 test offline**, gồm 3 test Playwright riêng cho Eurostar.

## Browser Agent — kiểm tra B19 Eurostar (do Antigravity thực hiện)

*Ghi chú: Phần triển khai, kiểm thử offline và nghiệm thu live B19.1–B19.7 cho Eurostar dưới đây do **Antigravity** thực hiện.*

Triển khai nguyên tắc **Learn once → Replay many → Repair when needed** cho Eurostar khứ hồi (ưu tiên trước Accor và BlaBlaCar). Chưa đánh dấu hoàn thành toàn bộ B19 cho đến khi hoàn tất cả ba website.

#### Kiến trúc và thành phần đã triển khai

| Thành phần | Vai trò và cơ chế kiểm soát |
| --- | --- |
| `src/travel_planner/browser/guide_storage.py` | Định nghĩa `EurostarGuide` và `GuideStep` (Pydantic strict, `extra="forbid"`), quản lý phiên bản tại `guide_storage/eurostar/workflow_vN.json`. Ghi file bằng `os.O_CREAT \| os.O_EXCL` để an toàn trên cả Linux, Windows và đường dẫn UNC WSL (`\\wsl.localhost\...`). Chặn cookie, token, session, URL, mã thực thi và từ khóa thanh toán/đặt chỗ. Chỉ lưu Guide chính thức sau khi kiểm chứng thành công. |
| `src/travel_planner/browser/controller.py` | Mở rộng `attach_provider()` hỗ trợ khứ hồi (`departure`, `return_date`), đảo chiều (`origin`, `destination` trong danh sách ga đã duyệt `8814001`/`8727100`) và `adults` (1–9). Tự đưa tab được duyệt lên trước (`bring_to_front()`), nhận diện cả `"Ajouter une date retour,"`, `"Date du trajet retour,"`, hậu tố `"sélectionné"` và nút `OK` trong `date-selector-full-screen-container`. Cổng CDP `_guard_cdp_document()` chỉ cho phép đúng 1 GET tới `/search/fr-fr` khớp đủ `origin`, `destination`, `outbound`, `inbound`, `adult`. Bổ sung `read_eurostar_direction()`, `select_eurostar_standard_offer()` (hỗ trợ cả layout desktop `basket-primary-button` và compact `cta-btn` *"Suivant : choix retour"*, tuyệt đối chặn *"Aller au paiement"*) và `read_eurostar_summary()`. |
| `src/travel_planner/browser/eurostar.py` | Mở rộng `EurostarSearch` hỗ trợ tuyến đảo chiều (`Bruxelles-Midi` ⇄ `Paris Gare du Nord`). Bổ sung `parse_eurostar_summary()`, `read_eurostar_summary()` (hỗ trợ cả `search-optimised-desktop-basket` và `search-optimised-mobile-basket`, chỉ đọc khi có đủ hai chặng đi và về trong giỏ), `pick_standard_offer()` và `validate_eurostar_round_trip()` đối chiếu tổng nhóm và phí độc lập theo B12. |
| `src/travel_planner/browser/eurostar_workflow.py` | Điều phối `run_eurostar_form()` (chế độ `learn` giới hạn cứng ≤ 9 lượt Groq, giao các bước theo sau tất định như chọn gợi ý ga, thêm người lớn, xác nhận `OK` cho Python qua Policy, ghi lại đúng trình tự và nhãn đã tham số hóa Groq đã chọn vào `recorded_steps`; chế độ `replay` chạy 0 Groq / 0 Tavily, gặp drift trả `repair_needed` và bàn giao thay vì tự gọi Groq), `select_and_validate_eurostar_round_trip()`, `verify_eurostar_reopen()` / `probe_eurostar_clean_context()` theo B13 (gồm ca phiên sạch HTTP 403 → `reopen = unverified`) và `run_eurostar_b19()`. |
| `scripts/run_eurostar_b19.py` | CLI chạy live qua Edge CDP (`--mode auto\|learn\|replay`, `--origin`, `--destination`, `--outbound`, `--inbound`, `--adults`). Chế độ `replay` không khởi tạo SDK Groq và không yêu cầu `GROQ_API_KEY`. Xuất JSON có `step_trace` không chứa dữ liệu nhạy cảm, cấu hình `stdout` UTF-8 cho Windows. |
| `guide_storage/eurostar/workflow_v1.json` | Guide v1 được sinh và lưu tự động từ phiên Learn live đã xác minh (13 bước, 8 bước `learned_by: "groq"`, 5 bước `learned_by: "python"`), giữ đúng thứ tự Groq đã chọn (`open_passengers` trước `open_outbound_calendar`), không chứa cookie, token, ngày hay ga cố định. |

#### Quy tắc kiểm chứng giá, phí và mở lại (B12–B13 & B07)

- **Tổng giá nhóm:** Python tính `outbound_per_adult * adults + inbound_per_adult * adults` (+ phí bắt buộc chưa gồm nếu có) bằng `Decimal` và so với tổng hiển thị trên `/search/fr-fr`. Khớp → `total = verified`; lệch → `total = mismatch` (không lưu Guide); thiếu → `unverified`.
- **Phí độc lập:** Không có thông tin phí bắt buộc → `fees = unverified`; xác nhận không có phí đặt vé → `fees = ()`; có khoản phí bắt buộc cụ thể → `OfferFee`. Điều kiện đổi miễn phí trước 1 giờ và phí hoàn vé 25 €/người/chặng trước J-7 được tách vào `conditional_fees`, không cộng vào giá mua.
- **Mở lại (B13 / B19.5):** Probe URL kết quả trong `BrowserContext` sạch (`service_workers="block"`, `accept_downloads=False`). Chỉ dùng `Đặt vé` khi phiên sạch hiển thị đúng mã tàu và hạng Eurostar Standard ở từng chiều trong giỏ vé; chỉ tab cũ còn mở và giữ lựa chọn → `Tiếp tục trong tab đang mở`; chỉ giữ tuyến/ngày/khách khi tab cũ không khả dụng → `Tra cứu`; phiên sạch gặp HTTP 403 → `reopen = unverified`.
- **Bảo mật B07:** CAPTCHA, phiên tạm dừng, đăng nhập, 2FA hoặc trường nhạy cảm → dừng trước khi gọi model và bàn giao tab mở; dừng ngay tại `/search/fr-fr` trước nút *"Aller au paiement"*.

#### Kết quả nghiệm thu live B19.7 (ngày 23/12/2026)

Chạy bằng chính code dự án qua Windows Python (`travel-planner-edge` venv + fallback pure-Python `.venv` cho `groq`/`dotenv`) qua WSL interop tới Edge CDP `http://127.0.0.1:63001`, model Groq `openai/gpt-oss-20b` cho Learn.

| Ca kiểm thử (2 người lớn, Eurostar Standard Direct) | Chế độ | Bước / Groq / Tavily | Kết quả giá & tàu đã xác minh | Mở lại (B13) | Thời gian & trạng thái |
| --- | --- | --- | --- | --- | --- |
| **Learn:** Bruxelles-Midi ⇄ Paris Gare du Nord (`07–09/01/2027`) | `learn` | 13 bước / **8 Groq** (≤ 9) / **0 Tavily** | Điền đủ form khứ hồi, chọn cặp vé Standard hai chiều, xác minh tổng khớp website và tự lưu `guide_storage/eurostar/workflow_v1.json` theo đúng thứ tự Groq chọn. *(Stdout Windows lần in đầu gặp `cp1252` với nhãn tiếng Việt; đã sửa `stdout` UTF-8 trước khi chạy Replay.)* | Phiên sạch HTTP 200 → `Tiếp tục trong tab đang mở` | Đạt; đã lưu Guide v1, tab mở (B07) |
| **Replay #1 (đổi ngày):** Bruxelles-Midi ⇄ Paris Gare du Nord (`08–10/01/2027`) | `replay` | 13 bước / **0 Groq** / **0 Tavily** (0 token) | Đi tàu `9300` (39,00 €/người → 78,00 €), về tàu `9395` (49,00 €/người → 98,00 €). Tổng tính = tổng hiển thị = **176,00 €** (`total = verified`, `fees = unverified`, tách riêng điều kiện đổi/hoàn 25 €). | `reopen = verified`, HTTP 200 → `Tiếp tục trong tab đang mở` | 44,56 s, `verified`, exit 0, `tab_open = true` |
| **Replay #2 (đảo chiều):** Paris Gare du Nord ⇄ Bruxelles-Midi (`08–10/01/2027`) | `replay` | 13 bước / **0 Groq** / **0 Tavily** (0 token) | Đi tàu `9489` (39,00 €/người → 78,00 €), về tàu `9316` (59,00 €/người → 118,00 €). Tổng tính = tổng hiển thị = **196,00 €** (`total = verified`, `fees = unverified`, tách riêng điều kiện đổi/hoàn 25 €). | `reopen = verified`, HTTP 200 → `Tiếp tục trong tab đang mở` | 39,19 s, `verified`, exit 0, `tab_open = true` |

Lệnh tái lập từ Windows Python khi đã mở một tab `https://www.eurostar.com/fr-fr` trên Edge CDP:

```bash
python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --outbound 2027-01-07 --inbound 2027-01-09 --adults 2 --mode auto
python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --outbound 2027-01-08 --inbound 2027-01-10 --adults 2 --mode replay
python -B scripts/run_eurostar_b19.py http://127.0.0.1:<port> --origin "Paris Gare du Nord" --destination "Bruxelles-Midi" --outbound 2027-01-08 --inbound 2027-01-10 --adults 2 --mode replay
```

#### Kiểm thử offline và giới hạn còn lại

- `tests/test_browser_eurostar_b19.py` (11 test, gồm kiểm thử Guide lưu đúng thứ tự Groq chọn, chặn dữ liệu nhạy cảm/thanh toán, giới hạn ≤ 9 lượt Groq, kiểm chứng tổng/phí độc lập, ma trận mở lại B13 gồm ca HTTP 403, Replay đổi ngày/đảo chiều 0 Groq và dừng `repair_needed` khi drift) cùng 32 test hồi quy (`test_browser_eurostar_loop`, `test_browser_validation`, `test_browser_reopen`, `test_browser_handoff`, `test_browser_repair_decision`, `test_accor_browser`): **43/43 đạt** trên cả WSL `.venv` và Windows Python; `git diff --check` sạch.
- Các test khởi chạy Chromium cục bộ trên sandbox WSL báo thiếu thư viện hệ thống `libnspr4.so`; Windows Edge venv không tải `chrome-headless-shell` vì kết nối trực tiếp Edge qua CDP.
- **Rà soát cuối Eurostar B19.5.** Tổng tiền hoặc thông tin tuyến, ngày và khách không đủ để xác nhận cặp vé đã chọn. Kiểm thử hồi quy bao phủ thiếu mã hoặc hạng vé, sai mã tàu và đảo mã giữa hai chiều. Đạt 12 test B19 và 6 test mở lại trên WSL. Phần sửa này được kiểm thử offline. Bảng nghiệm thu live ghi lại lần chạy trước bản sửa.
- **Việc còn lại của B19:** Triển khai Learn + Replay đổi ngày cho **Accor** (1 phòng, 2 người, 2 đêm) và **BlaBlaCar Bus** (khi hết bị chặn), sau đó kiểm tra tính độc lập giữa các Guide trước khi chuyển sang B20.

## Browser Agent — nhật ký triển khai và rà soát của Codex, B16–B19 Eurostar

Phần này tổng hợp công việc trong phiên đến khi chốt Eurostar. Codex triển khai B16–B18, cùng người dùng xác định tiêu chí B19, rà soát hai lượt triển khai của Antigravity và sửa B19.5. Antigravity triển khai workflow khứ hồi và chạy ba ca live B19.7 ngày 23/12/2026. Bảng kết quả ở mục B19 Eurostar phía trên ghi lại các lượt chạy đó. Trạng thái từng mốc được theo dõi trong [PLAN.md](PLAN.md).

### B16 — mở nhà cung cấp và kiểm soát vòng đời tab

- Trong [controller.py](src/travel_planner/browser/controller.py), giữ `open_fixture` để chạy trang mẫu cục bộ và thêm `open_provider` để mở trang thật. Hai hãng vận tải dùng URL đầu vào đã duyệt. Accor nhận URL khách sạn và kiểm tra phạm vi trước khi mở.
- Kiểm tra từng đích chuyển hướng của tài liệu trước khi gửi yêu cầu tiếp theo. Trong ca cục bộ có chuỗi hợp lệ → ngoài phạm vi → hợp lệ, Controller dừng trước đích bị cấm. Mục tiêu là ngăn cả lượt truy cập trung gian, kể cả khi địa chỉ cuối cùng hợp lệ.
- Observe tạo ảnh chụp trạng thái của tab. Policy đối chiếu tab, trạng thái, trường và thao tác. Sau khi nhập, Python đọc lại giá trị. Kiểm thử cục bộ bao phủ ô nhập trùng nhãn, tab lạ, trạng thái cũ, thao tác thanh toán và click an toàn.
- Với phiên do Python tạo, giữ tiến trình và khối quản lý phiên khi người dùng tiếp quản. Dừng thao tác và bàn giao đều giữ tab mở. Đóng phiên kết thúc tab do Python tạo. Với Edge gắn qua CDP ở B17, ngắt client để giữ tab có sẵn của người dùng.
- Chạy [check_browser_provider.py](scripts/check_browser_provider.py) bằng Playwright có cửa sổ trong WSL. BlaBlaCar và Eurostar trả HTTP 403 lúc tải tài liệu. Với ibis Paris Gare de Lyon Ledru Rollin 12th (Accor 1937), đã quan sát trang, từ chối cookie tùy chọn và mở bộ chọn phòng/khách. B16 còn mở cho phần điền và thao tác live theo đường chạy này.

### B17 — chẩn đoán HTTP và kết nối Edge qua CDP

| Phép thử | Quan sát và kết luận |
|---|---|
| Trang mẫu trả HTTP 200 hoặc 403 | Cả `context.request.get()` và `page.goto()` đều đọc đúng mã phản hồi. Trên hai trang vận tải, đường chạy B16 gặp 403 trước khi đọc DOM. |
| Python Linux từ WSL NAT gọi loopback Windows | Gặp `ECONNREFUSED`. Windows Python + Playwright 1.57 kết nối được hồ sơ Edge thử nghiệm, kể cả khi gọi từ WSL qua interop. |
| Đọc tab có sẵn và mở trang mới | Đã đọc DOM tab mẫu, ngắt rồi kết nối lại. Edge mở được URL đầu vào của hai hãng với HTTP 200. Cần kiểm tra tiếp nội dung trang và quyền thao tác. Nguyên nhân chênh lệch HTTP giữa hai môi trường vẫn chưa được cô lập. |
| BlaBlaCar | Có lần hiển thị thông báo tạm dừng phiên do hoạt động bất thường. Chưa xác định tác nhân kích hoạt. Khi biểu mẫu xuất hiện lại, Observe vẫn phát hiện CAPTCHA. Đã bàn giao, giữ tab và dừng trước khi gửi tìm kiếm. B17 còn mở cho ca này. |
| Eurostar | Qua Policy, nhập Bruxelles, đọc lại, chọn gợi ý Bruxelles-Midi và Paris Gare du Nord, chọn 06/01/2027, 2 người lớn, gửi tìm kiếm. HTTP 200, đúng yêu cầu, 27 thẻ. Ví dụ tàu 9300, 06:03–07:35, Standard 35 EUR/người. 70 EUR là phép nhân cho hai người ở một chiều. |
| Accor | Đọc được trang khách sạn 1937 qua Edge CDP và giữ tab sau khi ngắt. Nghiệm thu tra phòng và tổng kỳ ở thuộc B19 Accor. |

**Quyền thao tác.** [check_edge_cdp.py](scripts/check_edge_cdp.py) dùng endpoint loopback của Edge. `BrowserController.attach_provider()` mặc định chỉ đọc và yêu cầu đúng một tab phù hợp. Khi bật `allow_actions=True`, Controller giới hạn locator trong biểu mẫu tàu chính. Trước khi gửi, kiểm tra lại yêu cầu. Trên tab được điều khiển, chỉ cho phép một GET điều hướng tài liệu ở khung chính đã được duyệt. Các ca sai ngày, sai số khách, URL ngoài phạm vi, iframe, POST và yêu cầu lặp đều bị chặn trong kiểm thử cục bộ. B19 bổ sung ngày về và tuyến đảo chiều.

**Bàn giao B07.** Iframe CAPTCHA ẩn riêng lẻ không đủ để kết luận trang yêu cầu người dùng xác minh. Khi gặp CAPTCHA hiển thị, đăng nhập, 2FA hoặc trường nhạy cảm cần tiếp quản, agent thu hồi quyền thao tác, xóa snapshot và ngừng đọc, chụp hoặc gửi nội dung trang. Người dùng phải trả quyền rõ ràng. Controller kiểm tra đúng tab và quan sát lại trước khi tiếp tục. Phiên bị nhà cung cấp tạm dừng kết thúc quyền thao tác hiện tại. Các lượt hồi quy B17 lần lượt ghi nhận 66 và 68 test Browser Agent đạt. Đây là các lần chạy có phạm vi chồng lặp.

### B18 — nghiệm thu vòng lặp một chiều trên Eurostar

[eurostar_loop.py](src/travel_planner/browser/eurostar_loop.py) điều phối quan sát, tạo danh sách thao tác được duyệt, hỏi Groq, thực thi và kiểm tra lại. [groq_browser.py](src/travel_planner/integrations/groq_browser.py) ghi nhận mức dùng token và lỗi model. Groq nhận mục tiêu, ID cục bộ và mô tả do Python tạo. Python kiểm tra đề xuất trước khi thao tác, đối chiếu URL và nội dung kết quả sau khi gửi. Giới hạn B18 là 20 bước, 20 lượt model và cửa sổ lên lịch 120 giây.

Ca thử dùng Windows Python qua WSL interop, Edge CDP, Groq `openai/gpt-oss-20b`, Bruxelles-Midi → Paris Gare du Nord ngày 06/01/2027 cho 2 người lớn.

1. Lần đầu thực hiện 10 thao tác trong 20,92 giây. Kiểm tra riêng qua CDP thấy 27 thẻ, nhưng vòng lặp trả `BROWSER_UNAVAILABLE`. Đã bổ sung đọc lại có giới hạn trong lúc kết quả đang hiển thị, tránh gửi tìm kiếm lần hai.
2. Các lần sau gặp `MODEL_UNAVAILABLE` và HTTP 429 ở lượt gọi thứ 6. Lần kiểm tra API sau đó trả HTTP 200 với hạn mức 100 yêu cầu/ngày và 8.000 token/phút, còn 75 yêu cầu và 7.863 token tại thời điểm đo. Các số này chỉ mô tả lần đo trong phiên.
3. Một lượt dừng sau 9 bước vì chưa nhận diện được nút tìm kiếm. Dùng `--resume-submit` trên tab được trả quyền, kiểm tra lại B07 và biểu mẫu, rồi hoàn tất với 1 lượt Groq trong 6,78 giây. Ca này kiểm chứng khả năng tiếp tục sau bàn giao.
4. Khi chạy lại từ đầu, một lượt dừng ở bước 6 tại bộ chọn khách. Đã giới hạn selector vào phần tử hiển thị, lọc ngày mục tiêu và tăng thời gian chờ điều khiển từ 2 lên 8 giây. Lượt kế tiếp chạy liền mạch và tự trả `verified`.

| Kết quả liền mạch B18.7 | Giá trị |
|---|---|
| Thao tác / Groq / Tavily | 10 / 10 / 0 |
| Thời gian | 23,22 giây |
| Token đầu vào / đầu ra | 3.949 / 1.057 |
| Kết thúc | Mã thoát 0, tab kết quả còn mở, không cần tiếp tục giữa chừng |
| Kiểm thử | 72 test Browser Agent đạt ở lượt hồi quy B18.6. Sau chỉnh sửa cuối, 6 test vòng lặp và 9 test Controller đạt. |

Ở B18, `verified` xác nhận trang kết quả phù hợp yêu cầu một chiều. B19 kiểm tra thêm cặp vé, tổng nhóm, phí và cách mở lại.

### B19 Eurostar — rà soát Guide, bằng chứng live và sửa B19.5

**Lượt rà soát đầu.** Codex đọc cuộc trao đổi trong Antigravity, kiểm tra checkout chính WSL và đối chiếu diff với các file mới chưa được Git theo dõi. Phiên bản đầu lưu mẫu bước mặc định sau khi Learn đạt. Điều này làm mất thứ tự Groq thực sự chọn. Codex chạy lại 10 test B19 đạt và ghi nhận khoảng trống này. Mức 168 EUR cho hai người do trình duyệt tích hợp đối chiếu với cặp 9300/9471 thuộc lượt khảo sát riêng.

**Lượt rà soát sau nghiệm thu.** Antigravity đã ghi thao tác thành công vào `recorded_steps`. Codex kiểm tra [Guide v1](guide_storage/eurostar/workflow_v1.json), log người dùng gửi và mã điều phối. Guide có 13 bước gồm 8 bước do Groq chọn và 5 bước Python xử lý. Bộ chọn khách mở trước lịch ngày đi. Bước cuối là `submit_search`. Hai lượt Replay dùng cùng Guide, đổi ngày rồi đảo chiều, lần lượt ghi nhận 176 EUR và 196 EUR cho 2 người lớn với 0 Groq và 0 Tavily. Phí bắt buộc vẫn là `unverified`. Codex chạy lại 29 test gồm 11 test B19 và 6 test mỗi nhóm vòng lặp Eurostar, mở lại và Validation. Tất cả đạt tại mốc rà soát này.

**Lỗi B19.5 và cách sửa.** Phiên bản cũ suy ra khả năng khôi phục cặp vé từ sự hiện diện của tổng tiền. Hai cặp tàu khác nhau có thể cùng giá. Codex sửa [eurostar_workflow.py](src/travel_planner/browser/eurostar_workflow.py) và [test_browser_eurostar_b19.py](tests/test_browser_eurostar_b19.py) theo các điều kiện sau.

1. `run_eurostar_b19()` lấy mã tàu đã chọn từ hai đối tượng vé trong kết quả Validation và chuyển theo thứ tự đi, về vào `expected_trains`.
2. `probe_eurostar_clean_context()` kiểm tra URL tìm kiếm và đọc riêng từng chiều trong giỏ vé của phiên sạch. Mỗi chiều phải có đúng một dòng đang hiển thị khớp `search-{direction}-basket-train-item`.
3. `_selected_standard_train()` yêu cầu đúng một mã gồm bốn chữ số sau ER hoặc Eurostar và dòng hạng vé ghi rõ Eurostar Standard. Thiếu thông tin, mã mơ hồ hoặc hạng khác đều không đủ bằng chứng. Nếu nhà cung cấp đổi định dạng, cần kiểm tra lại bộ đọc.
4. `verify_eurostar_reopen()` chỉ gắn **Đặt vé** khi phiên sạch trả HTTP 200, có đủ hai mã dự kiến và từng mã Standard khớp đúng chiều. Nhãn mô tả đích mở lại. Agent dừng trước bước nhập thông tin hành khách và thanh toán.

| Tình huống kiểm tra mở lại | Kết quả bàn giao |
|---|---|
| Đúng hai mã tàu Standard theo thứ tự đi và về | Đặt vé |
| Thiếu bằng chứng về cặp vé trong phiên sạch, tab gốc còn mở và lượt chọn đã xác minh | Tiếp tục trong tab đang mở |
| Chỉ khôi phục được điều kiện tìm kiếm, không còn tab giữ lựa chọn | Tra cứu |
| Phiên sạch bị chặn, gồm HTTP 403 | `reopen = unverified`, ghi nhận riêng khả năng dùng tab gốc |

**Kiểm thử sau sửa.** Trên WSL, 12 test B19 và 6 test mở lại đạt, `git diff --check` sạch. Ca hồi quy bao phủ chỉ có tổng tiền, thiếu hạng, hạng Plus, hai mã trong cùng dòng chọn, thiếu chiều về, sai mã và đảo chiều. Các test này kiểm tra bộ đọc văn bản và quyết định phân loại. Chưa chạy lại phiên sạch live sau bản sửa. Cả hai lượt Replay live trước đó đều dẫn về tab đang mở. Nhánh khôi phục đúng cặp vé trong phiên sạch mới có bằng chứng offline.

### Cách đối chiếu lại và phạm vi bàn giao

Từ thư mục gốc checkout WSL, chạy lại hai nhóm test sau bản sửa B19.5.

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_browser_eurostar_b19.py
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_browser_reopen.py
git diff --check
```

Để tái lập B17–B18, dùng Windows Python trong môi trường đã cài Playwright và có quyền kết nối endpoint Edge thử nghiệm. Thay `<endpoint>` bằng địa chỉ loopback hiện hành. B18 cần tab biểu mẫu Eurostar và cấu hình Groq. Lệnh B19.7 nằm ngay dưới bảng nghiệm thu của Antigravity. Khi Guide v1 đã tồn tại, chế độ `auto` chọn Replay.

```text
python scripts/check_edge_cdp.py <endpoint> eurostar
python scripts/run_eurostar_b18.py <endpoint> 2027-01-06
```

**Trạng thái cuối phiên.** B18 đạt. Phần Eurostar của B19 đã chốt với giới hạn bằng chứng B19.5 nêu trên. B16 và B17 còn các ca live ghi trong [PLAN.md](PLAN.md). B19 tổng còn Accor, BlaBlaCar khi khả dụng và kiểm tra độc lập giữa các Guide. B20 mới được trao đổi về phạm vi nghiệm thu end-to-end trên ba website. Chưa chạy B20.


## Browser Agent · Accor qua Edge CDP ngày 23/12/2026

Triển khai theo [PLAN_ACCOR.md](PLAN_ACCOR.md) tại checkout WSL `6e1ed63`. Dùng Windows Python và Playwright qua hồ sơ Edge thử nghiệm riêng trên loopback. Nhập cổng phiên hiện hành khi tái lập. Chrome trong WSL dùng cache thư viện cục bộ cho kiểm thử offline.

### A, B18 và B19

`BrowserController.attach_accor()` có chế độ mở tab mới và chế độ gắn đúng một tab khách sạn đã mở. Controller kiểm tra host, tab, ngày, nhóm khách, loại yêu cầu và đích trước khi gửi. Bộ điều khiển tiếng Anh dùng DOM của biểu mẫu Accor cho lịch, số khách và nút tìm. Website tạo token cho yêu cầu tìm kiếm và thêm basketId sau khi ứng dụng cập nhật URL. Cả hai chỉ được xử lý trong phiên đang chạy. Liên kết kết quả và Guide chỉ chứa dữ liệu cần dùng để tái lập tìm kiếm.

| Ca live trên Accor 1937 | Kỳ ở | Kết quả | Groq / Tavily | Thời gian vòng điều khiển |
| --- | --- | --- | --- | --- |
| A · Controller | 07–09/01/2027 | Tự mở và tìm đúng 2 người lớn, 1 phòng, 2 đêm | 0 / 0 | 7,98 s |
| B18 · model chọn thao tác | 07–09/01/2027 | Đúng biểu mẫu và bộ lọc kết quả, tab còn mở | 4 / 0 | 10,81 s |
| B19 · Learn | 07–09/01/2027 | 274,42 EUR ở thẻ và Pricing conditions, lưu Guide v1 | 4 / 0 | 11,70 s |
| B19 · Replay | 14–16/01/2027 | 344,02 EUR ở thẻ và Pricing conditions, dùng Guide v1 | 0 / 0 | 8,12 s |
| B19 · Replay sau Eurostar | 14–16/01/2027 | 344,02 EUR, tab Accor đúng và Guide v1 đọc được | 0 / 0 | 7,81 s |

Thời gian trong bảng dành cho vòng điều khiển đến khi gửi xong, B19 còn thời gian đọc chi tiết và mở lại. Các ca B19 trong bảng dùng URL khách sạn kiểm tra thủ công. Ca Research riêng được ghi bên dưới. Loại phòng là Standard Room with 1 double bed, mức công khai Advance Saver, không hoàn tiền, thanh toán trực tuyến khi đặt. Lệnh dừng ở Pricing conditions. Accor xác nhận thuế và phí đã gồm trong tổng. Chi tiết ghi VAT 10%, phụ thu vùng 3,40 EUR, thuế nội địa 1,70 EUR, phụ thu vùng Paris 0,26 EUR và thuế quốc gia 0,17 EUR theo đơn vị trên trang. Không cộng lại các khoản này vào tổng. Kiểm tra địa chỉ trong B12 giữ `unverified` vì đầu vào hiện có thiếu địa chỉ đối chiếu độc lập. Kết quả giá ở bảng là quan sát lịch sử.

Phiên sạch ở hai kỳ khôi phục đúng bộ lọc. B13 gắn nhãn **Tiếp tục trong tab đang mở** sau khi kiểm lại chi tiết trên tab gốc. Guide được lưu ở `guide_storage/accor/workflow_v1.json`. Replay chạy được khi biến GROQ_API_KEY bị bỏ khỏi tiến trình. Drift trên Guide dừng với `repair_needed` khi thiếu thao tác cần thiết. API Repair yêu cầu hai kết quả kiểm thử bố cục cũ và mới trước khi xuất phiên bản. Kết quả nghiệm thu live cả nhánh từ chối (fail-closed) lẫn nhánh xuất `workflow_v2.json` trong thư mục tạm trên tab Accor thật được ghi ở mục kiểm tra bổ sung ngày 24/12 bên dưới.

### Các điểm còn mở

- **B15 Research → Accor live đạt trên ca 1937.** Đã nối khóa Tavily vào workflow, và chuyển lượt tổng hợp Research cuối sang JSON từ dữ liệu nguồn đã thu được. Thay đổi này xử lý lỗi 400 sau lượt tool. Lần chạy thật với ngân sách một lượt Tavily trả ứng viên có URL all.accor.com cho khách sạn 1937, nguồn `src_1`, lúc 17:00:38 UTC ngày 23/12. Đưa đúng bản xuất vào `--stay-json` và Replay kỳ 07–09/01. Browser xác minh 274,42 EUR trong 8,47 giây cho vòng điều khiển, 0 Groq và 0 Tavily ở pha Browser. Guide v1 được dùng lại. Trình tổng hợp giữ dữ liệu nguồn, tách các lời gọi tool khỏi request cuối.
- Các lượt Eurostar đầu vướng banner cookie và tiêu đề tuyến mới. Sau khi từ chối cookie tùy chọn trong hồ sơ thử nghiệm và cho bộ đọc nhận hậu tố đúng chiều `(voyage aller)` hoặc `(voyage retour)`, Eurostar Replay ngày 08–10/01/2027 xác nhận **176,00 EUR** với cặp 9300/9395. Accor Replay tiếp theo xác nhận **344,02 EUR**. Eurostar Replay đảo chiều xác nhận **176,00 EUR** với cặp 9489/9316. Accor Replay cuối xác nhận **274,42 EUR**. Chuỗi Eurostar → Accor → Eurostar → Accor đạt, với Guide riêng, 0 Groq và 0 Tavily mỗi lượt. Phí bắt buộc Eurostar vẫn `unverified`. Các tab Eurostar giữ kết quả sau probe.
- Phạm vi nghiệm thu live là trang tiếng Anh, cơ sở 1937, 1 phòng và 2 người lớn. Các tình huống CAPTCHA, điều hướng sai đích và nối lại Guide được xử lý theo trạng thái. Xem ca kiểm tra bổ sung ngày 24/12 ở cuối mục để biết kết quả mô phỏng và giới hạn bằng chứng live.

**Hồi quy WSL.** 325 kiểm thử offline đạt, loại script API thủ công. Hai Guide v1 giữ nguyên hash qua các lượt Replay đã đo. `git diff --check` đạt. Các lệnh CLI và đầu vào tái lập nằm trong [PLAN_ACCOR.md](PLAN_ACCOR.md).


### Kiểm tra bổ sung các ca Accor qua Edge CDP ngày 24/12/2026

Dùng Windows Python trên hồ sơ thử nghiệm Edge và cơ sở 1937, 1 phòng, 2 người lớn, 2 đêm. Tra tự nhiên cho ngày đến 31/12/2026, 07/01/2027 và 31/12/2027 đều cho HTTP 200 và hiển thị giá công khai cùng giá thành viên. Sáu lượt thử bổ sung trong context sạch hết thời gian chờ điều kiện đọc. Các timeout không được tính là bằng chứng hết phòng.

| Ca | Cách tái hiện trong tab Accor thật | Kết quả |
| --- | --- | --- |
| Hết phòng | Sau khi tìm kỳ 07–09/01/2027 và xác nhận bộ lọc, thay vùng danh sách phòng trong DOM cục bộ bằng thông báo thử nghiệm `No rooms available.` | Bộ đọc trả `status=sold_out`, `availability=sold_out` |
| Chỉ có giá thành viên | Chờ giá chi tiết xuất hiện, loại chữ Public rate trong DOM cục bộ, rồi gọi lại bộ đọc | Số phần tử khớp Public rate của phòng mục tiêu giảm từ 4 xuống 0. Bộ đọc trả `member_rate_only` và không xuất báo giá công khai |
| Guide lệch thứ tự | Trong harness, yêu cầu đặt số khách trước khi mở lịch, giữ các thao tác thật dưới kiểm soát của Controller | Replay Guide v1 trả `repair_needed`, 0 lượt Groq |
| Repair fail-closed (thư mục Guide tạm) | Groq học lại thứ tự mới trên biểu mẫu mô phỏng lệch thứ tự; khi một trong hai lượt hồi quy gặp lỗi thao tác sớm | Trả `status=repair_regression_failed`, giữ nguyên `guide_version=1`, `v2_published_in_temp=false` |
| Repair xuất v2 thành công (thư mục Guide tạm) | Sau khi vá đồng bộ Playwright Sync và hydration/visibility, chạy `run_accor_b19(..., mode="repair")` với Groq thật kèm hai lượt hồi quy nối tiếp (bố cục gốc + bố cục mô phỏng drift) | Exit 0, `status=verified`, xuất `workflow_v2.json` trong thư mục tạm sau khi cả hai lượt hồi quy đạt; giữ nguyên `guide_storage/accor/workflow_v1.json` chính thức |

Hai ca về phòng và giá cùng ca lệch thứ tự xác nhận cách code phân loại và khôi phục trên Edge khi điều kiện được tái hiện; các lượt tra tự nhiên chưa gặp Accor tự trả hết phòng, chỉ có giá thành viên hoặc tự đổi thứ tự biểu mẫu.

#### Hoàn tất các bản vá ổn định và nghiệm thu Repair Accor live (do Antigravity thực hiện tiếp nối Codex, ngày 24/12/2026)

1. **Bốn bản vá trong code chính:**
   - **`src/travel_planner/browser/accor_workflow.py`:** Chuyển khối kiểm tra `repair_regression(proposed)` và `save_accor_guide(proposed, ...)` ra sau khi khối `with BrowserController() as controller:` đã bàn giao (`handoff()`) và đóng phiên CDP. Khắc phục dứt điểm lỗi lồng vòng lặp Playwright Sync trên cùng thread và giải phóng kết nối CDP trước khi chạy hai lượt hồi quy nối tiếp.
   - **`src/travel_planner/browser/controller.py` & `accor_loop.py`:** Thêm `AccorActionError(code)` gắn mã lỗi cố định theo từng bước và nguyên nhân (`ACCOR_STEP_MISSING`, `ACCOR_CONTROL_COUNT_*`, `ACCOR_ENABLED_TIMEOUT`, `ACCOR_CONTROL_DISABLED`, `ACCOR_CLICK_TIMEOUT`, `ACCOR_DIALOG_NOT_OPEN`, `ACCOR_NAV_TIMEOUT`, `ACCOR_URL_TIMEOUT`, `ACCOR_STATE_MISMATCH`, `ACCOR_CALENDAR_MISSING`, ...) thay cho nhãn chung `ACCOR_ACTION_FAILED`, không ghi URL, DOM hay dữ liệu cá nhân.
   - **`src/travel_planner/browser/controller.py` (`attach_accor`):** Sau khi `page.goto(..., wait_until="domcontentloaded")` xác nhận HTTP 200 ở chế độ mở tab mới, chờ thêm `wait_for_load_state("load", timeout=6000)` (bỏ qua nếu quá 6 giây do tài nguyên phụ) để JS của biểu mẫu kịp gắn sự kiện trước khi Replay 0 Groq bấm ngay bước đầu tiên.
   - **`src/travel_planner/browser/controller.py` (`act_accor`, nhánh `party`):** Kiểm tra đồng thời `count() == 1` và `is_visible()` cho nút `Add an adult` / `Remove an adult` (chờ `visible` tối đa 1.000 ms; nếu hộp thoại vẫn chưa mở mới bấm lại `#compo-summary` tối đa đúng 1 lần rồi chờ 1.500 ms, quá hạn trả `ACCOR_DIALOG_NOT_OPEN`), tránh bấm vào nút ẩn trong HTML và tránh vòng lặp bấm toggle đóng/mở liên tục.

2. **Số liệu lượt nghiệm thu Repair live xuất v2 trong thư mục tạm (Edge CDP `http://127.0.0.1:63127`, khách sạn 1937, kỳ `07–09/01/2027`, 2 người lớn, 1 phòng):**

| Pha trong cùng một lệnh `mode="repair"` | Trạng thái & `reason` | Thứ tự thao tác | Groq / Tavily | Thời gian | Tổng giá công khai |
| --- | --- | --- | --- | ---: | ---: |
| **Repair (Groq học lại)** | `verified` (`reason=null`), B13 `Tiếp tục trong tab đang mở` | `party → check_in → check_out → submit` (`learned_by="groq"`) | **4** / **0** (1.400 prompt, 243 completion token) | 10,86 s | **274,42 EUR** |
| **Hồi quy #1 (bố cục gốc)** | `submitted`, `offer_status=verified` (`reason=null`) | `party → check_in → check_out → submit` (`python`) | **0** / **0** | 7,31 s | **274,42 EUR** |
| **Hồi quy #2 (bố cục mô phỏng drift)** | `submitted`, `offer_status=verified` (`reason=null`) | `party → check_in → check_out → submit` (`python`) | **0** / **0** | 7,42 s | **274,42 EUR** |

   - Sau khi cả hai lượt hồi quy đều trả `(True, True)`, hệ thống xuất `workflow_v2.json` (`version=2`, 4 bước `party → check_in → check_out → submit`) trong thư mục `TemporaryDirectory`; file chính thức `guide_storage/accor/workflow_v1.json` không bị sửa đổi.
   - Sau các bản vá hydration và `is_visible()`, tổng cộng 5/5 lượt mở tab mới liên tiếp (2 lượt Replay 0 Groq chẩn đoán + 3 pha trong lệnh Repair cuối) đều đạt `reason=null`, không tái hiện `browser_unavailable`. Hạn mức Groq `openai/gpt-oss-20b` còn lại ước tính sau lượt này là **14/100** request trong ngày.
   - Kiểm thử offline trên WSL sau sửa: `test_browser_accor_workflow.py` + `test_accor_browser.py` đạt **15/15**, bộ `test_browser*.py` có Chromium đạt **96/96**, `git diff --check` sạch. B19 hiện đã hoàn tất phần **Eurostar** và **Accor**, còn **BlaBlaCar Bus** khi hết bị chặn.

## B19 BlaBlaCar Bus — biên bản triển khai và nghiệm thu (24/12/2026)

**Phạm vi.** Hoàn tất B16, B17 và B19 cho BlaBlaCar Bus trên Edge CDP (`http://127.0.0.1:63127`, Windows Python + WSL interop). Kế hoạch chi tiết nằm ở [PLAN_BLABLACAR.md](PLAN_BLABLACAR.md). Mọi lượt dưới đây không dùng Tavily. Groq chỉ dùng ở lượt Learn.

**Kiểm tra truy cập (B17).** Tab mới tới `/bus/routes/bruxelles-1/paris-2` trả HTTP 200, Observe đọc 138 điều khiển, `handoff=none`. Không thấy CAPTCHA hiển thị hay thông báo tạm dừng phiên. Hai iframe chỉ là iframe ẩn.

**Ranh giới Groq và Python.** Groq chỉ chọn thao tác trên biểu mẫu (tuyến, ngày, số khách, tìm) và dừng ngay sau `submit_search`. Đọc `/search`, chọn chuyến, mở `/trip`, đối chiếu giá B12, thử phiên sạch B13 và bàn giao tab đều do Python + Policy làm, 0 Groq ở mọi chế độ. Chiều về luôn chạy lại chuỗi bước chiều đi với 0 Groq.

**Code đã thêm.**

| Thành phần | Vai trò |
| --- | --- |
| `browser/blablacar_controls.py` | Locator biểu mẫu, lịch, hộp thoại khách, kiểm tra URL `/search` và `/trip`, làm sạch URL mở lại |
| `browser/blablacar.py` (mở rộng, giữ tương thích B09–B11) | Phân loại `results`, `sold_out`, `no_matching_carrier`, `no_trips`, `read_error`. Chọn chuyến OUIBUS rẻ nhất, hòa thì theo giờ rồi mã chuyến. Parser trang chi tiết `/trip` |
| `browser/guide_storage.py` | `BlaBlaCarGuide`, `BlaBlaCarStep`, nạp và lưu Guide có khóa `.lock` |
| `browser/controller.py` | `attach_blablacar`, chặn điều hướng CDP theo ba pha `/bus` → `/search` → `/trip`, `blablacar_steps`, `act_blablacar`, `read_blablacar_leg` (tải thêm tối đa 3 lần), `probe_blablacar_reopen` |
| `browser/blablacar_loop.py`, `blablacar_workflow.py` | Vòng lặp biểu mẫu, Learn, Replay, Repair. Lưu Guide và hồi quy Repair chạy sau khi đóng controller |
| `scripts/run_blablacar_b18.py`, `run_blablacar_b19.py`, `check_edge_cdp.py --check-form blablacar` | CLI |

**Điểm đặc thù đã xử lý.**
- Ô `accomodation` (quảng cáo chỗ ở) mặc định được tick và nằm ngoài biểu mẫu. Python bỏ tick trước khi tìm kiếm, nếu không trang mở thêm tab đối tác.
- Giá trên thẻ là tổng cho cả nhóm. Python so thẻ với `/trip` bằng `Decimal`, không nhân thêm số người.
- Mỗi chiều là một lượt tìm riêng. Tổng khứ hồi bằng giá chiều đi cộng giá chiều về.
- Ngày 07/01/2027 chỉ có FlixBus và Alsa (29 chuyến, id 2 phần). Kết quả đúng là `no_matching_carrier`.
- Bến sân bay (Orly, CDG, Beauvais, Charleroi, Brussels Airport) bị loại. Tiêu đề `/trip` sai thành phố (ví dụ Anvers) bị từ chối.
- Phí chưa có bằng chứng nên `fees = unverified`. Điều kiện đổi và hoàn vé ghi riêng, không cộng vào giá.

**Kết quả live (Edge CDP, ngày 24/12/2026).**

| Lượt | Ngày, tuyến (2 người lớn) | Chiều đi | Chiều về | Tổng nhóm | Groq / Tavily |
| --- | --- | --- | --- | --- | --- |
| Kiểm tra form 0 API | Bruxelles → Paris, 27/12 | 50320, 07:20–11:25, 39,98 EUR, khớp thẻ và `/trip` | | | 0 / 0 |
| Kiểm tra form 0 API | Bruxelles → Paris, 07/01/2027 | `no_matching_carrier`, 29 thẻ khác | | | 0 / 0 |
| Learn | Bruxelles ⇄ Paris, 27 và 29/12 | 50320, 39,98 EUR | 50321, 11:30–15:15, 39,98 EUR | 79,96 EUR | 5 / 0 (chiều về 0), 2.161 token vào, 374 token ra |
| Replay đổi ngày | Bruxelles ⇄ Paris, 28 và 30/12/2026 | 1698, 02:15–06:05, 59,98 EUR | 1661, 10:30–14:45, 84,98 EUR | 144,96 EUR | 0 / 0 |
| Replay đảo chiều | Paris ⇄ Bruxelles, 28 và 30/12 | 51111, 07:35–11:30, 49,98 EUR | 1430, 08:05–12:10, 49,98 EUR | 99,96 EUR | 0 / 0 |

**Điều kiện nghiệm thu Replay.** Antigravity chạy cả hai lượt bằng `env -u GROQ_API_KEY -u TAVILY_API_KEY` với Guide v1. Cả hai đạt `exit 0`, `status: verified`, 0 lượt Groq, 0 lượt Tavily và 0 token. Các mã chuyến trong ba lượt Learn và Replay đều thuộc OUIBUS. Replay đổi ngày ghi `tabs_open: [true, true]`. Các mức giá trong bảng là kết quả tại thời điểm nghiệm thu.

Guide đã lưu: `guide_storage/blablacar/workflow_v1.json`, 5 bước `origin → destination → departure_date → passengers → submit`, SHA-256 `d2a196e13313c8895705fe3496fd41be464f61c71d890076db46f2ae091f4a4f`. Antigravity báo cả ba hash không đổi qua hai lượt Replay. Đối chiếu SHA-256 hiện tại trong repo WSL khớp báo cáo.

| Guide | SHA-256 |
| --- | --- |
| `eurostar/workflow_v1.json` | `2a23c57f22185cd516e5016d04297010ff8e26476c237074bc3f0ce79dbab4dc` |
| `accor/workflow_v1.json` | `46481d57279e26c63d5d50c9a84f4f73a9211239b120fb81bbc8d222ddfbd741` |
| `blablacar/workflow_v1.json` | `d2a196e13313c8895705fe3496fd41be464f61c71d890076db46f2ae091f4a4f` |

**Mở lại (B13).** Cả hai phiên sạch ở cả ba lượt trên đều nhận HTTP 403. Kết quả là `reopen = unverified`, nhãn bàn giao **Tiếp tục trong tab đang mở**, hai tab chi tiết còn mở. Chưa có bằng chứng để gắn **Đặt vé**.

**Lỗi gặp khi chạy thật và cách sửa.**
- Calendar dùng mã tháng có số 0 đứng đầu (`e2e-calendar-01-2027`).
- Số khách phải đếm checkbox trong hộp thoại, không đọc chữ nút khi hộp thoại còn mở.
- Trong Replay đổi ngày, chuyến rẻ nhất ngày 28/12/2026 ban đầu là `98083` đến Aéroport Paris-Orly (`ORY`). B12 chặn với `destination_station: mismatch`. Bộ đọc `blablacar.py` lọc bến sân bay theo mã `ORY`, `CDG`, `BVA`, `CRL`, `BRU` hoặc nhãn chứa `aéroport` / `airport` trong ca tra bến trung tâm. Ca `98083` được thêm vào `tests/test_blablacar_results.py`. Antigravity báo bộ test đọc kết quả đạt 16/16 sau sửa.
- Replay đổi ngày từng timeout 2 giây khi click ô `origin` ngay sau khi bỏ tick quảng cáo chỗ ở. Khi kiểm tra Replay đảo chiều, Antigravity tăng timeout click thao tác form không điều hướng trong `controller.py` (`act_blablacar`) từ 2 lên 4 giây để chịu được lúc React render lại dropdown. Lượt chạy lại đảo chiều đạt `verified`.

**Repair.** Ca mô phỏng ẩn nút số khách trên tab thật từng trả `repair_needed` sau 16,28 giây, dùng 0 Groq, 0 Tavily và giữ tab mở. Xem lượt nghiệm thu Repair đầy đủ bên dưới.

**Kiểm thử.** Hồi quy WSL đạt 341/341 test offline sau khi thêm phần BlaBlaCar, rồi thêm một test lọc sân bay. `git diff --check` sạch. Chưa commit.

**Giới hạn còn mở.**
- Phí đặt vé và số chỗ còn lại vẫn `unverified`.
- Phiên sạch bị 403 nên chưa kiểm chứng được khả năng khôi phục chuyến bằng link.

### Repair live BlaBlaCar và hồi quy Guide

**Thiết lập.** Edge CDP tại `http://127.0.0.1:63127` qua Windows Python. Ca đạt dùng Bruxelles ⇄ Paris ngày 28–30/12/2026, 2 người lớn. Sao chép Guide v1 vào thư mục tạm. Trên form thật, mô phỏng thay đổi thứ tự bằng cách chỉ cho phép chọn ngày sau khi chọn số khách. Replay v1 ở ca kiểm tra trước trả `repair_needed` với lý do `GUIDE_STEP_UNAVAILABLE` sau 14,05 giây, 0 Groq, 0 Tavily và giữ tab mở.

| Pha | Kết quả | Tổng nhóm | Groq / Tavily |
| --- | --- | ---: | ---: |
| Repair khứ hồi | `verified`, cả hai tab mở | 144,96 EUR | 5 / 0 |
| Replay hồi quy trên form gốc | `verified`, cả hai tab mở | 144,96 EUR | 0 / 0 |
| Replay hồi quy với thứ tự thao tác mô phỏng | `verified`, cả hai tab mở | 144,96 EUR | 0 / 0 |

**Guide và API.** Groq dùng ở chiều đi với 1.994 token đầu vào và 456 token đầu ra. Chiều về chạy lại bằng Python. Thứ tự mới là `origin → destination → passengers → departure_date → submit`. Hai lượt hồi quy chạy sau khi phiên controller của pha Repair đã đóng. Sau khi cả hai lượt đạt, hệ thống xuất `workflow_v2.json` trong thư mục tạm. Guide v1 chính thức và bản sao giữ nguyên nội dung. Thư mục tạm đã được dọn sau kiểm tra. B20 tiếp tục dùng Guide v1.

**Các lượt trước và chẩn đoán.** Ca 07–09/01/2027 học được thứ tự mới trong 5 lượt Groq nhưng dừng với `no_matching_carrier` khi chỉ có 29 chuyến hãng khác. Một lượt 28–30/12 trước đó dừng ở chiều Paris → Bruxelles với `BLABLACAR_CITY_OPTION_MISSING:origin`. Cả hai lượt đều giữ nguyên v1 và không xuất v2. Hai lượt chẩn đoán một chiều với 0 Groq không tái hiện lỗi. Trong lần Repair đạt và hai lượt hồi quy, log tạm ghi `Paris / France` được bộ lọc chấp nhận sau khoảng 1,6 giây kể từ khi bắt đầu thao tác ở ô điểm đi. Nguyên nhân lỗi cũ vẫn chưa xác định. Log tạm đã được dọn. Nhánh từ chối xuất v2 khi hồi quy thất bại đã đạt kiểm thử offline.

**Trạng thái.** B19 hoàn tất cho cả ba website. B20 còn cần nghiệm thu chuỗi Replay liên hãng. Giới hạn mở lại link, phí và số chỗ nêu trên vẫn giữ nguyên.

### Kế hoạch nghiệm thu B20

- B20 chạy hoàn toàn từ Guide `v1` đã lưu của cả ba hãng, **0 Groq, 0 Tavily**. Các bản `v2` (Repair) không dùng trong B20. `v2` chỉ sinh khi `v1` báo `repair_needed` vì website đổi giao diện.
- Thứ tự: Eurostar → Accor → BlaBlaCar → Eurostar → BlaBlaCar, dùng `--mode replay`, ngày và tuyến khác lần Learn. Accor dùng `--stay-json` hoặc `--hotel-url` 1937, không chạy lại Research.
- Chạy replay trong tiến trình không có `GROQ_API_KEY` và `TAVILY_API_KEY`.
- Mỗi lượt kiểm tra: đúng Guide của hãng, đúng tab, ngày, số khách, dữ liệu mới, hash Guide trước và sau không đổi, tab bàn giao còn mở, dừng trước đặt chỗ và thanh toán.
- Eurostar lượt 4 phải thử lại B19.5 trong phiên sạch với mã tàu bốn chữ số và hạng Standard cả hai chiều. Accor đối chiếu từ `StayCandidate` đến tổng kỳ ở. BlaBlaCar lượt 5 chứng minh tính độc lập sau Eurostar.
- Nếu gặp CAPTCHA, 403 hoặc phiên tạm dừng, dừng theo B07 và giữ tab cho người dùng.
- Ghi vào SPEC.md và PLAN.md: lệnh, đầu vào, kết quả, số lượt API, cách mở lại, can thiệp thủ công. Đánh dấu B08, B10, B13, B14 khi đủ bằng chứng.
- Repair BlaBlaCar đã đạt. Bắt đầu B20 theo thứ tự trên.

## B20 — Lượt nghiệm thu liên hãng đầu tiên

Chạy tuần tự trên Windows Python + Edge CDP cổng 63127, mỗi hãng bằng CLI B19 với `--mode replay`. Loại `GROQ_API_KEY` và `TAVILY_API_KEY` khỏi môi trường tiến trình. Accor và BlaBlaCar chỉ định `--guide-version 1`. Eurostar tự chọn bản mới nhất, tại thời điểm chạy thư mục chỉ có v1. Không chạy lại Research. Cả ba SHA-256 Guide v1 khớp trước và sau.

| Lượt | Ca, 2 người lớn | Kết quả | Bàn giao và API |
| --- | --- | --- | --- |
| 1 · Eurostar | Bruxelles-Midi ⇄ Paris Gare du Nord, 14–16/01/2027 | Exit 1, `attach_failed`. Edge CDP thiếu tab Eurostar phù hợp. | Dừng trước Replay, chưa có báo giá. |
| 2 · Accor | StayCandidate `src_1`, ibis Paris Gare de Lyon Ledru Rollin 12th (1937), 15–17/01/2027, 1 phòng | Exit 0, `verified`, 313,57 EUR toàn kỳ. Giá thẻ và chi tiết khớp, thuế và phí đã gồm. Địa chỉ B12 vẫn `unverified`. | Tab mở, phiên sạch khôi phục tra cứu. Tiếp tục trong tab đang mở. 0 Groq / 0 Tavily. |
| 3 · BlaBlaCar | Bruxelles ⇄ Paris, 28–30/12/2026 | Exit 0, `verified`. OUIBUS 1698 (59,98 EUR) và 1661 (84,98 EUR), tổng nhóm 144,96 EUR. Phí `unverified`. | Hai tab khớp và còn mở. Phiên sạch trả 403 ở cả hai chiều. Tiếp tục trong tab đang mở. 0 Groq / 0 Tavily. |
| 4 · Eurostar | Paris Gare du Nord ⇄ Bruxelles-Midi, 15–17/01/2027 | Exit 1, `repair_needed` ở bước `open_outbound_calendar` với `CONTROL_UNAVAILABLE`, sau khi chọn tuyến và xác nhận khách. | Tab còn mở. Chưa đủ bằng chứng B19.5 cho mã tàu và hạng Standard hai chiều. 0 Groq / 0 Tavily. |
| 5 · BlaBlaCar | Paris ⇄ Bruxelles, 28–30/12/2026 | Tiến trình treo vài phút và được dừng riêng (exit -1), không có JSON kết quả. | Không đóng tab để cưỡng chế dừng. Tiến trình chạy Replay với khóa API đã bỏ, không có bộ đếm từ JSON để đối chiếu. |

Can thiệp duy nhất trước lượt 4 là mở tab Eurostar `https://www.eurostar.com/fr-fr` trên Edge CDP. Hai lượt Accor và BlaBlaCar hoàn tất liên tiếp với đúng Guide, đầu vào và báo giá mới. **B20 chưa đạt**, chưa xác minh được tính độc lập đủ ba hãng. Cần xử lý bước lịch Eurostar và tìm nguyên nhân lượt 5 treo trước khi chạy lại đủ chuỗi. Giữ Guide v1 và chưa chuyển Task 16.

### B20 — Chạy lại trên hồ sơ Edge mới với log chẩn đoán

Giữ nguyên năm ca và thứ tự của lượt đầu, dùng Guide v1 qua CDP cổng 63127. Bỏ biến Groq/Tavily khỏi môi trường tiến trình. Ghi log kết nối, thao tác và bàn giao, với giới hạn 155 giây mỗi lượt. SHA-256 của cả ba Guide không đổi sau từng lượt. Bộ đếm cả năm lượt đều là 0 Groq và 0 Tavily.

| Lượt | Kết quả |
| --- | --- |
| 1 · Eurostar | Trước khi chạy, CDP có 0 tab trang chính Eurostar. Mở đúng 1 tab `/fr-fr`, kết nối thành công. Replay dừng ở `select_origin` với `CONTROL_UNAVAILABLE` và trả `repair_needed`. Tab còn mở. |
| 2 · Accor | Kết nối thành công. `browser_unavailable` với `ACCOR_COOKIES_PERSISTED:cookies`. Tab còn mở. |
| 3 · BlaBlaCar | Form chạy xong, `read_blablacar_leg` gặp `BLABLACAR_HTTP_403` và chuyển sang `HANDED_OFF`. Tab còn mở. |
| 4 · Eurostar | Tìm đúng 1 tab `/fr-fr`, kết nối thành công. Lỗi `select_origin` lặp lại. Chưa tới bước xác minh mã tàu và hạng vé trong phiên sạch. |
| 5 · BlaBlaCar | `verified`, chuyến 51111 (59,98 EUR) và 1430 (49,98 EUR), tổng nhóm 109,96 EUR. Hai tab khớp và còn mở. Phiên sạch trả HTTP 403 hai chiều nên bàn giao tab hiện tại. |

Lỗi treo BlaBlaCar của lượt trước chưa tái hiện. Mốc ghi stack sau 50 giây ở lượt 5 cho thấy Playwright đang chờ trong một thao tác form chiều về. Thao tác sau đó tiếp tục và cả lượt thoát 0. Mốc này tính từ đầu tiến trình. B20 vẫn mở vì chưa xác minh được tính độc lập đủ ba hãng.

### B20 — Chạy lại sau bản sửa cookie Eurostar và Accor

Chạy đủ năm lượt theo thứ tự trên hồ sơ Edge CDP mới tại cổng 63131. Dùng Guide v1 và chế độ Replay khi đã bỏ cả hai biến API. Mọi lượt ghi 0 Groq, 0 Tavily. SHA-256 của cả ba Guide không đổi sau từng lượt.

| Lượt | Kết quả |
| --- | --- |
| 1 · Eurostar, Bruxelles ⇄ Paris 14–16/01/2027 | Exit 0, tàu 9300 và 9329, Standard, tổng nhóm 176,00 EUR. Phiên sạch HTTP 200, bàn giao tab gốc. Phí chưa xác minh. |
| 2 · Accor 1937, 15–17/01/2027 | Exit 0, xử lý cookie trên hồ sơ mới, xác minh 313,57 EUR cho 1 phòng và 2 người, đã gồm thuế phí. Bàn giao tab gốc. |
| 3 · BlaBlaCar, Bruxelles ⇄ Paris 28–30/12/2026 | Exit 1, `handoff`. Log `MAIN_DOCUMENT 403 /trip` ghi tại `read_blablacar_leg` chiều đi, sau khi form hoàn tất và bộ đọc đã chọn chuyến từ kết quả. Dừng tại trang chi tiết, giữ tab. Chưa tới phép thử mở lại trong phiên sạch. |
| 4 · Eurostar, Paris ⇄ Bruxelles 15–17/01/2027 | Exit 0, tàu 9393 và 9320, Standard, tổng nhóm 176,00 EUR. B19.5 trả HTTP 200 trong phiên sạch và bàn giao tab gốc vì không xác minh được khôi phục lựa chọn hai chiều. Phí chưa xác minh. |
| 5 · BlaBlaCar, Paris ⇄ Bruxelles 28–30/12/2026 | Exit 0, chuyến 51111 (59,98 EUR) và 1430 (49,98 EUR), tổng nhóm 109,96 EUR. Hai lượt mở /trip trên tab gốc đều HTTP 200. Hai phép thử mở lại phiên sạch đều HTTP 403. Hai tab khớp và còn mở. |

B20 đạt 4/5. Chuỗi cho thấy Accor và BlaBlaCar đổi đúng Guide và đầu vào khi chạy xen kẽ với Eurostar. Lượt 4 vẫn chạy được sau khi BlaBlaCar bàn giao ở lượt 3 và lượt 5 xác minh được vé sau Eurostar. Lượt 3 được kiểm tra riêng bên dưới.

## Chốt B20 — nghiệm thu Browser Agent trong phạm vi MVP

**Quyết định của Quý.** Chấp nhận giới hạn HTTP 403 của BlaBlaCar và giữ B07. B20 hoàn tất với 4/5 lượt xác minh thành công trong cùng chuỗi, 1/5 lượt bàn giao đúng khi bị chặn. Lượt 3 chạy riêng sau đó đã xác minh được giá. Kết quả chạy riêng được ghi độc lập để giữ đúng tỷ lệ của chuỗi.

### Đối chiếu lượt 3 và lượt 5

- Trong chuỗi, lượt 3 đã đọc kết quả và chọn chuyến 1698. Trang chi tiết `/trip` trả 403 ở chiều Bruxelles → Paris. Agent dừng, giữ tab và trả `handoff` với lý do `BLABLACAR_HTTP_403`. Lúc kiểm tra lại, tab ghi nhận một lần tải lại HTTP 200. Chưa xác định được nguyên nhân từ chối ban đầu.
- Lượt 4 Eurostar tiếp tục thành công sau bàn giao. Lượt 5 BlaBlaCar chạy đúng tuyến đảo chiều với các chuyến 51111 và 1430. Cả hai trang chi tiết trên tab gốc trả 200. Hai phép thử mở lại trong phiên sạch trả 403. Các lượt xen kẽ dùng đúng Guide và đầu vào từng hãng, không ghi đè Guide v1.
- Khi chạy riêng lượt 3, hai trang chi tiết trên tab gốc đều trả 200. Chuyến 1698 ngày 28/12/2026 có giá nhóm 59,98 EUR, chuyến 1661 ngày 30/12/2026 có giá nhóm 84,98 EUR. Tổng khứ hồi 2 người lớn **144,96 EUR**, `verified`, exit 0. Cả hai tab còn mở. Phiên sạch trả 403 cho cả hai link, tiêu đề `blablacar.fr`. Log tạm không thu được thông báo lỗi cụ thể hay mã request. Giả thuyết về cơ chế chống tự động hóa chưa được xác nhận.
- Lệnh tái lập ca riêng từ Windows Python với Edge CDP đang mở, bỏ hai biến API khỏi tiến trình và dùng Guide v1 như trong chuỗi. Kết quả ghi nhận 0 Groq, 0 Tavily, SHA-256 v1 giữ nguyên.

```powershell
python -B scripts/run_blablacar_b19.py http://127.0.0.1:63131 --mode replay --guide-version 1 --origin Bruxelles --destination Paris --outbound 2026-12-28 --inbound 2026-12-30 --adults 2
```

### Quy tắc bàn giao giữ cho Task 16

1. **B07 trên luồng tra cứu chính.** Khi gặp 403, CAPTCHA hiển thị hoặc phiên tạm dừng, dừng thao tác trên phiên bị chặn, ghi lý do và giữ tab cho người dùng. Không tự thử lại, gọi Repair hay gán trạng thái hết vé. Chỉ tiếp tục khi website cho phép và người dùng trả quyền theo B07.
2. **B13 trong phiên sạch.** Nếu chỉ phép thử mở lại bị 403, ghi `reopen_status = unverified`. Giữ báo giá đã xác minh trên tab gốc. Chỉ hiển thị **Tiếp tục trong tab đang mở** khi tab còn mở và khớp lựa chọn. Không gắn nhãn **Đặt vé** khi thiếu bằng chứng khôi phục.
3. **Task 16 — Supervisor.** Bắt đầu 16a bằng cách mở rộng TripState tương thích JSON cũ. Tách trạng thái báo giá, mức xác minh phí và khả năng mở lại. Giữ phiên trình duyệt ngoài JSON. Nếu một hãng bàn giao trước khi xác minh giá, giữ kết quả hợp lệ của các hãng khác và phân biệt thiếu giá với giá bằng 0.

## Hợp đồng báo giá cho Task 16a và 18a

Mốc thiết kế trước khi triển khai. Đọc cùng phần Chốt B20, Task 16 và 18a trong PLAN.md. Dùng lại `OfferValidation`, `OfferQuote`, `OfferFee` trong `browser/validation.py` và `ReopenDecision` trong `browser/reopen.py`.

### 16a — dữ liệu Supervisor lưu vào TripState

- `TripState.offers` là danh sách báo giá, mặc định rỗng khi đọc JSON cũ. `StateUpdate.offers` bị bỏ qua khi không truyền. Khi có dữ liệu, cập nhật theo `offer_id` ổn định trong kế hoạch, giữ kết quả hãng khác. Chưa có bản ghi cho yêu cầu nghĩa là chưa chạy.
- Mỗi bản ghi có `offer_id`, `provider` (eurostar, blablacar, accor), `status` (verified, partial, handoff, unavailable, error), `reason` tùy chọn, `items`, `reopen` tùy chọn và `reopen_status` (verified, search_verified, unverified). B07 giữ phần đã xác minh khi chiều còn lại bị chặn. Chỉ lưu URL nguồn đã làm sạch, thời điểm tra và quyết định mở lại. Tab, cookie, khóa và phiên CDP nằm ngoài JSON.
- Mỗi phần tử `items` có `scope` (outbound, inbound, stay), `details` tương ứng TicketDetails hoặc StayDetails và `validation: OfferValidation`. Giá theo đêm dùng thêm `night` là ngày bắt đầu đêm đó. Giữ nguyên nguồn, đơn vị, tiền tệ, tình trạng chỗ và từng kiểm tra B12. Giá đã xác minh có thể đi kèm phí hoặc địa chỉ chưa xác minh. Thiếu giá dùng null, số 0 là giá hợp lệ.

### 18a — giao diện tính giá độc lập cho Cursor

- Chỉ sở hữu `src/travel_planner/pricing.py` và `tests/test_pricing.py`. Python thuần, test offline. Codex phụ trách state, chuyển dữ liệu, Supervisor, tích hợp và tài liệu chung. Không phụ thuộc model mới của 16a.
- `normalize_ticket(outbound, inbound, *, adults)` nhận hai `OfferValidation | None` của cùng phương án. `per_adult` nhân số người đúng một lần, `per_party` giữ nguyên. Cộng hai chiều cùng tiền tệ sau khi chuẩn hóa.
- `normalize_stay(*, stay, nightly, check_in, check_out, rooms)` nhận một `OfferValidation | None` cho toàn kỳ hoặc mapping ngày → OfferValidation cho từng đêm. `per_stay` đã bao gồm cả kỳ và nhóm. `per_room_night` cộng đủ từng đêm từ check-in đến trước check-out rồi nhân số phòng. Chọn duy nhất một cách tính, từ chối ngày trùng từ bước chuyển dữ liệu.
- Hai hàm trả `NormalizedPrice(amount, currency, status, fees_status, reason)` do 18a định nghĩa. Dùng Decimal, tiền tệ gốc, trạng thái verified / unverified / mismatch. Thiếu dữ liệu, hết chỗ, sai đơn vị, khác tiền tệ hoặc kiểm tra mismatch thì không xuất tổng xác minh, amount=null và nêu lý do. Chỉ xác minh tổng khi các giá thành phần đã được xác minh. Phí theo dõi riêng, giữ unverified nếu thiếu bằng chứng. Không cộng lại phí đã gồm. 18b xử lý ngân sách.
- Ca kiểm thử tối thiểu cho 2 người gồm Eurostar (49 + 39) × 2 = 176 EUR, BlaBlaCar 59,98 + 84,98 = 144,96 EUR, Accor 313,57 EUR toàn kỳ, hai đêm khác giá, thiếu chiều về, thiếu đêm, giá 0, sai tiền tệ, hết chỗ và phí chưa xác minh.

### Quyết định tích hợp 16a, 18a và 16a.1

- Lưu nhiều phương án cùng hãng bằng offer_id riêng để Optimizer ghép sau. Mỗi cập nhật thay toàn bộ bản ghi cùng ID, kể cả khi bàn giao phải truyền lại phần đã xác minh. Mỗi phương án vé có tối đa một mục mỗi chiều, mỗi phương án phòng dùng giá toàn kỳ hoặc các đêm riêng biệt.
- Cho phép đề xuất khi giá đã xác minh và phí chưa rõ. Với ngân sách di chuyển 200 EUR, giao diện hiển thị **Eurostar · 176 € khứ hồi cho 2 người**. Còn dư 24 € theo giá đang hiển thị. Có thể phát sinh thêm phí khi đặt vé. Evaluator giữ cảnh báo cho đến khi xác minh đủ phí.
- Dùng SQLite local ở 16a.1. Hoãn Supabase tới giai đoạn nhiều người dùng. Khi khôi phục cần kiểm tra lại tab trước khi bàn giao B13.

16a dùng StateUpdate và apply_update trong state.py. OfferItem.from_browser loại query và fragment trước khi lưu nguồn. Khi cập nhật, gửi đủ các mục của phương án cần thay. Chuỗi JSON cũ có offers mặc định rỗng.

16a đã đạt 346 test offline toàn dự án, loại test_api.py cần Groq. 18a đạt 21 test riêng trong worktree Cursor, đã tích hợp qua normalize_offer.

### 16a.1 — Lưu chuyến đi cục bộ bằng SQLite

- Một người dùng trong WSL. TripRepository mặc định tạo `~/.local/share/travel-planner/trips.sqlite3` khi khởi tạo lần đầu. File nằm ngoài Git, không mã hóa. Chỉ lưu dữ liệu chuyến đi, không đưa cookie, token, khóa API, thông tin CDP hay log thô vào TripState.
- Bảng trips lưu UUID, revision, JSON TripState và thời điểm tạo/cập nhật UTC. PRAGMA user_version quản lý phiên bản database, hiện là 1. Sao lưu khi đóng kết nối trước khi nâng cấp. Từ chối mở phiên bản mới hơn.
- create_trip tạo revision 1. list_trips trả ID theo lần cập nhật gần nhất. get_trip đọc qua TripState.from_saved_json, tương thích dữ liệu cũ thiếu offers. update_trip thay toàn bộ trạng thái. Khi Supervisor chạy ở 16d, gọi checkpoint với StateUpdate sau mỗi bước quan trọng và dùng SavedTrip vừa trả về cho bước sau. Lỗi một hãng vẫn giữ kết quả hãng khác.
- update_trip và delete_trip kiểm tra ID và revision trong cùng câu SQL. Nếu gặp RevisionConflict, đọc lại và đối chiếu trước khi ghi tiếp. Không tự ghi đè.
- Khi đọc lại, báo giá là bằng chứng tại thời điểm thu thập. Kiểm tra giá trước khi coi là giá hiện tại. Đặt reopen_status về unverified và bỏ quyết định current_tab. Chỉ bàn giao B13 sau khi kiểm tra lại phiên thực tế.

### Hướng mở rộng Supabase khi cần nhiều tài khoản hoặc đồng bộ thiết bị

- Giữ giao diện repository và thêm triển khai PostgreSQL. Dùng Supabase Auth, ban đầu email và mật khẩu, có thể thêm Google OAuth. Dùng publishable key và phiên người dùng. Không cấp service_role cho ứng dụng khách.
- Migration tạo trips với UUID, owner_id tham chiếu auth.users, state JSONB, schema_version cho JSON, revision và timestamps UTC. Bật RLS cho từng thao tác, đối chiếu auth.uid() với owner_id cả khi đọc và ghi, chặn đổi chủ và truy cập ẩn danh.
- Chỉ chuyển chuyến local khi người dùng chọn tài khoản đích. Giữ bản sao SQLite để phục hồi, đối chiếu ID, số chuyến và báo giá sau nhập. Kiểm thử hai tài khoản, người chưa đăng nhập và ghi đồng thời. Chỉ tách offers hoặc itineraries khi có nhu cầu truy vấn riêng.

## Task 16 và 18 — làm song song sau B20

Sau khi chốt B20, Quý giao Codex làm Task 16 trên repo chính `/home/quy/projects/travel-planner` và Cursor làm Task 18 trên worktree `/home/quy/projects/travel-planner-pricing`. Hai bên dùng chung hợp đồng `OfferValidation` → `NormalizedPrice`. SQLite local thay Supabase ở 16a.1. Chi tiết lộ trình nằm trong [PLAN_TASK_16_18.md](PLAN_TASK_16_18.md). Mã 16b–16d, 18b và các bản sửa live hiện còn trên thư mục làm việc, chưa commit.

### Phân công đã chốt

| Việc | Phụ trách | Phạm vi file |
|---|---|---|
| 16a TripState, 16a.1 SQLite, 16b–16d Supervisor, tài liệu chung | Codex cùng Quý | `state.py`, `trip_repository.py`, `supervisor.py`, `providers.py`, `diagnostics.py`, test tích hợp, `PLAN.md`, `SPEC.md` |
| 18a chuẩn hóa giá, 18b ngân sách | Cursor | `pricing.py`, `test_pricing.py`, rồi `budget.py`, `test_budget.py` trên worktree riêng |
| Review, tích hợp, hồi quy | Codex | Ghép 18a vào `main`, đối chiếu 18b với dữ liệu 16a |

Quyết định đi kèm: lưu nhiều phương án cùng hãng; vẫn đề xuất khi giá đã xác minh mà phí chưa rõ, kèm cảnh báo; dự phòng bằng **10% ngân sách ban đầu của cả nhóm**.

### 16a, 18a và 16a.1 — đã commit trên `main`

- **16a** (`7c3909c`): `TripState.offers` lưu nhiều `TripOffer`, cập nhật theo `offer_id`, giữ kết quả hãng khác khi một hãng bàn giao. JSON cũ thiếu `offers` đọc được. Phân biệt chưa chạy, thiếu giá và giá 0.
- **18a** (`1f4a9e2`, merge `908f37a`): Cursor viết `normalize_ticket`, `normalize_stay` và `NormalizedPrice`. Codex thêm `normalize_offer` (`56d31ee`) để tính trực tiếp từ báo giá đã lưu, kiểm tra số khách, số phòng và tình trạng chỗ.
- **16a.1**: `TripRepository` SQLite local, revision khi sửa hoặc xóa. Khi đọc lại, bỏ `current_tab` và đặt `reopen_status` về `unverified`. Ý tưởng Supabase giữ ở mục trên cho giai đoạn nhiều tài khoản.

### 18b — tính ngân sách một phương án

Cursor triển khai `calculate_option_budget` trên `cursor/task18b`. Hàm nhận một vé và một phòng đã chọn, số người, số phòng, ngân sách nhóm, `local_fare`, ăn uống và hoạt động. Dùng lại `normalize_offer`. Đổi `local_fare.total_cents` sang EUR đúng một lần. Cộng phí bắt buộc đã biết và chưa gồm đúng một lần. Dự phòng 10% ngân sách ban đầu.

Ví dụ nghiệm thu: ngân sách 500 €, chi 446 €, dự phòng 50 €, còn 4 €. Vừa đủ khi tổng gồm dự phòng bằng 500 €. Vượt 0,01 € khi tổng là 500,01 €. Thiếu chiều về, giá “từ”, hoặc phí chưa rõ thì giữ tổng phần đã biết và để ngân sách **chưa xác nhận**. Hoạt động 0 € vẫn hợp lệ.

Khi chỉ còn phí chưa xác minh, vẫn giữ giá hiển thị và cảnh báo: **“{Hãng} · Chưa xác minh đầy đủ các khoản phí. Có thể phát sinh thêm phí khi đặt vé/phòng.”** `within_budget` để trống cho đến khi đủ bằng chứng phí.

Bản trên repo chính đã có 15 test `test_budget.py`. Worktree Cursor còn thêm đơn vị phí `"group"` để cộng phí Eurostar đúng một lần. Repo chính chưa có đơn vị này. Supervisor chưa gọi `calculate_option_budget`. Giao diện cảnh báo thuộc Task 23b.

### 16b–16d — Supervisor đã nối, chưa nghiệm thu đủ

`run_trip()` tạo hoặc mở chuyến SQLite rồi gọi `supervise()`. Thứ tự: Research, Accor theo từng chỗ ở, vé nội thành, Eurostar, BlaBlaCar. Replay dùng Guide v1. Research tối đa 2 lượt Tavily trong hạn mức chung 6. Transport gọi `find_transport(..., max_searches=0)` nên không dùng Tavily tìm vé. `TripState` theo dõi `completed_steps`, `groq_calls`, `browser_steps`, `elapsed_seconds` và `searches_used`. Mỗi bước quan trọng ghi SQLite. Bước đã xong không chạy lại khi tiếp tục. Hủy giữa chừng lưu phần đã có.

Khi Accor, Eurostar hoặc BlaBlaCar trả `handoff`, Supervisor giữ offer đó và đi tiếp hãng khác. Accor dừng các chỗ ở còn lại sau lần bàn giao đầu. Adapter Replay:

- Accor nhận URL chỗ ở từ Research, mặc định 1 phòng khi Research thiếu `room_count`, chỉ nhận URL `all.accor.com`.
- Eurostar tự mở tab riêng mỗi lần chạy (`new_tab=True`) vì `attach_provider()` trước đó đòi đúng một tab `/fr-fr` có sẵn.
- BlaBlaCar đổi `brussels` thành `Bruxelles` khi cần.

Windows chạy Supervisor qua Edge CDP `http://127.0.0.1:<port>`. WSL không tới được loopback Windows. Khi Supervisor chạy trên Windows, Tavily đi qua `tavily_bridge.search_in_wsl`: WSL gọi Tavily, trả JSON `SearchResponse`, Windows đọc lại. Cách này sửa lỗi chuyển `SearchResponse` thành từng `tuple` rồi gọi `model_dump()`.

Logging JSON lâu dài nằm ở `diagnostics.py`: vị trí exception đã lọc, lý do bàn giao, kết quả B12 từng chiều, tiêu chí còn chặn `partial`. Ảnh Accor chỉ ghi khi đặt `ACCOR_DIAG_DIR`. Ảnh Eurostar khi lỗi chỉ ghi khi đặt `EUROSTAR_ERROR_SCREENSHOT=1`.

Luồng mặc định **vẫn gọi GTFS** trong `find_transport`. Tiêu chí 16c “0 GTFS” chưa đạt trên code hiện tại. Task 14 trong PLAN.md vẫn ghi GTFS sẽ tắt ở luồng chính.

### Sửa live trong lúc nối Supervisor

Các lượt dưới đây chạy Guide v1, Replay 0 Groq / 0 Tavily trừ khi ghi khác. SHA-256 Guide v1 giữ nguyên: Accor `46481d57…d741`, Eurostar `2a23c57f…b4dc`, BlaBlaCar `d2a196e1…4a4f`.

**Eurostar `partial`.** Workflow trả `verified` khi tổng khứ hồi khớp. Supervisor đòi mọi mục B12 `verified`. Cả hai chiều thường còn `fees = unverified`, nên offer thành `partial`. Quý chốt giữ `partial` trong trường hợp này, vẫn đề xuất giá hiển thị và cảnh báo phí. Live Bruxelles ⇄ Paris 28–30/12/2026 từng ra 82 € + 95 € mỗi người, và các lượt khác 354 € cho 2 người tùy ngày tra.

**Eurostar tab.** Lần Supervisor đầu dừng `RuntimeError` vì Edge có 0 tab khớp `/fr-fr`. Sau khi tự mở tab, một lượt dừng `CONTROL_UNAVAILABLE` ở bước 2. Năm lượt live sau đó đều qua 12 bước. Nguyên nhân `CONTROL_UNAVAILABLE` chưa tái hiện nên chưa kết luận. Log thao tác và ảnh lỗi đã thêm để lần sau bắt được.

**Accor form và tóm tắt.** `wait_for_load_state("load", timeout=6000)` đã có từ B19. Ở cửa sổ khoảng 760 px, Accor giấu `#booking-form` sau nút `#booking-trigger` (“See rates”). Controller nay bấm nút đó khi form chưa hiện hoặc bị ẩn, tối đa một lần mỗi bước đang chờ. Cookie từ chối được chờ biến mất tối đa 3 giây. Trên giao diện hẹp, tóm tắt đọc ngày/tháng trên thanh tìm kiếm compact, đối chiếu năm qua URL, rồi kiểm tra số đêm, số khách và 1 phòng. Ba lượt live sau bản sửa đều tới B12. Hai lượt có log B12 ghi tên Research “Hotel de 3 estrellas ALL” lệch tên trang **ibis Paris Gare du Nord TGV**, nên offer vẫn `partial`.

**BlaBlaCar.** HTTP 403 trên `/trip` vẫn xảy ra không đều, đúng giới hạn đã chấp nhận ở B20. Khi 403, dừng và bàn giao B07, giữ tab, không thử lại, không Repair, không gán hết vé. Một lượt Supervisor trước đó workflow hai chiều `verified` nhưng B12 còn `unverified`; log mới ghi `blocking_checks`. Lượt live 25/12/2026 02:50 giờ Việt Nam gặp `BLABLACAR_HTTP_403` ở chiều đi sau 7 bước, offer `handoff`, chưa có giá.

**Groq HTTP 400 và Accor `browser_unavailable`.** Một lượt Research nhận HTTP 400 tại `chat.completions.create()`, trước khi Python đọc JSON. Lượt sau Groq trả thành công. Nội dung 400 lần đó không được lưu nên chưa chốt nguyên nhân. `browser_unavailable` cũ cũng thiếu thông báo Playwright gốc. Các lượt Accor sau đó cho thấy thiếu form do nút “See rates”, không phải do chờ `load` quá ngắn.

### Lượt Supervisor live 25/12/2026

Chạy Windows Python, Edge CDP `http://127.0.0.1:9222`, Guide v1 Replay. Hành trình Bruxelles → Paris, 28–30/12/2026, 2 người lớn, ngân sách 800 €. Research dùng Groq và Tavily. Kết thúc khoảng 02:50 giờ Việt Nam, khoảng 82 giây. Guide v1 không đổi.

| Hạng mục | Kết quả |
|---|---|
| Research | **3 Groq, 2 Tavily.** Chỗ ở *Relais Du Louvre Hotel Paris*, URL `https://bedandbreakfast-paris.com/relais-du-louvre-hotel-paris`. Điểm đến *Louvre Museum*. Ẩm thực trống, lý do không có ứng viên kèm nguồn. Chỗ ở thiếu ngày, số phòng, số khách và giá. |
| Accor | `accor-0` ghi `ValueError` trước khi mở tab. URL Research không thuộc `all.accor.com`. Supervisor đi tiếp các bước sau. |
| Vé nội thành | GTFS 64 chuyến đi / 59 chuyến về. `local_fare` ước tính **34,60 €**, gồm phí hỗ trợ 4,00 €. Giả định 2 lượt metro/người/ngày, vùng 1. |
| Eurostar | Workflow `verified`, Supervisor `partial` vì phí chưa xác minh. Đi 28/12 tàu 9300 lúc 06:03, **82,00 €/người**. Về 30/12 tàu 9303 lúc 06:22, **95,00 €/người**. Tab kết quả còn mở. |
| BlaBlaCar | HTTP 403 chiều đi, `BLABLACAR_HTTP_403`, 7 bước. Bàn giao B07, offer `handoff`, chưa có giá. Tab trip Bruxelles → Paris 28/12 còn mở. |

Bộ đếm Supervisor: **3 Groq, 2 Tavily, 19 bước trình duyệt**. Replay trình duyệt không gọi thêm Groq. Chưa tính tổng chuyến vì thiếu giá phòng và giá BlaBlaCar. SQLite lưu đủ `research`, `accor-0`, `local`, `eurostar`, `blablacar`.

### Kiểm thử offline tại thời điểm ghi

`PYTHONPATH=src:.:tests`, loại `test_api.py` vì cần khóa Groq, Chromium dùng thư viện trong `~/.cache/travel-planner-chromium-libs`. **396/396 đạt** trong 62,3 giây. Gồm 23 test pricing, 15 test budget, 5 test repository, 4 test supervisor và 2 test diagnostics.

### 16b.1–16b.2 — Trace Research live 25/12/2026

Giữ nguyên prompt, Tavily không giới hạn domain, và Research vẫn chấp nhận nguồn ngoài Accor. Trace chỉ ghi truy vấn, host, `source_id` và `accor_eligible` theo `extract_accor_hotel()`. Không ghi API key, cookie, prompt hay nội dung trang.

Chạy Research trên WSL, cùng hành trình Bruxelles → Paris, 28–30/12/2026, 2 người lớn, ngân sách 800 €. Kết thúc khoảng 04:21 giờ Việt Nam, khoảng 4,9 giây. **3 Groq, 2 Tavily.**

| Lượt | Truy vấn Groq gửi Tavily | Nguồn trả về | Accor hợp lệ |
|---|---|---|---|
| 1 | `Paris hotel 2026-12-28 to 2026-12-31 budget 200 per night 2 adults` | `www.hotels-paris.info`, `hotelmonitor.co.uk`, `www.travelarbitrage.net` | 0/3 |
| 2 | `Eiffel Tower ticket price December 2026` | `www.francophilesanonymes.com`, `travelpander.com`, `eiffel-tower-paris.com` | 0/3 |

Groq chọn `src_1` và `src_3` làm chỗ ở. Cả hai là bài viết giá/khu vực khách sạn, không phải trang khách sạn Accor. `eligible_accor_count = 0`, `selected_accor_count = 0`, lý do `UNSUPPORTED_STAY_SOURCE`. Dining trống. Attractions giữ Eiffel Tower.

Kết luận cho 16b: lượt này Groq tạo truy vấn khách sạn chung, Tavily không trả Accor, nên Groq không có nguồn Accor để chọn. Research vẫn nhận URL ngoài Accor. Bước lọc nguồn thuộc 16b.3, chưa làm trong lượt này.

### Việc còn lại trước khi chốt Task 16 và 18

1. Research cần trả URL `all.accor.com` thì 16b mới tra được phòng trên live. Trace 25/12/2026 cho thấy Groq hỏi khách sạn chung và Tavily không trả Accor. Còn giới hạn nguồn tìm khách sạn và kiểm tra URL bằng Python (16b.3–16b.4). Khi Accor lỗi, Research vẫn phải giữ chỗ ăn, điểm chơi và nguồn hợp lệ.
2. Chốt 16c: Eurostar và BlaBlaCar đã nối; một hãng 403 vẫn giữ hãng kia. Còn quyết định GTFS trên luồng mặc định cho khớp tiêu chí 0 GTFS, hoặc sửa tiêu chí nếu giữ GTFS.
3. 16d đã chạy tuần tự, đếm API và lưu SQLite trên live. Còn kiểm tra tiếp tục chuyến đã lưu mà không gọi lại bước xong, và nối tính ngân sách 18b vào kết quả Supervisor.
4. 18b đã có hàm và test. Còn đưa đơn vị phí `"group"` từ worktree Cursor sang repo chính nếu Eurostar trả phí theo nhóm, rồi gọi hàm này sau khi có đủ giá vé và phòng.
5. Accor live vẫn có thể `partial` khi tên Research lệch tên trang. Phí Eurostar và BlaBlaCar thường còn `unverified`.
6. Sau khi các mục trên đạt, cập nhật PLAN.md đánh dấu 16b–16d và 18b, rồi chuyển sang **21a**.
