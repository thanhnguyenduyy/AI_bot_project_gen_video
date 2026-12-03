"""Helpers for extracting episode social copy into its output folder."""

import os
import re


def _remove_caption_markdown_markers(text):
    """Remove Markdown quote, emphasis, and bullet markers from caption output."""
    text = re.sub(r"(?m)^[ \t]*>+[ \t]?", "", text)
    return text.replace(">", "").replace("*", "")


def save_caption_from_content(content, output_video_dir, episode_title):
    """Save the social-media section as a caption file; return None when absent."""
    start_match = re.search(
        r"(?im)^[ \t]*#{1,6}[ \t]*(?:PHẦN|PHAN)[ \t]+3\b[^\r\n]*",
        content,
    )
    if not start_match:
        return None

    section_start = start_match.start()
    end_match = re.search(
        r"(?im)^[ \t]*#{1,6}[ \t]*(?:"
        r"(?:PHẦN|PHAN)[ \t]+4\b|"
        r".*\b(?:BÁO CÁO|BAO CAO)\b"
        r")[^\r\n]*",
        content[start_match.end():],
    )
    section_end = (
        start_match.end() + end_match.start()
        if end_match
        else len(content)
    )
    caption_section = content[section_start:section_end].strip()
    sections = re.split(r"(?m)^---[ \t]*$", caption_section)

    safe_title = str(episode_title).strip() or "Tap_Phim"
    separator = "═" * 60
    thin_separator = "─" * 60
    output_lines = [
        separator,
        "  📢 CAPTION MẠNG XÃ HỘI",
        f"  🎬 {safe_title}",
        separator,
        "",
    ]

    for section in sections:
        section = section.strip()
        if section:
            section = re.sub(r"(?m)^[ \t]*(?:>[ \t]*)+", "", section)
            section = _remove_caption_markdown_markers(section)
            section = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", section)
            output_lines.extend([section, "", thin_separator, ""])

    while output_lines and output_lines[-1] in ("", thin_separator):
        output_lines.pop()

    output_lines.extend([
        "",
        separator,
        "  ✅ Tự động tạo bởi AutoFlow Studio",
        separator,
    ])

    safe_filename_title = re.sub(r'[\\/:*?"<>|]', "_", safe_title).strip(" .")
    if not safe_filename_title:
        safe_filename_title = "Tap_Phim"
    caption_filename = f"Caption_{safe_filename_title}.txt"
    os.makedirs(output_video_dir, exist_ok=True)
    caption_path = os.path.join(output_video_dir, caption_filename)
    caption_text = "\n".join(output_lines)
    caption_text = _remove_caption_markdown_markers(caption_text)
    caption_text = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", caption_text)
    with open(caption_path, "w", encoding="utf-8") as caption_file:
        caption_file.write(caption_text)

    return caption_path
