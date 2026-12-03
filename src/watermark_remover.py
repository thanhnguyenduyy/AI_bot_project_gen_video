"""
watermark_remover.py — Cầu nối Python <-> Node.js tới tool D:\\gemini-watermark-remover-main.
Hỗ trợ:
1. Xóa logo ảnh nhanh qua Node.js CLI (sharp + Reverse Alpha Blending).
2. Persistent Video Worker: giữ 1 headless Chromium + video-preview.html chạy nền,
   nhận hàng đợi video cần xóa logo song song trong lúc bot render cảnh tiếp theo.
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from typing import Callable, Optional

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.config import get_gwr_dir

WORKER_SCRIPT_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "video_remover_worker.mjs")
)
FLOW_ALPHA_MASK_PATH = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "flow_sparkle_alpha_57.png")
)

_SUBPROCESS_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def check_gwr_installation(gwr_dir: Optional[str] = None) -> tuple[bool, str]:
    """Kiểm tra Node.js và thư mục D:\\gemini-watermark-remover-main đã sẵn sàng chưa."""
    node_exe = shutil.which("node")
    if not node_exe:
        return False, "Không tìm thấy Node.js trong PATH. Vui lòng cài đặt Node.js."

    resolved_dir = os.path.abspath(gwr_dir or get_gwr_dir())
    if not os.path.isdir(resolved_dir):
        return False, f"Không tìm thấy thư mục tool xóa logo: {resolved_dir}"

    cli_entry = os.path.join(resolved_dir, "bin", "gwr.mjs")
    if not os.path.isfile(cli_entry):
        return False, f"Thiếu file CLI bin/gwr.mjs trong: {resolved_dir}"

    preview_html = os.path.join(resolved_dir, "dist", "video-preview.html")
    if not os.path.isfile(preview_html):
        return False, (
            f"Thiếu dist/video-preview.html trong {resolved_dir}. "
            "Hãy chạy 'pnpm build' tại thư mục tool xóa logo."
        )

    if not os.path.isfile(WORKER_SCRIPT_PATH):
        return False, f"Thiếu worker script: {WORKER_SCRIPT_PATH}"

    return True, resolved_dir


def _try_remove_flow_image_watermark(
    input_path: str,
    output_path: str,
    min_corr: float = 0.70,
) -> Optional[dict]:
    """
    Xóa logo ngôi sao Gemini cho ảnh tạo từ Google Flow (ví dụ 768x1376 của Nano Banana Pro).
    Lý do: Google Flow đặt ngôi sao kích thước ~51x51 ở lề (103, 103), lệch ~10px so với
    catalog 48x48 lề (96, 96) của gwr.mjs nên CLI mặc định hay xóa sót hoặc bỏ qua.
    Trả về dict meta nếu khớp và xóa thành công; trả về None để fallback sang gwr.mjs.
    """
    if not os.path.isfile(FLOW_ALPHA_MASK_PATH):
        return None

    try:
        import numpy as np
        from PIL import Image, ImageFilter
    except Exception:
        return None

    with Image.open(FLOW_ALPHA_MASK_PATH) as mask_im:
        alpha_base = np.array(mask_im.convert("L"), dtype=float) / 255.0
    sz = alpha_base.shape[0]  # 57

    with Image.open(input_path) as raw_im:
        orig_mode = raw_im.mode
        rgb_im = raw_im.convert("RGB")
        arr = np.array(rgb_im, dtype=float)

    h, w, _ = arr.shape
    if w < 300 or h < 300:
        return None

    # Tâm chuẩn trên 768x1376: (639, 1247) => khoảng cách tới mép phải/đáy là (129, 129)
    base_x = w - 129 - (sz // 2)
    base_y = h - 129 - (sz // 2)
    if base_x < 4 or base_y < 4 or base_x + sz > w - 4 or base_y + sz > h - 4:
        return None

    gray = arr.mean(axis=2)
    a_flat = alpha_base.ravel()
    a_zero = a_flat - a_flat.mean()
    a_norm = float(np.linalg.norm(a_zero))
    if a_norm <= 1e-6:
        return None

    best_corr = -1.0
    best_pos = (base_x, base_y)
    for dy in range(-5, 6):
        for dx in range(-5, 6):
            xx = base_x + dx
            yy = base_y + dy
            if xx < 0 or yy < 0 or xx + sz > w or yy + sz > h:
                continue
            p = gray[yy : yy + sz, xx : xx + sz].ravel()
            p_zero = p - p.mean()
            denom = float(np.linalg.norm(p_zero)) * a_norm
            corr = float(np.dot(p_zero, a_zero) / denom) if denom > 0 else 0.0
            if corr > best_corr:
                best_corr = corr
                best_pos = (xx, yy)

    if best_corr < min_corr:
        return None

    px, py = best_pos
    patch = arr[py : py + sz, px : px + sz].copy()
    ring_mask = alpha_base == 0.0
    core_mask = alpha_base > 0.25
    if not np.any(ring_mask) or not np.any(core_mask):
        return None

    ring_mean = float(patch[ring_mask].mean())
    core_mean = float(patch[core_mask].mean())
    if core_mean - ring_mean < 8.0:
        return None

    # Tối ưu hệ số alphaGain để sau Reverse Alpha Blending, độ sáng vùng sao khớp với nền xung quanh
    best_gain = 1.0
    best_delta = 999.0
    for gain in np.linspace(0.80, 1.25, 46):
        a = np.clip(alpha_base * gain, 0.0, 0.99)[:, :, None]
        cand = np.clip((patch - a * 255.0) / (1.0 - a), 0.0, 255.0)
        delta = abs(float(cand[core_mask].mean()) - ring_mean)
        if delta < best_delta:
            best_delta = delta
            best_gain = float(gain)

    a_opt = np.clip(alpha_base * best_gain, 0.0, 0.99)[:, :, None]
    restored = np.clip((patch - a_opt * 255.0) / (1.0 - a_opt), 0.0, 255.0)

    # Làm mượt nhẹ 1px đường rìa chuyển tiếp để triệt tiêu viền subpixel/chroma-subsampling
    edge_band = (alpha_base > 0.015) & (alpha_base < 0.26)
    restored_u8 = restored.astype(np.uint8)
    blurred = np.array(Image.fromarray(restored_u8).filter(ImageFilter.BoxBlur(1.5)), dtype=float)
    restored[edge_band] = 0.35 * restored[edge_band] + 0.65 * blurred[edge_band]

    after_gray = restored.mean(axis=2).ravel()
    after_zero = after_gray - after_gray.mean()
    after_denom = float(np.linalg.norm(after_zero)) * a_norm
    after_corr = float(np.dot(after_zero, a_zero) / after_denom) if after_denom > 0 else 0.0

    # Chỉ chấp nhận khi correlation giảm rõ rệt
    if after_corr > max(0.35, best_corr * 0.5):
        return None

    arr[py : py + sz, px : px + sz] = restored
    out_img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
    if orig_mode == "RGBA":
        out_img = out_img.convert("RGBA")

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    out_img.save(output_path)

    return {
        "applied": True,
        "decisionTier": "flow-alpha-match",
        "position": {"x": int(px), "y": int(py), "width": sz, "height": sz},
        "alphaGain": round(best_gain, 3),
        "beforeCorr": round(best_corr, 4),
        "afterCorr": round(after_corr, 4),
    }


def remove_image_watermark(
    input_path: str,
    output_path: Optional[str] = None,
    gwr_dir: Optional[str] = None,
    timeout_sec: int = 60,
    logger: Optional[Callable[[str], None]] = None,
) -> dict:
    """
    Xóa logo Gemini trên 1 file ảnh:
    1. Ưu tiên nhận diện & xóa chuẩn xác logo Google Flow (lề 103x103) nếu khớp template.
    2. Fallback sang Node.js CLI (bin/gwr.mjs) cho ảnh Gemini Web App / các kích thước khác.
    """
    abs_input = os.path.abspath(input_path)
    if not os.path.isfile(abs_input):
        raise FileNotFoundError(f"Không tìm thấy file ảnh đầu vào: {abs_input}")

    abs_output = os.path.abspath(output_path) if output_path else abs_input
    in_place = os.path.normcase(abs_input) == os.path.normcase(abs_output)

    target_out = abs_output
    if in_place:
        stem, ext = os.path.splitext(abs_output)
        target_out = f"{stem}._gwr_tmp{ext or '.png'}"

    os.makedirs(os.path.dirname(target_out), exist_ok=True)

    # Bước 1: Thử xóa bằng Flow-calibrated alpha mask (khớp chính xác ảnh Google Flow 768x1376)
    try:
        flow_meta = _try_remove_flow_image_watermark(abs_input, target_out)
        if flow_meta and os.path.isfile(target_out) and os.path.getsize(target_out) > 0:
            if in_place:
                os.replace(target_out, abs_output)
            if logger:
                logger(
                    f"    ✨ [CLEAN ẢNH] Đã xóa logo ảnh (flow-alpha-match, gain={flow_meta['alphaGain']}): "
                    f"{os.path.basename(abs_output)}"
                )
            return {"ok": True, "output": abs_output, "meta": flow_meta}
    except Exception:
        if in_place and os.path.exists(target_out):
            try:
                os.remove(target_out)
            except OSError:
                pass

    # Bước 2: Fallback sang D:\gemini-watermark-remover-main CLI
    ok, info = check_gwr_installation(gwr_dir)
    if not ok:
        raise RuntimeError(info)

    resolved_dir = info
    cli_entry = os.path.join(resolved_dir, "bin", "gwr.mjs")
    cmd = [
        "node",
        cli_entry,
        "remove",
        abs_input,
        "--output",
        target_out,
        "--overwrite",
        "--json",
    ]

    try:
        res = subprocess.run(
            cmd,
            cwd=resolved_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            creationflags=_SUBPROCESS_FLAGS,
        )
        if res.returncode != 0:
            err = (res.stderr or res.stdout or "").strip()
            raise RuntimeError(f"gwr image remove lỗi (code {res.returncode}): {err}")

        if not os.path.isfile(target_out) or os.path.getsize(target_out) == 0:
            raise RuntimeError(f"Không tạo được file ảnh đầu ra: {target_out}")

        if in_place:
            os.replace(target_out, abs_output)

        meta = {}
        try:
            parsed = json.loads((res.stdout or "").strip().splitlines()[-1])
            if isinstance(parsed, dict):
                meta = parsed.get("meta") or parsed
        except Exception:
            pass

        if logger:
            tier = meta.get("decisionTier", "")
            tier_tag = f" ({tier})" if tier else ""
            logger(f"    ✨ [CLEAN ẢNH] Đã xóa logo ảnh{tier_tag}: {os.path.basename(abs_output)}")

        return {"ok": True, "output": abs_output, "meta": meta}
    except Exception:
        if in_place and os.path.exists(target_out):
            try:
                os.remove(target_out)
            except OSError:
                pass
        raise


class PersistentVideoWatermarkClient:
    """
    Giữ 1 tiến trình Node + headless Chromium sống suốt phiên làm việc để
    xóa logo nhiều video liên tiếp mà không phải khởi động lại trình duyệt.
    """

    def __init__(
        self,
        gwr_dir: Optional[str] = None,
        logger: Optional[Callable[[str], None]] = None,
        bitrate_mbps: Optional[float] = None,
        allow_low_confidence: bool = True,
        timeout_ms: int = 360_000,
    ):
        self.gwr_dir = os.path.abspath(gwr_dir or get_gwr_dir())
        self.logger = logger
        self.bitrate_mbps = bitrate_mbps
        self.allow_low_confidence = allow_low_confidence
        self.timeout_ms = timeout_ms
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._job_counter = 0

    def _log(self, msg: str):
        if self.logger:
            self.logger(msg)

    def start(self, startup_timeout_sec: int = 45):
        """Khởi động worker Node + headless Chromium nếu chưa chạy."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return

            ok, info = check_gwr_installation(self.gwr_dir)
            if not ok:
                raise RuntimeError(info)

            cmd = ["node", WORKER_SCRIPT_PATH, "--gwr-dir", info]
            self._proc = subprocess.Popen(
                cmd,
                cwd=info,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=_SUBPROCESS_FLAGS,
            )

            ready_line = self._read_line_with_timeout(startup_timeout_sec)
            if not ready_line:
                stderr_tail = self._drain_stderr()
                self.close()
                raise RuntimeError(
                    f"Video watermark worker không phản hồi khi khởi động. {stderr_tail}"
                )

            payload = self._parse_json_line(ready_line)
            if payload.get("event") == "fatal":
                self.close()
                raise RuntimeError(payload.get("error", "Worker fatal error"))
            if payload.get("event") != "ready":
                self.close()
                raise RuntimeError(f"Phản hồi khởi động không hợp lệ: {ready_line}")

    def _read_line_with_timeout(self, timeout_sec: float) -> str:
        """Đọc 1 dòng stdout từ worker kèm timeout để tránh treo vĩnh viễn."""
        result_box = {"line": ""}

        def _reader():
            if self._proc and self._proc.stdout:
                result_box["line"] = self._proc.stdout.readline()

        t = threading.Thread(target=_reader, daemon=True)
        t.start()
        t.join(timeout=timeout_sec)
        if t.is_alive():
            return ""
        return result_box["line"]

    def _drain_stderr(self) -> str:
        try:
            if self._proc and self._proc.stderr and self._proc.poll() is not None:
                return self._proc.stderr.read().strip()[-400:]
        except Exception:
            pass
        return ""

    @staticmethod
    def _parse_json_line(line: str) -> dict:
        try:
            return json.loads(line.strip())
        except Exception:
            return {"event": "raw", "raw": line.strip()}

    def process_video(
        self,
        input_path: str,
        output_path: str,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> dict:
        """Gửi 1 video tới worker đang chạy và chờ kết quả xóa logo."""
        self.start()

        with self._lock:
            if not self._proc or self._proc.poll() is not None:
                raise RuntimeError("Video watermark worker đã dừng đột ngột.")

            self._job_counter += 1
            job_id = self._job_counter

            payload = {
                "id": job_id,
                "input": os.path.abspath(input_path),
                "output": os.path.abspath(output_path),
                "allowLowConfidence": self.allow_low_confidence,
                "timeoutMs": self.timeout_ms,
            }
            if self.bitrate_mbps:
                payload["bitrateMbps"] = float(self.bitrate_mbps)

            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

            read_timeout = max(60.0, (self.timeout_ms / 1000.0) + 60.0)
            while True:
                line = self._read_line_with_timeout(read_timeout)
                if not line:
                    stderr_tail = self._drain_stderr()
                    self.close()
                    raise TimeoutError(
                        f"Video worker quá thời gian xử lý ({read_timeout:.0f}s). {stderr_tail}"
                    )

                msg = self._parse_json_line(line)
                event = msg.get("event")

                if event == "progress" and msg.get("id") == job_id:
                    if progress_callback:
                        progress_callback(
                            int(msg.get("percent", 0)),
                            str(msg.get("phase", "")),
                        )
                    continue

                if event == "result" and msg.get("id") == job_id:
                    if not msg.get("ok"):
                        raise RuntimeError(msg.get("error") or "Xóa logo video thất bại")
                    return msg

                if event == "fatal":
                    self.close()
                    raise RuntimeError(msg.get("error") or "Worker fatal error")

    def close(self):
        """Đóng worker Node + headless Chromium gọn gàng."""
        proc = self._proc
        self._proc = None
        if not proc:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
                proc.wait(timeout=5)
        except Exception:
            pass
        finally:
            if proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass


class AsyncVideoWatermarkQueue:
    """
    Hàng đợi bất đồng bộ cho FlowBot:
    - Nhận job ngay sau khi bot tải xong mỗi Scene_XX.mp4.
    - Xử lý xóa logo ở background thread qua 1 PersistentVideoWatermarkClient duy nhất.
    - Hỗ trợ fallback copy file gốc nếu xóa logo thất bại để không làm mất cảnh khi ghép.
    """

    def __init__(
        self,
        gwr_dir: Optional[str] = None,
        logger: Optional[Callable[[str], None]] = None,
        fallback_copy_on_error: bool = True,
        allow_low_confidence: bool = True,
        bitrate_mbps: Optional[float] = None,
    ):
        self.logger = logger
        self.fallback_copy_on_error = fallback_copy_on_error
        self._client = PersistentVideoWatermarkClient(
            gwr_dir=gwr_dir,
            logger=logger,
            allow_low_confidence=allow_low_confidence,
            bitrate_mbps=bitrate_mbps,
        )
        self._queue: asyncio.Queue = asyncio.Queue()
        self._worker_task: Optional[asyncio.Task] = None
        self.succeeded: list[str] = []
        self.failed: list[tuple[str, str]] = []

    def _log(self, msg: str):
        if self.logger:
            self.logger(msg)

    def ensure_started(self):
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(self._consumer_loop())

    async def enqueue(self, input_path: str, output_path: str, scene_name: str = ""):
        self.ensure_started()
        await self._queue.put((input_path, output_path, scene_name))
        self._log(
            f"    🧹 [HÀNG ĐỢI XÓA LOGO] Đã đưa {os.path.basename(input_path)} vào worker chạy nền."
        )

    async def _consumer_loop(self):
        while True:
            item = await self._queue.get()
            if item is None:
                self._queue.task_done()
                break

            input_path, output_path, scene_name = item
            label = scene_name or os.path.basename(input_path)
            try:
                self._log(f"    ✨ [WORKER XÓA LOGO] Đang xử lý {os.path.basename(input_path)}...")
                await asyncio.to_thread(self._client.process_video, input_path, output_path)
                self.succeeded.append(output_path)
                self._log(
                    f"    ✅ [XÓA LOGO XONG] {label} ➔ {os.path.basename(output_path)}"
                )
            except Exception as exc:
                self.failed.append((output_path, str(exc)))
                self._log(f"    ⚠️ [LỖI XÓA LOGO VIDEO] {label}: {exc}")
                if self.fallback_copy_on_error and os.path.isfile(input_path):
                    try:
                        os.makedirs(os.path.dirname(output_path), exist_ok=True)
                        shutil.copy2(input_path, output_path)
                        self._log(
                            f"    ↪️ [FALLBACK] Đã giữ bản gốc {os.path.basename(output_path)} để không thiếu cảnh khi ghép."
                        )
                    except Exception as copy_err:
                        self._log(f"    ❌ Không thể copy bản fallback: {copy_err}")
            finally:
                self._queue.task_done()

    async def wait_all(self) -> dict:
        """Chờ xử lý hết mọi video trong hàng đợi."""
        if self._worker_task is not None:
            await self._queue.join()
            await self._queue.put(None)
            await self._worker_task
            self._worker_task = None
        return {
            "succeeded": list(self.succeeded),
            "failed": list(self.failed),
        }

    async def close(self):
        """Đóng hàng đợi và tắt worker Node/Chromium."""
        try:
            if self._worker_task is not None and not self._worker_task.done():
                await self._queue.put(None)
                await self._worker_task
        except Exception:
            pass
        finally:
            self._worker_task = None
            await asyncio.to_thread(self._client.close)


def remove_videos_batch(
    video_pairs: list[tuple[str, str]],
    gwr_dir: Optional[str] = None,
    logger: Optional[Callable[[str], None]] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    fallback_copy_on_error: bool = True,
    allow_low_confidence: bool = True,
    bitrate_mbps: Optional[float] = None,
) -> dict:
    """
    Xóa logo hàng loạt cho danh sách (input_path, output_path) bằng 1 Persistent Chromium duy nhất.
    Dùng cho chức năng GUI 'Xóa logo & Ghép lại'.
    """
    client = PersistentVideoWatermarkClient(
        gwr_dir=gwr_dir,
        logger=logger,
        allow_low_confidence=allow_low_confidence,
        bitrate_mbps=bitrate_mbps,
    )
    succeeded = []
    failed = []
    total = len(video_pairs)

    try:
        client.start()
        for idx, (inp, outp) in enumerate(video_pairs, start=1):
            name = os.path.basename(inp)
            if progress_callback:
                progress_callback(idx, total, name)
            try:
                client.process_video(inp, outp)
                succeeded.append(outp)
                if logger:
                    logger(f"   ✅ [{idx}/{total}] Đã xóa logo: {name}")
            except Exception as exc:
                failed.append((outp, str(exc)))
                if logger:
                    logger(f"   ⚠️ [{idx}/{total}] Lỗi xóa logo {name}: {exc}")
                if fallback_copy_on_error and os.path.isfile(inp) and os.path.normcase(os.path.abspath(inp)) != os.path.normcase(os.path.abspath(outp)):
                    try:
                        os.makedirs(os.path.dirname(outp), exist_ok=True)
                        shutil.copy2(inp, outp)
                    except Exception:
                        pass
    finally:
        client.close()

    return {"succeeded": succeeded, "failed": failed}

