"""
gemini_generator.py — Module kết nối Google Gemini API để tạo kịch bản phim hoạt hình.
Tự động nạp kho tri thức (Knowledge Base) từ thư mục dự án và gửi yêu cầu sinh kịch bản.
"""

import os
import glob
from google import genai
from google.genai import types

from src.config import DEFAULT_GEMINI_MODEL, write_log


def build_system_instruction(kb_dir: str) -> str:
    """Đọc toàn bộ file .txt và .md trong thư mục Knowledge Base và gộp thành System Instruction.
    Ưu tiên file Master Bible lên đầu và tổ chức các file phụ trợ rõ ràng.
    Nếu không tìm thấy file nào, trả về lời chào chung dựa trên tên dự án.
    """
    scan_dir = kb_dir
    files = (
        glob.glob(os.path.join(scan_dir, "*.*")) if os.path.isdir(scan_dir) else []
    )

    # Nếu thư mục con rỗng, thử quét thư mục cha (0_knowledge_base)
    if not any(f.lower().endswith((".txt", ".md")) for f in files):
        parent_kb = os.path.dirname(scan_dir) if scan_dir else ""
        if os.path.isdir(parent_kb):
            parent_files = glob.glob(os.path.join(parent_kb, "*.*"))
            if any(f.lower().endswith((".txt", ".md")) for f in parent_files):
                scan_dir = parent_kb
                files = parent_files

    if not files:
        # Không có file kiến thức, trả về lời chào chung dựa trên tên dự án
        project_root = os.path.abspath(os.path.join(kb_dir, os.pardir))
        project_name = os.path.basename(project_root) or "Dự án"
        return f"Bạn là đội ngũ sản xuất AI chuyên nghiệp của dự án '{project_name}'."

    # Phân nhóm Master và các file khác
    master_files = []
    other_files = []
    for fpath in files:
        fname = os.path.basename(fpath).lower()
        if not (fname.endswith('.txt') or fname.endswith('.md')):
            continue
        if "master" in fname:
            master_files.append(fpath)
        else:
            other_files.append(fpath)

    ordered_files = master_files + other_files

    # Header động dựa trên tên dự án
    project_root = os.path.abspath(os.path.join(kb_dir, os.pardir))
    project_name = os.path.basename(project_root) or "Dự án"
    parts = [
        f"{project_name.upper()} PROJECT 🎬\n",
        f"Bạn là đội ngũ sản xuất AI chuyên nghiệp của dự án '{project_name}'.\n",
        "MỤC TIÊU VÀ QUY TẮC TỐI CAO:\n",
        "1. MASTER BIBLE: Sử dụng file Master làm hệ tư tưởng trung tâm và quy tắc sản xuất chính.\n",
        "2. TIKTOK SAFETY: Tuân thủ nghiêm ngặt các quy tắc an toàn TikTok khi tạo nội dung mạng xã hội.\n",
        "3. KNOWLEDGE ROUTING: Tự động tra cứu các file phụ trợ khi kịch bản hoặc quy trình yêu cầu.\n",
        "   - Các file quy trình & biểu mẫu, và thông tin nhân vật có trong Knowledge Base.\n",
        "4. WORKFLOW XUẤT 1 LẦN DUY NHẤT: Khi nhận lệnh '/produce <ID>' BẮT BUỘC bỏ qua quy tắc chia 3 lượt, phải XUẤT TOÀN BỘ KẾT QUẢ TRONG MỘT PHẢN HỒI DUY NHẤT.\n",
        "Trình tự bắt buộc:\n",
        "(1) Episode State & Story\n",
        "(2) QA Review & Cover Frame\n",
        "(3) Toàn bộ 6 Prompt Keyframe và 6 Prompt Video (Phải viết đầy đủ, không rút gọn)\n",
        "(4) Social Media Caption & Checklist Report cuối.\n",
        "--------------------------------------------------\n",
        "KHO TRI THỨC VÀ QUY TẮC CHI TIẾT ĐÍNH KÈM:\n",
    ]

    # Thêm nội dung các file Knowledge Base
    for fpath in ordered_files:
        fname = os.path.basename(fpath)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            parts.append(f"\n\n==================== BẮT ĐẦU FILE: {fname} ====================\n")
            parts.append(content)
            parts.append(f"\n==================== KẾT THÚC FILE: {fname} ====================\n")
        except Exception as e:
            write_log(f"⚠️ Lỗi đọc file tri thức {fname}: {e}", is_error=True)

    return "\n".join(parts)


def generate_episode_script(
    api_key: str,
    kb_dir: str,
    episode_id: str,
    topic: str,
    model_name: str = DEFAULT_GEMINI_MODEL,
    extra_notes: str = "",
    script_type: str = "video",
    stream_callback=None,
    stop_event=None,
) -> str:
    """Gọi Gemini API để sinh kịch bản tập phim hoặc bài viết ảnh hoàn chỉnh.
    - script_type: "video" (kịch bản phim video) hoặc "image" (bài viết bộ ảnh mạng xã hội).
    - stream_callback: hàm nhận text từng chunk (chunk_text, full_accumulated_text).
    - stop_event: threading.Event() để hủy nếu người dùng bấm dừng.
    """
    clean_key = api_key.strip()
    if not clean_key:
        raise ValueError("Chưa cấu hình Gemini API Key! Hãy nhập API Key trong ô Cài đặt.")

    ep_id_clean = episode_id.strip() or "001"
    topic_clean = topic.strip()
    if not topic_clean:
        raise ValueError("Vui lòng nhập Tên tập hoặc Ý tưởng kịch bản!")

    # Xây dựng prompt người dùng tùy theo loại kịch bản
    is_image = str(script_type).lower() in ["image", "ảnh", "bài viết", "hình ảnh"]
    if is_image:
        user_prompt_lines = [
            f"/produce_social_post {ep_id_clean}",
            f"Chủ đề bài viết / Bộ ảnh minh họa: {topic_clean}",
            "MỤC TIÊU: Tạo bộ ảnh minh họa kèm nội dung bài viết mạng xã hội (Facebook, Instagram, Fanpage).",
            "QUY TẮC CẦN TUÂU THỦ:",
            "1. Mỗi cảnh CHỈ CẦN Keyframe_Prompt chi tiết chuẩn điện ảnh, góc máy nghệ thuật, không cần Video_Prompt chuyển động.",
            "2. Văn phong cảm xúc, ấm áp, đậm chất miền quê Việt Nam.",
            "3. Viết kèm Caption và bài viết đầy đủ cho mạng xã hội.",
        ]
    else:
        user_prompt_lines = [
            f"/produce {ep_id_clean}",
            f"Tên tập / Ý tưởng kịch bản video: {topic_clean}",
        ]

    if extra_notes.strip():
        user_prompt_lines.append(f"Ghi chú bổ sung: {extra_notes.strip()}")

    user_prompt = "\n".join(user_prompt_lines)

    # Nạp toàn bộ kho tri thức
    system_instruction = build_system_instruction(kb_dir)

    client = genai.Client(api_key=clean_key)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        max_output_tokens=65536,
        temperature=0.7,
    )

    full_text = []
    response_stream = client.models.generate_content_stream(
        model=model_name,
        contents=user_prompt,
        config=config,
    )

    for chunk in response_stream:
        if stop_event and stop_event.is_set():
            write_log("⏹ Người dùng đã hủy tạo kịch bản AI.")
            break
        chunk_text = chunk.text or ""
        if chunk_text:
            full_text.append(chunk_text)
            if stream_callback:
                current_accumulated = "".join(full_text)
                stream_callback(chunk_text, current_accumulated)

    return "".join(full_text)
