"""Create per-episode dialogue notes for video editing."""

import os
import re


_SAFE_DIALOGUE_RE = re.compile(
    r"\[Safe Dialogue\](.*?)(?=\[Character Recall\]|\[Continuity Block\]|"
    r"\[VIDEO NEGATIVE\]|\[Ambient Sound\]|$)",
    re.DOTALL | re.IGNORECASE,
)
_SPOKEN_LINE_RE = re.compile(
    r"\(([^()]+)\)\s*:\s*(?:\"{1,2}(.*?)\"{1,2}|“(.*?)”|«(.*?)»)",
    re.DOTALL,
)
_SCRIPT_SCENE_RE = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]*)?🎬?[ \t]*\*{0,2}[ \t]*"
    r"(?:SCENE|CẢNH)[ \t]*(\d+)\b[^\r\n]*"
)
_SCRIPT_DIALOGUE_RE = re.compile(
    r"(?ims)LỜI[ \t]+THOẠI(?:[ \t]+GỐC)?[ \t]*:[ \t]*(.*?)"
    r"(?=^[ \t]*(?:👥|🖼️?|🎥)|\Z)"
)
_SCRIPT_SPOKEN_LINE_RE = re.compile(
    r"(?m)^[ \t]*[*-][ \t]*(?:\*\*)?([^:\r\n]+?)(?:\*\*)?"
    r"[ \t]*:[ \t]*[\"“](.*?)[\"”][ \t]*$",
    re.DOTALL,
)


def _format_timestamp(seconds):
    minutes, seconds = divmod(max(0, seconds), 60)
    return f"{minutes:02d}:{seconds:02d}"


def _extract_spoken_lines(video_prompt):
    """Return (speaker, text) pairs from the prompt's explicit safe-dialogue block."""
    dialogue_match = _SAFE_DIALOGUE_RE.search(video_prompt or "")
    dialogue_text = dialogue_match.group(1) if dialogue_match else (video_prompt or "")
    spoken_lines = []

    for match in _SPOKEN_LINE_RE.finditer(dialogue_text):
        spoken_text = next(
            (group for group in match.groups()[1:] if group is not None),
            "",
        ).strip()
        if spoken_text:
            spoken_lines.append((match.group(1).strip(), spoken_text))

    return spoken_lines


def _extract_script_dialogue(script_content):
    """Read original dialogue bullets from the production-prompt section."""
    part2_match = re.search(
        r"(?ims)^#{1,6}[ \t]*PHẦN[ \t]*2\b(.*?)(?=^#{1,6}[ \t]*PHẦN[ \t]*3\b|\Z)",
        script_content or "",
    )
    script_text = part2_match.group(1) if part2_match else (script_content or "")
    scene_parts = _SCRIPT_SCENE_RE.split(script_text)
    dialogue_by_scene = {}

    for index in range(1, len(scene_parts), 2):
        scene_id = int(scene_parts[index])
        scene_text = scene_parts[index + 1]
        dialogue_match = _SCRIPT_DIALOGUE_RE.search(scene_text)
        if not dialogue_match:
            continue

        spoken_lines = []
        for match in _SCRIPT_SPOKEN_LINE_RE.finditer(dialogue_match.group(1)):
            speaker = match.group(1).strip().strip("*")
            spoken_text = match.group(2).strip()
            if speaker and spoken_text:
                spoken_lines.append((speaker, spoken_text))
        if spoken_lines:
            dialogue_by_scene[scene_id] = spoken_lines

    return dialogue_by_scene


def save_dialogue_summary(
    scenes, output_dir, episode_id, episode_title, script_content=""
):
    """Write a timestamped, per-scene dialogue summary and return its path/count."""
    os.makedirs(output_dir, exist_ok=True)
    summary_path = os.path.join(output_dir, "Tom_Tat_Loi_Thoai.txt")

    episode_label = str(episode_id).strip()
    if episode_label.isdigit():
        episode_label = f"{int(episode_label):03d}"
    episode_label = episode_label or "Chua_ro"
    title = str(episode_title).strip() or "Chua_ro_ten_tap"

    output_lines = [
        f"TẬP {episode_label} — {title}",
        "TÓM TẮT LỜI THOẠI THEO CẢNH",
        "",
    ]
    elapsed_seconds = 0
    dialogue_count = 0

    ordered_scenes = sorted(
        scenes,
        key=lambda scene: int(scene.get("Scene_ID", 0) or 0),
    )
    script_dialogue = _extract_script_dialogue(script_content)
    for index, scene in enumerate(ordered_scenes, start=1):
        try:
            duration = max(0, int(float(scene.get("Video_Duration", 0) or 0)))
        except (TypeError, ValueError):
            duration = 0

        scene_id = scene.get("Scene_ID", index)
        scene_name = str(scene.get("Scene_Name", f"Scene {scene_id}")).strip()
        start = _format_timestamp(elapsed_seconds)
        elapsed_seconds += duration
        end = _format_timestamp(elapsed_seconds)
        output_lines.append(
            f"CẢNH {int(scene_id):02d} — {scene_name} ({start}–{end})"
        )

        spoken_lines = script_dialogue.get(int(scene_id)) or _extract_spoken_lines(
            scene.get("Video_Prompt", "")
        )
        if spoken_lines:
            for speaker, spoken_text in spoken_lines:
                output_lines.append(f"{speaker}: “{spoken_text}”")
                dialogue_count += 1
        else:
            output_lines.append("(Không tìm thấy lời thoại trong prompt.)")
        output_lines.append("")

    with open(summary_path, "w", encoding="utf-8") as summary_file:
        summary_file.write("\n".join(output_lines).rstrip() + "\n")

    return summary_path, dialogue_count
