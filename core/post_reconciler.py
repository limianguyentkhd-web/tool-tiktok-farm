# -*- coding: utf-8 -*-
"""
Module Đối Soát Trạng Thái Đăng Bài (Post Reconciliation Engine)
Định kỳ kiểm tra các job đang ở trạng thái 'pending_verification' để khép kín vòng đời:
- Xác nhận bài đăng xuất hiện -> chuyển thành 'posted' & di chuyển video vào posted/
- Xác nhận lỗi (vi phạm/bản nháp/thất bại) -> chuyển thành 'failed' & di chuyển video vào failed/
- Giữ an toàn dữ liệu, tuyệt đối không xóa video gốc.
"""

import os
import time
import shutil
from typing import Dict, List, Optional, Callable
from datetime import datetime

from .device_manager import DeviceManager
from .account_manager import AccountProfileManager
from .video_registry import VideoRegistry


class PostReconciler:
    def __init__(
        self,
        device_mgr: DeviceManager,
        account_mgr: AccountProfileManager,
        log_callback: Optional[Callable[[str, str], None]] = None,
        is_busy_callback: Optional[Callable[[str], bool]] = None,
        timeout_seconds: float = 3600.0  # Quá 60 phút không thấy bài -> đánh dấu failed
    ):
        self.dm = device_mgr
        self.am = account_mgr
        self.vr = VideoRegistry()
        self.log_callback = log_callback or (lambda tag, msg: print(f"[{tag}] {msg}"))
        self.is_busy_callback = is_busy_callback
        self.timeout_seconds = timeout_seconds

    def log(self, tag: str, msg: str):
        self.log_callback(tag, msg)

    def _now(self) -> str:
        return time.strftime("%Y-%m-%dT%H:%M:%S")

    def _archive_video(self, source_path: str, state: str, job_id: str) -> str:
        """Di chuyển an toàn video vào thư mục tương ứng (posted hoặc failed)."""
        if not source_path or not os.path.isfile(source_path):
            return ""
        parent_dir = os.path.dirname(source_path)
        dest_dir = os.path.join(parent_dir, state)
        os.makedirs(dest_dir, exist_ok=True)
        dest_file = os.path.join(dest_dir, f"{job_id}_{os.path.basename(source_path)}")
        try:
            shutil.move(source_path, dest_file)
            return dest_file
        except OSError as e:
            self.log("RECONCILE", f"[-] Lỗi di chuyển file {source_path} -> {dest_file}: {e}")
            return ""

    def reconcile_job(self, job: Dict) -> str:
        """
        Đối soát 1 job pending_verification.
        Trả về: 'posted' | 'failed' | 'pending_verification' | 'device_offline'
        """
        job_id = job.get("job_id", "")
        serial = job.get("serial", "")
        video_path = job.get("video_path", "")
        submitted_at_str = job.get("submitted_at") or job.get("timestamp", "")

        # 1. Kiểm tra xem máy có đang bận chạy worker đăng bài/warmup không
        if self.is_busy_callback and self.is_busy_callback(serial):
            self.log("RECONCILE", f"Máy {serial} đang có worker chạy tác vụ, hoãn đối soát để tránh tranh chấp UI.")
            return "device_busy"

        # 2. Kiểm tra thiết bị có đang kết nối ADB không
        connected_devices = [d["serial"] for d in self.dm.scan_devices()]
        if serial not in connected_devices:
            self.log("RECONCILE", f"Máy {serial} đang offline, bỏ qua job {job_id} cho lượt đối soát sau.")
            return "device_offline"

        # 3. Điều hướng nhẹ sang Tab Profile để đối soát grid
        w, h = self.dm.get_screen_size(serial)
        profile_tab_x, profile_tab_y = int(w * 0.9), int(h * 0.95)
        self.dm.tap(serial, profile_tab_x, profile_tab_y)
        time.sleep(2.0)

        # 4. Thu thập bằng chứng đối soát mới
        audit_dir = os.path.join("logs", "audits")
        os.makedirs(audit_dir, exist_ok=True)
        stem = f"reconcile_{serial}_{job_id}_{int(time.time())}"
        shot_path = os.path.join(audit_dir, f"{stem}.png")
        ui_path = os.path.join(audit_dir, f"{stem}.xml")

        self.dm.take_screenshot(serial, shot_path)
        ui_text = ""
        if self.dm.dump_ui_xml(serial, ui_path):
            try:
                with open(ui_path, "r", encoding="utf-8", errors="replace") as f:
                    ui_text = f.read().lower()
            except OSError:
                pass

        # 5. Kiểm tra xem có còn bị kẹt ở màn hình Soạn thảo / Post không
        composer_markers = (
            "ai có thể xem", "who can watch", "lưu bản nháp", "drafts",
            "gắn thẻ người khác", "tag people", "thêm liên kết", "chọn ảnh bìa",
            "mô tả video của bạn"
        )
        is_on_composer = any(marker in ui_text for marker in composer_markers)

        sha = job.get("video_sha256") or job.get("video_hash", "")

        # 6. Kiểm tra dấu hiệu lỗi rõ ràng
        failures = (
            "network error", "try again", "checkpoint", "captcha",
            "community guidelines", "vi phạm", "lỗi mạng", "thử lại",
            "không thể đăng", "bị tạm ngưng"
        )
        if any(marker in ui_text for marker in failures):
            self.log("RECONCILE", f"❌ Phát hiện lỗi trên UI cho job {job_id}. Chuyển sang 'failed'.")
            archive_path = self._archive_video(video_path, "failed", job_id)
            job["status"] = "failed"
            job["reconciled_at"] = self._now()
            job["reconcile_shot"] = shot_path
            job["archive_path"] = archive_path
            self.am.record_post_job(job)
            if sha:
                self.vr.mark_failed(sha, job_id, archive_path=archive_path, note="Failed UI check in reconcile")
            self.am.update_status(serial, "Đăng thất bại", note="Xác nhận thất bại qua đối soát Profile")
            return "failed"

        # 7. Kiểm tra dấu hiệu Profile hợp lệ & có video trên grid
        # TUYỆT ĐỐI không chốt 'posted' chỉ vì caption nếu vẫn đang nằm ở màn hình Composer!
        profile_markers = (
            "chỉnh sửa hồ sơ", "edit profile", "chia sẻ hồ sơ", "share profile",
            "đang follow", "following", "follower"
        )
        is_on_profile = any(marker in ui_text for marker in profile_markers)

        grid_markers = (
            "lượt xem", "views", "vừa xong", "just now", "0", "1"
        )
        has_grid_signal = any(marker in ui_text for marker in grid_markers)

        # Kiểm tra đúng tài khoản nếu username được cung cấp
        expected_user = job.get("username", "").replace("@", "").lower()
        user_matched = bool(not expected_user or expected_user in ui_text)

        if not is_on_composer and is_on_profile and has_grid_signal and user_matched:
            self.log("RECONCILE", f"✅ Đã xác thực trên Profile của @{expected_user}: video đã lên grid cho job {job_id}! Chuyển sang 'posted'.")
            archive_path = self._archive_video(video_path, "posted", job_id)
            job["status"] = "posted"
            job["reconciled_at"] = self._now()
            job["reconcile_shot"] = shot_path
            job["archive_path"] = archive_path
            self.am.record_post_job(job)
            if sha:
                self.vr.mark_posted(sha, job_id, archive_path=archive_path, note="Reconciled confirmed posted")
            self.am.update_post_success(serial, job.get("video_filename", ""), "")
            return "posted"

        # 8. Kiểm tra quá hạn timeout (quá 60 phút mà vẫn không thấy xuất hiện trên grid)
        try:
            submitted_dt = datetime.fromisoformat(submitted_at_str)
            elapsed = (datetime.now() - submitted_dt).total_seconds()
            if elapsed > self.timeout_seconds:
                self.log("RECONCILE", f"⏱️ Job {job_id} đã quá hạn đối soát ({elapsed:.0f}s > {self.timeout_seconds}s). Đánh dấu 'failed'.")
                archive_path = self._archive_video(video_path, "failed", job_id)
                job["status"] = "failed"
                job["reconciled_at"] = self._now()
                job["reconcile_shot"] = shot_path
                job["note"] = f"Quá hạn đối soát {int(elapsed/60)} phút không xuất hiện trên Profile"
                job["archive_path"] = archive_path
                self.am.record_post_job(job)
                if sha:
                    self.vr.mark_failed(sha, job_id, archive_path=archive_path, note=f"Reconcile timeout {int(elapsed/60)}m")
                self.am.update_status(serial, "Đăng thất bại", note="Quá hạn đối soát")
                return "failed"
        except Exception:
            pass

        # 9. Chưa có kết luận rõ ràng -> vẫn giữ pending
        self.log("RECONCILE", f"⏳ Job {job_id} chưa có kết luận rõ ràng (đang xử lý/composer), giữ nguyên 'pending_verification'.")
        return "pending_verification"

    def reconcile_all_pending(self) -> Dict[str, int]:
        """Quét và đối soát tất cả các job đang pending_verification."""
        pending_jobs = self.am.get_pending_post_jobs()
        if not pending_jobs:
            self.log("RECONCILE", "Không có job nào đang ở trạng thái pending_verification.")
            return {"total": 0, "posted": 0, "failed": 0, "pending": 0, "offline": 0, "busy": 0}

        self.log("RECONCILE", f"🔍 Bắt đầu đối soát {len(pending_jobs)} job đang chờ xác minh...")
        summary = {"total": len(pending_jobs), "posted": 0, "failed": 0, "pending": 0, "offline": 0, "busy": 0}

        for job in pending_jobs:
            res = self.reconcile_job(job)
            if res == "posted":
                summary["posted"] += 1
            elif res == "failed":
                summary["failed"] += 1
            elif res == "device_offline":
                summary["offline"] += 1
            elif res == "device_busy":
                summary["busy"] += 1
            else:
                summary["pending"] += 1

        self.log("RECONCILE", f"🏁 Hoàn tất đối soát: {summary['posted']} Posted, {summary['failed']} Failed, {summary['pending']} Pending, {summary['offline']} Offline, {summary['busy']} Busy.")
        return summary
