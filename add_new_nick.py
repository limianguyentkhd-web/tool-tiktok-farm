"""
add_new_nick.py — Thêm hoặc cập nhật một nick vào parsed_new_clones.json.

Cách dùng:
    1. Paste chuỗi pipe-delimited vào file credentials_input.txt (không commit file này!)
       Định dạng: username|password|email|pass_mail|cookie_string
    2. Chạy: python add_new_nick.py

Lý do không nhúng credential trực tiếp vào source:
    - Script từng chứa hard-coded credential (user4936763229538 / mpelrihb8068@hotmail.com).
    - Session đó đã hết hạn (sid_guard expired Nov 2026) và đã được thu hồi.
    - Từ nay: đọc từ file ngoài để tránh vô tình commit secret vào Git history.
"""
import json
import sys
import os

PARSED_PATH = r"d:\TOOL TIKTOK\parsed_new_clones.json"
INPUT_FILE  = r"d:\TOOL TIKTOK\credentials_input.txt"  # nằm trong .gitignore (parsed_*.json đã ignore; thêm *.txt nếu cần)

def load_raw_str():
    """Đọc chuỗi credential từ file ngoài, không nhúng vào code."""
    if not os.path.exists(INPUT_FILE):
        print(f"[!] Không tìm thấy {INPUT_FILE}")
        print("    Tạo file đó và paste chuỗi pipe-delimited vào, rồi chạy lại.")
        sys.exit(1)
    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    if not raw:
        print(f"[!] {INPUT_FILE} rỗng. Paste credential vào file trước.")
        sys.exit(1)
    return raw

def parse_raw(raw_str: str) -> dict:
    parts = raw_str.split("|")
    if len(parts) < 5:
        print("[!] Định dạng sai. Cần ít nhất: username|password|email|pass_mail|cookie")
        sys.exit(1)
    u   = parts[0]
    p   = parts[1]
    e   = parts[2]
    pm  = parts[3]
    ck  = "|".join(parts[4:])
    domain  = e.split("@")[-1] if "@" in e else "hotmail.com"
    webmail = f"https://{domain}"
    return {"username": u, "password": p, "email": e,
            "pass_mail": pm, "webmail_url": webmail, "cookie": ck}

def upsert(clones: list, new_item: dict) -> str:
    existing_users = [c["username"] for c in clones]
    if new_item["username"] not in existing_users:
        clones.append(new_item)
        return f"Added   {new_item['username']}"
    for c in clones:
        if c["username"] == new_item["username"]:
            c.update(new_item)
    return f"Updated {new_item['username']}"

if __name__ == "__main__":
    raw_str  = load_raw_str()
    new_item = parse_raw(raw_str)

    with open(PARSED_PATH, "r", encoding="utf-8") as f:
        clones = json.load(f)

    msg = upsert(clones, new_item)

    with open(PARSED_PATH, "w", encoding="utf-8") as f:
        json.dump(clones, f, ensure_ascii=False, indent=2)

    print(f"[OK] {msg} → parsed_new_clones.json")
    print("[OK] Xóa credentials_input.txt sau khi dùng xong để tránh lộ.")

