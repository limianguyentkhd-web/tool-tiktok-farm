# -*- coding: utf-8 -*-
"""
Module Quản lý Hồ sơ Tài khoản & Kênh Nguồn (Account & Profile Manager)
Đảm bảo mỗi máy có 1 kênh nguồn riêng, 1 kho video riêng, không bao giờ đăng trùng lặp.

Thread-safety:
  - Dùng RLock (Reentrant Lock) để cho phép cùng thread gọi lồng lock
    (vd: upsert_account → save_accounts cùng giữ lock mà không deadlock).
  - save_accounts() ghi file nguyên tử: JSON → file tạm (uuid) → flush+fsync → os.replace().
    Đảm bảo không bao giờ để tai_khoan_farm.json ở trạng thái truncate/corrupt.
  - Giữ bản .bak cuối để có thể khôi phục thủ công nếu dữ liệu logic sai.
"""

import os
import json
import shutil
import tempfile
import threading
import uuid
from typing import List, Dict, Optional
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACCOUNTS_JSON = os.path.join(BASE_DIR, "tai_khoan_farm.json")
POST_AUDIT_FILE = os.path.join(BASE_DIR, "audit_results", "post_jobs.jsonl")


class AccountProfileManager:
    def __init__(self, json_file: str = ACCOUNTS_JSON):
        self.json_file = json_file
        self._lock = threading.RLock()   # RLock: cho phép cùng thread lock lồng nhau
        self.accounts: List[Dict] = []
        self.load_accounts()

    # ------------------------------------------------------------------
    # Đọc / Ghi file
    # ------------------------------------------------------------------

    def load_accounts(self) -> List[Dict]:
        """Đọc file JSON vào bộ nhớ. Fallback sang .bak nếu file chính lỗi."""
        with self._lock:
            for path in [self.json_file, self.json_file + ".bak"]:
                if not os.path.exists(path):
                    continue
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        self.accounts = json.load(f)
                    if path.endswith(".bak"):
                        print(f"[!] Đã khôi phục từ bản backup: {path}")
                    return self.accounts
                except Exception as e:
                    print(f"[!] Lỗi đọc {path}: {e}")
            self.accounts = []
            return self.accounts

    def save_accounts(self) -> bool:
        """
        Ghi file nguyên tử:
          1. Ghi JSON ra file tạm (uuid) cùng thư mục
          2. flush() + fsync() để đảm bảo dữ liệu xuống disk
          3. Sao chép file hiện tại thành .bak (bản phục hồi)
          4. os.replace() đổi tên file tạm → file chính (atomic trên NTFS)
        Toàn bộ nằm trong RLock nên caller đã giữ lock cũng an toàn.
        """
        with self._lock:
            dir_name = os.path.dirname(os.path.abspath(self.json_file))
            tmp_path = os.path.join(dir_name, f".accounts_tmp_{uuid.uuid4().hex}.json")
            try:
                # Bước 1+2: ghi + flush + fsync ra file tạm
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(self.accounts, f, ensure_ascii=False, indent=2)
                    f.flush()
                    os.fsync(f.fileno())

                # Bước 3: sao lưu file hiện tại thành .bak
                if os.path.exists(self.json_file):
                    shutil.copy2(self.json_file, self.json_file + ".bak")

                # Bước 4: atomic replace
                os.replace(tmp_path, self.json_file)
                return True

            except Exception as e:
                print(f"[-] Lỗi lưu tài khoản: {e}")
                # Dọn file tạm nếu còn sót
                if os.path.exists(tmp_path):
                    try:
                        os.remove(tmp_path)
                    except OSError:
                        pass
                return False

    # ------------------------------------------------------------------
    # Tra cứu (read-only — vẫn dùng lock để nhất quán khi list đang bị sửa)
    # ------------------------------------------------------------------

    def get_by_serial(self, serial: str) -> Optional[Dict]:
        with self._lock:
            for acc in self.accounts:
                if acc.get("serial") == serial:
                    return acc
            return None

    def is_source_already_posted(self, serial: str, source_url: str) -> bool:
        with self._lock:
            acc = self.get_by_serial(serial)
            if not acc:
                return False
            history = acc.get("posted_history", [])
            return source_url in history or acc.get("last_source_url") == source_url

    # ------------------------------------------------------------------
    # Cập nhật (read-modify-write — phải nằm trong lock)
    # ------------------------------------------------------------------

    def upsert_account(self, profile: Dict):
        """Thêm mới hoặc cập nhật hồ sơ theo serial. Ghi file nguyên tử sau khi sửa."""
        serial = profile.get("serial")
        with self._lock:
            for i, acc in enumerate(self.accounts):
                if acc.get("serial") == serial:
                    self.accounts[i].update(profile)
                    self.save_accounts()   # RLock: không deadlock dù đang giữ lock
                    return
            self.accounts.append(profile)
            self.save_accounts()

    def update_post_success(self, serial: str, video_title: str, source_url: str):
        """Cập nhật trạng thái sau khi máy đăng video thành công."""
        with self._lock:
            acc = self.get_by_serial(serial)
            if acc:
                acc["total_posts"] = acc.get("total_posts", 0) + 1
                acc["last_posted_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                acc["last_video_title"] = video_title
                acc["last_source_url"] = source_url
                acc["status"] = "Đã đăng xong"
                # Lưu lịch sử để không cào trùng
                posted_history = acc.setdefault("posted_history", [])
                if source_url and source_url not in posted_history:
                    posted_history.append(source_url)
                self.save_accounts()

    def update_status(self, serial: str, status: str, note: str = ""):
        with self._lock:
            acc = self.get_by_serial(serial)
            if acc:
                acc["status"] = status
                if note:
                    acc["note"] = note
                self.save_accounts()

    def record_post_job(self, job: Dict) -> None:
        """Append-only audit trail for a post attempt; never stores credentials."""
        with self._lock:
            os.makedirs(os.path.dirname(POST_AUDIT_FILE), exist_ok=True)
            with open(POST_AUDIT_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(job, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())

    def get_post_jobs(self) -> Dict[str, Dict]:
        """Đọc và trả về trạng thái mới nhất của tất cả job_id từ audit file.
        
        Vì audit_results/post_jobs.jsonl là append-only, một job có thể có nhiều
        dòng (prepared -> submit_attempted -> pending_verification -> posted/failed).
        Hàm này gộp theo job_id và đảm bảo lấy trạng thái sau cùng chính xác.
        """
        with self._lock:
            if not os.path.exists(POST_AUDIT_FILE):
                return {}
            jobs = {}
            try:
                with open(POST_AUDIT_FILE, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            record = json.loads(line)
                            jid = record.get("job_id")
                            if not jid:
                                continue
                            if jid not in jobs:
                                jobs[jid] = record
                            else:
                                # So sánh timestamp/verified_at/reconciled_at để chọn trạng thái mới nhất
                                prev_time = jobs[jid].get("reconciled_at") or jobs[jid].get("verified_at") or jobs[jid].get("submitted_at") or jobs[jid].get("timestamp", "")
                                curr_time = record.get("reconciled_at") or record.get("verified_at") or record.get("submitted_at") or record.get("timestamp", "")
                                if curr_time >= prev_time:
                                    jobs[jid] = record
                        except json.JSONDecodeError:
                            continue
            except OSError as e:
                print(f"[-] Lỗi đọc {POST_AUDIT_FILE}: {e}")
            return jobs

    def get_pending_post_jobs(self) -> List[Dict]:
        """Trả về danh sách các job có trạng thái mới nhất là pending_verification."""
        jobs = self.get_post_jobs()
        return [j for j in jobs.values() if j.get("status") == "pending_verification"]

