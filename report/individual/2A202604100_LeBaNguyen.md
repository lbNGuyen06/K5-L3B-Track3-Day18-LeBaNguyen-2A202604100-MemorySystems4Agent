# Báo cáo cá nhân — Day18 Track3: Memory Systems for AI Agent

## Thông tin và cách tái hiện

- Họ và tên: Le Ba Nguyen
- MSSV: 2A202604100
- Link repo: https://github.com/lbNGuyen06/K5-L3B-Track3-Day18-LeBaNguyen-2A202604100-MemorySystems4Agent
- Commit code đã chạy: `233efd3`
- Môi trường: Windows 11, Python 3.13.3, chạy offline.

Cài đặt và chạy (PowerShell, từ root repo):

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r lab/config/requirements.txt
python lab/tools/check_frozen.py
python lab/tools/test_lab.py lab/tests/autograder -q
python lab/tools/test_lab.py lab/tests/student -q
python lab/src/benchmark.py
```

## Thiết kế CP1–CP3

**Ba lớp memory**

| Lớp        | Nơi lưu                                  | Phạm vi                 | Triển khai                                        |
| ---------- | ---------------------------------------- | ----------------------- | ------------------------------------------------- |
| Short-term | message gần nhất trong RAM               | một thread              | `CompactMemoryManager`, `SessionState` (Baseline) |
| Persistent | `<state_dir>/profiles/<user_id>/User.md` | một user, qua các phiên | `UserProfileStore`                                |
| Compact    | summary của message cũ                   | một thread              | `summarize_messages`, `_compact_if_needed`        |

- **Estimator** (`estimate_tokens`): chuỗi rỗng là 0, còn lại `max(1, len // 4)`. Hai agent dùng chung.
- **Compact**: khi ước lượng summary + message vượt 600 token thì giữ 4 message gần nhất, phần cũ gộp cùng summary trước đó thành tối đa 6 dòng, ưu tiên dòng giống thông tin người dùng.
- **Định dạng hồ sơ**: mỗi field một dòng `- Nhãn: giá trị` (`PROFILE_FIELDS`).
- **Correction**: field đơn (tên, nơi ở, nghề, đồ uống, món ăn, thú cưng) bị ghi đè đúng dòng. Mối quan tâm và style được hợp nhất, tối đa 8 mục (`merge_facts`).
- **Nhiễu** (`extract_profile_updates`): bỏ câu hỏi, mệnh đề phủ định, dự định, câu đùa, nơi đi công tác và chuyện người khác. Triết lý: thà bỏ sót còn hơn ghi sai.
- **Tách user/thread**: mỗi user một thư mục; lịch sử và counter tính theo `thread_id`.
- **Bảo vệ đường dẫn**: `user_id` phải khớp `[A-Za-z0-9][A-Za-z0-9_-]{0,63}`, nếu không thì `ValueError`.

## Hai bảng benchmark CP4

Log: [benchmark.txt](../../lab/results/benchmark.txt).

### Standard (10 conversation, 101 lượt, 14 câu recall)

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| :------- | ----------------: | ----------------------: | -------------------: | ---------------: | --------------------: | ----------: |
| Baseline |              2256 |                   10096 |                    0 |                0 |                     0 |           0 |
| Advanced |              2291 |                   18101 |                    1 |                5 |                   398 |           0 |

### Long-Context Stress (1 conversation, 16 lượt, 3 câu recall)

| Agent    | Agent tokens only | Prompt tokens processed | Cross-session recall | Response quality | Memory growth (bytes) | Compactions |
| :------- | ----------------: | ----------------------: | -------------------: | ---------------: | --------------------: | ----------: |
| Baseline |              2547 |                   21070 |                    0 |                0 |                     0 |           0 |
| Advanced |              2579 |                    8341 |                    1 |                5 |                   295 |           9 |

**Cách tính**

- Gọi `f` = số chuỗi kỳ vọng xuất hiện trong câu trả lời / tổng số chuỗi kỳ vọng (so khớp sau chuẩn hóa NFC và casefold).
- Recall mỗi câu: 1 nếu `f = 1`; 0.5 nếu `0 < f < 1`; 0 nếu `f = 0`. Bảng là trung bình các câu.
- Quality mỗi câu: `5 × f`, trong khoảng 0–5. Bảng là trung bình các câu.
- Token và prompt token cộng trên mọi thread huấn luyện và recall; compactions cộng trên các thread đó.
- Memory growth: tổng kích thước `User.md` tăng thêm.
- Mỗi suite dùng thư mục state tạm mới và agent mới. Chạy hai lần cho kết quả giống nhau.

## Phân tích và test CP5

- **Recall qua instance mới**: Advanced đọc lại `User.md` từ đĩa nên nhớ được; Baseline chỉ có lịch sử theo thread trong RAM nên recall bằng 0.
- **Hội thoại ngắn**: Advanced xử lý 18101 prompt token so với 10096 của Baseline vì mỗi lượt đều mang thêm `User.md`, trong khi không thread nào đủ dài để compact (0 lần).
- **Thread dài**: compact 9 lần, prompt giảm từ 21070 xuống 8341 (khoảng 60%).
- **Memory growth**: 398 byte (Standard) và 295 byte (Stress). Hồ sơ lớn thì mọi lượt đều tốn thêm prompt; danh sách được giới hạn 8 mục nhưng chưa có decay.
- **Rủi ro**: fact trích sai sẽ tồn tại qua mọi phiên; summary heuristic cắt câu ở 120 ký tự nên có thể mất ý.

**Giới hạn**

- Recall 1.00 **không** chứng minh heuristic tổng quát: các rule được chỉnh khi đã xem hội thoại và kết quả trên chính bộ dữ liệu này.
- So khớp chuỗi không đánh giá ngữ nghĩa, nên câu trả lời đúng ý nhưng khác chữ vẫn bị 0.
- Nghề nghiệp chỉ nhận vai trò trong danh sách (`_ROLE_EN`, `_ROLE_VI`); địa danh chỉ nhận trong `KNOWN_LOCATIONS`.
- Mối quan tâm chỉ nhận mục có từ khoá kỹ thuật.
- Câu có "nếu" không được lấy nơi ở, nghề hay sở thích, kể cả khi phần còn lại là sự thật.

**Test** ([test_agents.py](../../lab/tests/student/test_agents.py))

- Bốn test cốt lõi: CRUD `User.md` và chặn đường dẫn; compact kích hoạt, giữ message gần nhất và fact trong summary; recall qua phiên so với Baseline; prompt của Advanced dưới một nửa Baseline ở thread dài.
- Ca ngoài dataset: 12 câu không được tạo fact, 6 câu phải trích đúng, 1 test hợp nhất mối quan tâm qua nhiều lượt.
- Log: [pytest-core.txt](../../lab/results/pytest-core.txt) (27 passed), [pytest-student.txt](../../lab/results/pytest-student.txt) (23 passed).

**Lỗi đã tìm, cách sửa, kiểm lại**

Ở commit `b9fe6a6`, recall chỉ đạt 0.54 (Standard) và 0.50 (Stress): `User.md` lưu nghề là "nghiệp mới", đồ uống là "yêu thích", và câu "giờ mình đang ở Huế chứ không còn ở Đà Nẵng" bị bỏ cả mệnh đề. Nguyên nhân là regex quá rộng và phủ định không được tách mệnh đề. Sửa ở commit `233efd3`: yêu cầu mẫu rõ ràng cho từng field và tách thêm ở "chứ". Kiểm lại bằng test ngoài dataset và benchmark ở trên.

## Bonus và tự đánh giá

Không thực hiện bonus (B1–B3: 0/10).

| Mã      | C1  | C2  | C3  | C4  | C5  | C6  | C7  | C8  | C9  | C10 | Tổng |
| ------- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | ---- |
| Tối đa  | 5   | 10  | 15  | 10  | 15  | 10  | 10  | 10  | 5   | 10  | 100  |
| Tự chấm | 5   | 10  | 15  | 10  | 15  | 10  | 10  | 10  | 5   | 10  | 100  |

Phần còn thiếu: chưa làm bonus (confidence threshold, memory decay, live mode). Phần bắt buộc còn các giới hạn của heuristic đã nêu ở mục "Giới hạn".

## AI, tài liệu tham khảo và khó khăn

- **Công cụ AI**: Claude Code (Claude Sonnet 5.5). Trong phiên làm việc này, AI đã rà soát bài, viết lại phần trích fact và `merge_facts`, sửa cách nhận câu hỏi nơi ở trong hai agent, viết các test trong `test_agents.py`, chạy log và soạn nội dung báo cáo này.
- Hỗ trợ AI khác (gồm phần CP1–CP4 trước đó): có hỗ trợ ở tiêu chí C3 (compact memory).
- Nguồn tham khảo: tài liệu trong `docs/` của đề.
- **Kiểm chứng đã chạy trong phiên có AI**: checker file khóa, autograder, test cá nhân, benchmark hai lần để so kết quả, và thử các câu ngoài dataset.
- **Cách tôi tự kiểm chứng**: tôi đã đọc, chạy và thử theo hướng dẫn của AI.
- **Khó khăn**: trích fact bằng regex phải cân giữa bỏ sót và ghi sai; recall ban đầu thấp vì giá trị rác trong `User.md` (xem mục "Lỗi đã tìm").
- **Quyết định thiết kế**: ưu tiên bỏ sót hơn ghi sai, vì fact sai tồn tại qua mọi phiên; field đơn thì ghi đè, field danh sách thì hợp nhất.
- **Phần tôi tự giải thích được**: các tiêu chí C1–C4 (estimator, CRUD hồ sơ và đường dẫn user, compact memory, Baseline và bộ đếm token).
