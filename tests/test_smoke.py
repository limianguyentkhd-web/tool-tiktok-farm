# -*- coding: utf-8 -*-
"""
Smoke test suite cho các module lõi không phụ thuộc thiết bị Android thật.
Chạy: python tests/test_smoke.py
"""

import os
import sys
import json
import tempfile
import unittest

# Đảm bảo import được từ thư mục gốc
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)


class TestCoreImports(unittest.TestCase):
    """Kiểm tra toàn bộ module lõi có thể import trơn tru mà không lỗi cú pháp hay thiếu dependency."""

    def test_imports(self):
        import core.config
        import core.account_manager
        import core.video_processor
        import core.instagram_downloader
        import core.autonomous_worker
        import core.self_healing
        import core.ai_vision_agent
        import core.telegram_notifier
        import web_server
        self.assertTrue(True)


class TestAccountProfileManager(unittest.TestCase):
    """Kiểm tra RLock, atomic write và tạo backup .bak của AccountProfileManager."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.json_file = os.path.join(self.test_dir, "test_accounts.json")
        with open(self.json_file, "w", encoding="utf-8") as f:
            json.dump([{"serial": "dev001", "username": "@user1"}], f)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_atomic_write_and_bak(self):
        from core.account_manager import AccountProfileManager
        mgr = AccountProfileManager(self.json_file)

        # Upsert account (lồng lock: upsert -> save)
        mgr.upsert_account({"serial": "dev001", "status": "Ready"})
        self.assertEqual(mgr.get_by_serial("dev001")["status"], "Ready")

        # Kiểm tra file .bak được tạo
        bak_file = self.json_file + ".bak"
        self.assertTrue(os.path.exists(bak_file))

        # Kiểm tra nội dung JSON hợp lệ
        with open(self.json_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data[0]["status"], "Ready")

    def test_record_post_job(self):
        from core.account_manager import AccountProfileManager
        mgr = AccountProfileManager(self.json_file)
        job_data = {
            "job_id": "test_job_123",
            "serial": "dev001",
            "status": "prepared",
            "video_md5": "d41d8cd98f00b204e9800998ecf8427e"
        }
        mgr.record_post_job(job_data)
        from core.account_manager import POST_AUDIT_FILE
        self.assertTrue(os.path.exists(POST_AUDIT_FILE))
        with open(POST_AUDIT_FILE, "r", encoding="utf-8") as f:
            lines = [json.loads(line) for line in f if line.strip()]
        self.assertTrue(any(j.get("job_id") == "test_job_123" for j in lines))


class TestVideoValidation(unittest.TestCase):
    """Kiểm tra bộ xác thực video sau tải."""

    def test_validation_rules(self):
        from core.video_processor import VideoProcessor
        vp = VideoProcessor()

        # 1. File không tồn tại -> False
        self.assertFalse(vp.validate_downloaded_video("file_khong_ton_tai.mp4"))

        # 2. File quá nhỏ (<50KB) -> False và tự xóa
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            f.write(b"tiny content")
            p = f.name
        self.assertFalse(vp.validate_downloaded_video(p))
        self.assertFalse(os.path.exists(p))


class TestSystemConfig(unittest.TestCase):
    """Kiểm tra cấu hình mặc định."""

    def test_default_config(self):
        from core.config import DEFAULT_CONFIG
        self.assertIn("allow_insecure_tls_download", DEFAULT_CONFIG)
        self.assertFalse(DEFAULT_CONFIG["allow_insecure_tls_download"])


class TestPostReconciler(unittest.TestCase):
    """Kiểm tra module đối soát và truy vấn job pending."""

    def test_reconcile_imports_and_pending_lookup(self):
        from core.post_reconciler import PostReconciler
        from core.account_manager import AccountProfileManager
        from core.device_manager import DeviceManager

        test_dir = tempfile.mkdtemp()
        try:
            json_file = os.path.join(test_dir, "accounts.json")
            with open(json_file, "w", encoding="utf-8") as f:
                json.dump([], f)
            am = AccountProfileManager(json_file)
            dm = DeviceManager(adb_path="adb")
            reconciler = PostReconciler(dm, am)
            summary = reconciler.reconcile_all_pending()
            self.assertIn("total", summary)
            self.assertEqual(summary["total"], len(am.get_pending_post_jobs()))

            # Test device_busy callback
            busy_reconciler = PostReconciler(dm, am, is_busy_callback=lambda s: True)
            mock_job = {"job_id": "test_busy", "serial": "dev001", "status": "pending_verification"}
            res = busy_reconciler.reconcile_job(mock_job)
            self.assertEqual(res, "device_busy")
        finally:
            import shutil
            shutil.rmtree(test_dir, ignore_errors=True)


class TestVideoRegistry(unittest.TestCase):
    """Kiểm tra SQLite VideoRegistry: BEGIN IMMEDIATE, WAL mode, lock, deduplication và video_events."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.test_dir, "test_farm_videos.db")
        self.videos_dir = os.path.join(self.test_dir, "videos")
        os.makedirs(self.videos_dir, exist_ok=True)
        # Tạo 1 file video test
        self.sample_video = os.path.join(self.videos_dir, "sample.mp4")
        with open(self.sample_video, "wb") as f:
            f.write(b"video content for test" * 100)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_reservation_and_locking(self):
        from core.video_registry import VideoRegistry
        vr = VideoRegistry(self.db_path)

        # 1. Lần đầu reserve -> thành công
        res = vr.reserve_unposted_video(self.videos_dir, "user1", "serial01", "job_1")
        self.assertIsNotNone(res)
        vpath, vhash = res
        self.assertEqual(vpath, self.sample_video)

        # 2. Lần thứ 2 cố tình reserve cùng thư mục/file -> phải trả về None (đã bị lock/reserve)
        res2 = vr.reserve_unposted_video(self.videos_dir, "user2", "serial02", "job_2")
        self.assertIsNone(res2)

        # 3. Transition: reserved -> uploading -> posted
        self.assertTrue(vr.mark_uploading(vhash, "job_1"))
        st = vr.get_status(vhash)
        self.assertEqual(st["status"], "uploading")

        self.assertTrue(vr.mark_posted(vhash, "job_1", archive_path="/path/to/archive.mp4"))
        st_posted = vr.get_status(vhash)
        self.assertEqual(st_posted["status"], "posted")

        # 4. Kiểm tra lịch sử video_events
        with vr._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT from_status, to_status FROM video_events WHERE content_hash = ? ORDER BY id ASC", (vhash,))
            events = cursor.fetchall()
            # Sự kiện 1: NULL -> reserved; Sự kiện 2: reserved -> uploading; Sự kiện 3: uploading -> posted
            self.assertEqual(len(events), 3)
            self.assertEqual(events[0]["to_status"], "reserved")
            self.assertEqual(events[1]["to_status"], "uploading")
            self.assertEqual(events[2]["to_status"], "posted")

        # 5. Kiểm tra CHECK constraint: trạng thái lạ phải bị chặn
        with self.assertRaises(ValueError):
            vr.transition_status(vhash, "trang_thai_la")

    def test_stale_and_failed_not_auto_picked(self):
        from core.video_registry import VideoRegistry
        vr = VideoRegistry(self.db_path)

        # Reserve rồi chuyển thành failed
        res = vr.reserve_unposted_video(self.videos_dir, "user1", "serial01", "job_fail")
        self.assertIsNotNone(res)
        _, vhash = res
        vr.mark_failed(vhash, "job_fail", note="Xác nhận lỗi kiểm duyệt")

        # Quét lại thư mục: file failed TUYỆT ĐỐI không được tự động pick lại
        res_after_fail = vr.reserve_unposted_video(self.videos_dir, "user1", "serial01", "job_retry")
        self.assertIsNone(res_after_fail)

    def test_file_integrity_and_admin_resolve(self):
        from core.video_registry import VideoRegistry
        vr = VideoRegistry(self.db_path)

        # 1. Reserve file
        res = vr.reserve_unposted_video(self.videos_dir, "user1", "serial01", "job_integrity")
        self.assertIsNotNone(res)
        vpath, vhash = res

        # File ban đầu chưa bị sửa -> verify True
        self.assertTrue(vr.verify_file_unchanged(vhash, vpath))

        # Giả lập file bị ghi đè nội dung sau khi reserve
        with open(vpath, "wb") as f:
            f.write(b"tampered content" * 200)
        self.assertFalse(vr.verify_file_unchanged(vhash, vpath))

        # 2. Test Admin resolve: release
        vr.mark_failed(vhash, "job_integrity", note="Tampered")
        self.assertIsNotNone(vr.get_status(vhash))
        # Admin thực hiện release -> xóa row khỏi registry
        self.assertTrue(vr.admin_resolve_job(vhash, "release", note="Admin verified safe to release"))
        self.assertIsNone(vr.get_status(vhash))





if __name__ == "__main__":
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
