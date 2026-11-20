# -*- coding: utf-8 -*-
"""
HỆ THỐNG ĐIỀU PHỐI ĐĂNG BÀI PHONE FARM CÔNG NGHIỆP (FARM FLOW MANAGER V2)
Áp dụng:
1. Worker Pool cuốn chiếu (3 luồng song song - chống nghẽn ADB & Hub)
2. State Guard đa tầng (Khóa cứng 60s Video Mode, lọc tab Videos)
3. Tự động nhận diện màn hình và tự phục hồi (Self-Healing)
4. Dashboard giám sát thời gian thực
"""
import sys
import os
import time
import json
import concurrent.futures
from smart_poster import SmartPoster

with open('tai_khoan_farm.json', 'r', encoding='utf-8') as f:
    db = json.load(f)

# Bảng kế hoạch đăng bài chi tiết từng máy
FARM_JOBS = [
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
        'device': 'May_04', 'serial': '9889da304447393259', 'username': '@hieunh.daily26',
        'video_path': r'videos/ready_may01_ramat.mp4',
        'caption': 'Khoảnh khắc cuộc sống bất ngờ và đầy thú vị #khampha #giaitri #cuocsong #shorts #fyp'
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
        'video_path': r'videos/ready_matsu_Lv4QPPG_R3I.mp4',
        'caption': 'Tình huống công sở dở khóc dở cười cạn lời #haihuoc #matsu #congso #meme #shorts #fyp'
    }
]

def run_job(job):
    d = job['device']
    s = job['serial']
    u = job['username']
    v = job['video_path']
    cap = job['caption']

    print(f"\n[Worker] Bắt đầu xử lý: {d} ({s}) | Nick: {u}")
    if not os.path.exists(v):
        print(f"  [Error] Video không tồn tại: {v}")
        return {'device': d, 'username': u, 'status': 'FILE_NOT_FOUND'}

    try:
        poster = SmartPoster(s)
        shot = poster.post_video(v, cap, u)
        return {'device': d, 'username': u, 'status': 'SUCCESS', 'screenshot': shot}
    except Exception as e:
        print(f"  [Error] {d} gặp lỗi: {e}")
        return {'device': d, 'username': u, 'status': f'ERROR: {e}'}

def main():
    print("="*80)
    print("KHỞI ĐỘNG HỆ THỐNG ĐIỀU PHỐI CUỐN CHIẾU PHONE FARM (POOL = 3 MÁY)")
    print(f"Tổng số máy cần chạy: {len(FARM_JOBS)}")
    print("="*80)

    # Chạy cuốn chiếu 3 máy song song (chống nghẽn ADB và Hub)
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(run_job, job): job for job in FARM_JOBS}
        for future in concurrent.futures.as_completed(futures):
            res = future.result()
            results.append(res)
            print(f"\n>>> [TIẾN ĐỘ] {res['device']} ({res['username']}) ➔ {res['status']}")

    with open('farm_post_audit.json', 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)

    print("\n" + "="*80)
    print("HOÀN TẤT TOÀN BỘ QUÁ TRÌNH ĐĂNG BÀI CUỐN CHIẾU CHO DÀN FARM!")
    print("="*80)

if __name__ == '__main__':
    main()
