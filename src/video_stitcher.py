"""
Module: video_stitcher.py
Chức năng: Tự động phát hiện và ghép nối các cảnh video (Scene_*.mp4)
           trong thư mục tập phim thành 1 video hoàn chỉnh (_FULL.mp4).
"""

import os
import re
import sys
import shutil
import subprocess
import tempfile
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple


def find_ffmpeg_executable() -> Optional[str]:
    """
    Tìm file thực thi ffmpeg:
    1. Kiểm tra qua imageio_ffmpeg
    2. Kiểm tra system PATH
    3. Kiểm tra các vị trí quen thuộc (CapCut, project root, etc.)
    """
    # 1. imageio_ffmpeg
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass

    # 2. System PATH
    path_exe = shutil.which("ffmpeg")
    if path_exe:
        return path_exe

    # 3. CapCut paths on Windows
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        capcut_dir = os.path.join(local_app_data, "CapCut", "Apps")
        if os.path.isdir(capcut_dir):
            for root, _, files in os.walk(capcut_dir):
                if "ffmpeg.exe" in files:
                    candidate = os.path.join(root, "ffmpeg.exe")
                    if os.path.exists(candidate):
                        return candidate

    return None


def get_scene_number(filename: str) -> int:
    """
    Trích xuất số thứ tự cảnh từ tên file.
    Ví dụ:
      'Scene_01_Scene_1.mp4' -> 1
      'Scene_15_Scene_15.mp4' -> 15
    """
    match = re.search(r'Scene_(\d+)', filename, re.IGNORECASE)
    if match:
        return int(match.group(1))

    match_any = re.search(r'(\d+)', filename)
    if match_any:
        return int(match_any.group(1))

    return 999999


def get_sorted_scene_videos(episode_dir: str, logger=None) -> List[Tuple[int, str]]:
    """
    Quét và sắp xếp toàn bộ file video scene trong thư mục tập phim.
    - Bỏ qua các file đã là video tổng hợp (_FULL.mp4).
    - Tự động khử trùng lặp (nếu có 2 file cùng số Scene, chọn file mới nhất được sửa đổi).
    """
    def log(msg: str):
        if logger:
            logger(msg)
        else:
            print(msg)

    if not os.path.isdir(episode_dir):
        return []

    valid_extensions = {".mp4", ".mov", ".mkv", ".avi"}
    scenes_by_num = {}

    for item in os.listdir(episode_dir):
        ext = os.path.splitext(item)[1].lower()
        if ext in valid_extensions:
            # Bỏ qua file tổng hợp đã tạo trước đó
            if "_full" in item.lower():
                continue

            # Chỉ nhận file chứa "scene" hoặc file video hợp lệ
            if "scene" in item.lower() or item.lower().startswith("sc"):
                full_path = os.path.abspath(os.path.join(episode_dir, item))
                num = get_scene_number(item)
                mtime = os.path.getmtime(full_path)

                if num not in scenes_by_num:
                    scenes_by_num[num] = []
                scenes_by_num[num].append((full_path, mtime, item))

    # Khử trùng lặp theo số thứ tự cảnh
    result = []
    for num in sorted(scenes_by_num.keys()):
        candidates = scenes_by_num[num]
        if len(candidates) == 1:
            result.append((num, candidates[0][0]))
        else:
            # Chọn file mới nhất
            candidates.sort(key=lambda x: x[1], reverse=True)
            chosen_path = candidates[0][0]
            chosen_name = candidates[0][2]
            other_names = [c[2] for c in candidates[1:]]
            log(f"   ⚠️ Phát hiện {len(candidates)} file cho Cảnh {num:02d}. Chọn file mới nhất: '{chosen_name}' (Bỏ qua: {', '.join(other_names)})")
            result.append((num, chosen_path))

    return result


def _probe_stream_profile(ffmpeg_exe: str, video_path: str) -> Dict[str, Any]:
    """Đọc đầy đủ thông số video/audio (kích thước, fps, tbn, codec, thời lượng) qua ffmpeg -i."""
    res = subprocess.run(
        [ffmpeg_exe, "-i", video_path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stderr = res.stderr or ""

    duration_sec = 0.0
    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if dur_m:
        h, m, s = int(dur_m.group(1)), int(dur_m.group(2)), float(dur_m.group(3))
        duration_sec = h * 3600 + m * 60 + s

    width, height = 768, 1376
    vcodec = ""
    pix_fmt = ""
    fps = 0.0
    tbn = ""
    v_line_m = re.search(r"Stream\s+#\d+:\d+[^\n]*?Video:\s*([^\n]+)", stderr)
    if v_line_m:
        v_line = v_line_m.group(1)
        vc_m = re.match(r"([a-zA-Z0-9_]+)", v_line)
        if vc_m:
            vcodec = vc_m.group(1).lower()
        pf_m = re.search(r",\s*(yuv[a-z0-9_]+|rgb[a-z0-9_]+|nv12|p010le)", v_line)
        if pf_m:
            pix_fmt = pf_m.group(1).lower()
        res_m = re.search(r"\b(\d{3,5})x(\d{3,5})\b", v_line)
        if res_m:
            width, height = int(res_m.group(1)), int(res_m.group(2))
        fps_m = re.search(r"\b(\d+(?:\.\d+)?)\s*fps\b", v_line)
        if fps_m:
            fps = float(fps_m.group(1))
        tbn_m = re.search(r"\b(\d+(?:\.\d+)?k?)\s*tbn\b", v_line)
        if tbn_m:
            tbn = tbn_m.group(1).lower()

    has_audio = False
    acodec = ""
    sample_rate = 0
    channels = ""
    a_line_m = re.search(r"Stream\s+#\d+:\d+[^\n]*?Audio:\s*([^\n]+)", stderr)
    if a_line_m:
        has_audio = True
        a_line = a_line_m.group(1)
        ac_m = re.match(r"([a-zA-Z0-9_]+)", a_line)
        if ac_m:
            acodec = ac_m.group(1).lower()
        sr_m = re.search(r"\b(\d+)\s*Hz\b", a_line)
        if sr_m:
            sample_rate = int(sr_m.group(1))
        if "stereo" in a_line:
            channels = "stereo"
        elif "mono" in a_line:
            channels = "mono"
        else:
            ch_m = re.search(r"\b(\d+\s*channels?|5\.1|7\.1)\b", a_line)
            if ch_m:
                channels = ch_m.group(1)

    return {
        "width": width,
        "height": height,
        "vcodec": vcodec,
        "pix_fmt": pix_fmt,
        "fps": fps,
        "tbn": tbn,
        "has_audio": has_audio,
        "acodec": acodec,
        "sample_rate": sample_rate,
        "channels": channels,
        "duration_sec": duration_sec,
    }


def _probe_video_info(ffmpeg_exe: str, video_path: str) -> Tuple[int, int, bool]:
    """Đọc chiều rộng, chiều cao và trạng thái có audio của video qua ffmpeg -i."""
    prof = _probe_stream_profile(ffmpeg_exe, video_path)
    return prof["width"], prof["height"], prof["has_audio"]


def _streams_compatible_for_copy(profiles: List[Dict[str, Any]]) -> Tuple[bool, str]:
    """
    Kiểm tra xem toàn bộ scene có cùng codec, kích thước, fps, timebase (tbn), pix_fmt và audio
    để ghép bằng `-c copy` an toàn hay không.
    """
    if not profiles:
        return False, "Danh sách trống"

    def _sig(p: Dict[str, Any]):
        return (
            p["vcodec"],
            p["width"],
            p["height"],
            round(p["fps"], 2),
            p["tbn"],
            p["pix_fmt"],
            p["has_audio"],
            p["acodec"],
            p["sample_rate"],
            p["channels"],
        )

    first = profiles[0]
    if not first["vcodec"] or not first["tbn"] or first["fps"] <= 0:
        return False, "Thiếu thông số stream đầu vào"

    base_sig = _sig(first)
    for idx, prof in enumerate(profiles[1:], start=2):
        if _sig(prof) != base_sig:
            diffs = []
            if prof["tbn"] != first["tbn"]:
                diffs.append(f"timebase ({first['tbn']} vs {prof['tbn']})")
            if (prof["width"], prof["height"]) != (first["width"], first["height"]):
                diffs.append(f"kích thước ({first['width']}x{first['height']} vs {prof['width']}x{prof['height']})")
            if round(prof["fps"], 2) != round(first["fps"], 2):
                diffs.append(f"fps ({first['fps']} vs {prof['fps']})")
            if prof["vcodec"] != first["vcodec"] or prof["pix_fmt"] != first["pix_fmt"]:
                diffs.append(f"codec/pix_fmt ({first['vcodec']}/{first['pix_fmt']} vs {prof['vcodec']}/{prof['pix_fmt']})")
            if (prof["has_audio"], prof["acodec"], prof["sample_rate"], prof["channels"]) != (
                first["has_audio"], first["acodec"], first["sample_rate"], first["channels"]
            ):
                diffs.append("cấu hình audio khác nhau")
            reason = ", ".join(diffs) if diffs else "khác thông số stream"
            return False, f"Cảnh {idx} khác Cảnh 1 về {reason}"
    return True, "Đồng nhất thông số"


def _validate_stitched_output(
    ffmpeg_exe: str,
    output_path: str,
    expected_duration_sec: float,
) -> Tuple[bool, str]:
    """Kiểm tra file ghép xong có thời lượng & fps hợp lệ (phát hiện lỗi vỡ timestamp PTS/DTS)."""
    if not os.path.exists(output_path) or os.path.getsize(output_path) == 0:
        return False, "File đầu ra rỗng hoặc không tồn tại"
    out_prof = _probe_stream_profile(ffmpeg_exe, output_path)
    out_dur = out_prof["duration_sec"]
    out_fps = out_prof["fps"]
    if expected_duration_sec > 0 and out_dur > 0:
        tol = max(4.0, expected_duration_sec * 0.20)
        if abs(out_dur - expected_duration_sec) > tol:
            return (
                False,
                f"Thời lượng đầu ra bất thường ({out_dur:.1f}s so với kỳ vọng {expected_duration_sec:.1f}s)",
            )
    if out_fps > 0 and out_fps < 5.0:
        return False, f"FPS đầu ra bất thường ({out_fps} fps)"
    return True, "OK"


def _stitch_with_filter_concat(
    ffmpeg_exe: str,
    scenes: List[Tuple[int, str]],
    profiles: List[Dict[str, Any]],
    output_path: str,
) -> Tuple[bool, str]:
    """
    Ghép và chuẩn hóa lại toàn bộ scene qua FFmpeg filter_complex concat.
    Reset PTS/DTS từng cảnh, đồng bộ độ phân giải, fps, pix_fmt và audio nên không bị đơ/vỡ timestamp
    khi các cảnh có timebase (tbn) hoặc codec khác nhau.
    """
    dims_counts = Counter((p["width"], p["height"]) for p in profiles if p["width"] > 0 and p["height"] > 0)
    target_w, target_h = dims_counts.most_common(1)[0][0] if dims_counts else (720, 1280)

    fps_counts = Counter(round(p["fps"], 2) for p in profiles if p["fps"] > 0)
    target_fps = fps_counts.most_common(1)[0][0] if fps_counts else 24.0
    fps_str = str(int(round(target_fps))) if abs(target_fps - round(target_fps)) < 0.05 else f"{target_fps:.2f}"

    any_audio = any(p["has_audio"] for p in profiles)

    cmd = [ffmpeg_exe, "-y"]
    fc_parts = []
    concat_inputs = []

    for i, ((_, path), prof) in enumerate(zip(scenes, profiles)):
        cmd.extend(["-i", path])
        fc_parts.append(
            f"[{i}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
            f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps={fps_str},format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
        )
        if any_audio:
            if prof["has_audio"]:
                fc_parts.append(
                    f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]"
                )
            else:
                dur = max(0.1, prof["duration_sec"] or 1.0)
                fc_parts.append(
                    f"anullsrc=channel_layout=stereo:sample_rate=48000:d={dur:.3f},asetpts=PTS-STARTPTS[a{i}]"
                )
            concat_inputs.append(f"[v{i}][a{i}]")
        else:
            concat_inputs.append(f"[v{i}]")

    if any_audio:
        fc_parts.append("".join(concat_inputs) + f"concat=n={len(scenes)}:v=1:a=1[outv][outa]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[outv]",
            "-map", "[outa]",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            output_path,
        ])
    else:
        fc_parts.append("".join(concat_inputs) + f"concat=n={len(scenes)}:v=1:a=0[outv]")
        cmd.extend([
            "-filter_complex", ";".join(fc_parts),
            "-map", "[outv]",
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            output_path,
        ])

    res = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    ok = (res.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 0)
    err_tail = (res.stderr or "")[-500:] if not ok else ""
    return ok, err_tail


def overlay_logo_on_video(
    video_path: str,
    logo_path: str,
    output_path: Optional[str] = None,
    scale_ratio: float = 0.14,
    margin_ratio: float = 0.10,
    logger=None,
) -> Tuple[bool, str, Optional[str]]:
    """
    Gắn logo Page hình tròn ở góc phải dưới video (khớp vị trí & tỉ lệ ảnh mẫu).
    Nếu logo đầu vào chưa có nền trong suốt (ví dụ .jpg nền đen), tự động cắt
    hình tròn mượt nền trong suốt trước khi chèn lên video.
    """
    def log(msg: str):
        if logger:
            logger(msg)
        else:
            print(msg)

    if not os.path.isfile(video_path):
        return False, f"Không tìm thấy video đầu vào: {video_path}", None
    if not logo_path or not os.path.isfile(logo_path):
        return False, f"Không tìm thấy file logo: {logo_path}", None

    ffmpeg_exe = find_ffmpeg_executable()
    if not ffmpeg_exe:
        return False, "Không tìm thấy công cụ FFmpeg để gắn logo.", None

    final_output = os.path.abspath(output_path or video_path)
    out_dir = os.path.dirname(final_output)
    os.makedirs(out_dir, exist_ok=True)

    tmp_logo_fd, tmp_logo_path = tempfile.mkstemp(prefix="_tmp_logo_", suffix=".png", dir=out_dir)
    os.close(tmp_logo_fd)
    tmp_vid_path = os.path.join(out_dir, f"_tmp_overlay_{os.path.basename(final_output)}")

    try:
        from src.config import prepare_circular_logo_png
        prepare_circular_logo_png(logo_path, tmp_logo_path, size=512)

        vid_w, vid_h, has_audio = _probe_video_info(ffmpeg_exe, video_path)
        short_side = min(vid_w, vid_h)
        logo_px = max(32, int(round(short_side * scale_ratio)) & ~1)
        margin_px = max(12, int(round(short_side * margin_ratio)))
        pos_x = max(0, vid_w - logo_px - margin_px)
        pos_y = max(0, vid_h - logo_px - margin_px)

        log(
            f"🖼️ [GẮN LOGO PAGE] Chèn logo '{os.path.basename(logo_path)}' "
            f"({logo_px}x{logo_px}px tại x={pos_x}, y={pos_y} trên {vid_w}x{vid_h})..."
        )

        filter_complex = (
            f"[1:v]scale={logo_px}:{logo_px}:flags=lanczos[lg];"
            f"[0:v][lg]overlay={pos_x}:{pos_y}:format=auto[outv]"
        )
        cmd = [
            ffmpeg_exe,
            "-y",
            "-i", video_path,
            "-i", tmp_logo_path,
            "-filter_complex", filter_complex,
            "-map", "[outv]",
        ]
        if has_audio:
            cmd.extend(["-map", "0:a?"])
        cmd.extend([
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "18",
            "-pix_fmt", "yuv420p",
        ])
        if has_audio:
            cmd.extend(["-c:a", "copy"])
        cmd.extend(["-movflags", "+faststart", tmp_vid_path])

        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode != 0 or not os.path.isfile(tmp_vid_path) or os.path.getsize(tmp_vid_path) == 0:
            err_tail = (res.stderr or "")[-400:]
            log(f"   ⚠️ [LỖI GẮN LOGO] FFmpeg trả về lỗi: {err_tail}")
            return False, f"FFmpeg overlay thất bại: {err_tail}", None

        os.replace(tmp_vid_path, final_output)
        size_mb = os.path.getsize(final_output) / (1024 * 1024)
        log(f"   ✅ [ĐÃ GẮN LOGO PAGE] Hoàn tất: {os.path.basename(final_output)} ({size_mb:.2f} MB)")
        return True, f"Đã gắn logo Page ({size_mb:.2f} MB)", final_output
    finally:
        for leftover in (tmp_logo_path, tmp_vid_path):
            if os.path.exists(leftover):
                try:
                    os.remove(leftover)
                except OSError:
                    pass


def stitch_episode_videos(
    episode_dir: str,
    output_path: Optional[str] = None,
    logger=None,
    logo_path: Optional[str] = None,
) -> Tuple[bool, str, Optional[str]]:
    """
    Ghép toàn bộ scene trong episode_dir thành 1 video duy nhất.

    Returns:
        (success: bool, message: str, output_file_path: Optional[str])
    """
    def log(msg: str):
        if logger:
            logger(msg)
        else:
            print(msg)

    if not os.path.isdir(episode_dir):
        return False, f"Thư mục không tồn tại: {episode_dir}", None

    ffmpeg_exe = find_ffmpeg_executable()
    if not ffmpeg_exe:
        return False, "Không tìm thấy công cụ FFmpeg trên hệ thống. Vui lòng cài đặt imageio-ffmpeg.", None

    scenes = get_sorted_scene_videos(episode_dir, logger=log)
    if not scenes:
        return False, f"Không tìm thấy video Scene nào trong thư mục: {episode_dir}", None

    ep_name = os.path.basename(os.path.normpath(episode_dir))
    if not output_path:
        output_path = os.path.join(episode_dir, f"{ep_name}_FULL.mp4")

    log(f"🎬 [GHÉP VIDEO] Bắt đầu ghép {len(scenes)} cảnh cho tập: {ep_name}")
    for idx, path in scenes:
        log(f"   • Cảnh {idx:02d}: {os.path.basename(path)}")

    profiles = [_probe_stream_profile(ffmpeg_exe, path) for _, path in scenes]
    expected_duration_sec = sum(p["duration_sec"] for p in profiles)
    can_copy, compat_reason = _streams_compatible_for_copy(profiles)

    # Tạo file danh sách cho ffmpeg concat demuxer (dùng khi các cảnh đồng nhất thông số)
    tmp_list_path = os.path.join(episode_dir, "_temp_concat_list.txt")
    err_log = ""
    success = False
    try:
        if can_copy:
            with open(tmp_list_path, "w", encoding="utf-8") as f:
                for _, path in scenes:
                    clean_path = path.replace("\\", "/").replace("'", "'\\''")
                    f.write(f"file '{clean_path}'\n")

            cmd_copy = [
                ffmpeg_exe,
                "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", tmp_list_path,
                "-c", "copy",
                "-movflags", "+faststart",
                output_path,
            ]

            log("   ⚙️ Đang thực hiện ghép nối (Fast Direct Stream Copy)...")
            res = subprocess.run(
                cmd_copy,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if res.returncode == 0:
                valid, valid_reason = _validate_stitched_output(ffmpeg_exe, output_path, expected_duration_sec)
                if valid:
                    success = True
                else:
                    log(f"   ⚠️ Stream copy tạo file lỗi ({valid_reason}), chuyển sang ghép chuẩn hóa...")
            else:
                err_log = (res.stderr or "")[-500:]
                log("   ⚠️ Direct copy thất bại, chuyển sang ghép chuẩn hóa...")
        else:
            log(f"   ⚠️ Các cảnh không đồng nhất ({compat_reason}) ➔ Tự động ghép chuẩn hóa (filter_complex concat)...")

        if not success:
            log("   🔄 Đang chuẩn hóa PTS/DTS & ghép nối (H.264 + AAC)...")
            success, err_log = _stitch_with_filter_concat(ffmpeg_exe, scenes, profiles, output_path)

        if success:
            logo_note = ""
            if logo_path and os.path.isfile(logo_path):
                logo_ok, logo_msg, _ = overlay_logo_on_video(
                    output_path,
                    logo_path=logo_path,
                    logger=log,
                )
                if logo_ok:
                    logo_note = " + Logo Page"
                else:
                    log(f"   ⚠️ Không thể gắn logo ({logo_msg}), giữ nguyên video _FULL gốc.")

            size_mb = os.path.getsize(output_path) / (1024 * 1024)
            log(f"   🏆 [HOÀN TẤT] Ghép thành công video dài{logo_note}: {os.path.basename(output_path)} ({size_mb:.2f} MB)")
            return True, f"Ghép thành công {len(scenes)} cảnh{logo_note} ({size_mb:.2f} MB)", output_path
        else:
            err_log = err_log or "Lỗi không xác định"
            log(f"   ❌ [LỖI GHÉP VIDEO] FFmpeg thất bại:\n{err_log}")
            return False, f"Lỗi khi ghép video: {err_log}", None

    finally:
        # Dọn dẹp file tạm
        if os.path.exists(tmp_list_path):
            try:
                os.remove(tmp_list_path)
            except Exception:
                pass


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target_dir = sys.argv[1]
    else:
        # Mặc định thử nghiệm tập Cuộc Truy Bắt Con Heo Xổng Chuồng
        target_dir = r"D:\200 Code\AI_Bot_Projects_Gen_Video\projects\Chuyen_Cua_Toi\02_Videos\4_output_videos\20261107_Cuoc_Truy_Bat_Con_Heo_Xong_Chuong"

    print(f"Testing video stitcher on: {target_dir}")
    ok, message, out_file = stitch_episode_videos(target_dir)
    print(f"Result: {ok} | Message: {message} | File: {out_file}")
