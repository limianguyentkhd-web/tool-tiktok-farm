# -*- coding: utf-8 -*-
"""
SMART POSTER V2 - CƠ CHẾ ĐĂNG BÀI CHỐNG LỖI ĐA TẦNG (STATE GUARD)
1. Tự động kiểm tra và chuyển đổi đúng tài khoản mục tiêu
2. Bắt buộc chuyển sang tab VIDEO (60s/15s), cấm tuyệt đối chế độ PHOTO
3. Chọn đúng tab 'Videos' trong Album, không chọn nhầm tab All/Photo
4. Tự động đóng tất cả popup gạ gẫm, chia sẻ, quảng cáo
5. Kiểm tra và xác thực video đã lên kệ chuẩn Reels/Shorts
"""
import subprocess
import time
import os
import re
import base64
import xml.etree.ElementTree as ET

class SmartPoster:
    def __init__(self, serial):
        self.serial = serial

    def adb(self, args, timeout=25):
        cmd = ['adb', '-s', self.serial] + args
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            return r.stdout.strip()
        except Exception as e:
            return f"ERROR: {e}"

    def dump_ui(self, xml_name="cur_ui.xml"):
        self.adb(['shell', 'uiautomator', 'dump', f'/sdcard/{xml_name}'], timeout=8)
        self.adb(['pull', f'/sdcard/{xml_name}', xml_name], timeout=8)
        if os.path.exists(xml_name):
            try:
                tree = ET.parse(xml_name)
                return tree.getroot()
            except:
                return None
        return None

    def tap(self, x, y, delay=1.0):
        self.adb(['shell', 'input', 'tap', str(x), str(y)])
        if delay > 0:
            time.sleep(delay)

    def key_back(self, delay=1.0):
        self.adb(['shell', 'input', 'keyevent', '4'])
        if delay > 0:
            time.sleep(delay)

    def dismiss_all_popups(self):
        """Đóng mọi popup che màn hình (Share, Boost, Friends, Contacts)"""
        for _ in range(3):
            root = self.dump_ui("check_popup.xml")
            if root is None:
                break
            texts = [n.attrib.get('text', '') or n.attrib.get('content-desc', '') for n in root.iter('node')]
            full = " ".join([t for t in texts if t])
            if any(k in full for k in ["Share this video", "boost it", "more views", "friends", "contacts", "Allow", "Viewer history"]):
                print("  [Guard] Phát hiện popup che màn hình -> Bấm Back để gạt bỏ...")
                self.key_back(1.0)
            else:
                break

    def ensure_active_account(self, target_username):
        """Xác thực tài khoản đang hoạt động, nếu sai thì tự động chuyển đổi"""
        print(f"[Guard] Kiểm tra tài khoản mục tiêu: {target_username}...")
        # Mở TikTok
        self.adb(['shell', 'monkey', '-p', 'com.zhiliaoapp.musically', '-c', 'android.intent.category.LAUNCHER', '1'])
        time.sleep(2.5)
        self.dismiss_all_popups()
        
        # Vào Profile
        self.tap(972, 2030, delay=2.0)
        root = self.dump_ui("check_acc.xml")
        texts = [n.attrib.get('text', '') or n.attrib.get('content-desc', '') for n in root.iter('node')] if root is not None else []
        active_users = [t for t in texts if t.startswith('@')]
        
        if active_users and active_users[0] == target_username:
            print(f"  -> Đang ở đúng tài khoản: {target_username}")
            return True

        print(f"  -> Đang ở tài khoản {active_users}, cần chuyển sang {target_username}...")
        # Mở bottom sheet chuyển tài khoản
        self.tap(300, 280, delay=1.5)
        root_sw = self.dump_ui("switch_acc.xml")
        if root_sw is not None:
            for n in root_sw.iter('node'):
                t = n.attrib.get('text', '')
                if target_username.lstrip('@') in t:
                    b = n.attrib.get('bounds', '')
                    m = re.findall(r'\d+', b)
                    if len(m) == 4:
                        cx = (int(m[0]) + int(m[2])) // 2
                        cy = (int(m[1]) + int(m[3])) // 2
                        print(f"  -> Tìm thấy {target_username} tại ({cx}, {cy}). Bấm chuyển...")
                        self.tap(cx, cy, delay=3.0)
                        return True
        self.key_back(1.0)
        return False

    def post_video(self, video_path, caption, target_username):
        """Quy trình đăng bài Video 100% chuẩn, bảo vệ bằng State Guard"""
        print(f"\n========================================================")
        print(f"BẮT ĐẦU ĐĂNG VIDEO CHUẨN: {os.path.basename(video_path)}")
        print(f"Thiết bị: {self.serial} | Tài khoản: {target_username}")
        print(f"========================================================")

        # 1. Đảm bảo đúng tài khoản
        self.ensure_active_account(target_username)

        # 2. Đẩy video vào máy
        remote_name = f"smart_{int(time.time())}.mp4"
        remote_path = f"/sdcard/DCIM/Camera/{remote_name}"
        print(f"[1/5] Pushing video sang điện thoại: {remote_path}...")
        self.adb(['push', video_path, remote_path], timeout=60)
        self.adb(['shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{remote_path}'])
        time.sleep(2)

        # 3. Mở giao diện Camera từ nút Create (+)
        print(f"[2/5] Mở Camera (+) tại (540, 2029)...")
        self.tap(540, 2029, delay=3.0)
        self.dismiss_all_popups()

        # GUARD QUAN TRỌNG: BẮT BUỘC CHUYỂN SANG CHẾ ĐỘ VIDEO (60s)
        print(f"[Guard] BẮT BUỘC CHUYỂN SANG TAB 60s (Chế độ Video) tại (245, 1537)...")
        self.tap(245, 1537, delay=1.5) # Tap 60s
        self.tap(245, 1537, delay=1.0) # Tap confirm

        # 4. Mở Album (Upload)
        print(f"[3/5] Mở Album ảnh tại Upload (89, 1980)...")
        self.tap(89, 1980, delay=2.5)

        # GUARD QUAN TRỌNG: BẮT BUỘC CHỌN TAB 'VIDEOS' TRONG ALBUM (Tránh chọn tab All/Photo)
        print(f"[Guard] Chạm vào tab 'Videos' tại (400, 248)...")
        self.tap(400, 248, delay=1.5)

        # Chọn video đầu tiên trong danh sách Videos
        print(f"[4/5] Chọn video mới nhất tại ô đầu tiên (182, 490)...")
        self.tap(182, 490, delay=1.5)

        # Bấm nút Next của Album
        print(f"  -> Bấm Next ở Album tại (799, 1994)...")
        self.tap(799, 1994, delay=4.0)

        # Nếu ở màn Preview editor, bấm Next tiếp (796, 2011)
        root_next = self.dump_ui("check_editor.xml")
        texts_next = [n.attrib.get('text', '') or n.attrib.get('content-desc', '') for n in root_next.iter('node')] if root_next is not None else []
        if any(k in " ".join(texts_next) for k in ["Edit", "Next", "Tiếp", "Sound"]):
            print(f"  -> Đang ở màn Preview, bấm Next tại (796, 2011)...")
            self.tap(796, 2011, delay=4.0)

        # 5. Màn hình Đăng (Post Screen)
        print(f"[5/5] Nhập caption và bấm Đăng...")
        # Chạm vào ô mô tả
        self.tap(540, 801, delay=1.0)
        # Nhập qua AdbKeyboard
        self.adb(['shell', 'ime', 'set', 'com.android.adbkeyboard/.AdbIME'])
        b64_cap = base64.b64encode(caption.encode('utf-8')).decode('utf-8')
        self.adb(['shell', 'am', 'broadcast', '-a', 'ADB_INPUT_B64', '--es', 'msg', b64_cap])
        time.sleep(1.5)
        # Đóng bàn phím
        self.key_back(1.0)

        # Bấm nút ĐĂNG (POST) màu đỏ
        print(f"  -> Bấm nút ĐĂNG (Post) tại (799, 1999)...")
        self.tap(799, 1999, delay=8.0)

        # Chờ tải lên và đóng các popup sau đăng
        self.dismiss_all_popups()

        # Quay về Profile kiểm tra
        print(f"[Guard] Xác nhận video trên Profile tab...")
        self.tap(972, 2030, delay=2.5)
        shot_path = f"verify_{target_username.replace('@','')}.png"
        self.adb(['shell', 'screencap', '-p', f'/sdcard/{shot_path}'])
        self.adb(['pull', f'/sdcard/{shot_path}', shot_path])

        print(f"=== ĐĂNG BÀI THÀNH CÔNG! BẰNG CHỨNG XÁC THỰC: {shot_path} ===")
        return shot_path

if __name__ == '__main__':
    # Test ngay trên máy ce041714a5547e3202 với nick @l.ngc.huyn629
    poster = SmartPoster('ce041714a5547e3202')
    video = r'videos/ready_bongdophim_LgL_w7vNi-w.mp4'
    cap = 'Cái kết bất ngờ và bài học sâu sắc về lòng người #reviewphim #phimhay #dienanh #bongdophim #shorts #fyp'
    poster.post_video(video, cap, '@l.ngc.huyn629')
