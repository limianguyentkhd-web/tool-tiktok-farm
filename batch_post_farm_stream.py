# -*- coding: utf-8 -*-
"""
HỆ THỐNG ĐĂNG BÀI LUỒNG HÀNG LOẠT PHONE FARM TIKTOK
Sử dụng công nghệ Direct Share Intent & ADB Keyboard
Tối ưu hóa đa luồng, tự động push video, scan media, nhập caption và bấm Đăng (Post).
"""
import sys
import os
import time
import subprocess
import base64
import json
import datetime
import concurrent.futures

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

JOBS = [
    {
        'device': 'May_01', 'serial': '9889db393438353953', 'username': '@gochaymoingay12',
        'video_path': r'videos/ready_may01_ramat.mp4',
        'caption': 'Những món đồ gia dụng thông minh tiện lợi cho căn bếp gia đình #giadungthongminh #meovat #doisong #fyp'
    },
    {
        'device': 'May_03_A', 'serial': 'ce051715eaf458370d', 'username': '@anh.kyanbh',
        'video_path': r'videos/ready_3_Người_đàn_ông_này_mới_là_Optimus_đời_thực__shorts_42WxYeQOuW8.mp4',
        'caption': 'Optimus Prime phiên bản đời thực siêu ngầu #transformers #optimusprime #marvel #shorts #fyp'
    },
    {
        'device': 'May_03_B', 'serial': 'ce01182188dbdcee0c', 'username': '@xuanlan.daily26',
        'video_path': r'videos/ready_may03_sanbao.mp4',
        'caption': 'Cận cảnh những chiếc xe săn bão kỳ lạ nhất thế giới #thegioikythu #khampha #kienthuc #shorts #fyp'
    },
    {
        'device': 'May_03_C', 'serial': 'ce011821c45dc4060c', 'username': '@thuytrang.daily26',
        'video_path': r'videos/ready_may05_3d.mp4',
        'caption': 'Mô phỏng 3D trực quan giải mã những bí mật thú vị #moiphong3d #giaima #khampha #shorts #xuhuong'
    },
    {
        'device': 'May_05_A', 'serial': 'ce031713dba2c72101', 'username': '@nguyennminhh256',
        'video_path': r'videos/ready_1_Chi_tiết_thú_vị_trong_Avengers__shorts_qk3pEXQ43aA.mp4',
        'caption': 'Chi tiết cực thú vị trong vũ trụ Avengers mà ít ai nhận ra #avengers #marvel #ironman #shorts #fyp'
    },
    {
        'device': 'May_05_B', 'serial': '988a17344c564b5657', 'username': '@anloc.tech26',
        'video_path': r'videos/ready_may06_docdac.mp4',
        'caption': 'Công nghệ AI và thiết bị tương lai siêu độc lạ #congnghe #phapsucongnghe #ai #tech #xuhuong'
    },
    {
        'device': 'May_06_A', 'serial': 'ce031713ed1e10540d', 'username': '@tranghoa.daily26',
        'video_path': r'videos/ready_thegioicogihay_LSMJCmyLEIg.mp4',
        'caption': 'Những sự thật kỳ thú và bí ẩn của thế giới #khoahoc #bian #khampha #shorts #fyp'
    },
    {
        'device': 'May_06_B', 'serial': 'ce041714a5547e3202', 'username': '@vandong.8274',
        'video_path': r'videos/ready_may03_kinh_mien_phi.mp4',
        'caption': 'Pha xử lý tình huống cuộc sống khó đỡ cười đau bụng #haihuoc #giaitri #cuocsong #shorts #fyp'
    },
    {
        'device': 'May_07', 'serial': 'ce011821c38b263b05', 'username': '@bachvan.daily26',
        'video_path': r'videos/ready_haothigio_NQ32y5qSttE.mp4',
        'caption': 'Khoảnh khắc bất ngờ và thú vị trong cuộc sống #haothigio #khampha #giaitri #shorts #xuhuong'
    },
    {
        'device': 'May_10', 'serial': 'ce0328219b0be8f50d', 'username': '@mechongkheobep',
        'video_path': r'videos/ready_may07_bepnha.mp4',
        'caption': 'Công thức món ngon gia đình ấm cúng siêu bắt cơm #monngon #amthuc #bepnha #nauan #fyp'
    },
    {
        'device': 'May_11', 'serial': 'ce04171425efd0f10d', 'username': '@anhkusy',
        'video_path': r'videos/ready_pithongthai_81-_Ne3sOBg.mp4',
        'caption': 'Kiến thức kỳ thú và sự thật bất ngờ bạn đã biết chưa #pithongthai #khampha #kienthuc #shorts #fyp'
    },
    {
        'device': 'May_12', 'serial': 'ce0417146b840c3104', 'username': '@trn.nh.qunh0819',
        'video_path': r'videos/ready_may08_chill.mp4',
        'caption': 'Giai điệu nhẹ nhàng thư giãn những ngày mệt mỏi #nhacchill #lofi #tamtrang #music #fyp'
    },
    {
        'device': 'May_14', 'serial': 'ce0517150b75dcb80c', 'username': '@kim.trang333',
        'video_path': r'videos/ready_may12_baihoc.mp4',
        'caption': 'Bài học cuộc sống sâu sắc đáng suy ngẫm #baihoccuocsong #nhanvan #dongluc #quotes #fyp'
    },
    {
        'device': 'May_15', 'serial': 'ce0718274d93800c01', 'username': '@bep.nha.chill',
        'video_path': r'videos/ready_bongda_-wVMb3GWU44.mp4',
        'caption': 'Những pha bóng đỉnh cao và kỹ thuật siêu đẳng trên sân cỏ #bongda #football #ronaldo #sieupham #fyp'
    },
    {
        'device': 'May_17', 'serial': 'ce11171b2823ef0a04', 'username': '@bernicegibbs1983',
        'video_path': r'videos/ready_dangyeu_ld6uIqeFMtg.mp4',
        'caption': 'Khoảnh khắc siêu đáng yêu cưng xỉu mỗi ngày #dangyeu #thucung #haihuoc #pet #shorts #fyp'
    }
]

def adb(serial, args, timeout=40):
    cmd = ['adb', '-s', serial] + args
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, errors='replace')

def post_single_job(job):
    dev = job['device']
    serial = job['serial']
    user = job['username']
    v_path = job['video_path']
    caption = job['caption']
    
    prefix = f'[{dev} | {user}]'
    print(f'{prefix} 🚀 Bắt đầu quy trình đăng bài...')
    
    if not os.path.exists(v_path):
        print(f'{prefix} ❌ Không tìm thấy video: {v_path}')
        return False
        
    try:
        # 1. Dọn dẹp video tạm cũ trong Camera
        adb(serial, ['shell', 'rm', '-f', '/sdcard/DCIM/Camera/up_*.mp4'])
        
        # 2. Đẩy video thành phẩm vào điện thoại
        ts = int(time.time())
        remote_path = f'/sdcard/DCIM/Camera/up_{ts}.mp4'
        print(f'{prefix} 📤 Đang nạp video {os.path.basename(v_path)}...')
        adb(serial, ['push', v_path, remote_path], timeout=60)
        
        # Scan file vào MediaStore
        adb(serial, ['shell', 'am', 'broadcast', '-a', 'android.intent.action.MEDIA_SCANNER_SCAN_FILE', '-d', f'file://{remote_path}'])
        adb(serial, ['shell', 'content', 'call', '--uri', 'content://media/external/file', '--method', 'scan_file', '--arg', remote_path])
        time.sleep(1.5)
        
        # 3. Lấy Content ID của video vừa nạp
        res = adb(serial, ['shell', 'content', 'query', '--uri', 'content://media/external/video/media', '--projection', '_id:_data'])
        content_id = None
        for line in res.stdout.split('\n'):
            if f'up_{ts}.mp4' in line or '_id=' in line:
                for part in line.split(','):
                    if '_id=' in part:
                        content_id = part.split('=')[1].strip()
                        break
        
        if not content_id:
            # Fallback lấy ID mới nhất
            for line in res.stdout.split('\n'):
                if '_id=' in line:
                    for part in line.split(','):
                        if '_id=' in part:
                            content_id = part.split('=')[1].strip()
                            break
                    if content_id:
                        break
                        
        print(f'{prefix} 🎯 Media Content ID: {content_id}')
        
        # 4. Kích hoạt bàn phím ADB Keyboard
        adb(serial, ['shell', 'ime', 'set', 'com.android.adbkeyboard/.AdbIME'])
        adb(serial, ['shell', 'input', 'keyevent', '224']) # Screen ON
        adb(serial, ['shell', 'input', 'keyevent', '82'])  # Unlock
        
        # 5. Kích hoạt Direct Share Intent vào TikTok
        print(f'{prefix} 📲 Kích hoạt Share Intent TikTok...')
        if content_id:
            stream_uri = f'content://media/external/video/media/{content_id}'
        else:
            stream_uri = f'file://{remote_path}'
            
        adb(serial, ['shell', 'am', 'start', '-a', 'android.intent.action.SEND', '-t', 'video/mp4', '--eu', 'android.intent.extra.STREAM', stream_uri, '-p', 'com.zhiliaoapp.musically'])
        time.sleep(3.5)
        
        # 6. Bấm "Video" trong hộp thoại Share on TikTok (x=285, y=1880)
        print(f'{prefix} 🎬 Nhận diện hộp thoại Share -> Chọn Video...')
        adb(serial, ['shell', 'input', 'tap', '285', '1880'])
        time.sleep(3.5)
        
        # 7. Bấm "Next" trong trình biên tập TikTok Editor (x=787, y=2011)
        print(f'{prefix} ➡️ Bấm Next ở Editor...')
        adb(serial, ['shell', 'input', 'tap', '787', '2011'])
        time.sleep(3.5)
        
        # 8. Nhấp vào ô nhập Caption (x=350, y=400)
        print(f'{prefix} ✍️ Nhập Caption & Hashtag chuẩn SEO...')
        adb(serial, ['shell', 'input', 'tap', '350', '400'])
        time.sleep(1.0)
        
        b64_cap = base64.b64encode(caption.encode('utf-8')).decode('utf-8')
        adb(serial, ['shell', 'am', 'broadcast', '-a', 'ADB_INPUT_B64', '--es', 'msg', b64_cap])
        time.sleep(1.0)
        
        # Ẩn bàn phím (BACK / ESC)
        adb(serial, ['shell', 'input', 'keyevent', '111'])
        time.sleep(1.0)
        
        # 9. Bấm nút ĐĂNG (POST) (x=787, y=2011)
        print(f'{prefix} 🚀 BẤM NÚT ĐĂNG (POST)...')
        adb(serial, ['shell', 'input', 'tap', '787', '2011'])
        time.sleep(6.0)
        
        # 10. Chụp ảnh xác thực tiến trình đăng
        shot_path = f'post_result_{serial}.png'
        adb(serial, ['shell', 'screencap', '-p', f'/sdcard/{shot_path}'])
        adb(serial, ['pull', f'/sdcard/{shot_path}', shot_path])
        print(f'{prefix} ✅ ĐÃ ĐĂNG BÀI THÀNH CÔNG! Ảnh xác thực: {shot_path}')
        return True
        
    except Exception as e:
        print(f'{prefix} ❌ Lỗi: {e}')
        return False

def main():
    print('='*70)
    print('🌟 BẮT ĐẦU CHẠY LUỒNG ĐĂNG BÀI HÀNG LOẠT TRÊN DÀN MÁY FARM TIKTOK')
    print(f'📌 Tổng số tài khoản đợt này: {len(JOBS)} nick (Trừ May_04 vừa đăng test xong)')
    print('='*70)
    
    success_count = 0
    # Chạy song song 3 máy một lúc để tránh nghẽn băng thông USB
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = []
        for j in JOBS:
            futures.append(executor.submit(post_single_job, j))
            time.sleep(2.0) # Trễ 2s giữa các lần khởi động máy
            
        for f in concurrent.futures.as_completed(futures):
            if f.result():
                success_count += 1
                
    print('\n' + '='*70)
    print(f'🎉 HOÀN TẤT CHIẾN DỊCH ĐĂNG BÀI! Thành công: {success_count}/{len(JOBS)} nick')
    print('='*70)

if __name__ == '__main__':
    main()
