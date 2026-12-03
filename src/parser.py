"""
parser.py — Bóc tách kịch bản: slug tên file, trích Episode info, và parse Scene → CSV data.
"""
import os
import sys
import re
import unicodedata

# Đảm bảo import từ src luôn hoạt động dù chạy file trực tiếp
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.config import DEFAULT_CHARACTERS


def make_file_slug(text):
    """Chuyển tiếng Việt có dấu thành chuỗi không dấu an toàn để đặt tên file."""
    s = unicodedata.normalize('NFD', str(text))
    s = re.sub(r'[\u0300-\u036f]', '', s)
    s = s.replace('đ', 'd').replace('Đ', 'D')
    s = re.sub(r'[^a-zA-Z0-9\s]', ' ', s)
    words = [w.capitalize() for w in s.split() if w]
    return "_".join(words) if words else "Tap_Phim"


def make_clipboard_base_name(episode_id, title, date_prefix):
    """Build a dated clipboard filename, including a padded episode ID when available."""
    if not re.fullmatch(r"\d{8}", date_prefix):
        raise ValueError("date_prefix must use YYYYMMDD format")

    episode_suffix = (
        f"_EP{int(episode_id):03d}"
        if episode_id and episode_id.isdigit()
        else ""
    )
    return f"{date_prefix}{episode_suffix}_{make_file_slug(title)}"


def _converted_csv_identity(filename):
    """Normalize legacy and date-prefixed CSV names for duplicate detection."""
    stem = os.path.splitext(os.path.basename(filename))[0]
    stem = re.sub(r"^\d{8}_", "", stem)
    match = re.fullmatch(r"EP(\d+)(?:_(.*))?", stem, re.IGNORECASE)
    if match:
        return int(match.group(1)), (match.group(2) or "").casefold()
    return None, stem.casefold()


def find_existing_converted_csv(directory, expected_filename):
    """Find a CSV for the same episode, including legacy undated filenames."""
    if not os.path.isdir(directory):
        return None

    expected_episode, expected_title = _converted_csv_identity(expected_filename)
    for filename in sorted(os.listdir(directory)):
        if not filename.lower().endswith(".csv"):
            continue

        existing_episode, existing_title = _converted_csv_identity(filename)
        if expected_episode is not None:
            same_episode = existing_episode == expected_episode
            same_title = (
                not expected_title
                or not existing_title
                or expected_title == existing_title
            )
            if same_episode and same_title:
                return os.path.join(directory, filename)
        elif existing_episode is None and existing_title == expected_title:
            return os.path.join(directory, filename)

    return None


def extract_episode_info(content):
    """
    Bóc tách Episode ID và Title từ nội dung kịch bản.
    Trả về tuple (ep_id, title, base_name).

    Hỗ trợ các format:
    - Episode ID: 4  +  Title: Tên tập          → EP04_Ten_Tap
    - Episode Title: 04. Tên tập                → EP04_Ten_Tap  (tự trích số)
    - Episode Title: Tên tập                    → Ten_Tap
    - (không tìm thấy)                          → Kich_Ban_Moi
    """
    # Ưu tiên 1: Tìm Episode ID riêng biệt
    ep_id_match = re.search(
        r'(?:Episode\s*ID|\*?\*?Episode\s*ID\*?\*?)\s*:\s*(\d+)',
        content, re.IGNORECASE
    )
    ep_id = ep_id_match.group(1).strip() if ep_id_match else ""

    # Ưu tiên 2a: Tìm "Episode Title:" trước
    title_match = re.search(
        r'Episode\s+Title\s*:\s*([^\n\r]+)',
        content, re.IGNORECASE
    )
    # Fallback 2b: Nếu không có "Episode Title:" mới tìm "Title:" đơn thuần
    if not title_match:
        title_match = re.search(
            r'(?<!\w)Title\s*:\s*([^\n\r]+)',
            content, re.IGNORECASE
        )
    title = title_match.group(1).strip() if title_match else ""
    title = title.replace('*', '').replace('`', '').strip()

    # Xử lý trường hợp title bắt đầu bằng số thứ tự: "04. Tên tập"
    # → tự trích số làm ep_id, dùng phần còn lại làm title sạch
    if title and not ep_id:
        num_prefix = re.match(r'^(\d+)[.\-\)]\s*(.+)', title)
        if num_prefix:
            ep_id = num_prefix.group(1).strip()   # "04" → ep_id
            title = num_prefix.group(2).strip()    # "Dấu chân bùn đi lên mái"

    # Tạo base_name
    if ep_id and title:
        slug = make_file_slug(title)
        ep_num = int(ep_id)
        base_name = f"EP{ep_num:02d}_{slug}"
    elif ep_id:
        base_name = f"EP{int(ep_id):02d}"
    elif title:
        base_name = make_file_slug(title)
    else:
        base_name = "Kich_Ban_Moi"

    return ep_id, title, base_name


def extract_duration(text):
    """
    Trích xuất thời lượng Video (giây) từ header hoặc nội dung Scene.
    Hỗ trợ các định dạng:
    - (0–6s), (6–14s), (14–22s), (0-6s), (6 - 14s), (6–14 giây) -> tính hiệu số end - start
    - (6s), (8s), (6 giây), (8 giây)
    - Thời lượng: 8s, Duration: 8s
    - Thời gian: 0–6s, 6–14s
    Mặc định trả về 5 nếu không tìm thấy.
    """
    if not text:
        return 5

    # Ưu tiên tìm trong 300 ký tự đầu tiên (chứa Scene Header và Thời gian)
    head = text[:300]

    # 1. Định dạng khoảng: (0–6s), (6–14s), (14–22s), (0 - 6 giây), v.v.
    range_match = re.search(
        r'(?:\(|Thời\s*gian\s*:\s*)?\s*(\d+)\s*(?:–|—|-|~|\bto\b)\s*(\d+)\s*(?:s|giây|giay)?\s*\)?',
        head, re.IGNORECASE
    )
    if range_match:
        start_t = int(range_match.group(1))
        end_t = int(range_match.group(2))
        if end_t > start_t and (end_t - start_t) <= 60:
            return end_t - start_t

    # 2. Định dạng trực tiếp: (6s), (8s), (6 giây)
    single_match = re.search(
        r'\(\s*(\d+)\s*(?:s|giây|giay)\s*\)',
        head, re.IGNORECASE
    )
    if single_match:
        val = int(single_match.group(1))
        if 0 < val <= 60:
            return val

    # 3. Nhãn Thời lượng / Duration: 8s
    label_match = re.search(
        r'(?:Thời\s*lượng|Duration)\s*:\s*(\d+)\s*(?:s|giây|giay)?',
        head, re.IGNORECASE
    )
    if label_match:
        val = int(label_match.group(1))
        if 0 < val <= 60:
            return val

    return 5


def parse_script_to_scenes(content):
    """
    Bóc tách các Scene từ kịch bản sang danh sách dict cho CSV.
    Mỗi dict chứa: Scene_ID, Scene_Name, Characters, Keyframe_Prompt,
                     Video_Prompt, Video_Duration, Status.
    """
    # 1. Ưu tiên tìm vùng PHẦN 2 (BỘ PROMPT SẢN XUẤT) nếu có
    part2_match = re.search(
        r'#+\s*PHẦN\s*2.*?(?=#+\s*PHẦN\s*3|$)',
        content, re.DOTALL | re.IGNORECASE
    )
    search_text = part2_match.group(0) if part2_match else content

    # 2. Bóc tách Scene theo Header (bắt cả SCENE và CẢNH kèm số thứ tự)
    # Dùng regex (?m)^\s*(?:#{1,6}\s*)?🎬?\s*\*{0,2}\s*(?:SCENE|CẢNH)\s*(\d+)
    scene_parts = re.split(
        r'(?m)^\s*(?:#{1,6}\s*)?🎬?\s*\*{0,2}\s*(?:SCENE|CẢNH)\s*(\d+)',
        search_text, flags=re.IGNORECASE
    )

    csv_data = []

    if len(scene_parts) > 1:
        # scene_parts = [preamble, num_1, scene_1, num_2, scene_2, ...]
        for i in range(1, len(scene_parts), 2):
            raw_scene_num = int(scene_parts[i])
            scene = scene_parts[i + 1]

            # Bắt chuẩn PROMPT KEYFRAME: (hỗ trợ cả KEYFRAME:, KEYFRAME 1:, hoặc KEYFRAME (text):)
            keyframe_match = re.search(
                r'🖼️?\s*PROMPT\s*KEYFRAME(?:\s*\d+)?\s*(?:\([^)]*\))?\s*:\s*```(?:text)?\s*(.*?)\s*```',
                scene, re.DOTALL | re.IGNORECASE
            )
            keyframe_prompt = keyframe_match.group(1).strip() if keyframe_match else ""

            # Bắt chuẩn PROMPT VIDEO: (hỗ trợ cả VIDEO:, VIDEO 1:, hoặc VIDEO (text):)
            video_match = re.search(
                r'🎥?\s*PROMPT\s*VIDEO(?:\s*\d+)?\s*(?:\([^)]*\))?\s*:\s*```(?:text)?\s*(.*?)\s*```',
                scene, re.DOTALL | re.IGNORECASE
            )
            video_prompt = video_match.group(1).strip() if video_match else ""

            # Bóc tách danh sách nhân vật có mặt trong Scene (Tự động nhận diện Hướng A)
            found_chars = []
            char_line_match = re.search(
                r'👥[ \t]*CHARACTERS[ \t]*:[ \t]*([^\n\r]*)', scene, re.IGNORECASE
            )
            if char_line_match and char_line_match.group(1).strip():
                char_line = char_line_match.group(1).strip()
                if '@' in char_line:
                    raw_tags = [
                        p.strip().rstrip(',;').strip()
                        for p in char_line.split('@')
                        if p.strip()
                    ]
                    for t in raw_tags:
                        if t and t not in found_chars:
                            found_chars.append(t)
                else:
                    char_parts = [
                        p.strip().rstrip(',;').strip()
                        for p in re.split(r'[,;]+', char_line)
                        if p.strip()
                    ]
                    for p in char_parts:
                        if p and p not in found_chars:
                            found_chars.append(p)

            if not found_chars:
                # Quét dự phòng nếu có tag @ trong prompt của scene
                scene_tags = re.findall(
                    r'@([a-zA-Z0-9_\u00C0-\u024F\u1EA0-\u1EF9]+)', scene
                )
                for st in scene_tags:
                    if st.lower() not in ["image", "hình ảnh", "video", "nano", "keyframe"] and st not in found_chars:
                        found_chars.append(st)

            chars_str = ", ".join(found_chars)

            # Trích xuất thời lượng Video chính xác (ví dụ 0-6s -> 6s, 6-14s -> 8s)
            duration = extract_duration(scene)

            if keyframe_prompt or video_prompt:
                scene_idx = len(csv_data) + 1
                csv_data.append({
                    "Scene_ID": raw_scene_num if raw_scene_num > 0 else scene_idx,
                    "Scene_Name": f"Scene {raw_scene_num if raw_scene_num > 0 else scene_idx}",
                    "Characters": chars_str,
                    "Keyframe_Prompt": keyframe_prompt,
                    "Video_Prompt": video_prompt,
                    "Video_Duration": duration,
                    "Status": "Pending"
                })

    # 3. Fallback A: Nếu regex đầu dòng không khớp, thử regex tổng quát trên search_text
    if not csv_data:
        scenes_raw = re.split(
            r'(?:#{1,6}\s*)?🎬?\s*\*{0,2}\s*SCENE\s*(\d+)',
            search_text, flags=re.IGNORECASE
        )
        if len(scenes_raw) > 1:
            for i in range(1, len(scenes_raw), 2):
                raw_num = int(scenes_raw[i])
                scene = scenes_raw[i + 1]
                km = re.search(r'🖼️?\s*PROMPT\s*KEYFRAME(?:\s*\d+)?\s*(?:\([^)]*\))?\s*:\s*```(?:text)?\s*(.*?)\s*```', scene, re.DOTALL | re.IGNORECASE)
                vm = re.search(r'🎥?\s*PROMPT\s*VIDEO(?:\s*\d+)?\s*(?:\([^)]*\))?\s*:\s*```(?:text)?\s*(.*?)\s*```', scene, re.DOTALL | re.IGNORECASE)
                kp = km.group(1).strip() if km else ""
                vp = vm.group(1).strip() if vm else ""
                if kp or vp:
                    dur = extract_duration(scene)
                    scene_idx = len(csv_data) + 1
                    csv_data.append({
                        "Scene_ID": raw_num if raw_num > 0 else scene_idx,
                        "Scene_Name": f"Scene {raw_num if raw_num > 0 else scene_idx}",
                        "Characters": "Tỏi, Tí",
                        "Keyframe_Prompt": kp,
                        "Video_Prompt": vp,
                        "Video_Duration": dur,
                        "Status": "Pending"
                    })

    # 4. Fallback B: Tìm theo từng cặp code block trong text
    if not csv_data:
        code_blocks = re.findall(r'```(?:text)?\s*(.*?)\s*```', search_text, re.DOTALL)
        for idx in range(0, len(code_blocks), 2):
            kf_p = code_blocks[idx].strip() if idx < len(code_blocks) else ""
            vid_p = code_blocks[idx + 1].strip() if idx + 1 < len(code_blocks) else ""
            if kf_p or vid_p:
                scene_num = (idx // 2) + 1
                csv_data.append({
                    "Scene_ID": scene_num,
                    "Scene_Name": f"Scene {scene_num}",
                    "Characters": "Tỏi, Tí",
                    "Keyframe_Prompt": kf_p,
                    "Video_Prompt": vid_p,
                    "Video_Duration": 8 if scene_num > 1 else 6,
                    "Status": "Pending"
                })

    return csv_data


def validate_parsed_scenes(csv_data, expected_scene_count=None):
    """Return format errors that would make a script incomplete for the bot."""
    errors = []
    scene_ids = [row.get("Scene_ID") for row in csv_data]
    expected_ids = list(range(1, len(csv_data) + 1))

    if expected_scene_count is not None and len(csv_data) != expected_scene_count:
        errors.append(
            f"Cần đúng {expected_scene_count} cảnh, "
            f"nhưng chỉ bóc tách được {len(csv_data)}."
        )

    if not csv_data or scene_ids != expected_ids:
        errors.append(
            f"Thứ tự Scene_ID phải liên tục từ 1 đến {len(csv_data)}; "
            f"đã nhận: {', '.join(map(str, scene_ids)) or 'không có cảnh'}."
        )

    for index, row in enumerate(csv_data, start=1):
        scene_id = row.get("Scene_ID", index)
        if not str(row.get("Keyframe_Prompt", "")).strip():
            errors.append(f"Scene {scene_id}: thiếu Prompt Keyframe.")
        if not str(row.get("Video_Prompt", "")).strip():
            errors.append(f"Scene {scene_id}: thiếu Prompt Video.")

    return errors


def validate_script_for_autoflow(content, csv_data):
    """Validate the v10.4 section, scene, character-tag, and prompt contract."""
    errors = validate_parsed_scenes(csv_data)
    if not re.search(
        r"(?im)^[ \t]*Episode[ \t]+ID[ \t]*:[ \t]*(?:\d+|TBD)[ \t]*$",
        content,
    ):
        errors.append("Thiếu Episode ID dạng số hoặc TBD trên một dòng riêng.")
    if not re.search(
        r"(?im)^[ \t]*Episode[ \t]+Title[ \t]*:[ \t]*\S[^\r\n]*$",
        content,
    ):
        errors.append("Thiếu nhãn Episode Title: Tên tập trên một dòng riêng.")

    part2_match = re.search(
        r"(?ims)^##[ \t]*PHẦN[ \t]*2\b.*?(?=^##[ \t]*PHẦN[ \t]*3\b)",
        content,
    )
    if not part2_match:
        errors.append("Thiếu heading `## PHẦN 2` hoặc `## PHẦN 3` đúng định dạng.")
        return errors

    scene_headers = list(re.finditer(
        r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?🎬?[ \t]*\*{0,2}[ \t]*SCENE[ \t]*(\d+)\b[^\r\n]*",
        part2_match.group(0),
    ))
    header_ids = [int(match.group(1)) for match in scene_headers]
    if not header_ids or header_ids != list(range(1, len(header_ids) + 1)):
        errors.append(
            "Heading trong PHẦN 2 phải đánh số SCENE liên tục bắt đầu từ 1; "
            f"đã nhận: {', '.join(map(str, header_ids)) or 'không có Scene'}."
        )

    for index, header in enumerate(scene_headers):
        scene_end = (
            scene_headers[index + 1].start()
            if index + 1 < len(scene_headers)
            else len(part2_match.group(0))
        )
        scene_text = part2_match.group(0)[header.start():scene_end]
        scene_id = int(header.group(1))
        tag_match = re.search(
            r"(?im)^[ \t]*👥[ \t]*CHARACTERS[ \t]*:[ \t]*([^\r\n]*)",
            scene_text,
        )
        if not tag_match:
            errors.append(f"Scene {scene_id}: thiếu dòng 👥 CHARACTERS:.")
            continue

        raw_tags = tag_match.group(1).strip()
        # Trích xuất các tag hoặc tên nhân vật bất kỳ (Hướng A linh hoạt)
        if '@' in raw_tags:
            extracted_chars = [
                t.strip().rstrip(',;').strip()
                for t in raw_tags.split('@')
                if t.strip()
            ]
        else:
            extracted_chars = [
                t.strip().rstrip(',;').strip()
                for t in re.split(r'[,;]+', raw_tags)
                if t.strip()
            ]
        if not extracted_chars:
            errors.append(
                f"Scene {scene_id}: cần ít nhất một tên hoặc tag nhân vật trong dòng 👥 CHARACTERS:."
            )
            continue

        prompt_specs = (
            (
                "Keyframe",
                r"🖼️?\s*PROMPT\s*KEYFRAME\s*:\s*```text\s*(.*?)\s*```",
            ),
            (
                "Video",
                r"🎥?\s*PROMPT\s*VIDEO\s*:\s*```text\s*(.*?)\s*```",
            ),
        )
        for prompt_name, prompt_pattern in prompt_specs:
            prompt_matches = re.findall(
                prompt_pattern, scene_text, re.DOTALL | re.IGNORECASE
            )
            if len(prompt_matches) != 1 or not prompt_matches[0].strip():
                errors.append(
                    f"Scene {scene_id}: cần đúng một code block ```text "
                    f"không rỗng cho Prompt {prompt_name}."
                )

        code_blocks = re.findall(r"```(?:text)?\s*(.*?)\s*```", scene_text, re.DOTALL)
        if len(code_blocks) != 2:
            errors.append(
                f"Scene {scene_id}: cần đúng 2 code block (Keyframe và Video), "
                f"đã nhận {len(code_blocks)}."
            )

    return errors
