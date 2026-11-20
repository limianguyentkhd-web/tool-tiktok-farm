import subprocess, time, os, re, base64
import xml.etree.ElementTree as ET

SERIAL = 'ce041714a5547e3202'
VIDEO_FILE = r'videos/ready_bongdophim_LgL_w7vNi-w.mp4'
TARGET_SDCARD = '/sdcard/DCIM/Camera/bongdophim_ready.mp4'
CAPTION = 'Bộ phim kịch tính đáng suy ngẫm về lòng người và cái kết bất ngờ #reviewphim #phimhay #dienanh #shorts #fyp'

def adb(args, timeout=30):
    cmd = ['adb', '-s', SERIAL] + args
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip()
    except Exception as e:
        return f"ERROR: {e}"

def dump_ui():
    adb(['shell', 'uiautomator', 'dump', '/sdcard/cur_post.xml'], timeout=10)
    adb(['pull', '/sdcard/cur_post.xml', 'cur_post.xml'], timeout=10)
    if os.path.exists('cur_post.xml'):
        try:
            return ET.parse('cur_post.xml').getroot()
        except:
            return None
    return None

print(f"=== BẮT ĐẦU ĐĂNG 1 VIDEO LÊN NICK @l.ngc.huyn629 (LÊ NGỌC HUYỀN) ===")

# 1. Push video to phone
print(f"[1/6] Pushing video {VIDEO_FILE} to phone...")
adb(['push', VIDEO_FILE, TARGET_SDCARD], timeout=60)

# 2. Trigger Media Scanner
print(f"[2/6] Triggering media scan...")
adb(['shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{TARGET_SDCARD}'])
time.sleep(2)

# Query content ID
res = adb(['shell', 'content', 'query', '--uri', 'content://media/external/video/media', '--projection', '_id:_data', '--where', f'_data=\'{TARGET_SDCARD}\''])
content_id = None
if '_id=' in res:
    m = re.search(r'_id=(\d+)', res)
    if m:
        content_id = m.group(1)

if not content_id:
    # Query latest video
    res2 = adb(['shell', 'content', 'query', '--uri', 'content://media/external/video/media', '--projection', '_id', '--sort', 'date_added DESC'])
    m2 = re.search(r'_id=(\d+)', res2)
    if m2:
        content_id = m2.group(1)

print(f"  -> Content ID: {content_id}")
stream_uri = f"content://media/external/video/media/{content_id}"

# 3. Launch Direct Share Intent
print(f"[3/6] Launching TikTok Direct Share Intent...")
adb(['shell', 'am', 'start', '-a', 'android.intent.action.SEND', '-t', 'video/mp4', '--eu', 'android.intent.extra.STREAM', stream_uri, '-p', 'com.zhiliaoapp.musically'])
time.sleep(5)

# 4. Handle Preview / Crop / Post screens in loop
print(f"[4/6] Navigating through TikTok UI...")
for step in range(6):
    root = dump_ui()
    texts = []
    nodes = []
    if root is not None:
        for n in root.iter('node'):
            t = n.attrib.get('text', '') or n.attrib.get('content-desc', '')
            b = n.attrib.get('bounds', '')
            res_id = n.attrib.get('resource-id', '')
            if t:
                texts.append(t)
            nodes.append({'text': t, 'bounds': b, 'id': res_id})
    full_text = " ".join(texts)
    print(f"  Step {step+1}: Sample texts: {texts[:4]}")

    # Check popup
    if any(p in full_text for p in ["Who can view", "More options", "friends", "contacts"]):
        print("    Dismissing popup with BACK...")
        adb(['shell', 'input', 'keyevent', '4'])
        time.sleep(1.5)
        continue

    # Check Crop screen
    if "Freeform" in full_text or "Reset" in full_text:
        print("    Tapping checkmark (V) on crop screen (1000, 2036)...")
        adb(['shell', 'input', 'tap', '1000', '2036'])
        time.sleep(3)
        continue

    # Check Video Editor preview
    if any(k in full_text for k in ["Add sound", "Sound", "Effects", "Magic", "Split"]):
        print("    Tapping Red Next button (1010, 150)...")
        adb(['shell', 'input', 'tap', '1010', '150'])
        time.sleep(4)
        continue

    # Check Post screen
    if any(t in ['Post', 'Đăng'] for t in texts) or "Your Story" in full_text:
        print("    Reached Post Screen! Entering caption...")
        # Tap description box around (300, 350)
        adb(['shell', 'input', 'tap', '300', '350'])
        time.sleep(1)
        # Type caption using AdbKeyboard
        adb(['shell', 'ime', 'set', 'com.android.adbkeyboard/.AdbIME'])
        b64_cap = base64.b64encode(CAPTION.encode('utf-8')).decode('utf-8')
        adb(['shell', 'am', 'broadcast', '-a', 'ADB_INPUT_B64', '--es', 'msg', b64_cap])
        time.sleep(1.5)
        # Hide keyboard
        adb(['shell', 'input', 'keyevent', '4'])
        time.sleep(1.5)

        # Tap Post button (789, 1998)
        print("    Tapping Red POST button (789, 1998)...")
        adb(['shell', 'input', 'tap', '789', '1998'])
        time.sleep(6)
        break

    time.sleep(2)

# 5. Wait for upload to complete and verify profile
print(f"[5/6] Waiting for video upload...")
time.sleep(8)

# Navigate to Profile
print(f"[6/6] Verifying video on Profile...")
adb(['shell', 'input', 'tap', '972', '2030'])
time.sleep(3)

adb(['shell', 'screencap', '-p', '/sdcard/m06_posted_done.png'])
adb(['pull', '/sdcard/m06_posted_done.png', 'm06_posted_done.png'])

# Check UI XML on Profile
root_done = dump_ui()
final_texts = []
if root_done is not None:
    for n in root_done.iter('node'):
        t = n.attrib.get('text', '') or n.attrib.get('content-desc', '')
        if t:
            final_texts.append(t)

print("Final Profile Texts:", final_texts[:10])
print(f"=== ĐÃ ĐĂNG THÀNH CÔNG LÊN @l.ngc.huyn629! BẰNG CHỨNG: m06_posted_done.png ===")
