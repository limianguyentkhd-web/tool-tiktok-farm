import json
from collections import defaultdict

with open('tai_khoan_farm.json', 'r', encoding='utf-8') as f:
    db = json.load(f)

# Normalize URLs: strip trailing slash, lower case for checking
def norm_url(url):
    if not url:
        return ''
    u = url.strip().rstrip('/')
    return u.lower()

channel_map = defaultdict(list)
no_link = []

for idx, a in enumerate(db):
    u = a.get('username', '').strip()
    box = a.get('box_name', '').strip()
    raw_c = a.get('source_channel_url', '').strip()
    c = norm_url(raw_c)
    
    item = {
        'idx': idx + 1,
        'box': box,
        'serial': a.get('serial', ''),
        'username': u,
        'nickname': a.get('nickname', ''),
        'topic': a.get('topic', ''),
        'raw_url': raw_c,
        'status': a.get('status', '')
    }
    
    if not c:
        no_link.append(item)
    else:
        channel_map[c].append(item)

print("="*80)
print("BÁO CÁO CHI TIẾT CÁC LINK YOUTUBE SHORTS BỊ TRÙNG LẶP")
print("="*80)

dup_groups = []
for url, accs in channel_map.items():
    if len(accs) > 1:
        # Check if they are just duplicated entries of the exact same account
        usernames = set(a['username'] for a in accs if a['username'])
        dup_groups.append((url, accs, len(usernames) > 1))

for i, (url, accs, is_diff_users) in enumerate(dup_groups):
    print(f"\n[NHÓM TRÙNG {i+1}]: {accs[0]['raw_url']}")
    if not is_diff_users:
        print("  *(Lưu ý: Đây là 1 nick bị lưu lặp 2 dòng trong DB, không phải 2 nick khác nhau)*")
    for j, a in enumerate(accs):
        print(f"  {j+1}. Cửa sổ/Máy: {a['box']} | Nick: {a['username']} ({a['nickname']})")
        print(f"     Serial: {a['serial']} | Chủ đề: {a['topic']}")

print("\n" + "="*80)
print("CÁC NICK CHƯA CÓ LINK NGUỒN HOẶC TRỐNG THÔNG TIN")
print("="*80)
for a in no_link:
    print(f"- Cửa sổ/Máy: {a['box']} | Nick: {a['username']} ({a['nickname']}) | Chủ đề: {a['topic']}")

print("\n" + "="*80)
print("DANH SÁCH CÁC NICK ĐÃ ĐỘC LẬP (CHUẨN 100%, KHÔNG TRÙNG)")
print("="*80)
unique_list = [(url, accs[0]) for url, accs in channel_map.items() if len(accs) == 1]
for i, (url, a) in enumerate(unique_list):
    print(f"{i+1:2d}. {a['box']} -> {a['username']:<22} | {a['topic']:<35} | {a['raw_url']}")
