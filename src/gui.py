"""
gui.py — Giao diện CustomTkinter Ultra-Modern Dynamic Dual-Theme (Dark/Light) cho AutoFlow.
Kế thừa ctk.CTk, tích hợp nút chuyển đổi giao diện Dark/Light Mode động chuẩn Pixel-Perfect.
"""
import os
import sys
import shutil
import threading
import asyncio
from datetime import date, datetime

# Đảm bảo import từ src luôn hoạt động dù chạy file trực tiếp
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pandas as pd
import subprocess
import customtkinter as ctk
from tkinter import filedialog, messagebox

from src.config import (
    DEFAULT_PROJECT_NAME,
    DEFAULT_PROFILE_NAME,
    DEFAULT_ASPECT_RATIO,
    DIR_LOGS,
    DIR_PROJECTS,
    DIR_BOT_PROFILES,
    GOOGLE_FLOW_URL,
    DEFAULT_GEMINI_MODEL,
    AVAILABLE_GEMINI_MODELS,
    get_gemini_api_key,
    save_gemini_api_key,
    get_gwr_dir,
    save_gwr_dir,
    get_project_logo_path,
    save_project_logo,
    ensure_base_directories,
    ensure_project_directories,
    get_next_bot_profile,
    get_project_dirs,
    get_bot_profiles,
    patch_chrome_profile_window,
    _slugify_project_name,
    normalize_path,
    write_log,
)
from src.captions import save_caption_from_content
from src.dialogue_summary import save_dialogue_summary
from src.parser import (
    extract_episode_info,
    find_existing_converted_csv,
    make_clipboard_base_name,
    parse_script_to_scenes,
    validate_parsed_scenes,
    validate_script_for_autoflow,
)
from src.bot import (
    FlowBot,
    OutOfCreditsError,
    BrowserClosedError,
    ProfileInUseError,
    close_chrome_for_profile,
)
from src.gemini_generator import generate_episode_script
from src.watermark_remover import check_gwr_installation, remove_videos_batch



# Thiết lập mặc định giao diện Light Mode (nền trắng)
ctk.set_appearance_mode("Light")
ctk.set_default_color_theme("blue")

# ========================================================
# DESIGN SYSTEM — TOKENS DUAL-THEME (Soft Neutral Dark Gray)
# Nền xám đen nhạt trung tính dịu mắt, triệt tiêu hoàn toàn ánh xanh gây mỏi
# ========================================================
DS = {
    # Primary Brand
    "primary": ("#3182CE", "#3B82F6"),
    "primary_hover": ("#2B6CB0", "#2563EB"),
    "primary_light": ("#EBF8FF", "#282E38"),
    "primary_border": ("#BEE3F8", "#384556"),
    
    # AI Accents (Indigo)
    "ai_indigo": ("#667EEA", "#6366F1"),
    "ai_indigo_hover": ("#5A67D8", "#4F46E5"),
    "ai_indigo_light": ("#EBF4FF", "#2B2A38"),
    "ai_purple": ("#764BA2", "#8B5CF6"),
    
    # Backgrounds & Surfaces (Nền xám đen nhạt dịu mắt, không ám xanh)
    "app_bg": ("#F7FAFC", "#1E1F22"),
    "panel_bg": ("#FFFFFF", "#2B2D31"),
    "panel_sub_bg": ("#F8FAFC", "#232428"),
    "hover_surface": ("#EDF2F7", "#35373C"),
    "editor_bg": ("#FFFFFF", "#232428"),
    
    # Typography
    "text_primary": ("#2D3748", "#F2F3F5"),
    "text_secondary": ("#718096", "#949BA4"),
    "text_muted": ("#A0AEC0", "#6D737F"),
    "text_on_primary": "#FFFFFF",
    
    # Borders
    "border": ("#E2E8F0", "#3B3D42"),
    "border_strong": ("#CBD5E0", "#4E5058"),
    "focus_ring": ("#90CDF4", "#3B82F6"),
    
    # Status Colors
    "success": ("#48BB78", "#10B981"),
    "success_bg": ("#F0FFF4", "#1E3329"),
    "success_text": ("#22543D", "#A7F3D0"),
    
    "warning": ("#ED8936", "#F59E0B"),
    "warning_hover": ("#DD6B20", "#D97706"),
    "warning_bg": ("#FFFAF0", "#382D1D"),
    "warning_text": ("#C05621", "#FDE68A"),
    
    "error": ("#E53E3E", "#EF4444"),
    "error_hover": ("#C53030", "#DC2626"),
    "error_bg": ("#FFF5F5", "#381E24"),
    "error_text": ("#9B2C2C", "#FECACA"),
    
    "info": ("#3182CE", "#3B82F6"),
    "info_bg": ("#EBF8FF", "#202A38"),
    "info_text": ("#2B6CB0", "#93C5FD"),

    # Console Terminal
    "console_bg": ("#0F172A", "#18191C"),
    "console_text": ("#34D399", "#34D399"),
    "console_border": ("#1E293B", "#2E3035")
}


class App(ctk.CTk):
    def __init__(self):
        super().__init__()

        self.title("AutoFlow Studio Pro — Google Flow Automation")

        # Thiết lập cửa sổ mở toàn màn hình (Maximized) ngay khi khởi động
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        self.geometry(f"{screen_width}x{screen_height}+0+0")
        self.minsize(1040, 760)
        self.configure(fg_color=DS["app_bg"])
        self.after(50, self._maximize_window)

        # Cờ dừng khẩn cấp cho Bot & mã phiên chạy hiện tại
        self.stop_bot_event = threading.Event()
        self._bot_run_id = 0

        
        # ==============================
        # Load / Save persistent settings
        # ==============================
        import json, os
        SETTINGS_PATH = os.path.expanduser('~/.gemini_gui_settings.json')
        # Initialize Tkinter variables BEFORE loading settings
        self.project_name = ctk.StringVar()
        self.selected_profile_name = ctk.StringVar()
        self.video_model = ctk.StringVar()
        self.aspect_ratio = ctk.StringVar()
        self.auto_stitch_video_on_finish = ctk.BooleanVar()
        self.auto_remove_watermark = ctk.BooleanVar()
        self.auto_overlay_logo = ctk.BooleanVar()
        self.auto_switch_profile_on_credits = ctk.BooleanVar()

        def _load_settings():
            if os.path.exists(SETTINGS_PATH):
                try:
                    with open(SETTINGS_PATH, 'r', encoding='utf-8') as f:
                        return json.load(f)
                except Exception:
                    return {}
            return {}

        def _apply_loaded_settings():
            cfg = _load_settings()
            # Apply known keys if they exist
            if 'project_name' in cfg:
                self.project_name.set(cfg['project_name'])
            if 'selected_profile_name' in cfg:
                self.selected_profile_name.set(cfg['selected_profile_name'])
            if 'video_model' in cfg:
                self.video_model.set(cfg['video_model'])
            if 'aspect_ratio' in cfg:
                self.aspect_ratio.set(cfg['aspect_ratio'])
            if 'auto_stitch_video_on_finish' in cfg:
                self.auto_stitch_video_on_finish.set(bool(cfg['auto_stitch_video_on_finish']))
            if 'auto_remove_watermark' in cfg:
                self.auto_remove_watermark.set(bool(cfg['auto_remove_watermark']))
            if 'auto_overlay_logo' in cfg:
                self.auto_overlay_logo.set(bool(cfg['auto_overlay_logo']))
            if 'auto_switch_profile_on_credits' in cfg:
                self.auto_switch_profile_on_credits.set(bool(cfg['auto_switch_profile_on_credits']))
        
        # Apply settings after variables are created
        _apply_loaded_settings()

        # Save settings on exit
        def _save_settings():
            cfg = {
                'project_name': self.project_name.get(),
                'selected_profile_name': self.selected_profile_name.get(),
                'video_model': self.video_model.get(),
                'aspect_ratio': self.aspect_ratio.get(),
                'auto_stitch_video_on_finish': self.auto_stitch_video_on_finish.get(),
                'auto_remove_watermark': self.auto_remove_watermark.get(),
                'auto_overlay_logo': self.auto_overlay_logo.get(),
                'auto_switch_profile_on_credits': self.auto_switch_profile_on_credits.get(),
            }
            try:
                with open(SETTINGS_PATH, 'w', encoding='utf-8') as f:
                    json.dump(cfg, f, ensure_ascii=False, indent=2)
            except Exception as e:
                self.log(f"⚠️ Lỗi lưu cấu hình: {e}")

        # Hook into window close event
        original_destroy = self.destroy
        def _on_close():
            _save_settings()
            original_destroy()
        self.destroy = _on_close
        self.protocol("WM_DELETE_WINDOW", _on_close)

        self.gemini_api_key = ctk.StringVar(value=get_gemini_api_key())
        self.gemini_model = ctk.StringVar(value=DEFAULT_GEMINI_MODEL)
        self.ai_ep_id = ctk.StringVar(value="")
        self.ai_topic = ctk.StringVar(value="")
        self.ai_notes = ctk.StringVar(value="")
        self.ai_script_type = ctk.StringVar(value="video")
        self.ai_script_type_display = ctk.StringVar(value="🎬 Kịch Bản Video")
        self.ai_is_generating = False
        self.ai_stop_event = threading.Event()
        self.show_api_key = False

        # Khởi tạo thư mục gốc (projects/, bot_profiles/, logs/)
        ensure_base_directories()

        # Đọc danh sách profile bot
        self.profile_names = get_bot_profiles()
        self.selected_profile_name = ctk.StringVar(
            value=self.profile_names[0] if self.profile_names else DEFAULT_PROFILE_NAME
        )
        self.auto_switch_profile_on_credits = ctk.BooleanVar(value=True)
        self.auto_stitch_video_on_finish = ctk.BooleanVar(value=True)
        self.auto_remove_watermark = ctk.BooleanVar(value=True)
        self.gwr_dir_var = ctk.StringVar(value=get_gwr_dir())
        self.auto_overlay_logo = ctk.BooleanVar(value=True)
        self.project_logo_var = ctk.StringVar(value=get_project_logo_path(DEFAULT_PROJECT_NAME))

        # Tỉ lệ khung hình mặc định là 9:16
        self.aspect_ratio = ctk.StringVar(value=DEFAULT_ASPECT_RATIO)
        self.image_ratio = ctk.StringVar(value="9:16")
        self.video_ratio = ctk.StringVar(value="9:16")

        # Biến Preset Cấu hình Google Flow (mô phỏng theo web Google Flow)
        self.flow_mode = ctk.StringVar(value="Video")
        self.image_model = ctk.StringVar(value="Nano Banana Pro")
        self.video_model = ctk.StringVar(value="Omni 1.1 Flash")
        self.flow_model = self.video_model  # alias tương thích ngược
        self.flow_res = ctk.StringVar(value="720p")
        self.flow_duration = ctk.StringVar(value="8s")
        self.flow_count = ctk.StringVar(value="x1")
        self.btn_flow_res = None
        self.btn_flow_duration = None
        self.btn_flow_count = None
        self.lbl_flow_summary = None
        self.console_textbox = None
        self.ratio_segmented = None
        self.profile_badge = None

        # Biến dự án & đường dẫn
        self.project_name = ctk.StringVar(value=DEFAULT_PROJECT_NAME)
        self._last_synced_project = DEFAULT_PROJECT_NAME
        self.project_combo = None

        # Khởi tạo thư mục cho dự án mặc định
        dirs = ensure_project_directories(DEFAULT_PROJECT_NAME)
        self._current_dirs = dirs
        self._save_project_display_name(dirs["project_root"], DEFAULT_PROJECT_NAME)

        default_txt = dirs["input_txt"]
        default_csv = dirs["converted_csv"]

        self.path_a = ctk.StringVar(value=default_txt)
        self.path_b = ctk.StringVar(value=default_csv)

        self._create_widgets()

    # ========================================================
    # TIỆN ÍCH: Lấy thư mục dự án hiện tại & Theme Switcher
    # ========================================================

    def _get_current_project_dirs(self):
        """Lấy và tạo thư mục cho dự án hiện tại (theo ô nhập tên dự án)."""
        proj_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME
        dirs = ensure_project_directories(proj_name)
        self._current_dirs = dirs
        return dirs

    def _on_profile_change(self, new_val):
        """Cập nhật khi đổi profile."""
        if hasattr(self, 'profile_badge') and self.profile_badge:
            self.profile_badge.configure(text=f"👤 Profile: {new_val}")

    def _refresh_profile_list(self):
        """Quét lại danh sách bot_profiles/ và cập nhật ComboBox tài khoản.
        Hữu ích khi người dùng thêm profile Chrome mới trong lúc app đang chạy.
        """
        new_profiles = get_bot_profiles()
        if not new_profiles:
            new_profiles = [DEFAULT_PROFILE_NAME]
        self.profile_names = new_profiles
        if hasattr(self, 'profile_combo') and self.profile_combo:
            self.profile_combo.configure(values=new_profiles)
            # Giữ profile đang chọn nếu vẫn còn trong danh sách mới, nếu không thì chọn đầu tiên
            current = self.selected_profile_name.get()
            if current not in new_profiles:
                self.selected_profile_name.set(new_profiles[0])
                self.profile_combo.set(new_profiles[0])
        self.log(f"🔄 Đã làm mới danh sách profile: {len(new_profiles)} profile(s) — {', '.join(new_profiles)}")

    def _save_project_display_name(self, project_root, display_name):
        """Lưu tên hiển thị tiếng Việt gốc của dự án vào .project_name.txt để dropdown nhận diện chính xác."""
        if not project_root or not display_name:
            return
        try:
            meta_file = os.path.join(project_root, ".project_name.txt")
            with open(meta_file, "w", encoding="utf-8") as mf:
                mf.write(display_name.strip())
        except Exception:
            pass

    def _get_available_projects(self):
        """Quét các thư mục trong projects/ và trả về danh sách tên dự án hiển thị (không trùng lặp)."""
        os.makedirs(DIR_PROJECTS, exist_ok=True)
        default_slug = _slugify_project_name(DEFAULT_PROJECT_NAME)
        seen_slugs = {default_slug}
        projects = [DEFAULT_PROJECT_NAME]

        try:
            for folder in sorted(os.listdir(DIR_PROJECTS)):
                folder_path = os.path.join(DIR_PROJECTS, folder)
                if not os.path.isdir(folder_path) or folder in seen_slugs:
                    continue
                meta_file = os.path.join(folder_path, ".project_name.txt")
                display_name = None
                if os.path.isfile(meta_file):
                    try:
                        with open(meta_file, "r", encoding="utf-8") as mf:
                            txt = mf.read().strip()
                            if txt:
                                display_name = txt
                    except Exception:
                        pass

                # For new CSV files, show total scenes and an estimated credit usage
                if not is_pending:
                    try:
                        df_temp = pd.read_csv(full_path)
                        total_scenes = len(df_temp)
                        # Simple heuristic: 10 credits per scene (adjust as needed)
                        est_credits = total_scenes * 10
                        detail_label = f"{filename}  ({total_scenes} cảnh · ~{est_credits} credits)"
                    except Exception:
                        pass
                if not display_name:
                    display_name = folder.replace("_", " ")
                seen_slugs.add(folder)
                projects.append(display_name)
        except Exception:
            pass

        cur = self.project_name.get().strip() if hasattr(self, "project_name") else ""
        if cur and _slugify_project_name(cur) not in seen_slugs:
            projects.append(cur)
        return projects

    def _find_chrome_executable(self):
        """Tìm đường dẫn file thực thi Google Chrome trên máy."""
        which_chrome = shutil.which("chrome") or shutil.which("chrome.exe") or shutil.which("google-chrome")
        if which_chrome and os.path.isfile(which_chrome):
            return which_chrome
        candidates = [
            os.path.expanduser("~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            os.path.join(os.environ.get("PROGRAMFILES", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"), "Google", "Chrome", "Application", "chrome.exe"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
        ]
        for path in candidates:
            if path and os.path.isfile(path):
                return path
        return None

    def action_open_chrome_profile(self):
        """Mở trình duyệt Chrome bằng đúng Profile đang chọn để đăng nhập hoặc kiểm tra tín dụng."""
        if hasattr(self, "btn_run_bot") and self.btn_run_bot and self.btn_run_bot.cget("state") == "disabled":
            messagebox.showwarning(
                "Bot Đang Chạy",
                "Bot đang hoạt động! Hãy đợi Bot chạy xong hoặc bấm Dừng Bot trước khi mở Profile thủ công.",
            )
            return

        chrome_exe = self._find_chrome_executable()
        if not chrome_exe:
            messagebox.showerror(
                "Không Tìm Thấy Chrome",
                "Không tìm thấy Google Chrome trên máy. Vui lòng kiểm tra lại cài đặt Chrome.",
            )
            return

        profile_name = self.selected_profile_name.get().strip() or DEFAULT_PROFILE_NAME
        profile_dir = os.path.abspath(os.path.join(DIR_BOT_PROFILES, profile_name))
        os.makedirs(profile_dir, exist_ok=True)
        patch_chrome_profile_window(profile_dir)

        try:
            subprocess.Popen(
                [
                    chrome_exe,
                    f"--user-data-dir={profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    GOOGLE_FLOW_URL,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.log(
                f"🌐 Đã mở Chrome cho Profile '{profile_name}' ({GOOGLE_FLOW_URL}).\n"
                f"   👉 Đăng nhập / kiểm tra tín dụng xong hãy đóng cửa sổ Chrome đó (hoặc bấm Run Bot để tool tự đóng hộ)."
            )
        except Exception as e:
            messagebox.showerror("Lỗi Mở Chrome", f"Không thể mở Chrome Profile '{profile_name}':\n{e}")

    def _on_project_name_changed(self, value_or_event=None):
        """Gọi khi user chọn từ Dropdown Dự án hoặc gõ tên mới (Enter / FocusOut).
        Tự động tạo thư mục dự án, lưu tên hiển thị, cập nhật path_a, path_b và làm mới danh sách CSV.
        """
        if isinstance(value_or_event, str) and value_or_event.strip():
            new_name = value_or_event.strip()
            self.project_name.set(new_name)
        else:
            new_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME

        if not self.project_name.get().strip():
            self.project_name.set(new_name)

        # Tránh refresh thừa khi FocusOut mà tên không đổi
        is_event = value_or_event is not None and not isinstance(value_or_event, str)
        if is_event and new_name == getattr(self, "_last_synced_project", None):
            return

        self._last_synced_project = new_name

        # Tạo thư mục nếu chưa có & lưu tên hiển thị
        dirs = ensure_project_directories(new_name)
        self._current_dirs = dirs
        self._save_project_display_name(dirs["project_root"], new_name)

        # Cập nhật danh sách dropdown nếu vừa tạo dự án mới
        if hasattr(self, "project_combo") and self.project_combo:
            self.project_combo.configure(values=self._get_available_projects())

        # Cập nhật path_a (input_txt) và path_b (converted_csv)
        self.path_a.set(normalize_path(dirs["input_txt"]))
        self.path_b.set(normalize_path(dirs["converted_csv"]))

        # Làm mới danh sách CSV ở Tab 2 và Tab 3 & Logo dự án
        self._refresh_project_logo_status()
        self.refresh_bot_targets()
        self.refresh_pipeline_csv_list()

    def _maximize_window(self):
        """Mở rộng cửa sổ toàn màn hình (Maximized)."""
        try:
            self.state("zoomed")
        except Exception:
            try:
                self.attributes("-zoomed", True)
            except Exception:
                pass

    def _toggle_theme(self):
        """Chuyển đổi giao diện động giữa Dark Mode và Light Mode."""
        if self.theme_switch.get() == 1:
            ctk.set_appearance_mode("Dark")
            self.theme_switch.configure(text="🌙 Dark Mode")
        else:
            ctk.set_appearance_mode("Light")
            self.theme_switch.configure(text="☀️ Light Mode")

    def action_reset_tool(self):
        """Khởi động lại toàn bộ tool: Tắt ứng dụng hiện tại và tự động khởi chạy lại ngay lập tức."""
        from tkinter import messagebox
        if not messagebox.askyesno(
            "⚡ Khởi Động Lại Tool",
            "Bạn có chắc muốn đóng và khởi động lại ứng dụng AutoFlow Studio?\n\n"
            "• Dừng Bot an toàn nếu đang chạy\n"
            "• Đóng cửa sổ hiện tại và tự động mở lại ứng dụng mới ngay lập tức",
            icon="question"
        ):
            return

        # 1. Dừng Bot nếu đang chạy dở dang
        if getattr(self, '_bot_running', False):
            try:
                self.action_stop_bot()
            except Exception:
                pass

        # 2. Chuẩn bị tiến trình mới độc lập
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"

        creationflags = 0
        if sys.platform == "win32":
            if "pythonw" in os.path.basename(sys.executable).lower():
                creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            else:
                creationflags = subprocess.CREATE_NEW_CONSOLE

        try:
            subprocess.Popen(
                [sys.executable, "-m", "src.main"],
                cwd=project_root,
                env=env,
                creationflags=creationflags
            )
        except Exception as e:
            messagebox.showerror("❌ Lỗi Khởi Động Lại", f"Không thể khởi chạy lại ứng dụng:\n{e}")
            return

        # 3. Hủy cửa sổ hiện tại và thoát tiến trình cũ
        try:
            self.destroy()
        except Exception:
            pass
        os._exit(0)

    # ========================================================
    # TẠO GIAO DIỆN CHUẨN SAAS BLUE PROFESSIONAL
    # ========================================================

    def _create_widgets(self):
        # 0. HEADER BAR — Thanh điều hướng hiện đại, tinh tế
        header_frame = ctk.CTkFrame(
            self,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12,
            height=60
        )
        header_frame.pack(fill="x", padx=18, pady=(14, 8))
        header_frame.pack_propagate(False)

        # Tiêu đề ứng dụng bên trái
        title_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        title_box.pack(side="left", padx=16)

        title_label = ctk.CTkLabel(
            title_box,
            text="✨ AUTOFLOW STUDIO PRO",
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            text_color=DS["text_primary"]
        )
        title_label.pack(side="left")

        sub_badge = ctk.CTkLabel(
            title_box,
            text="v2.0 PRO",
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["primary_light"],
            text_color=DS["primary"],
            corner_radius=6,
            padx=8,
            pady=3
        )
        sub_badge.pack(side="left", padx=(10, 0))

        # Nhóm điều khiển bên phải (Reset & Theme Switch) - pack TRƯỚC để luôn hiển thị đầy đủ trên mọi độ phân giải
        right_header = ctk.CTkFrame(header_frame, fg_color="transparent")
        right_header.pack(side="right", padx=16)

        # Nút Reset Tool
        ctk.CTkButton(
            right_header,
            text="⚡ Reset Tool",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            width=100,
            height=32,
            fg_color=("#e74c3c", "#c0392b"),
            hover_color=("#c0392b", "#a93226"),
            text_color="#FFFFFF",
            corner_radius=8,
            command=self.action_reset_tool
        ).pack(side="left", padx=(0, 12))

        # Nút bật/tắt Dark Mode (Mặc định Light Mode - nền trắng)
        self.theme_switch = ctk.CTkSwitch(
            right_header,
            text="☀️ Light Mode",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"],
            progress_color=DS["primary"][0],
            command=self._toggle_theme,
            onvalue=1,
            offvalue=0
        )
        self.theme_switch.pack(side="left")
        self.theme_switch.deselect()

        # Nhóm Cấu hình Nhanh ở giữa Header (Tài khoản & Dự án)
        center_box = ctk.CTkFrame(header_frame, fg_color="transparent")
        center_box.pack(side="left", padx=(14, 0))

        # 1. Chọn Profile Chrome + Làm mới + Mở Chrome
        ctk.CTkLabel(
            center_box,
            text="👤 Tài khoản:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(side="left", padx=(0, 4))

        self.profile_combo = ctk.CTkComboBox(
            center_box,
            values=self.profile_names,
            variable=self.selected_profile_name,
            command=self._on_profile_change,
            width=125,
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            button_color=DS["primary"],
            button_hover_color=DS["primary_hover"],
            dropdown_fg_color=DS["panel_bg"],
            dropdown_hover_color=DS["primary"],
            dropdown_text_color=DS["text_primary"],
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.profile_combo.pack(side="left", padx=(0, 4))

        # Nút làm mới danh sách profile (gọn dạng icon)
        ctk.CTkButton(
            center_box,
            text="🔄",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            width=32,
            height=32,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8,
            command=self._refresh_profile_list
        ).pack(side="left", padx=(0, 4))

        # Nút mở nhanh Chrome với Profile đang chọn để đăng nhập / xem tín dụng
        ctk.CTkButton(
            center_box,
            text="🌐 Mở Chrome",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            width=96,
            height=32,
            fg_color=DS["primary_light"],
            text_color=DS["primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["primary_border"],
            border_width=1,
            corner_radius=8,
            command=self.action_open_chrome_profile
        ).pack(side="left", padx=(0, 12))

        # 2. Chọn / Nhập Tên Dự án Google Flow (Dropdown tự quét projects/ + cho gõ tên mới)
        ctk.CTkLabel(
            center_box,
            text="📁 Dự án:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(side="left", padx=(0, 4))

        self.project_combo = ctk.CTkComboBox(
            center_box,
            values=self._get_available_projects(),
            variable=self.project_name,
            command=self._on_project_name_changed,
            width=165,
            height=32,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            button_color=DS["primary"],
            button_hover_color=DS["primary_hover"],
            dropdown_fg_color=DS["panel_bg"],
            dropdown_hover_color=DS["primary"],
            dropdown_text_color=DS["text_primary"],
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.project_combo.pack(side="left")
        if hasattr(self.project_combo, "_entry"):
            self.project_combo._entry.bind("<FocusOut>", self._on_project_name_changed)
            self.project_combo._entry.bind("<Return>", self._on_project_name_changed)

        # --------------------------------------------------------
        # HỆ THỐNG TAB CHÍNH (TABVIEW)
        # --------------------------------------------------------
        self.tabview = ctk.CTkTabview(
            self,
            corner_radius=12,
            fg_color="transparent",
            segmented_button_selected_color=DS["primary"][0],
            segmented_button_selected_hover_color=DS["primary_hover"][0],
            segmented_button_unselected_color=DS["panel_bg"],
            segmented_button_unselected_hover_color=DS["hover_surface"],
            segmented_button_fg_color=DS["hover_surface"],
            text_color=DS["text_primary"]
        )
        self.tabview.pack(fill="both", expand=True, padx=18, pady=(0, 10))

        self.tab_ai = self.tabview.add("✍️ Biên Kịch Gemini AI")
        self.tab_pipeline = self.tabview.add("📑  Kịch Bản & CSV")
        self.tab_bot = self.tabview.add("🤖  Google Flow Bot")

        self._build_tab_ai()
        self._build_tab_pipeline()
        self._build_tab_bot()

        dev_tab = os.environ.get("AUTOFLOW_DEV_TAB")
        if dev_tab:
            try:
                self.tabview.set(dev_tab)
            except Exception:
                pass

    # ========================================================
    # XÂY DỰNG GIAO DIỆN TỪNG TAB
    # ========================================================

    def _build_tab_ai(self):
        """Xây dựng giao diện Tab 1: Biên Kịch AI với bố cục 2 Cột chuẩn Desktop SaaS."""
        # Khung chứa 2 Cột: Cột Trái Cấu hình 2.5 phần (25%), Cột Phải 7.5 phần (75%)
        # uniform="ai_cols" khóa cứng tỉ lệ 2.5 : 7.5 chuẩn đồng bộ với Tab Google Flow Bot
        ai_grid = ctk.CTkFrame(self.tab_ai, fg_color="transparent")
        ai_grid.pack(fill="both", expand=True, padx=2, pady=2)
        ai_grid.grid_columnconfigure(0, weight=1, uniform="ai_cols", minsize=260)  # Cột Trái: Cấu hình (2.5 phần)
        ai_grid.grid_columnconfigure(1, weight=3, uniform="ai_cols", minsize=600)  # Cột Phải: Soạn thảo (7.5 phần)
        ai_grid.grid_rowconfigure(0, weight=1)

        # ========================================================
        # PANEL 1: CẤU HÌNH KỊCH BẢN (CỘT TRÁI)
        # ========================================================
        left_card = ctk.CTkFrame(
            ai_grid,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        # Tiêu đề Panel 1
        p1_title_box = ctk.CTkFrame(left_card, fg_color="transparent")
        p1_title_box.pack(fill="x", padx=16, pady=(14, 10))
        ctk.CTkLabel(
            p1_title_box,
            text="⚙️ CẤU HÌNH KỊCH BẢN",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=DS["primary"]
        ).pack(side="left")

        ai_badge = ctk.CTkLabel(
            p1_title_box,
            text="GEMINI AI",
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["ai_indigo_light"],
            text_color=DS["ai_indigo"],
            corner_radius=4,
            padx=6,
            pady=2
        )
        ai_badge.pack(side="right")

        # 1. API Key Field
        ctk.CTkLabel(
            left_card,
            text="Gemini API Key:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        key_box = ctk.CTkFrame(left_card, fg_color="transparent")
        key_box.pack(fill="x", padx=16, pady=(0, 8))

        self.entry_gemini_key = ctk.CTkEntry(
            key_box,
            textvariable=self.gemini_api_key,
            show="*" if not self.show_api_key else "",
            height=34,
            font=ctk.CTkFont(family="Consolas", size=11),
            placeholder_text="Dán Google Gemini API Key...",
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.entry_gemini_key.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_toggle_key = ctk.CTkButton(
            key_box,
            text="👁️",
            width=34,
            height=34,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8,
            command=self._toggle_show_api_key
        )
        self.btn_toggle_key.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            key_box,
            text="Lưu",
            width=58,
            height=34,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=DS["primary"],
            hover_color=DS["primary_hover"],
            corner_radius=8,
            command=self.action_save_api_key
        ).pack(side="left")

        # Badge trạng thái Key
        has_key = bool(self.gemini_api_key.get().strip())
        self.lbl_key_status = ctk.CTkLabel(
            left_card,
            text="● Đã nạp Gemini API Key" if has_key else "⚠️ Chưa có API Key",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["success"] if has_key else DS["error"]
        )
        self.lbl_key_status.pack(anchor="w", padx=16, pady=(0, 8))

        # 1.5. Loại kịch bản AI cần tạo: Video vs Bài Viết Ảnh
        ctk.CTkLabel(
            left_card,
            text="Loại Kịch bản AI:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        self.ai_type_segmented = ctk.CTkSegmentedButton(
            left_card,
            values=["🎬 Kịch Bản Video", "🖼 Bài Viết (Ảnh)"],
            variable=self.ai_script_type_display,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=32,
            command=self._on_ai_script_type_changed
        )
        self.ai_type_segmented.pack(fill="x", padx=16, pady=(0, 8))

        # 2. Model Selection
        ctk.CTkLabel(
            left_card,
            text="AI Model:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        self.combo_gemini_model = ctk.CTkComboBox(
            left_card,
            values=AVAILABLE_GEMINI_MODELS,
            variable=self.gemini_model,
            height=34,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            button_color=DS["primary"],
            button_hover_color=DS["primary_hover"],
            dropdown_fg_color=DS["panel_bg"],
            dropdown_hover_color=DS["primary"],
            dropdown_text_color=DS["text_primary"],
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.combo_gemini_model.pack(fill="x", padx=16, pady=(0, 8))

        # 3. Episode ID
        ctk.CTkLabel(
            left_card,
            text="Mã Tập (Episode ID):",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        self.entry_ai_ep = ctk.CTkEntry(
            left_card,
            textvariable=self.ai_ep_id,
            height=34,
            placeholder_text="Ví dụ: 009",
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.entry_ai_ep.pack(fill="x", padx=16, pady=(0, 8))

        # 4. Topic Name
        ctk.CTkLabel(
            left_card,
            text="Chủ đề / Tên tập:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        self.entry_ai_topic = ctk.CTkEntry(
            left_card,
            textvariable=self.ai_topic,
            height=34,
            placeholder_text="Ví dụ: Bữa cơm trưa ngày mưa dầm...",
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.entry_ai_topic.pack(fill="x", padx=16, pady=(0, 8))

        # 5. Ghi chú thêm
        ctk.CTkLabel(
            left_card,
            text="Ghi chú nhân vật & bối cảnh:",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=16, pady=(2, 2))

        self.entry_ai_notes = ctk.CTkEntry(
            left_card,
            textvariable=self.ai_notes,
            height=34,
            placeholder_text="Bối cảnh Era, đạo cụ đặc biệt...",
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.entry_ai_notes.pack(fill="x", padx=16, pady=(0, 12))

        # Nhóm nút Tạo / Dừng
        act_box = ctk.CTkFrame(left_card, fg_color="transparent")
        act_box.pack(fill="x", padx=16, pady=(0, 10))

        self.btn_ai_generate = ctk.CTkButton(
            act_box,
            text="✨ TẠO KỊCH BẢN",
            height=40,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["primary"],
            hover_color=DS["primary_hover"],
            corner_radius=8,
            command=self.action_generate_ai_script
        )
        self.btn_ai_generate.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.btn_ai_stop = ctk.CTkButton(
            act_box,
            text="⏹ Dừng",
            width=70,
            height=40,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=DS["error"],
            hover_color=DS["error_hover"],
            state="disabled",
            corner_radius=8,
            command=self.action_stop_ai_script
        )
        self.btn_ai_stop.pack(side="right")

        # Khung Trạng thái kết nối AI
        status_box = ctk.CTkFrame(
            left_card,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        status_box.pack(fill="x", padx=16, pady=(0, 16))

        self.ai_status_label = ctk.CTkLabel(
            status_box,
            text="Trạng thái: Sẵn sàng tạo kịch bản từ Kho tri thức V10.6",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["primary"],
            anchor="w",
            wraplength=225
        )
        self.ai_status_label.pack(fill="x", padx=10, pady=8)

        # ========================================================
        # PANEL 2: SOẠN THẢO KỊCH BẢN (CỘT PHẢI)
        # ========================================================
        right_card = ctk.CTkFrame(
            ai_grid,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        # Toolbar Editor
        p2_head = ctk.CTkFrame(right_card, fg_color="transparent")
        p2_head.pack(fill="x", padx=16, pady=(12, 6))

        ctk.CTkLabel(
            p2_head,
            text="📝  SOẠN THẢO KỊCH BẢN (SCRIPT EDITOR)",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=DS["text_primary"]
        ).pack(side="left")

        # Nút công cụ định dạng Bold, Italic, Format Prompt
        tb_box = ctk.CTkFrame(p2_head, fg_color="transparent")
        tb_box.pack(side="right")

        btn_b = ctk.CTkButton(
            tb_box,
            text="B",
            width=28,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=DS["panel_sub_bg"],
            hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._format_editor_bold
        )
        btn_b.pack(side="left", padx=2)

        btn_i = ctk.CTkButton(
            tb_box,
            text="I",
            width=28,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold", slant="italic"),
            fg_color=DS["panel_sub_bg"],
            hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._format_editor_italic
        )
        btn_i.pack(side="left", padx=2)

        btn_fmt = ctk.CTkButton(
            tb_box,
            text="Format Prompt",
            width=95,
            height=26,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color=DS["panel_sub_bg"],
            hover_color=DS["hover_surface"],
            text_color=DS["primary"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._format_editor_prompt
        )
        btn_fmt.pack(side="left", padx=(4, 0))

        # Textbox soạn thảo kịch bản
        self.ai_script_textbox = ctk.CTkTextbox(
            right_card,
            wrap="word",
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=DS["editor_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            corner_radius=8
        )
        self.ai_script_textbox.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        self.ai_script_textbox.bind("<KeyRelease>", self._update_editor_counts)

        # Footer Editor Card: Bộ đếm & Nút Xác Nhận
        p2_foot = ctk.CTkFrame(right_card, fg_color="transparent")
        p2_foot.pack(fill="x", padx=16, pady=(0, 14))

        self.ai_char_count_label = ctk.CTkLabel(
            p2_foot,
            text="Độ dài: 0 ký tự  •  0 Scene",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=DS["text_secondary"]
        )
        self.ai_char_count_label.pack(side="left")

        self.btn_ai_export = ctk.CTkButton(
            p2_foot,
            text="✓  XÁC NHẬN KỊCH BẢN ➔ LƯU TXT & XUẤT CSV",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["primary"],
            hover_color=DS["primary_hover"],
            height=40,
            corner_radius=8,
            command=self.action_export_ai_script
        )
        self.btn_ai_export.pack(side="right")

    # ========================================================
    # TIỆN ÍCH SOẠN THẢO KỊCH BẢN (TOOLBAR HELPERS)
    # ========================================================

    def _format_editor_bold(self):
        """Bọc text được chọn trong editor bằng **text** (Bold)."""
        try:
            sel_first = self.ai_script_textbox.index("sel.first")
            sel_last = self.ai_script_textbox.index("sel.last")
            sel_text = self.ai_script_textbox.get(sel_first, sel_last)
            if sel_text:
                self.ai_script_textbox.delete(sel_first, sel_last)
                self.ai_script_textbox.insert(sel_first, f"**{sel_text}**")
        except Exception:
            pass

    def _format_editor_italic(self):
        """Bọc text được chọn trong editor bằng *text* (Italic)."""
        try:
            sel_first = self.ai_script_textbox.index("sel.first")
            sel_last = self.ai_script_textbox.index("sel.last")
            sel_text = self.ai_script_textbox.get(sel_first, sel_last)
            if sel_text:
                self.ai_script_textbox.delete(sel_first, sel_last)
                self.ai_script_textbox.insert(sel_first, f"*{sel_text}*")
        except Exception:
            pass

    def _format_editor_prompt(self):
        """Chuẩn hóa cấu trúc và khoảng trắng giữa các phân cảnh."""
        try:
            content = self.ai_script_textbox.get("1.0", "end-1c")
            if content.strip():
                import re
                cleaned = re.sub(r'\n{3,}', '\n\n', content.strip())
                self.ai_script_textbox.delete("1.0", "end")
                self.ai_script_textbox.insert("1.0", cleaned)
                self._update_editor_counts()
                self.log("Đã chuẩn hóa định dạng văn bản kịch bản.")
        except Exception:
            pass

    def _update_editor_counts(self, event=None):
        """Cập nhật số ký tự và số scene hợp lệ trong editor theo thời gian thực."""
        try:
            content = self.ai_script_textbox.get("1.0", "end-1c")
            char_cnt = len(content)
            import re
            scenes = re.findall(r'(?i)scene\s*\d+', content)
            scene_cnt = len(scenes)
            if hasattr(self, 'ai_char_count_label'):
                self.ai_char_count_label.configure(
                    text=f"Độ dài: {char_cnt:,} ký tự  •  {scene_cnt} Scene"
                )
        except Exception:
            pass

    def _build_tab_pipeline(self):
        """Xây dựng giao diện Tab 2: Quản lý & Bóc tách Kịch bản CSV thủ công."""
        card_pipeline = ctk.CTkFrame(self.tab_pipeline, fg_color="transparent")
        card_pipeline.pack(fill="both", expand=True, padx=4, pady=4)

        # Panel Thao tác nhanh phía trên
        top_action_panel = ctk.CTkFrame(
            card_pipeline,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        top_action_panel.pack(fill="x", pady=(0, 10))

        # Tiêu đề
        ctk.CTkLabel(
            top_action_panel,
            text="📑  BÓC TÁCH KỊCH BẢN",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=DS["primary"]
        ).pack(anchor="w", padx=16, pady=(12, 8))

        # ── Hàng 2 nút chính 50/50 ──
        main_btn_row = ctk.CTkFrame(top_action_panel, fg_color="transparent")
        main_btn_row.pack(fill="x", padx=16, pady=(0, 12))
        main_btn_row.grid_columnconfigure(0, weight=1)
        main_btn_row.grid_columnconfigure(1, weight=1)

        self.btn_paste = ctk.CTkButton(
            main_btn_row,
            text="📋  Dán Clipboard",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["primary"],
            hover_color=DS["primary_hover"],
            text_color="#FFFFFF",
            height=44,
            corner_radius=8,
            command=self.action_paste_clipboard
        )
        self.btn_paste.grid(row=0, column=0, sticky="ew", padx=(0, 6))

        # Trạng thái mở/đóng accordion Convert
        self._convert_panel_open = False

        def _toggle_convert_panel():
            self._convert_panel_open = not self._convert_panel_open
            if self._convert_panel_open:
                convert_expand_panel.pack(fill="x", padx=16, pady=(0, 12))
                self.btn_convert_toggle.configure(
                    text="⚙️ Convert thủ công ▲",
                    fg_color=DS["ai_indigo"],
                    hover_color=DS["ai_indigo_hover"],
                    text_color="#FFFFFF",
                    border_width=0,
                )
            else:
                convert_expand_panel.pack_forget()
                self.btn_convert_toggle.configure(
                    text="⚙️ Convert thủ công ▼",
                    fg_color=DS["panel_sub_bg"],
                    hover_color=DS["hover_surface"],
                    text_color=DS["text_primary"],
                    border_color=DS["border"],
                    border_width=1,
                )

        self.btn_convert_toggle = ctk.CTkButton(
            main_btn_row,
            text="⚙️ Convert thủ công ▼",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["panel_sub_bg"],
            hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            border_color=DS["border"],
            border_width=1,
            height=44,
            corner_radius=8,
            command=_toggle_convert_panel
        )
        self.btn_convert_toggle.grid(row=0, column=1, sticky="ew")

        # ── Panel mở rộng Convert (ẩn mặc định) ──
        convert_expand_panel = ctk.CTkFrame(
            top_action_panel,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        # Không pack ngay — sẽ pack khi toggle

        # Hàng Input TXT (gọn trong accordion)
        row_txt = ctk.CTkFrame(convert_expand_panel, fg_color="transparent")
        row_txt.pack(fill="x", padx=12, pady=(10, 6))

        ctk.CTkLabel(
            row_txt,
            text="📄 Input TXT:",
            width=90,
            anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(side="left")

        ctk.CTkEntry(
            row_txt,
            textvariable=self.path_a,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            text_color=DS["text_primary"],
            placeholder_text_color=DS["text_muted"],
            corner_radius=8,
            height=34
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        ctk.CTkButton(
            row_txt,
            text="📂 Chọn File / Folder",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            width=140,
            height=34,
            fg_color=DS["panel_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8,
            command=self.browse_file_or_folder_a
        ).pack(side="right")

        # Nút Bắt đầu Convert
        self.btn_convert = ctk.CTkButton(
            convert_expand_panel,
            text="⚙️ BẮT ĐẦU CONVERT TXT ➔ CSV",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color=DS["ai_indigo"],
            hover_color=DS["ai_indigo_hover"],
            text_color="#FFFFFF",
            height=36,
            corner_radius=8,
            command=self.action_convert
        )
        self.btn_convert.pack(fill="x", padx=12, pady=(0, 10))

        # Panel Danh sách CSV
        list_card = ctk.CTkFrame(
            card_pipeline,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        list_card.pack(fill="both", expand=True)

        list_header = ctk.CTkFrame(list_card, fg_color="transparent")
        list_header.pack(fill="x", padx=16, pady=(12, 6))

        ctk.CTkLabel(
            list_header,
            text="📊  DANH SÁCH FILE CSV TRONG 2_CONVERTED_CSV (HÀNG ĐỢI RENDER)",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_primary"]
        ).pack(side="left")

        ctk.CTkButton(
            list_header,
            text="🔄 Làm mới",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=75,
            height=26,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.refresh_pipeline_csv_list
        ).pack(side="right")

        self.pipeline_csv_scroll = ctk.CTkScrollableFrame(
            list_card,
            fg_color="transparent"
        )
        self.pipeline_csv_scroll.pack(fill="both", expand=True, padx=12, pady=(0, 12))

        self.refresh_pipeline_csv_list()

    def _build_tab_bot(self):
        """Xây dựng giao diện Tab 3: Google Flow Bot với Sub-tab (Video & Ảnh Bài Viết)."""
        card_bot = ctk.CTkFrame(self.tab_bot, fg_color="transparent")
        card_bot.pack(fill="both", expand=True, padx=2, pady=2)

        # --------------------------------------------------------
        # SUB-TAB CHUYỂN ĐỔI: RENDER VIDEO vs TẠO ẢNH BÀI VIẾT
        # Tai Tab căn lề trái (Top-Left) theo đúng bản vẽ thiết kế
        # --------------------------------------------------------
        self.bot_subtab = ctk.CTkSegmentedButton(
            card_bot,
            values=["🎥 Render Video", "🖼 Bài Viết (Tạo Ảnh)"],
            command=self._on_bot_subtab_changed,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            selected_color=DS["primary"][0],
            selected_hover_color=DS["primary_hover"][0],
            unselected_color=DS["panel_sub_bg"],
            unselected_hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            corner_radius=8,
            height=32
        )
        self.bot_subtab.pack(anchor="w", padx=2, pady=(0, 6))
        self.bot_subtab.set("🎥 Render Video")

        # Khung chứa 2 Cột: Cột Trái Cấu hình 2.5 phần (25%), Cột Phải 7.5 phần (75%)
        # uniform="bot_cols" khóa cứng tỉ lệ 2.5 : 7.5, loại bỏ 100% hiện tượng co giãn khi đổi Tab
        bot_grid = ctk.CTkFrame(card_bot, fg_color="transparent")
        bot_grid.pack(fill="both", expand=True)
        bot_grid.grid_columnconfigure(0, weight=1, uniform="bot_cols", minsize=260)
        bot_grid.grid_columnconfigure(1, weight=3, uniform="bot_cols", minsize=600)
        bot_grid.grid_rowconfigure(0, weight=1)

        # CỘT TRÁI (2.5 PHẦN): CẤU HÌNH GOOGLE FLOW (Cuộn được trên mọi độ phân giải)
        left_panel = ctk.CTkScrollableFrame(
            bot_grid,
            width=270,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        left_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        self.lbl_bot_cfg_title = ctk.CTkLabel(
            left_panel,
            text="⚙️ CẤU HÌNH RENDER VIDEO GOOGLE FLOW",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["primary"]
        )
        self.lbl_bot_cfg_title.pack(anchor="w", padx=10, pady=(8, 6))

        # ========================================================
        # KHỐI 1: CẤU HÌNH ẢNH (KEYFRAME / BÀI VIẾT)
        # ========================================================
        self.card_img_cfg = ctk.CTkFrame(
            left_panel,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        self.card_img_cfg.pack(fill="x", padx=8, pady=(0, 8))

        self.lbl_img_cfg_title = ctk.CTkLabel(
            self.card_img_cfg,
            text="🖼 1. CẤU HÌNH ẢNH KEYFRAME",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["primary"]
        )
        self.lbl_img_cfg_title.pack(anchor="w", padx=12, pady=(8, 4))

        # Tỉ lệ ảnh
        self.lbl_img_ratio_title = ctk.CTkLabel(
            self.card_img_cfg,
            text="Tỉ lệ ảnh:",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"]
        )
        self.lbl_img_ratio_title.pack(anchor="w", padx=12, pady=(2, 2))

        self.btn_img_ratio = ctk.CTkSegmentedButton(
            self.card_img_cfg,
            values=["16:9", "9:16"],
            variable=self.image_ratio,
            command=self._on_image_ratio_change,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            selected_color=DS["primary"][0],
            selected_hover_color=DS["primary_hover"][0],
            unselected_color=DS["panel_bg"],
            unselected_hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            corner_radius=6,
            height=28
        )
        self.btn_img_ratio.pack(fill="x", padx=12, pady=(0, 6))
        self.btn_img_ratio.set("9:16")
        self.btn_flow_ratio = self.btn_img_ratio  # Tương thích ngược

        # Model / Style Ảnh
        ctk.CTkLabel(
            self.card_img_cfg,
            text="Model / Style Ảnh (Dòng Nano Banana):",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=12, pady=(2, 2))

        self.combo_img_model = ctk.CTkComboBox(
            self.card_img_cfg,
            values=["Nano Banana Pro", "Nano Banana 2 Lite", "Nano Banana 2.1"],
            variable=self.image_model,
            command=self._update_flow_summary_pill,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            button_color=DS["primary"],
            button_hover_color=DS["primary_hover"],
            dropdown_fg_color=DS["panel_bg"],
            dropdown_hover_color=DS["primary"],
            dropdown_text_color=DS["text_primary"],
            text_color=DS["text_primary"],
            corner_radius=6,
            height=30
        )
        self.combo_img_model.pack(fill="x", padx=12, pady=(0, 10))
        self.combo_img_model.set("Nano Banana Pro")

        # ========================================================
        # KHỐI 2: CẤU HÌNH RENDER VIDEO
        # ========================================================
        self.card_vid_cfg = ctk.CTkFrame(
            left_panel,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        self.card_vid_cfg.pack(fill="x", padx=8, pady=(0, 8))

        self.lbl_vid_cfg_title = ctk.CTkLabel(
            self.card_vid_cfg,
            text="🎬 2. CẤU HÌNH RENDER VIDEO",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["ai_indigo"]
        )
        self.lbl_vid_cfg_title.pack(anchor="w", padx=12, pady=(8, 4))

        # Tỉ lệ Video
        ctk.CTkLabel(
            self.card_vid_cfg,
            text="Tỉ lệ Video:",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=12, pady=(2, 2))

        self.btn_vid_ratio = ctk.CTkSegmentedButton(
            self.card_vid_cfg,
            values=["16:9", "9:16"],
            variable=self.video_ratio,
            command=self._on_video_ratio_change,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            selected_color=DS["ai_indigo"][0],
            selected_hover_color=DS["ai_indigo_hover"][0],
            unselected_color=DS["panel_bg"],
            unselected_hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            corner_radius=6,
            height=28
        )
        self.btn_vid_ratio.pack(fill="x", padx=12, pady=(0, 6))
        self.btn_vid_ratio.set("9:16")

        # Model Video Google Flow
        ctk.CTkLabel(
            self.card_vid_cfg,
            text="Model Video Google Flow:",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", padx=12, pady=(2, 2))

        self.combo_vid_model = ctk.CTkComboBox(
            self.card_vid_cfg,
            values=["Omni 1.1 Flash", "Veo 3.1 - Lite", "Veo 3.1 - Fast", "Veo 3.1 - Quality"],
            variable=self.video_model,
            command=self._update_flow_summary_pill,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            button_color=DS["ai_indigo"],
            button_hover_color=DS["ai_indigo_hover"],
            dropdown_fg_color=DS["panel_bg"],
            dropdown_hover_color=DS["ai_indigo"],
            dropdown_text_color=DS["text_primary"],
            text_color=DS["text_primary"],
            corner_radius=6,
            height=30
        )
        self.combo_vid_model.pack(fill="x", padx=12, pady=(0, 10))
        self.combo_vid_model.set("Omni 1.1 Flash")
        self.combo_flow_model = self.combo_vid_model  # Tương thích ngược

        # ========================================================
        # KHỐI 3: HẬU KỲ & AN TOÀN (GOM NHÓM GỌN GÀNG)
        # ========================================================
        self.card_post_cfg = ctk.CTkFrame(
            left_panel,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        self.card_post_cfg.pack(fill="x", padx=8, pady=(0, 8))

        ctk.CTkLabel(
            self.card_post_cfg,
            text="🛡 3. HẬU KỲ & AN TOÀN",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["success_text"]
        ).pack(anchor="w", padx=12, pady=(8, 6))

        self.auto_switch_profile_checkbox = ctk.CTkCheckBox(
            self.card_post_cfg,
            text="Tự động đổi Profile khi hết tín dụng",
            variable=self.auto_switch_profile_on_credits,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_primary"],
            fg_color=DS["primary"][0],
            hover_color=DS["primary_hover"][0],
            border_color=DS["border_strong"],
            corner_radius=4,
        )
        self.auto_switch_profile_checkbox.pack(anchor="w", padx=12, pady=(0, 5))

        self.auto_stitch_checkbox = ctk.CTkCheckBox(
            self.card_post_cfg,
            text="Tự động ghép video (_FULL.mp4) khi xong",
            variable=self.auto_stitch_video_on_finish,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_primary"],
            fg_color="#059669",
            hover_color="#047857",
            border_color=DS["border_strong"],
            corner_radius=4
        )
        self.auto_stitch_checkbox.pack(anchor="w", padx=12, pady=(0, 5))

        self.auto_remove_watermark_checkbox = ctk.CTkCheckBox(
            self.card_post_cfg,
            text="Tự động xóa logo Gemini (Ảnh + Video)",
            variable=self.auto_remove_watermark,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_primary"],
            fg_color=DS["ai_indigo"],
            hover_color=DS["ai_indigo_hover"],
            border_color=DS["border_strong"],
            corner_radius=4
        )
        self.auto_remove_watermark_checkbox.pack(anchor="w", padx=12, pady=(0, 3))

        gwr_row = ctk.CTkFrame(self.card_post_cfg, fg_color="transparent")
        gwr_row.pack(fill="x", padx=12, pady=(0, 6))

        gwr_ok, _ = check_gwr_installation(self.gwr_dir_var.get())
        self.lbl_gwr_status = ctk.CTkLabel(
            gwr_row,
            text=f"{'✅' if gwr_ok else '⚠️'} Tool logo: {os.path.basename(self.gwr_dir_var.get())}",
            font=ctk.CTkFont(family="Segoe UI", size=9),
            text_color=DS["success"] if gwr_ok else DS["error"],
            anchor="w"
        )
        self.lbl_gwr_status.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            gwr_row,
            text="📂 Chọn",
            width=54,
            height=22,
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["panel_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=5,
            command=self.action_choose_gwr_dir
        ).pack(side="right")

        self.auto_overlay_logo_checkbox = ctk.CTkCheckBox(
            self.card_post_cfg,
            text="Gắn Logo Page vào video (_FULL.mp4)",
            variable=self.auto_overlay_logo,
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_primary"],
            fg_color="#059669",
            hover_color="#047857",
            border_color=DS["border_strong"],
            corner_radius=4
        )
        self.auto_overlay_logo_checkbox.pack(anchor="w", padx=12, pady=(0, 3))

        logo_row = ctk.CTkFrame(self.card_post_cfg, fg_color="transparent")
        logo_row.pack(fill="x", padx=12, pady=(0, 8))

        cur_logo = self.project_logo_var.get().strip()
        has_logo = bool(cur_logo and os.path.isfile(cur_logo))
        self.lbl_logo_status = ctk.CTkLabel(
            logo_row,
            text=f"{'✅' if has_logo else '⚪'} Logo Page: {os.path.basename(cur_logo) if has_logo else 'Chưa có'}",
            font=ctk.CTkFont(family="Segoe UI", size=9),
            text_color=DS["success"] if has_logo else DS["text_muted"],
            anchor="w"
        )
        self.lbl_logo_status.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            logo_row,
            text="🖼️ Chọn",
            width=54,
            height=22,
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["panel_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=5,
            command=self.action_choose_project_logo
        ).pack(side="right")

        self.lbl_mode_hint = ctk.CTkLabel(
            left_panel,
            text="💡 Quy trình 2 bước: Bước 1 tạo Ảnh Keyframe (Nano Banana - 0 tín dụng) ➔ Bước 2 tạo Video chuyển động (Omni/Veo - ~8–12 tín dụng).",
            font=ctk.CTkFont(family="Segoe UI", size=9),
            text_color=DS["text_muted"],
            fg_color=DS["panel_sub_bg"],
            corner_radius=6,
            padx=10,
            pady=8,
            wraplength=230,
            justify="left",
            anchor="w"
        )
        self.lbl_mode_hint.pack(fill="x", padx=8, pady=(0, 10))

        # CỘT PHẢI (7.5 PHẦN): HÀNG ĐỢI CSV & TIẾN ĐỘ ĐIỀU KHIỂN
        right_panel = ctk.CTkFrame(bot_grid, fg_color="transparent")
        right_panel.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        # A. KHỐI HÀNG ĐỢI CSV
        queue_card = ctk.CTkFrame(
            right_panel,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        queue_card.pack(fill="both", expand=True, pady=(0, 8))

        # Hàng Toolbar 1: Tiêu đề + Cụm Xem / Làm mới (đồng bộ height=28)
        bot_header_frame = ctk.CTkFrame(queue_card, fg_color="transparent")
        bot_header_frame.pack(fill="x", padx=14, pady=(10, 4))

        self.lbl_queue_title = ctk.CTkLabel(
            bot_header_frame,
            text="🚀  CSV RENDER VIDEO",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_primary"]
        )
        self.lbl_queue_title.pack(side="left")

        # Cụm Xem / Làm mới bên phải hàng 1
        self.btn_open_folder = ctk.CTkButton(
            bot_header_frame,
            text="📁 Thư Mục Video",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=102,
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.action_open_output_folder
        )
        self.btn_open_folder.pack(side="right", padx=(6, 0))

        self.btn_open_logs = ctk.CTkButton(
            bot_header_frame,
            text="📋 Logs",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=64,
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.action_open_logs
        )
        self.btn_open_logs.pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            bot_header_frame,
            text="🔄 Làm mới",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=82,
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.refresh_bot_targets
        ).pack(side="right")

        # Hàng Toolbar 2: Cụm Công cụ Hậu kỳ & Thành phẩm (tách riêng rành mạch, đồng bộ height=28)
        post_tools_frame = ctk.CTkFrame(
            queue_card,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        post_tools_frame.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(
            post_tools_frame,
            text="🎞 Hậu kỳ & Thành phẩm:",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"]
        ).pack(side="left", padx=(10, 8), pady=5)

        self.btn_today_outputs = ctk.CTkButton(
            post_tools_frame,
            text="🎬 Video hôm nay (0)",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            height=28,
            fg_color=DS["ai_indigo"],
            text_color=DS["text_on_primary"],
            hover_color=DS["ai_indigo_hover"],
            border_width=0,
            corner_radius=6,
            command=self.action_show_today_outputs
        )
        self.btn_today_outputs.pack(side="left", padx=(0, 6), pady=5)

        self.btn_stitch_toolbar = ctk.CTkButton(
            post_tools_frame,
            text="🎞 Ghép Video",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=110,
            height=28,
            fg_color="#059669",
            text_color="#FFFFFF",
            hover_color="#047857",
            border_width=0,
            corner_radius=6,
            command=self.action_stitch_videos
        )
        self.btn_stitch_toolbar.pack(side="left", padx=(0, 6), pady=5)

        self.btn_clean_single_video = ctk.CTkButton(
            post_tools_frame,
            text="✨ Xóa Logo Video Lẻ",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=136,
            height=28,
            fg_color=DS["panel_bg"],
            text_color=DS["ai_indigo"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.action_remove_logo_selected_videos
        )
        self.btn_clean_single_video.pack(side="left", pady=5)

        # Source Tabs & Actions Bar (Dưới toolbar hậu kỳ)
        tab_frame = ctk.CTkFrame(queue_card, fg_color="transparent")
        tab_frame.pack(fill="x", padx=14, pady=(0, 6))

        self.bot_source_mode = ctk.StringVar(value="new")
        self.bot_source_tabs = ctk.CTkSegmentedButton(
            tab_frame,
            values=["📁 File Mới (0)", "⏳ File Dở Dang (0)"],
            command=self._on_source_tab_changed,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            selected_color=DS["primary"][0],
            selected_hover_color=DS["primary_hover"][0],
            unselected_color=DS["panel_sub_bg"],
            unselected_hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            corner_radius=6,
            height=28
        )
        self.bot_source_tabs.pack(side="left")

        # Nút Bỏ chọn & Chọn hết đặt ngay bên phải của tab để tiết kiệm không gian hàng trên
        ctk.CTkButton(
            tab_frame,
            text="☐ Bỏ chọn",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=70,
            height=28,
            fg_color=DS["error_bg"],
            text_color=DS["error"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._deselect_all_csv
        ).pack(side="right", padx=(6, 0))

        ctk.CTkButton(
            tab_frame,
            text="☑ Chọn hết",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=74,
            height=28,
            fg_color=DS["success_bg"],
            text_color=DS["success_text"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._select_all_csv
        ).pack(side="right")

        # Scroll Frame danh sách file (Tận dụng toàn bộ chiều cao mở rộng)
        self.bot_csv_scroll_frame = ctk.CTkScrollableFrame(
            queue_card,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        self.bot_csv_scroll_frame.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        self.bot_csv_vars = {}
        self.bot_csv_full_paths = {}
        self.bot_csv_widgets = []
        self.refresh_bot_targets()
        self.refresh_pipeline_csv_list()

        # B. KHỐI TIẾN ĐỘ, ĐIỀU KHIỂN BOT & LIVE CONSOLE ẨN/HIỆN
        action_card = ctk.CTkFrame(
            right_panel,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=12
        )
        action_card.pack(fill="x")

        # Tiến độ & Trạng thái + Nút Hiện/Ẩn Console
        progress_box = ctk.CTkFrame(action_card, fg_color="transparent")
        progress_box.pack(fill="x", padx=14, pady=(10, 6))

        status_top_row = ctk.CTkFrame(progress_box, fg_color="transparent")
        status_top_row.pack(fill="x", pady=(0, 4))

        self.status_label = ctk.CTkLabel(
            status_top_row,
            text="Trạng thái: Sẵn sàng chạy Bot",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["primary"],
            anchor="w"
        )
        self.status_label.pack(side="left", fill="x", expand=True)

        self._console_visible = False
        self.btn_toggle_console = ctk.CTkButton(
            status_top_row,
            text="🖥 Hiện Console",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=110,
            height=24,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self._toggle_live_console
        )
        self.btn_toggle_console.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(
            progress_box,
            height=6,
            corner_radius=3,
            progress_color=DS["primary"][0],
            fg_color=DS["panel_sub_bg"]
        )
        self.progress_bar.pack(fill="x")
        self.progress_bar.set(0.0)

        # Cụm nút điều khiển Bắt đầu / Dừng
        bot_btn_row = ctk.CTkFrame(action_card, fg_color="transparent")
        bot_btn_row.pack(fill="x", padx=14, pady=(4, 10))

        self.btn_run_bot = ctk.CTkButton(
            bot_btn_row,
            text="▶  BẮT ĐẦU CHẠY BOT GOOGLE FLOW (Render Video)",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["primary"],
            hover_color=DS["primary_hover"],
            text_color="#FFFFFF",
            height=42,
            corner_radius=8,
            command=self.action_run_bot
        )
        self.btn_run_bot.pack(side="left", expand=True, fill="x", padx=(0, 8))

        self.btn_stop_bot = ctk.CTkButton(
            bot_btn_row,
            text="⏹ DỪNG BOT",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color=DS["error"],
            hover_color=DS["error_hover"],
            text_color="#FFFFFF",
            width=120,
            height=42,
            corner_radius=8,
            state="disabled",
            command=self.action_stop_bot
        )
        self.btn_stop_bot.pack(side="right")

        # Khối Live Console mini (mặc định ẩn cho gọn, bấm Hiện Console để mở ngay dưới nút)
        self.console_frame = ctk.CTkFrame(
            action_card,
            fg_color=DS["console_bg"],
            border_color=DS["console_border"],
            border_width=1,
            corner_radius=8
        )
        console_bar = ctk.CTkFrame(self.console_frame, fg_color="transparent")
        console_bar.pack(fill="x", padx=8, pady=(4, 2))

        ctk.CTkLabel(
            console_bar,
            text="📺 LIVE CONSOLE",
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            text_color="#94A3B8"
        ).pack(side="left")

        ctk.CTkButton(
            console_bar,
            text="🗑 Xóa log",
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            width=66,
            height=20,
            fg_color="#1E293B",
            text_color="#CBD5E1",
            hover_color="#334155",
            corner_radius=4,
            command=self._clear_live_console
        ).pack(side="right")

        self.console_textbox = ctk.CTkTextbox(
            self.console_frame,
            height=130,
            fg_color="transparent",
            text_color=DS["console_text"],
            font=ctk.CTkFont(family="Consolas", size=10),
            wrap="word",
            border_width=0
        )
        self.console_textbox.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        self.console_textbox.configure(state="disabled")


    # ========================================================
    # TIỆN ÍCH, STATUS & LOGGING
    # ========================================================

    def _toggle_live_console(self):
        """Bật/tắt khung Live Console mini ngay dưới nút Run Bot."""
        if not hasattr(self, "console_frame") or not self.console_frame:
            return
        self._console_visible = not getattr(self, "_console_visible", False)
        if self._console_visible:
            self.console_frame.pack(fill="x", padx=14, pady=(0, 12))
            self.btn_toggle_console.configure(
                text="🖥 Ẩn Console",
                fg_color=DS["primary_light"],
                text_color=DS["primary"],
                border_color=DS["primary_border"],
            )
            try:
                self.console_textbox.see("end")
            except Exception:
                pass
        else:
            self.console_frame.pack_forget()
            self.btn_toggle_console.configure(
                text="🖥 Hiện Console",
                fg_color=DS["panel_sub_bg"],
                text_color=DS["text_secondary"],
                border_color=DS["border"],
            )

    def _clear_live_console(self):
        """Xóa nội dung hiển thị trên Live Console (không ảnh hưởng file .log)."""
        if not hasattr(self, "console_textbox") or not self.console_textbox:
            return
        try:
            self.console_textbox.configure(state="normal")
            self.console_textbox.delete("1.0", "end")
            self.console_textbox.configure(state="disabled")
        except Exception:
            pass

    def log(self, message):
        """Ghi nhật ký chi tiết vào logs/app.log và logs/error.log (nếu lỗi), đồng thời đẩy lên Live Console."""
        write_log(message)
        if hasattr(self, 'console_textbox') and self.console_textbox:
            try:
                self.after(0, self._append_to_console, message)
            except Exception:
                pass

    def _append_to_console(self, message):
        """Chèn dòng log mới vào console. Tự động xóa dòng cũ nhất khi vượt quá 2000 dòng."""
        try:
            self.console_textbox.configure(state="normal")
            self.console_textbox.insert("end", f"{message}\n")
            # Giới hạn tối đa 2000 dòng — xóa 200 dòng đầu khi tràn
            line_count = int(self.console_textbox.index("end-1c").split(".")[0])
            if line_count > 2000:
                self.console_textbox.delete("1.0", "201.0")
            self.console_textbox.see("end")
            self.console_textbox.configure(state="disabled")
        except Exception:
            pass

    def _on_image_ratio_change(self, val):
        """Cập nhật tỉ lệ khung hình cho Ảnh."""
        self.image_ratio.set(val)
        self.aspect_ratio.set(val)
        # Nếu đang ở chế độ Video và video_ratio đang ở giá trị hợp lệ, có thể đồng bộ nhanh
        if hasattr(self, 'flow_mode') and self.flow_mode.get() == "Video":
            if hasattr(self, 'btn_vid_ratio') and val in ["16:9", "9:16"]:
                self.video_ratio.set(val)
                self.btn_vid_ratio.set(val)
        self._update_flow_summary_pill()

    def _on_video_ratio_change(self, val):
        """Cập nhật tỉ lệ khung hình cho Video."""
        self.video_ratio.set(val)
        self._update_flow_summary_pill()

    def _on_aspect_ratio_pill_change(self, val):
        """Cập nhật tỉ lệ khung hình từ điều khiển cấu hình Bot (tương thích ngược)."""
        self._on_image_ratio_change(val)

    def _on_bot_subtab_changed(self, selected_tab=None):
        """Xử lý chuyển đổi Sub-tab giữa Render Video và Tạo Ảnh Bài Viết."""
        val = selected_tab or (hasattr(self, 'bot_subtab') and self.bot_subtab.get()) or ""
        if "Ảnh" in val or "Bài Viết" in val:
            # ====================================================
            # CHẾ ĐỘ: TẠO ẢNH BÀI VIẾT (FACEBOOK / SOCIAL)
            # ====================================================
            self.flow_mode.set("Hình ảnh")
            if hasattr(self, 'lbl_bot_cfg_title'):
                self.lbl_bot_cfg_title.configure(text="⚙️ CẤU HÌNH ẢNH BÀI VIẾT (SOCIAL)")
            if hasattr(self, 'lbl_img_cfg_title'):
                self.lbl_img_cfg_title.configure(text="🖼 CẤU HÌNH ẢNH BÀI VIẾT")
            if hasattr(self, 'lbl_img_ratio_title'):
                self.lbl_img_ratio_title.configure(text="Tỉ lệ ảnh (Đầy đủ 5 tỉ lệ):")

            # Mở đủ 5 tỉ lệ cho ảnh bài viết
            if hasattr(self, 'btn_img_ratio'):
                self.btn_img_ratio.configure(values=["16:9", "4:3", "1:1", "3:4", "9:16"])
                curr_ratio = self.image_ratio.get()
                if curr_ratio not in ["16:9", "4:3", "1:1", "3:4", "9:16"]:
                    self.image_ratio.set("9:16")
                    self.btn_img_ratio.set("9:16")
                else:
                    self.btn_img_ratio.set(curr_ratio)

            # Ẩn khối cấu hình Video
            if hasattr(self, 'card_vid_cfg'):
                self.card_vid_cfg.pack_forget()

            if hasattr(self, 'lbl_mode_hint'):
                self.lbl_mode_hint.configure(
                    text="💡 Chế độ Bài Viết: Tạo bộ ảnh minh họa Facebook/MXH (1:1, 3:4, 9:16).\nTốn 0 tín dụng khi dùng dòng Nano Banana."
                )
            if hasattr(self, 'lbl_queue_title'):
                self.lbl_queue_title.configure(text="🚀  CSV TẠO ẢNH (BÀI VIẾT & VIDEO)")
            if hasattr(self, 'btn_open_folder'):
                self.btn_open_folder.configure(text="📁 Thư Mục Ảnh")
            if hasattr(self, 'btn_run_bot') and self.btn_run_bot.cget("state") != "disabled":
                self.btn_run_bot.configure(text="▶  BẮT ĐẦU TẠO BỘ ẢNH BÀI VIẾT (Google Flow)")
        else:
            # ====================================================
            # CHẾ ĐỘ: RENDER VIDEO (MẶC ĐỊNH)
            # ====================================================
            self.flow_mode.set("Video")
            if hasattr(self, 'lbl_bot_cfg_title'):
                self.lbl_bot_cfg_title.configure(text="⚙️ CẤU HÌNH RENDER VIDEO GOOGLE FLOW")
            if hasattr(self, 'lbl_img_cfg_title'):
                self.lbl_img_cfg_title.configure(text="🖼 1. CẤU HÌNH ẢNH KEYFRAME")
            if hasattr(self, 'lbl_img_ratio_title'):
                self.lbl_img_ratio_title.configure(text="Tỉ lệ ảnh (16:9 hoặc 9:16):")

            # Chỉ cho 2 tỉ lệ cho ảnh Keyframe trong luồng Video
            if hasattr(self, 'btn_img_ratio'):
                self.btn_img_ratio.configure(values=["16:9", "9:16"])
                curr_ratio = self.image_ratio.get()
                if curr_ratio not in ["16:9", "9:16"]:
                    self.image_ratio.set("9:16")
                    self.btn_img_ratio.set("9:16")
                else:
                    self.btn_img_ratio.set(curr_ratio)

            # Hiện lại khối cấu hình Video (đặt trước khối Hậu kỳ & An toàn)
            if hasattr(self, 'card_vid_cfg') and hasattr(self, 'card_post_cfg'):
                self.card_vid_cfg.pack(fill="x", padx=8, pady=(0, 8), before=self.card_post_cfg)

            if hasattr(self, 'lbl_mode_hint'):
                self.lbl_mode_hint.configure(
                    text="💡 Quy trình 2 bước: Bước 1 tạo Ảnh Keyframe (Nano Banana - 0 tín dụng) ➔ Bước 2 tạo Video chuyển động (Omni/Veo - ~8–12 tín dụng)."
                )
            if hasattr(self, 'lbl_queue_title'):
                self.lbl_queue_title.configure(text="🚀  CSV RENDER VIDEO")
            if hasattr(self, 'btn_open_folder'):
                self.btn_open_folder.configure(text="📁 Thư Mục Video")
            if hasattr(self, 'btn_run_bot') and self.btn_run_bot.cget("state") != "disabled":
                self.btn_run_bot.configure(text="▶  BẮT ĐẦU CHẠY BOT GOOGLE FLOW (Render Video)")

        self._update_flow_summary_pill()
        self.refresh_bot_targets()

    def action_open_output_folder(self):
        """Mở thư mục output (Video hoặc Ảnh) tùy theo Sub-tab đang chọn."""
        dirs = self._get_current_project_dirs()
        is_image_mode = (getattr(self, 'flow_mode', None) and "hình ảnh" in str(self.flow_mode.get()).lower())
        folder = dirs.get("output_images" if is_image_mode else "output_videos")
        if folder:
            if not os.path.exists(folder):
                os.makedirs(folder, exist_ok=True)
            os.startfile(folder)

    def _update_flow_summary_pill(self, *args):
        """Cập nhật nội dung thanh pill tóm tắt cấu hình Google Flow & tín dụng ước tính (nếu có)."""
        if not getattr(self, 'lbl_flow_summary', None):
            return
        mode = getattr(self, 'flow_mode', None) and self.flow_mode.get() or "Video"
        img_model = getattr(self, 'image_model', None) and self.image_model.get() or "Nano Banana Pro"
        img_ratio = getattr(self, 'image_ratio', None) and self.image_ratio.get() or "9:16"
        vid_model = getattr(self, 'video_model', None) and self.video_model.get() or "Omni 1.1 Flash"
        vid_ratio = getattr(self, 'video_ratio', None) and self.video_ratio.get() or "9:16"
        if "hình ảnh" in str(mode).lower():
            text = f"🖼 Bài Viết · [{img_ratio}] · {img_model} · Tốn 0 tín dụng"
        else:
            text = f"🎥 Video [{vid_ratio}] · {vid_model} · Ảnh: {img_model} [{img_ratio}]"
        self.lbl_flow_summary.configure(text=text)

    def refresh_pipeline_csv_list(self):
        """Cập nhật danh sách các file CSV đã convert trong Tab 2, quét cả subfolder video/ và images/."""
        if not hasattr(self, 'pipeline_csv_scroll'):
            return
        for child in self.pipeline_csv_scroll.winfo_children():
            child.destroy()

        dirs = self._get_current_project_dirs()
        scan_sources = [
            (dirs.get("csv_video"), "video"),
            (dirs.get("csv_images"), "image"),
            (dirs.get("converted_csv"), "unknown"),
        ]

        seen_paths = set()
        file_entries = []
        for d_path, d_type in scan_sources:
            if d_path and os.path.exists(d_path):
                for f in os.listdir(d_path):
                    fp = normalize_path(os.path.join(d_path, f))
                    if os.path.isfile(fp) and f.lower().endswith(".csv") and fp not in seen_paths:
                        seen_paths.add(fp)
                        file_entries.append((f, fp, d_type))

        file_entries.sort(key=lambda x: x[0], reverse=True)

        if not file_entries:
            ctk.CTkLabel(
                self.pipeline_csv_scroll,
                text="  (Chưa có file CSV nào trong 2_converted_csv/ — hãy dán kịch bản hoặc Convert ở trên)",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=("#94A3B8", "#64748B")
            ).pack(anchor="w", pady=12)
            return

        for fname, fpath, inferred_type in file_entries:
            row = ctk.CTkFrame(
                self.pipeline_csv_scroll,
                fg_color=DS["panel_bg"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=8
            )
            row.pack(fill="x", pady=3, padx=4)

            # Phân loại badge
            ftype = self._get_csv_file_type(fpath) if inferred_type == "unknown" else inferred_type
            if ftype == "video":
                b_text, b_bg, b_fg = "🎬 Video", ("#DBEAFE", "#263040"), ("#1D4ED8", "#60A5FA")
            elif ftype == "image":
                b_text, b_bg, b_fg = "🖼 Image", ("#F3E8FF", "#352642"), ("#7E22CE", "#C084FC")
            else:
                b_text, b_bg, b_fg = "📄 CSV", DS["panel_sub_bg"], DS["text_secondary"]

            ctk.CTkLabel(
                row,
                text=b_text,
                font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
                fg_color=b_bg,
                text_color=b_fg,
                corner_radius=4,
                width=58,
                height=22
            ).pack(side="left", padx=(10, 4), pady=6)

            scene_info = ""
            try:
                df = pd.read_csv(fpath)
                scene_info = f"{len(df)} Scene"
            except Exception:
                scene_info = "CSV"

            ctk.CTkLabel(
                row,
                text=f"{fname}",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=DS["text_primary"],
                anchor="w"
            ).pack(side="left", fill="x", expand=True, padx=8, pady=6)

            ctk.CTkLabel(
                row,
                text=scene_info,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                fg_color=DS["primary_light"],
                text_color=DS["primary"],
                corner_radius=6,
                padx=8,
                pady=2
            ).pack(side="left", padx=8)

            btn_box = ctk.CTkFrame(row, fg_color="transparent")
            btn_box.pack(side="right", padx=8, pady=4)

            ctk.CTkButton(
                btn_box,
                text="✏ Sửa",
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                width=54,
                height=26,
                fg_color=DS["panel_sub_bg"],
                text_color=DS["primary"],
                hover_color=DS["hover_surface"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=6,
                command=lambda p=fpath: self._open_csv_file(p)
            ).pack(side="left", padx=(0, 4))

            ctk.CTkButton(
                btn_box,
                text="🚀 Nạp vào Bot",
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                width=88,
                height=26,
                fg_color=DS["primary"],
                hover_color=DS["primary_hover"],
                corner_radius=6,
                command=lambda p=fpath: self._load_csv_to_bot(p)
            ).pack(side="left")
        return
        for child in self.pipeline_csv_scroll.winfo_children():
            child.destroy()

        dirs = self._get_current_project_dirs()
        csv_dir = dirs.get("converted_csv", "")
        if not os.path.exists(csv_dir):
            return

        files = [f for f in os.listdir(csv_dir) if f.lower().endswith(".csv")]
        files.sort(reverse=True)

        if not files:
            ctk.CTkLabel(
                self.pipeline_csv_scroll,
                text="  (Chưa có file CSV nào trong 2_converted_csv/ — hãy dán kịch bản hoặc Convert ở trên)",
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=("#94A3B8", "#64748B")
            ).pack(anchor="w", pady=12)
            return

        for fname in files:
            fpath = normalize_path(os.path.join(csv_dir, fname))
            row = ctk.CTkFrame(
                self.pipeline_csv_scroll,
                fg_color=DS["panel_bg"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=8
            )
            row.pack(fill="x", pady=3, padx=4)

            # Đếm số scene
            scene_info = ""
            try:
                df = pd.read_csv(fpath)
                scene_info = f"{len(df)} Scene"
            except Exception:
                scene_info = "CSV"

            ctk.CTkLabel(
                row,
                text=f"📄  {fname}",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=DS["text_primary"],
                anchor="w"
            ).pack(side="left", fill="x", expand=True, padx=12, pady=6)

            ctk.CTkLabel(
                row,
                text=scene_info,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                fg_color=DS["primary_light"],
                text_color=DS["primary"],
                corner_radius=6,
                padx=8,
                pady=2
            ).pack(side="left", padx=8)

            ctk.CTkButton(
                row,
                text="✏ Sửa CSV",
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                width=72,
                height=26,
                fg_color=DS["panel_sub_bg"],
                text_color=DS["primary"],
                hover_color=DS["hover_surface"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=6,
                command=lambda p=fpath: self._open_csv_file(p)
            ).pack(side="right", padx=8, pady=6)

    def set_status(self, text, color=None):
        """Cập nhật dòng trạng thái trực tiếp trên GUI."""
        if hasattr(self, 'status_label'):
            self.status_label.configure(text=text)
            if color:
                self.status_label.configure(text_color=color)

    def update_progress(self, file_idx, total_files, scene_idx, total_scenes, msg=""):
        """Callback từ Bot thread để cập nhật progress bar & status label."""
        if total_files <= 0 or total_scenes <= 0:
            return
        file_weight = 1.0 / total_files
        scene_fraction = scene_idx / total_scenes
        overall = ((file_idx - 1) * file_weight) + (scene_fraction * file_weight)
        overall = max(0.0, min(1.0, overall))

        status_text = f"🎬 [{file_idx}/{total_files}] Scene {scene_idx}/{total_scenes} — {msg}"
        self.after(0, lambda: (
            self.progress_bar.set(overall),
            self.set_status(status_text, color="#2563EB")
        ))

    def action_stop_bot(self):
        """Gửi tín hiệu dừng khẩn cấp cho Bot."""
        if not self.stop_bot_event.is_set():
            self.stop_bot_event.set()
            self.btn_stop_bot.configure(state="disabled")
            self.set_status("⏳ Đang gửi lệnh Dừng Bot (chờ lưu CSV dở dang)...", color="#EF4444")
            self.log("⏹ [USER] Người dùng bấm nút '⏹ DỪNG BOT'!")

    def action_open_logs(self):
        """Mở thư mục logs/ trong Windows Explorer."""
        os.makedirs(DIR_LOGS, exist_ok=True)
        try:
            os.startfile(DIR_LOGS)
        except Exception:
            subprocess.Popen(f'explorer "{DIR_LOGS}"')

    def browse_file_a(self):
        dirs = self._get_current_project_dirs()
        filename = filedialog.askopenfilename(
            initialdir=dirs["input_txt"],
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
        )
        if filename:
            self.path_a.set(normalize_path(filename))

    def browse_file_or_folder_a(self):
        """Hộp thoại hỏi chọn File hay Folder rồi gán vào path_a."""
        dirs = self._get_current_project_dirs()
        # Thử chọn file trước; nếu user huỷ thì thử chọn folder
        choice = messagebox.askquestion(
            "Chọn nguồn Input",
            "Bạn muốn chọn:\n• YES → Một file TXT cụ thể\n• NO  → Cả thư mục (hàng loạt)",
            icon="question"
        )
        if choice == "yes":
            filename = filedialog.askopenfilename(
                initialdir=dirs["input_txt"],
                filetypes=[("Text files", "*.txt"), ("All files", "*.*")]
            )
            if filename:
                self.path_a.set(normalize_path(filename))
        else:
            folder = filedialog.askdirectory(initialdir=dirs["input_txt"])
            if folder:
                self.path_a.set(normalize_path(folder))

    def browse_folder_a(self):
        dirs = self._get_current_project_dirs()
        folder = filedialog.askdirectory(initialdir=dirs["input_txt"])
        if folder:
            self.path_a.set(normalize_path(folder))

    def browse_file_b(self):
        dirs = self._get_current_project_dirs()
        filename = filedialog.asksaveasfilename(
            initialdir=dirs["converted_csv"],
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")]
        )
        if filename:
            self.path_b.set(normalize_path(filename))

    def open_videos_folder(self):
        """Mở thư mục 4_output_videos trên Windows Explorer."""
        dirs = self._get_current_project_dirs()
        vid_dir = dirs["output_videos"]
        os.makedirs(vid_dir, exist_ok=True)
        try:
            os.startfile(vid_dir)
        except Exception as e:
            messagebox.showinfo("Thư mục Video", f"Đường dẫn video:\n{vid_dir}")

    def _center_popup(self, win, width, height):
        """Căn giữa cửa sổ popup theo cửa sổ chính."""
        try:
            self.update_idletasks()
            x = self.winfo_x() + (self.winfo_width() - width) // 2
            y = self.winfo_y() + (self.winfo_height() - height) // 2
            win.geometry(f"{width}x{height}+{max(0, x)}+{max(0, y)}")
        except Exception:
            win.geometry(f"{width}x{height}")

    def _resolve_project_logo_path(self):
        """Trả về đường dẫn file Logo Page hợp lệ của dự án hiện tại (không phụ thuộc checkbox)."""
        candidate = (self.project_logo_var.get() or "").strip()
        if not candidate or not os.path.isfile(candidate):
            proj_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME
            candidate = get_project_logo_path(proj_name)
        return candidate if candidate and os.path.isfile(candidate) else None

    def _prepare_raw_backup_pairs(self, video_paths):
        """
        Sao lưu từng file video gốc vào thư mục con _raw_videos/ (nếu chưa có bản backup)
        và trả về danh sách (raw_backup_path, target_video_path) để xóa logo Gemini.
        """
        import shutil as _shutil

        pairs = []
        for video_path in video_paths:
            abs_path = os.path.abspath(video_path)
            parent_dir = os.path.dirname(abs_path)
            fname = os.path.basename(abs_path)
            if os.path.basename(parent_dir).lower() == "_raw_videos":
                raw_backup = abs_path
                target_out = os.path.join(os.path.dirname(parent_dir), fname)
            else:
                raw_dir = os.path.join(parent_dir, "_raw_videos")
                os.makedirs(raw_dir, exist_ok=True)
                raw_backup = os.path.join(raw_dir, fname)
                if not os.path.exists(raw_backup):
                    _shutil.copy2(abs_path, raw_backup)
                target_out = abs_path
            pairs.append((raw_backup, target_out))
        return pairs

    def action_remove_logo_selected_videos(self):
        """Chọn 1 hoặc nhiều file video bất kỳ để xóa logo Gemini (sao lưu bản gốc vào _raw_videos/)."""
        gwr_dir = self.gwr_dir_var.get().strip() or get_gwr_dir()
        ok_gwr, info_gwr = check_gwr_installation(gwr_dir)
        if not ok_gwr:
            messagebox.showerror("Tool xóa logo chưa sẵn sàng", info_gwr)
            return

        dirs = self._get_current_project_dirs()
        vid_dir = dirs.get("output_videos", "")
        if vid_dir:
            os.makedirs(vid_dir, exist_ok=True)

        files = filedialog.askopenfilenames(
            initialdir=vid_dir if vid_dir and os.path.isdir(vid_dir) else None,
            title="Chọn 1 hoặc nhiều video cần xóa logo Gemini",
            filetypes=[
                ("Video files", "*.mp4 *.mov *.mkv *.avi"),
                ("Tất cả file", "*.*"),
            ],
        )
        if not files:
            return

        files = [os.path.normpath(f) for f in files if os.path.isfile(f)]
        if not files:
            return

        preview_names = [f"• {os.path.basename(f)}" for f in files[:8]]
        if len(files) > 8:
            preview_names.append(f"... và {len(files) - 8} video khác")

        confirm = messagebox.askyesno(
            "Xác nhận xóa logo Gemini",
            f"Đã chọn {len(files)} video:\n"
            + "\n".join(preview_names)
            + "\n\nBản gốc sẽ được sao lưu vào thư mục con _raw_videos/ trước khi xóa logo.\n"
            "Bắt đầu xử lý ngay?",
        )
        if not confirm:
            return

        status_win = ctk.CTkToplevel(self)
        status_win.title("Đang xóa logo Gemini")
        status_win.resizable(False, False)
        status_win.transient(self)
        self._center_popup(status_win, 500, 185)

        ctk.CTkLabel(
            status_win,
            text=f"✨  Đang xóa logo Gemini ({len(files)} video)...",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=DS["text_primary"]
        ).pack(anchor="w", padx=20, pady=(18, 6))

        lbl_prog = ctk.CTkLabel(
            status_win,
            text="⚙️ Đang khởi tạo worker xóa logo...",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#2563EB",
            wraplength=460,
            justify="left"
        )
        lbl_prog.pack(anchor="w", padx=20, pady=(8, 0))

        def update_prog(txt):
            self.after(0, lambda t=txt: lbl_prog.configure(text=t) if status_win.winfo_exists() else None)

        def run_clean_files_thread():
            pairs = self._prepare_raw_backup_pairs(files)
            self.log(f"\n✨ [XÓA LOGO LẺ] Bắt đầu xóa logo Gemini cho {len(pairs)} video đã chọn...")
            res = remove_videos_batch(
                pairs,
                gwr_dir=gwr_dir,
                logger=self.log,
                progress_callback=lambda i, total, n: update_prog(f"✨ Đang xóa logo [{i}/{total}]: {n}"),
            )

            def on_done():
                try:
                    if status_win.winfo_exists():
                        status_win.destroy()
                except Exception:
                    pass
                ok_cnt = len(res.get("succeeded", []))
                fail_cnt = len(res.get("failed", []))
                msg = (
                    f"Đã xóa logo xong: {ok_cnt}/{len(pairs)} video thành công"
                    + (f" ({fail_cnt} video lỗi/fallback)." if fail_cnt else ".")
                )
                first_dir = os.path.dirname(pairs[0][1]) if pairs else ""
                if first_dir:
                    msg += f"\n\nThư mục chứa file: {first_dir}"
                messagebox.showinfo("Hoàn tất xóa logo", msg)

            self.after(0, on_done)

        threading.Thread(target=run_clean_files_thread, daemon=True).start()

    def action_stitch_videos(self):
        """Ghép video: chọn thư mục -> chọn xóa logo Gemini (tất cả hoặc từng cảnh) / gắn logo của tôi -> ghép _FULL.mp4."""
        from src.video_stitcher import get_sorted_scene_videos

        dirs = self._get_current_project_dirs()
        vid_dir = dirs.get("output_videos", "")
        if vid_dir:
            os.makedirs(vid_dir, exist_ok=True)

        folder = filedialog.askdirectory(
            initialdir=vid_dir if vid_dir and os.path.isdir(vid_dir) else None,
            title="Chọn thư mục tập phim cần ghép"
        )
        if not folder:
            return

        folder = os.path.normpath(folder)
        scenes = get_sorted_scene_videos(folder)
        if not scenes:
            messagebox.showwarning(
                "Không tìm thấy scene",
                "Không tìm thấy video Scene nào (Scene_*.mp4) trong thư mục:\n"
                f"{folder}\n\n"
                "Vui lòng chọn thư mục chứa các file cảnh cần ghép."
            )
            return

        ep_name = os.path.basename(folder)
        full_file = os.path.join(folder, f"{ep_name}_FULL.mp4")
        has_existing_full = os.path.exists(full_file) and os.path.getsize(full_file) > 0

        gwr_dir = self.gwr_dir_var.get().strip() or get_gwr_dir()
        ok_gwr, info_gwr = check_gwr_installation(gwr_dir)

        opt_win = ctk.CTkToplevel(self)
        opt_win.title("Tùy chọn Ghép Video")
        opt_win.resizable(True, True)
        opt_win.minsize(540, 520)
        opt_win.transient(self)
        opt_win.grab_set()

        ctk.CTkLabel(
            opt_win,
            text=f"🎞  Ghép Video: {ep_name}",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=DS["text_primary"],
            wraplength=530,
            justify="left"
        ).pack(anchor="w", padx=20, pady=(16, 4))

        ctk.CTkLabel(
            opt_win,
            text=f"Số cảnh tìm thấy: {len(scenes)} cảnh  •  Đầu ra: {ep_name}_FULL.mp4",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=DS["text_secondary"],
            wraplength=530,
            justify="left"
        ).pack(anchor="w", padx=20, pady=(0, 6))

        if has_existing_full:
            ctk.CTkLabel(
                opt_win,
                text=f"⚠️ Đã có sẵn {os.path.basename(full_file)} — khi ghép sẽ ghi đè file này.",
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                text_color=DS["warning_text"],
                wraplength=530,
                justify="left"
            ).pack(anchor="w", padx=20, pady=(0, 6))

        # Ghim thanh nút hành động ở đáy trước khi pack khung nội dung co giãn
        btn_dlg_row = ctk.CTkFrame(opt_win, fg_color="transparent")
        btn_dlg_row.pack(side="bottom", fill="x", padx=20, pady=(6, 16))

        opt_box = ctk.CTkFrame(
            opt_win,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8
        )
        opt_box.pack(fill="both", expand=True, padx=20, pady=(4, 6))

        var_remove_gemini = ctk.BooleanVar(
            value=bool(self.auto_remove_watermark.get()) and ok_gwr
        )
        ctk.CTkCheckBox(
            opt_box,
            text="✨ Xóa logo Gemini trước khi ghép",
            variable=var_remove_gemini,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_primary"],
            fg_color=DS["ai_indigo"],
            hover_color=DS["ai_indigo_hover"],
            border_color=DS["border_strong"],
            corner_radius=4
        ).pack(anchor="w", padx=14, pady=(12, 2))

        ctk.CTkLabel(
            opt_box,
            text=(
                "Bản gốc sẽ được sao lưu vào _raw_videos/ trước khi xóa."
                if ok_gwr else f"⚠️ Tool xóa logo chưa sẵn sàng ({info_gwr})"
            ),
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_muted"] if ok_gwr else DS["error"],
            wraplength=440,
            justify="left"
        ).pack(anchor="w", padx=38, pady=(0, 6))

        scene_header = ctk.CTkFrame(opt_box, fg_color="transparent")
        scene_header.pack(fill="x", padx=(38, 14), pady=(0, 4))

        lbl_scene_sel = ctk.CTkLabel(
            scene_header,
            text=f"Cảnh cần xóa logo ({len(scenes)}/{len(scenes)}):",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color=DS["text_secondary"],
            anchor="w"
        )
        lbl_scene_sel.pack(side="left", fill="x", expand=True)

        scene_clean_vars = []

        def _update_scene_count():
            cnt = sum(1 for v, _ in scene_clean_vars if v.get())
            lbl_scene_sel.configure(text=f"Cảnh cần xóa logo ({cnt}/{len(scene_clean_vars)}):")

        def _set_all_scenes(val):
            for v, _ in scene_clean_vars:
                v.set(val)
            if val:
                var_remove_gemini.set(True)
            _update_scene_count()

        ctk.CTkButton(
            scene_header,
            text="Bỏ chọn",
            width=60,
            height=22,
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["panel_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=4,
            command=lambda: _set_all_scenes(False)
        ).pack(side="right", padx=(4, 0))

        ctk.CTkButton(
            scene_header,
            text="Tất cả",
            width=54,
            height=22,
            font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
            fg_color=DS["panel_bg"],
            text_color=DS["ai_indigo"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=4,
            command=lambda: _set_all_scenes(True)
        ).pack(side="right")

        scene_scroll = ctk.CTkScrollableFrame(
            opt_box,
            height=110,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6
        )
        scene_scroll.pack(fill="x", padx=(38, 14), pady=(0, 10))

        for _, spath in scenes:
            svar = ctk.BooleanVar(value=True)
            scene_clean_vars.append((svar, spath))
            ctk.CTkCheckBox(
                scene_scroll,
                text=os.path.basename(spath),
                variable=svar,
                command=_update_scene_count,
                font=ctk.CTkFont(family="Segoe UI", size=10),
                text_color=DS["text_primary"],
                fg_color=DS["ai_indigo"],
                hover_color=DS["ai_indigo_hover"],
                border_color=DS["border_strong"],
                corner_radius=4,
                height=22
            ).pack(anchor="w", padx=6, pady=2)

        cur_logo = self._resolve_project_logo_path()
        var_overlay_logo = ctk.BooleanVar(
            value=bool(self.auto_overlay_logo.get()) and bool(cur_logo)
        )
        ctk.CTkCheckBox(
            opt_box,
            text="🖼️ Gắn Logo của tôi (Logo Page) vào video",
            variable=var_overlay_logo,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=DS["text_primary"],
            fg_color="#059669",
            hover_color="#047857",
            border_color=DS["border_strong"],
            corner_radius=4
        ).pack(anchor="w", padx=14, pady=(2, 2))

        logo_pick_row = ctk.CTkFrame(opt_box, fg_color="transparent")
        logo_pick_row.pack(fill="x", padx=(38, 14), pady=(0, 12))

        lbl_dlg_logo = ctk.CTkLabel(
            logo_pick_row,
            text=f"{'✅ ' + os.path.basename(cur_logo) if cur_logo else '⚪ Chưa chọn ảnh Logo Page'}",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["success"] if cur_logo else DS["text_muted"],
            anchor="w"
        )
        lbl_dlg_logo.pack(side="left", fill="x", expand=True)

        def _pick_logo_in_dialog():
            self.action_choose_project_logo()
            new_logo = self._resolve_project_logo_path()
            if new_logo:
                lbl_dlg_logo.configure(text=f"✅ {os.path.basename(new_logo)}", text_color=DS["success"])
                var_overlay_logo.set(True)

        ctk.CTkButton(
            logo_pick_row,
            text="Chọn ảnh...",
            width=78,
            height=24,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            fg_color=DS["panel_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=5,
            command=_pick_logo_in_dialog
        ).pack(side="right")

        def _on_start_stitch():
            do_clean_gemini = bool(var_remove_gemini.get())
            do_overlay_logo = bool(var_overlay_logo.get())

            clean_video_paths = []
            if do_clean_gemini:
                ok_now, info_now = check_gwr_installation(gwr_dir)
                if not ok_now:
                    messagebox.showerror("Tool xóa logo chưa sẵn sàng", info_now, parent=opt_win)
                    return
                clean_video_paths = [p for v, p in scene_clean_vars if v.get()]
                if not clean_video_paths:
                    messagebox.showwarning(
                        "Chưa chọn cảnh",
                        "Bạn đang bật 'Xóa logo Gemini' nhưng chưa tích chọn cảnh nào.\n"
                        "Hãy tích ít nhất 1 cảnh hoặc bỏ tích 'Xóa logo Gemini'.",
                        parent=opt_win
                    )
                    return

            selected_logo = None
            if do_overlay_logo:
                selected_logo = self._resolve_project_logo_path()
                if not selected_logo:
                    messagebox.showwarning(
                        "Chưa có Logo Page",
                        "Bạn đang tích chọn gắn Logo của tôi nhưng chưa có ảnh Logo Page.\n"
                        "Hãy bấm 'Chọn ảnh...' hoặc bỏ tích tùy chọn này.",
                        parent=opt_win
                    )
                    return

            opt_win.destroy()
            self._execute_stitch_job(
                folder=folder,
                ep_name=ep_name,
                scenes=scenes,
                clean_video_paths=clean_video_paths,
                gwr_dir=gwr_dir,
                logo_path=selected_logo,
            )

        ctk.CTkButton(
            btn_dlg_row,
            text="Hủy",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            width=84,
            height=32,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            command=opt_win.destroy
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            btn_dlg_row,
            text="🎞 Bắt đầu Ghép Video",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            width=165,
            height=34,
            fg_color="#059669",
            text_color="#FFFFFF",
            hover_color="#047857",
            command=_on_start_stitch
        ).pack(side="right")

        opt_win.update_idletasks()
        req_h = max(560, opt_win.winfo_reqheight() + 24)
        self._center_popup(opt_win, 580, min(req_h, 720))

    def _execute_stitch_job(self, folder, ep_name, scenes, clean_video_paths, gwr_dir, logo_path):
        """Chạy nền bước xóa logo Gemini cho các cảnh đã chọn (nếu có) và ghép video _FULL.mp4."""
        from src.video_stitcher import stitch_episode_videos

        status_win = ctk.CTkToplevel(self)
        status_win.title("Đang xử lý video")
        status_win.resizable(False, False)
        status_win.transient(self)
        self._center_popup(status_win, 500, 190)

        ctk.CTkLabel(
            status_win,
            text="🎞  Đang xử lý & ghép video...",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=DS["text_primary"]
        ).pack(anchor="w", padx=20, pady=(18, 6))

        clean_label = f"{len(clean_video_paths)}/{len(scenes)} cảnh" if clean_video_paths else "Không"
        opts_summary = [
            f"Xóa logo Gemini: {clean_label}",
            f"Logo của tôi: {'Có' if logo_path else 'Không'}",
        ]
        ctk.CTkLabel(
            status_win,
            text=f"Tập: {ep_name}  •  {len(scenes)} cảnh\n" + "  |  ".join(opts_summary),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=DS["text_secondary"],
            justify="left"
        ).pack(anchor="w", padx=20)

        lbl_prog = ctk.CTkLabel(
            status_win,
            text="⚙️ Đang chuẩn bị...",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color="#2563EB",
            wraplength=460,
            justify="left"
        )
        lbl_prog.pack(anchor="w", padx=20, pady=(12, 0))

        def update_prog(txt):
            self.after(0, lambda t=txt: lbl_prog.configure(text=t) if status_win.winfo_exists() else None)

        def show_result(success, message, out_file, clean_summary=""):
            try:
                if status_win.winfo_exists():
                    status_win.destroy()
            except Exception:
                pass

            if success and out_file and os.path.exists(out_file):
                result_win = ctk.CTkToplevel(self)
                result_win.title("Ghép video thành công")
                result_win.resizable(False, False)
                result_win.transient(self)
                self._center_popup(result_win, 540, 240)

                ctk.CTkLabel(
                    result_win,
                    text="✅  Ghép video thành công",
                    font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                    text_color="#059669"
                ).pack(anchor="w", padx=20, pady=(18, 6))

                full_msg = f"{clean_summary}{message}\n\nFile: {out_file}"
                ctk.CTkLabel(
                    result_win,
                    text=full_msg,
                    font=ctk.CTkFont(family="Segoe UI", size=11),
                    text_color=DS["text_secondary"],
                    justify="left",
                    wraplength=490
                ).pack(anchor="w", padx=20, pady=(0, 12))

                btn_row = ctk.CTkFrame(result_win, fg_color="transparent")
                btn_row.pack(fill="x", padx=20, pady=(0, 16))

                ctk.CTkButton(
                    btn_row,
                    text="▶ Mở video",
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    width=110,
                    height=30,
                    fg_color="#2563EB",
                    hover_color="#1D4ED8",
                    command=lambda p=out_file: os.startfile(p) if os.path.exists(p) else None
                ).pack(side="left", padx=(0, 8))

                ctk.CTkButton(
                    btn_row,
                    text="📂 Mở thư mục",
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    width=120,
                    height=30,
                    fg_color=DS["panel_sub_bg"],
                    text_color=DS["text_primary"],
                    hover_color=DS["hover_surface"],
                    border_color=DS["border"],
                    border_width=1,
                    command=lambda p=out_file: os.startfile(os.path.dirname(p)) if os.path.exists(os.path.dirname(p)) else None
                ).pack(side="left")

                ctk.CTkButton(
                    btn_row,
                    text="Đóng",
                    font=ctk.CTkFont(family="Segoe UI", size=11),
                    width=80,
                    height=30,
                    fg_color=DS["panel_sub_bg"],
                    text_color=DS["text_secondary"],
                    hover_color=DS["hover_surface"],
                    command=result_win.destroy
                ).pack(side="right")
            else:
                messagebox.showerror(
                    "Lỗi ghép video",
                    f"Không thể ghép video.\n\n{clean_summary}{message}"
                )

        def run_thread():
            clean_summary = ""
            if clean_video_paths:
                pairs = self._prepare_raw_backup_pairs(clean_video_paths)
                self.log(f"\n✨ [GHÉP VIDEO] Xóa logo Gemini {len(pairs)} cảnh đã chọn cho tập '{ep_name}'...")
                res = remove_videos_batch(
                    pairs,
                    gwr_dir=gwr_dir,
                    logger=self.log,
                    progress_callback=lambda i, total, n: update_prog(f"✨ Đang xóa logo Gemini [{i}/{total}]: {n}"),
                )
                ok_cnt = len(res.get("succeeded", []))
                fail_cnt = len(res.get("failed", []))
                clean_summary = f"Xóa logo Gemini: {ok_cnt}/{len(pairs)} cảnh" + (f" ({fail_cnt} lỗi/fallback)" if fail_cnt else "") + "\n"

            update_prog("🎞 Đang ghép các cảnh thành _FULL.mp4...")
            ok, msg, out_f = stitch_episode_videos(folder, logger=self.log, logo_path=logo_path)
            self.after(0, lambda: show_result(ok, msg, out_f, clean_summary))

        threading.Thread(target=run_thread, daemon=True).start()

    def action_choose_gwr_dir(self):
        """Chọn thư mục chứa tool gemini-watermark-remover-main và lưu vào .env."""
        current = self.gwr_dir_var.get().strip() or get_gwr_dir()
        folder = filedialog.askdirectory(
            initialdir=current if os.path.isdir(current) else None,
            title="Chọn thư mục gemini-watermark-remover-main"
        )
        if not folder:
            return
        saved = save_gwr_dir(folder)
        self.gwr_dir_var.set(saved)
        ok, info = check_gwr_installation(saved)
        if hasattr(self, "lbl_gwr_status") and self.lbl_gwr_status:
            self.lbl_gwr_status.configure(
                text=f"{'✅' if ok else '⚠️'} Tool logo: {os.path.basename(saved)}",
                text_color=DS["success"] if ok else DS["error"],
            )
        if ok:
            self.log(f"✅ Đã kết nối tool xóa logo tại: {saved}")
        else:
            messagebox.showwarning("Thư mục chưa hợp lệ", info)

    def _get_active_logo_path(self):
        """Trả về đường dẫn logo nếu bật tính năng gắn logo và tìm thấy file hợp lệ."""
        if not self.auto_overlay_logo.get():
            return None
        return self._resolve_project_logo_path()

    def _refresh_project_logo_status(self):
        """Cập nhật lại đường dẫn và trạng thái hiển thị logo theo dự án hiện tại."""
        proj_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME
        cur_logo = get_project_logo_path(proj_name)
        self.project_logo_var.set(cur_logo)
        has_logo = bool(cur_logo and os.path.isfile(cur_logo))
        if hasattr(self, "lbl_logo_status") and self.lbl_logo_status:
            self.lbl_logo_status.configure(
                text=f"{'✅' if has_logo else '⚪'} Logo Page: {os.path.basename(cur_logo) if has_logo else 'Chưa có'}",
                text_color=DS["success"] if has_logo else DS["text_muted"],
            )

    def action_choose_project_logo(self):
        """Chọn file ảnh logo Page -> tự động bo tròn nền trong suốt và lưu vào projects/{Slug}/0_brand/logo_page.png."""
        proj_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME
        dirs = ensure_project_directories(proj_name)
        file_path = filedialog.askopenfilename(
            initialdir=dirs.get("brand_dir") if os.path.isdir(dirs.get("brand_dir", "")) else None,
            title="Chọn ảnh Logo Page (PNG / JPG)",
            filetypes=[
                ("Ảnh Logo", "*.png *.jpg *.jpeg *.webp"),
                ("Tất cả file", "*.*"),
            ],
        )
        if not file_path:
            return
        try:
            saved_logo = save_project_logo(proj_name, file_path)
            self._refresh_project_logo_status()
            self.auto_overlay_logo.set(True)
            self.log(f"✅ Đã lưu Logo Page cho dự án '{proj_name}' tại: {saved_logo}")
        except Exception as e:
            messagebox.showerror("Lỗi nạp Logo", f"Không thể xử lý ảnh logo:\n{e}")

    def _toggle_show_api_key(self):
        self.show_api_key = not self.show_api_key
        if hasattr(self, "entry_gemini_key"):
            self.entry_gemini_key.configure(show="" if self.show_api_key else "*")
        if hasattr(self, "btn_toggle_key"):
            self.btn_toggle_key.configure(text="🙈" if self.show_api_key else "👁️")

    def action_save_api_key(self):
        key = self.gemini_api_key.get().strip()
        if not key:
            messagebox.showwarning("Cảnh báo", "Vui lòng nhập API Key trước khi lưu!")
            return
        save_gemini_api_key(key)
        self._update_api_key_badge()
        messagebox.showinfo("Thành công", "Đã lưu Gemini API Key vào cấu hình (.env)!")

    def _update_api_key_badge(self):
        key = self.gemini_api_key.get().strip()
        if hasattr(self, "lbl_key_status"):
            if key:
                self.lbl_key_status.configure(text="✅ Đã nạp Key", text_color="#059669")
            else:
                self.lbl_key_status.configure(text="⚠️ Chưa có Key", text_color="#DC2626")

    # ========================================================
    # ACTION: BIÊN KỊCH BẰNG GEMINI API
    # ========================================================

    def _on_ai_script_type_changed(self, value):
        """Xử lý khi người dùng đổi mục đích kịch bản AI giữa Video và Bài Viết Ảnh."""
        dirs = self._get_current_project_dirs()
        if "ảnh" in value.lower() or "bài viết" in value.lower():
            self.ai_script_type.set("image")
            kb_target = dirs.get("kb_images", "")
            self.ai_status_label.configure(
                text="Trạng thái: Sẵn sàng tạo Bài Viết Ảnh từ Kho tri thức images/",
                text_color=DS["ai_indigo"]
            )
            self.log(f"🖼 [GEMINI AI] Chuyển chế độ: Bài Viết (Tạo Ảnh) · KB: {kb_target}")
        else:
            self.ai_script_type.set("video")
            kb_target = dirs.get("kb_video", "")
            self.ai_status_label.configure(
                text="Trạng thái: Sẵn sàng tạo Kịch bản Video từ Kho tri thức video/",
                text_color=DS["primary"]
            )
            self.log(f"🎬 [GEMINI AI] Chuyển chế độ: Kịch Bản Video · KB: {kb_target}")

    def action_generate_ai_script(self):
        """Khởi động luồng gọi Gemini API sinh kịch bản tập phim."""
        if self.ai_is_generating:
            return

        api_key = self.gemini_api_key.get().strip()
        if not api_key:
            messagebox.showwarning(
                "Chưa có API Key",
                "Vui lòng nhập Google Gemini API Key và bấm 'Lưu Key' trước khi tạo kịch bản!\n(Lấy Free API Key tại https://aistudio.google.com)"
            )
            return

        ep_id = self.ai_ep_id.get().strip() or "001"
        topic = self.ai_topic.get().strip()
        if not topic:
            messagebox.showwarning("Thiếu thông tin", "Vui lòng nhập Tên tập hoặc Ý tưởng kịch bản!")
            return

        dirs = self._get_current_project_dirs()
        is_image_script = (self.ai_script_type.get() == "image")
        preferred_kb = dirs.get("kb_images" if is_image_script else "kb_video", "")
        # Nếu thư mục con chưa có file, fallback về thư mục 0_knowledge_base cha
        if preferred_kb and os.path.exists(preferred_kb) and len(os.listdir(preferred_kb)) > 0:
            kb_dir = preferred_kb
        else:
            kb_dir = dirs.get("knowledge_base", preferred_kb)

        if not os.path.exists(kb_dir):
            messagebox.showwarning(
                "Thiếu thư mục Tri thức",
                f"Không tìm thấy thư mục tri thức tại:\n{kb_dir}\nHãy kiểm tra lại thư mục 0_knowledge_base!"
            )
            return

        self.ai_is_generating = True
        self.ai_stop_event.clear()
        self.btn_ai_generate.configure(state="disabled", text="⏳ Đang tạo...")
        self.btn_ai_stop.configure(state="normal")
        self.btn_ai_export.configure(state="disabled")
        self.ai_status_label.configure(
            text=f"⏳ Đang nạp tri thức và kết nối Gemini ({self.gemini_model.get()})...",
            text_color="#D97706"
        )

        self.ai_script_textbox.delete("1.0", "end")
        self.ai_script_textbox.insert("end", f"/* 🎬 Đang nạp toàn bộ Tri thức V10.6 và gửi yêu cầu tới Gemini API cho Tập {ep_id}: '{topic}'...\nVui lòng chờ trong giây lát... */\n\n")

        notes = self.ai_notes.get().strip()
        model = self.gemini_model.get().strip()

        def worker():
            try:
                first_chunk = [True]

                def on_stream(chunk_text, accumulated):
                    def update_ui():
                        if first_chunk[0]:
                            self.ai_script_textbox.delete("1.0", "end")
                            first_chunk[0] = False
                        self.ai_script_textbox.insert("end", chunk_text)
                        self.ai_script_textbox.see("end")
                        self.ai_char_count_label.configure(text=f"{len(accumulated):,} ký tự")
                        self.ai_status_label.configure(
                            text="✍️ Gemini đang hoàn thiện kịch bản (Live Streaming)...",
                            text_color="#2563EB"
                        )
                    self.after(0, update_ui)

                final_text = generate_episode_script(
                    api_key=api_key,
                    kb_dir=kb_dir,
                    episode_id=ep_id,
                    topic=topic,
                    model_name=model,
                    extra_notes=notes,
                    script_type=self.ai_script_type.get(),
                    stream_callback=on_stream,
                    stop_event=self.ai_stop_event,
                )

                def on_success():
                    self.ai_is_generating = False
                    self.btn_ai_generate.configure(state="normal", text="✨ TẠO KỊCH BẢN")
                    self.btn_ai_stop.configure(state="disabled")
                    self.btn_ai_export.configure(state="normal")
                    if self.ai_stop_event.is_set():
                        self.ai_status_label.configure(
                            text="⏹ Đã dừng tạo kịch bản theo yêu cầu.",
                            text_color="#DC2626"
                        )
                    else:
                        self.ai_status_label.configure(
                            text="✅ Đã tạo xong kịch bản hoàn chỉnh! Hãy kiểm tra và bấm 'Xác nhận & Xuất'.",
                            text_color="#059669"
                        )
                        self.log(f"✨ [AI GEMINI] Tạo thành công kịch bản tập {ep_id}: '{topic}'")
                self.after(0, on_success)

            except Exception as e:
                err_msg = str(e)
                def on_error():
                    self.ai_is_generating = False
                    self.btn_ai_generate.configure(state="normal", text="✨ TẠO KỊCH BẢN")
                    self.btn_ai_stop.configure(state="disabled")
                    self.btn_ai_export.configure(state="normal")
                    self.ai_status_label.configure(
                        text=f"❌ Lỗi: {err_msg[:60]}...",
                        text_color="#DC2626"
                    )
                    self.log(f"❌ [AI GEMINI LỖI] {err_msg}", is_error=True)
                    messagebox.showerror("Lỗi Gemini API", f"Không thể tạo kịch bản:\n{err_msg}")
                self.after(0, on_error)

        threading.Thread(target=worker, daemon=True).start()

    def action_stop_ai_script(self):
        """Dừng việc sinh kịch bản AI."""
        if self.ai_is_generating:
            self.ai_stop_event.set()
            self.ai_status_label.configure(text="⏳ Đang gửi tín hiệu dừng...", text_color="#DC2626")
            self.btn_ai_stop.configure(state="disabled")

    def action_export_ai_script(self):
        """Lấy nội dung từ khung soạn thảo AI, parse và xuất TXT + CSV."""
        content = self.ai_script_textbox.get("1.0", "end").strip()
        if not content or ("SCENE" not in content.upper() and "PROMPT" not in content.upper()):
            messagebox.showwarning(
                "Cảnh báo",
                "Nội dung trong khung chưa phải là kịch bản hợp lệ!\nHãy bấm 'Tạo Kịch Bản' trước khi xuất."
            )
            return

        success, base_name, ep_id, title = self._process_and_save_script(content, source_name="GEMINI AI")
        if success and hasattr(self, "tabview"):
            # Chuyển ngay sang tab Google Flow Bot để người dùng sẵn sàng render video
            self.tabview.set("🤖  Google Flow Bot")

    # ========================================================
    # XỬ LÝ LƯU TXT & BÓC TÁCH CSV DÙNG CHUNG
    # ========================================================

    def _process_and_save_script(self, content, source_name="CLIPBOARD"):
        """Bóc tách kịch bản, lưu file TXT, xuất CSV, lưu caption và tóm tắt thoại."""
        csv_data = parse_script_to_scenes(content)
        validation_errors = validate_parsed_scenes(csv_data)
        ep_id, title, _ = extract_episode_info(content)

        if validation_errors:
            messagebox.showerror(
                "Kịch bản chưa đúng định dạng AutoFlow",
                "\n".join(f"• {error}" for error in validation_errors)
            )
            return False, "", "", ""

        # Lấy thư mục dự án hiện tại sau khi nội dung đã qua kiểm tra.
        dirs = self._get_current_project_dirs()
        base_name = make_clipboard_base_name(
            ep_id, title, date.today().strftime("%Y%m%d")
        )

        # Tránh ghi đè TXT/CSV khi dán lại cùng tập trong cùng ngày.
        candidate_base = base_name
        duplicate_index = 2
        while (
            os.path.exists(os.path.join(dirs["input_txt"], f"{candidate_base}.txt"))
            or os.path.exists(os.path.join(dirs["converted_csv"], f"{candidate_base}.csv"))
        ):
            candidate_base = f"{base_name}_{duplicate_index:02d}"
            duplicate_index += 1
        base_name = candidate_base

        # 1. Lưu file TXT vào projects/{Dự_Án}/1_input_txt/
        txt_path = normalize_path(os.path.join(dirs["input_txt"], f"{base_name}.txt"))
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(content)

        # Phân loại kịch bản: Kiểm tra có prompt Video hay không
        df = pd.DataFrame(csv_data)
        cols_lower = [str(c).strip().lower() for c in df.columns]
        has_vid_col = "video_prompt" in cols_lower
        has_vid_val = False
        if has_vid_col:
            v_series = df[[c for c in df.columns if str(c).strip().lower() == "video_prompt"][0]].dropna()
            has_vid_val = (v_series.astype(str).str.strip() != "").any()

        is_video_script = (has_vid_col and has_vid_val)
        target_txt_dir = dirs.get("video_input_txt" if is_video_script else "image_input_txt", dirs["input_txt"])
        target_csv_dir = dirs.get("video_csv" if is_video_script else "image_csv", dirs["converted_csv"])
        os.makedirs(target_txt_dir, exist_ok=True)
        os.makedirs(target_csv_dir, exist_ok=True)

        # Lưu TXT vào Workspace tương ứng
        txt_path = normalize_path(os.path.join(target_txt_dir, f"{base_name}.txt"))
        with open(txt_path, 'w', encoding='utf-8') as f:
            f.write(content)

        # 2. Bóc tách và xuất file CSV vào Workspace tương ứng
        csv_path = normalize_path(os.path.join(target_csv_dir, f"{base_name}.csv"))
        df.to_csv(csv_path, index=False, encoding='utf-8-sig')

        self._save_episode_caption(content, title, csv_path, dirs)
        self._save_episode_dialogue_summary(
            content, csv_data, ep_id, title, csv_path, dirs
        )

        # 3. Cập nhật giao diện
        self.path_a.set(txt_path)
        self.path_b.set(csv_path)

        ws_name = os.path.basename(dirs["video_root"] if is_video_script else dirs["image_root"])
        self.log(f"\n📋 [{source_name}] ĐÃ NHẬN KỊCH BẢN THÀNH CÔNG!")
        self.log(f"   📌 Tập: {ep_id} - '{title}' (Loại: {'🎬 Video' if is_video_script else '🖼 Bài Viết Ảnh'})")
        self.log(f"   📂 Workspace: {ws_name}/")
        self.log(f"   💾 TXT gốc ➔ {ws_name}/1_input_txt/{base_name}.txt")
        self.log(f"   ✅ CSV ➔ {ws_name}/2_converted_csv/{base_name}.csv (Status: Pending)")
        self.log(f"   🚀 Sẵn sàng bấm 'BẮT ĐẦU CHẠY BOT GOOGLE FLOW'!")

        self.refresh_bot_targets()
        self.refresh_pipeline_csv_list()

        messagebox.showinfo(
            "Bóc Tách Thành Công",
            f"🎉 ĐÃ LƯU & XUẤT THÀNH CÔNG TẬP {ep_id}!\n\n"
            f"• Tên tập: {title}\n"
            f"• Số lượng Scene: {len(csv_data)} cảnh\n"
            f"• File TXT gốc: 1_input_txt/{base_name}.txt\n"
            f"• Thư mục CSV: 2_converted_csv/{base_name}.csv\n\n"
            f"• Tóm tắt thoại: 4_output_videos/{base_name}/Tom_Tat_Loi_Thoai.txt\n\n"
            f"Đã tự động nạp vào danh sách chờ của Bot!"
        )
        return True, base_name, ep_id, title

    # ========================================================
    # ACTION: DÁN CLIPBOARD (1-CLICK CHI TIẾT LOG)
    # ========================================================

    def action_paste_clipboard(self):
        """Đọc clipboard, đặt tên theo ngày và tập phim, lưu TXT + xuất CSV."""
        try:
            content = self.clipboard_get()
        except Exception:
            messagebox.showwarning(
                "Cảnh báo",
                "Không thể đọc Clipboard hoặc Clipboard đang trống!\nHãy bấm Copy kịch bản từ AI trước."
            )
            return

        if not content or ("SCENE" not in content.upper() and "PROMPT" not in content.upper()):
            messagebox.showwarning(
                "Cảnh báo",
                "Nội dung trong Clipboard không phải là kịch bản hợp lệ!\nHãy kiểm tra lại nội dung vừa Copy."
            )
            return

        self._process_and_save_script(content, source_name="CLIPBOARD")

    # ========================================================
    # ACTION: CONVERT A → B (NÂNG CẤP CHI TIẾT LOG TỪNG FILE)
    # ========================================================

    def action_convert(self):
        """Đọc file TXT lẻ hoặc toàn bộ Folder TXT → parse → xuất CSV."""
        input_path = self.path_a.get().strip()
        dirs = self._get_current_project_dirs()

        if not input_path or not os.path.exists(input_path):
            input_path = dirs["input_txt"]
            self.path_a.set(normalize_path(input_path))

        # XỬ LÝ CONVERT HÀNG LOẠT NẾU LÀ THƯ MỤC (FOLDER)
        if os.path.isdir(input_path):
            txt_files = [
                os.path.join(input_path, f) for f in os.listdir(input_path)
                if f.lower().endswith(".txt")
            ]

            if not txt_files:
                messagebox.showwarning(
                    "Cảnh báo",
                    f"Không tìm thấy file kịch bản .txt nào trong thư mục:\n{input_path}"
                )
                return

            out_dir = dirs["converted_csv"]
            os.makedirs(out_dir, exist_ok=True)

            success_count = 0
            duplicate_count = 0
            total_scenes = 0

            self.log(f"\n📦 [BATCH CONVERT] BẮT ĐẦU CHUYỂN ĐỔI {len(txt_files)} FILE TXT...")
            self.log(f"   📂 Nguồn: {normalize_path(input_path)}")

            last_created_csv = ""
            for idx, txt_file in enumerate(sorted(txt_files), start=1):
                try:
                    with open(txt_file, 'r', encoding='utf-8') as f:
                        content = f.read()

                    csv_data = parse_script_to_scenes(content)
                    validation_errors = validate_parsed_scenes(csv_data)
                    if validation_errors:
                        details = "; ".join(validation_errors)
                        self.log(f"   ⚠️ [{idx}/{len(txt_files)}] {os.path.basename(txt_file)} ➔ Skip: {details}")
                        continue

                    ep_id, title, _ = extract_episode_info(content)
                    base_name = make_clipboard_base_name(
                        ep_id, title, date.today().strftime("%Y%m%d")
                    )
                    existing_csv = find_existing_converted_csv(
                        out_dir, f"{base_name}.csv"
                    )
                    if existing_csv:
                        duplicate_count += 1
                        self._save_episode_dialogue_summary(
                            content, csv_data, ep_id, title, existing_csv, dirs
                        )
                        self.log(
                            f"   ⏭️ [{idx}/{len(txt_files)}] {os.path.basename(txt_file)} "
                            f"➔ Đã có {os.path.basename(existing_csv)}, bỏ qua."
                        )
                        continue

                    out_csv = normalize_path(os.path.join(out_dir, f"{base_name}.csv"))
                    df = pd.DataFrame(csv_data)
                    df.to_csv(out_csv, index=False, encoding='utf-8-sig')
                    self._save_episode_caption(content, title, out_csv, dirs)
                    self._save_episode_dialogue_summary(
                        content, csv_data, ep_id, title, out_csv, dirs
                    )

                    success_count += 1
                    total_scenes += len(csv_data)
                    last_created_csv = out_csv
                    self.log(f"   📌 [{idx}/{len(txt_files)}] {os.path.basename(txt_file)} ➔ ✅ {len(csv_data)} Scene ➔ {base_name}.csv")
                except Exception as e:
                    self.log(f"   ❌ [{idx}/{len(txt_files)}] Lỗi xử lý {os.path.basename(txt_file)}: {e}")

            if last_created_csv:
                self.path_b.set(normalize_path(last_created_csv))

            self.log(
                f"🎉 HOÀN THÀNH CONVERT HÀNG LOẠT: tạo {success_count} CSV "
                f"({total_scenes} Scene), bỏ qua {duplicate_count} file đã có CSV "
                f"➔ 2_converted_csv/\n"
            )

            self.refresh_bot_targets()
            self.refresh_pipeline_csv_list()

            messagebox.showinfo(
                "Hoàn tất Convert Hàng Loạt",
                f"Đã tạo CSV cho {success_count}/{len(txt_files)} file kịch bản.\n"
                f"• Bỏ qua vì CSV đã tồn tại: {duplicate_count} file.\n\n"
                f"• Tổng số Scene: {total_scenes} cảnh\n"
                f"• File tóm tắt thoại được lưu trong thư mục riêng của từng tập.\n"
                f"• File không đạt kiểm tra được bỏ qua; xem Log để biết chi tiết.\n"
                f"• Thư mục CSV: 2_converted_csv/\n\n"
                f"Sẵn sàng bấm 'BẮT ĐẦU CHẠY BOT GOOGLE FLOW'!"
            )
            return

        # XỬ LÝ CONVERT 1 FILE LẺ NẾU LÀ FILE
        try:
            with open(input_path, 'r', encoding='utf-8') as f:
                content = f.read()

            csv_data = parse_script_to_scenes(content)
            validation_errors = validate_script_for_autoflow(content, csv_data)
            if validation_errors:
                messagebox.showerror(
                    "Kịch bản chưa đúng định dạng AutoFlow",
                    "\n".join(f"• {error}" for error in validation_errors)
                )
                return

            output_path = self.path_b.get().strip()
            ep_id, title, _ = extract_episode_info(content)
            if os.path.isdir(output_path):
                output_dir = output_path
            elif output_path.lower().endswith(".csv"):
                output_dir = os.path.dirname(output_path) or dirs["converted_csv"]
            else:
                output_dir = dirs["converted_csv"]

            base_name = make_clipboard_base_name(
                ep_id, title, date.today().strftime("%Y%m%d")
            )
            existing_csv = find_existing_converted_csv(
                output_dir, f"{base_name}.csv"
            )
            if existing_csv:
                existing_csv = normalize_path(existing_csv)
                self.path_b.set(existing_csv)
                self._save_episode_dialogue_summary(
                    content, csv_data, ep_id, title, existing_csv, dirs
                )
                self.log(
                    f"\n⏭️ BỎ QUA CONVERT: Đã có CSV cho tập này: "
                    f"{os.path.basename(existing_csv)}"
                )
                messagebox.showinfo(
                    "CSV đã tồn tại",
                    f"Đã có CSV cho tập này nên không tạo file trùng:\n{existing_csv}",
                )
                return

            os.makedirs(output_dir, exist_ok=True)
            output_path = normalize_path(
                os.path.join(output_dir, f"{base_name}.csv")
            )
            self.path_b.set(output_path)

            df = pd.DataFrame(csv_data)
            df.to_csv(output_path, index=False, encoding='utf-8-sig')
            self._save_episode_caption(content, title, output_path, dirs)
            self._save_episode_dialogue_summary(
                content, csv_data, ep_id, title, output_path, dirs
            )

            self.log(f"\n✅ CONVERT THÀNH CÔNG FILE LẺ: {os.path.basename(input_path)}")
            self.log(f"   📊 Bóc tách {len(csv_data)} Scene ➔ 2_converted_csv/{os.path.basename(output_path)}")
            self.refresh_bot_targets()
            self.refresh_pipeline_csv_list()
            messagebox.showinfo(
                "Thành công",
                f"Đã xuất file CSV gồm {len(csv_data)} Scene tại:\n{output_path}\n\n"
                f"File tóm tắt thoại nằm trong thư mục tập tương ứng ở "
                f"4_output_videos/{os.path.splitext(os.path.basename(output_path))[0]}/",
            )

        except Exception as e:
            self.log(f"❌ Lỗi Convert: {str(e)}")
            messagebox.showerror("Lỗi Convert", str(e))

    def _save_episode_caption(self, content, title, csv_path, dirs):
        """Save the script's social section beside the episode's future video renders."""
        episode_output_dir = FlowBot._get_episode_output_dir(
            os.path.basename(csv_path), dirs
        )
        try:
            caption_path = save_caption_from_content(
                content,
                episode_output_dir,
                title or os.path.splitext(os.path.basename(csv_path))[0],
            )
        except OSError as error:
            self.log(f"❌ [CAPTION] Không lưu được caption: {error}")
            messagebox.showerror(
                "Không lưu được caption",
                f"CSV đã được tạo nhưng caption chưa lưu được:\n{error}",
            )
            return

        if caption_path:
            relative_path = os.path.relpath(caption_path, dirs["project_root"])
            self.log(f"📝 [CAPTION] Đã lưu caption ➔ {relative_path}")
        else:
            self.log(
                f"⚠️ [CAPTION] Không tìm thấy heading PHẦN 3 trong "
                f"{os.path.basename(csv_path)}; chưa tạo file caption."
            )

    def _save_episode_dialogue_summary(
        self, content, scenes, episode_id, title, csv_path, dirs
    ):
        """Save per-scene spoken dialogue beside the episode's video renders."""
        episode_output_dir = FlowBot._get_episode_output_dir(
            os.path.basename(csv_path), dirs
        )
        try:
            summary_path, dialogue_count = save_dialogue_summary(
                scenes, episode_output_dir, episode_id, title, content
            )
        except OSError as error:
            self.log(f"❌ [LỜI THOẠI] Không lưu được file tóm tắt: {error}")
            messagebox.showerror(
                "Không lưu được tóm tắt lời thoại",
                f"CSV đã được xử lý nhưng file tóm tắt lời thoại chưa lưu được:\n{error}",
            )
            return

        relative_path = os.path.relpath(summary_path, dirs["project_root"])
        if dialogue_count:
            self.log(
                f"🗣️ [LỜI THOẠI] Đã lưu {dialogue_count} câu thoại ➔ {relative_path}"
            )
        else:
            self.log(
                f"⚠️ [LỜI THOẠI] Đã tạo {relative_path} nhưng không trích xuất "
                "được câu thoại; hãy kiểm tra Video_Prompt."
            )

    # ========================================================
    # ACTION: CHẠY BOT & QUẢN LÝ NGUỒN FILE (MỚI / DỞ DANG)
    # ========================================================

    def _on_source_tab_changed(self, value):
        """Xử lý khi người dùng chuyển giữa Tab File Mới và Tab File Dở Dang."""
        if "Dở Dang" in value or "pending" in value.lower():
            self.bot_source_mode.set("pending")
        else:
            self.bot_source_mode.set("new")
        self.refresh_bot_targets()
        self.refresh_pipeline_csv_list()

    def _open_csv_file_external(self, path):
        """Mở file CSV bằng ứng dụng mặc định trên máy (Excel/Notepad)."""
        if os.path.exists(path):
            try:
                os.startfile(path)
            except Exception:
                messagebox.showinfo("Mở File", f"Đường dẫn file:\n{path}")
        else:
            messagebox.showwarning("Cảnh báo", f"Không tìm thấy file:\n{path}")

    def _open_csv_file(self, path):
        """Mở trình Xem/Sửa Nhanh CSV ngay trong app (hỗ trợ lọc cảnh lỗi, sửa prompt & đổi Status)."""
        if not os.path.exists(path):
            messagebox.showwarning("Cảnh báo", f"Không tìm thấy file:\n{path}")
            return

        try:
            df = pd.read_csv(path)
        except Exception as e:
            if messagebox.askyesno(
                "Lỗi đọc CSV",
                f"Không thể nạp file vào trình sửa nhanh:\n{e}\n\nBạn có muốn mở bằng ứng dụng ngoài không?"
            ):
                self._open_csv_file_external(path)
            return

        if 'Status' not in df.columns:
            df['Status'] = 'Pending'

        win = ctk.CTkToplevel(self)
        win.title(f"✏️ Sửa nhanh CSV — {os.path.basename(path)}")
        win.geometry("960x660")
        win.minsize(760, 500)
        win.configure(fg_color=DS["app_bg"])
        win.transient(self)
        win.grab_set()
        try:
            self.update_idletasks()
            x = self.winfo_rootx() + max(20, (self.winfo_width() - 960) // 2)
            y = self.winfo_rooty() + max(20, (self.winfo_height() - 660) // 2)
            win.geometry(f"960x660+{x}+{y}")
        except Exception:
            pass

        # Header
        top_bar = ctk.CTkFrame(
            win,
            fg_color=DS["panel_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=10
        )
        top_bar.pack(fill="x", padx=14, pady=(12, 8))

        title_col = ctk.CTkFrame(top_bar, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True, padx=12, pady=8)

        ctk.CTkLabel(
            title_col,
            text=f"✏️ {os.path.basename(path)}",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=DS["text_primary"],
            anchor="w"
        ).pack(anchor="w")

        lbl_stats = ctk.CTkLabel(
            title_col,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_secondary"],
            anchor="w"
        )
        lbl_stats.pack(anchor="w", pady=(2, 0))

        btn_col = ctk.CTkFrame(top_bar, fg_color="transparent")
        btn_col.pack(side="right", padx=12, pady=8)

        ctk.CTkButton(
            btn_col,
            text="📂 Mở Excel/Notepad",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=136,
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=lambda p=path: self._open_csv_file_external(p)
        ).pack(side="right", padx=(6, 0))

        # Thanh lọc & thao tác nhanh
        filter_bar = ctk.CTkFrame(win, fg_color="transparent")
        filter_bar.pack(fill="x", padx=14, pady=(0, 6))

        filter_var = ctk.StringVar(value="Tất cả")
        row_controls = []

        def _update_stats_label():
            total = len(row_controls)
            done_c = sum(1 for rc in row_controls if rc["status_var"].get().strip().lower() == "done")
            pol_c = sum(1 for rc in row_controls if rc["status_var"].get().strip().lower() == "policy_blocked")
            ndl_c = sum(1 for rc in row_controls if rc["status_var"].get().strip().lower() == "rendered_need_download")
            pend_c = total - done_c - pol_c - ndl_c
            lbl_stats.configure(
                text=f"Tổng {total} cảnh  •  ✅ Done: {done_c}  •  ⏳ Pending: {pend_c}  •  🚫 Policy_Blocked: {pol_c}  •  ⚠️ Chờ tải: {ndl_c}"
            )

        def _apply_filter(choice=None):
            mode = choice or filter_var.get()
            for rc in row_controls:
                st = rc["status_var"].get().strip().lower()
                show = True
                if "Bị chặn" in mode:
                    show = st in ("policy_blocked", "rendered_need_download")
                elif "Chưa Done" in mode:
                    show = (st != "done")
                if show:
                    rc["card"].pack(fill="x", padx=6, pady=5)
                else:
                    rc["card"].pack_forget()

        filter_seg = ctk.CTkSegmentedButton(
            filter_bar,
            values=["Tất cả", "⏳ Chưa Done", "🚫 Bị chặn / Chờ tải"],
            variable=filter_var,
            command=_apply_filter,
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            selected_color=DS["primary"][0],
            selected_hover_color=DS["primary_hover"][0],
            unselected_color=DS["panel_bg"],
            unselected_hover_color=DS["hover_surface"],
            text_color=DS["text_primary"],
            height=28,
            corner_radius=6,
        )
        filter_seg.pack(side="left")

        def _reset_policy_to_pending():
            changed = 0
            for rc in row_controls:
                if rc["status_var"].get().strip().lower() == "policy_blocked":
                    rc["status_var"].set("Pending")
                    changed += 1
            _update_stats_label()
            _apply_filter()
            messagebox.showinfo(
                "Đặt lại trạng thái",
                f"Đã chuyển {changed} cảnh Policy_Blocked về Pending.\nNhớ bấm '💾 Lưu CSV' để lưu thay đổi.",
                parent=win,
            )

        ctk.CTkButton(
            filter_bar,
            text="🔄 Đặt Policy_Blocked ➔ Pending",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            height=28,
            fg_color=DS["warning_bg"],
            text_color=DS["warning_text"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=_reset_policy_to_pending,
        ).pack(side="right")

        # Danh sách Scene cuộn được
        scroll_box = ctk.CTkScrollableFrame(
            win,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=10
        )
        scroll_box.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        has_kf_col = 'Keyframe_Prompt' in df.columns
        has_vp_col = 'Video_Prompt' in df.columns
        status_options = ["Pending", "Done", "Policy_Blocked", "Rendered_Need_Download"]

        for idx, row in df.iterrows():
            raw_status = str(row.get('Status', 'Pending')).strip()
            if not raw_status or raw_status.lower() == 'nan':
                raw_status = 'Pending'
            opts = list(status_options)
            if raw_status not in opts:
                opts.append(raw_status)

            card = ctk.CTkFrame(
                scroll_box,
                fg_color=DS["panel_bg"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=8
            )
            card.pack(fill="x", padx=6, pady=5)

            top_r = ctk.CTkFrame(card, fg_color="transparent")
            top_r.pack(fill="x", padx=10, pady=(8, 4))

            s_id = row.get('Scene_ID', idx + 1)
            s_name = str(row.get('Scene_Name', f'Scene {idx + 1}')).strip()
            chars = str(row.get('Characters', '')).strip()
            if chars.lower() in ('nan', 'none'):
                chars = ''
            header_txt = f"#{s_id}  {s_name}"
            if chars:
                header_txt += f"   •   👤 {chars}"

            ctk.CTkLabel(
                top_r,
                text=header_txt,
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=DS["text_primary"],
                anchor="w"
            ).pack(side="left", fill="x", expand=True)

            st_var = ctk.StringVar(value=raw_status)
            st_menu = ctk.CTkOptionMenu(
                top_r,
                values=opts,
                variable=st_var,
                command=lambda _v: _update_stats_label(),
                width=185,
                height=26,
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                fg_color=DS["panel_sub_bg"],
                button_color=DS["primary"],
                button_hover_color=DS["primary_hover"],
                text_color=DS["text_primary"],
                dropdown_fg_color=DS["panel_bg"],
                dropdown_text_color=DS["text_primary"],
                corner_radius=6
            )
            st_menu.pack(side="right")

            kf_box = None
            if has_kf_col:
                ctk.CTkLabel(
                    card,
                    text="🖼 Keyframe Prompt:",
                    font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
                    text_color=DS["text_secondary"],
                    anchor="w"
                ).pack(anchor="w", padx=10, pady=(2, 1))
                kf_box = ctk.CTkTextbox(
                    card,
                    height=54,
                    font=ctk.CTkFont(family="Segoe UI", size=10),
                    fg_color=DS["editor_bg"],
                    border_color=DS["border"],
                    border_width=1,
                    text_color=DS["text_primary"],
                    wrap="word",
                    corner_radius=6
                )
                kf_box.pack(fill="x", padx=10, pady=(0, 6))
                kf_val = "" if pd.isna(row.get('Keyframe_Prompt')) else str(row.get('Keyframe_Prompt'))
                kf_box.insert("1.0", kf_val)

            vp_box = None
            if has_vp_col:
                ctk.CTkLabel(
                    card,
                    text="🎬 Video Prompt:",
                    font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
                    text_color=DS["text_secondary"],
                    anchor="w"
                ).pack(anchor="w", padx=10, pady=(0, 1))
                vp_box = ctk.CTkTextbox(
                    card,
                    height=54,
                    font=ctk.CTkFont(family="Segoe UI", size=10),
                    fg_color=DS["editor_bg"],
                    border_color=DS["border"],
                    border_width=1,
                    text_color=DS["text_primary"],
                    wrap="word",
                    corner_radius=6
                )
                vp_box.pack(fill="x", padx=10, pady=(0, 8))
                vp_val = "" if pd.isna(row.get('Video_Prompt')) else str(row.get('Video_Prompt'))
                vp_box.insert("1.0", vp_val)

            row_controls.append({
                "index": idx,
                "card": card,
                "status_var": st_var,
                "kf_box": kf_box,
                "vp_box": vp_box,
            })

        _update_stats_label()

        # Footer Save / Cancel
        footer = ctk.CTkFrame(win, fg_color="transparent")
        footer.pack(fill="x", padx=14, pady=(0, 12))

        def _save_changes():
            for rc in row_controls:
                idx = rc["index"]
                df.at[idx, 'Status'] = rc["status_var"].get().strip() or 'Pending'
                if rc["kf_box"] is not None:
                    df.at[idx, 'Keyframe_Prompt'] = rc["kf_box"].get("1.0", "end-1c").strip()
                if rc["vp_box"] is not None:
                    df.at[idx, 'Video_Prompt'] = rc["vp_box"].get("1.0", "end-1c").strip()
            try:
                df.to_csv(path, index=False, encoding="utf-8-sig")
            except Exception as save_err:
                messagebox.showerror(
                    "Lỗi Lưu CSV",
                    f"Không thể ghi file CSV (kiểm tra xem file có đang mở ở Excel không):\n{save_err}",
                    parent=win,
                )
                return
            self.log(f"💾 [SỬA CSV] Đã lưu thay đổi: {os.path.basename(path)}")
            self.refresh_bot_targets()
            self.refresh_pipeline_csv_list()
            win.destroy()

        ctk.CTkButton(
            footer,
            text="💾 Lưu CSV",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            width=130,
            height=34,
            fg_color="#059669",
            hover_color="#047857",
            text_color="#FFFFFF",
            corner_radius=8,
            command=_save_changes
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer,
            text="Đóng",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            width=90,
            height=34,
            fg_color=DS["panel_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=8,
            command=win.destroy
        ).pack(side="right")

    def _get_csv_file_type(self, csv_path):
        """
        Nhận diện loại CSV:
        - 'video': nằm trong 02_Videos hoặc có ít nhất 1 dòng có Video_Prompt không rỗng
        - 'image': nằm trong 01_Images hoặc chỉ có Keyframe_Prompt (Video_Prompt rỗng hoặc không có cột)
        """
        try:
            norm_p = str(csv_path).replace("\\", "/").lower()
            if "/02_videos/" in norm_p:
                return "video"
            if "/01_images/" in norm_p:
                return "image"
            df = pd.read_csv(csv_path, nrows=50)
            if 'Video_Prompt' in df.columns:
                has_vp = any(
                    str(v).strip() for v in df['Video_Prompt'].dropna()
                    if str(v).strip() and str(v).strip().lower() not in ('nan', 'none')
                )
                if has_vp:
                    return "video"
            return "image"
        except Exception:
            return "unknown"

    def _count_today_outputs(self, media_type=None):
        """Đếm số thành phẩm (video hoặc ảnh) đã tạo hôm nay theo loại.
        Với video, chỉ tính các file đã ghép FULL (_FULL.mp4)."""
        try:
            dirs = self._get_current_project_dirs()
            today = date.today()
            seen_files = set()
            cnt = 0
            p_root = dirs.get("project_root", "")
            video_exts = [".mp4", ".mov", ".avi", ".mkv"]
            image_exts = [".png", ".jpg", ".jpeg", ".webp"]

            if media_type == "video":
                scan_dirs = [
                    dirs.get("output_videos"),
                    os.path.join(p_root, "02_Videos", "4_output_videos"),
                    os.path.join(p_root, "4_output_videos"),
                ]
            elif media_type == "image":
                scan_dirs = [
                    dirs.get("output_images"),
                    os.path.join(p_root, "01_Images", "4_output_images"),
                    os.path.join(p_root, "4_output_images"),
                ]
            else:
                scan_dirs = [
                    dirs.get("output_videos"),
                    dirs.get("output_images"),
                    os.path.join(p_root, "02_Videos", "4_output_videos"),
                    os.path.join(p_root, "01_Images", "4_output_images"),
                    os.path.join(p_root, "4_output_videos"),
                    os.path.join(p_root, "4_output_images"),
                ]

            for d_path in scan_dirs:
                if d_path and os.path.exists(d_path):
                    for root, _, files in os.walk(d_path):
                        for f in files:
                            ext = os.path.splitext(f)[1].lower()
                            is_video = ext in video_exts
                            is_image = ext in image_exts

                            if media_type == "video":
                                if not (is_video and "_full" in f.lower()):
                                    continue
                            elif media_type == "image":
                                if not is_image:
                                    continue
                            else:
                                if is_video:
                                    if "_full" not in f.lower():
                                        continue
                                elif not is_image:
                                    continue

                            fp = normalize_path(os.path.join(root, f))
                            if fp not in seen_files:
                                seen_files.add(fp)
                                try:
                                    mtime = date.fromtimestamp(os.path.getmtime(fp))
                                    if mtime == today:
                                        cnt += 1
                                except Exception:
                                    pass

                # For new CSV files, show total scenes and an estimated credit usage
                if not is_pending:
                    try:
                        df_temp = pd.read_csv(full_path)
                        total_scenes = len(df_temp)
                        # Simple heuristic: 10 credits per scene (adjust as needed)
                        est_credits = total_scenes * 10
                        detail_label = f"{filename}  ({total_scenes} cảnh · ~{est_credits} credits)"
                    except Exception:
                        pass
            return cnt
        except Exception:
            return 0

    def action_show_today_outputs(self):
        """Mở cửa sổ xem nhanh thành phẩm video và ảnh xuất xưởng hôm nay."""
        dirs = self._get_current_project_dirs()
        today = date.today()
        p_name = self.project_name.get().strip() or DEFAULT_PROJECT_NAME

        collected_items = []
        seen_paths = set()
        p_root = dirs.get("project_root", "")
        scan_configs = [
            (dirs.get("output_videos"), "video"),
            (dirs.get("output_images"), "image"),
            (os.path.join(p_root, "02_Videos", "4_output_videos"), "video"),
            (os.path.join(p_root, "01_Images", "4_output_images"), "image"),
            (os.path.join(p_root, "4_output_videos"), "video"),
            (os.path.join(p_root, "4_output_images"), "image"),
        ]
        for d_path, media_type in scan_configs:
            if d_path and os.path.exists(d_path):
                for root, _, files in os.walk(d_path):
                    rel_ep = os.path.relpath(root, d_path)
                    ep_name = rel_ep if rel_ep != "." else ""
                    for f in files:
                        ext = os.path.splitext(f)[1].lower()
                        is_video_item = (
                            media_type == "video"
                            and ext in [".mp4", ".mov", ".avi", ".mkv"]
                            and "_full" in f.lower()
                        )
                        is_image_item = (
                            media_type == "image"
                            and ext in [".png", ".jpg", ".jpeg", ".webp"]
                        )
                        if is_video_item or is_image_item:
                            fp = normalize_path(os.path.join(root, f))
                            if fp not in seen_paths:
                                seen_paths.add(fp)
                                try:
                                    stat = os.stat(fp)
                                    f_date = date.fromtimestamp(stat.st_mtime)
                                    if f_date == today:
                                        dt_obj = datetime.fromtimestamp(stat.st_mtime)
                                        collected_items.append({
                                            "path": fp,
                                            "filename": f,
                                            "type": media_type,
                                            "episode": ep_name,
                                            "size": stat.st_size,
                                            "mtime": stat.st_mtime,
                                            "time_str": dt_obj.strftime("%H:%M:%S"),
                                        })
                                except Exception:
                                    pass

                # For new CSV files, show total scenes and an estimated credit usage
                if not is_pending:
                    try:
                        df_temp = pd.read_csv(full_path)
                        total_scenes = len(df_temp)
                        # Simple heuristic: 10 credits per scene (adjust as needed)
                        est_credits = total_scenes * 10
                        detail_label = f"{filename}  ({total_scenes} cảnh · ~{est_credits} credits)"
                    except Exception:
                        pass

        collected_items.sort(key=lambda x: x["mtime"], reverse=True)

        vid_count = sum(1 for it in collected_items if it["type"] == "video")
        img_count = sum(1 for it in collected_items if it["type"] == "image")
        total_bytes = sum(it["size"] for it in collected_items)
        total_mb = round(total_bytes / (1024 * 1024), 1)

        top = ctk.CTkToplevel(self)
        top.title("✨ Thành Phẩm Xuất Xưởng Hôm Nay")
        top.geometry("820x620")
        top.minsize(680, 480)
        top.transient(self)

        top.update_idletasks()
        x = max(0, self.winfo_x() + (self.winfo_width() // 2) - 410)
        y = max(0, self.winfo_y() + (self.winfo_height() // 2) - 310)
        top.geometry(f"820x620+{x}+{y}")

        # Header Bar
        hdr = ctk.CTkFrame(top, fg_color=DS["panel_bg"], border_color=DS["border"], border_width=1, corner_radius=10)
        hdr.pack(fill="x", padx=16, pady=(16, 10))

        hdr_left = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_left.pack(side="left", padx=16, pady=12)

        ctk.CTkLabel(
            hdr_left,
            text="✨ THÀNH PHẨM XUẤT XƯỞNG HÔM NAY",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=DS["primary"]
        ).pack(anchor="w")

        ctk.CTkLabel(
            hdr_left,
            text=f"📁 Dự án: {p_name}  ·  📅 Ngày: {today.strftime('%d/%m/%Y')}  ·  📊 Tổng: {vid_count} Video FULL · {img_count} Ảnh ({total_mb} MB)",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=DS["text_secondary"]
        ).pack(anchor="w", pady=(2, 0))

        hdr_right = ctk.CTkFrame(hdr, fg_color="transparent")
        hdr_right.pack(side="right", padx=16, pady=12)

        def re_scan():
            top.destroy()
            self.action_show_today_outputs()

        ctk.CTkButton(
            hdr_right,
            text="🔄 Quét lại",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            width=75,
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["text_secondary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=re_scan
        ).pack(side="left", padx=(0, 8))


        # Thanh Lọc & Tìm kiếm
        filter_bar = ctk.CTkFrame(top, fg_color="transparent")
        filter_bar.pack(fill="x", padx=16, pady=(0, 8))

        seg_all = f"Tất cả ({len(collected_items)})"
        seg_vid = f"🎬 Video FULL ({vid_count})"
        seg_img = f"🖼 Ảnh ({img_count})"

        is_video_mode = (getattr(self, 'flow_mode', None) and self.flow_mode.get() == "Video")
        default_filter = seg_vid if is_video_mode else seg_img
        filter_var = ctk.StringVar(value=default_filter)
        search_var = ctk.StringVar(value="")

        seg_ctrl = ctk.CTkSegmentedButton(
            filter_bar,
            values=[seg_all, seg_vid, seg_img],
            variable=filter_var,
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            height=30
        )
        seg_ctrl.pack(side="left")

        search_entry = ctk.CTkEntry(
            filter_bar,
            textvariable=search_var,
            placeholder_text="🔍 Tìm tên cảnh, tên tập...",
            width=220,
            height=30,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            corner_radius=8
        )
        search_entry.pack(side="right")

        # Scroll Frame chứa danh sách thẻ file
        scroll_frame = ctk.CTkScrollableFrame(
            top,
            fg_color=DS["panel_sub_bg"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=10
        )
        scroll_frame.pack(fill="both", expand=True, padx=(16, 4), pady=(0, 10))

        lbl_footer_count = ctk.CTkLabel(
            top,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=DS["text_muted"]
        )

        def play_media(file_path):
            try:
                os.startfile(file_path)
            except Exception as ex:
                messagebox.showerror("Lỗi mở file", f"Không thể mở file:\n{ex}")

        def reveal_in_explorer(file_path):
            try:
                norm_p = os.path.abspath(file_path)
                subprocess.Popen(f'explorer /select,"{norm_p}"')
            except Exception as ex:
                messagebox.showerror("Lỗi mở thư mục", f"Không thể mở Explorer:\n{ex}")

        def render_cards():
            for w in scroll_frame.winfo_children():
                w.destroy()

            f_mode = filter_var.get()
            q = search_var.get().strip().lower()

            matches = []
            for item in collected_items:
                if f_mode == seg_vid and item["type"] != "video":
                    continue
                if f_mode == seg_img and item["type"] != "image":
                    continue
                if q:
                    searchable = f"{item['filename']} {item['episode']}".lower()
                    if q not in searchable:
                        continue
                matches.append(item)

            if not matches:
                empty_box = ctk.CTkFrame(scroll_frame, fg_color="transparent")
                empty_box.pack(fill="both", expand=True, pady=60)
                ctk.CTkLabel(
                    empty_box,
                    text="☕ Không tìm thấy thành phẩm nào phù hợp.",
                    font=ctk.CTkFont(family="Segoe UI", size=12),
                    text_color=DS["text_muted"]
                ).pack()
                lbl_footer_count.configure(text=f"Hiển thị: 0/{len(collected_items)} file")
                return

            for it in matches:
                card = ctk.CTkFrame(
                    scroll_frame,
                    fg_color=DS["panel_bg"],
                    border_color=DS["border"],
                    border_width=1,
                    corner_radius=8
                )
                card.pack(fill="x", pady=3, padx=4)

                is_v = (it["type"] == "video")
                icon_txt = "🎬 FULL" if is_v else "🖼 PNG"
                badge_bg = ("#DBEAFE", "#2B2D31") if is_v else ("#F3E8FF", "#322045")
                badge_fg = ("#1D4ED8", "#93C5FD") if is_v else ("#7E22CE", "#D8B4FE")

                type_badge = ctk.CTkLabel(
                    card,
                    text=icon_txt,
                    font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                    fg_color=badge_bg,
                    text_color=badge_fg,
                    corner_radius=6,
                    width=60,
                    height=28
                )
                type_badge.pack(side="left", padx=10, pady=8)

                # actions_box phải pack TRƯỚC info_box (tkinter rule: right trước expand)
                actions_box = ctk.CTkFrame(card, fg_color="transparent")
                actions_box.pack(side="right", padx=(0, 20), pady=6)

                info_box = ctk.CTkFrame(card, fg_color="transparent")
                info_box.pack(side="left", fill="both", expand=True, pady=6)

                ctk.CTkLabel(
                    info_box,
                    text=it["filename"],
                    font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                    text_color=DS["text_primary"],
                    anchor="w"
                ).pack(fill="x")

                sz_mb = round(it["size"] / (1024 * 1024), 2)
                sz_str = f"{sz_mb} MB" if sz_mb >= 0.1 else f"{round(it['size']/1024, 1)} KB"
                ep_str = f"📁 Tập: {it['episode']}  ·  " if it['episode'] else ""
                sub_txt = f"{ep_str}⏰ Lúc: {it['time_str']}  ·  💾 Dung lượng: {sz_str}"

                ctk.CTkLabel(
                    info_box,
                    text=sub_txt,
                    font=ctk.CTkFont(family="Segoe UI", size=10),
                    text_color=DS["text_secondary"],
                    anchor="w"
                ).pack(fill="x", pady=(2, 0))


                btn_play = ctk.CTkButton(
                    actions_box,
                    text="▶ Xem ngay",
                    font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                    width=85,
                    height=26,
                    fg_color=DS["primary"][0] if is_v else DS["ai_indigo"],
                    text_color=DS["text_on_primary"],
                    hover_color=DS["primary_hover"][0] if is_v else DS["ai_indigo_hover"],
                    corner_radius=6,
                    command=lambda p=it["path"]: play_media(p)
                )
                btn_play.pack(side="left", padx=(0, 6))

                btn_loc = ctk.CTkButton(
                    actions_box,
                    text="📂 Vị trí",
                    font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                    width=75,
                    height=26,
                    fg_color=DS["panel_sub_bg"],
                    text_color=DS["text_primary"],
                    hover_color=DS["hover_surface"],
                    border_color=DS["border"],
                    border_width=1,
                    corner_radius=6,
                    command=lambda p=it["path"]: reveal_in_explorer(p)
                )
                btn_loc.pack(side="left")

            lbl_footer_count.configure(text=f"Đang hiển thị {len(matches)}/{len(collected_items)} file thành phẩm")

        seg_ctrl.configure(command=lambda _: render_cards())
        search_entry.bind("<KeyRelease>", lambda _: render_cards())

        footer = ctk.CTkFrame(top, fg_color="transparent")
        footer.pack(fill="x", padx=16, pady=(0, 14))

        ctk.CTkButton(
            footer,
            text="🎬 Mở Folder Videos",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["primary"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.open_videos_folder
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            footer,
            text="🖼 Mở Folder Ảnh",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color=DS["ai_indigo"],
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.action_open_output_folder
        ).pack(side="left")

        ctk.CTkButton(
            footer,
            text="🎞 Ghép Video Tập...",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            height=28,
            fg_color=DS["panel_sub_bg"],
            text_color="#059669",
            hover_color=DS["hover_surface"],
            border_color=DS["border"],
            border_width=1,
            corner_radius=6,
            command=self.action_stitch_videos
        ).pack(side="left", padx=(8, 0))

        lbl_footer_count.pack(in_=footer, side="right")

        render_cards()

    def refresh_bot_targets(self):
        """Cập nhật danh sách checkbox CSV, tự động quét subfolder video/ và images/ theo Sub-tab."""
        dirs = self._get_current_project_dirs()
        is_video_mode = (getattr(self, 'flow_mode', None) and self.flow_mode.get() == "Video")
        is_pending = (self.bot_source_mode.get() == "pending")

        # Cập nhật số lượng thành phẩm hôm nay trên nút (phân loại rõ Video / Ảnh)
        target_media = "video" if is_video_mode else "image"
        today_cnt = self._count_today_outputs(media_type=target_media)
        if hasattr(self, 'btn_today_outputs') and self.btn_today_outputs:
            if is_video_mode:
                self.btn_today_outputs.configure(text=f"🎬 Video FULL hôm nay ({today_cnt})")
            else:
                self.btn_today_outputs.configure(text=f"🖼 Image hôm nay ({today_cnt})")

        # Nguồn thư mục:
        # - Chế độ Render Video: Quét từ 02_Videos
        # - Chế độ Bài Viết (Tạo Ảnh): Quét CẢ 01_Images và 02_Videos để hiển thị đầy đủ cả kịch bản ảnh và video
        if is_video_mode:
            new_dirs = [dirs.get("video_csv")]
            pend_dirs = [dirs.get("video_pending")]
            ws_folder_name = "02_Videos/2_converted_csv"
        else:
            new_dirs = [dirs.get("image_csv"), dirs.get("video_csv"), dirs.get("converted_csv")]
            pend_dirs = [dirs.get("image_pending"), dirs.get("video_pending"), dirs.get("pending_csv")]
            ws_folder_name = "01_Images & 02_Videos"

        def collect_files(dir_list):
            seen = set()
            res = []
            for d in dir_list:
                if d and os.path.exists(d):
                    for f in os.listdir(d):
                        fp = normalize_path(os.path.join(d, f))
                        if os.path.isfile(fp) and f.lower().endswith(".csv") and fp not in seen:
                            seen.add(fp)
                            res.append((f, fp))
            res.sort(key=lambda x: x[0])
            return res

        new_file_pairs = collect_files(new_dirs)
        pend_file_pairs = collect_files(pend_dirs)

        # Cập nhật nhãn số lượng trên Segmented Tab
        tab_new_lbl = f"📁 File Mới ({len(new_file_pairs)})"
        tab_pend_lbl = f"⏳ File Dở Dang ({len(pend_file_pairs)})"

        if hasattr(self, 'bot_source_tabs'):
            self.bot_source_tabs.configure(values=[tab_new_lbl, tab_pend_lbl])
            if self.bot_source_mode.get() == "pending":
                self.bot_source_tabs.set(tab_pend_lbl)
            else:
                self.bot_source_tabs.set(tab_new_lbl)

        # Xoá toàn bộ widget checkbox cũ trong khung cuộn
        for widget in self.bot_csv_widgets:
            widget.destroy()
        self.bot_csv_widgets.clear()
        self.bot_csv_vars.clear()
        if not hasattr(self, 'bot_csv_full_paths'):
            self.bot_csv_full_paths = {}
        self.bot_csv_full_paths.clear()

        active_pairs = pend_file_pairs if is_pending else new_file_pairs

        if not active_pairs:
            if is_pending:
                empty_msg = "  (Không có file nào đang dở dang trong workspace này)"
            else:
                empty_msg = f"  (Chưa có file CSV mới nào trong {ws_folder_name}/ — hãy tạo kịch bản ở Tab 1 hoặc dán kịch bản)" 
            lbl = ctk.CTkLabel(
                self.bot_csv_scroll_frame,
                text=empty_msg,
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=("#94A3B8", "#64748B")
            )
            lbl.pack(anchor="w", pady=4)
            self.bot_csv_widgets.append(lbl)
            return

        # Phân loại từng file: 'video' hay 'image'
        file_types = {}
        for fname, fpath in active_pairs:
            ft = self._get_csv_file_type(fpath)
            file_types[fpath] = ft
            file_types[fname] = ft

        # Mỗi workspace hoàn toàn độc lập nên toàn bộ file trong thư mục đều hợp lệ
        filtered_pairs = active_pairs

        for filename, full_path in filtered_pairs:
            var = ctk.BooleanVar(value=False)
            self.bot_csv_full_paths[full_path] = full_path
            self.bot_csv_full_paths[filename] = full_path

            row_item = ctk.CTkFrame(self.bot_csv_scroll_frame, fg_color="transparent")
            row_item.pack(fill="x", pady=2, padx=4)

            # Badge hiển thị phân biệt rõ icon và Image / Video
            ftype = file_types.get(full_path, file_types.get(filename, "unknown"))
            if ftype == "video":
                badge_text = "🎬 Video"
                badge_bg = ("#DBEAFE", "#263040")
                badge_color = ("#1D4ED8", "#60A5FA")
            elif ftype == "image":
                badge_text = "🖼 Image"
                badge_bg = ("#F3E8FF", "#352642")
                badge_color = ("#7E22CE", "#C084FC")
            else:
                badge_text = "📄 CSV"
                badge_bg = DS["panel_sub_bg"]
                badge_color = DS["text_secondary"]

            badge_lbl = ctk.CTkLabel(
                row_item,
                text=badge_text,
                font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
                fg_color=badge_bg,
                text_color=badge_color,
                corner_radius=4,
                width=58,
                height=22
            )
            badge_lbl.pack(side="left", padx=(2, 6))

            # Tính số cảnh dở dang nếu ở tab Pending
            detail_label = filename
            if is_pending:
                try:
                    df_temp = pd.read_csv(full_path)
                    status_s = df_temp['Status'].astype(str).str.strip().str.lower()
                    p_cnt = len(df_temp[status_s != 'done'])
                    need_dl = len(df_temp[status_s == 'rendered_need_download'])
                    p_blocked = len(df_temp[status_s == 'policy_blocked'])
                    extra_tags = []
                    if need_dl > 0:
                        extra_tags.append(f"⚠️ {need_dl} chờ tải")
                    if p_blocked > 0:
                        extra_tags.append(f"🚫 {p_blocked} chính sách")
                    if extra_tags:
                        detail_label = f"{filename}  (còn {p_cnt}/{len(df_temp)} cảnh - {', '.join(extra_tags)})"
                    else:
                        detail_label = f"{filename}  (còn {p_cnt}/{len(df_temp)} cảnh)"
                except Exception:
                    pass

                # For new CSV files, show total scenes and an estimated credit usage
                if not is_pending:
                    try:
                        df_temp = pd.read_csv(full_path)
                        total_scenes = len(df_temp)
                        # Simple heuristic: 10 credits per scene (adjust as needed)
                        est_credits = total_scenes * 10
                        detail_label = f"{filename}  ({total_scenes} cảnh · ~{est_credits} credits)"
                    except Exception:
                        pass

            cb = ctk.CTkCheckBox(
                row_item,
                text=detail_label,
                variable=var,
                font=ctk.CTkFont(family="Segoe UI", size=11),
                text_color=DS["text_primary"],
                fg_color=DS["primary"][0] if not is_pending else DS["warning"][0],
                hover_color=DS["primary_hover"][0] if not is_pending else DS["warning_hover"][0],
                border_color=DS["border_strong"],
                corner_radius=4,
                height=26
            )
            cb.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=3)

            btn_edit = ctk.CTkButton(
                row_item,
                text="✏ Sửa CSV",
                font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
                width=68,
                height=24,
                fg_color=DS["panel_sub_bg"],
                text_color=DS["primary"],
                hover_color=DS["hover_surface"],
                border_color=DS["border"],
                border_width=1,
                corner_radius=6,
                command=lambda p=full_path: self._open_csv_file(p)
            )
            btn_edit.pack(side="right", padx=(4, 4), pady=2)

            self.bot_csv_vars[full_path] = var
            self.bot_csv_widgets.append(row_item)

    def _select_all_csv(self):
        """Tick chọn tất cả checkbox CSV."""
        for var in self.bot_csv_vars.values():
            var.set(True)

    def _deselect_all_csv(self):
        """Bỏ tick tất cả checkbox CSV."""
        for var in self.bot_csv_vars.values():
            var.set(False)

    def _start_bot_thread(self, csv_list, starting_profile=None):
        """Khởi chạy thread worker cho Bot với danh sách csv_list truyền vào."""
        if not csv_list:
            return

        img_ratio_val = self.image_ratio.get().strip() or "9:16"
        vid_ratio_val = self.video_ratio.get().strip() or "9:16"
        img_model_val = self.image_model.get().strip() or "Nano Banana Pro"
        vid_model_val = self.video_model.get().strip() or "Omni 1.1 Flash"
        mode_val = self.flow_mode.get()
        ratio_val = img_ratio_val if mode_val == "Hình ảnh" else vid_ratio_val
        profile = starting_profile or self.selected_profile_name.get()

        log_details = f"Chế độ: {mode_val} | Model Ảnh: {img_model_val} ({img_ratio_val})"
        if mode_val == "Video":
            log_details += f" | Model Video: {vid_model_val} ({vid_ratio_val})"
        self.log(f"\n🎯 [KHỞI CHẠY BOT] Chạy {len(csv_list)} file | Profile: {profile} | {log_details}")

        self._bot_run_id += 1
        run_id = self._bot_run_id

        self.stop_bot_event.clear()
        self.btn_run_bot.configure(state="disabled")
        self.btn_stop_bot.configure(state="normal")
        self.progress_bar.set(0.0)
        self.set_status(f"🚀 Đang khởi động Bot cho {len(csv_list)} file CSV...", color="#2563EB")

        threading.Thread(
            target=self._bot_thread_worker_batch,
            args=(
                csv_list,
                profile,
                self.auto_switch_profile_on_credits.get(),
                self.project_name.get(),
                ratio_val,
                mode_val,
                img_model_val,
                vid_model_val,
                img_ratio_val,
                vid_ratio_val,
                self.auto_remove_watermark.get(),
                self.gwr_dir_var.get().strip() or get_gwr_dir(),
                self.auto_stitch_video_on_finish.get(),
                self.auto_overlay_logo.get(),
                self._get_active_logo_path(),
                run_id,
            ),
            daemon=True,
        ).start()

    def action_run_bot(self):
        """Khởi chạy FlowBot trong thread riêng cho các file đã chọn (File Mới hoặc Pending)."""
        dirs = self._get_current_project_dirs()
        is_pending = (self.bot_source_mode.get() == "pending")
        csv_dir = dirs["pending_csv"] if is_pending else dirs["converted_csv"]

        # Lấy danh sách file đã được tick
        selected = [f for f, var in self.bot_csv_vars.items() if var.get()]
        selected.sort()  # Chạy theo thứ tự alphabet
        csv_list = []
        for f in selected:
            if hasattr(self, 'bot_csv_full_paths') and f in self.bot_csv_full_paths:
                csv_list.append(self.bot_csv_full_paths[f])
            else:
                csv_list.append(f if os.path.isabs(f) else normalize_path(os.path.join(csv_dir, f)))

        if not csv_list:
            messagebox.showwarning("Cảnh báo", "Chưa chọn file CSV nào!\nHãy tick chọn ít nhất 1 file để chạy Bot.")
            return

        source_name = "3_pending_csv" if is_pending else "2_converted_csv"
        self.log(f"\n📂 Nguồn dữ liệu: {source_name}/ ({len(csv_list)} file được chọn)")
        self._start_bot_thread(csv_list)

    def _show_credits_exhausted_dialog(self, current_csv, remaining_csv):
        """
        Hiện hộp thoại "Chuyển nhanh Profile" khi tài khoản hết tín dụng.
        - Hiển thị danh sách profile có thể chọn (trừ profile hiện tại).
        - Sau khi user chọn profile mới → resume batch với profile mới.
        - Pending CSV (đang dở) và remaining_csv sẽ được tiếp tục.
        Returns: profile_name được chọn, hoặc None nếu user hủy.
        """
        all_profiles = get_bot_profiles()
        current_profile = self.selected_profile_name.get()

        # Xây dựng danh sách CSV cần resume:
        resume_csv = []
        if current_csv and os.path.exists(current_csv):
            resume_csv.append(current_csv)
        for p in remaining_csv:
            if p and os.path.exists(p) and p not in resume_csv:
                resume_csv.append(p)

        # Tạo cửa sổ popup
        dialog = ctk.CTkToplevel(self)
        dialog.title("⚡ Chuyển Nhanh Profile — Hết Tín Dụng")
        dialog.geometry("500x480")
        dialog.configure(fg_color=("#F1F5F9", "#1E1F22"))
        dialog.grab_set()  # Modal
        dialog.lift()
        dialog.focus_force()

        # --- Header ---
        header_frame = ctk.CTkFrame(dialog, fg_color="#991B1B", corner_radius=0)
        header_frame.pack(fill="x")
        ctk.CTkLabel(
            header_frame,
            text="🔴  TÀI KHOẢN HẾT TÍN DỤNG",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color="#FFFFFF"
        ).pack(pady=10)

        # --- Thông tin ---
        info_frame = ctk.CTkFrame(
            dialog,
            fg_color=("#FFFFFF", "#2B2D31"),
            border_color=("#CBD5E1", "#3B3D42"),
            border_width=1,
            corner_radius=8
        )
        info_frame.pack(fill="x", padx=16, pady=(12, 6))

        ctk.CTkLabel(
            info_frame,
            text=f"Profile hiện tại:  {current_profile}",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color="#F59E0B"
        ).pack(anchor="w", padx=12, pady=(8, 2))

        n_resume = len(resume_csv)
        resume_names = [os.path.basename(p) for p in resume_csv]
        ctk.CTkLabel(
            info_frame,
            text=f"CSV cần tiếp tục ({n_resume} file):  {', '.join(resume_names) if resume_names else 'Không có'}",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=("#64748B", "#949BA4"),
            wraplength=440
        ).pack(anchor="w", padx=12, pady=(0, 8))

        # --- Chọn Profile ---
        ctk.CTkLabel(
            dialog,
            text="Chọn Profile để tiếp tục:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=("#0F172A", "#F2F3F5")
        ).pack(anchor="w", padx=16, pady=(8, 4))

        chosen_profile = ctk.StringVar(value="")
        profile_buttons = []

        profiles_frame = ctk.CTkScrollableFrame(
            dialog,
            fg_color=("#F8FAFC", "#232428"),
            border_color=("#CBD5E1", "#3B3D42"),
            border_width=1,
            corner_radius=8,
            height=150
        )
        profiles_frame.pack(fill="x", padx=16, pady=(0, 10))

        for pname in all_profiles:
            is_current = (pname == current_profile)
            color = "#10B981" if not is_current else "#4E5058"
            hover = "#059669" if not is_current else "#3B3D42"
            rb = ctk.CTkRadioButton(
                profiles_frame,
                text=f"  {pname}" + ("  ← (đang dùng)" if is_current else ""),
                variable=chosen_profile,
                value=pname,
                state="normal" if not is_current else "disabled",
                fg_color=color,
                hover_color=hover,
                text_color=("#0F172A", "#F2F3F5") if not is_current else ("#94A3B8", "#6D737F"),
                font=ctk.CTkFont(family="Segoe UI", size=12)
            )
            rb.pack(anchor="w", padx=8, pady=3)
            if not is_current and not chosen_profile.get():
                chosen_profile.set(pname)  # Mặc định chọn profile đầu tiên khác
            profile_buttons.append(rb)

        # --- Kết quả ---
        result_holder = {"profile": None, "resume_csv": resume_csv}

        def on_confirm():
            sel = chosen_profile.get()
            if not sel or sel == current_profile:
                messagebox.showwarning(
                    "Cảnh báo", "Hãy chọn một profile KHÁC với profile hiện tại!",
                    parent=dialog
                )
                return
            result_holder["profile"] = sel
            dialog.destroy()

        def on_cancel():
            result_holder["profile"] = None
            dialog.destroy()

        # --- Buttons ---
        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", padx=16, pady=8)

        ctk.CTkButton(
            btn_frame,
            text="⚡ Chuyển Profile & Tiếp Tục",
            command=on_confirm,
            fg_color="#059669",
            hover_color="#047857",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            height=38,
            corner_radius=8
        ).pack(side="left", expand=True, fill="x", padx=(0, 6))

        ctk.CTkButton(
            btn_frame,
            text="✖ Hủy Bỏ",
            command=on_cancel,
            fg_color=("#E2E8F0", "#35373C"),
            hover_color=("#CBD5E1", "#2B2D31"),
            text_color=("#1E293B", "#F2F3F5"),
            font=ctk.CTkFont(family="Segoe UI", size=12),
            height=38,
            corner_radius=8
        ).pack(side="right", expand=True, fill="x", padx=(6, 0))

        # Chờ dialog đóng (blocking)
        self.wait_window(dialog)

        new_profile = result_holder["profile"]
        if new_profile:
            self.log(f"\n🔄 Chuyển sang Profile: '{new_profile}' — Sắp resume {n_resume} file CSV...")
            self.selected_profile_name.set(new_profile)
            self._on_profile_change(new_profile)
            return new_profile, result_holder["resume_csv"]
        else:
            self.log("\n⏹ User hủy chuyển profile. Dừng tiến trình.")
            return None, []

    def _bot_thread_worker_batch(
        self,
        csv_list,
        starting_profile,
        auto_switch_profiles,
        project_name,
        aspect_ratio=DEFAULT_ASPECT_RATIO,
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
        run_id=None,
    ):
        """Thread worker chạy FlowBot tuần tự cho nhiều file."""
        self.log(
            f"\n🚀 [BOT AUTOMATION] Bắt đầu khởi chạy Bot cho {len(csv_list)} file CSV "
            f"(Chế độ: {render_mode} | Ảnh: {image_model} [{image_ratio}]"
            + (f" | Video: {video_model} [{video_ratio}]" if render_mode == "Video" else "")
            + f" | Xóa logo: {'BẬT' if auto_remove_watermark else 'TẮT'}"
            + f" | Ghép FULL: {'BẬT' if auto_stitch else 'TẮT'}"
            + f" | Logo Page: {'BẬT' if auto_overlay_logo else 'TẮT'})"
        )
        profile_state = {"current": starting_profile}

        def _create_bot(target_profile):
            return FlowBot(
                log_func=self.log,
                profile_name=target_profile,
                project_name=project_name,
                aspect_ratio=aspect_ratio,
                stop_checker=self.stop_bot_event.is_set,
                progress_callback=self.update_progress,
                render_mode=render_mode,
                image_model=image_model,
                video_model=video_model,
                image_ratio=image_ratio,
                video_ratio=video_ratio,
                auto_remove_watermark=auto_remove_watermark,
                gwr_dir=gwr_dir,
                auto_stitch=auto_stitch,
                auto_overlay_logo=auto_overlay_logo,
                logo_path=logo_path,
            )

        try:
            bot = _create_bot(starting_profile)

            def on_file_done(done_csv):
                self.after(0, self.refresh_bot_targets)
                self.after(0, self.refresh_pipeline_csv_list)

            # Event + holder để truyền kết quả từ GUI thread về bot thread
            switch_event = threading.Event()
            switch_result = {"profile": None, "resume_csv": []}
            attempted_profiles = {starting_profile}

            def on_credits_exhausted(current_csv, remaining_csv):
                """Chọn profile kế tiếp hoặc yêu cầu người dùng chọn thủ công."""
                if auto_switch_profiles:
                    exhausted_profile = profile_state["current"]
                    next_profile = get_next_bot_profile(
                        attempted_profiles, exhausted_profile
                    )
                    if next_profile is None:
                        switch_result["profile"] = None
                        switch_result["resume_csv"] = []
                        self.log(
                            "\n🛑 [TỰ ĐỘNG ĐỔI TÀI KHOẢN] Đã hết tín dụng "
                            "trên tất cả profile khả dụng. Dừng batch."
                        )
                        self.after(
                            0,
                            lambda: messagebox.showwarning(
                                "Đã hết tài khoản khả dụng",
                                "Tất cả profile đã dùng trong lượt chạy này đều "
                                "hết tín dụng. Bot đã dừng; CSV đang dở vẫn được "
                                "lưu trong 3_pending_csv để chạy lại sau.",
                            ),
                        )
                        return

                    attempted_profiles.add(next_profile)
                    profile_state["current"] = next_profile
                    switch_result["profile"] = next_profile
                    switch_result["resume_csv"] = [
                        path
                        for path in [current_csv, *remaining_csv]
                        if path and os.path.exists(path)
                    ]
                    self.log(
                        f"\n🔄 [TỰ ĐỘNG ĐỔI TÀI KHOẢN] "
                        f"{exhausted_profile} đã hết tín dụng; "
                        f"chuyển sang {next_profile}."
                    )
                    self.after(
                        0,
                        lambda profile=next_profile: (
                            self.selected_profile_name.set(profile),
                            self._on_profile_change(profile),
                        ),
                    )
                    return

                def show_dialog():
                    new_profile, new_csv_list = self._show_credits_exhausted_dialog(
                        current_csv, remaining_csv
                    )
                    switch_result["profile"] = new_profile
                    switch_result["resume_csv"] = new_csv_list
                    if new_profile:
                        profile_state["current"] = new_profile
                    switch_event.set()  # Báo bot thread tiếp tục

                self.after(0, show_dialog)
                switch_event.wait()  # Chờ user xử lý xong dialog

            def on_all_done():
                self.after(0, self.refresh_bot_targets)
                self.after(0, self.refresh_pipeline_csv_list)
                def show_complete():
                    if run_id is None or run_id == self._bot_run_id:
                        self.btn_run_bot.configure(state="normal")
                        self.btn_stop_bot.configure(state="disabled")
                    self.progress_bar.set(1.0)
                    self.set_status("🎉 Hoàn tất thành công tất cả file CSV!", color="#059669")
                    ans = messagebox.askyesno(
                        "Hoàn Thành",
                        f"🎉 Bot đã chạy xong {len(csv_list)} file CSV thành công!\n\n"
                        f"👉 Bạn có muốn mở xem danh sách THÀNH PHẨM HÔM NAY ngay không?"
                    )
                    if ans:
                        self.action_show_today_outputs()
                self.after(0, show_complete)

            asyncio.run(bot.run_batch(
                csv_list,
                on_file_completed=on_file_done,
                on_all_completed=on_all_done,
                on_credits_exhausted=on_credits_exhausted
            ))

            # Kiểm tra nếu có resume sau khi đổi profile
            while switch_result["profile"] and switch_result["resume_csv"]:
                new_profile = switch_result["profile"]
                resume_csv_list = switch_result["resume_csv"]
                self.log(f"\n🔁 [RESUME] Khởi động lại với Profile '{new_profile}' cho {len(resume_csv_list)} file...")

                # Reset cho lần chạy tiếp
                switch_event.clear()
                switch_result["profile"] = None
                switch_result["resume_csv"] = []

                bot_new = _create_bot(new_profile)

                asyncio.run(bot_new.run_batch(
                    resume_csv_list,
                    on_file_completed=on_file_done,
                    on_all_completed=on_all_done,
                    on_credits_exhausted=on_credits_exhausted
                ))

        except ProfileInUseError as pie:
            prof_label = pie.profile_name or starting_profile
            self.after(0, lambda p=prof_label: self.set_status(
                f"⚠️ Chrome '{p}' đang được mở ở cửa sổ khác", color="#F59E0B"
            ))

            def ask_close_and_retry():
                ans = messagebox.askyesno(
                    "Tài khoản Chrome đang mở",
                    f"Cửa sổ Chrome của tài khoản '{prof_label}' đang mở "
                    f"(thường do lượt chạy trước vẫn giữ trình duyệt mở).\n\n"
                    f"👉 Bạn có muốn đóng cửa sổ Chrome của '{prof_label}' và CHẠY LẠI ngay không?",
                )
                if ans:
                    self.log(f"🔄 Đang đóng cửa sổ Chrome cũ của '{prof_label}' để khởi chạy lại...")
                    self.set_status(f"🔄 Đang đóng Chrome cũ của '{prof_label}'...", color="#2563EB")

                    def _close_then_restart():
                        closed = close_chrome_for_profile(pie.profile_dir, wait_sec=1.0)
                        self.log(f"   ✅ Đã đóng {closed} tiến trình Chrome của '{prof_label}'. Đang mở lại Bot...")
                        self.after(0, lambda: self._start_bot_thread(csv_list, starting_profile=prof_label))

                    threading.Thread(target=_close_then_restart, daemon=True).start()

            self.after(0, ask_close_and_retry)

        except BrowserClosedError as bce:
            self.log(f"\n🚫 [TRÌNH DUYỆT ĐÃ ĐÓNG] {bce}")
            self.after(0, self.refresh_bot_targets)
            self.after(0, self.refresh_pipeline_csv_list)
            self.after(0, lambda: self.set_status("⚠️ Trình duyệt Chrome đã bị đóng", color="#F59E0B"))

            remaining = bce.remaining_csv
            if remaining:
                def ask_restart():
                    file_list_preview = "\n".join([f"• {os.path.basename(f)}" for f in remaining[:5]])
                    if len(remaining) > 5:
                        file_list_preview += f"\n... và {len(remaining) - 5} file khác"
                    ans = messagebox.askyesno(
                        "Trình duyệt bị đóng đột ngột",
                        f"Trình duyệt Chrome của Bot đã bị đóng!\n\n"
                        f"Hiện còn {len(remaining)} file CSV chưa hoàn thành:\n"
                        f"{file_list_preview}\n\n"
                        f"👉 Bạn có muốn mở lại trình duyệt và TIẾP TỤC CHẠY không?",
                    )
                    if ans:
                        curr_prof = profile_state.get("current", starting_profile)
                        self._start_bot_thread(remaining, starting_profile=curr_prof)

                self.after(0, ask_restart)
            else:
                self.after(0, lambda: messagebox.showwarning(
                    "Trình duyệt đã đóng",
                    "Trình duyệt Chrome đã bị đóng. Không còn file CSV nào đang dở dang."
                ))

        except Exception as e:
            self.log(f"❌ Lỗi Bot: {str(e)}")
            self.after(0, self.refresh_bot_targets)
            self.after(0, lambda err=str(e): self.set_status(f"❌ Sự cố: {err}", color="#EF4444"))
            self.after(0, lambda err=str(e): messagebox.showerror("Lỗi", f"Bot gặp sự cố: {err}"))
        finally:
            def _restore_buttons():
                if run_id is None or run_id == self._bot_run_id:
                    self.btn_run_bot.configure(state="normal")
                    self.btn_stop_bot.configure(state="disabled")
            self.after(0, _restore_buttons)
            self.after(0, self.refresh_bot_targets)
            self.after(0, self.refresh_pipeline_csv_list)
