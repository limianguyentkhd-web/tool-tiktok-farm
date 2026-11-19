# -*- coding: utf-8 -*-
"""
HỆ THỐNG RÀ SOÁT ROOT THỰC TẾ TOÀN BỘ PHONE FARM (core/root_auditor.py)
Quét trực tiếp qua aweme_user.xml (TikTok SharedPrefs) bằng quyền SU siêu tốc (chỉ 2-3s cho toàn bộ 16 máy).
"""

import os
import re
import json
import subprocess
from typing import Dict, List

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FARM_JSON_FILE = os.path.join(BASE_DIR, "tai_khoan_farm.json")

def scan_all_devices_root() -> Dict:
    """
    Quét toàn bộ thiết bị đang cắm qua adb su để đọc tài khoản TikTok thực tế đang đăng nhập.
    Trả về dict tổng quan và chi tiết từng máy.
    """
    farm_accounts = []
    if os.path.exists(FARM_JSON_FILE):
        try:
            with open(FARM_JSON_FILE, "r", encoding="utf-8") as f:
                farm_accounts = json.load(f)
        except Exception:
            pass

    farm_dict = {acc.get("serial"): acc for acc in farm_accounts}

    # Lấy danh sách thiết bị adb
    p = subprocess.run(["adb", "devices"], capture_output=True, text=True, errors="ignore")
    devices = [line.split()[0] for line in p.stdout.strip().split("\n")[1:] if "\tdevice" in line]

    results = []
    logged_in_count = 0
    empty_count = 0

    for s in devices:
        farm_info = farm_dict.get(s, {})
        box_name = farm_info.get("box_name", "Chưa đặt tên")
        expected_user = farm_info.get("username", "")
        expected_nick = farm_info.get("nickname", "")
        login_type = farm_info.get("login_type", "Chưa phân loại")

        # Đọc file aweme_user.xml qua root
        cmd = ["adb", "-s", s, "shell", "su", "-c", "cat /data/data/com.zhiliaoapp.musically/shared_prefs/aweme_user.xml"]
        res = subprocess.run(cmd, capture_output=True, text=True, errors="ignore", timeout=8)
        out = res.stdout or ""

        real_user = ""
        real_nick = ""

        m_uid = re.search(r'&quot;unique_id&quot;:&quot;([^&"]+)&quot;', out)
        if not m_uid:
            m_uid = re.search(r'"unique_id":"([^"]+)"', out)
        if m_uid:
            real_user = m_uid.group(1).strip()

        m_nick = re.search(r'&quot;nickname&quot;:&quot;([^&"]+)&quot;', out)
        if not m_nick:
            m_nick = re.search(r'"nickname":"([^"]+)"', out)
        if m_nick:
            real_nick = m_nick.group(1).strip()

        has_account = bool(real_user or real_nick)
        if has_account:
            logged_in_count += 1
            status_str = "ĐÃ CÓ NICK"
        else:
            empty_count += 1
            status_str = "TRỐNG NICK"

        # Nếu có nick thực tế nhưng JSON chưa có hoặc khác biệt, có thể sync
        item = {
            "serial": s,
            "box_name": box_name,
            "status_str": status_str,
            "has_account": has_account,
            "real_user": real_user,
            "real_nick": real_nick,
            "expected_user": expected_user,
            "expected_nick": expected_nick,
            "login_type": login_type,
            "synced": (real_user == expected_user.lstrip("@")) if (real_user and expected_user) else False
        }
        results.append(item)

    return {
        "timestamp": subprocess.run(["powershell", "Get-Date -Format 'yyyy-MM-dd HH:mm:ss'"], capture_output=True, text=True).stdout.strip(),
        "total_online": len(devices),
        "logged_in_count": logged_in_count,
        "empty_count": empty_count,
        "devices": results
    }

if __name__ == "__main__":
    data = scan_all_devices_root()
    print(f"Tổng máy online: {data['total_online']} | Đã có nick: {data['logged_in_count']} | Trống: {data['empty_count']}")
    for d in data["devices"]:
        print(f"[{d['box_name']}] {d['serial']} -> {d['status_str']}: {d['real_nick']} (@{d['real_user']})")
