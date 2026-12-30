"""Lưu file gốc của nguồn trên đám mây CỦA NGƯỜI DÙNG (Cài đặt → Lưu trữ).

ResearchBook không có máy chủ riêng: người dùng nối kho của chính họ, file đi thẳng từ máy họ tới đó.

- Database (chữ đã trích, chỉ mục tìm kiếm, chat, ghi chú) luôn ở trên máy: tìm kiếm cần đọc nó liên tục. Chỉ FILE GỐC
  (PDF, Word, ảnh, âm thanh, video...) được đưa lên đám mây.
- Mặc định vẫn lưu trên máy. Bật đám mây thì nguồn xử lý xong mới tải file lên; tải lên và kiểm tra đủ rồi mới xoá bản
  trên máy (sync.py). Lỗi giữa chừng thì file vẫn ở máy và tự thử lại.
- base.py: lỗi, đặt tên file, kiểm tra kết nối. s3.py: Cloudflare R2 và mọi kho kiểu S3. gdrive.py: Google Drive.
  webdav.py: Nextcloud, ownCloud... folder.py: thư mục do ứng dụng OneDrive / Dropbox / iCloud... tự đồng bộ.
- config.py: nơi đang dùng + khoá, ở tệp cloud-storage.json cạnh .env (không vào database nên không theo bản sao lưu).
"""
