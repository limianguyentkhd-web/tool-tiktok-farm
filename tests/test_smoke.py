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



if __name__ == "__main__":
    suite = unittest.TestLoader().loadTestsFromModule(sys.modules[__name__])
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
