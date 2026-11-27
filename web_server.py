import shutil
# -*- coding: utf-8 -*-
"""
Máy Chủ Giao Diện Web (Web Dashboard Server) cho TikTok Farm Studio
Khởi chạy dịch vụ Web UI để quản lý dàn Phone Farm từ mọi trình duyệt máy tính, điện thoại qua LAN/WAN.
"""

import os
import sys
import json
import threading
import time
from datetime import datetime

if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
from flask import Flask, render_template, request, jsonify, send_from_directory

# Đảm bảo đường dẫn gốc nằm trong sys.path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

RAW_VIDEOS_DIR = os.path.join(BASE_DIR, "raw_videos")
VIDEOS_DIR = os.path.join(BASE_DIR, "videos")

from core.config import load_config, save_config
from core.device_manager import DeviceManager
from core.account_manager import AccountProfileManager
from core.self_healing import SelfHealingEngine
from core.ai_vision_agent import VisionAIAgent
from core.telegram_notifier import TelegramNotifier
from core.video_processor import VideoProcessor
from core.autonomous_worker import AutonomousDeviceWorker
from core.koc_outreach_worker import koc_worker
from core.root_auditor import scan_all_devices_root
from core.auto_login_engine import auto_login_engine
import run_farm_stream

app = Flask(__name__, template_folder=os.path.join(BASE_DIR, "templates"))

# Khởi tạo lõi quản lý
config = load_config()
device_mgr = DeviceManager(config.get("adb_path"), config.get("adb_ports"))
account_mgr = AccountProfileManager()
self_healing = SelfHealingEngine(device_mgr)
ai_vision = VisionAIAgent(config.get("gemini_api_key"), config.get("gemini_model"))
telegram = TelegramNotifier(config.get("telegram_bot_token"), config.get("telegram_chat_id"))
video_proc = VideoProcessor()

# Bộ đệm log thời gian thực
logs_buffer = []
workers = {}          # serial -> AutonomousDeviceWorker
worker_threads = {}   # serial -> threading.Thread
running_threads = []
_workers_lock = threading.Lock()   # bảo vệ workers + worker_threads
_reconcile_lock = threading.Lock() # chống gọi lặp đối soát (idempotency)
_reconcile_running = False

def is_device_busy(serial: str) -> bool:
    """Kiểm tra máy có đang chạy worker đăng bài hoặc warmup không."""
    with _workers_lock:
        t = worker_threads.get(serial)
        return bool(t and t.is_alive())

# Whitelist field được phép chỉnh qua /api/profiles/save (không bao gồm credential/session)
EDITABLE_PROFILE_FIELDS = {
    "serial", "box_name", "username", "nickname", "topic", "niche",
    "video_folder", "source_channel_url", "backup_channel_url",
    "source_ig_url", "source_ig_name", "note", "notes",
}
EDITABLE_PROFILE_STR_MAX = 500   # giới hạn độ dài mỗi field

# Lock cho Instagram downloader
_instagram_lock = threading.Lock()

# Only return operational metadata to the dashboard.  Account credentials,
# mail addresses, proxy details, recovery data, and sessions must remain local.
PUBLIC_PROFILE_FIELDS = {
    "serial", "box_name", "username", "nickname", "topic", "niche",
    "video_folder", "source_channel_url", "total_posts", "total_posted",
    "last_posted_at", "last_video_title", "status", "note",
}

def public_profile(profile):
    return {key: profile[key] for key in PUBLIC_PROFILE_FIELDS if key in profile}

def add_log(tag: str, msg: str):
    timestamp = time.strftime("%H:%M:%S")
    entry = {"time": timestamp, "tag": tag, "msg": str(msg)}
    logs_buffer.append(entry)
    if len(logs_buffer) > 200:
        logs_buffer.pop(0)

koc_worker.log_callback = add_log
auto_login_engine.log_callback = add_log
farm_stream_thread = None
farm_stream_running = False

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/devices", methods=["GET"])
def get_devices():
    """Lấy danh sách thiết bị kèm thông tin hồ sơ tài khoản."""
    devices = device_mgr.scan_devices()
    result = []
    
    # Nếu chưa cắm máy thật, trả về danh sách hồ sơ từ file để hiển thị đầy đủ
    if not devices:
        for acc in account_mgr.accounts:
            result.append({
                "serial": acc.get("serial", "N/A"),
                "box_name": acc.get("box_name", "Thiết Bị Farm"),
                "username": acc.get("username", "Chưa gán"),
                "nickname": acc.get("nickname", ""),
                "topic": acc.get("topic") or acc.get("niche", "Chưa gán"),
                "source_channel_url": acc.get("source_channel_url", ""),
                "video_folder": acc.get("video_folder", "videos"),
                "total_posts": acc.get("total_posts", acc.get("total_posted", 0)),
                "battery": "100%",
                "login_type": acc.get("login_type", "Chưa phân loại"),
                "migration_guide": acc.get("migration_guide", ""),
                "pros": acc.get("pros", ""),
                "cons": acc.get("cons", ""),
                "status": acc.get("status", "Sẵn sàng (Offline)")
            })
        return jsonify(result)

    for dev in devices:
        serial = dev["serial"]
        acc = account_mgr.get_by_serial(serial) or {}
        result.append({
            "serial": serial,
            "box_name": acc.get("box_name", dev["model"]),
            "username": acc.get("username", "Chưa gán"),
            "nickname": acc.get("nickname", ""),
            "topic": acc.get("topic") or acc.get("niche", "Chưa gán"),
            "source_channel_url": acc.get("source_channel_url", ""),
            "video_folder": acc.get("video_folder", "videos"),
            "total_posts": acc.get("total_posts", acc.get("total_posted", 0)),
            "battery": dev["battery"],
            "login_type": acc.get("login_type", "Chưa phân loại"),
            "migration_guide": acc.get("migration_guide", ""),
            "pros": acc.get("pros", ""),
            "cons": acc.get("cons", ""),
            "status": acc.get("status", "Sẵn sàng (Online)")
        })
    return jsonify(result)

@app.route("/api/profiles", methods=["GET"])
def get_profiles():
    """Trả metadata vận hành; tuyệt đối không trả credential hay dữ liệu khôi phục."""
    return jsonify([public_profile(acc) for acc in account_mgr.accounts])

@app.route("/api/migration_guide", methods=["GET"])
def get_migration_guide():
    """Cung cấp cẩm nang và ma trận phân loại ưu nhược điểm cho từng kiểu đăng nhập."""
    guide = {
        "summary": "Cẩm nang quy chuẩn phân loại và di chuyển cuốn chiếu dàn nick Phone Farm",
        "methods": [
            {
                "type": "Hotmail / Outlook OTP",
                "badge_color": "#89b4fa",
                "icon": "📧",
                "count": 6,
                "examples": ["Hoà Slayy (@hoaslay.11)", "siu2 (@bernicegibbs1983)", "Trần Gia Hân (@wiattmjwf4z)", "Kim Trang (@kim.trang333)", "Bếp Nhà Chill (@bep.nha.chill)", "Trần Như Quỳnh (@trn.nh.qunh0819)"],
                "pros": [
                    "Độ bền cao, tài khoản gắn liền với email có thể đổi mật khẩu bất kỳ lúc nào.",
                    "Khôi phục được tài khoản nếu vô tình bị văng hoặc đăng xuất.",
                    "Sử dụng chung tool Playwright tự động đọc OTP hộp thư đến mà không cần can thiệp thủ công."
                ],
                "cons": [
                    "Microsoft tắt Basic Auth (IMAP/POP3), bắt buộc phải có trình duyệt Webmail để đọc OTP.",
                    "Có thể bị Microsoft yêu cầu xác thực email phụ (Recovery Email).",
                    "Rủi ro dính Passkey phần cứng nếu người bán bật tính năng Passkey trước đó."
                ],
                "checklist": [
                    "B1: Tại màn hình Login TikTok, nhập USERNAME (hoặc Email đầy đủ).",
                    "B2: Bấm Continue -> Bấm 'Need help logging in?' -> Chọn 'Use password instead' nhập pass TikTok.",
                    "B3: Nếu TikTok bắt xác minh email -> Chạy tool Playwright tự động đọc mã 6 số từ Hotmail (kiểm tra cả Inbox và Junk Email).",
                    "B4: Tuyệt đối không bật Passkey bảo mật phần cứng."
                ]
            },
            {
                "type": "Google OAuth (Gmail)",
                "badge_color": "#a6e3a1",
                "icon": "🇬",
                "count": 2,
                "examples": ["anh kyanbh (@anh.kyanbh)", "anhkusy (@anhkusy)"],
                "pros": [
                    "Độ Trust (uy tín) cao nhất với thuật toán TikTok, cực kỳ hiếm khi bị checkpoint hay bóp tương tác.",
                    "Đăng nhập 1 chạm siêu tốc qua nút 'Continue with Google' trên Android.",
                    "Tương thích hoàn hảo với hệ sinh thái Google Play và dịch vụ Google."
                ],
                "cons": [
                    "Phải đăng nhập tài khoản Gmail vào phần Cài đặt Android của điện thoại trước.",
                    "Nếu Google kích hoạt bảo mật 2 bước (2FA) đòi xác nhận điện thoại cũ thì khó đăng nhập máy mới."
                ],
                "checklist": [
                    "B1: Vào Cài đặt Android -> Tài khoản -> Thêm tài khoản Google.",
                    "B2: Lưu sẵn 10 mã dự phòng Google (Backup Codes 8 số) vào kho lưu trữ để vượt 2FA khi đổi máy.",
                    "B3: Mở TikTok -> Chọn 'Continue with Google' -> Chọn Gmail tương ứng là vào thẳng."
                ]
            },
            {
                "type": "Webmail Domain (Riêng)",
                "badge_color": "#f9e2af",
                "icon": "🌐",
                "count": 6,
                "examples": ["Xem Gì Hôm Nay", "Pháp Sư Công Nghệ", "Thế Giới Kỳ Thú", "Động Phim Hay", "Giải Mã 3D", "Khoa Học Huyền Bí"],
                "pros": [
                    "Có sẵn bộ Session Cookie + Token (tt_csrf_token) nạp trực tiếp qua file hệ thống.",
                    "Nhận mã OTP qua link webmail riêng (primehubcloud, megacloudx, trustlark) tức thì, không bị chặn bot như Hotmail.",
                    "Phù hợp nhất để chạy luồng API hoặc tự động hóa quy mô lớn."
                ],
                "cons": [
                    "Tên miền webmail riêng của bên bán có thể bị hết hạn/chết sau vài tháng.",
                    "Khó chuyển nhượng hoặc đổi sang email cá nhân nếu webmail bị mất quyền truy cập."
                ],
                "checklist": [
                    "B1: Lưu trữ file parsed_new_clones.json chứa đầy đủ Cookie và Webmail Link.",
                    "B2: Khi chuyển máy, ưu tiên đăng nhập bằng Username TikTok + Mật Khẩu TikTok.",
                    "B3: Nếu cần di chuyển siêu tốc giữa các máy Root: Copy file aweme_user.xml qua adb su là máy nhận nick ngay lập tức không cần đăng nhập."
                ]
            },
            {
                "type": "Facebook OAuth",
                "badge_color": "#cba6f7",
                "icon": "🇫",
                "count": 1,
                "examples": ["Góc Hay Mỗi Ngày (@gochaymoingay12 - 1091 Follow, TikTok Shop)"],
                "pros": [
                    "Tài khoản cổ, độ trust cực cao, có sẵn tính năng TikTok Shop và phát Live Studio.",
                    "Đăng nhập trực tiếp thông qua ứng dụng Facebook trên điện thoại."
                ],
                "cons": [
                    "Phụ thuộc 100% vào tài khoản Facebook liên kết (nếu FB dính checkpoint 956 thì TikTok có thể bị ảnh hưởng).",
                    "Cần duy trì app Facebook trên máy."
                ],
                "checklist": [
                    "B1: Cài đặt và đăng nhập app Facebook trên máy mới.",
                    "B2: Mở TikTok -> Chọn 'Continue with Facebook'.",
                    "B3: Khuyên dùng: Vào Cài đặt bảo mật TikTok liên kết thêm 1 Email phụ độc lập để làm đường cứu hộ."
                ]
            },
            {
                "type": "Direct Password (ID/Pass Thuần)",
                "badge_color": "#fab387",
                "icon": "🔑",
                "count": 1,
                "examples": ["_ngminh (@nguyennminhh256 - Máy mẫu)"],
                "pros": [
                    "Đơn giản nhất, chỉ cần ID + Mật khẩu, không phụ thuộc dịch vụ mail nào."
                ],
                "cons": [
                    "Nếu chuyển máy mới đột ngột với IP khác, TikTok có thể nghi ngờ thiết bị lạ (New Device Checkpoint)."
                ],
                "checklist": [
                    "B1: Đảm bảo máy mới đã kết nối Proxy cùng dải mạng Việt Nam.",
                    "B2: Nhập Username -> Nhập Mật khẩu.",
                    "B3: Lướt dạo (Warmup) 5-10 phút trước khi bắt đầu đăng video."
                ]
            },
            {
                "type": "Passkey Phần Cứng (CẢNH BÁO LỖI)",
                "badge_color": "#f38ba8",
                "icon": "🚫",
                "count": 1,
                "examples": ["Nick số 6 (tavarisledon04011979gmt) - ĐÃ BÔI ĐỎ"],
                "pros": ["Không có ưu điểm cho dàn farm."],
                "cons": ["Bị khóa chặt vào chip bảo mật phần cứng của thiết bị trước đó, sang máy mới KHÔNG THỂ VƯỢT QUA."],
                "checklist": [
                    "Quy tắc cuốn chiếu: Khi phát hiện màn hình 'Passkey', lập tức bỏ qua, không mất thời gian thử lại.",
                    "Bôi đỏ trên Excel và gom danh sách gửi nhà cung cấp để yêu cầu bảo hành hoặc đổi nick mới."
                ]
            }
        ]
    }
    return jsonify(guide)


@app.route("/api/profiles/save", methods=["POST"])
def save_profile():
    data = request.json or {}
    serial = data.get("serial")
    if not serial or not isinstance(serial, str) or len(serial) > 64:
        return jsonify({"status": "error", "message": "Thiếu hoặc sai định dạng serial thiết bị"}), 400

    # Whitelist: chỉ nhận metadata, không nhận credential/session/stats
    filtered = {}
    for field in EDITABLE_PROFILE_FIELDS:
        if field not in data:
            continue
        val = data[field]
        if not isinstance(val, str):
            return jsonify({"status": "error", "message": f"Field '{field}' phải là chuỗi văn bản"}), 400
        if len(val) > EDITABLE_PROFILE_STR_MAX:
            return jsonify({"status": "error", "message": f"Field '{field}' vượt quá {EDITABLE_PROFILE_STR_MAX} ký tự"}), 400
        filtered[field] = val.strip()

    if not filtered:
        return jsonify({"status": "error", "message": "Không có field hợp lệ nào để lưu"}), 400

    account_mgr.upsert_account(filtered)
    add_log("PROFILE", f"Đã lưu hồ sơ máy {serial}: {filtered.get('username', '')}")
    return jsonify({"status": "ok", "message": "Đã lưu hồ sơ thành công", "saved_fields": list(filtered.keys())})

@app.route("/api/config", methods=["GET", "POST"])
def handle_config():
    global config
    if request.method == "POST":
        new_cfg = request.json or {}
        config.update(new_cfg)
        save_config(config)
        add_log("SYS", "Đã cập nhật cấu hình hệ thống config.json")
        return jsonify({"status": "ok"})
    # GET: trả config nhưng che các secret key
    SECRET_KEYS = {"gemini_api_key", "telegram_bot_token", "telegram_token",
                   "openai_api_key", "deepseek_api_key", "api_key", "bot_token"}
    safe_cfg = {}
    for k, v in config.items():
        if k in SECRET_KEYS:
            # Chỉ hiện 4 ký tự đầu để xác nhận key đã được set
            prefix = str(v)[:4] if v else ""
            safe_cfg[k] = f"{prefix}****" if prefix else "***"
        else:
            safe_cfg[k] = v
    return jsonify(safe_cfg)

@app.route("/api/action/start_all", methods=["POST"])
def start_auto_post_all():
    devices = device_mgr.scan_devices()
    if not devices:
        add_log("WARN", "Không tìm thấy thiết bị kết nối qua ADB! Đang chạy mô phỏng.")
        return jsonify({"status": "warn", "message": "Không có máy thật kết nối, vui lòng kiểm tra cổng ADB"})

    started, skipped = [], []

    with _workers_lock:
        for dev in devices:
            serial = dev["serial"]
            # Bỏ qua nếu thread cũ còn sống
            if serial in worker_threads and worker_threads[serial].is_alive():
                skipped.append(serial)
                continue

            acc = account_mgr.get_by_serial(serial) or {"serial": serial, "box_name": dev["model"]}
            worker = AutonomousDeviceWorker(
                serial=serial,
                account_profile=acc,
                device_mgr=device_mgr,
                self_healing=self_healing,
                ai_vision=ai_vision,
                telegram_notifier=telegram,
                video_proc=video_proc,
                account_mgr=account_mgr,
                log_callback=lambda s, m: add_log(s[-6:], m)
            )
            workers[serial] = worker

            def _run(w=worker, s=serial):
                try:
                    w.run_post_cycle()
                except Exception as ex:
                    add_log("ERR", f"[{s}] Worker lỗi: {ex}")
                finally:
                    with _workers_lock:
                        workers.pop(s, None)
                        worker_threads.pop(s, None)

            t = threading.Thread(target=_run, daemon=True)
            worker_threads[serial] = t
            running_threads.append(t)
            t.start()
            started.append(serial)

    add_log("SYS", f"🚀 start_all: bắt đầu {len(started)} máy, bỏ qua {len(skipped)} máy đang chạy.")
    return jsonify({
        "status": "ok",
        "started": started,
        "skipped": skipped,
        "message": f"Đã kích hoạt {len(started)} luồng tự hành. Bỏ qua {len(skipped)} máy đang chạy."
    })

@app.route("/api/action/warmup_all", methods=["POST"])
def start_warmup_all():
    devices = device_mgr.scan_devices()
    if not devices:
        return jsonify({"status": "warn", "message": "Không có máy thật kết nối"})

    started, skipped = [], []

    with _workers_lock:
        for dev in devices:
            serial = dev["serial"]
            if serial in worker_threads and worker_threads[serial].is_alive():
                skipped.append(serial)
                continue

            acc = account_mgr.get_by_serial(serial) or {"serial": serial}
            worker = AutonomousDeviceWorker(
                serial=serial,
                account_profile=acc,
                device_mgr=device_mgr,
                self_healing=self_healing,
                ai_vision=ai_vision,
                telegram_notifier=telegram,
                video_proc=video_proc,
                account_mgr=account_mgr,
                log_callback=lambda s, m: add_log(s[-6:], m)
            )
            workers[serial] = worker

            def _warmup(w=worker, s=serial):
                try:
                    w.run_warmup(15)
                except Exception as ex:
                    add_log("ERR", f"[{s}] Warmup lỗi: {ex}")
                finally:
                    with _workers_lock:
                        workers.pop(s, None)
                        worker_threads.pop(s, None)

            t = threading.Thread(target=_warmup, daemon=True)
            worker_threads[serial] = t
            running_threads.append(t)
            t.start()
            started.append(serial)

    add_log("WARMUP", f"❤️ warmup_all: bắt đầu {len(started)} máy, bỏ qua {len(skipped)} máy đang chạy.")
    return jsonify({
        "status": "ok",
        "started": started,
        "skipped": skipped,
        "message": f"Đã bắt đầu nuôi nick {len(started)} máy. Bỏ qua {len(skipped)} máy đang chạy."
    })

@app.route("/api/action/stop_all", methods=["POST"])
def stop_all():
    global farm_stream_running
    farm_stream_running = False
    for w in workers.values():
        w.stop()
    workers.clear()
    koc_worker.stop_outreach()
    add_log("SYS", "⏹ Đã gửi tín hiệu dừng tới toàn bộ Worker và Luồng chạy.")
    return jsonify({"status": "ok", "message": "Đã dừng toàn bộ"})

@app.route("/api/action/root_live_scan", methods=["GET", "POST"])
def root_live_scan():
    """Rà soát trực tiếp 100% tài khoản TikTok trên toàn dàn qua adb su."""
    add_log("ROOT_SCAN", "🔍 Đang rà soát file aweme_user.xml qua root trên toàn bộ dàn máy...")
    try:
        report = scan_all_devices_root()
        add_log("ROOT_SCAN", f"✅ Hoàn tất! Quét {report['total_online']} máy: {report['logged_in_count']} ĐÃ CÓ NICK, {report['empty_count']} TRỐNG.")
        return jsonify({"status": "ok", "data": report})
    except Exception as e:
        add_log("ROOT_SCAN", f"❌ Lỗi rà soát: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/api/action/reconcile_jobs", methods=["GET", "POST"])
def api_reconcile_jobs():
    """Xem danh sách hoặc kích hoạt đối soát lại các job đang ở trạng thái pending_verification."""
    global _reconcile_running
    if request.method == "POST":
        with _reconcile_lock:
            if _reconcile_running:
                return jsonify({"status": "warn", "message": "Tiến trình đối soát đang chạy ngầm, vui lòng đợi!"}), 409
            _reconcile_running = True

        def _bg_reconcile():
            global _reconcile_running
            try:
                from core.post_reconciler import PostReconciler
                reconciler = PostReconciler(
                    device_mgr=device_mgr,
                    account_mgr=account_mgr,
                    log_callback=lambda tag, msg: add_log(tag, msg),
                    is_busy_callback=is_device_busy
                )
                add_log("RECONCILE", "🔄 Bắt đầu tiến trình đối soát tự động cho các job pending_verification...")
                reconciler.reconcile_all_pending()
            except Exception as ex:
                add_log("RECONCILE", f"❌ Lỗi khi chạy đối soát: {ex}")
            finally:
                with _reconcile_lock:
                    _reconcile_running = False

        threading.Thread(target=_bg_reconcile, daemon=True).start()
        return jsonify({"status": "ok", "message": "Đã kích hoạt tiến trình đối soát ngầm."})

    pending = account_mgr.get_pending_post_jobs()
    return jsonify({
        "status": "ok",
        "running": _reconcile_running,
        "total_pending": len(pending),
        "pending_jobs": pending
    })

@app.route("/api/action/registry/actionable", methods=["GET"])
def api_registry_actionable():
    """Lấy danh sách các video bị kẹt ở trạng thái stale_pending hoặc failed cần admin xử lý."""
    from core.video_registry import VideoRegistry
    vr = VideoRegistry()
    status_filter = request.args.get("status")
    jobs = vr.get_actionable_jobs(status_filter)
    return jsonify({"status": "ok", "total": len(jobs), "jobs": jobs})

@app.route("/api/action/registry/resolve", methods=["POST"])
def api_registry_resolve():
    """Admin xử lý thủ công cho một file video (release | archive_failed | confirm_posted)."""
    from core.video_registry import VideoRegistry
    data = request.json or {}
    content_hash = data.get("content_hash", "").strip()
    action = data.get("action", "").strip()
    note = data.get("note", "").strip()

    if not content_hash or not action:
        return jsonify({"status": "error", "message": "Thiếu content_hash hoặc action"}), 400

    if action not in ("release", "archive_failed", "confirm_posted"):
        return jsonify({"status": "error", "message": "Action không hợp lệ. Chỉ chấp nhận: release, archive_failed, confirm_posted"}), 400

    vr = VideoRegistry()
    ok = vr.admin_resolve_job(content_hash, action, note)
    if ok:
        add_log("ADMIN", f"Quản trị viên đã thực hiện '{action}' cho video {content_hash[:8]}... (Ghi chú: {note})")
        return jsonify({"status": "ok", "message": f"Thao tác '{action}' thành công"})
    return jsonify({"status": "error", "message": f"Không tìm thấy video hoặc thao tác '{action}' thất bại"}), 404



@app.route("/api/action/run_farm_stream", methods=["POST"])
def trigger_farm_stream():
    """Kích hoạt luồng đăng song song 4 pha (run_farm_stream.py)."""
    global farm_stream_thread, farm_stream_running
    if farm_stream_running and farm_stream_thread and farm_stream_thread.is_alive():
        return jsonify({"status": "warn", "message": "Luồng đăng bài đang chạy!"})
    
    data = request.json or {}
    selected_devices = data.get("selected_devices")

    def _stream_runner():
        global farm_stream_running
        farm_stream_running = True
        add_log("STREAM_FARM", "⚡ BẮT ĐẦU LUỒNG ĐĂNG BÀI SONG SONG 4 PHA (Douyin -> Render -> Push -> Auto Post)")
        try:
            run_farm_stream.run_master_farm_stream(selected_devices=selected_devices)
            add_log("STREAM_FARM", "🎉 LUỒNG ĐĂNG BÀI TOÀN BỘ PHONE FARM ĐÃ HOÀN TẤT THÀNH CÔNG!")
        except Exception as ex:
            add_log("STREAM_FARM", f"❌ Lỗi khi chạy luồng farm: {ex}")
        finally:
            farm_stream_running = False

    farm_stream_thread = threading.Thread(target=_stream_runner, daemon=True)
    farm_stream_thread.start()
    return jsonify({"status": "ok", "message": "Đã kích hoạt luồng đăng bài song song 4 pha."})

@app.route("/api/action/farm_stream_status", methods=["GET"])
def farm_stream_status():
    global farm_stream_running
    return jsonify({"running": farm_stream_running})

# =========================================================================
# KOC OUTREACH & BOOKING ENDPOINTS
# =========================================================================
@app.route("/api/koc/status", methods=["GET"])
def koc_status():
    return jsonify({
        "status": "ok",
        "running": koc_worker.is_running,
        "current_serial": koc_worker.current_serial,
        "stats": koc_worker.stats,
        "total_contacted": len(koc_worker.history)
    })

@app.route("/api/koc/history", methods=["GET"])
def koc_get_history():
    return jsonify(koc_worker.history)

@app.route("/api/koc/clear_history", methods=["POST"])
def koc_clear_history():
    koc_worker.history = []
    koc_worker.save_history()
    koc_worker.stats["total_contacted"] = 0
    add_log("KOC", "🗑️ Đã làm sạch toàn bộ lịch sử booking KOC.")
    return jsonify({"status": "ok", "message": "Đã xóa lịch sử booking KOC"})

@app.route("/api/koc/start", methods=["POST"])
def koc_start():
    data = request.json or {}
    serial = data.get("serial")
    if not serial:
        devs = device_mgr.scan_devices()
        if devs:
            serial = devs[0]["serial"]
        else:
            return jsonify({"status": "error", "message": "Không tìm thấy thiết bị nào kết nối"}), 400

    cfg = {
        "keywords": data.get("keywords") or ["nữ sinh c3", "c2 daily vlog", "koc nữ sinh", "học sinh c3 review"],
        "direct_usernames": data.get("direct_usernames") or [],
        "message_template": data.get("message_template") or "Chào bạn, bạn nhận booking pr nhật ký tiktok không b?",
        "max_reach": int(data.get("max_reach", 15)),
        "min_followers": int(data.get("min_followers", 20000)),
        "max_followers": int(data.get("max_followers", 300000)),
        "delay_between_chats": int(data.get("delay_between_chats", 40))
    }

    ok, msg = koc_worker.start_outreach(serial, cfg)
    if ok:
        add_log("KOC", f"🚀 Đã kích hoạt chiến dịch tiếp cận KOC trên máy {serial}!")
        return jsonify({"status": "ok", "message": msg})
    return jsonify({"status": "error", "message": msg}), 400

@app.route("/api/koc/stop", methods=["POST"])
def koc_stop():
    ok, msg = koc_worker.stop_outreach()
    add_log("KOC", "⏹ Đã dừng chiến dịch tiếp cận KOC.")
    return jsonify({"status": "ok", "message": msg})

@app.route("/koc_scraper.js")
def serve_koc_scraper():
    """Phục vụ file script cho bookmarklet 1-click trên Chrome"""
    from flask import send_file
    return send_file("koc_chrome_scraper.js", mimetype="application/javascript")

@app.route("/api/koc/ingest", methods=["POST", "OPTIONS"])
def koc_ingest():
    """Nhận data KOC cào từ Chrome Google Search đưa thẳng vào Database & Excel"""
    if request.method == "OPTIONS":
        resp = jsonify({"status": "ok"})
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept"
        resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        return resp, 200
        
    data = request.json or {}
    koc_items = data.get("kocs", [])
    if not koc_items and isinstance(data, list):
        koc_items = data
        
    if not koc_items:
        return jsonify({"status": "error", "message": "Không có dữ liệu KOC nào được gửi lên"}), 400
        
    import koc_queue_manager
    added = koc_queue_manager.add_koc_to_queue(koc_items)
    total = len(koc_queue_manager.load_db())
    
    msg = f"📥 Đã nạp thành công {added} KOC mới vào Database & Excel (Tổng hiện có: {total})"
    add_log("KOC", msg)
    
    resp = jsonify({
        "status": "ok",
        "added": added,
        "total": total,
        "message": msg
    })
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return resp


# =========================================================================
# AUTO LOGIN NEW ACCOUNTS ENDPOINTS
# =========================================================================
@app.route("/api/login/unassigned", methods=["GET"])
def get_unassigned():
    """Lấy danh sách các nick chưa đăng nhập từ kho notepad (parsed_7_clones_hotmail.json)."""
    accounts = auto_login_engine.get_unassigned_accounts()
    return jsonify(accounts)

@app.route("/api/login/screen/<serial>", methods=["GET"])
def get_device_screen(serial):
    """Chụp ảnh màn hình điện thoại theo thời gian thực và trả về stream ảnh PNG."""
    img_path = auto_login_engine.capture_screen(serial)
    if img_path and os.path.exists(img_path):
        return send_from_directory(os.path.dirname(img_path), os.path.basename(img_path), mimetype="image/png")
    return jsonify({"status": "error", "message": "Không chụp được ảnh màn hình"}), 404

@app.route("/api/login/status", methods=["GET"])
def get_login_status():
    return jsonify({
        "running": auto_login_engine.is_running,
        "current_serial": auto_login_engine.current_serial,
        "current_account": auto_login_engine.current_account,
        "status_message": auto_login_engine.status_message
    })

@app.route("/api/login/start", methods=["POST"])
def start_auto_login():
    """Kích hoạt tiến trình tự động đăng nhập nick vào máy chỉ định."""
    if auto_login_engine.is_running:
        return jsonify({"status": "warn", "message": "Tiến trình đăng nhập đang chạy trên một máy khác!"})

    data = request.json or {}
    serial = data.get("serial")
    if not serial:
        return jsonify({"status": "error", "message": "Chưa chọn thiết bị"}), 400

    account_info = {
        "username": data.get("username", "").strip(),
        "tiktok_pass": data.get("tiktok_pass", "").strip(),
        "email": data.get("email", "").strip(),
        "pass_mail": data.get("pass_mail", "").strip()
    }
    if not account_info["username"] and not account_info["email"]:
        return jsonify({"status": "error", "message": "Thiếu username hoặc email"}), 400

    def _login_thread():
        add_log("LOGIN", f"🚀 Kích hoạt quy trình đăng nhập tự động cho máy {serial}: {account_info['username'] or account_info['email']}")
        ok, msg = auto_login_engine.execute_login(serial, account_info)
        if ok:
            add_log("LOGIN", f"✅ THÀNH CÔNG: {msg}")
        else:
            add_log("LOGIN", f"⚠️ THẤT BẠI: {msg}")

    threading.Thread(target=_login_thread, daemon=True).start()
    return jsonify({"status": "ok", "message": "Đã bắt đầu tiến trình đăng nhập tự động. Xem tiến độ trong console và màn hình live!"})

@app.route("/api/logs", methods=["GET"])
def get_logs():
    return jsonify(logs_buffer)

@app.route("/api/logs/clear", methods=["POST"])
def clear_logs():
    logs_buffer.clear()
    return jsonify({"status": "ok"})

@app.route("/api/telegram/test", methods=["POST"])
def test_telegram():
    data = request.json or {}
    token = data.get("bot_token") or config.get("telegram_bot_token")
    chat_id = data.get("chat_id") or config.get("telegram_chat_id")
    test_tg = TelegramNotifier(token, chat_id)
    success = test_tg.send_message("<b>[THÔNG BÁO WEB]</b> TikTok Farm Studio Web UI đã kết nối thành công!")
    if success:
        add_log("TELEGRAM", "Gửi tin nhắn thử nghiệm thành công tới Telegram!")
        return jsonify({"status": "ok", "message": "Gửi tin nhắn Telegram thành công"})
    return jsonify({"status": "error", "message": "Gửi tin nhắn thất bại, hãy kiểm tra lại Bot Token và Chat ID"}), 400

# =========================================================================
# MATRIXFLOW SMART VIDEO ENGINE & APPROVAL DASHBOARD ENDPOINTS
# =========================================================================
READY_TO_POST_DIR = os.path.join(BASE_DIR, "videos", "ready_to_post")
VIDEOS_REGISTRY_PATH = os.path.join(BASE_DIR, "videos_registry.json")
os.makedirs(READY_TO_POST_DIR, exist_ok=True)

def load_video_registry():
    if os.path.exists(VIDEOS_REGISTRY_PATH):
        try:
            with open(VIDEOS_REGISTRY_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

def save_video_registry(videos):
    try:
        with open(VIDEOS_REGISTRY_PATH, "w", encoding="utf-8") as f:
            json.dump(videos, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[-] Lỗi lưu registry video: {e}")

@app.route("/api/videos", methods=["GET"])
def get_videos():
    """Lấy danh sách video sẵn sàng đăng, đồng bộ cùng thư mục ready_to_post/."""
    registry = load_video_registry()
    reg_map = {v.get("file_name"): v for v in registry if isinstance(v, dict)}
    
    # Quét thư mục vật lý nếu có file chưa nằm trong registry
    if os.path.exists(READY_TO_POST_DIR):
        disk_files = [f for f in os.listdir(READY_TO_POST_DIR) if f.lower().endswith((".mp4", ".mov", ".mkv", ".webm"))]
        updated = False
        for f in disk_files:
            if f not in reg_map:
                fpath = os.path.join(READY_TO_POST_DIR, f)
                size_mb = round(os.path.getsize(fpath) / (1024 * 1024), 2)
                mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(fpath)))
                item = {
                    "id": f"vid_{int(os.path.getmtime(fpath))}",
                    "title": os.path.splitext(f)[0].replace("_", " "),
                    "file_name": f,
                    "file_path": fpath,
                    "preview_url": f"/api/videos/preview/{f}",
                    "render_time": mtime,
                    "duration": 0,
                    "size_mb": size_mb,
                    "voice_used": "N/A",
                    "has_text_overlay": False,
                    "md5_hash": "",
                    "status": "pending_review"
                }
                registry.append(item)
                reg_map[f] = item
                updated = True
        if updated:
            save_video_registry(registry)
            
    return jsonify(registry)

@app.route("/api/videos", methods=["POST"])
def register_rendered_video():
    """Webhook nhận thông báo từ auto_reup_processor.py sau khi render xong."""
    data = request.json or {}
    if not data.get("file_name"):
        return jsonify({"status": "error", "message": "Thiếu file_name"}), 400

    registry = load_video_registry()
    existing_idx = next((i for i, v in enumerate(registry) if v.get("file_name") == data.get("file_name")), None)
    if existing_idx is not None:
        registry[existing_idx].update(data)
    else:
        registry.insert(0, data)
        
    save_video_registry(registry)
    title = data.get("title", data.get("file_name"))
    size = data.get("size_mb", 0)
    add_log("VIDEO", f"🎬 Video mới render xong sẵn sàng duyệt: '{title}' ({size} MB)")
    return jsonify({"status": "ok", "message": "Đã lưu thông tin video thành công"})

@app.route("/api/videos/preview/<path:filename>", methods=["GET"])
def preview_video(filename):
    """Stream xem trước video cho trình duyệt máy tính & điện thoại."""
    target_path = os.path.join(READY_TO_POST_DIR, filename)
    if os.path.isfile(target_path):
        return send_from_directory(READY_TO_POST_DIR, filename, mimetype="video/mp4")
    target_fallback = os.path.join(BASE_DIR, "videos", filename)
    if os.path.isfile(target_fallback):
        return send_from_directory(os.path.join(BASE_DIR, "videos"), filename, mimetype="video/mp4")
    return jsonify({"status": "error", "message": "Không tìm thấy file video"}), 404

@app.route("/api/videos/<video_id>/approve", methods=["POST"])
def approve_video(video_id):
    """Người dùng duyệt video trên điện thoại để sẵn sàng đẩy vào Phone Farm."""
    registry = load_video_registry()
    found = False
    for v in registry:
        if v.get("id") == video_id or v.get("file_name") == video_id:
            v["status"] = "approved"
            found = True
            add_log("APPROVAL", f"✅ Người dùng đã DUYỆT video: '{v.get('title')}'. Sẵn sàng đẩy qua ADB vào Box Phone!")
            break
    if found:
        save_video_registry(registry)
        return jsonify({"status": "ok", "message": "Đã phê duyệt video thành công"})
    return jsonify({"status": "error", "message": "Không tìm thấy video cần duyệt"}), 404

@app.route("/api/videos/<video_id>/reject", methods=["POST"])
def reject_video(video_id):
    """Người dùng loại bỏ video không ưng ý."""
    registry = load_video_registry()
    for v in registry:
        if v.get("id") == video_id or v.get("file_name") == video_id:
            v["status"] = "rejected"
            add_log("APPROVAL", f"❌ Người dùng đã TỪ CHỐI video: '{v.get('title')}'")
            break
    save_video_registry(registry)
    return jsonify({"status": "ok", "message": "Đã loại bỏ video"})

@app.route("/api/videos/process_manual", methods=["POST"])
def trigger_manual_process():
    """Kích hoạt tiến trình render Việt Hóa & Lách Bản Quyền Siêu Tốc (NVIDIA GPU)."""
    data = request.json or {}
    url = data.get("url", "").strip()
    script = data.get("script", "").strip()
    voice = data.get("voice", "vi-VN-NamMinhNeural")
    has_text = bool(data.get("has_text_overlay", False))

    def run_bg():
        import shutil, subprocess
        try:
            # 1. Nếu là link Douyin hoặc xử lý siêu tốc:
            if "douyin.com" in url or not url:
                from core.douyin_fast_engine import DouyinFastEngine
                engine = DouyinFastEngine()
                add_log("DOUYIN", "⚡ Bắt đầu tiến trình Vietsub Douyin Siêu Tốc (NVIDIA GPU)...")
                
                vid_id = None
                if "vid=" in url:
                    vid_id = url.split("vid=")[-1].split("&")[0]
                elif "/video/" in url:
                    vid_id = url.split("/video/")[-1].split("?")[0].split("/")[0]

                add_log("DOUYIN", f"🔍 Đang bóc tách video ID: {vid_id or 'Mới nhất từ Chrome'}...")
                info = engine.get_video_from_chrome_cache(vid_id)
                video_input = None
                if info and info.get("play_url"):
                    add_log("DOUYIN", f"🎬 Kênh: {info.get('author')} | Tiêu đề: {info.get('desc')[:40]}...")
                    video_input = engine.download_clean_stream(info["play_url"], info["aweme_id"])

                if not video_input or not os.path.exists(video_input):
                    # Fallback raw videos
                    raw_dir = os.path.join(BASE_DIR, "raw_videos")
                    for root, dirs, files in os.walk(raw_dir):
                        for f in files:
                            if f.endswith(".mp4"):
                                video_input = os.path.join(root, f)
                                break
                        if video_input:
                            break

                sub_text = script if script else "Bánh này trẻ con thành phố thích lắm đấy!"
                add_log("DOUYIN", f"🎙️ Đang tạo giọng đọc AI: '{sub_text}'...")
                tts_file = engine.generate_tts(sub_text, voice)

                add_log("DOUYIN", "⚡ Đang kích hoạt GPU NVIDIA NVENC render mờ chữ Trung & đè Sub Việt...")
                out_vid = engine.render_fast(video_input, tts_file, sub_text, duration=15.0)

                # Copy ra Downloads
                dl_dir = os.path.join(os.path.expanduser("~"), "Downloads")
                dst = os.path.join(dl_dir, os.path.basename(out_vid))
                shutil.copy2(out_vid, dst)
                add_log("DOUYIN", f"✅ Đã lưu ra Downloads: {os.path.basename(dst)}")

                # Tự động đẩy vào Máy 01 hoặc Máy 02
                for target_serial in ["9889db393438353953", "988a17344c564b5657"]:
                    add_log("DOUYIN", f"📱 Đang chuyển video sang điện thoại ({target_serial})...")
                    subprocess.run(["adb", "-s", target_serial, "push", out_vid, f"/sdcard/DCIM/Camera/{os.path.basename(out_vid)}"], capture_output=True)
                    subprocess.run(["adb", "-s", target_serial, "shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", f"file:///sdcard/DCIM/Camera/{os.path.basename(out_vid)}"], capture_output=True)
                
                add_log("DOUYIN", "🎉 THÀNH CÔNG! Video đã sẵn sàng trên dàn máy!")
                return

            # 2. Xử lý video thông thường (Reup YouTube / TikTok khác)
            from auto_reup_processor import AutoReupProcessor
            proc = AutoReupProcessor()
            add_log("REUP", f"Đang tải video nguồn từ link: {url}...")
            video_input = proc.download_url(url)
            if video_input and os.path.isfile(video_input):
                add_log("REUP", f"🚀 Đang render video: {os.path.basename(video_input)} với giọng {voice}...")
                res = proc.process_video(
                    input_path=video_input,
                    script_text=script if script else None,
                    voice=voice,
                    has_text_overlay=has_text,
                    hflip=(not has_text),
                    pattern_interrupt=True,
                    send_webhook=True
                )
                if res:
                    add_log("REUP", f"🎉 Đã hoàn tất render: {os.path.basename(res)}")
        except Exception as ex:
            add_log("ERROR", f"Lỗi khi render video: {ex}")

    threading.Thread(target=run_bg, daemon=True).start()
    return jsonify({"status": "ok", "message": "Đã tiếp nhận yêu cầu và bắt đầu xử lý siêu tốc!"})

# ==========================================================
# CÁC API PHỤC VỤ TẢI VIDEO & REELS INSTAGRAM (INSTAGRAM DOWNLOADER)
# ==========================================================
instagram_status = {
    "is_running": False,
    "last_result": None,
    "logs": []
}

def log_instagram_event(step: str, msg: str):
    ts = datetime.now().strftime("%H:%M:%S")
    entry = f"[{ts}] [{step}] {msg}"
    instagram_status["logs"].append(entry)
    if len(instagram_status["logs"]) > 100:
        instagram_status["logs"].pop(0)
    add_log(f"IG_{step}", msg)

@app.route('/api/instagram/status', methods=['GET'])
def api_instagram_status():
    from core.instagram_downloader import COOKIE_TXT, COOKIE_JSON
    has_cookie = os.path.exists(COOKIE_TXT) and os.path.getsize(COOKIE_TXT) > 50
    return jsonify({
        "is_running": instagram_status["is_running"],
        "last_result": instagram_status["last_result"],
        "has_cookie": has_cookie,
        "logs": instagram_status["logs"][-30:]
    })

@app.route('/api/instagram/cookie/save', methods=['POST'])
def api_instagram_save_cookie():
    data = request.json or {}
    c_str = data.get("cookie_str", "").strip()
    if not c_str:
        return jsonify({"status": "error", "message": "Chuỗi cookie trống!"}), 400

    from core.instagram_downloader import InstagramDownloader
    dl = InstagramDownloader(log_callback=log_instagram_event)
    ok = dl.save_cookie_string(c_str)
    if ok:
        return jsonify({"status": "ok", "message": "Đã lưu thành công Cookie Instagram!"})
    return jsonify({"status": "error", "message": "Lưu cookie thất bại!"}), 500

@app.route('/api/instagram/login_browser', methods=['POST'])
def api_instagram_login_browser():
    def bg_login():
        from core.instagram_downloader import InstagramDownloader
        dl = InstagramDownloader(log_callback=log_instagram_event)
        log_instagram_event("LOGIN", "Đang mở trình duyệt đăng nhập Instagram trên màn hình máy tính...")
        dl.open_login_window(timeout=180)

    threading.Thread(target=bg_login, daemon=True).start()
    return jsonify({"status": "ok", "message": "Đã mở cửa sổ đăng nhập Instagram trên màn hình!"})

@app.route('/api/instagram/download', methods=['POST'])
def api_instagram_download():
    data = request.json or {}
    url = data.get("url", "").strip()
    auto_reup = bool(data.get("auto_reup", True))

    if not url:
        return jsonify({"status": "error", "message": "Vui lòng nhập link Instagram Reel / Video!"}), 400

    # Dùng lock để tránh race condition khi 2 request cùng lúc lọt qua
    with _instagram_lock:
        if instagram_status["is_running"]:
            return jsonify({"status": "warn", "message": "Đang có tiến trình tải Instagram đang chạy, vui lòng đợi!"}), 409
        instagram_status["is_running"] = True   # đặt cờ trong lock trước khi tạo thread
        instagram_status["last_result"] = None

    def bg_download():
        try:
            from core.instagram_downloader import InstagramDownloader
            dl = InstagramDownloader(log_callback=log_instagram_event)
            is_channel = data.get("is_channel", False) or ("/reel/" not in url and "/p/" not in url)
            
            if is_channel:
                limit = int(data.get("limit", 3))
                log_instagram_event("START", f"Bắt đầu quét & tải hàng loạt từ Kênh Instagram: {url} (Số lượng: {limit}, Auto Reup: {auto_reup})")
                results = dl.download_channel_batch(url, max_videos=limit, auto_reup=auto_reup)
                instagram_status["last_result"] = {"success": len(results) > 0, "batch": results, "count": len(results)}
                log_instagram_event("DONE", f"✅ Hoàn tất tải {len(results)} Reels từ Kênh Instagram!")
            else:
                log_instagram_event("START", f"Bắt đầu tải video từ Instagram: {url} (Auto Reup: {auto_reup})")
                res = dl.download_url(url, auto_reup=auto_reup)
                instagram_status["last_result"] = res
                if res and res.get("success"):
                    log_instagram_event("DONE", f"✅ Tải và xử lý hoàn tất! File: {os.path.basename(res['final_video'])}")
                else:
                    log_instagram_event("ERROR", f"❌ Không thể tải video: {res.get('error') if res else 'Unknown'}")
        except Exception as ex:
            log_instagram_event("ERROR", f"Lỗi ngoại lệ: {ex}")
        finally:
            instagram_status["is_running"] = False

    threading.Thread(target=bg_download, daemon=True).start()
    return jsonify({"status": "ok", "message": "Đã bắt đầu tiến trình tải video Instagram ngầm!"})

@app.route('/api/instagram/channel/scan', methods=['POST'])
def api_instagram_channel_scan():
    """Quét danh sách link Reels từ Kênh Instagram."""
    data = request.json or {}
    channel_url = data.get("channel_url", "").strip()
    limit = int(data.get("limit", 10))

    if not channel_url:
        return jsonify({"status": "error", "message": "Vui lòng nhập link Kênh hoặc Username Instagram!"}), 400

    try:
        from core.instagram_downloader import InstagramDownloader
        dl = InstagramDownloader(log_callback=log_instagram_event)
        reels = dl.fetch_channel_reels(channel_url, max_count=limit)
        return jsonify({"status": "ok", "channel": channel_url, "count": len(reels), "reels": reels})
    except Exception as ex:
        return jsonify({"status": "error", "message": str(ex)}), 500

@app.route('/api/instagram/videos', methods=['GET'])
def api_instagram_get_videos():
    """Lấy danh sách các video Instagram đã tải gần đây."""
    vids = []
    for d in [RAW_VIDEOS_DIR, VIDEOS_DIR]:
        if os.path.exists(d):
            for f in os.listdir(d):
                if f.lower().startswith("ig_") and f.lower().endswith(".mp4"):
                    fp = os.path.join(d, f)
                    vids.append({
                        "filename": f,
                        "path": fp,
                        "size_mb": round(os.path.getsize(fp) / (1024*1024), 2),
                        "mtime": datetime.fromtimestamp(os.path.getmtime(fp)).strftime("%Y-%m-%d %H:%M:%S")
                    })
    vids.sort(key=lambda x: x["mtime"], reverse=True)
    return jsonify(vids[:20])

if __name__ == "__main__":
    add_log("SYS", "TikTok Farm Studio Web Server đã khởi động tại cổng 5000.")
    print("=" * 60)
    print("🌐 TIKTOK FARM STUDIO - WEB INTERFACE (SECURED LOCALHOST)")
    print("👉 Mở trình duyệt truy cập: http://127.0.0.1:5000")
    print("🔒 Server chỉ bind 127.0.0.1 (Ngăn chặn truy cập trái phép qua mạng LAN)")
    print("=" * 60)
    # BẢO MẬT: Chỉ lắng nghe cục bộ 127.0.0.1 để triệt tiêu hoàn toàn rủi ro truy cập trái phép qua mạng
    app.run(host="127.0.0.1", port=5000, debug=False)
