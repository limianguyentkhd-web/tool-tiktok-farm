# 📱 TikTok Phone Farm Studio (Automation & Control Center)

Hệ thống quản lý, điều khiển và tự động hóa đăng video / nuôi nick cho dàn máy TikTok Phone Farm (ADB qua USB / WiFi).

---

## ⚙️ 1. Yêu cầu môi trường

- **Hệ điều hành**: Windows 10/11 (khuyến nghị cho dàn cắm hub USB ADB) hoặc Linux.
- **Phiên bản Python**: **Python 3.11** hoặc **Python 3.12** *(Lưu ý: Không khuyến nghị dùng Python 3.14 do một số thư viện media/automation chưa ổn định)*.
- **Android Debug Bridge (ADB)**: Đã cài đặt và có trong PATH (hoặc cấu hình đường dẫn trong `config.json`).

---

## 🚀 2. Hướng dẫn cài đặt nhanh

### Bước 1: Tạo môi trường ảo (Virtual Environment)
```bash
python -m venv venv
# Trên Windows (PowerShell):
.\venv\Scripts\Activate.ps1
# Trên Linux/macOS:
source venv/bin/activate
```

### Bước 2: Cài đặt thư viện dependencies
- **Cài đặt linh hoạt theo dải phiên bản**:
  ```bash
  pip install -r requirements.txt
  ```
- **Hoặc khôi phục chính xác 100% phiên bản đang chạy thực tế**:
  ```bash
  pip install -r requirements-lock.txt
  ```

### Bước 3: Cài đặt trình duyệt tự động hóa Playwright
```bash
playwright install chromium
```

---

## 🧪 3. Kiểm tra hệ thống (Smoke Test)

Trước khi cắm dàn máy, bạn có thể chạy bộ kiểm tra tự động cho các module lõi (không phụ thuộc thiết bị Android thật):
```bash
python tests/test_smoke.py
```
Bộ test sẽ kiểm tra cú pháp, import, cơ chế RLock / atomic write ghi file hồ sơ, và bộ lọc xác thực video.

---

## 🖥️ 4. Khởi chạy Dashboard điều khiển

Khởi chạy máy chủ Dashboard cục bộ:
```bash
python web_server.py
```
Truy cập giao diện Web an toàn tại: **`http://127.0.0.1:5000`** *(Chỉ lắng nghe localhost để đảm bảo an ninh mạng)*.

---

## 🔒 5. Lưu ý bảo mật
- Tuyệt đối không commit các file nhạy cảm: `tai_khoan_farm.json`, `cookies.txt`, `config.json`, `proxies.txt` (đã được cấu hình chặn tự động trong `.gitignore`).
- Cấu hình bí mật (Gemini API Key, Telegram Bot Token) được lưu tại `config.json` cục bộ và tự động che giấu trên giao diện Web.
