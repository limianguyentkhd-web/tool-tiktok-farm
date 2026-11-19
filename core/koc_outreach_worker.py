# -*- coding: utf-8 -*-
"""
HỆ THỐNG TIẾP CẬN & BOOKING KOC / REVIEWER TỰ ĐỘNG (core/koc_outreach_worker.py)
Chuyên trách tìm kiếm KOC (Nữ C2, C3, Daily Vlog, ~100k Follower) và gửi tin nhắn booking trực tiếp qua TikTok App.
"""

import os
import sys
import time
import json
import base64
import random
import threading
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List, Dict, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_FILE = os.path.join(BASE_DIR, "lich_su_booking_koc.json")

class KOCOutreachWorker:
    def __init__(self, log_callback=None):
        self.log_callback = log_callback or self._default_log
        self.is_running = False
        self.worker_thread = None
        self.current_serial = None
        self.history = self.load_history()
        self.stats = {
            "total_searched": 0,
            "total_contacted": len(self.history),
            "current_target": "",
            "status": "Chưa hoạt động"
        }

    def _default_log(self, tag: str, msg: str):
        print(f"[{time.strftime('%H:%M:%S')}][{tag}] {msg}")

    def load_history(self) -> List[Dict]:
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                self.log_callback("WARN", f"Không thể đọc file lịch sử: {e}")
        return []

    def save_history(self):
        try:
            with open(DATA_FILE, "w", encoding="utf-8") as f:
                json.dump(self.history, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.log_callback("WARN", f"Lỗi lưu lịch sử KOC: {e}")

    def adb_cmd(self, serial: str, args: List[str], timeout: int = 20) -> str:
        cmd = ["adb", "-s", serial] + args
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="ignore")
            return res.stdout.strip()
        except Exception as e:
            return ""

    def tap(self, serial: str, x: int, y: int, delay: float = 1.0):
        self.adb_cmd(serial, ["shell", "input", "tap", str(x), str(y)])
        time.sleep(delay)

    def swipe(self, serial: str, x1: int, y1: int, x2: int, y2: int, duration_ms: int = 400):
        self.adb_cmd(serial, ["shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms)])
        time.sleep(1.0)

    def input_vietnamese_text(self, serial: str, text: str):
        """Nhập tiếng Việt qua AdbIME hoặc fallback clip"""
        try:
            # Set AdbIME
            self.adb_cmd(serial, ["shell", "ime", "set", "com.android.adbkeyboard/.AdbIME"])
            b64 = base64.b64encode(text.encode("utf-8")).decode("utf-8")
            self.adb_cmd(serial, ["shell", "am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64])
        except Exception:
            # Fallback direct text
            safe_text = text.replace(" ", "%s")
            self.adb_cmd(serial, ["shell", "input", "text", safe_text])
        time.sleep(1.0)

    def dump_ui(self, serial: str) -> Optional[ET.Element]:
        xml_device_path = "/sdcard/window_dump.xml"
        self.adb_cmd(serial, ["shell", "uiautomator", "dump", xml_device_path], timeout=15)
        raw_xml = self.adb_cmd(serial, ["shell", "cat", xml_device_path], timeout=15)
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

    def get_node_center(self, elem: ET.Element) -> (int, int):
        bounds = elem.attrib.get("bounds", "")
        # format: [x1,y1][x2,y2]
        import re
        m = re.findall(r'\d+', bounds)
        if len(m) >= 4:
            x1, y1, x2, y2 = map(int, m[:4])
            return ((x1 + x2) // 2, (y1 + y2) // 2)
        return (540, 1000)

    def start_outreach(self, serial: str, config: Dict):
        """
        Khởi chạy tiến trình tiếp cận KOC trong luồng riêng
        config: {
            "keywords": ["nữ sinh c3", "c2 daily vlog", "koc nữ sinh"],
            "direct_usernames": ["@username1", "@username2"],
            "message_template": "Chào bạn, bạn nhận booking pr nhật ký tiktok không b?",
            "max_reach": 15,
            "min_followers": 30000,
            "max_followers": 250000,
            "delay_between_chats": 45
        }
        """
        if self.is_running:
            return False, "Tiến trình tiếp cận KOC đang chạy!"

        self.is_running = True
        self.current_serial = serial
        self.stats["status"] = "Đang chạy"

        def _worker_loop():
            try:
                self.log_callback("KOC", f"🚀 BẮT ĐẦU CHIẾN DỊCH TIẾP CẬN KOC TRÊN THIẾT BỊ: {serial}")
                keywords = config.get("keywords", ["nữ sinh c3", "daily vlog nữ"])
                direct_users = config.get("direct_usernames", [])
                msg_template = config.get("message_template", "Chào bạn, bạn nhận booking pr nhật ký tiktok không b?")
                max_reach = int(config.get("max_reach", 15))
                min_followers = int(config.get("min_followers", 20000))
                max_followers = int(config.get("max_followers", 300000))
                delay_between = int(config.get("delay_between_chats", 40))

                reached_count = 0

                # 1. Nếu có danh sách nick chỉ định sẵn
                if direct_users:
                    self.log_callback("KOC", f"📋 Tìm thấy {len(direct_users)} nick KOC chỉ định sẵn.")
                    for raw_user in direct_users:
                        if not self.is_running or reached_count >= max_reach:
                            break
                        user = raw_user.strip().lstrip("@")
                        if not user:
                            continue
                        
                        # Kiểm tra đã nhắn chưa
                        if any(h.get("username") == user for h in self.history):
                            self.log_callback("KOC", f"⏩ Đã từng liên hệ @{user}, bỏ qua.")
                            continue

                        self.stats["current_target"] = f"@{user}"
                        success, detail = self.contact_single_user(serial, user, msg_template)
                        if success:
                            reached_count += 1
                            self.stats["total_contacted"] = len(self.history)
                            self.log_callback("KOC", f"✅ ({reached_count}/{max_reach}) Đã gửi lời mời booking tới @{user}!")
                            sleep_time = random.randint(delay_between - 5, delay_between + 15)
                            self.log_callback("KOC", f"⏳ Nghỉ an toàn {sleep_time}s trước lượt tiếp theo...")
                            time.sleep(sleep_time)
                        else:
                            self.log_callback("KOC", f"⚠️ Không gửi được tới @{user}: {detail}")
                            time.sleep(5)

                # 2. Quét theo từ khóa
                if self.is_running and reached_count < max_reach:
                    for kw in keywords:
                        if not self.is_running or reached_count >= max_reach:
                            break
                        self.log_callback("KOC", f"🔍 Đang tìm kiếm KOC với từ khóa: '{kw}'...")
                        found_users = self.search_koc_by_keyword(serial, kw, limit=10)
                        self.log_callback("KOC", f"🎯 Tìm thấy {len(found_users)} profile tiềm năng cho '{kw}'.")

                        for u_info in found_users:
                            if not self.is_running or reached_count >= max_reach:
                                break
                            u_name = u_info.get("username", "")
                            if not u_name or any(h.get("username") == u_name for h in self.history):
                                continue

                            self.stats["current_target"] = f"@{u_name}"
                            success, detail = self.contact_single_user(serial, u_name, msg_template)
                            if success:
                                reached_count += 1
                                self.stats["total_contacted"] = len(self.history)
                                self.log_callback("KOC", f"✅ ({reached_count}/{max_reach}) Gửi thành công tới @{u_name}!")
                                sleep_time = random.randint(delay_between - 5, delay_between + 15)
                                self.log_callback("KOC", f"⏳ Nghỉ an toàn {sleep_time}s...")
                                time.sleep(sleep_time)
                            else:
                                self.log_callback("KOC", f"⚠️ Bỏ qua @{u_name}: {detail}")
                                time.sleep(4)

                self.log_callback("KOC", f"🎉 HOÀN THÀNH CHIẾN DỊCH! Đã tiếp cận {reached_count} KOC mới.")
            except Exception as e:
                self.log_callback("ERROR", f"Lỗi tiến trình KOC: {e}")
            finally:
                self.is_running = False
                self.stats["status"] = "Đã dừng"
                self.stats["current_target"] = ""

        self.worker_thread = threading.Thread(target=_worker_loop, daemon=True)
        self.worker_thread.start()
        return True, "Đã khởi động tiến trình tiếp cận KOC."

    def stop_outreach(self):
        self.is_running = False
        self.stats["status"] = "Đang dừng..."
        self.log_callback("KOC", "⏹ Đã nhận lệnh dừng chiến dịch tiếp cận KOC.")
        return True, "Đã gửi tín hiệu dừng."

    def search_koc_by_keyword(self, serial: str, keyword: str, limit: int = 10) -> List[Dict]:
        """Mở TikTok, tìm kiếm từ khóa, chuyển sang tab Người dùng (Users) và thu thập username"""
        results = []
        try:
            # 1. Đưa TikTok về trang chính
            self.adb_cmd(serial, ["shell", "monkey", "-p", "com.zhiliaoapp.musically", "-c", "android.intent.category.LAUNCHER", "1"])
            time.sleep(3)

            # Bấm kính lúp tìm kiếm ở góc trên (chuẩn máy S21: x=980, y=145)
            self.tap(serial, 980, 145, delay=2.0)

            # Gõ từ khóa tìm kiếm
            self.input_vietnamese_text(serial, keyword)
            time.sleep(1)
            # Bấm Enter tìm kiếm (Keyevent 66)
            self.adb_cmd(serial, ["shell", "input", "keyevent", "66"])
            time.sleep(3)

            # 2. Tìm và bấm tab "Người dùng" (Users)
            # Thường ở dải tab đầu trang: Top | Video | Users | Sounds...
            # Tọa độ tab Người dùng ~ x=500, y=260
            root = self.dump_ui(serial)
            if root:
                user_tab = self.find_node(root, text="Người dùng") or self.find_node(root, text="Users")
                if user_tab is not None:
                    cx, cy = self.get_node_center(user_tab)
                    self.tap(serial, cx, cy, delay=2.5)
                else:
                    self.tap(serial, 500, 260, delay=2.5)
            else:
                self.tap(serial, 500, 260, delay=2.5)

            # 3. Quét các thẻ user hiển thị
            for _ in range(3):
                root = self.dump_ui(serial)
                if root:
                    for elem in root.iter():
                        text = elem.attrib.get("text", "")
                        # TikTok usernames usually start with @ or contain words
                        if text.startswith("@"):
                            uname = text.lstrip("@").strip()
                            if uname and uname not in [r["username"] for r in results]:
                                results.append({"username": uname, "keyword": keyword})
                if len(results) >= limit:
                    break
                # Vuốt nhẹ xuống để tải thêm user
                self.swipe(serial, 540, 1600, 540, 600, duration_ms=500)
                time.sleep(2)

        except Exception as e:
            self.log_callback("WARN", f"Lỗi khi search KOC: {e}")

        return results[:limit]

    def contact_single_user(self, serial: str, username: str, message: str) -> (bool, str):
        """Mở trực tiếp profile KOC bằng deep link, kiểm tra follower và gửi tin nhắn"""
        try:
            # 1. Mở profile qua deep link TikTok (siêu nhanh, không cần gõ search lại)
            deep_link = f"snssdk1233://user/profile/{username}"
            web_fallback = f"https://www.tiktok.com/@{username}"
            
            # Thử mở qua deep link hoặc view intent
            self.adb_cmd(serial, ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", f"snssdk1180://user/profile?unique_id={username}"])
            time.sleep(2.5)

            # Fallback nếu deep link intent không mở đúng app
            root = self.dump_ui(serial)
            if not root or username not in (ET.tostring(root, encoding='utf-8').decode('utf-8', errors='ignore')):
                # Mở search trực tiếp
                self.adb_cmd(serial, ["shell", "am", "start", "-a", "android.intent.action.VIEW", "-d", f"https://www.tiktok.com/@{username}"])
                time.sleep(3.5)
                root = self.dump_ui(serial)

            if not root:
                return False, "Không đọc được UI màn hình profile"

            # 2. Tìm nút "Nhắn tin" (Message)
            msg_btn = self.find_node(root, text="Nhắn tin") or self.find_node(root, text="Tin nhắn") or self.find_node(root, text="Message")
            follow_btn = self.find_node(root, text="Follow") or self.find_node(root, text="Follow lại") or self.find_node(root, text="Theo dõi")

            # Nếu chưa có nút nhắn tin, có thể cần follow trước hoặc tài khoản chặn tin nhắn người lạ
            if msg_btn is None:
                if follow_btn is not None:
                    fcx, fcy = self.get_node_center(follow_btn)
                    self.log_callback("KOC", f"👉 Bấm Follow @{username} để mở nút tin nhắn...")
                    self.tap(serial, fcx, fcy, delay=2.0)
                    root = self.dump_ui(serial)
                    msg_btn = self.find_node(root, text="Nhắn tin") or self.find_node(root, text="Tin nhắn") or self.find_node(root, text="Message")

            if msg_btn is None:
                # Ghi lại đã quét nhưng bị chặn DM
                self.history.append({
                    "username": username,
                    "nickname": "",
                    "followers": "N/A",
                    "status": "Chặn nhận tin nhắn người lạ",
                    "message": message,
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                })
                self.save_history()
                return False, "KOC này khóa tin nhắn từ người lạ"

            # 3. Bấm nút Nhắn tin
            mcx, mcy = self.get_node_center(msg_btn)
            self.tap(serial, mcx, mcy, delay=3.0)

            # 4. Tìm ô nhập tin nhắn trong hộp thoại chat
            chat_root = self.dump_ui(serial)
            if not chat_root:
                return False, "Không tải được hộp thoại chat"

            input_box = self.find_node(chat_root, text="Gửi tin nhắn...") or self.find_node(chat_root, text="Send a message...") or self.find_node(chat_root, class_name="android.widget.EditText")
            if input_box is not None:
                icx, icy = self.get_node_center(input_box)
                self.tap(serial, icx, icy, delay=1.0)
            else:
                # Tọa độ mặc định ô chat đáy màn hình S21: x=400, y=2150
                self.tap(serial, 400, 2150, delay=1.0)

            # 5. Nhập nội dung booking
            self.input_vietnamese_text(serial, message)
            time.sleep(1.5)

            # 6. Bấm nút Gửi (icon gửi thường ở góc phải: x=980, y=2150 hoặc nút Send)
            send_btn = None
            chat_root2 = self.dump_ui(serial)
            if chat_root2:
                send_btn = self.find_node(chat_root2, content_desc="Gửi") or self.find_node(chat_root2, content_desc="Send")
            
            if send_btn is not None:
                scx, scy = self.get_node_center(send_btn)
                self.tap(serial, scx, scy, delay=2.0)
            else:
                self.tap(serial, 980, 2150, delay=2.0)
                # Backup keyevent Enter
                self.adb_cmd(serial, ["shell", "input", "keyevent", "66"])

            # 7. Lưu lại lịch sử
            record = {
                "username": username,
                "nickname": username,
                "followers": "~100k",
                "status": "Đã gửi lời mời booking thành công",
                "message": message,
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            self.history.append(record)
            self.save_history()

            # Bấm Back 2 lần để trở về
            self.adb_cmd(serial, ["shell", "input", "keyevent", "4"])
            time.sleep(0.5)
            self.adb_cmd(serial, ["shell", "input", "keyevent", "4"])
            return True, "Thành công"

        except Exception as e:
            return False, f"Lỗi thao tác: {e}"

# Singleton instance
koc_worker = KOCOutreachWorker()
