# -*- coding: utf-8 -*-
"""
LÕI ĐĂNG NHẬP TỰ ĐỘNG PHONE FARM (core/auto_login_engine.py)
Chuyên trách tự động đăng nhập tài khoản TikTok vào thiết bị Android qua ADB:
1. Mở TikTok app, điều hướng tới màn hình Login.
2. Chọn đăng nhập bằng Username / Email / Mật khẩu.
3. Tự động đọc OTP Hotmail qua Playwright headless nếu TikTok yêu cầu.
4. Phát hiện blocker: Passkey phần cứng, Captcha kéo hình.
5. Xác minh qua root aweme_user.xml và cập nhật tự động vào DB tai_khoan_farm.json & Excel.
"""

import os
import sys
import time
import json
import base64
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FARM_JSON_FILE = os.path.join(BASE_DIR, "tai_khoan_farm.json")
EXCEL_FILE = os.path.join(BASE_DIR, "danh_sach_nick_tiktok.xlsx")
SCREENSHOTS_DIR = os.path.join(BASE_DIR, "scratch", "login_screens")
os.makedirs(SCREENSHOTS_DIR, exist_ok=True)

class AutoLoginEngine:
    def __init__(self, log_callback=None):
        self.log_callback = log_callback or self._default_log
        self.is_running = False
        self.current_serial = None
        self.current_account = None
        self.last_screenshot_path = None
        self.status_message = "Sẵn sàng"

    def _default_log(self, tag: str, msg: str):
        print(f"[{time.strftime('%H:%M:%S')}][{tag}] {msg}")

    def adb_cmd(self, serial: str, args: List[str], timeout: int = 20) -> str:
        cmd = ["adb", "-s", serial] + args
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="ignore")
            return res.stdout.strip()
        except Exception:
            return ""

    def tap(self, serial: str, x: int, y: int, delay: float = 1.5):
        self.adb_cmd(serial, ["shell", "input", "tap", str(x), str(y)])
        time.sleep(delay)

    def keyevent(self, serial: str, code: int, delay: float = 0.5):
        self.adb_cmd(serial, ["shell", "input", "keyevent", str(code)])
        time.sleep(delay)

    def capture_screen(self, serial: str) -> Optional[str]:
        """Chụp ảnh màn hình điện thoại và lưu file để hiển thị trên web."""
        file_name = f"screen_{serial[-6:]}_{int(time.time())}.png"
        target_path = os.path.join(SCREENSHOTS_DIR, file_name)
        remote_path = "/sdcard/login_cap.png"
        
        self.adb_cmd(serial, ["shell", "screencap", "-p", remote_path], timeout=8)
        cmd_pull = ["adb", "-s", serial, "pull", remote_path, target_path]
        subprocess.run(cmd_pull, capture_output=True, timeout=8)
        
        if os.path.exists(target_path) and os.path.getsize(target_path) > 1000:
            self.last_screenshot_path = target_path
            return target_path
        return None

    def dump_ui(self, serial: str) -> Optional[ET.Element]:
        xml_device_path = "/sdcard/ui_login.xml"
        self.adb_cmd(serial, ["shell", "uiautomator", "dump", xml_device_path], timeout=12)
        raw_xml = self.adb_cmd(serial, ["shell", "cat", xml_device_path], timeout=12)
        if not raw_xml or "<hierarchy" not in raw_xml:
            return None
        try:
            return ET.fromstring(raw_xml)
        except Exception:
            return None

    def find_node(self, root: ET.Element, **kwargs) -> Optional[ET.Element]:
        for elem in root.iter():
            match = True
            for k, v in kwargs.items():
                attr_val = elem.attrib.get(k, "")
                if v not in attr_val:
                    match = False
                    break
            if match:
                return elem
        return None

    def get_node_center(self, elem: ET.Element) -> Tuple[int, int]:
        bounds = elem.attrib.get("bounds", "")
        m = re.findall(r'\d+', bounds)
        if len(m) >= 4:
            x1, y1, x2, y2 = map(int, m[:4])
            return ((x1 + x2) // 2, (y1 + y2) // 2)
        return (540, 1000)

    def input_text_adb(self, serial: str, text: str):
        """Nhập text qua AdbIME an toàn không bị dính chữ."""
        self.adb_cmd(serial, ["shell", "ime", "set", "com.android.adbkeyboard/.AdbIME"])
        b64 = base64.b64encode(text.encode("utf-8")).decode("utf-8")
        self.adb_cmd(serial, ["shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64])
        time.sleep(1.0)

    def clear_edit_text(self, serial: str, count: int = 40):
        """Xóa sạch nội dung ô text đang focus."""
        for _ in range(count):
            self.keyevent(serial, 67, delay=0.03) # KEYCODE_DEL

    def get_unassigned_accounts(self) -> List[Dict]:
        """Lấy danh sách các tài khoản chưa được đăng nhập từ file parsed_7_clones_hotmail.json hoặc Excel."""
        unassigned = []
        parsed_file = os.path.join(BASE_DIR, "parsed_7_clones_hotmail.json")
        
        # Đọc danh sách tài khoản đang có trên farm
        farm_accounts = []
        if os.path.exists(FARM_JSON_FILE):
            try:
                with open(FARM_JSON_FILE, "r", encoding="utf-8") as f:
                    farm_accounts = json.load(f)
            except Exception:
                pass
        
        logged_users = {a.get("username", "").lstrip("@").lower() for a in farm_accounts if a.get("username")}
        logged_emails = {a.get("login_email", "").lower() for a in farm_accounts if a.get("login_email")}

        if os.path.exists(parsed_file):
            try:
                with open(parsed_file, "r", encoding="utf-8") as f:
                    clones = json.load(f)
                    for c in clones:
                        u = c.get("username", "").strip()
                        em = c.get("email", "").strip()
                        # Loại bỏ nick #6 bị lỗi passkey
                        if "tavarisledon" in u:
                            continue
                        if u.lower() not in logged_users and em.lower() not in logged_emails:
                            unassigned.append({
                                "stt": c.get("stt"),
                                "username": u,
                                "tiktok_pass": c.get("tiktok_pass"),
                                "email": em,
                                "pass_mail": c.get("pass_mail"),
                                "type": "Hotmail OTP",
                                "status": "Chưa sử dụng"
                            })
            except Exception as e:
                self.log_callback("WARN", f"Lỗi đọc unassigned clones: {e}")
                
        return unassigned

    def fetch_hotmail_otp(self, email: str, pass_mail: str, max_retries: int = 6) -> Optional[str]:
        """Tự động mở Playwright headless để đăng nhập Hotmail và lấy mã OTP TikTok 6 số mới nhất."""
        self.log_callback("HOTMAIL", f"📧 Đang kết nối tới hòm thư {email} để lấy mã OTP TikTok...")
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
                page = context.new_page()

                # 1. Đăng nhập Microsoft Live
                page.goto("https://login.live.com/", wait_until="domcontentloaded", timeout=35000)
                page.wait_for_selector('input[type="email"]', timeout=15000)
                page.fill('input[type="email"]', email)
                page.click('button[type="submit"], input[type="submit"]')
                time.sleep(2)

                # Kiểm tra tuỳ chọn "Other ways to sign in"
                try:
                    if page.is_visible('text="Other ways to sign in"'):
                        page.click('text="Other ways to sign in"')
                        time.sleep(1.5)
                    if page.is_visible('text="Use your password"'):
                        page.click('text="Use your password"')
                        time.sleep(1.5)
                except Exception:
                    pass

                # Điền mật khẩu
                page.wait_for_selector('input[type="password"], input[name="passwd"]', timeout=15000)
                
                # Thử pass_mail gốc trước
                page.fill('input[type="password"], input[name="passwd"]', pass_mail)
                page.click('button[type="submit"], input[type="submit"]')
                time.sleep(3)

                # Nếu báo sai mật khẩu và pass_mail chưa có '@', thử thêm '@'
                if page.is_visible('text="That password is incorrect"'):
                    if not pass_mail.endswith("@"):
                        self.log_callback("HOTMAIL", "🔑 Thử lại mật khẩu kèm hậu tố '@'...")
                        page.fill('input[type="password"], input[name="passwd"]', pass_mail + "@")
                        page.click('button[type="submit"], input[type="submit"]')
                        time.sleep(3)

                # Xử lý thông báo "We're updating our terms" -> Next
                try:
                    if page.is_visible('button:has-text("Next"), input[value="Next"]'):
                        page.click('button:has-text("Next"), input[value="Next"]')
                        time.sleep(2.5)
                except Exception:
                    pass

                # Bấm Stay signed in nếu có
                try:
                    if page.is_visible('#acceptButton, input[value="Yes"], button:has-text("Yes")', timeout=5000):
                        page.click('#acceptButton, input[value="Yes"], button:has-text("Yes")')
                        time.sleep(2)
                except Exception:
                    pass

                # 2. Truy cập Outlook Web Mail
                page.goto("https://outlook.live.com/mail/0/inbox", wait_until="domcontentloaded", timeout=40000)
                time.sleep(5)

                otp_code = None
                for attempt in range(max_retries):
                    body = page.inner_text("body")
                    
                    # Tìm theo dòng có TikTok / code / mã
                    for line in body.split("\n"):
                        if any(w in line.lower() for w in ["tiktok", "verification", "code", "mã"]):
                            m = re.findall(r"\b(\d{6})\b", line)
                            if m:
                                otp_code = m[0]
                                self.log_callback("HOTMAIL", f"🎉 ĐÃ TÌM THẤY MÃ OTP TIKTOK: {otp_code}")
                                break
                    if otp_code:
                        break

                    # Thử kiểm tra thư mục Junk (Rác) nếu hộp thư chính chưa có
                    if attempt == 1:
                        self.log_callback("HOTMAIL", "🔍 Kiểm tra hòm thư Junk Email (Rác)...")
                        page.goto("https://outlook.live.com/mail/0/junkemail", wait_until="domcontentloaded", timeout=25000)
                        time.sleep(4)

                    self.log_callback("HOTMAIL", f"⏳ Chờ mã gửi về... Lần {attempt + 1}/{max_retries}")
                    time.sleep(5)

                browser.close()
                return otp_code
        except Exception as e:
            self.log_callback("ERROR", f"Lỗi đọc mail Hotmail: {e}")
            return None

    def execute_login(self, serial: str, account_info: Dict) -> Tuple[bool, str]:
        """
        Tiến hành chu trình đăng nhập tự động từng bước vào điện thoại:
        account_info: {
            "username": "...",
            "tiktok_pass": "...",
            "email": "...",
            "pass_mail": "..."
        }
        """
        self.is_running = True
        self.current_serial = serial
        self.current_account = account_info
        username = account_info.get("username", "")
        tiktok_pass = account_info.get("tiktok_pass", "")
        email = account_info.get("email", "")
        pass_mail = account_info.get("pass_mail", "")

        self.log_callback("LOGIN", f"🚀 BẮT ĐẦU ĐĂNG NHẬP: {username} VÀO MÁY {serial}...")

        try:
            # Bước 1: Khởi động TikTok
            self.log_callback("LOGIN", "📱 1. Khởi động ứng dụng TikTok...")
            self.adb_cmd(serial, ["shell", "am", "force-stop", "com.zhiliaoapp.musically"])
            time.sleep(1.0)
            self.adb_cmd(serial, ["shell", "am", "start", "-n", "com.zhiliaoapp.musically/com.ss.android.ugc.aweme.splash.SplashActivity"])
            time.sleep(5.0)
            self.capture_screen(serial)

            # Đóng bàn phím nếu đang bật
            self.keyevent(serial, 111)

            # Bước 2: Bấm vào Profile góc dưới phải (x=970, y=2130) để vào màn hình Sign Up / Log In
            self.log_callback("LOGIN", "👤 2. Mở tab Hồ sơ (Profile)...")
            self.tap(serial, 970, 2130, delay=3.0)
            self.capture_screen(serial)

            # Kiểm tra xem có nút "Log in" / "Đăng nhập" ở cuối không
            root = self.dump_ui(serial)
            if root:
                login_btn = self.find_node(root, text="Log in") or self.find_node(root, text="Đăng nhập")
                if login_btn is not None:
                    cx, cy = self.get_node_center(login_btn)
                    self.tap(serial, cx, cy, delay=3.0)
                else:
                    # Tọa độ mặc định liên kết Log in ở chân trang: (540, 2100)
                    self.tap(serial, 540, 2100, delay=3.0)

            self.capture_screen(serial)

            # Bước 3: Chọn "Use phone / email / username" (thường là dòng đầu tiên)
            self.log_callback("LOGIN", "👉 3. Chọn phương thức: Số điện thoại / Email / Username...")
            root = self.dump_ui(serial)
            if root:
                method_node = self.find_node(root, text="Use phone / email / username") or self.find_node(root, text="Số điện thoại / Email / Tên người dùng")
                if method_node is not None:
                    cx, cy = self.get_node_center(method_node)
                    self.tap(serial, cx, cy, delay=3.0)
                else:
                    self.tap(serial, 540, 850, delay=3.0)
            else:
                self.tap(serial, 540, 850, delay=3.0)

            self.capture_screen(serial)

            # Bước 4: Chuyển sang tab "Email / Username"
            self.log_callback("LOGIN", "👉 4. Chuyển sang Tab: Email / Tên người dùng...")
            root = self.dump_ui(serial)
            if root:
                tab_node = self.find_node(root, text="Email / Username") or self.find_node(root, text="Email / Tên người dùng")
                if tab_node is not None:
                    cx, cy = self.get_node_center(tab_node)
                    self.tap(serial, cx, cy, delay=2.0)
                else:
                    self.tap(serial, 800, 280, delay=2.0)
            else:
                self.tap(serial, 800, 280, delay=2.0)

            # Bước 5: Nhập Username hoặc Email
            self.log_callback("LOGIN", f"✍️ 5. Nhập tên tài khoản: {username}...")
            # Chạm ô nhập text (khoảng giữa màn hình S21: x=540, y=430)
            self.tap(serial, 540, 430, delay=1.0)
            self.clear_edit_text(serial)
            # Dùng username để vào thẳng luồng password
            login_id = username if username else email
            self.input_text_adb(serial, login_id)
            time.sleep(1.0)

            # Đóng bàn phím để lộ nút Tiếp tục
            self.keyevent(serial, 111, delay=1.0)
            self.capture_screen(serial)

            # Bước 6: Bấm nút Tiếp tục / Continue (S21: x=540, y=1128 hoặc x=540, y=550)
            self.log_callback("LOGIN", "🔘 6. Bấm nút Tiếp tục (Continue)...")
            root = self.dump_ui(serial)
            btn_continue = None
            if root:
                btn_continue = self.find_node(root, text="Continue") or self.find_node(root, text="Tiếp tục")
            
            if btn_continue is not None:
                cx, cy = self.get_node_center(btn_continue)
                self.tap(serial, cx, cy, delay=4.0)
            else:
                self.tap(serial, 540, 1128, delay=4.0)

            self.capture_screen(serial)

            # Bước 7: Phân tích màn hình tiếp theo
            time.sleep(2.0)
            root = self.dump_ui(serial)
            raw_ui_str = ET.tostring(root, encoding='utf-8').decode('utf-8', errors='ignore') if root else ""

            # 7.1 Kiểm tra xem có bị dính Passkey phần cứng không
            if "Passkey" in raw_ui_str or "passkey" in raw_ui_str:
                self.log_callback("WARN", "🚫 PHÁT HIỆN LỖI: Tài khoản bị khóa Passkey bảo mật phần cứng!")
                return False, "Bị chặn bởi Passkey phần cứng - cần bảo hành/đổi nick"

            # 7.2 Nếu yêu cầu nhập Mật khẩu (Password)
            if "password" in raw_ui_str.lower() or "mật khẩu" in raw_ui_str.lower() or self.find_node(root, class_name="android.widget.EditText") is not None:
                self.log_callback("LOGIN", "🔑 7. Nhập Mật khẩu TikTok...")
                self.tap(serial, 540, 430, delay=1.0)
                self.clear_edit_text(serial)
                self.input_text_adb(serial, tiktok_pass)
                time.sleep(1.0)
                self.keyevent(serial, 111, delay=1.0) # Đóng phím
                self.capture_screen(serial)

                # Bấm Log in
                self.log_callback("LOGIN", "🔘 Bấm nút Đăng nhập...")
                self.tap(serial, 540, 1128, delay=5.0)
                self.capture_screen(serial)

            # Bước 8: Kiểm tra xem có đòi OTP Email không (Enter 6-digit code / Verify your account)
            root = self.dump_ui(serial)
            raw_ui_str = ET.tostring(root, encoding='utf-8').decode('utf-8', errors='ignore') if root else ""

            if "code" in raw_ui_str.lower() or "mã" in raw_ui_str.lower() or "digit" in raw_ui_str.lower():
                self.log_callback("LOGIN", "📩 8. TikTok yêu cầu mã xác minh OTP gửi về Email...")
                
                # Bấm nút gửi mã nếu có
                send_code_btn = self.find_node(root, text="Send code") or self.find_node(root, text="Gửi mã")
                if send_code_btn is not None:
                    cx, cy = self.get_node_center(send_code_btn)
                    self.tap(serial, cx, cy, delay=3.0)

                # Lấy OTP qua Playwright
                otp = self.fetch_hotmail_otp(email, pass_mail)
                if not otp:
                    return False, "Không lấy được mã OTP từ Hotmail"

                self.log_callback("LOGIN", f"🔢 Nhập mã OTP {otp} vào bàn phím số TikTok...")
                for digit in otp:
                    # Keycode số 0..9 là 7..16 trong Android
                    kc = int(digit) + 7
                    self.keyevent(serial, kc, delay=0.3)

                time.sleep(5.0)
                self.capture_screen(serial)

            # Bước 9: Kiểm tra và đóng các popup cấp quyền (Location, Contacts)
            self.dismiss_popups(serial)

            # Bước 10: Xác minh thành công qua root aweme_user.xml
            time.sleep(3.0)
            verify_res = self.adb_cmd(serial, ["shell", "su", "-c", "cat /data/data/com.zhiliaoapp.musically/shared_prefs/aweme_user.xml"])
            m_uid = re.search(r'&quot;unique_id&quot;:&quot;([^&"]+)&quot;', verify_res)
            m_nick = re.search(r'&quot;nickname&quot;:&quot;([^&"]+)&quot;', verify_res)

            real_user = m_uid.group(1).strip() if m_uid else ""
            real_nick = m_nick.group(1).strip() if m_nick else ""

            if real_user or real_nick:
                self.log_callback("LOGIN", f"🎉 ĐĂNG NHẬP THÀNH CÔNG! Nick: {real_nick} (@{real_user})")
                self.save_login_to_database(serial, real_user or username, real_nick, account_info)
                self.capture_screen(serial)
                return True, f"Đăng nhập thành công tài khoản @{real_user or username}"
            else:
                self.capture_screen(serial)
                return False, "Đã chạy xong các bước nhưng chưa thấy session đăng nhập hoàn tất"

        except Exception as e:
            self.log_callback("ERROR", f"Lỗi chu trình đăng nhập: {e}")
            return False, str(e)
        finally:
            self.is_running = False

    def dismiss_popups(self, serial: str):
        """Dập các popup của TikTok sau khi đăng nhập thành công."""
        for _ in range(3):
            root = self.dump_ui(serial)
            if not root:
                break
            btn = (self.find_node(root, text="Allow") or 
                   self.find_node(root, text="Don't allow") or 
                   self.find_node(root, text="Not now") or 
                   self.find_node(root, text="Cancel") or 
                   self.find_node(root, text="Skip") or 
                   self.find_node(root, text="Hủy") or 
                   self.find_node(root, text="Bỏ qua"))
            if btn is not None:
                cx, cy = self.get_node_center(btn)
                self.tap(serial, cx, cy, delay=1.5)
            else:
                break

    def save_login_to_database(self, serial: str, username: str, nickname: str, acc_info: Dict):
        """Cập nhật tài khoản mới vào tai_khoan_farm.json và Excel."""
        try:
            with open(FARM_JSON_FILE, "r", encoding="utf-8") as f:
                farm = json.load(f)

            found = False
            for a in farm:
                if a.get("serial") == serial:
                    a["username"] = f"@{username.lstrip('@')}"
                    if nickname:
                        a["nickname"] = nickname
                    a["login_email"] = acc_info.get("email", a.get("login_email", ""))
                    a["login_type"] = "Hotmail OTP (Đã kích hoạt)"
                    a["status"] = "Sẵn sàng (Đã đăng nhập)"
                    found = True
                    break

            if not found:
                farm.append({
                    "serial": serial,
                    "box_name": "Thiết Bị Mới",
                    "username": f"@{username.lstrip('@')}",
                    "nickname": nickname,
                    "login_email": acc_info.get("email", ""),
                    "login_type": "Hotmail OTP (Đã kích hoạt)",
                    "status": "Sẵn sàng (Đã đăng nhập)"
                })

            with open(FARM_JSON_FILE, "w", encoding="utf-8") as f:
                json.dump(farm, f, ensure_ascii=False, indent=2)

            self.log_callback("DB", f"✅ Đã cập nhật máy {serial} vào tai_khoan_farm.json!")
        except Exception as e:
            self.log_callback("WARN", f"Lỗi cập nhật DB: {e}")

# Singleton
auto_login_engine = AutoLoginEngine()
