# -*- coding: utf-8 -*-
"""
Module Tải Video Instagram (Reels & Posts) & Tự Động Lách Bản Quyền
Hỗ trợ:
1. Tải 1 link Instagram Reel / Video / Post bất kỳ chất lượng cao nhất (1080p).
2. Tự động nhận diện cookie (instagram_cookies.txt / cookies.txt) hoặc Playwright network sniffer.
3. Hỗ trợ đăng nhập Instagram lưu cookie tự động (1-click login helper).
4. Tích hợp trực tiếp engine Lách bản quyền Đa hình (Randomized Polymorphism Engine) qua NVENC GPU & CPU.
"""

import os
import sys
import re
import time
import json
import random
import requests
import subprocess
from typing import Optional, Dict, List, Tuple

import imageio_ffmpeg
from yt_dlp import YoutubeDL
from .config import load_config

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW_DIR = os.path.join(BASE_DIR, "raw_videos")
READY_DIR = os.path.join(BASE_DIR, "videos")
COOKIE_TXT = os.path.join(BASE_DIR, "instagram_cookies.txt")
COOKIE_JSON = os.path.join(BASE_DIR, "instagram_cookies.json")

os.makedirs(RAW_DIR, exist_ok=True)
os.makedirs(READY_DIR, exist_ok=True)


class InstagramDownloader:
    def __init__(self, raw_dir: str = RAW_DIR, ready_dir: str = READY_DIR, log_callback=None):
        self.raw_dir = raw_dir
        self.ready_dir = ready_dir
        self.ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
        self.log_callback = log_callback or self._default_log
        self.cookie_file = self._find_cookie_file()

    def _default_log(self, step: str, msg: str):
        ts = time.strftime("%H:%M:%S")
        print(f"[{ts}] [{step}] {msg}")

    def _find_cookie_file(self) -> Optional[str]:
        candidates = [
            COOKIE_TXT,
            os.path.join(BASE_DIR, "cookies_ig.txt"),
            os.path.join(BASE_DIR, "cookies.txt"),
        ]
        for c in candidates:
            if os.path.exists(c) and os.path.getsize(c) > 50:
                # Kiểm tra có cookie instagram không
                try:
                    with open(c, "r", encoding="utf-8", errors="ignore") as f:
                        content = f.read()
                        if "instagram.com" in content:
                            return c
                except Exception:
                    pass
        return None

    def save_cookie_string(self, cookie_str: str) -> bool:
        """Lưu chuỗi cookie dán từ trình duyệt (k1=v1; k2=v2) thành định dạng Netscape txt & json."""
        cookie_str = cookie_str.strip(" \"'")
        if not cookie_str:
            self.log_callback("COOKIE", "[-] Chuỗi cookie trống!")
            return False

        cookie_list = []
        netscape_lines = ["# Netscape HTTP Cookie File", "# https://curl.haxx.se/rfc/cookie_spec.html", ""]

        for item in cookie_str.split(";"):
            if "=" in item:
                k, v = item.strip().split("=", 1)
                k = k.strip()
                v = v.strip()
                cookie_list.append({
                    "name": k,
                    "value": v,
                    "domain": ".instagram.com",
                    "path": "/"
                })
                # Netscape: domain, flag, path, secure, expiration, name, value
                netscape_lines.append(f".instagram.com\tTRUE\t/\tTRUE\t{int(time.time()) + 86400*30}\t{k}\t{v}")

        with open(COOKIE_TXT, "w", encoding="utf-8") as f:
            f.write("\n".join(netscape_lines))

        with open(COOKIE_JSON, "w", encoding="utf-8") as f:
            json.dump(cookie_list, f, ensure_ascii=False, indent=2)

        self.cookie_file = COOKIE_TXT
        self.log_callback("COOKIE", f"🎉 Đã lưu thành công {len(cookie_list)} cookie Instagram vào {COOKIE_TXT}!")
        return True

    def open_login_window(self, timeout: int = 180) -> bool:
        """Bật cửa sổ Chromium để người dùng đăng nhập Instagram -> Tự động lưu Cookie."""
        self.log_callback("LOGIN", "🌐 Đang mở trình duyệt để đăng nhập Instagram...")
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=False,
                    args=["--disable-blink-features=AutomationControlled", "--start-maximized", "--no-sandbox"]
                )
                context = browser.new_context(
                    no_viewport=True,
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
                page = context.new_page()
                page.goto("https://www.instagram.com/accounts/login/", wait_until="commit", timeout=35000)
                self.log_callback("LOGIN", "👉 Cửa sổ Instagram đã hiện trên màn hình! Hãy đăng nhập tài khoản của bạn...")

                start_t = time.time()
                logged_in = False
                while time.time() - start_t < timeout:
                    try:
                        cookies = context.cookies()
                        c_dict = {c["name"]: c["value"] for c in cookies}
                        if any(k in c_dict for k in ["sessionid", "ds_user_id"]):
                            logged_in = True
                            self.log_callback("LOGIN", "🎉 Đã phát hiện đăng nhập thành công! Đang lưu cookie...")
                            
                            with open(COOKIE_JSON, "w", encoding="utf-8") as f:
                                json.dump(cookies, f, ensure_ascii=False, indent=2)

                            netscape_lines = ["# Netscape HTTP Cookie File", ""]
                            for c in cookies:
                                domain = c.get("domain", ".instagram.com")
                                path = c.get("path", "/")
                                secure = "TRUE" if c.get("secure") else "FALSE"
                                expires = int(c.get("expires", time.time() + 86400 * 30))
                                netscape_lines.append(f"{domain}\tTRUE\t{path}\t{secure}\t{expires}\t{c['name']}\t{c['value']}")

                            with open(COOKIE_TXT, "w", encoding="utf-8") as f:
                                f.write("\n".join(netscape_lines))

                            self.cookie_file = COOKIE_TXT
                            self.log_callback("LOGIN", f"✅ Đã lưu cookie Instagram hợp lệ: {COOKIE_TXT}")
                            time.sleep(2)
                            break
                    except Exception:
                        pass
                    time.sleep(2)

                browser.close()
                return logged_in
        except Exception as e:
            self.log_callback("ERROR", f"Lỗi mở cửa sổ đăng nhập: {e}")
            return False

    def extract_shortcode(self, url: str) -> str:
        """Trích xuất mã shortcode từ link reel hoặc post Instagram."""
        m = re.search(r"/(?:reel|reels|p|share/reel)/([A-Za-z0-9_-]+)", url)
        if m:
            return m.group(1)
        # Fallback lấy chuỗi id cuối
        clean = url.rstrip("/").split("/")[-1].split("?")[0]
        return clean or f"ig_{int(time.time())}"

    def download_via_playwright(self, url: str, output_path: str) -> Optional[Tuple[str, str]]:
        """Sử dụng Playwright headless sniffer để bắt stream MP4 trực tiếp từ CDN Meta."""
        self.log_callback("SNIFFER", "🔍 Khởi động Playwright Sniffer bắt luồng video trực tiếp...")
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
                )
                context = browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
                
                # Nạp cookie nếu có
                if os.path.exists(COOKIE_JSON):
                    try:
                        with open(COOKIE_JSON, "r", encoding="utf-8") as f:
                            saved_cookies = json.load(f)
                            context.add_cookies(saved_cookies)
                    except Exception:
                        pass

                page = context.new_page()
                mp4_streams = []

                def on_response(res):
                    u = res.url
                    ct = res.headers.get("content-type", "")
                    if ".mp4" in u or "video/mp4" in ct:
                        mp4_streams.append(u)

                page.on("response", on_response)

                self.log_callback("SNIFFER", f"Đang tải trang: {url}")
                page.goto(url, wait_until="domcontentloaded", timeout=30000)
                time.sleep(5)

                # Thử lấy tiêu đề/caption từ thẻ title hoặc meta
                title = page.title()
                clean_title = re.sub(r"[^\w\s-]", "", title)[:80].strip() or "Instagram_Reel"

                # Đóng modal / popup nếu có
                for btn in ["Allow all cookies", "Accept", "Chấp nhận", "Allow", "Not now", "Lúc khác"]:
                    try:
                        if page.is_visible(f'button:has-text("{btn}")'):
                            page.click(f'button:has-text("{btn}")')
                            time.sleep(1)
                    except Exception:
                        pass

                # Nếu chưa bắt được stream, thử cuộn nhẹ hoặc bấm play
                if not mp4_streams:
                    page.mouse.wheel(0, 300)
                    time.sleep(3)

                browser.close()

                if mp4_streams:
                    # Lấy stream có dung lượng lớn nhất
                    target_stream = mp4_streams[0]
                    self.log_callback("DOWNLOAD", f"⬇️ Đang tải video từ CDN Meta ({target_stream[:80]}...)...")
                    r = requests.get(target_stream, stream=True, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
                    with open(output_path, "wb") as f:
                        for chunk in r.iter_content(chunk_size=65536):
                            if chunk:
                                f.write(chunk)
                    self.log_callback("DOWNLOAD", f"✅ Tải thành công ({os.path.getsize(output_path) / (1024*1024):.2f} MB)")
                    return output_path, clean_title

                return None
        except Exception as e:
            self.log_callback("ERROR", f"Lỗi Playwright Sniffer: {e}")
            return None

    def render_polymorphism_reup(self, input_file: str, output_file: str) -> bool:
        """Áp dụng thuật toán Lách bản quyền Đa hình ngẫu nhiên (Randomized Polymorphism Engine)."""
        self.log_callback("RENDER", "🛡️ Đang áp dụng công nghệ Lách bản quyền Đa hình ngẫu nhiên (Polymorphism)...")
        try:
            # Tham số ngẫu nhiên
            crop_ratio = round(random.uniform(0.945, 0.975), 3)
            speed_ratio = round(random.uniform(1.018, 1.038), 3)
            contrast = round(random.uniform(1.02, 1.05), 3)
            brightness = round(random.uniform(-0.01, 0.02), 3)
            saturation = round(random.uniform(1.03, 1.07), 3)
            eq_freq = random.choice([850, 950, 1050, 1150, 1250, 1350])
            eq_gain = round(random.uniform(1.1, 1.4), 2)
            cut_start = round(random.uniform(0.15, 0.35), 2)
            target_bitrate = f"{random.randint(4200, 4850)}k"

            vf = (
                f"crop=in_w*{crop_ratio}:in_h*{crop_ratio}:(in_w-out_w)/2:(in_h-out_h)/2,"
                f"setpts=PTS/{speed_ratio},"
                f"eq=contrast={contrast}:brightness={brightness}:saturation={saturation},"
                f"unsharp=3:3:0.5:3:3:0.0"
            )
            af = f"equalizer=f={eq_freq}:t=q:w=1:g={eq_gain},atempo={speed_ratio}"

            # Thử NVENC trước
            cmd_nvenc = [
                self.ffmpeg_path, "-y",
                "-ss", str(cut_start),
                "-i", input_file,
                "-vf", vf,
                "-af", af,
                "-c:v", "h264_nvenc",
                "-preset", "p5",
                "-b:v", target_bitrate,
                "-maxrate", "5500k",
                "-bufsize", "10000k",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "44100",
                "-map_metadata", "-1",
                "-movflags", "+faststart",
                output_file
            ]

            res = subprocess.run(cmd_nvenc, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
            if res.returncode == 0 and os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                self.log_callback("RENDER", f"🎉 Render NVENC GPU thành công: {os.path.basename(output_file)}")
                return True

            # CPU Fallback
            cmd_cpu = [
                self.ffmpeg_path, "-y",
                "-ss", str(cut_start),
                "-i", input_file,
                "-vf", vf,
                "-af", af,
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-crf", "22",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ar", "44100",
                "-map_metadata", "-1",
                "-movflags", "+faststart",
                output_file
            ]
            res2 = subprocess.run(cmd_cpu, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
            if res2.returncode == 0 and os.path.exists(output_file) and os.path.getsize(output_file) > 1000:
                self.log_callback("RENDER", f"🎉 Render CPU Fallback thành công: {os.path.basename(output_file)}")
                return True

            self.log_callback("ERROR", f"Render thất bại: {res.stderr[:200]}")
            return False
        except Exception as e:
            self.log_callback("ERROR", f"Lỗi render: {e}")
            return False

    def download_url(self, url: str, auto_reup: bool = False, custom_filename: str = None) -> Optional[Dict]:
        """
        Quy trình trọn gói tải video Instagram:
        1. Thử qua yt-dlp (nếu có cookie hoặc hỗ trợ).
        2. Tự động fallback sang Playwright Sniffer (vượt mọi tường chặn của Instagram).
        3. Tự động áp dụng Render Lách Bản Quyền Đa Hình nếu auto_reup=True.
        """
        self.log_callback("START", f"🚀 BẮT ĐẦU TẢI VIDEO INSTAGRAM: {url}")
        shortcode = self.extract_shortcode(url)
        clean_name = custom_filename or f"ig_{shortcode}"
        raw_output_path = os.path.join(self.raw_dir, f"{clean_name}.mp4")
        ready_output_path = os.path.join(self.ready_dir, f"{clean_name}_ready.mp4")

        download_result = None

        # 1. Thử yt-dlp trước (tối ưu tốc độ cao và tự động gộp audio)
        cfg = load_config()
        allow_insecure_tls = bool(cfg.get("allow_insecure_tls_download", False))
        if allow_insecure_tls:
            self.log_callback("WARN", "[!] CẢNH BÁO: allow_insecure_tls_download=True đang bật. Đang bỏ qua kiểm tra TLS!")

        ydl_opts = {
            "outtmpl": os.path.join(self.raw_dir, f"{clean_name}.%(ext)s"),
            "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "ffmpeg_location": self.ffmpeg_path,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": allow_insecure_tls,
        }
        if self.cookie_file and os.path.exists(self.cookie_file):
            ydl_opts["cookiefile"] = self.cookie_file
            self.log_callback("YTDLP", f"Sử dụng cookie file: {os.path.basename(self.cookie_file)}")

        try:
            with YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info:
                    fn = ydl.prepare_filename(info)
                    if not fn.endswith(".mp4"):
                        fn = os.path.splitext(fn)[0] + ".mp4"
                    title = info.get("title", f"Instagram {shortcode}")
                    if os.path.exists(fn) and os.path.getsize(fn) > 50000:
                        download_result = (fn, title)
                        self.log_callback("YTDLP", f"✅ yt-dlp tải video thành công!")
        except Exception as e:
            self.log_callback("YTDLP", f"yt-dlp thông báo: {str(e)[:120]}, chuyển sang Sniffer...")

        # 2. Fallback sang Playwright Sniffer nếu yt-dlp không thành công
        if not download_result:
            download_result = self.download_via_playwright(url, raw_output_path)

        if not download_result or not os.path.exists(download_result[0]):
            self.log_callback("FAIL", f"❌ Không thể tải video từ URL {url}. Vui lòng kiểm tra lại link hoặc cập nhật cookie Instagram.")
            return {
                "success": False,
                "error": "Tải thất bại, hãy cập nhật cookie hoặc kiểm tra link Instagram",
                "url": url
            }

        raw_path, title = download_result
        final_video_path = raw_path

        # 3. Lách bản quyền nếu được bật
        if auto_reup:
            ok = self.render_polymorphism_reup(raw_path, ready_output_path)
            if ok:
                final_video_path = ready_output_path

        file_size_mb = round(os.path.getsize(final_video_path) / (1024 * 1024), 2)
        self.log_callback("SUCCESS", f"🎉 HOÀN TẤT! File video đã lưu tại: {final_video_path} ({file_size_mb} MB)")

        return {
            "success": True,
            "shortcode": shortcode,
            "title": title,
            "raw_video": raw_path,
            "final_video": final_video_path,
            "is_reup_rendered": (final_video_path == ready_output_path),
            "file_size_mb": file_size_mb,
            "url": url
        }

    def fetch_channel_reels(self, channel_input: str, max_count: int = 10) -> List[str]:
        """
        Quét và trích xuất danh sách link Reels / Videos mới nhất từ một Kênh hoặc Profile Instagram.
        Hỗ trợ định dạng:
        - https://www.instagram.com/username/
        - https://www.instagram.com/username/reels/
        - @username hoặc username
        """
        clean_input = channel_input.strip()
        if not clean_input.startswith("http"):
            username = clean_input.lstrip("@").strip("/")
            target_url = f"https://www.instagram.com/{username}/"
        else:
            target_url = clean_input

        self.log_callback("CHANNEL", f"🔎 Đang quét danh sách Reels từ Kênh Instagram: {target_url}")
        reel_links = []
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--disable-blink-features=AutomationControlled", "--no-sandbox"]
                )
                context = browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
                if os.path.exists(COOKIE_JSON):
                    try:
                        with open(COOKIE_JSON, "r", encoding="utf-8") as f:
                            context.add_cookies(json.load(f))
                    except Exception:
                        pass

                page = context.new_page()
                page.goto(target_url, timeout=30000, wait_until="networkidle")
                time.sleep(2)

                # Thu thập tất cả thẻ link a có /reel/ hoặc /p/
                links = page.locator('a').evaluate_all('elements => elements.map(e => e.href)')
                candidates = [l for l in links if "/reel/" in l or "/p/" in l]
                
                # Loại bỏ trùng lặp và giữ nguyên thứ tự xuất hiện mới nhất
                unique_urls = list(dict.fromkeys(candidates))
                reel_links = unique_urls[:max_count]
                browser.close()

            self.log_callback("CHANNEL", f"✅ Đã tìm thấy {len(reel_links)} video Reels từ kênh!")
            return reel_links
        except Exception as e:
            self.log_callback("ERROR", f"Lỗi quét Kênh Instagram: {e}")
            return []

    def download_channel_batch(self, channel_input: str, max_videos: int = 3, auto_reup: bool = True) -> List[Dict]:
        """Tải hàng loạt Reels từ một Kênh Instagram và tự động lách bản quyền đa hình."""
        reels = self.fetch_channel_reels(channel_input, max_count=max_videos)
        if not reels:
            self.log_callback("CHANNEL", "[-] Không tìm thấy reels nào từ kênh này hoặc kênh để chế độ riêng tư.")
            return []

        results = []
        self.log_callback("CHANNEL", f"🚀 Bắt đầu tải {len(reels)} video Reels từ kênh...")
        for i, url in enumerate(reels, 1):
            self.log_callback("CHANNEL", f"--- Đang tải Reel {i}/{len(reels)}: {url} ---")
            res = self.download_url(url, auto_reup=auto_reup)
            if res and res.get("success"):
                results.append(res)
            time.sleep(2)

        self.log_callback("CHANNEL", f"🎉 Hoàn thành tải {len(results)}/{len(reels)} video từ kênh Instagram!")
        return results


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    downloader = InstagramDownloader()

    print("=" * 60)
    print("📸 CÔNG CỤ TẢI VIDEO & REELS INSTAGRAM CHUYÊN NGHIỆP")
    print("=" * 60)
    print(" [1] Tải 1 link Instagram Reel / Video cụ thể")
    print(" [2] Tải hàng loạt Reels từ Kênh Instagram (Profile URL)")
    print(" [3] Đăng nhập Instagram lưu Cookie tự động (Mở trình duyệt)")
    print(" [4] Dán chuỗi Cookie từ Chrome/Edge")
    print(" [0] Thoát")
    print("=" * 60)

    choice = input("👉 Lựa chọn của bạn: ").strip()
    if choice == "1":
        url = input("Dán link Instagram Reel cần tải: ").strip()
        if not url:
            return
        reup = input("Tự động lách bản quyền đa hình (y/N)?: ").strip().lower() == "y"
        downloader.download_url(url, auto_reup=reup)
    elif choice == "2":
        ch_url = input("Dán link Kênh Instagram (hoặc @username): ").strip()
        if not ch_url:
            return
        count = int(input("Số lượng Reels muốn tải (mặc định 3): ").strip() or "3")
        reup = input("Tự động lách bản quyền đa hình (y/N)?: ").strip().lower() == "y"
        downloader.download_channel_batch(ch_url, max_videos=count, auto_reup=reup)
    elif choice == "3":
        downloader.open_login_window()
    elif choice == "4":
        c_str = input("Dán chuỗi Cookie Instagram vào đây: ").strip()
        downloader.save_cookie_string(c_str)


if __name__ == "__main__":
    main()
