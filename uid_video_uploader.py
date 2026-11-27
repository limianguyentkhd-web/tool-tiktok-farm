"""
UID-Centric TikTok Video Uploader (Production Optimized)
Khóa chặt theo @username TikTok của từng máy, tra cứu tuyến nội dung (niche) trong channels_master_uid.json,
mỗi kênh có tuyến nội dung và kênh nguồn YouTube riêng biệt 100%.
Tự động tải video H.264 từ đúng kênh nguồn riêng nếu kho video trống.
Chống trùng lặp tuyệt đối qua videos_registry.json, đăng bài chuẩn SEO và dọn sạch bộ nhớ sau khi đăng.
"""

import os
import sys
import json
import time
import re
import hashlib
import subprocess
import base64
from typing import Dict, Optional, Tuple, List
import uuid
from yt_dlp import YoutubeDL
from core.video_registry import VideoRegistry

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MASTER_UID_PATH = os.path.join(BASE_DIR, "channels_master_uid.json")
REGISTRY_PATH = os.path.join(BASE_DIR, "videos_registry.json")

def calc_md5(filepath: str) -> str:
    """Tính hash MD5 của file để định danh video chống trùng lặp tuyệt đối."""
    hasher = hashlib.md5()
    with open(filepath, 'rb') as f:
        buf = f.read(65536)
        while len(buf) > 0:
            hasher.update(buf)
            buf = f.read(65536)
    return hasher.hexdigest()

class UIDTikTokUploader:
    def __init__(self):
        self.master_db = self._load_master_db()
        self.registry = self._load_registry()
        self.video_registry = VideoRegistry()

    def _load_master_db(self) -> Dict:
        if os.path.exists(MASTER_UID_PATH):
            with open(MASTER_UID_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    def _load_registry(self) -> Dict:
        if os.path.exists(REGISTRY_PATH):
            try:
                with open(REGISTRY_PATH, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                pass
        return {}

    def _save_registry(self):
        with open(REGISTRY_PATH, 'w', encoding='utf-8') as f:
            json.dump(self.registry, f, indent=4, ensure_ascii=False)

    def adb_cmd(self, endpoint: str, cmd_list: List[str]) -> subprocess.CompletedProcess:
        full_cmd = ["adb", "-s", endpoint] + cmd_list
        return subprocess.run(full_cmd, capture_output=True, text=True, errors="replace")

    def tap(self, endpoint: str, x: int, y: int):
        self.adb_cmd(endpoint, ["shell", "input", "tap", str(x), str(y)])

    def detect_username(self, endpoint: str) -> Tuple[Optional[str], Optional[str]]:
        """Đọc thẳng aweme_user.xml qua root su để lấy @username đang active."""
        cmd = ["shell", "su", "-c", "cat /data/data/com.zhiliaoapp.musically/shared_prefs/aweme_user.xml"]
        res = self.adb_cmd(endpoint, cmd)
        if res.returncode != 0 or not res.stdout:
            return None, None
        content = res.stdout

        # Ưu tiên tìm current_foreground_uid để lấy chính xác nick đang active khi máy có nhiều nick
        fg_m = re.search(r'<string name="current_foreground_uid">(\d+)</string>', content)
        if fg_m:
            fg_uid = fg_m.group(1)
            # Tìm block của uid này
            m_uid = re.search(rf'{fg_uid}_(?:significant_user_info|aweme_user_info)">.*?(?:unique_id&quot;:&quot;([^&]+)&quot;|"unique_id":"([^"]+)")', content)
            if m_uid:
                u = m_uid.group(1) or m_uid.group(2)
                m_nick = re.search(rf'{fg_uid}_(?:significant_user_info|aweme_user_info)">.*?(?:nickname&quot;:&quot;([^&]+)&quot;|"nickname":"([^"]+)")', content)
                n = (m_nick.group(1) or m_nick.group(2)) if m_nick else u
                if not u.startswith("@"):
                    u = "@" + u
                return u, n

        uids = re.findall(r'unique_id&quot;:&quot;([^&]+)&quot;', content)
        if not uids:
            uids = re.findall(r'"unique_id":"([^"]+)"', content)

        nicks = re.findall(r'nickname&quot;:&quot;([^&]+)&quot;', content)
        if not nicks:
            nicks = re.findall(r'"nickname":"([^"]+)"', content)

        active_uid = None
        for uid in reversed(uids):
            if uid.strip():
                active_uid = uid.strip()
                break

        active_nick = None
        for nick in reversed(nicks):
            if nick.strip():
                active_nick = nick.strip()
                break

        if active_uid:
            if not active_uid.startswith("@"):
                active_uid = "@" + active_uid
            return active_uid, active_nick

        return None, None

    def detect_all_accounts(self, endpoint: str) -> List[str]:
        """[Fix Hố 10] Đọc toàn bộ các @username đã đăng nhập trên máy từ aweme_user.xml."""
        cmd = ["shell", "su", "-c", "cat /data/data/com.zhiliaoapp.musically/shared_prefs/aweme_user.xml"]
        res = self.adb_cmd(endpoint, cmd)
        accounts = []
        if res.returncode == 0 and res.stdout:
            content = res.stdout
            uids = re.findall(r'unique_id&quot;:&quot;([^&]+)&quot;', content)
            if not uids:
                uids = re.findall(r'"unique_id":"([^"]+)"', content)
            for u in uids:
                clean_u = u.strip()
                if clean_u:
                    acc = clean_u if clean_u.startswith("@") else "@" + clean_u
                    if acc not in accounts:
                        accounts.append(acc)
        return accounts

    def clean_device_gallery(self, endpoint: str):
        """Xóa sạch các file tạm trên máy."""
        self.adb_cmd(endpoint, ["shell", "rm", "-f", "/sdcard/*.png", "/sdcard/DCIM/Camera/*", "/sdcard/Pictures/Screenshots/*"])

    def download_fresh_from_channel_source(self, username: str) -> bool:
        """Tải video mới từ đúng kênh nguồn riêng (source_youtube) của nick."""
        ch_info = self.master_db.get(username)
        if not ch_info:
            return False
        source_url = ch_info.get("source_youtube") or ch_info.get("source_backup")
        if not source_url or "Chưa có" in source_url:
            print(f"[{username}] ⚠️ Kênh chưa có URL nguồn riêng!")
            return False

        target_dir = os.path.join(BASE_DIR, ch_info.get("video_dir", "videos"))
        os.makedirs(target_dir, exist_ok=True)

        print(f"[{username}] ⬇️ Tự động kéo video từ nguồn riêng: {source_url} -> {target_dir}...")
        ydl_opts = {
            'outtmpl': os.path.join(target_dir, '%(title)s.%(ext)s'),
            'format': 'bestvideo[vcodec^=avc]+bestaudio[acodec^=mp4a]/best[vcodec^=avc]/best',
            'playlist_items': '1:3',
            'quiet': True,
            'no_warnings': True
        }
        try:
            with YoutubeDL(ydl_opts) as ydl:
                ydl.download([source_url])
            print(f"[{username}] ✅ Đã tải video H.264 mới vào kho riêng.")
            return True
        except Exception as e:
            print(f"[{username}] ❌ Lỗi tải video từ nguồn riêng: {e}")
            return False

    def get_unposted_video_for_channel(self, username: str, endpoint: str = "", job_id: str = "") -> Optional[Tuple[str, str]]:
        """Lấy 1 video chưa từng đăng cho kênh qua SQLite VideoRegistry (Cross-Process Safe)."""
        ch_info = self.master_db.get(username)
        if not ch_info:
            return None

        video_dir = os.path.join(BASE_DIR, ch_info.get("video_dir", "videos"))
        if not os.path.exists(video_dir):
            os.makedirs(video_dir, exist_ok=True)

        jid = job_id or uuid.uuid4().hex[:12]

        # 1. Đặt trước (reserve) video từ kho hiện tại qua SQLite Registry
        reservation = self.video_registry.reserve_unposted_video(video_dir, username, endpoint, jid)
        if reservation:
            return reservation

        # 2. Nếu kho riêng chưa có video chưa đăng, tự động tải từ nguồn riêng của kênh đó
        print(f"[{username}] 📂 Kho video '{video_dir}' chưa có video mới. Đang tải từ kênh nguồn riêng...")
        if self.download_fresh_from_channel_source(username):
            reservation = self.video_registry.reserve_unposted_video(video_dir, username, endpoint, jid)
            if reservation:
                return reservation

        return None

    def post_video_flow(self, endpoint: str, local_video_path: str, caption: str, target_username: str = "") -> bool:
        """
        Quy trình đăng video chuẩn 100% qua SmartPoster V3 State Guard:
        - Tự động nhận diện thiết bị & dọn sạch album cũ
        - Bắt buộc Video mode 60s & tab Videos trong Album
        - Gõ Caption tiếng Việt chuẩn Unicode qua AdbIME
        - Tự động bật High-Quality Uploads, đảm bảo Everyone, tắt Save to device
        - Tự động đóng popup sau đăng và chụp ảnh đối soát
        """
        from smart_poster import SmartPoster
        try:
            poster = SmartPoster(endpoint)
            proof = poster.post_video(local_video_path, caption, target_username or "")
            return bool(proof)
        except Exception as e:
            print(f"[{endpoint}] ❌ Lỗi SmartPoster trong post_video_flow: {e}")
            return False

    def run_upload_for_device(self, endpoint: str) -> bool:
        print(f"\n========================================================")
        print(f"🔍 ĐANG KIỂM TRA THIẾT BỊ: {endpoint}")
        print(f"========================================================")

        all_accounts = self.detect_all_accounts(endpoint)
        if not all_accounts:
            username, _ = self.detect_username(endpoint)
            if username:
                all_accounts = [username]

        if not all_accounts:
            print(f"[{endpoint}] ❌ Không thể đọc được @username TikTok. Có thể máy chưa đăng nhập!")
            return False

        # Lọc ra các nick có cấu hình trong channels_master_uid.json
        valid_targets = [u for u in all_accounts if u in self.master_db]
        if not valid_targets:
            # Fallback lấy danh sách nick gốc
            valid_targets = all_accounts

        print(f"[{endpoint}] 📱 Thiết bị có {len(all_accounts)} nick đã đăng nhập, {len(valid_targets)} nick farm hợp lệ: {valid_targets}")

        overall_success = True
        for target_idx, username in enumerate(valid_targets, 1):
            print(f"\n--- [{endpoint}] TIẾN HÀNH ĐĂNG NICK {target_idx}/{len(valid_targets)}: {username} ---")
            ch_cfg = self.master_db.get(username, {})
            if not ch_cfg:
                print(f"[{endpoint}] ⚠️ Kênh {username} chưa được định tuyến trong channels_master_uid.json! Bỏ qua.")
                continue

            print(f"[{endpoint}] 🎯 Tuyến nội dung (Niche): {ch_cfg.get('niche_raw')} ({ch_cfg.get('niche_slug')})")
            print(f"[{endpoint}] 🔗 Kênh nguồn riêng: {ch_cfg.get('source_youtube')}")
            print(f"[{endpoint}] 📂 Thư mục video: {ch_cfg.get('video_dir')}")

            job_id = uuid.uuid4().hex[:12]
            unposted = self.get_unposted_video_for_channel(username, endpoint, job_id)
            if not unposted:
                print(f"[{endpoint}] ⚠️ Không có video mới để đăng cho kênh {username}.")
                overall_success = False
                continue

            video_path, video_hash = unposted
            print(f"[{endpoint}] 🎬 Đã đặt trước video từ kho riêng: {os.path.basename(video_path)} [SHA-256: {video_hash[:8]}...]")
            self.video_registry.mark_uploading(video_hash, job_id, note=f"Bắt đầu upload sang {endpoint}")

            raw_name = os.path.splitext(os.path.basename(video_path))[0]
            clean_title = re.sub(r'#\S+', '', raw_name).strip()
            niche = ch_cfg.get('niche_slug', '')
            if niche == 'nhan_van' and any(c in clean_title.lower() for c in ['living', 'life', 'best']):
                caption = "Khoảnh khắc bình yên và hạnh phúc nhất #nhanvan #camdong #fyp #xuhuong"
            elif niche:
                caption = f"{clean_title} #{niche} #khampha #fyp #xuhuong"
            else:
                caption = f"{clean_title} #fyp #xuhuong"

            success = self.post_video_flow(endpoint, video_path, caption, target_username=username)
            if success:
                self.video_registry.mark_posted(video_hash, job_id, note=f"Đăng thành công trên {endpoint}")
                user_reg = self.registry.setdefault(username, {"posted_hashes": [], "posted_filenames": [], "history": []})
                user_reg["posted_hashes"].append(video_hash)
                user_reg["posted_filenames"].append(os.path.basename(video_path))
                user_reg["history"].append({
                    "file_name": os.path.basename(video_path),
                    "file_path": video_path,
                    "sha256": video_hash,
                    "caption": caption,
                    "endpoint": endpoint,
                    "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")
                })
                self._save_registry()
                print(f"[{endpoint}] 🏆 ĐĂNG THÀNH CÔNG VÀ ĐÃ KHÓA REGISTRY CHO {username}!")
            else:
                self.video_registry.mark_failed(video_hash, job_id, note=f"Đăng thất bại trên {endpoint}")
                print(f"[{endpoint}] ❌ Đăng video thất bại cho {username}.")
                overall_success = False
                overall_success = False

        return overall_success

if __name__ == '__main__':
    uploader = UIDTikTokUploader()
    if len(sys.argv) > 1:
        target_ep = sys.argv[1]
        uploader.run_upload_for_device(target_ep)
    else:
        print("Usage: python uid_video_uploader.py <endpoint>")
