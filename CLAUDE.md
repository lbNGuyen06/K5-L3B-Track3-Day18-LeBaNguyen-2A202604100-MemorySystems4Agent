# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Repo này là gì

Đây là một bài lab cá nhân có chấm điểm (Track3 Day18, "Memory Systems for AI Agent"). Học viên điền các TODO trong một scaffold cố định để xây hai agent chạy offline — Baseline (chỉ nhớ trong thread) và Advanced (có hồ sơ `User.md` bền vững + compact memory) — rồi chạy benchmark. Tài liệu, comment trong code và hướng dẫn lab đều bằng tiếng Việt. Phần bắt buộc không cần API key, mạng, GPU hay database.

## Lệnh thường dùng

Thiết lập từ thư mục gốc của repo (ví dụ PowerShell; bash: `python3 -m venv .venv && source .venv/bin/activate`):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r lab/config/requirements.txt
```

Chạy test qua `lab/tools/test_lab.py`, không chạy `pytest` trần. File cấu hình pytest nằm ở `lab/config/pytest.ini`, nên `pytest` chạy trực tiếp ở root sẽ không đọc file này. Wrapper còn kiểm tra manifest FROZEN trước và ép chế độ offline.

```powershell
python lab/tools/check_frozen.py                              # kiểm tra file được khóa so với FROZEN.sha256
python lab/tools/test_lab.py --smoke -q                       # chỉ test hạ tầng + frozen (scaffold ban đầu qua được: 20 test)
python lab/tools/test_lab.py lab/tests/autograder -q          # test chấm cố định
python lab/tools/test_lab.py lab/tests/student -q             # 4 test cá nhân của học viên
python lab/tools/test_lab.py -q                               # chạy tất cả
python lab/tools/test_lab.py lab/tests/autograder -m cp1 -q   # một checkpoint (marker cp1..cp5)
python lab/tools/test_lab.py lab/tests/student/test_agents.py::test_cross_session_recall -q   # một test
python lab/src/benchmark.py                                   # bảng benchmark Standard + Stress
```

Khi các TODO chưa được hoàn thiện, test student và phần lớn test autograder sẽ lỗi `NotImplementedError`. Đây là trạng thái ban đầu bình thường (README cũng nói vậy), không phải lỗi cài đặt.

## Kiến trúc (nhìn tổng thể)

**Hợp đồng chung.** Hai agent đều nhận `(config, force_offline)` và có `reply(user_id, thread_id, message)`, trả về dict có key `"response"` là chuỗi. Các bộ đếm là số nguyên không âm, và thread chưa từng có lượt nào thì trả 0. Tên interface, chữ ký và các field của `LabConfig` phải giữ nguyên như scaffold; `docs/contracts.md` là đặc tả chi tiết những gì test và benchmark phụ thuộc vào.

**Các lớp memory** (`lab/src/`):
- `memory_store.py` chứa các thành phần nền: `estimate_tokens`, `UserProfileStore` (mỗi user một `User.md` dưới `<state_dir>/profiles/`, ID user được làm sạch để không thoát khỏi thư mục đó), `extract_profile_updates` (chỉ lấy fact ổn định; câu hỏi và nhiễu không được ghi đè fact thật), và `CompactMemoryManager` (giữ nguyên các message gần nhất theo `keep_messages`, gộp message cũ thành summary khi ước lượng vượt `threshold_tokens`).
- `agent_baseline.py` chỉ giữ lịch sử trong bộ nhớ theo từng thread. Nó không có file hồ sơ, nên `memory_file_size` luôn là 0.
- `agent_advanced.py` kết hợp lịch sử thread, hồ sơ bền vững và compaction. Nhánh live dùng LangChain (`_maybe_build_langchain_agent`) là phần stub tùy chọn (bonus).

**Luồng cấu hình.** `config.py::load_config()` đọc `.env` ở root repo. Thư mục state mặc định là `<repo>/state` và có thể ghi đè bằng `LAB_STATE_DIR`. Mặc định là offline: chế độ live cần `LLM_PROVIDER` được đặt, có credentials, và `LAB_FORCE_OFFLINE` không bật. `model_provider.py` import SDK của LangChain theo kiểu lazy, nên đường offline không cần cài chúng.

**Giao thức benchmark** (`benchmark.py`, đặc tả trong `docs/contracts.md`). Mỗi suite có thư mục state tạm mới và agent mới. Với mỗi conversation, các turn được đưa vào một training thread của user đó. Sau đó mỗi câu recall chạy trong một thread hoàn toàn mới, và các lượt này được tính vào tổng token. Hồ sơ được giữ lại qua các conversation trong cùng một suite. Memory growth là tổng kích thước hồ sơ, còn Baseline luôn bằng 0. Hai suite là Standard (10 conversation, 101 turn, 14 câu recall) và Stress (1 conversation, 16 turn, 3 câu recall).

## Ranh giới chỉnh sửa

- **File bị khóa (frozen):** `lab/config/FROZEN.sha256` liệt kê 39 file được bảo vệ, gồm config, `model_provider.py`, `vi_text.py`, test autograder, `conftest.py`, dữ liệu raw, các tool và tài liệu (kể cả `docs/guide/index.html`). `test_lab.py` và `conftest.py` đều dừng nếu hash không khớp. Không sửa các file này hoặc manifest. Không chạy `lab/tools/build_guide.py`, vì nó ghi đè hướng dẫn đã bị khóa.
- **File được phép sửa:** `memory_store.py`, `agent_baseline.py`, `agent_advanced.py`, `benchmark.py`, `lab/tests/student/test_agents.py`, `lab/results/` và `report/individual/`. Có thể thêm helper trong các module được phép sửa, nhưng tên và chữ ký đã scaffold phải giữ nguyên.
- **Không đọc hay lộ `expected_contains`** từ dataset trong code agent. Chỉ hàm chấm được dùng nó, và không viết rule nào chỉ khớp đúng câu chữ của dataset.

## Quy ước và lưu ý

- Log trong `lab/results/` và các số liệu trong báo cáo phải đến từ việc chạy code thật. `docs/RULES.md` cấm log bịa. Ghi output bằng `Tee-Object` và kiểm tra `$LASTEXITCODE`, như mô tả trong `docs/SUBMISSION.md`.
- `.gitattributes` ép LF cho code và tài liệu, và đánh dấu hai file JSON raw là `-text` để giữ nguyên byte như bản gốc (CRLF). Không lưu lại (re-save) hai file này.
- `state/`, `.venv/` và `.pytest_cache/` nằm trong `.gitignore`. Test cách ly state bằng cách trỏ `LAB_STATE_DIR` vào `tmp_path`; giữ nguyên cách làm này.
