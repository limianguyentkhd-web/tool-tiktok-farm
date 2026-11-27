# -*- coding: utf-8 -*-
"""
Module Quản lý Khóa và Chống Trùng Video Toàn Cục (Cross-Process Video Registry)
Sử dụng SQLite với cơ chế Transaction nghiêm ngặt (BEGIN IMMEDIATE), WAL mode,
và bảng theo dõi sự kiện (video_events) để đảm bảo:
1. Đa tiến trình an toàn (Web Server Dashboard và CLI Uploader chạy độc lập không xung đột).
2. Định danh file bằng SHA-256 streaming chunked.
3. Chặn đăng trùng video trên toàn bộ dàn farm (Global Deduplication).
4. Không tự động mở khóa file stale_pending / failed cho đến khi đối soát rõ ràng.
"""

import os
import time
import sqlite3
import hashlib
from typing import Optional, Tuple, List, Dict
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "farm_videos.db")


class VideoRegistry:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        """Mở kết nối SQLite độc lập cho từng luồng/tiến trình (không chia sẻ connection)."""
        conn = sqlite3.connect(self.db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        # Bật WAL mode, busy timeout 10s và synchronous = FULL để bảo toàn dữ liệu tuyệt đối khi crash/mất điện
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA busy_timeout = 10000;")
        conn.execute("PRAGMA synchronous = FULL;")
        return conn

    def _init_db(self):
        """Khởi tạo schema bảng registry và bảng sự kiện video_events nếu chưa tồn tại."""
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS video_registry (
                    content_hash TEXT PRIMARY KEY,
                    video_filename TEXT NOT NULL,
                    video_path TEXT NOT NULL,
                    size_bytes INTEGER,
                    mtime REAL,
                    status TEXT NOT NULL CHECK (status IN ('reserved', 'uploading', 'posted', 'failed', 'stale_pending')),
                    job_id TEXT,
                    serial TEXT,
                    username TEXT,
                    reserved_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    archive_path TEXT,
                    note TEXT
                );
            """)
            # Hỗ trợ migration nếu bảng đã tồn tại từ trước mà thiếu cột size_bytes / mtime
            try:
                conn.execute("ALTER TABLE video_registry ADD COLUMN size_bytes INTEGER;")
            except Exception: pass
            try:
                conn.execute("ALTER TABLE video_registry ADD COLUMN mtime REAL;")
            except Exception: pass

            conn.execute("""
                CREATE TABLE IF NOT EXISTS video_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content_hash TEXT NOT NULL,
                    job_id TEXT,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    serial TEXT,
                    username TEXT,
                    timestamp TEXT NOT NULL,
                    note TEXT
                );
            """)
            # Index phục vụ truy vấn nhanh trạng thái và quét job stale
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_video_status_updated 
                ON video_registry(status, updated_at);
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_events_hash 
                ON video_events(content_hash);
            """)
            conn.commit()

    @staticmethod
    def _now() -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S")

    @staticmethod
    def calculate_sha256(file_path: str, chunk_size: int = 1024 * 1024) -> str:
        """Tính mã SHA-256 của file theo cơ chế streaming chunked, không nạp toàn bộ vào RAM."""
        digest = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(chunk_size), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def reserve_unposted_video(
        self,
        candidate_folder: str,
        username: str,
        serial: str,
        job_id: str
    ) -> Optional[Tuple[str, str]]:
        """
        Quét thư mục ứng viên và đặt trước (reserve) duy nhất 1 video chưa từng đăng.
        Thực hiện qua transaction BEGIN IMMEDIATE độc quyền:
        - Bỏ qua các file đã là 'posted', 'reserved', 'uploading', 'stale_pending', 'failed'.
        - Không bao giờ tự động tái sử dụng file failed hay stale_pending.
        - Trả về (video_path, content_hash) nếu reserve thành công, hoặc None.
        """
        if not os.path.isdir(candidate_folder):
            return None

        candidates = []
        for f in sorted(os.listdir(candidate_folder)):
            if f.lower().endswith(('.mp4', '.mov', '.mkv')) and not f.startswith("raw_"):
                candidates.append(os.path.join(candidate_folder, f))

        now_str = self._now()

        for video_path in candidates:
            try:
                content_hash = self.calculate_sha256(video_path)
            except OSError:
                continue

            conn = self._get_connection()
            try:
                # BEGIN IMMEDIATE: Khóa ghi độc quyền ngay tại thời điểm bắt đầu transaction
                conn.isolation_level = None
                cursor = conn.cursor()
                cursor.execute("BEGIN IMMEDIATE;")

                cursor.execute("SELECT status, job_id, updated_at FROM video_registry WHERE content_hash = ?", (content_hash,))
                row = cursor.fetchone()

                if row is not None:
                    status = row["status"]
                    # Nếu đang reserved/uploading mà quá 30 phút -> chuyển thành stale_pending để đối soát, KHÔNG pick lại
                    if status in ('reserved', 'uploading'):
                        try:
                            last_update = datetime.fromisoformat(row["updated_at"])
                            if (datetime.now() - last_update).total_seconds() > 1800:
                                cursor.execute(
                                    "UPDATE video_registry SET status = 'stale_pending', updated_at = ?, note = ? WHERE content_hash = ?",
                                    (now_str, "Tự động phát hiện treo lock quá 30 phút, chuyển chờ đối soát", content_hash)
                                )
                                cursor.execute(
                                    "INSERT INTO video_events (content_hash, job_id, from_status, to_status, serial, username, timestamp, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (content_hash, row["job_id"], status, 'stale_pending', serial, username, now_str, "Stale lock timeout > 30m")
                                )
                        except Exception:
                            pass
                    # Bỏ qua file này (vì đã posted, hoặc đang reserved/uploading/failed/stale_pending)
                    cursor.execute("COMMIT;")
                    continue

                # File hoàn toàn mới: Lấy size và mtime để đối soát tính toàn vẹn
                video_filename = os.path.basename(video_path)
                try:
                    fstat = os.stat(video_path)
                    sz_bytes = fstat.st_size
                    mod_time = fstat.st_mtime
                except OSError:
                    sz_bytes, mod_time = None, None

                cursor.execute("""
                    INSERT INTO video_registry (
                        content_hash, video_filename, video_path, size_bytes, mtime,
                        status, job_id, serial, username, reserved_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, 'reserved', ?, ?, ?, ?, ?)
                """, (content_hash, video_filename, os.path.abspath(video_path), sz_bytes, mod_time, job_id, serial, username, now_str, now_str))

                cursor.execute("""
                    INSERT INTO video_events (
                        content_hash, job_id, from_status, to_status,
                        serial, username, timestamp, note
                    ) VALUES (?, ?, NULL, 'reserved', ?, ?, ?, 'Reserved by worker')
                """, (content_hash, job_id, serial, username, now_str))

                cursor.execute("COMMIT;")
                return video_path, content_hash

            except sqlite3.OperationalError as e:
                try: cursor.execute("ROLLBACK;")
                except Exception: pass
                continue
            finally:
                conn.close()

        return None

    def transition_status(
        self,
        content_hash: str,
        to_status: str,
        job_id: str = "",
        note: str = "",
        archive_path: str = ""
    ) -> bool:
        """Chuyển trạng thái của video trong registry và ghi vết vào bảng video_events."""
        if to_status not in ('reserved', 'uploading', 'posted', 'failed', 'stale_pending'):
            raise ValueError(f"Trạng thái không hợp lệ: {to_status}")

        now_str = self._now()
        conn = self._get_connection()
        try:
            conn.isolation_level = None
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE;")

            cursor.execute("SELECT status, serial, username FROM video_registry WHERE content_hash = ?", (content_hash,))
            row = cursor.fetchone()
            if not row:
                cursor.execute("ROLLBACK;")
                return False

            from_status = row["status"]
            serial = row["serial"]
            username = row["username"]

            cursor.execute("""
                UPDATE video_registry 
                SET status = ?, updated_at = ?, note = ?, archive_path = COALESCE(NULLIF(?, ''), archive_path)
                WHERE content_hash = ?
            """, (to_status, now_str, note, archive_path, content_hash))

            cursor.execute("""
                INSERT INTO video_events (
                    content_hash, job_id, from_status, to_status,
                    serial, username, timestamp, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (content_hash, job_id, from_status, to_status, serial, username, now_str, note))

            cursor.execute("COMMIT;")
            return True
        except Exception as e:
            try: cursor.execute("ROLLBACK;")
            except Exception: pass
            print(f"[-] Lỗi transition_status ({content_hash} -> {to_status}): {e}")
            return False
        finally:
            conn.close()

    def mark_uploading(self, content_hash: str, job_id: str, note: str = "") -> bool:
        return self.transition_status(content_hash, "uploading", job_id, note)

    def mark_posted(self, content_hash: str, job_id: str, archive_path: str = "", note: str = "") -> bool:
        return self.transition_status(content_hash, "posted", job_id, note, archive_path)

    def mark_failed(self, content_hash: str, job_id: str, archive_path: str = "", note: str = "") -> bool:
        return self.transition_status(content_hash, "failed", job_id, note, archive_path)

    def mark_stale_pending(self, content_hash: str, job_id: str, note: str = "") -> bool:
        return self.transition_status(content_hash, "stale_pending", job_id, note)

    def get_status(self, content_hash: str) -> Optional[Dict]:
        """Truy vấn thông tin và trạng thái hiện tại của một mã hash."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM video_registry WHERE content_hash = ?", (content_hash,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_stale_jobs(self, timeout_seconds: int = 1800) -> List[Dict]:
        """Lấy danh sách các job bị treo ở trạng thái reserved/uploading quá hạn."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM video_registry WHERE status IN ('reserved', 'uploading', 'stale_pending')")
            rows = [dict(r) for r in cursor.fetchall()]

        stale = []
        now = datetime.now()
        for r in rows:
            if r["status"] == "stale_pending":
                stale.append(r)
                continue
            try:
                up_dt = datetime.fromisoformat(r["updated_at"])
                if (now - up_dt).total_seconds() > timeout_seconds:
                    stale.append(r)
            except Exception:
                pass
        return stale

    def verify_file_unchanged(self, content_hash: str, file_path: str) -> bool:
        """Kiểm tra kích thước và mtime của file có bị thay đổi sau khi đã đặt trước (reserve) không."""
        if not os.path.isfile(file_path):
            return False
        row = self.get_status(content_hash)
        if not row or row.get("size_bytes") is None:
            return True  # Fallback nếu bản ghi cũ chưa lưu thông số
        try:
            st = os.stat(file_path)
            if st.st_size != row["size_bytes"]:
                return False
            if abs(st.st_mtime - row["mtime"]) > 0.001:
                return False
            return True
        except OSError:
            return False

    def get_actionable_jobs(self, status: Optional[str] = None) -> List[Dict]:
        """Truy vấn các job cần quản trị viên can thiệp xử lý (stale_pending hoặc failed)."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            if status:
                cursor.execute("SELECT * FROM video_registry WHERE status = ? ORDER BY updated_at DESC", (status,))
            else:
                cursor.execute("SELECT * FROM video_registry WHERE status IN ('stale_pending', 'failed') ORDER BY updated_at DESC")
            return [dict(r) for r in cursor.fetchall()]

    def admin_resolve_job(self, content_hash: str, action: str, note: str = "") -> bool:
        """
        Thao tác quản trị thủ công để khép vòng đời cho các file stale_pending / failed:
        - action = 'release': Giải phóng hash khỏi registry (xóa row), ghi nhận sự kiện 'released'
          vào video_events. Cho phép hệ thống tái sử dụng file nếu người quản trị xác nhận video chưa từng submit.
        - action = 'archive_failed': Di chuyển file vào failed/ và chốt trạng thái 'failed' vĩnh viễn.
        - action = 'confirm_posted': Di chuyển file vào posted/ và chốt trạng thái 'posted' vĩnh viễn.
        """
        now_str = self._now()
        conn = self._get_connection()
        try:
            conn.isolation_level = None
            cursor = conn.cursor()
            cursor.execute("BEGIN IMMEDIATE;")

            cursor.execute("SELECT * FROM video_registry WHERE content_hash = ?", (content_hash,))
            row = cursor.fetchone()
            if not row:
                cursor.execute("ROLLBACK;")
                return False

            row_dict = dict(row)
            video_path = row_dict["video_path"]
            job_id = row_dict["job_id"] or ""
            serial = row_dict["serial"] or ""
            username = row_dict["username"] or ""
            from_status = row_dict["status"]

            if action == "release":
                cursor.execute("DELETE FROM video_registry WHERE content_hash = ?", (content_hash,))
                cursor.execute("""
                    INSERT INTO video_events (
                        content_hash, job_id, from_status, to_status,
                        serial, username, timestamp, note
                    ) VALUES (?, ?, ?, 'released', ?, ?, ?, ?)
                """, (content_hash, job_id, from_status, serial, username, now_str, f"Admin released: {note}"))

            elif action == "archive_failed":
                archive_path = ""
                if os.path.isfile(video_path):
                    failed_dir = os.path.join(os.path.dirname(video_path), "failed")
                    os.makedirs(failed_dir, exist_ok=True)
                    archive_path = os.path.join(failed_dir, f"{job_id}_{os.path.basename(video_path)}")
                    import shutil
                    shutil.move(video_path, archive_path)

                cursor.execute("""
                    UPDATE video_registry SET status = 'failed', updated_at = ?, note = ?, archive_path = ?
                    WHERE content_hash = ?
                """, (now_str, f"Admin archived failed: {note}", archive_path, content_hash))

                cursor.execute("""
                    INSERT INTO video_events (
                        content_hash, job_id, from_status, to_status,
                        serial, username, timestamp, note
                    ) VALUES (?, ?, ?, 'failed', ?, ?, ?, ?)
                """, (content_hash, job_id, from_status, serial, username, now_str, f"Admin marked failed: {note}"))

            elif action == "confirm_posted":
                archive_path = ""
                if os.path.isfile(video_path):
                    posted_dir = os.path.join(os.path.dirname(video_path), "posted")
                    os.makedirs(posted_dir, exist_ok=True)
                    archive_path = os.path.join(posted_dir, f"{job_id}_{os.path.basename(video_path)}")
                    import shutil
                    shutil.move(video_path, archive_path)

                cursor.execute("""
                    UPDATE video_registry SET status = 'posted', updated_at = ?, note = ?, archive_path = ?
                    WHERE content_hash = ?
                """, (now_str, f"Admin confirmed posted: {note}", archive_path, content_hash))

                cursor.execute("""
                    INSERT INTO video_events (
                        content_hash, job_id, from_status, to_status,
                        serial, username, timestamp, note
                    ) VALUES (?, ?, ?, 'posted', ?, ?, ?, ?)
                """, (content_hash, job_id, from_status, serial, username, now_str, f"Admin confirmed posted: {note}"))

            else:
                cursor.execute("ROLLBACK;")
                return False

            cursor.execute("COMMIT;")
            return True
        except Exception as e:
            try: cursor.execute("ROLLBACK;")
            except Exception: pass
            print(f"[-] Lỗi admin_resolve_job: {e}")
            return False
        finally:
            conn.close()
