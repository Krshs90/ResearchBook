-- File gốc của nguồn nằm trên đám mây CỦA NGƯỜI DÙNG (Cài đặt → Lưu trữ, app/cloud):
--   cloud_target: nơi chứa (vd. "s3:<máy chủ>/<bucket>", "gdrive:<tài khoản>"), không có khoá hay mật khẩu.
--   cloud_key   : file ở nơi đó. NULL = file không ở đám mây (còn trên máy: file_path, hoặc đã bỏ hẳn).
ALTER TABLE sources ADD COLUMN cloud_target TEXT;
ALTER TABLE sources ADD COLUMN cloud_key TEXT;

-- File trên đám mây chờ xoá. Xoá nguồn / notebook thì trigger ghi vào đây (kể cả xoá dây chuyền), app/cloud/sync.py xoá
-- dần ở nền: mất mạng lúc xoá thì lần sau xoá tiếp, không để lại file thừa trên đám mây của người dùng.
CREATE TABLE cloud_deletes (
    target      TEXT NOT NULL,
    key         TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (target, key)
);

-- Migration nào sau này dựng lại bảng sources (như 032) phải chép hai cột trên và tạo lại trigger này.
CREATE TRIGGER sources_cloud_delete AFTER DELETE ON sources
WHEN OLD.cloud_key IS NOT NULL AND OLD.cloud_target IS NOT NULL
BEGIN
    INSERT OR IGNORE INTO cloud_deletes (target, key, created_at)
    VALUES (OLD.cloud_target, OLD.cloud_key, strftime('%Y-%m-%dT%H:%M:%fZ', 'now'));
END;
