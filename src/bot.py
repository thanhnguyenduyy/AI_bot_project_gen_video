"""
bot.py — Toàn bộ logic Playwright automation cho Google Flow.
Bao gồm: mở trình duyệt, cấu hình settings, nhập prompt, chờ render.
"""
import os
import sys
import re
import time
import asyncio
import shutil
import subprocess

# Đảm bảo import từ src luôn hoạt động dù chạy file trực tiếp
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pandas as pd
# pyrefly: ignore [missing-import]
from playwright.async_api import async_playwright, Error as PlaywrightError

from src.config import (
    GOOGLE_FLOW_URL,
    DIR_BOT_PROFILES,
    DEFAULT_PROFILE_NAME,
    DEFAULT_ASPECT_RATIO,
    SELECTOR_EDITOR,
    SELECTOR_CLEAR_BTN,
    SELECTOR_GENERATE_BTN,
    SELECTOR_SETTINGS_TRIGGER,
    SELECTOR_SETTINGS_POPUP,
    PAGE_DEFAULT_TIMEOUT,
    IMAGE_RENDER_TIMEOUT,
    VIDEO_RENDER_TIMEOUT,
    EDITOR_WAIT_TIMEOUT,
    CHROME_WINDOW_WIDTH,
    CHROME_WINDOW_HEIGHT,
    patch_chrome_profile_window,
    get_project_dirs,
    get_project_logo_path,
    get_gwr_dir,
    normalize_path,
)
from src.captions import save_caption_from_content
from src.watermark_remover import (
    AsyncVideoWatermarkQueue,
    check_gwr_installation,
    remove_image_watermark,
)


# ============================================================
# CUSTOM EXCEPTIONS
# ============================================================

class OutOfCreditsError(Exception):
    """
    Raise khi phát hiện tài khoản hết tín dụng Google Flow.
    Chứa thông tin CSV đang dở dang để GUI có thể resume sau khi đổi profile.
    """
    def __init__(self, message="Tài khoản hết tín dụng!", current_csv=None):
        super().__init__(message)
        self.current_csv = current_csv  # Đường dẫn file CSV đang xử lý


class BrowserClosedError(Exception):
    """
    Raise khi phát hiện browser bị đóng đột ngột trong lúc bot đang chạy.
    Chứa danh sách CSV còn lại (chưa xử lý) để GUI có thể hỏi user
    có muốn khởi động lại trình duyệt và tiếp tục không.
    """
    def __init__(self, message="Trình duyệt đã bị đóng đột ngột!", remaining_csv=None):
        super().__init__(message)
        self.remaining_csv = remaining_csv or []  # CSV chưa kịp xử lý


class ProfileInUseError(Exception):
    """Raise khi Chrome profile đang bị khóa bởi một cửa sổ Chrome khác đang mở."""

    def __init__(self, profile_name="", profile_dir="", message=""):
        msg = message or (
            f"Tài khoản Chrome '{profile_name}' đang được mở ở cửa sổ khác."
        )
        super().__init__(msg)
        self.profile_name = profile_name
        self.profile_dir = profile_dir


def close_chrome_for_profile(profile_dir: str, wait_sec: float = 1.0) -> int:
    """
    Đóng các tiến trình Chrome đang dùng đúng thư mục `profile_dir` trên Windows.
    Chỉ khớp chính xác đường dẫn `--user-data-dir`, không đụng Chrome cá nhân.
    """
    if not profile_dir or os.name != "nt":
        return 0

    abs_dir = os.path.abspath(profile_dir)
    ps_escaped = abs_dir.replace("'", "''")
    ps_script = (
        f"$target = '{ps_escaped}'; "
        "$procs = Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" "
        "| Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($target, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 }; "
        "$count = 0; "
        "foreach ($p in $procs) { "
        "  try { Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop; $count++ } catch {} "
        "}; "
        "Write-Output $count"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        closed = int((res.stdout or "0").strip().splitlines()[-1])
        if closed > 0 and wait_sec > 0:
            time.sleep(wait_sec)
        return closed
    except Exception:
        return 0


class FlowBot:
    """Quản lý toàn bộ automation Playwright cho Google Flow."""

    def __init__(
        self,
        log_func,
        profile_name="",
        project_name="",
        aspect_ratio="",
        stop_checker=None,
        progress_callback=None,
        render_mode="Video",
        image_model="Nano Banana Pro",
        video_model="Omni 1.1 Flash",
        image_ratio="9:16",
        video_ratio="9:16",
        auto_remove_watermark=True,
        gwr_dir=None,
        auto_stitch=True,
        auto_overlay_logo=True,
        logo_path=None,
    ):
        """
        Args:
            log_func: Hàm callback để ghi log ra GUI (self.log từ App).
            profile_name: Tên profile Chrome (thư mục trong bot_profiles/).
            project_name: Tên dự án cần mở trên Google Flow.
            aspect_ratio: Tỉ lệ khung hình mặc định ("9:16", "16:9", "1:1", "4:3", "3:4").
            stop_checker: Hàm callback kiểm tra yêu cầu dừng bot.
            progress_callback: Hàm callback cập nhật tiến độ (file_idx, total_files, scene_idx, total_scenes, msg).
            render_mode: "Video" hoặc "Hình ảnh".
            image_model: Model sinh ảnh ("Nano Banana Pro", "Nano Banana 2 Lite", "Nano Banana 2.1").
            video_model: Model sinh video ("Omni 1.1 Flash", "Veo 3.1 - Lite", ...).
            image_ratio: Tỉ lệ ảnh Keyframe / Bài viết.
            video_ratio: Tỉ lệ Video.
            auto_remove_watermark: Tự động xóa logo Gemini (ảnh + video) qua tool cục bộ.
            gwr_dir: Đường dẫn thư mục gemini-watermark-remover-main (None = lấy từ config/.env).
            auto_stitch: Tự động ghép các Scene thành video _FULL.mp4 khi hoàn tất tập phim.
            auto_overlay_logo: Tự động gắn logo Page vào video _FULL.mp4 sau khi ghép.
            logo_path: Đường dẫn file logo Page (None = tự tìm trong projects/{Slug}/0_brand/).
        """
        self.log = log_func
        self.profile_name = profile_name.strip() or DEFAULT_PROFILE_NAME
        self.project_name = project_name.strip()
        self.aspect_ratio = aspect_ratio.strip() if aspect_ratio.strip() in ["9:16", "16:9", "1:1", "4:3", "3:4"] else DEFAULT_ASPECT_RATIO
        self.image_ratio = image_ratio.strip() if image_ratio.strip() in ["9:16", "16:9", "1:1", "4:3", "3:4"] else self.aspect_ratio
        self.video_ratio = video_ratio.strip() if video_ratio.strip() in ["9:16", "16:9"] else (self.aspect_ratio if self.aspect_ratio in ["9:16", "16:9"] else "9:16")
        self.image_model = image_model.strip() if image_model.strip() else "Nano Banana Pro"
        self.video_model = video_model.strip() if video_model.strip() else "Omni 1.1 Flash"
        self.stop_checker = stop_checker
        self.progress_callback = progress_callback
        self.render_mode = render_mode
        self.auto_remove_watermark = bool(auto_remove_watermark)
        self.gwr_dir = gwr_dir or get_gwr_dir()
        self.auto_stitch = bool(auto_stitch)
        self.auto_overlay_logo = bool(auto_overlay_logo)
        self.logo_path = logo_path
        self._video_cleaner = None
        self._last_policy_error = None
        self.browser = None
        self.page = None

    # ========================================================
    # CÁC HÀM TRỢ GIÚP NỘI BỘ
    # ========================================================

    def _is_browser_gone_error(self, err=None) -> bool:
        """Kiểm tra lỗi hoặc trạng thái cho thấy trình duyệt/tab Chrome đã bị đóng."""
        if err is not None:
            err_str = str(err).lower()
            if any(
                kw in err_str
                for kw in (
                    "target closed",
                    "browser has been closed",
                    "target page, context or browser has been closed",
                    "connection closed",
                    "browser closed",
                    "page closed",
                    "context closed",
                )
            ):
                return True
        try:
            return bool(
                (self.browser is not None and not self.browser.pages)
                or (self.page is not None and self.page.is_closed())
            )
        except Exception:
            return True

    @staticmethod
    def _save_csv_with_retry(df, path, max_retries=4, retry_delay=2.0):
        """
        Ghi DataFrame ra file CSV với cơ chế thử lại khi bị khóa (ví dụ: Excel đang mở file).
        Thử lại tối đa `max_retries` lần, mỗi lần cách nhau `retry_delay` giây.

        Raises:
            PermissionError: Nếu sau tất cả lần thử vẫn không ghi được.
        """
        import time as _time
        last_err = None
        for attempt in range(1, max_retries + 1):
            try:
                df.to_csv(path, index=False, encoding='utf-8-sig')
                return  # Thành công
            except PermissionError as e:
                last_err = e
                if attempt < max_retries:
                    _time.sleep(retry_delay)
            except Exception as e:
                raise  # Lỗi khác (không phải lock) — raise ngay
        raise PermissionError(
            f"Không thể ghi CSV sau {max_retries} lần thử (file có thể đang mở trong Excel): {path}"
        ) from last_err

    @staticmethod
    def _get_episode_output_dir(csv_filename, dirs, render_mode="Video"):
        """Return the output folder named exactly after the processed CSV stem."""
        norm_name = str(csv_filename).replace('\\', '/').lower()
        is_img = ("hình ảnh" in str(render_mode).lower()) or ("/images_" in norm_name) or ("/image" in norm_name)
        key = "output_images" if is_img else "output_videos"
        output_root = dirs.get(key, dirs.get("output_videos", ""))
        if not output_root:
            return ""
        episode_name = os.path.splitext(os.path.basename(csv_filename))[0]
        return normalize_path(os.path.join(output_root, episode_name))

    async def _dismiss_overlays(self, max_presses=3):
        """Đóng các backdrop/popover đang che màn hình (nếu có)."""
        page = self.page
        try:
            for _ in range(max_presses):
                if await page.locator(".cdk-overlay-backdrop").count() == 0:
                    break
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(200)
        except Exception:
            pass

    async def _focus_editor(self):
        """Đưa con trỏ vào ô nhập prompt (.ProseMirror), tự dọn backdrop nếu bị che."""
        page = self.page
        await self._dismiss_overlays()
        try:
            await page.locator(SELECTOR_EDITOR).first.click(timeout=5000)
        except Exception:
            await self._dismiss_overlays(max_presses=4)
            try:
                await page.locator(SELECTOR_EDITOR).first.click(timeout=5000)
            except Exception:
                await page.evaluate("""(sel) => {
                    const el = document.querySelector(sel);
                    if (el) { el.focus(); el.click(); }
                }""", SELECTOR_EDITOR)

    async def _open_settings_popup(self):
        """Mở popup cài đặt prompt box nếu chưa hiển thị."""
        page = self.page
        popup = page.locator(SELECTOR_SETTINGS_POPUP)
        if await popup.is_visible():
            return

        # Dọn sạch các backdrop hoặc menu còn sót trước khi mở settings
        await self._dismiss_overlays(max_presses=2)

        self.log("    👉 Click nút cài đặt (.settings-trigger-button)...")
        trigger = page.locator(SELECTOR_SETTINGS_TRIGGER).first
        try:
            if await trigger.is_visible(timeout=3000):
                await trigger.click(timeout=4000)
                await page.wait_for_timeout(600)
        except Exception:
            pass

        # Fallback: JS click trực tiếp nếu Playwright click không hiệu quả hoặc bị backdrop chặn
        if not await popup.is_visible():
            await page.evaluate("""() => {
                const b = document.querySelector('button.settings-trigger-button') || 
                          document.querySelector('.settings-summary') || 
                          document.querySelector("button[aria-label='Điều kiện kích hoạt cài đặt']");
                if (b) b.click();
            }""")
            await page.wait_for_timeout(800)

    async def _close_settings_popup(self):
        """Đóng popup settings bằng phím Escape."""
        await self.page.keyboard.press("Escape")
        await self.page.wait_for_timeout(800)

    async def _clear_prompt_editor(self):
        """Xóa nội dung trong ô nhập prompt."""
        page = self.page
        await self._dismiss_overlays()
        clear_btn = page.locator(SELECTOR_CLEAR_BTN)
        if await clear_btn.is_visible():
            await clear_btn.click()
            await page.wait_for_timeout(300)
        else:
            await self._focus_editor()
            await page.keyboard.press("Control+A")
            await page.keyboard.press("Backspace")
            await page.wait_for_timeout(200)

    async def _check_out_of_credits(self):
        """
        Kiểm tra tình trạng hết tín dụng bằng selector không phụ thuộc ngôn ngữ.
        Bao gồm:
        1. Nút cảnh báo prompt-warning-button chứa ảnh flow_alert_sphere.svg
        2. Text cảnh báo hết tín dụng / out of credits trên thanh công cụ
        3. Các banner hoặc dialog thông báo hết credits
        Returns True nếu phát hiện hết credits.
        """
        try:
            result = await self.page.evaluate("""
                () => {
                    // 1. Kiểm tra button cảnh báo credits cạnh ô prompt
                    const warnBtn = document.querySelector('button.prompt-warning-button');
                    if (warnBtn) {
                        const alertImg = warnBtn.querySelector('img[src*="flow_alert_sphere.svg"]');
                        if (alertImg) return true;
                        const txt = (warnBtn.innerText || warnBtn.getAttribute('aria-label') || '').toLowerCase();
                        if (txt.includes('tín dụng') || txt.includes('credit') || txt.includes('hết')) return true;
                    }

                    // 2. Kiểm tra các badge / class cảnh báo hết tín dụng
                    const warningElements = document.querySelectorAll(
                        '.prompt-warning, .out-of-credits, [aria-label*="hết tín dụng" i], [aria-label*="out of credits" i]'
                    );
                    if (warningElements.length > 0) return true;

                    // 3. Nút Generate bị disabled kèm icon cảnh báo
                    const genBtn = document.querySelector('button.generate-icon-button, button.send-button');
                    if (genBtn && genBtn.disabled) {
                        const parent = genBtn.closest('.prompt-box-container') || document.body;
                        const alertInPrompt = parent.querySelector('img[src*="flow_alert_sphere.svg"]');
                        if (alertInPrompt) return true;
                    }

                    return false;
                }
            """)
            return bool(result)
        except Exception:
            return False

    async def _trigger_generate(self):
        """Bấm nút Generate (Tạo ảnh/video)."""
        page = self.page
        send_btn = page.locator(
            f"{SELECTOR_GENERATE_BTN}, button[aria-label*='Tạo'], button[aria-label*='Generate']"
        ).last
        if await send_btn.is_visible() and await send_btn.is_enabled():
            await send_btn.click()
        else:
            await page.keyboard.press("Control+Enter")

    async def _check_policy_violation(self):
        """
        Kiểm tra xem có thẻ lỗi vi phạm chính sách (error-tile) đang hiển thị không.
        Nếu có: lấy thông điệp lỗi, bấm nút 'Xoá' thẻ lỗi để dọn dẹp canvas, và return error text.
        """
        page = self.page
        try:
            error_tile = page.locator("div.error-tile, .error-message").first
            if await error_tile.is_visible():
                error_msg = ""
                msg_el = error_tile.locator(".error-message-text, .error-message, .error-title").first
                if await msg_el.is_visible():
                    error_msg = (await msg_el.inner_text()).strip().replace("\n", " ")

                # Tự động bấm nút Xoá để dọn sạch canvas, tránh ảnh hưởng scene sau
                del_btn = error_tile.locator(
                    "button[aria-label*='Xoá'], button[aria-label*='Delete'], button:has(mat-icon:has-text('delete_forever'))"
                ).first
                if await del_btn.is_visible(timeout=1500):
                    await del_btn.click()
                    await page.wait_for_timeout(500)

                return error_msg or "Vi phạm chính sách nội dung Google Flow"
        except Exception:
            pass
        return None

    # ========================================================
    # SMART WAIT: Theo dõi loading % xuất hiện rồi biến mất
    # ========================================================

    async def _check_has_loading_percentage(self):
        """Kiểm tra xem có thẻ loading % nào đang hiển thị không."""
        try:
            result = await self.page.evaluate("""
                () => {
                    const allEls = document.querySelectorAll('div, span, p');
                    const found = [];
                    for (const el of allEls) {
                        const t = (el.textContent || '').trim();
                        if (/^\\d{1,3}%$/.test(t)) {
                            found.push(t);
                        }
                    }
                    return found;
                }
            """)
            return result if result else []
        except Exception:
            return []

    async def _wait_for_image_render(self, timeout_sec=IMAGE_RENDER_TIMEOUT):
        """Chờ AI tạo ảnh xong bằng cách theo dõi loading % và bắt lỗi chính sách."""
        self.log("    ⏳ Đang theo dõi tiến trình AI tạo ảnh (Smart Wait)...")
        self._last_policy_error = None
        start_time = asyncio.get_running_loop().time()
        last_logged_status = ""
        seen_loading = False

        await self.page.wait_for_timeout(3000)

        while asyncio.get_running_loop().time() - start_time < timeout_sec:
            elapsed = int(asyncio.get_running_loop().time() - start_time)

            # Kiểm tra lỗi vi phạm chính sách tức thì (Zero wait)
            policy_err = await self._check_policy_violation()
            if policy_err:
                self._last_policy_error = policy_err
                self.log(f"    🚫 [VI PHẠM CHÍNH SÁCH] Tạo ảnh không thành công: '{policy_err}'")
                return False

            percent_list = await self._check_has_loading_percentage()

            if percent_list:
                seen_loading = True
                status_str = f"Tiến độ render ảnh: {percent_list[0]}"
                if status_str != last_logged_status:
                    self.log(f"    ⏳ {status_str}...")
                    last_logged_status = status_str
            else:
                if seen_loading:
                    self.log(f"    ✅ Render ảnh hoàn tất! ({elapsed}s)")
                    await self.page.wait_for_timeout(2500)
                    return True
                elif elapsed > 30:
                    self.log(f"    ✅ Không phát hiện loading (có thể đã xong sớm). ({elapsed}s)")
                    await self.page.wait_for_timeout(2000)
                    return True

            await asyncio.sleep(2)

        self.log(f"    ⚠️ Hết thời gian chờ {timeout_sec}s. Tiếp tục...")
        return False

    async def _wait_for_video_render(self, timeout_sec=VIDEO_RENDER_TIMEOUT):
        """Chờ AI tạo video xong bằng cách theo dõi loading % và bắt lỗi chính sách."""
        self.log("    ⏳ Đang theo dõi tiến trình AI tạo Video (Smart Wait)...")
        self._last_policy_error = None
        start_time = asyncio.get_running_loop().time()
        last_logged_status = ""
        seen_loading = False

        await self.page.wait_for_timeout(5000)

        while asyncio.get_running_loop().time() - start_time < timeout_sec:
            elapsed = int(asyncio.get_running_loop().time() - start_time)

            # Kiểm tra lỗi vi phạm chính sách tức thì (Zero wait)
            policy_err = await self._check_policy_violation()
            if policy_err:
                self._last_policy_error = policy_err
                self.log(f"    🚫 [VI PHẠM CHÍNH SÁCH] Tạo Video không thành công: '{policy_err}'")
                return False

            percent_list = await self._check_has_loading_percentage()

            if percent_list:
                seen_loading = True
                status_str = f"Tiến độ render video: {percent_list[0]}"
                if status_str != last_logged_status:
                    self.log(f"    ⏳ {status_str}...")
                    last_logged_status = status_str
            else:
                if seen_loading:
                    self.log(f"    ✅ Render Video hoàn tất! ({elapsed}s)")
                    await self.page.wait_for_timeout(3000)
                    return True

            await asyncio.sleep(3)

        self.log(f"    ❌ Hết thời gian chờ {timeout_sec}s mà chưa xác nhận render hoàn tất.")
        return False

    # ========================================================
    # CẤU HÌNH SETTINGS (ẢNH / VIDEO)
    # ========================================================

    async def configure_image_settings(self):
        """Cấu hình chế độ Hình ảnh (tỷ lệ, model dòng Nano Banana, x1)."""
        page = self.page
        ratio = self.image_ratio or self.aspect_ratio
        target_model = self.image_model or "Nano Banana Pro"
        try:
            self.log(f"⚙️ BƯỚC 1: Cấu hình chế độ Hình ảnh ({ratio}, {target_model}, x1)...")
            await self._open_settings_popup()
            await page.wait_for_timeout(300)

            # 1. Chọn Hình ảnh
            btn_img = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(r"Hình ảnh", re.I)).first
            if await btn_img.is_visible(timeout=2000):
                self.log("    👉 Chọn chế độ: 'Hình ảnh'")
                await btn_img.click()
                await page.wait_for_timeout(400)

            # 2. Tỷ lệ (16:9, 9:16, 1:1, ...)
            btn_ratio = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(rf"{re.escape(ratio)}", re.I)).first
            if await btn_ratio.is_visible(timeout=2000):
                self.log(f"    👉 Chọn tỷ lệ: '{ratio}'")
                await btn_ratio.click()
                await page.wait_for_timeout(300)
            else:
                self.log(f"    ⚠️ Không tìm thấy nút tỷ lệ '{ratio}', giữ mặc định.")

            # 3. Model: Nano Banana Pro / Lite / 2.1
            model_btn = page.locator(
                "flow-prompt-box-settings button[aria-label='Chọn nhóm mô hình']"
            ).first
            if await model_btn.is_visible(timeout=2000):
                curr_text = await model_btn.inner_text()
                if target_model not in curr_text:
                    self.log(f"    👉 Model hiện tại là '{curr_text.strip()}', đang đổi sang '🍌 {target_model}'...")
                    await model_btn.click()
                    await page.wait_for_timeout(600)
                    banana_opt = page.locator(
                        "button.mat-mdc-menu-item, [role='menuitem'], .flow-internal-menu-item"
                    ).filter(has_text=re.compile(rf"{re.escape(target_model)}", re.I)).first
                    if await banana_opt.is_visible(timeout=2000):
                        await banana_opt.click()
                        await page.wait_for_timeout(400)
                    else:
                        await page.keyboard.press("Escape")
                else:
                    self.log(f"    👉 Model đã là '🍌 {target_model}' chuẩn xác.")

            # 4. Số lượng x1
            btn_x1 = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(r"x1", re.I)).first
            if await btn_x1.is_visible(timeout=2000):
                self.log("    👉 Chọn số lượng: 'x1'")
                await btn_x1.click()
                await page.wait_for_timeout(300)

            await self._close_settings_popup()
            self.log(f"✅ BƯỚC 1 HOÀN TẤT: Đã chọn xong chế độ Hình ảnh ({ratio}, {target_model}, x1)!")
        except Exception as e:
            self.log(f"    ⚠️ Lỗi khi chỉnh cài đặt Ảnh: {e}")
            await self._close_settings_popup()

    async def configure_video_settings(self, duration_val=8):
        """Cấu hình chế độ Video (tỷ lệ 9:16 hoặc 16:9, model video, 720p, duration, x1)."""
        page = self.page
        ratio = self.video_ratio or self.aspect_ratio
        target_vid_model = self.video_model or "Omni 1.1 Flash"
        try:
            try:
                val = float(duration_val)
            except Exception:
                val = 8

            if val <= 6:
                dur_label = "6 giây"
            elif val <= 8:
                dur_label = "8 giây"
            else:
                dur_label = "10 giây"

            self.log(f"⚙️ Cấu hình: Chế độ Video ({ratio}, {target_vid_model}, 720p, {dur_label}, x1)...")
            await self._open_settings_popup()
            await page.wait_for_timeout(400)

            # 1. Chọn Video
            btn_vid = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(r"Video", re.I)).first
            if await btn_vid.is_visible(timeout=3000):
                self.log("    👉 Chọn chế độ: 'Video'")
                await btn_vid.click()
                await page.wait_for_timeout(500)

            # 2. Tỷ lệ (9:16 hoặc 16:9)
            btn_ratio = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(rf"{re.escape(ratio)}", re.I)).first
            if await btn_ratio.is_visible(timeout=2000):
                self.log(f"    👉 Chọn tỷ lệ: '{ratio}'")
                await btn_ratio.click()
                await page.wait_for_timeout(300)
            else:
                self.log(f"    ⚠️ Không tìm thấy nút tỷ lệ '{ratio}', giữ mặc định.")

            # 3. Model: Omni / Veo
            model_btn = page.locator(
                "flow-prompt-box-settings button[aria-label='Chọn nhóm mô hình']"
            ).first
            if await model_btn.is_visible(timeout=2000):
                curr_text = await model_btn.inner_text()
                if target_vid_model not in curr_text:
                    self.log(f"    👉 Đang chọn Model '{target_vid_model}'...")
                    await model_btn.click()
                    await page.wait_for_timeout(500)
                    vid_opt = page.locator(
                        "button.mat-mdc-menu-item, [role='menuitem'], .flow-internal-menu-item"
                    ).filter(has_text=re.compile(rf"{re.escape(target_vid_model)}", re.I)).first
                    if await vid_opt.is_visible(timeout=2000):
                        await vid_opt.click()
                        await page.wait_for_timeout(400)
                    else:
                        await page.keyboard.press("Escape")

            # 4. Độ phân giải 720p
            btn_720 = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(r"720p", re.I)).first
            if await btn_720.is_visible(timeout=2000):
                self.log("    👉 Chọn độ phân giải: '720p'")
                await btn_720.click()
                await page.wait_for_timeout(300)

            # 5. Thời lượng video
            btn_dur = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(rf"{dur_label}", re.I)).first
            if await btn_dur.is_visible(timeout=2000):
                self.log(f"    👉 Chọn thời lượng: '{dur_label}'")
                await btn_dur.click()
                await page.wait_for_timeout(300)
            else:
                btn_dur_def = page.locator(
                    "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
                ).filter(has_text=re.compile(r"6 giây|8 giây|10 giây", re.I)).first
                if await btn_dur_def.is_visible(timeout=2000):
                    await btn_dur_def.click()

            # 6. Số lượng x1
            btn_x1 = page.locator(
                "flow-prompt-box-settings .toggle-text, flow-prompt-box-settings mat-button-toggle"
            ).filter(has_text=re.compile(r"x1", re.I)).first
            if await btn_x1.is_visible(timeout=2000):
                self.log("    👉 Chọn số lượng: 'x1'")
                await btn_x1.click()
                await page.wait_for_timeout(300)

            await self._close_settings_popup()
            self.log(f"✅ Đã cấu hình xong định dạng Video ({ratio}, 720p, {dur_label}, x1)!")
        except Exception as e:
            self.log(f"    ⚠️ Lỗi khi chỉnh cài đặt Video: {e}")
            await self._close_settings_popup()

    # ========================================================
    # XỬ LÝ TỪNG SCENE: TẠO ẢNH + TẠO VIDEO
    # ========================================================

    async def _process_keyframe(self, scene_name, chars, kf_prompt, target_image_path=None):
        """Tạo ảnh Keyframe cho 1 Scene (và tải về máy nếu có target_image_path)."""
        page = self.page
        self.log(f"🖼️ [1/2] Đang tạo Ảnh Keyframe cho {scene_name}...")

        # 1. Cấu hình định dạng Ảnh
        await self.configure_image_settings()

        # 2. Làm sạch ô nhập prompt
        await self._clear_prompt_editor()

        # 3. Focus vào ô nhập prompt
        await self._focus_editor()
        await page.wait_for_timeout(300)

        # 4. Gắn Tag Nhân vật (Khớp chính xác nhân vật đơn lẻ, tránh chèn nhầm Thẻ Ảnh/Tổ hợp)
        for char_name in chars:
            c_name = char_name.strip()
            if not c_name:
                continue

            self.log(f"    🏷️ Gắn tag nhân vật: @{c_name}")
            await page.type(SELECTOR_EDITOR, f"@{c_name}")
            await page.wait_for_timeout(1000)

            clicked_opt = False
            try:
                options = page.locator(
                    ".cdk-overlay-pane [role='option'], .cdk-overlay-pane [role='menuitem'], "
                    ".mention-item, flow-mention-option, mat-option, button.asset-item"
                )
                count = await options.count()

                candidates = []
                for i in range(count):
                    opt = options.nth(i)
                    if await opt.is_visible():
                        raw_txt = await opt.inner_text()
                        lines = [line.strip() for line in raw_txt.splitlines() if line.strip()]
                        if not lines:
                            continue

                        title = lines[0]
                        full_txt = " ".join(lines).lower()
                        title_clean = title.lower()
                        target_clean = c_name.lower()

                        score = 0

                        # 1. Điểm khớp tên
                        if title_clean == target_clean:
                            score += 100  # Trùng khớp tuyệt đối
                        elif re.search(rf"\b{re.escape(target_clean)}\b", title_clean):
                            score += 30   # Chứa từ nguyên vẹn
                            score -= abs(len(title_clean) - len(target_clean)) * 2
                        else:
                            continue

                        # 2. Điểm phân loại thẻ
                        if any(kw in full_txt for kw in ["nhân vật", "character", "tác nhân", "actor"]):
                            score += 50
                        if any(kw in full_txt for kw in ["hình ảnh", "image", "asset", "video"]):
                            score -= 60

                        # 3. Phạt nặng nếu chứa tên nhân vật khác (thẻ tổ hợp như 'Tỏi Tí Đen...')
                        other_chars = [c.strip().lower() for c in chars if c.strip().lower() != target_clean]
                        for oc in other_chars:
                            if oc and oc in title_clean:
                                score -= 40

                        candidates.append((score, opt, title))

                if candidates:
                    candidates.sort(key=lambda x: x[0], reverse=True)
                    best_score, best_opt, best_title = candidates[0]

                    if best_score > 0:
                        self.log(f"    🎯 Bấm chọn nhân vật chính xác: '{best_title}' (Score: {best_score})")
                        await best_opt.click(timeout=5000)
                        clicked_opt = True
                    else:
                        self.log(f"    ⚠️ Gợi ý '{best_title}' không phải nhân vật đơn lẻ (Score: {best_score}) -> Bỏ qua tag.")
                        await page.keyboard.press("Escape")
            except Exception as e:
                if self._is_browser_gone_error(e):
                    raise BrowserClosedError("Trình duyệt Chrome đã bị đóng trong lúc gắn tag nhân vật!")
                self.log(f"    ⚠️ Lỗi khi tìm tag nhân vật {c_name}: {e}")

            if not clicked_opt:
                # Nếu không tìm thấy nhân vật phù hợp, nhấn Escape đóng gợi ý
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(200)

            await page.wait_for_timeout(300)
            await page.keyboard.type(" ")
            await page.wait_for_timeout(300)

        # 5. Nhập Keyframe Prompt
        self.log("    ✍️ Đang nhập nội dung Prompt Keyframe...")
        await self._focus_editor()
        await page.wait_for_timeout(200)
        await page.keyboard.insert_text(f" {kf_prompt}")
        await page.wait_for_timeout(500)

        # Chụp danh sách ảnh hiện có trước khi tạo (để phát hiện chính xác ảnh mới)
        existing_keys = []
        if target_image_path:
            existing_keys = await self._get_existing_image_keys()

        # Kiểm tra hết tín dụng TRƯỚC khi bấm Generate tạo ảnh
        if await self._check_out_of_credits():
            self.log(f"    ❌ PHÁT HIỆN: Tài khoản đã HẾT TÍN DỤNG trước khi tạo ảnh cho {scene_name}!")
            raise OutOfCreditsError(
                message=f"Hết tín dụng trước khi tạo ảnh cho {scene_name}!"
            )

        # 6. Bấm Generate Tạo ảnh
        await self._check_policy_violation()
        self.log("    🚀 Bấm nút Generate (Tạo ảnh)...")
        await self._trigger_generate()

        # 7. Smart Wait: Chờ loading % biến mất = ảnh xong
        render_ok = await self._wait_for_image_render()

        if not render_ok:
            return "POLICY_VIOLATION" if self._last_policy_error else "FAILED"

        if target_image_path:
            new_tile = await self._find_new_image_tile(existing_keys, max_wait_sec=25)
            if not new_tile:
                self.log(f"    ⚠️ [LỖI TẢI] Không định vị được thẻ Ảnh mới trên web: {scene_name}.")
                return "DOWNLOAD_FAILED"

            download_ok = await self._download_image_with_retry(
                new_tile, target_image_path, scene_name, max_retries=3
            )
            return "SUCCESS" if download_ok else "DOWNLOAD_FAILED"

        return "SUCCESS"

    async def _get_existing_image_keys(self):
        """
        Chụp danh sách Key nhận diện của tất cả thẻ ảnh hiện có trước khi bấm Generate.
        Áp dụng data-media-id và /asb/ url.
        """
        try:
            return await self.page.evaluate("""() => {
                const imgs = [...document.querySelectorAll('img[data-media-id], img.image, flow-image-tile img, flow-media-tile img')];
                const keys = new Set();
                for (const img of imgs) {
                    const mediaId = img.getAttribute('data-media-id');
                    if (mediaId) {
                        keys.add(`media:${mediaId}`);
                        continue;
                    }
                    const src = img.getAttribute('src') || '';
                    if (!src) continue;
                    try {
                        const url = new URL(src, location.href);
                        const match = url.pathname.match(/\\/asb\\/([^/=]+)/);
                        if (match) {
                            keys.add(`asb:${match[1]}`);
                        } else {
                            keys.add(src.split('?')[0]);
                        }
                    } catch (e) {
                        keys.add(src.split('?')[0]);
                    }
                }
                return Array.from(keys);
            }""")
        except Exception as e:
            self.log(f"    ⚠️ Không chụp được danh sách key ảnh cũ: {e}")
            return []

    async def _find_new_image_tile(self, existing_keys, max_wait_sec=25):
        """
        Tìm thẻ ảnh mới xuất hiện sau khi tạo ảnh xong.
        Phát hiện dựa trên data-media-id hoặc asb URL chưa có trong snapshot `existing_keys`.
        """
        page = self.page
        existing_set = set(existing_keys or [])
        start_time = asyncio.get_running_loop().time()

        while asyncio.get_running_loop().time() - start_time < max_wait_sec:
            tile_locators = page.locator(
                "flow-image-tile, flow-media-tile, flow-grid-tile-container:has(img.image), "
                "flow-grid-tile-container:has(img[data-media-id]), .flow-tile:has(img)"
            )
            count = await tile_locators.count()

            if count == 0:
                tile_locators = page.locator("img[data-media-id], img.image")
                count = await tile_locators.count()

            for i in range(count):
                tile = tile_locators.nth(i)
                try:
                    info = await tile.evaluate("""el => {
                        const img = el.tagName.toLowerCase() === 'img' ? el : (
                            el.querySelector('img[data-media-id]') ||
                            el.querySelector('img.image') ||
                            el.querySelector('img')
                        );
                        if (!img) return null;
                        const mediaId = img.getAttribute('data-media-id');
                        if (mediaId) return { key: `media:${mediaId}` };
                        const src = img.getAttribute('src') || '';
                        if (!src) return null;
                        try {
                            const url = new URL(src, location.href);
                            const match = url.pathname.match(/\\/asb\\/([^/=]+)/);
                            if (match) return { key: `asb:${match[1]}` };
                            return { key: src.split('?')[0] };
                        } catch (e) {
                            return { key: src.split('?')[0] };
                        }
                    }""")
                    if info and info.get("key"):
                        tile_key = info["key"]
                        if tile_key not in existing_set:
                            self.log(f"    🎯 Phát hiện Ảnh MỚI: tile #{i + 1} (Key: {tile_key})")
                            return tile
                except Exception:
                    continue

            elapsed = asyncio.get_running_loop().time() - start_time
            if elapsed > 5 and count > len(existing_set):
                self.log(f"    👉 Nhận diện Ảnh mới ở vị trí đầu tiên (tile #1 / tổng {count} tiles)...")
                return tile_locators.first

            await asyncio.sleep(2)

        # Fallback cuối cùng
        tile_locators = page.locator("flow-image-tile, flow-media-tile, flow-grid-tile-container:has(img), img[data-media-id], img.image")
        if await tile_locators.count() > 0:
            self.log("    ⚠️ Không lọc được key ảnh mới tuyệt đối, sử dụng thẻ ảnh đầu tiên.")
            return tile_locators.first

        return None

    async def _get_existing_video_keys(self):
        """
        Chụp danh sách Key nhận diện của tất cả video tile hiện có trước khi bấm Generate.
        Áp dụng tri thức:
        - Thumbnail storage: image:<uuid>
        - Flow resource: asb:<id>
        - Video src/currentSrc
        """
        try:
            return await self.page.evaluate("""() => {
                const tiles = [...document.querySelectorAll('flow-video-tile')];
                const keys = new Set();
                for (const tile of tiles) {
                    const video = tile.querySelector('video');
                    const videoSrc = video?.getAttribute('src') || video?.currentSrc || '';
                    const thumbnail = tile.querySelector('img.thumbnail') || tile.querySelector('img');
                    const thumbnailSrc = thumbnail?.getAttribute('src') || '';
                    const src = videoSrc || thumbnailSrc;
                    if (!src) continue;

                    let key = '';
                    try {
                        const url = new URL(src, location.href);
                        if (url.hostname === 'storage.googleapis.com') {
                            const match = url.pathname.match(/\\/image\\/([^/]+)/);
                            key = match ? `image:${match[1]}` : url.pathname;
                        } else {
                            const match = url.pathname.match(/\\/asb\\/([^/]+)/);
                            key = match ? `asb:${match[1].split('=')[0]}` : `${url.origin}${url.pathname}`;
                        }
                    } catch (e) {
                        key = src.split('?')[0];
                    }
                    if (key) keys.add(key);
                }
                return Array.from(keys);
            }""")
        except Exception as e:
            self.log(f"    ⚠️ Không chụp được danh sách key video cũ: {e}")
            return []

    async def _count_prompt_attachments(self):
        """Đếm số ảnh/chip tài sản đang gắn trong khu vực prompt box."""
        try:
            return await self.page.evaluate("""() => {
                const container = document.querySelector('flow-prompt-box, .prompt-box-container') || document.body;
                return container.querySelectorAll('img, .asset-chip, .reference-chip, flow-mention-chip, [data-media-id]').length;
            }""")
        except Exception:
            return 0

    async def _upload_keyframe_image(self, image_path):
        """
        Upload ảnh Keyframe đã xóa logo lên Google Flow để dùng làm đầu vào sinh Video.
        Returns:
            tuple[bool, bool]: (uploaded_ok, attached_directly_in_prompt)
        """
        page = self.page
        if not image_path or not os.path.isfile(image_path):
            return False, False

        self.log(f"    📤 Đang upload ảnh Keyframe đã xóa logo lên Flow: {os.path.basename(image_path)}")
        existing_img_keys = set(await self._get_existing_image_keys())
        before_attachments = await self._count_prompt_attachments()

        uploaded = False

        # 1. Ưu tiên gán file trực tiếp qua input[type='file'] có sẵn trong DOM
        #    (nhanh tức thì và không làm bật dialog/backdrop che màn hình)
        try:
            file_inputs = page.locator("input[type='file']")
            cnt = await file_inputs.count()
            for i in range(cnt):
                inp = file_inputs.nth(i)
                accept = (await inp.get_attribute("accept") or "").lower()
                if not accept or "image" in accept or "png" in accept or "jpg" in accept:
                    await inp.set_input_files(image_path)
                    uploaded = True
                    break
        except Exception as inp_err:
            self.log(f"    ℹ️ input[type=file] trực tiếp chưa sẵn sàng ({inp_err}), thử qua nút Upload...")

        # 2. Fallback: Bấm nút Upload / Thêm ảnh quanh prompt box nếu chưa có input[type='file']
        if not uploaded:
            upload_triggers = [
                "flow-prompt-box button[aria-label*='Tải lên' i]",
                "flow-prompt-box button[aria-label*='Upload' i]",
                "flow-prompt-box button:has(mat-icon:has-text('upload'))",
                "flow-prompt-box button:has(mat-icon:has-text('add_photo_alternate'))",
                "button[aria-label*='Tải ảnh lên' i]",
                "button[aria-label*='Upload image' i]",
                "button[aria-label*='Tải lên' i]",
                "button[aria-label*='Upload' i]",
                "flow-prompt-box button:has(mat-icon:has-text('add'))",
            ]

            for sel in upload_triggers:
                loc = page.locator(sel).first
                try:
                    if not await loc.is_visible(timeout=500):
                        continue
                    try:
                        async with page.expect_file_chooser(timeout=2500) as fc_info:
                            await loc.click()
                        file_chooser = await fc_info.value
                        await file_chooser.set_files(image_path)
                        uploaded = True
                        break
                    except Exception:
                        menu_upload = page.locator(
                            "button[role='menuitem'], .mat-mdc-menu-content button, .add-menu-popover-container button, .flow-internal-menu-item"
                        ).filter(has_text=re.compile(r"Tải lên|Tải ảnh|Upload", re.I)).first
                        if await menu_upload.is_visible(timeout=1000):
                            async with page.expect_file_chooser(timeout=3000) as fc_info:
                                await menu_upload.click()
                            file_chooser = await fc_info.value
                            await file_chooser.set_files(image_path)
                            uploaded = True
                            break
                        await self._dismiss_overlays(max_presses=2)
                except Exception:
                    await self._dismiss_overlays(max_presses=2)
                    continue

        if not uploaded:
            await self._dismiss_overlays()
            return False, False

        # 3. Chờ Flow nhận file và hoàn tất upload (tối đa 20s)
        for _ in range(20):
            await page.wait_for_timeout(1000)
            after_attachments = await self._count_prompt_attachments()
            if after_attachments > before_attachments:
                await self._dismiss_overlays()
                self.log("    ✅ Ảnh sạch đã gắn trực tiếp vào khung Prompt Video!")
                return True, True

            current_keys = set(await self._get_existing_image_keys())
            if len(current_keys - existing_img_keys) > 0:
                await self._dismiss_overlays()
                self.log("    ✅ Ảnh sạch đã upload lên thư viện tài sản Google Flow!")
                return True, False

        await self._dismiss_overlays()
        self.log("    ℹ️ Đã gửi file lên Flow, tiếp tục gắn thẻ ảnh từ menu @...")
        return True, False

    async def _attach_keyframe_via_mention(self, uploaded_clean_stem: str = "") -> bool:
        """
        Gắn thẻ ảnh Keyframe vào Video Prompt qua menu '@', có timeout ngắn (5s) và
        tự dọn overlay/thử lại khi popup '@' biến mất hoặc bị che giữa chừng.
        """
        page = self.page
        items = page.locator(
            ".add-menu-popover-container button.asset-item, button.asset-item, button[role='option']"
        )

        for attach_attempt in range(1, 3):
            before_attachments = await self._count_prompt_attachments()
            use_stem = uploaded_clean_stem if attach_attempt == 1 else ""

            await self._focus_editor()
            await page.wait_for_timeout(500)
            if use_stem:
                await page.keyboard.type(f"@{use_stem[:20]}", delay=80)
            else:
                await page.keyboard.type("@", delay=100)
            await page.wait_for_timeout(1500)

            count = 0
            try:
                count = await items.count()
            except Exception as e:
                if self._is_browser_gone_error(e):
                    raise BrowserClosedError("Trình duyệt Chrome đã bị đóng trong lúc mở menu '@'!")

            if count == 0 and use_stem:
                for _ in range(len(use_stem[:20]) + 1):
                    await page.keyboard.press("Backspace")
                await page.wait_for_timeout(300)
                await page.keyboard.type("@", delay=100)
                await page.wait_for_timeout(1500)
                try:
                    count = await items.count()
                except Exception:
                    count = 0

            target_item = None
            first_image_item = None
            target_label = ""
            for i in range(count):
                item = items.nth(i)
                try:
                    if not await item.is_visible():
                        continue
                    txt = await item.inner_text()
                except Exception:
                    continue
                if "Nhân vật" in txt or "Character" in txt:
                    continue
                is_image_item = (
                    "Hình ảnh" in txt
                    or "Image" in txt
                    or ("Video" not in txt and "Giọng nói" not in txt)
                )
                if not is_image_item:
                    continue
                clean_txt = txt.strip().replace('\n', ' ')
                if first_image_item is None:
                    first_image_item = (item, clean_txt)
                if uploaded_clean_stem and uploaded_clean_stem in txt.lower():
                    target_item = item
                    target_label = clean_txt
                    self.log(f"    🎯 Khớp đúng ảnh sạch vừa upload: '{target_label}' -> Click chọn!")
                    break

            if not target_item and first_image_item:
                target_item, target_label = first_image_item
                self.log(f"    🎯 Tìm thấy Ảnh đầu tiên (sau các Nhân vật): '{target_label}' -> Click chọn!")

            if target_item:
                try:
                    await target_item.click(timeout=5000)
                    await page.wait_for_timeout(500)
                    await page.keyboard.type(" ")
                    await page.wait_for_timeout(300)
                    return True
                except Exception as click_err:
                    if self._is_browser_gone_error(click_err):
                        raise BrowserClosedError("Trình duyệt Chrome đã bị đóng trong lúc chọn thẻ ảnh!")
                    self.log(
                        f"    ⚠️ Chọn thẻ ảnh '{target_label}' bị hụt (lần {attach_attempt}/2): {click_err}"
                    )
                    await self._dismiss_overlays(max_presses=3)
                    await self._clear_prompt_editor()
                    await page.wait_for_timeout(400)
                    continue

            self.log(f"    👉 Không phân biệt được thẻ ảnh (lần {attach_attempt}/2), bấm Enter chọn vị trí hiện tại...")
            await page.keyboard.press("Enter")
            await page.wait_for_timeout(500)
            if await self._count_prompt_attachments() > before_attachments:
                await page.keyboard.type(" ")
                await page.wait_for_timeout(300)
                return True
            await self._dismiss_overlays(max_presses=2)

        return False

    async def _process_video(self, scene_name, kf_prompt, vid_prompt, vid_duration, target_video_path=None, clean_image_path=None):
        """Tạo video cho 1 Scene và tải về máy (retry 3 lần nếu lỗi mạng)."""
        page = self.page
        self.log(f"🎥 [2/2] Đang tạo Video cho {scene_name}...")

        # 1. Cấu hình định dạng Video
        await self.configure_video_settings(duration_val=vid_duration)
        await page.wait_for_timeout(1000)

        # 2. Làm sạch ô nhập prompt
        await self._clear_prompt_editor()
        await page.wait_for_timeout(400)

        # 3. Focus vào ô nhập prompt
        await self._focus_editor()
        await page.wait_for_timeout(500)

        # 4. Ưu tiên upload ảnh Keyframe đã xóa logo (nếu có), sau đó gắn thẻ vào Video Prompt
        attached_clean_image = False
        uploaded_clean_stem = ""
        if clean_image_path and os.path.isfile(clean_image_path):
            uploaded_ok, attached_directly = await self._upload_keyframe_image(clean_image_path)
            if uploaded_ok:
                uploaded_clean_stem = os.path.splitext(os.path.basename(clean_image_path))[0].lower()
                attached_clean_image = attached_directly
            else:
                self.log("    ⚠️ Không tìm thấy nút Upload ảnh sạch trên Flow, dùng lại ảnh Keyframe có sẵn trên Flow.")

        if kf_prompt and not attached_clean_image:
            self.log("    📎 Gắn thẻ ảnh Keyframe vào Video Prompt...")
            attached_ok = await self._attach_keyframe_via_mention(uploaded_clean_stem)
            if not attached_ok:
                self.log("    ⚠️ Không thể gắn thẻ ảnh qua menu '@' sau 2 lần thử, tiếp tục thử lại Scene...")
                return "ATTACH_FAILED"

        # 5. Nhập Video Prompt
        self.log("    ✍️ Đang nhập nội dung Video Prompt...")
        await self._focus_editor()
        await page.wait_for_timeout(200)
        await page.keyboard.insert_text(f" {vid_prompt}")
        await page.wait_for_timeout(500)

        # 6. Kiểm tra hết tín dụng TRƯỚC khi bấm Generate
        self.log("    🔍 Kiểm tra tình trạng tín dụng tài khoản...")
        if await self._check_out_of_credits():
            self.log("    ❌ PHÁT HIỆN: Tài khoản đã HẾT TÍN DỤNG! Dừng lại để đổi profile.")
            raise OutOfCreditsError(
                message=f"Hết tín dụng khi đang tạo video cho {scene_name}!"
            )

        # Snapshot key các video hiện có TRƯỚC KHI BẤM GENERATE
        existing_keys = await self._get_existing_video_keys()

        # 7. Bấm Generate Tạo Video
        await self._check_policy_violation()
        self.log(f"    🚀 Bấm Generate Video ({int(vid_duration)}s)...")
        await self._trigger_generate()

        # 8. Smart Wait: Chờ loading % biến mất = video xong
        vid_ok = await self._wait_for_video_render()
        if not vid_ok:
            return "POLICY_VIOLATION" if self._last_policy_error else "RENDER_FAILED"

        # Nếu không yêu cầu lưu video về máy
        if not target_video_path:
            return "SUCCESS"

        # 9. Tìm thẻ video mới xuất hiện trên Flow (bằng key mới)
        self.log("    🔍 Đang xác định thẻ Video mới tạo...")
        new_tile = await self._find_new_video_tile(existing_keys, max_wait_sec=25)
        if not new_tile:
            self.log(f"    ❌ [LỖI TẢI] Không định vị được thẻ Video mới trên web: {scene_name}.")
            return "DOWNLOAD_FAILED"

        # 10. Tải video với cơ chế retry 3 lần
        download_ok = await self._download_video_with_retry(
            new_tile, target_video_path, scene_name, max_retries=3
        )
        if download_ok:
            return "SUCCESS"
        else:
            self.log(f"    ❌ [LỖI MẠNG TẢI VIDEO] Đã thử tải 3 lần nhưng thất bại: {scene_name}.")
            return "DOWNLOAD_FAILED"

    async def _find_new_video_tile(self, existing_keys, max_wait_sec=25):
        """
        Tìm chính xác thẻ <flow-video-tile> mới xuất hiện sau khi Generate xong.
        Phát hiện dựa trên Key mới chưa có trong snapshot `existing_keys`.
        """
        page = self.page
        existing_set = set(existing_keys or [])
        start_time = asyncio.get_running_loop().time()

        while asyncio.get_running_loop().time() - start_time < max_wait_sec:
            tiles = page.locator("flow-video-tile")
            count = await tiles.count()
            if count == 0:
                tiles = page.locator("flow-grid-tile-container:has(video)")
                count = await tiles.count()

            for i in range(count):
                tile = tiles.nth(i)
                try:
                    info = await tile.evaluate("""el => {
                        const video = el.querySelector('video');
                        const videoSrc = video?.getAttribute('src') || video?.currentSrc || '';
                        const thumbnail = el.querySelector('img.thumbnail') || el.querySelector('img');
                        const thumbnailSrc = thumbnail?.getAttribute('src') || '';
                        const src = videoSrc || thumbnailSrc;
                        if (!src) return null;

                        let key = '';
                        try {
                            const url = new URL(src, location.href);
                            if (url.hostname === 'storage.googleapis.com') {
                                const match = url.pathname.match(/\\/image\\/([^/]+)/);
                                key = match ? `image:${match[1]}` : url.pathname;
                            } else {
                                const match = url.pathname.match(/\\/asb\\/([^/]+)/);
                                key = match ? `asb:${match[1].split('=')[0]}` : `${url.origin}${url.pathname}`;
                            }
                        } catch (e) {
                            key = src.split('?')[0];
                        }
                        return { key, src };
                    }""")
                    if info and info.get("key"):
                        tile_key = info["key"]
                        if tile_key not in existing_set:
                            self.log(f"    🎯 Phát hiện Video MỚI: tile #{i + 1} (Key: {tile_key})")
                            return tile
                except Exception:
                    continue

            # Fallback nếu sau 5s chưa khớp key: nếu tổng số tile tăng lên, lấy tile đầu tiên
            elapsed = asyncio.get_running_loop().time() - start_time
            if elapsed > 5 and count > len(existing_set):
                self.log(f"    👉 Nhận diện Video mới ở vị trí đầu tiên (tile #1 / tổng {count} tiles)...")
                return tiles.first

            await asyncio.sleep(2)

        # Fallback cuối cùng: lấy tile đầu tiên nếu có bất kỳ video tile nào
        tiles = page.locator("flow-video-tile")
        if await tiles.count() > 0:
            self.log("    ⚠️ Không lọc được key mới tuyệt đối, sử dụng tile video đầu tiên của dự án.")
            return tiles.first

        return None

    async def _download_video_with_retry(self, target_tile, target_video_path, scene_name, max_retries=3):
        """
        Tải video từ target_tile qua Menu 3 chấm -> Tải xuống -> 720p.
        Thử lại tối đa max_retries lần nếu gặp lỗi mạng.
        """
        page = self.page
        os.makedirs(os.path.dirname(target_video_path), exist_ok=True)
        filename_only = os.path.basename(target_video_path)
        rel_dir = os.path.basename(os.path.dirname(target_video_path))

        for attempt in range(1, max_retries + 1):
            self.log(f"    📥 [LẦN THỬ {attempt}/{max_retries}] Đang tải video thành phẩm...")
            try:
                # Đóng backdrop/popup cũ nếu có
                for _ in range(2):
                    if await page.locator(".cdk-overlay-backdrop").count() > 0:
                        await page.keyboard.press("Escape")
                        await page.wait_for_timeout(150)

                # 1. Hover vào tile để hiện nút 3 chấm
                await target_tile.hover()
                await page.wait_for_timeout(400)

                # Nút 3 chấm có thể nằm trên tile hoặc trong hotbar
                more_btn = target_tile.locator(
                    "button[aria-label*='Tuỳ chọn'], button[aria-label*='More'], button:has(mat-icon:has-text('more_vert'))"
                ).first

                if not await more_btn.is_visible():
                    hotbar = target_tile.locator("flow-video-hotbar, .hotbar-inner").first
                    if await hotbar.is_visible():
                        await hotbar.hover()
                    more_btn = target_tile.locator(
                        "button[aria-label*='Tuỳ chọn'], button[aria-label*='More'], button:has(mat-icon:has-text('more_vert'))"
                    ).first

                if not await more_btn.is_visible(timeout=3000):
                    self.log(f"    ⚠️ Không tìm thấy nút 3 chấm trên tile (Lần thử {attempt})")
                    await page.wait_for_timeout(2000)
                    continue

                await more_btn.click()
                await page.wait_for_timeout(600)

                # 2. Tìm nút "Tải xuống" (Download)
                download_btn = page.locator(
                    "button[role='menuitem'], .mat-mdc-menu-content button, .flow-internal-menu-item"
                ).filter(has_text=re.compile(r"Tải xuống|Download", re.I)).first

                if not await download_btn.is_visible(timeout=3000):
                    self.log(f"    ⚠️ Không thấy menu 'Tải xuống' (Lần thử {attempt})")
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(2000)
                    continue

                # 3. Click nút "Tải xuống" để mở submenu chọn 720p
                await download_btn.hover()
                await page.wait_for_timeout(300)
                await download_btn.click()
                await page.wait_for_timeout(600)

                # 4. Tìm nút chất lượng 720p
                btn_720p = page.locator(
                    "button[role='menuitem'], .mat-mdc-menu-item, .flow-internal-menu-item"
                ).filter(has_text=re.compile(r"720p", re.I)).first

                target_click_btn = None
                if await btn_720p.is_visible(timeout=3000):
                    target_click_btn = btn_720p
                    self.log("    🎬 Bấm tải chất lượng 720p (Kích thước gốc)...")
                else:
                    self.log("    ℹ️ Không thấy lựa chọn 720p riêng, kiểm tra luồng tải trực tiếp...")
                    target_click_btn = download_btn

                # 5. Chờ sự kiện tải file của trình duyệt
                async with page.expect_download(timeout=60000) as download_info:
                    await target_click_btn.click()

                download = await download_info.value
                await download.save_as(target_video_path)

                # 6. Kiểm tra tính toàn vẹn của file tải về
                if os.path.isfile(target_video_path):
                    file_size = os.path.getsize(target_video_path)
                    if file_size >= 50_000:
                        size_mb = round(file_size / (1024 * 1024), 2)
                        self.log(f"    💾 [ĐÃ LƯU VIDEO] 4_output_videos/{rel_dir}/{filename_only} ({size_mb} MB)")
                        await page.keyboard.press("Escape")
                        return True
                    else:
                        self.log(f"    ⚠️ File tải về dung lượng quá nhỏ ({file_size} bytes), có thể bị lỗi.")
                        try:
                            os.remove(target_video_path)
                        except OSError:
                            pass
                else:
                    self.log(f"    ⚠️ Không tìm thấy file trên đĩa sau khi tải (Lần thử {attempt}).")

            except Exception as e:
                if self._is_browser_gone_error(e):
                    self.log("    🚫 Trình duyệt Chrome đã bị đóng trong lúc tải video, dừng thử lại.")
                    raise BrowserClosedError("Trình duyệt Chrome đã bị đóng trong lúc tải video!")
                self.log(f"    ⚠️ Lỗi khi tải video (Lần thử {attempt}/{max_retries}): {e}")

            finally:
                for _ in range(2):
                    try:
                        if self._is_browser_gone_error():
                            break
                        await page.keyboard.press("Escape")
                        await page.wait_for_timeout(200)
                    except Exception:
                        break

            if attempt < max_retries:
                await asyncio.sleep(3)

        return False

    async def _download_image_with_retry(self, target_tile, target_image_path, scene_name, max_retries=3):
        """
        Tải ảnh từ target_tile qua Menu 3 chấm -> Tải xuống -> 1K (Kích thước gốc).
        Thử lại tối đa max_retries lần nếu gặp lỗi mạng.
        """
        page = self.page
        os.makedirs(os.path.dirname(target_image_path), exist_ok=True)
        filename_only = os.path.basename(target_image_path)
        rel_dir = os.path.basename(os.path.dirname(target_image_path))

        for attempt in range(1, max_retries + 1):
            self.log(f"    📥 [LẦN THỬ {attempt}/{max_retries}] Đang tải ảnh thành phẩm...")
            try:
                # Đóng backdrop/popup cũ nếu có
                for _ in range(2):
                    if await page.locator(".cdk-overlay-backdrop").count() > 0:
                        await page.keyboard.press("Escape")
                        await page.wait_for_timeout(150)

                # 1. Hover vào target_tile để hiện nút 3 chấm
                await target_tile.hover()
                await page.wait_for_timeout(400)

                # Nút 3 chấm có thể nằm trên tile hoặc trong hotbar
                more_btn = target_tile.locator(
                    "button[aria-label*='Tuỳ chọn'], button[aria-label*='More'], "
                    "button:has(mat-icon:has-text('more_vert')), button:has(mat-icon:has-text('more_horiz'))"
                ).first

                if not await more_btn.is_visible():
                    hotbar = target_tile.locator("flow-image-hotbar, flow-media-hotbar, .hotbar-inner, .actions").first
                    if await hotbar.is_visible():
                        await hotbar.hover()
                    more_btn = target_tile.locator(
                        "button[aria-label*='Tuỳ chọn'], button[aria-label*='More'], "
                        "button:has(mat-icon:has-text('more_vert')), button:has(mat-icon:has-text('more_horiz'))"
                    ).first

                if await more_btn.is_visible(timeout=3000):
                    await more_btn.click()
                else:
                    # Fallback: Click chuột phải vào ảnh để mở context menu (flow-image-context-menu-items)
                    self.log(f"    ℹ️ Thử mở menu bằng click chuột phải vào ảnh (Lần thử {attempt})...")
                    img_el = target_tile.locator("img").first if await target_tile.locator("img").count() > 0 else target_tile
                    if await img_el.is_visible():
                        await img_el.click(button="right")

                await page.wait_for_timeout(600)

                # 2. Tìm nút "Tải xuống" (Download)
                download_btn = page.locator(
                    "button[role='menuitem'], .mat-mdc-menu-content button, .flow-internal-menu-item"
                ).filter(has_text=re.compile(r"Tải xuống|Download", re.I)).first

                if not await download_btn.is_visible(timeout=3000):
                    download_btn = page.locator("button:has(mat-icon:has-text('download'))").first

                if not await download_btn.is_visible(timeout=2000):
                    self.log(f"    ⚠️ Không thấy menu 'Tải xuống' (Lần thử {attempt})")
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(2000)
                    continue

                # 3. Hover và click nút "Tải xuống" để mở submenu chọn 1K
                await download_btn.hover()
                await page.wait_for_timeout(300)
                await download_btn.click()
                await page.wait_for_timeout(600)

                # 4. Tìm nút chất lượng 1K (Kích thước gốc)
                btn_1k = page.locator(
                    "button[role='menuitem'], .mat-mdc-menu-item, .flow-internal-menu-item"
                ).filter(has_text=re.compile(r"1K|Kích thước gốc|Original", re.I)).first

                target_click_btn = None
                if await btn_1k.is_visible(timeout=3000):
                    target_click_btn = btn_1k
                    self.log("    🖼️ Bấm tải ảnh chất lượng 1K (Kích thước gốc)...")
                else:
                    self.log("    ℹ️ Không thấy lựa chọn 1K riêng, kiểm tra luồng tải trực tiếp...")
                    target_click_btn = download_btn

                # 5. Chờ sự kiện tải file của trình duyệt
                try:
                    async with page.expect_download(timeout=30000) as download_info:
                        await target_click_btn.click()
                    download = await download_info.value
                    await download.save_as(target_image_path)
                except Exception as dl_err:
                    self.log(f"    ℹ️ Chờ tải qua menu không bắt được event ({dl_err}), chuyển sang tải trực tiếp từ URL ảnh...")

                # Fallback trực tiếp nếu tải qua sự kiện chưa có file hoặc file hỏng
                if not os.path.isfile(target_image_path) or os.path.getsize(target_image_path) < 1000:
                    img_url = await target_tile.evaluate("""el => {
                        const img = el.tagName.toLowerCase() === 'img' ? el : (el.querySelector('img.image') || el.querySelector('img[data-media-id]') || el.querySelector('img'));
                        return img ? (img.getAttribute('src') || img.src) : null;
                    }""")
                    if img_url and img_url.startswith('http'):
                        self.log(f"    🌐 Đang tải ảnh trực tiếp qua URL nguồn (CDN)...")
                        resp = await page.request.get(img_url)
                        if resp.status == 200:
                            body = await resp.body()
                            with open(target_image_path, "wb") as f:
                                f.write(body)

                # 6. Kiểm tra tính toàn vẹn của file tải về
                if os.path.isfile(target_image_path):
                    file_size = os.path.getsize(target_image_path)
                    if file_size >= 10_000:
                        size_kb = round(file_size / 1024, 1)
                        self.log(f"    💾 [ĐÃ LƯU ẢNH] 4_output_images/{rel_dir}/{filename_only} ({size_kb} KB)")
                        await page.keyboard.press("Escape")
                        return True
                    else:
                        self.log(f"    ⚠️ File ảnh tải về dung lượng quá nhỏ ({file_size} bytes), có thể bị lỗi.")
                        try:
                            os.remove(target_image_path)
                        except OSError:
                            pass
                else:
                    self.log(f"    ⚠️ Không tìm thấy file trên đĩa sau khi tải (Lần thử {attempt}).")

            except Exception as e:
                if self._is_browser_gone_error(e):
                    self.log("    🚫 Trình duyệt Chrome đã bị đóng trong lúc tải ảnh, dừng thử lại.")
                    raise BrowserClosedError("Trình duyệt Chrome đã bị đóng trong lúc tải ảnh!")
                self.log(f"    ⚠️ Lỗi khi tải ảnh (Lần thử {attempt}/{max_retries}): {e}")

            finally:
                for _ in range(2):
                    try:
                        if self._is_browser_gone_error():
                            break
                        await page.keyboard.press("Escape")
                        await page.wait_for_timeout(200)
                    except Exception:
                        break

            if attempt < max_retries:
                await asyncio.sleep(3)

        return False

    # ========================================================
    # ĐIỀU HƯỚNG: Tìm và mở dự án trên Google Flow
    # ========================================================

    async def _navigate_to_project(self, page):
        """Tìm và mở dự án (project_name) trên Google Flow Dashboard."""
        if not self.project_name:
            return

        self.log(f"🔍 Đang kiểm tra và tìm dự án: '{self.project_name}'...")
        try:
            editor_locator = page.locator(SELECTOR_EDITOR).first

            for _ in range(60):
                if await editor_locator.is_visible():
                    self.log("✅ Đã ở trong không gian làm việc của dự án!")
                    break

                # Tìm thẻ card chứa tên dự án
                card = page.locator("flow-project-card").filter(has_text=self.project_name).first
                if await card.is_visible():
                    self.log(f"👉 Tìm thấy thẻ dự án '{self.project_name}'!")
                    thumb_link = card.locator(
                        "a.project-thumbnail-container, a[aria-label='Mở dự án'], a[href*='/project/']"
                    ).first
                    if await thumb_link.is_visible():
                        href = await thumb_link.get_attribute("href")
                        if href and href.startswith("/project/"):
                            self.log(f"🚀 Điều hướng trực tiếp đến: https://flow.google.com{href}")
                            await page.goto(f"https://flow.google.com{href}")
                            break
                        else:
                            await thumb_link.click()
                            break
                    else:
                        await card.click()
                        break

                # Fallback: Tìm link chứa thumbnail dự án đầu tiên
                first_thumb = page.locator(
                    "flow-project-card a.project-thumbnail-container, a[href*='/project/']"
                ).first
                if await first_thumb.is_visible():
                    href = await first_thumb.get_attribute("href")
                    if href and href.startswith("/project/"):
                        self.log(f"🚀 Mở dự án tìm thấy: https://flow.google.com{href}")
                        await page.goto(f"https://flow.google.com{href}")
                        break

                await page.wait_for_timeout(2000)
        except Exception as e:
            self.log(f"⚠️ Chú ý khi tìm dự án: {e}")

    # ========================================================
    # TÁCH CAPTION MẠNG XÃ HỘI
    # ========================================================

    def _extract_and_save_caption(self, txt_path, output_video_dir):
        """Extract and save the script's social-media section."""
        try:
            with open(txt_path, 'r', encoding='utf-8') as f:
                content = f.read()
        except Exception as e:
            self.log(f"⚠️ [CAPTION] Không đọc được file TXT: {e}")
            return

        title_match = re.search(
            r'(?im)^[ \t]*(?:[-*][ \t]*)?\*{0,2}Episode[ \t]+Title:\*{0,2}[ \t]*(.*?)[ \t]*$',
            content
        )
        episode_title = (
            title_match.group(1).replace('*', '').replace('`', '').strip()
            if title_match
            else os.path.splitext(os.path.basename(txt_path))[0]
        )

        try:
            caption_path = save_caption_from_content(
                content, output_video_dir, episode_title
            )
        except OSError as error:
            self.log(f"⚠️ [CAPTION] Không thể lưu file caption: {error}")
            return

        if not caption_path:
            self.log(f"ℹ️ [CAPTION] Không tìm thấy 'PHẦN 3' trong file TXT. Bỏ qua lưu caption.")
            return

        caption_filename = os.path.basename(caption_path)
        self.log(
            f"📝 [CAPTION] Đã lưu caption mạng xã hội ➔ "
            f"4_output_videos/{os.path.basename(output_video_dir)}/{caption_filename}"
        )

    # ========================================================
    # DI CHUYỂN FILE & DỌN DẸP TIẾN TRÌNH
    # ========================================================

    def _move_related_txt(self, csv_filename, dirs):
        """
        Tìm và di chuyển file TXT liên quan từ 1_input_txt sang thư mục video của tập trong 4_output_videos/.
        Hỗ trợ:
        1. Khớp chính xác tên: {base_name}.txt
        2. Khớp tiền tố Episode (ví dụ EP22_... hoặc EP22)
        3. Khớp tương đồng ký tự chính
        """
        base_name = os.path.splitext(csv_filename)[0]
        input_txt_dir = dirs.get("input_txt")
        output_vid_dir = self._get_episode_output_dir(csv_filename, dirs, render_mode=getattr(self, 'render_mode', 'Video'))
        if not output_vid_dir:
            is_img = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
            output_vid_dir = dirs.get("output_images" if is_img else "output_videos", "")

        if not input_txt_dir or not os.path.exists(input_txt_dir):
            return None

        txt_files = [f for f in os.listdir(input_txt_dir) if f.lower().endswith(".txt")]
        if not txt_files:
            self.log("ℹ️ Không tìm thấy file TXT trong 1_input_txt/.")
            return None

        matched_txt = None

        # 1. Trùng khớp chính xác base_name
        for f in txt_files:
            if os.path.splitext(f)[0].lower() == base_name.lower():
                matched_txt = f
                break

        # 2. Trùng mã Episode prefix (ví dụ EP22, EP01, ...)
        if not matched_txt:
            ep_match = re.match(r'^(EP\d+)', base_name, re.IGNORECASE)
            if ep_match:
                ep_prefix = ep_match.group(1).lower()
                for f in txt_files:
                    if f.lower().startswith(ep_prefix):
                        matched_txt = f
                        break

        # 3. Khớp tương đồng không phân biệt ký tự đặc biệt
        if not matched_txt:
            clean_base = re.sub(r'[^a-zA-Z0-9]', '', base_name).lower()
            for f in txt_files:
                clean_f = re.sub(r'[^a-zA-Z0-9]', '', os.path.splitext(f)[0]).lower()
                if clean_f and (clean_f in clean_base or clean_base in clean_f):
                    matched_txt = f
                    break

        if matched_txt:
            src_txt = os.path.join(input_txt_dir, matched_txt)
            dest_txt = os.path.join(output_vid_dir, matched_txt)

            # ── TÁCH CAPTION trước khi di chuyển file TXT ──
            # Video lưu vào: 4_output_videos/{ep_slug}/ (subfolder = tên CSV không đuôi)
            if output_vid_dir and os.path.exists(src_txt):
                self._extract_and_save_caption(src_txt, output_vid_dir)

            try:
                os.makedirs(output_vid_dir, exist_ok=True)
                if os.path.exists(dest_txt):
                    try:
                        os.remove(dest_txt)
                    except Exception:
                        pass
                shutil.move(src_txt, dest_txt)
                ep_folder_name = os.path.basename(output_vid_dir)
                folder_tag = "4_output_images" if "hình ảnh" in str(getattr(self, 'render_mode', '')).lower() else "4_output_videos"
                self.log(f"📄 [HOÀN TẤT] Đã di chuyển TXT gốc: 1_input_txt/{matched_txt} ➔ {folder_tag}/{ep_folder_name}/{matched_txt}")
                return matched_txt
            except Exception as e:
                self.log(f"⚠️ Không thể di chuyển file TXT ({matched_txt}): {e}")
        else:
            self.log(f"ℹ️ Không tìm thấy file TXT tương ứng với '{csv_filename}' trong 1_input_txt/ (có thể đã sao lưu trước đó).")

        return None

    async def _clean_image_file(self, raw_path, clean_path=None):
        """Chạy xóa logo Gemini trên file ảnh qua Node.js CLI (trả về đường dẫn ảnh sạch nếu thành công)."""
        target_out = clean_path or raw_path
        try:
            await asyncio.to_thread(
                remove_image_watermark,
                raw_path,
                target_out,
                self.gwr_dir,
                60,
                self.log,
            )
            if os.path.isfile(target_out) and os.path.getsize(target_out) > 0:
                return target_out
        except Exception as img_clean_err:
            self.log(f"    ⚠️ [CẢNH BÁO CLEAN ẢNH] Không thể xóa logo {os.path.basename(raw_path)}: {img_clean_err}")
        return None

    async def _flush_video_cleaner(self):
        """Chờ toàn bộ video trong hàng đợi worker xóa logo hoàn tất."""
        if not self._video_cleaner:
            return None
        self.log("\n⏳ [HẬU KỲ] Đang chờ Worker xóa logo video hoàn tất các cảnh còn lại...")
        summary = await self._video_cleaner.wait_all()
        ok_cnt = len(summary.get("succeeded", []))
        fail_cnt = len(summary.get("failed", []))
        self.log(f"   📊 Worker xóa logo: {ok_cnt} thành công, {fail_cnt} fallback/lỗi.")
        return summary

    async def _close_video_cleaner(self):
        """Đóng worker Node + headless Chromium nếu đang mở."""
        if self._video_cleaner:
            try:
                await self._video_cleaner.close()
            finally:
                self._video_cleaner = None

    async def _process_csv_scenes(self, csv_path, dirs, file_idx=1, total_files=1):
        """
        Duyệt và xử lý từng Scene trong file CSV:
        - Nếu gặp lỗi: chuyển CSV dở dang vào 3_pending_csv/
        - Nếu hoàn tất tất cả Scene:
          + Di chuyển CSV ➔ 4_output_videos/{Tên_Tập}/
          + Di chuyển TXT liên quan ➔ 4_output_videos/{Tên_Tập}/
        """
        filename = os.path.basename(csv_path)
        self.log(f"\n📂 Đang nạp dữ liệu: {filename}")
        df = pd.read_csv(csv_path)
        if 'Status' not in df.columns:
            df['Status'] = 'Pending'

        use_gwr = bool(self.auto_remove_watermark)
        if use_gwr:
            gwr_ok, gwr_info = check_gwr_installation(self.gwr_dir)
            if not gwr_ok:
                self.log(f"⚠️ [XÓA LOGO TẠM TẮT] {gwr_info}")
                use_gwr = False
            else:
                self.log(f"✨ [XÓA LOGO BẬT] Đã kết nối tool xóa logo tại: {gwr_info}")

        has_error = False
        error_msg = ""
        failed_scene = ""

        try:
            for index, row in df.iterrows():
                scene_name = row['Scene_Name']
                status = str(row.get('Status', 'Pending')).strip()

                if self.stop_checker and self.stop_checker():
                    self.log(f"\n⏹ [DỪNG KHẨN CẤP] Nhận lệnh dừng Bot trước {scene_name}!")
                    has_error = True
                    error_msg = "Người dùng bấm Dừng Bot"
                    failed_scene = scene_name
                    break

                if status.lower() == 'done':
                    self.log(f"⏩ BỎ QUA {scene_name} (Đã hoàn thành)")
                    if self.progress_callback:
                        self.progress_callback(file_idx, total_files, index + 1, len(df), f"Bỏ qua {scene_name} (Đã xong)")
                    continue

                if status.lower() == 'policy_blocked':
                    self.log(f"🔄 CHẠY LẠI {scene_name} (Trước đó bị chặn chính sách Policy_Blocked — không bỏ qua, tiến hành chạy lại)")
                    if self.progress_callback:
                        self.progress_callback(file_idx, total_files, index + 1, len(df), f"Chạy lại {scene_name} (Trước đó bị chính sách)...")
                elif self.progress_callback:
                    self.progress_callback(file_idx, total_files, index + 1, len(df), f"Bắt đầu {scene_name}...")

                chars = (
                    [c.strip() for c in str(row['Characters']).split(',') if c.strip()]
                    if pd.notna(row['Characters']) else []
                )
                kf_prompt = str(row['Keyframe_Prompt']).strip() if pd.notna(row['Keyframe_Prompt']) else ""
                vid_prompt = str(row['Video_Prompt']).strip() if pd.notna(row['Video_Prompt']) else ""
                vid_duration = row.get('Video_Duration', 8)
                try:
                    vid_duration = float(vid_duration) if pd.notna(vid_duration) else 8
                except Exception:
                    vid_duration = 8

                self.log(f"\n🎬 ==================== BẮT ĐẦU {scene_name} ====================")

                # KIỂM TRA TÍN DỤNG ĐẦU TIÊN (Trước khi làm bất kỳ thao tác nào)
                # Ngăn ngừa tình trạng gen ảnh xong mới phát hiện hết tín dụng video làm phí ảnh
                if await self._check_out_of_credits():
                    self.log(f"    ❌ PHÁT HIỆN: Tài khoản đã HẾT TÍN DỤNG ngay trước {scene_name}!")
                    self.log("    🛑 Dừng lại ngay trước khi tạo ảnh để đổi Profile, bảo toàn tín dụng và thời gian.")
                    raise OutOfCreditsError(
                        message=f"Hết tín dụng trước khi bắt đầu {scene_name}!"
                    )

                # [1/2] TẠO ẢNH KEYFRAME (hoặc TẠO ẢNH BÀI VIẾT)
                is_image_only = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
                row_id = row.get('Scene_ID', index + 1)
                clean_sname = re.sub(r'[^a-zA-Z0-9_\u00C0-\u024F\u1EA0-\u1EF9]', '_', str(scene_name))
                clean_sname = re.sub(r'_+', '_', clean_sname).strip('_')
                scene_prefix = f"Scene_{str(row_id).zfill(2)}_{clean_sname}"

                target_image_path = None
                vid_dir = ""
                clean_kf_path = None
                if is_image_only:
                    img_dir = self._get_episode_output_dir(filename, dirs, render_mode=getattr(self, 'render_mode', 'Video'))
                    os.makedirs(img_dir, exist_ok=True)
                    target_image_path = normalize_path(os.path.join(img_dir, f"{scene_prefix}.png"))
                elif use_gwr and kf_prompt:
                    vid_dir = self._get_episode_output_dir(filename, dirs)
                    os.makedirs(vid_dir, exist_ok=True)
                    raw_kf_dir = normalize_path(os.path.join(vid_dir, "_raw_keyframes"))
                    os.makedirs(raw_kf_dir, exist_ok=True)
                    target_image_path = normalize_path(os.path.join(raw_kf_dir, f"{scene_prefix}.png"))

                kf_ok = True
                kf_res = "SUCCESS"
                if kf_prompt:
                    if is_image_only:
                        kf_res = await self._process_keyframe(
                            scene_name, chars, kf_prompt, target_image_path=target_image_path
                        )
                        kf_ok = (kf_res == "SUCCESS")
                        if kf_ok and use_gwr and target_image_path:
                            await self._clean_image_file(target_image_path)
                    elif use_gwr and target_image_path:
                        clean_kf_dir = normalize_path(os.path.join(vid_dir, "_clean_keyframes"))
                        os.makedirs(clean_kf_dir, exist_ok=True)
                        clean_kf_candidate = normalize_path(os.path.join(clean_kf_dir, f"Clean_{scene_prefix}.png"))

                        # --- TÁI SỬ DỤNG KEYFRAME NẾU ĐÃ CÓ TRÊN MÁY ---
                        if os.path.isfile(clean_kf_candidate) and os.path.getsize(clean_kf_candidate) > 0:
                            self.log(f"    ♻️ [TÁI SỬ DỤNG] Dùng lại ảnh Keyframe sạch đã có: Clean_{scene_prefix}.png (bỏ qua bước gen ảnh)")
                            clean_kf_path = clean_kf_candidate
                            kf_res = "SUCCESS"
                            kf_ok = True
                        elif os.path.isfile(target_image_path) and os.path.getsize(target_image_path) > 0:
                            self.log(f"    ♻️ [TÁI SỬ DỤNG] Ảnh raw đã có, chỉ chạy lại bước xóa logo...")
                            clean_kf_path = await self._clean_image_file(target_image_path, clean_kf_candidate)
                            kf_res = "SUCCESS"
                            kf_ok = True
                        else:
                            kf_res = await self._process_keyframe(
                                scene_name, chars, kf_prompt, target_image_path=target_image_path
                            )
                            if kf_res == "SUCCESS" and os.path.isfile(target_image_path):
                                clean_kf_path = await self._clean_image_file(target_image_path, clean_kf_candidate)
                                kf_ok = True
                            elif kf_res == "DOWNLOAD_FAILED":
                                self.log(f"    ⚠️ Không tải được ảnh Keyframe về máy để xóa logo, tiếp tục với ảnh trên Flow.")
                                kf_ok = True
                            elif kf_res == "POLICY_VIOLATION":
                                kf_ok = False
                            else:
                                kf_ok = False
                    else:
                        kf_res = await self._process_keyframe(scene_name, chars, kf_prompt)
                        kf_ok = (kf_res == "SUCCESS")
                    if not kf_ok:
                        self.log(f"    ⚠️ {scene_name} tạo ảnh không thành công.")
                else:
                    self.log(f"ℹ️ {scene_name} không có Keyframe_Prompt, chuyển sang tạo Video...")

                if self.stop_checker and self.stop_checker():
                    self.log(f"\n⏹ [DỪNG KHẨN CẤP] Nhận lệnh dừng Bot sau khi tạo ảnh cho {scene_name}!")
                    has_error = True
                    error_msg = "Người dùng bấm Dừng Bot"
                    failed_scene = scene_name
                    df.at[index, 'Status'] = 'Pending'
                    self._save_csv_with_retry(df, csv_path)
                    break

                # [2/2] XỬ LÝ THEO CHẾ ĐỘ: HÌNH ẢNH HOẶC VIDEO
                if is_image_only:
                    if kf_res == "SUCCESS":
                        df.at[index, 'Status'] = 'Done'
                        self._save_csv_with_retry(df, csv_path)
                        self.log(f"🎉 HOÀN THÀNH ẢNH {scene_name} (Đã tải ảnh về máy & lưu trạng thái: Done)\n")
                    elif kf_res == "DOWNLOAD_FAILED":
                        df.at[index, 'Status'] = 'Rendered_Need_Download'
                        self._save_csv_with_retry(df, csv_path)
                        self.log(f"⚠️ [CHƯA TẢI ĐƯỢC ẢNH] {scene_name} đã tạo xong trên Flow nhưng tải về máy thất bại sau 3 lần thử (Đã lưu: Rendered_Need_Download)\n")
                    elif kf_res == "POLICY_VIOLATION":
                        df.at[index, 'Status'] = 'Policy_Blocked'
                        self._save_csv_with_retry(df, csv_path)
                        self.log(f"🚫 [{scene_name}] Bị chặn chính sách ở bước tạo ảnh — Đã đánh dấu Policy_Blocked.\n    👉 Khi chạy lại tập này, Bot sẽ tự động chạy lại cảnh này (có thể sửa prompt trước nếu cần).\n")
                    else:
                        df.at[index, 'Status'] = 'Pending'
                        self._save_csv_with_retry(df, csv_path)
                        self.log(f"⚠️ CHƯA HOÀN THÀNH {scene_name} (Tạo ảnh thất bại, giữ: Pending)\n")
                    continue

                if kf_ok and vid_prompt:
                    if not vid_dir:
                        vid_dir = self._get_episode_output_dir(filename, dirs)
                        os.makedirs(vid_dir, exist_ok=True)

                    target_video_file = f"{scene_prefix}.mp4"
                    final_video_path = normalize_path(os.path.join(vid_dir, target_video_file))
                    if use_gwr:
                        raw_vid_dir = normalize_path(os.path.join(vid_dir, "_raw_videos"))
                        os.makedirs(raw_vid_dir, exist_ok=True)
                        download_video_path = normalize_path(os.path.join(raw_vid_dir, target_video_file))
                    else:
                        download_video_path = final_video_path

                    vid_res = "UI_FAILED"
                    for vid_attempt in range(1, 3):
                        if self.stop_checker and self.stop_checker():
                            break
                        try:
                            vid_res = await self._process_video(
                                scene_name, kf_prompt, vid_prompt, vid_duration,
                                target_video_path=download_video_path,
                                clean_image_path=clean_kf_path,
                            )
                        except (OutOfCreditsError, BrowserClosedError):
                            raise
                        except Exception as vid_err:
                            if self._is_browser_gone_error(vid_err):
                                raise BrowserClosedError(
                                    f"Trình duyệt Chrome đã bị đóng khi đang tạo video {scene_name}!"
                                ) from vid_err
                            self.log(f"    ⚠️ Lỗi UI tạm thời ở {scene_name} (lần {vid_attempt}/2): {vid_err}")
                            vid_res = "UI_FAILED"

                        if vid_res in ("SUCCESS", "DOWNLOAD_FAILED", "RENDER_FAILED", "POLICY_VIOLATION"):
                            break

                        if vid_attempt < 2:
                            self.log(f"    🔄 [TỰ PHỤC HỒI] Dọn giao diện và thử tạo lại Video {scene_name} (2/2)...")
                            await self._dismiss_overlays(max_presses=4)
                            await self._clear_prompt_editor()
                            await asyncio.sleep(2)

                    if vid_res == "SUCCESS" and use_gwr:
                        if self._video_cleaner is None:
                            self._video_cleaner = AsyncVideoWatermarkQueue(
                                gwr_dir=self.gwr_dir,
                                logger=self.log,
                                fallback_copy_on_error=True,
                                allow_low_confidence=True,
                            )
                        await self._video_cleaner.enqueue(
                            download_video_path,
                            final_video_path,
                            scene_name=scene_name,
                        )
                elif not kf_ok:
                    vid_res = "KF_FAILED"

                # Đánh dấu trạng thái Scene vào CSV
                if not kf_ok and kf_res == "POLICY_VIOLATION":
                    df.at[index, 'Status'] = 'Policy_Blocked'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"🚫 [{scene_name}] Bị chặn chính sách ở bước ảnh Keyframe — Đã đánh dấu Policy_Blocked.\n    👉 Khi chạy lại tập này, Bot sẽ tự động chạy lại cảnh này (có thể sửa prompt trước nếu cần).\n")
                    continue  # tiếp tục cảnh sau, không dừng
                elif not kf_ok:
                    df.at[index, 'Status'] = 'Pending'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"⚠️ CHƯA HOÀN THÀNH {scene_name} (Tạo ảnh thất bại, giữ: Pending)\n")
                elif vid_res == "POLICY_VIOLATION":
                    df.at[index, 'Status'] = 'Policy_Blocked'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"🚫 [{scene_name}] Bị chặn chính sách ở bước Video — Đã đánh dấu Policy_Blocked.\n    👉 Khi chạy lại tập này, Bot sẽ tự động chạy lại cảnh này (có thể sửa prompt trước nếu cần).\n")
                    continue  # tiếp tục cảnh sau, không dừng
                elif vid_res == "SUCCESS":
                    df.at[index, 'Status'] = 'Done'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"🎉 HOÀN THÀNH {scene_name} (Đã tải video & lưu trạng thái: Done)\n")
                elif vid_res == "DOWNLOAD_FAILED":
                    df.at[index, 'Status'] = 'Rendered_Need_Download'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"⚠️ [CHƯA TẢI ĐƯỢC VIDEO] {scene_name} đã tạo xong trên Flow nhưng tải về máy thất bại sau 3 lần thử (Đã lưu: Rendered_Need_Download)\n")
                else:
                    df.at[index, 'Status'] = 'Pending'
                    self._save_csv_with_retry(df, csv_path)
                    self.log(f"⚠️ CHƯA HOÀN THÀNH {scene_name} (Tạo video thất bại, giữ: Pending)\n")

        except OutOfCreditsError:
            await self._flush_video_cleaner()
            # Trường hợp đặc biệt: hết tín dụng — lưu tiến trình rồi re-raise để run_batch xử lý
            has_error = True
            error_msg = "OutOfCredits"
            failed_scene = scene_name if 'scene_name' in locals() else "Scene"
            is_img_mode = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
            pending_root = dirs.get("pending_images" if is_img_mode else "pending_video", dirs["pending_csv"])
            os.makedirs(pending_root, exist_ok=True)
            self.log(f"\n⚠️ [HẾT TÍN DỤNG] Dừng tại {failed_scene}, lưu tiến trình...")
            pending_csv_path = normalize_path(os.path.join(pending_root, filename))
            self._save_csv_with_retry(df, pending_csv_path)
            if os.path.exists(csv_path) and os.path.abspath(csv_path) != os.path.abspath(pending_csv_path):
                try:
                    os.remove(csv_path)
                except Exception:
                    pass
            rel_pending = os.path.relpath(pending_csv_path, dirs.get("project_root", ""))
            self.log(f"📁 [LƯU VẾT] CSV dở dang ➔ {rel_pending}")
            raise OutOfCreditsError(current_csv=pending_csv_path)

        except BrowserClosedError:
            await self._flush_video_cleaner()
            raise

        except Exception as e:
            has_error = True
            error_msg = str(e)
            failed_scene = scene_name if 'scene_name' in locals() else "Scene"
            self.log(f"\n❌ [SỰ CỐ] Gặp lỗi tại {failed_scene}: {error_msg}")

        if has_error:
            await self._flush_video_cleaner()
            # Trường hợp lỗi crash/exception: di chuyển CSV vào folder pending tương ứng
            is_img_mode = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
            pending_root = dirs.get("pending_images" if is_img_mode else "pending_video", dirs["pending_csv"])
            os.makedirs(pending_root, exist_ok=True)
            pending_csv_path = normalize_path(os.path.join(pending_root, filename))
            self._save_csv_with_retry(df, pending_csv_path)
            if os.path.exists(csv_path) and os.path.abspath(csv_path) != os.path.abspath(pending_csv_path):
                try:
                    os.remove(csv_path)
                except Exception:
                    pass
            rel_pending = os.path.relpath(pending_csv_path, dirs.get("project_root", ""))
            self.log(f"📁 [LƯU VẾT TIẾN TRÌNH] Đã di chuyển CSV dở dang ➔ {rel_pending}")
            if "dừng bot" in error_msg.lower():
                return False
            raise RuntimeError(f"Lỗi tại {failed_scene}: {error_msg}")

        else:
            # Báo cáo tổng kết đợt chạy của file CSV này:
            is_img_mode = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
            media_type = "ảnh" if is_img_mode else "video"
            status_lower = df['Status'].astype(str).str.strip().str.lower()
            done_count = int((status_lower == 'done').sum())
            need_dl_count = int((status_lower == 'rendered_need_download').sum())
            policy_count = int((status_lower == 'policy_blocked').sum())
            pending_count = len(df) - done_count - need_dl_count - policy_count

            self.log(f"\n{'='*55}")
            self.log(f"📊 BÁO CÁO TỔNG KẾT TẬP: '{filename}'")
            self.log(f"   ✅ Đã hoàn tất & tải {media_type}: {done_count}/{len(df)} cảnh")
            if need_dl_count > 0:
                self.log(f"   ⚠️ Đã tạo trên Flow nhưng chưa tải về: {need_dl_count} cảnh (Status: Rendered_Need_Download)")
            if policy_count > 0:
                self.log(f"   🚫 Bị chặn chính sách: {policy_count} cảnh (Status: Policy_Blocked)")
            if pending_count > 0:
                self.log(f"   ❌ Chưa tạo thành công: {pending_count} cảnh (Status: Pending)")
            self.log(f"{'='*55}\n")

            if pending_count > 0 or need_dl_count > 0 or policy_count > 0:
                await self._flush_video_cleaner()
                # Còn cảnh chưa hoàn tất (Pending, Rendered_Need_Download, Policy_Blocked) -> Di chuyển/lưu vào pending tương ứng
                pending_root = dirs.get("pending_images" if is_img_mode else "pending_video", dirs["pending_csv"])
                os.makedirs(pending_root, exist_ok=True)
                pending_csv_path = normalize_path(os.path.join(pending_root, filename))
                self._save_csv_with_retry(df, pending_csv_path)
                if os.path.exists(csv_path) and os.path.abspath(csv_path) != os.path.abspath(pending_csv_path):
                    try:
                        os.remove(csv_path)
                    except Exception:
                        pass
                rel_pending = os.path.relpath(pending_csv_path, dirs.get("project_root", ""))
                unresolved = pending_count + need_dl_count + policy_count
                self.log(f"📁 [LƯU VẾT] File '{filename}' còn {unresolved}/{len(df)} cảnh chưa hoàn thành ➔ Đã lưu vào {rel_pending}")
                if policy_count > 0 and done_count > 0 and not is_img_mode:
                    self.log("   💡 Các cảnh Done đã được xóa logo & lưu sẵn trong thư mục Output. Khi chạy lại tập này, các cảnh Policy_Blocked sẽ tự động được chạy lại (không bỏ qua), hoặc bạn có thể sửa prompt / bấm ghép phim thủ công từ các cảnh đã xong.")
                return False

            else:
                # Tất cả Scene đều Done -> Di chuyển CSV & TXT vào thư mục output (Video hoặc Ảnh)
                is_img_mode = "hình ảnh" in str(getattr(self, 'render_mode', 'Video')).lower()
                episode_out_dir = self._get_episode_output_dir(filename, dirs, render_mode=getattr(self, 'render_mode', 'Video'))
                if not episode_out_dir:
                    episode_out_dir = dirs.get("output_images" if is_img_mode else "output_videos", "")
                os.makedirs(episode_out_dir, exist_ok=True)

                completed_csv_path = os.path.join(episode_out_dir, filename)
                self._save_csv_with_retry(df, completed_csv_path)
                if os.path.exists(csv_path) and os.path.abspath(csv_path) != os.path.abspath(completed_csv_path):
                    try:
                        os.remove(csv_path)
                    except Exception:
                        pass

                # Xóa file trùng trong pending nếu có
                for p_key in ["pending_video", "pending_images", "pending_csv"]:
                    p_base = dirs.get(p_key)
                    if p_base:
                        pending_old = os.path.join(p_base, filename)
                        if os.path.exists(pending_old) and os.path.abspath(pending_old) != os.path.abspath(completed_csv_path):
                            try:
                                os.remove(pending_old)
                            except Exception:
                                pass

                ep_folder_name = os.path.basename(episode_out_dir)
                out_root_name = os.path.basename(dirs.get("output_images" if is_img_mode else "output_videos", ""))
                self.log(f"\n🏆 [HOÀN TẤT] Tất cả {len(df)} Scene đã hoàn thành ➔ {out_root_name}/{ep_folder_name}/{filename}")
                self._move_related_txt(filename, dirs)

                # Chờ Worker xóa logo video xử lý xong trước khi ghép phim
                if not is_img_mode:
                    await self._flush_video_cleaner()

                # Tự động ghép toàn bộ các cảnh thành video hoàn chỉnh (_FULL.mp4) nếu ở chế độ Video và bật tùy chọn ghép
                if not is_img_mode and self.auto_stitch:
                    try:
                        from src.video_stitcher import stitch_episode_videos
                        effective_logo = None
                        if self.auto_overlay_logo:
                            candidate = self.logo_path or get_project_logo_path(self.project_name)
                            if candidate and os.path.isfile(candidate):
                                effective_logo = candidate
                        self.log(f"\n🎬 [TỰ ĐỘNG GHÉP PHIM] Đang ghép tất cả các cảnh thành video hoàn chỉnh...")
                        stitch_ok, stitch_msg, full_vid = stitch_episode_videos(
                            episode_out_dir,
                            logger=self.log,
                            logo_path=effective_logo,
                        )
                        if stitch_ok and full_vid:
                            self.log(f"   ✨ Video FULL đã sẵn sàng: {os.path.basename(full_vid)}")
                    except Exception as stitch_err:
                        self.log(f"   ⚠️ Lỗi tự động ghép video: {stitch_err}")
                elif not is_img_mode:
                    self.log("\nℹ️ [TỰ ĐỘNG GHÉP ĐANG TẮT] Đã giữ nguyên các file Scene_*.mp4 riêng lẻ (không ghép _FULL.mp4).")

                return True

    # ========================================================
    # MAIN: Chạy Bot tự động (Batch hoặc Single)
    # ========================================================

    async def run_batch(self, csv_list, on_file_completed=None, on_all_completed=None, on_credits_exhausted=None):
        """
        Khởi chạy Bot tuần tự cho danh sách file CSV:
        - Mở Chrome 1 lần duy nhất, kết nối Google Flow.
        - Duyệt từng file CSV: xử lý scenes, di chuyển file thành công / lỗi.
        - Giữ Chrome mở sau khi hoàn tất.
        """
        if not csv_list:
            self.log("⚠️ Danh sách file CSV trống!")
            return

        self.log(f"\n🚀 BẮT ĐẦU TIẾN TRÌNH GOOGLE FLOW AUTOMATION ({len(csv_list)} file, Tỉ lệ: {self.aspect_ratio})...")
        dirs = get_project_dirs(self.project_name)

        async with async_playwright() as p:
            profile_dir = os.path.join(DIR_BOT_PROFILES, self.profile_name)

            # Tự động nắn vị trí & kích thước trực tiếp trong Chrome Profile (Preferences)
            patch_chrome_profile_window(profile_dir)

            try:
                browser = await p.chromium.launch_persistent_context(
                    user_data_dir=profile_dir,
                    channel="chrome",
                    headless=False,
                    ignore_default_args=["--enable-automation"],
                    args=[
                        "--disable-blink-features=AutomationControlled",
                    ]
                )
                self.browser = browser
            except Exception as e:
                err_low = str(e).lower()
                if (
                    "opening in existing browser session" in err_low
                    or "profile is already in use" in err_low
                    or "user data directory is already in use" in err_low
                ):
                    msg = (
                        f"Tài khoản Chrome '{self.profile_name}' đang được mở ở một cửa sổ khác "
                        f"(có thể từ lượt chạy trước)."
                    )
                    self.log(f"⚠️ [CHROME ĐANG MỞ] {msg}")
                    raise ProfileInUseError(
                        profile_name=self.profile_name,
                        profile_dir=profile_dir,
                        message=msg,
                    ) from e
                self.log(f"❌ LỖI MỞ CHROME: {e}")
                raise e

            # Dùng luôn tab đầu tiên
            page = browser.pages[0] if browser.pages else await browser.new_page()
            self.page = page

            # Dự phòng: Ép kích thước & vị trí cửa sổ Chrome qua CDP
            try:
                cdp = await page.context.new_cdp_session(page)
                win_info = await cdp.send("Browser.getWindowForTarget")
                await cdp.send("Browser.setWindowBounds", {
                    "windowId": win_info["windowId"],
                    "bounds": {
                        "left": 0,
                        "top": 0,
                        "width": CHROME_WINDOW_WIDTH,
                        "height": CHROME_WINDOW_HEIGHT,
                        "windowState": "normal"
                    }
                })
            except Exception:
                pass  # Không ảnh hưởng hoạt động bot nếu resize thất bại

            try:
                await page.goto(GOOGLE_FLOW_URL)
                page.set_default_timeout(PAGE_DEFAULT_TIMEOUT)

                self.log("📌 Chờ trang tải... Nếu chưa đăng nhập, hãy hoàn tất trên cửa sổ Chrome vừa mở.")

                # Điều hướng đến dự án
                await self._navigate_to_project(page)

                # Chờ editor xuất hiện
                self.log("📌 Chờ giao diện làm việc (.ProseMirror) sẵn sàng...")
                await page.wait_for_selector(SELECTOR_EDITOR, state="visible", timeout=EDITOR_WAIT_TIMEOUT)
                self.log("✅ BƯỚC 1 HOÀN TẤT: Đã mở dự án và tải xong Google Flow Editor!")
            except Exception as nav_err:
                if self._is_browser_gone_error(nav_err):
                    self.log("\n🚫 [TRÌNH DUYỆT BỊ ĐÓNG] Chrome đã bị đóng trong khi khởi động/kết nối Google Flow.")
                    raise BrowserClosedError(
                        message="Trình duyệt Chrome đã bị đóng trong khi khởi động!",
                        remaining_csv=csv_list,
                    )
                raise nav_err

            def _build_remaining_for(file_idx, curr_csv):
                fname = os.path.basename(curr_csv)
                pending_path = normalize_path(os.path.join(dirs["pending_csv"], fname))
                resume_curr = pending_path if os.path.exists(pending_path) else curr_csv
                return [resume_curr] + [f for f in csv_list[file_idx:]]

            # Duyệt từng file CSV trong danh sách
            for idx, csv_path in enumerate(csv_list, start=1):
                if self.stop_checker and self.stop_checker():
                    self.log("\n⏹ [DỪNG BATCH] Đã dừng toàn bộ tiến trình theo yêu cầu của bạn.")
                    return

                # Kiểm tra browser còn sống trước mỗi file (user có thể đóng Chrome giữa chừng)
                if not browser.pages or page.is_closed():
                    remaining = csv_list[idx - 1:]  # Bao gồm file hiện tại chưa chạy
                    self.log(f"\n🚫 [TRÌNH DUYỆT BỊ ĐÓNG] Phát hiện Chrome đã bị đóng trước khi xử lý file [{idx}/{len(csv_list)}].")
                    self.log(f"   Còn {len(remaining)} file CSV chưa được xử lý.")
                    raise BrowserClosedError(
                        message="Trình duyệt Chrome đã bị đóng đột ngột!",
                        remaining_csv=remaining,
                    )

                filename = os.path.basename(csv_path)
                self.log(f"\n========================================================")
                self.log(f"▶️ TIẾN TRÌNH FILE [{idx}/{len(csv_list)}]: {filename}")
                self.log(f"========================================================")

                try:
                    await self._process_csv_scenes(csv_path, dirs, file_idx=idx, total_files=len(csv_list))
                    if on_file_completed:
                        on_file_completed(csv_path)

                except OutOfCreditsError as credits_err:
                    # Hết tín dụng: thông báo GUI để user đổi profile
                    # Truyền thêm danh sách CSV còn lại (chưa chạy) để GUI resume
                    remaining_csv = csv_list[idx:]  # idx đang ở csv hiện tại + 1
                    self.log(f"\n🔴 HẾT TÍN DỤNG! Còn {len(remaining_csv)} file CSV chưa xử lý.")
                    if on_file_completed:
                        on_file_completed(csv_path)
                    if on_credits_exhausted:
                        on_credits_exhausted(credits_err.current_csv, remaining_csv)
                    await self._close_video_cleaner()
                    return  # Dừng batch hiện tại — GUI sẽ resume với profile mới

                except BrowserClosedError as bce:
                    await self._close_video_cleaner()
                    if on_file_completed:
                        on_file_completed(csv_path)
                    if not bce.remaining_csv:
                        bce.remaining_csv = _build_remaining_for(idx, csv_path)
                    raise

                except Exception as file_err:
                    await self._close_video_cleaner()
                    if on_file_completed:
                        on_file_completed(csv_path)
                    if self.stop_checker and self.stop_checker():
                        self.log("⏹ Đã dừng xử lý do nhận lệnh Dừng Bot.")
                        return

                    if self._is_browser_gone_error(file_err):
                        remaining = _build_remaining_for(idx, csv_path)
                        self.log(f"\n🚫 [TRÌNH DUYỆT BỊ ĐÓNG] Chrome đã bị đóng đột ngột khi đang xử lý: {filename}")
                        self.log(f"   Còn {len(remaining)} file CSV chưa hoàn thành (file dở dang đã lưu vào 3_pending_csv).")
                        raise BrowserClosedError(
                            message="Trình duyệt Chrome đã bị đóng đột ngột!",
                            remaining_csv=remaining,
                        )

                    self.log(f"⚠️ Đã dừng xử lý file {filename} do lỗi: {file_err}")
                    raise file_err

                if self.stop_checker and self.stop_checker():
                    await self._close_video_cleaner()
                    self.log("\n⏹ [DỪNG BATCH] Đã dừng toàn bộ tiến trình theo yêu cầu của bạn.")
                    return

            await self._close_video_cleaner()
            self.log("\n🏆 TẤT CẢ CÁC FILE CSV ĐÃ HOÀN TẤT THÀNH CÔNG!")
            self.log("🛑 Trình duyệt được giữ nguyên để bạn xem thành phẩm.")

            if on_all_completed:
                on_all_completed()

            # Giữ browser mở chừng nào trang chưa bị đóng
            try:
                while browser.pages and not page.is_closed():
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                pass
            finally:
                await self._close_video_cleaner()
                self.browser = None
                self.page = None

    async def run(self, csv_path):
        """Điểm vào chạy cho 1 file CSV lẻ (tương thích ngược)."""
        await self.run_batch([csv_path])
