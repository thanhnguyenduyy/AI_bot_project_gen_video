"""
config.py — Hằng số, đường dẫn mặc định, và cấu hình chung cho dự án AutoFlow.
"""
import os
import re
import unicodedata

import json
from datetime import datetime

# --- CẤU HÌNH KÍCH THƯỚC CỬA SỔ CHROME BOT ---
CHROME_WINDOW_WIDTH = 1000    # Chiều rộng (px) - Tùy chỉnh (ví dụ: 600, 650, 700, 900)
CHROME_WINDOW_HEIGHT = 1010   # Chiều cao (px)


# --- THƯ MỤC GỐC (CWD) ---
BASE_DIR = os.getcwd()

# --- THƯ MỤC PROJECTS, BOT PROFILES & LOGS ---
DIR_PROJECTS = os.path.join(BASE_DIR, "projects")
DIR_BOT_PROFILES = os.path.join(BASE_DIR, "bot_profiles")
DIR_LOGS = os.path.join(BASE_DIR, "logs")

def get_daily_log_path(prefix="app"):
    """Trả về đường dẫn file log theo ngày: logs/YYYYMMDD_app.log"""
    date_str = datetime.now().strftime("%Y%m%d")
    return os.path.join(DIR_LOGS, f"{date_str}_{prefix}.log")

# --- GOOGLE FLOW ---
GOOGLE_FLOW_URL = "https://flow.google.com/"

# --- DANH SÁCH NHÂN VẬT MẶC ĐỊNH ---
DEFAULT_CHARACTERS = ["Tỏi", "Tí", "Út Xoài", "Đen"]

# --- SELECTOR CỦA GOOGLE FLOW EDITOR ---
SELECTOR_EDITOR = ".ProseMirror"
SELECTOR_CLEAR_BTN = "button.clear-button"
SELECTOR_GENERATE_BTN = "button.generate-icon-button"
SELECTOR_SETTINGS_TRIGGER = "button.settings-trigger-button, .settings-summary, button[aria-label='Điều kiện kích hoạt cài đặt']"
SELECTOR_SETTINGS_POPUP = "flow-prompt-box-settings"

# --- TIMEOUT MẶC ĐỊNH ---
PAGE_DEFAULT_TIMEOUT = 60000          # 60 giây cho mỗi thao tác
IMAGE_RENDER_TIMEOUT = 180            # 3 phút chờ render ảnh
VIDEO_RENDER_TIMEOUT = 300            # 5 phút chờ render video
EDITOR_WAIT_TIMEOUT = 120000          # 2 phút chờ editor load

# --- TÊN DỰ ÁN & TỈ LỆ KHUNG HÌNH MẶC ĐỊNH ---
DEFAULT_PROJECT_NAME = "Chuyện của Tỏi"
DEFAULT_PROFILE_NAME = "TaiKhoan_1"
DEFAULT_ASPECT_RATIO = "9:16"


def _slugify_project_name(name):
    """Chuyển tên dự án tiếng Việt thành slug có gạch dưới cho tên thư mục gốc.
    Ví dụ: 'Chuyện của Tỏi' → 'Chuyen_Cua_Toi'
    """
    s = unicodedata.normalize('NFD', str(name))
    s = re.sub(r'[\u0300-\u036f]', '', s)
    s = s.replace('đ', 'd').replace('Đ', 'D')
    s = re.sub(r'[^a-zA-Z0-9\s]', ' ', s)
    words = [w.capitalize() for w in s.split() if w]
    return "_".join(words) if words else "Du_An_Moi"


def _camelcase_project_name(name):
    """Chuyển tên dự án tiếng Việt thành PascalCase (không gạch dưới) cho tên subfolder.
    Ví dụ: 'Chuyện của Tỏi' → 'ChuyenCuaToi'
    Dùng cho tên thư mục 4_videos_<PascalCase> và 4_images_<PascalCase>.
    """
    s = unicodedata.normalize('NFD', str(name))
    s = re.sub(r'[\u0300-\u036f]', '', s)
    s = s.replace('đ', 'd').replace('Đ', 'D')
    s = re.sub(r'[^a-zA-Z0-9\s]', ' ', s)
    words = [w.capitalize() for w in s.split() if w]
    return "".join(words) if words else "DuAnMoi"


def normalize_path(path):
    """Chuẩn hóa đường dẫn sử dụng dấu gạch chéo / (Forward Slash) thống nhất."""
    return str(path).replace('\\', '/') if path else ""


def get_project_dirs(project_name):
    """
    Trả về dict chứa đường dẫn các thư mục con cho 1 dự án cụ thể.
    Mô hình 2 Workspace độc lập theo chuẩn 01_Images và 02_Videos:
      projects/{Slug_Tên_Dự_Án}/
        ├── 01_Images/
        │   ├── 0_knowledge_base/
        │   ├── 1_input_txt/
        │   ├── 2_converted_csv/
        │   ├── 3_pending_csv/
        │   └── 4_output_images/
        │
        └── 02_Videos/
            ├── 0_knowledge_base/
            ├── 1_input_txt/
            ├── 2_converted_csv/
            ├── 3_pending_csv/
            └── 4_output_videos/

    Returns:
        dict với đầy đủ các key cấu trúc dự án.
    """
    slug       = _slugify_project_name(project_name)    # Chuyen_Cua_Toi
    camel      = _camelcase_project_name(project_name)  # ChuyenCuaToi
    project_root = normalize_path(os.path.join(DIR_PROJECTS, slug))

    img_root = normalize_path(os.path.join(project_root, "01_Images"))
    vid_root = normalize_path(os.path.join(project_root, "02_Videos"))

    vid_out = normalize_path(os.path.join(vid_root, "4_output_videos"))
    img_out = normalize_path(os.path.join(img_root, "4_output_images"))

    return {
        "project_root":    project_root,
        "brand_dir":       normalize_path(os.path.join(project_root, "0_brand")),

        # 1. Nhánh Video Pipeline (02_Videos/)
        "video_root":      vid_root,
        "video_kb":        normalize_path(os.path.join(vid_root, "0_knowledge_base")),
        "video_input_txt": normalize_path(os.path.join(vid_root, "1_input_txt")),
        "video_csv":       normalize_path(os.path.join(vid_root, "2_converted_csv")),
        "video_pending":   normalize_path(os.path.join(vid_root, "3_pending_csv")),
        "output_videos":   vid_out,

        # 2. Nhánh Ảnh Bài Viết Pipeline (01_Images/)
        "image_root":      img_root,
        "image_kb":        normalize_path(os.path.join(img_root, "0_knowledge_base")),
        "image_input_txt": normalize_path(os.path.join(img_root, "1_input_txt")),
        "image_csv":       normalize_path(os.path.join(img_root, "2_converted_csv")),
        "image_pending":   normalize_path(os.path.join(img_root, "3_pending_csv")),
        "output_images":   img_out,

        # Alias tiện ích & tương thích ngược
        "knowledge_base":  normalize_path(os.path.join(vid_root, "0_knowledge_base")),
        "input_txt":       normalize_path(os.path.join(vid_root, "1_input_txt")),
        "converted_csv":   normalize_path(os.path.join(vid_root, "2_converted_csv")),
        "pending_csv":     normalize_path(os.path.join(vid_root, "3_pending_csv")),
        "kb_video":        normalize_path(os.path.join(vid_root, "0_knowledge_base")),
        "kb_images":       normalize_path(os.path.join(img_root, "0_knowledge_base")),
        "csv_video":       normalize_path(os.path.join(vid_root, "2_converted_csv")),
        "csv_images":      normalize_path(os.path.join(img_root, "2_converted_csv")),
        "pending_video":   normalize_path(os.path.join(vid_root, "3_pending_csv")),
        "pending_images":  normalize_path(os.path.join(img_root, "3_pending_csv")),
    }


def ensure_project_directories(project_name):
    """
    Tạo cấu trúc 2 Workspace độc lập (01_Images/ và 02_Videos/),
    và tự động đổi tên/di chuyển toàn bộ dữ liệu hiện có vào đúng nhánh con tương ứng.
    """
    import shutil
    import pandas as pd

    dirs = get_project_dirs(project_name)
    slug = _slugify_project_name(project_name)
    camel = _camelcase_project_name(project_name)
    project_root = dirs["project_root"]

    # 0. Tự động đổi tên các folder nhánh cũ nếu có (Images_... -> 01_Images; Videos_... -> 02_Videos)
    old_img_roots = [
        os.path.join(project_root, f"Images_{camel}"),
        os.path.join(project_root, f"Images_{slug}"),
    ]
    for old_ir in old_img_roots:
        if os.path.exists(old_ir) and not os.path.exists(dirs["image_root"]):
            try:
                os.rename(old_ir, dirs["image_root"])
                break
            except Exception:
                try:
                    shutil.move(old_ir, dirs["image_root"])
                    break
                except Exception:
                    pass

    old_vid_roots = [
        os.path.join(project_root, f"Videos_{camel}"),
        os.path.join(project_root, f"Videos_{slug}"),
    ]
    for old_vr in old_vid_roots:
        if os.path.exists(old_vr) and not os.path.exists(dirs["video_root"]):
            try:
                os.rename(old_vr, dirs["video_root"])
                break
            except Exception:
                try:
                    shutil.move(old_vr, dirs["video_root"])
                    break
                except Exception:
                    pass

    # 1. Tạo tất cả các thư mục con trong 2 Workspace & thư mục Brand (Logo Page)
    target_dirs = [
        dirs["brand_dir"],
        dirs["video_kb"], dirs["video_input_txt"], dirs["video_csv"], dirs["video_pending"], dirs["output_videos"],
        dirs["image_kb"], dirs["image_input_txt"], dirs["image_csv"], dirs["image_pending"], dirs["output_images"],
    ]
    for d in target_dirs:
        os.makedirs(d, exist_ok=True)

    # 2. Tự động di chuyển dữ liệu cũ sang cấu trúc mới
    # A. 0_knowledge_base: Sao chép file tri thức sang cả video_kb và image_kb
    old_kb_candidates = [
        os.path.join(project_root, "0_knowledge_base"),
        os.path.join(project_root, "0_knowledge_base", "video"),
    ]
    for old_kb in old_kb_candidates:
        if os.path.exists(old_kb):
            for f in os.listdir(old_kb):
                src_f = os.path.join(old_kb, f)
                if os.path.isfile(src_f):
                    for dst_dir in [dirs["video_kb"], dirs["image_kb"]]:
                        dst_f = os.path.join(dst_dir, f)
                        if not os.path.exists(dst_f):
                            try:
                                shutil.copy2(src_f, dst_f)
                            except Exception:
                                pass

    # B. 1_input_txt: Sao chép TXT sang video_input_txt
    old_txt_dir = os.path.join(project_root, "1_input_txt")
    if os.path.exists(old_txt_dir):
        for f in os.listdir(old_txt_dir):
            src_f = os.path.join(old_txt_dir, f)
            if os.path.isfile(src_f) and f.lower().endswith(".txt"):
                for dst_dir in [dirs["video_input_txt"], dirs["image_input_txt"]]:
                    dst_f = os.path.join(dst_dir, f)
                    if not os.path.exists(dst_f):
                        try:
                            shutil.copy2(src_f, dst_f)
                        except Exception:
                            pass

    # C. Helper phân loại CSV vào video_csv / image_csv hoặc video_pending / image_pending
    def migrate_csv_sources(source_dirs, vid_target, img_target):
        for s_dir in source_dirs:
            if not os.path.exists(s_dir):
                continue
            for root, _, files in os.walk(s_dir):
                # Bỏ qua nếu đang quét chính thư mục đích
                if os.path.abspath(root).startswith(os.path.abspath(dirs["video_root"])) or \
                   os.path.abspath(root).startswith(os.path.abspath(dirs["image_root"])):
                    continue
                for f in files:
                    if not f.lower().endswith(".csv"):
                        continue
                    src_fp = os.path.join(root, f)
                    try:
                        df = pd.read_csv(src_fp, nrows=20)
                        cols = [str(c).strip().lower() for c in df.columns]
                        has_vid_col = "video_prompt" in cols
                        has_vid_val = False
                        if has_vid_col:
                            v_series = df[[c for c in df.columns if str(c).strip().lower() == "video_prompt"][0]].dropna()
                            has_vid_val = (v_series.astype(str).str.strip() != "").any()

                        dest_dir = vid_target if (has_vid_col and has_vid_val) else img_target
                        dst_fp = os.path.join(dest_dir, f)
                        if not os.path.exists(dst_fp):
                            shutil.move(src_fp, dst_fp)
                    except Exception:
                        pass

    # Migrate CSV mới
    old_csv_candidates = [
        os.path.join(project_root, "2_converted_csv"),
    ]
    migrate_csv_sources(old_csv_candidates, dirs["video_csv"], dirs["image_csv"])

    # Migrate CSV dở dang
    old_pending_candidates = [
        os.path.join(project_root, "3_pending_csv"),
    ]
    migrate_csv_sources(old_pending_candidates, dirs["video_pending"], dirs["image_pending"])

    # D. Output Videos: Di chuyển toàn bộ các thư mục tập phim con sang Videos_{Camel}/4_output_videos/
    old_output_vid_candidates = [
        os.path.join(project_root, "4_output_videos"),
        os.path.join(project_root, f"4_videos_{slug}"),
        os.path.join(project_root, f"4_videos_{camel}"),
    ]
    for old_ov in old_output_vid_candidates:
        if os.path.exists(old_ov) and os.path.abspath(old_ov) != os.path.abspath(dirs["output_videos"]):
            for item in os.listdir(old_ov):
                src_item = os.path.join(old_ov, item)
                dst_item = os.path.join(dirs["output_videos"], item)
                if not os.path.exists(dst_item):
                    try:
                        shutil.move(src_item, dst_item)
                    except Exception:
                        pass

    # E. Output Images: Di chuyển toàn bộ ảnh sang Images_{Camel}/4_output_images/
    old_output_img_candidates = [
        os.path.join(project_root, "4_output_images"),
        os.path.join(project_root, f"4_images_{slug}"),
        os.path.join(project_root, f"4_images_{camel}"),
    ]
    for old_oi in old_output_img_candidates:
        if os.path.exists(old_oi) and os.path.abspath(old_oi) != os.path.abspath(dirs["output_images"]):
            for item in os.listdir(old_oi):
                src_item = os.path.join(old_oi, item)
                dst_item = os.path.join(dirs["output_images"], item)
                if not os.path.exists(dst_item):
                    try:
                        shutil.move(src_item, dst_item)
                    except Exception:
                        pass

    return dirs


# --- CẤU HÌNH GEMINI API & WATERMARK REMOVER ---
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
AVAILABLE_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-3.8-flash",
]
DEFAULT_GWR_DIR = r"D:\gemini-watermark-remover-main"
ENV_FILE_PATH = os.path.join(BASE_DIR, ".env")


def _read_env_value(key_name, default=""):
    """Đọc giá trị cấu hình từ biến môi trường hoặc file .env."""
    val = os.environ.get(key_name, "").strip()
    if val:
        return val
    if os.path.exists(ENV_FILE_PATH):
        try:
            prefix = f"{key_name}="
            with open(ENV_FILE_PATH, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith(prefix):
                        parsed = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if parsed:
                            return parsed
        except Exception:
            pass
    return default


def _save_env_value(key_name, value):
    """Lưu giá trị cấu hình vào file .env và cập nhật os.environ."""
    clean_val = str(value).strip()
    os.environ[key_name] = clean_val

    existing_lines = []
    found = False
    if os.path.exists(ENV_FILE_PATH):
        try:
            with open(ENV_FILE_PATH, "r", encoding="utf-8") as f:
                existing_lines = f.readlines()
        except Exception:
            existing_lines = []

    prefix = f"{key_name}="
    new_lines = []
    for line in existing_lines:
        if line.strip().startswith(prefix):
            new_lines.append(f"{key_name}={clean_val}\n")
            found = True
        else:
            new_lines.append(line)

    if not found:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines.append("\n")
        new_lines.append(f"{key_name}={clean_val}\n")

    with open(ENV_FILE_PATH, "w", encoding="utf-8") as f:
        f.writelines(new_lines)


def get_gemini_api_key():
    """Lấy API key của Gemini từ biến môi trường hoặc file .env."""
    return _read_env_value("GEMINI_API_KEY", "")


def save_gemini_api_key(api_key):
    """Lưu API key của Gemini vào file .env và cập nhật os.environ."""
    _save_env_value("GEMINI_API_KEY", api_key)


def get_gwr_dir():
    """Lấy đường dẫn thư mục tool xóa logo Gemini (mặc định D:\\gemini-watermark-remover-main)."""
    raw = _read_env_value("GWR_DIR", DEFAULT_GWR_DIR)
    return os.path.normpath(raw) if raw else DEFAULT_GWR_DIR


def save_gwr_dir(gwr_dir):
    """Lưu đường dẫn thư mục tool xóa logo Gemini vào file .env."""
    clean_path = os.path.normpath(str(gwr_dir).strip()) if str(gwr_dir).strip() else DEFAULT_GWR_DIR
    _save_env_value("GWR_DIR", clean_path)
    return clean_path


def _has_transparent_alpha(pil_img) -> bool:
    """Kiểm tra ảnh đã có kênh alpha trong suốt thực sự (khác 255) hay chưa."""
    if pil_img.mode in ("RGBA", "LA") or "transparency" in pil_img.info:
        rgba = pil_img.convert("RGBA")
        min_alpha, _ = rgba.getchannel("A").getextrema()
        return min_alpha < 250
    return False


def prepare_circular_logo_png(source_path: str, dest_png_path: str, size: int = 512) -> str:
    """
    Chuẩn hóa ảnh logo thành PNG RGBA nền trong suốt:
    - Nếu ảnh gốc đã có nền trong suốt (RGBA PNG) -> giữ nguyên alpha, căn giữa vuông.
    - Nếu ảnh gốc là JPG/PNG nền đặc -> cắt hình tròn mượt (4x supersample) ở giữa,
      loại bỏ hoàn toàn 4 góc nền đen/trắng.
    """
    from PIL import Image, ImageDraw

    with Image.open(source_path) as raw_img:
        already_transparent = _has_transparent_alpha(raw_img)
        rgba = raw_img.convert("RGBA")

    w, h = rgba.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    square = rgba.crop((left, top, left + side, top + side))

    target_size = max(128, min(size, side)) if side >= 128 else size
    if square.size != (target_size, target_size):
        square = square.resize((target_size, target_size), Image.Resampling.LANCZOS)

    if not already_transparent:
        # Tạo mask tròn chống răng cưa 4x; thu nhẹ 0.6% bán kính để cắt sạch viền nén JPEG quanh vòng tròn
        scale = 4
        mask_big = Image.new("L", (target_size * scale, target_size * scale), 0)
        draw = ImageDraw.Draw(mask_big)
        pad = max(1, int(round(target_size * scale * 0.006)))
        draw.ellipse(
            (pad, pad, target_size * scale - 1 - pad, target_size * scale - 1 - pad),
            fill=255,
        )
        circle_mask = mask_big.resize((target_size, target_size), Image.Resampling.LANCZOS)
        square.putalpha(circle_mask)

    os.makedirs(os.path.dirname(os.path.abspath(dest_png_path)), exist_ok=True)
    square.save(dest_png_path, format="PNG")
    return normalize_path(dest_png_path)


def get_project_logo_path(project_name: str) -> str:
    """
    Tìm file logo của Page/Dự án theo thứ tự ưu tiên:
    1. projects/{Slug}/0_brand/logo_page.png (hoặc logo.*, .jpg/.jpeg/.webp)
    2. Bất kỳ file ảnh đầu tiên trong projects/{Slug}/0_brand/
    3. projects/{Slug}/logo_page.* hoặc logo.*
    """
    dirs = get_project_dirs(project_name or DEFAULT_PROJECT_NAME)
    brand_dir = dirs["brand_dir"]
    project_root = dirs["project_root"]
    exts = (".png", ".jpg", ".jpeg", ".webp")
    preferred_names = [
        "logo_page.png", "logo.png", "page_logo.png",
        "logo_page.jpg", "logo_page.jpeg", "logo.jpg", "logo.jpeg",
        "logo_page.webp", "logo.webp",
    ]

    if os.path.isdir(brand_dir):
        for name in preferred_names:
            candidate = os.path.join(brand_dir, name)
            if os.path.isfile(candidate):
                return normalize_path(candidate)
        for item in sorted(os.listdir(brand_dir)):
            if os.path.splitext(item)[1].lower() in exts:
                candidate = os.path.join(brand_dir, item)
                if os.path.isfile(candidate):
                    return normalize_path(candidate)

    if os.path.isdir(project_root):
        for name in preferred_names:
            candidate = os.path.join(project_root, name)
            if os.path.isfile(candidate):
                return normalize_path(candidate)

    return ""


def save_project_logo(project_name: str, source_image_path: str) -> str:
    """Lưu và chuẩn hóa logo của dự án vào projects/{Slug}/0_brand/logo_page.png."""
    if not source_image_path or not os.path.isfile(source_image_path):
        raise FileNotFoundError(f"Không tìm thấy file ảnh logo: {source_image_path}")

    dirs = ensure_project_directories(project_name or DEFAULT_PROJECT_NAME)
    dest_path = os.path.join(dirs["brand_dir"], "logo_page.png")
    return prepare_circular_logo_png(source_image_path, dest_path)



def ensure_base_directories():
    """Tạo thư mục gốc projects/, bot_profiles/ và logs/."""
    os.makedirs(DIR_PROJECTS, exist_ok=True)
    os.makedirs(DIR_BOT_PROFILES, exist_ok=True)
    os.makedirs(DIR_LOGS, exist_ok=True)


def write_log(message, is_error=False):
    """
    Ghi nhật ký vào logs/YYYYMMDD_app.log (tạo file mới theo từng ngày).
    Nếu is_error=True hoặc có từ khóa lỗi thì ghi thêm vào logs/YYYYMMDD_error.log.
    """
    try:
        os.makedirs(DIR_LOGS, exist_ok=True)
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        clean_msg = str(message).strip()
        if not clean_msg:
            return
        log_line = f"[{timestamp}] {clean_msg}\n"
        with open(get_daily_log_path("app"), "a", encoding="utf-8") as f:
            f.write(log_line)

        # Kiểm tra nếu là lỗi
        check_err = is_error or any(k in clean_msg.lower() for k in ["❌", "🚫", "error", "lỗi", "exception", "sự cố"])
        if check_err:
            with open(get_daily_log_path("error"), "a", encoding="utf-8") as f:
                f.write(log_line)
    except Exception:
        pass


def get_bot_profiles():
    """Trả về danh sách tên thư mục profile bot trong bot_profiles/."""
    os.makedirs(DIR_BOT_PROFILES, exist_ok=True)
    profiles = [
        d for d in os.listdir(DIR_BOT_PROFILES)
        if os.path.isdir(os.path.join(DIR_BOT_PROFILES, d))
    ]
    profiles.sort(
        key=lambda name: (
            tuple(
                (0, int(part)) if part.isdigit() else (1, part.casefold())
                for part in re.split(r"(\d+)", name)
            ),
            name.casefold(),
        )
    )
    return profiles if profiles else [DEFAULT_PROFILE_NAME]


def get_next_bot_profile(attempted_profiles, current_profile=""):
    """Return the next existing profile in numeric order, wrapping once."""
    profiles = get_bot_profiles()
    if current_profile in profiles:
        current_index = profiles.index(current_profile)
        profiles = profiles[current_index + 1:] + profiles[:current_index]

    return next(
        (
            profile for profile in profiles
            if profile not in attempted_profiles
            and os.path.isdir(os.path.join(DIR_BOT_PROFILES, profile))
        ),
        None,
    )


def patch_chrome_profile_window(profile_dir, width=None, height=None):
    """
    Ghi đè kích thước và vị trí cửa sổ vào file Preferences của Chrome profile trước khi khởi động.
    Đảm bảo Chrome luôn mở ở góc trái (0, 0) với kích thước chỉ định mà không bị bung to/maximized.
    """
    if width is None:
        width = CHROME_WINDOW_WIDTH
    if height is None:
        height = CHROME_WINDOW_HEIGHT

    pref_path = os.path.join(profile_dir, "Default", "Preferences")
    if not os.path.exists(pref_path):
        return

    try:
        with open(pref_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        if "browser" not in data:
            data["browser"] = {}

        data["browser"]["window_placement"] = {
            "left": 0,
            "top": 0,
            "right": int(width),
            "bottom": int(height),
            "maximized": False,
            "work_area_left": 0,
            "work_area_top": 0,
            "work_area_right": 1920,
            "work_area_bottom": 1040
        }

        with open(pref_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except Exception:
        pass


def patch_all_bot_profiles(width=None, height=None):
    """Quét và chuẩn hóa kích thước cửa sổ cho toàn bộ profile trong DIR_BOT_PROFILES."""
    profiles = get_bot_profiles()
    for prof in profiles:
        prof_dir = os.path.join(DIR_BOT_PROFILES, prof)
        patch_chrome_profile_window(prof_dir, width, height)

