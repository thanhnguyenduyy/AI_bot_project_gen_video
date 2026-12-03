"""
ui/tab_builder.py – Helper functions to build the "File Mới" and "File Dở Đang" tabs.

These functions are called from `gui.py` to keep the UI code modular.
The original large block in `gui.py` that creates the scrollable list of CSV
files is moved here.  The functions receive the `App` instance (self) so they
can access all the `ctk` variables, style dict `DS`, and helper methods
(`_get_csv_file_type`, `log`, …).
"""

import pandas as pd
import customtkinter as ctk


def _create_csv_row(app, filename, full_path, is_pending, file_types):
    """Create a single row (checkbox + badge + edit button) for a CSV file.
    Returns the created widget so the caller can pack it.
    """
    var = ctk.BooleanVar(value=False)
    app.bot_csv_full_paths[full_path] = full_path
    app.bot_csv_full_paths[filename] = full_path

    row_item = ctk.CTkFrame(app.bot_csv_scroll_frame, fg_color="transparent")
    row_item.pack(fill="x", pady=2, padx=4)

    # Badge for file type
    ftype = file_types.get(full_path, file_types.get(filename, "unknown"))
    if ftype == "video":
        badge_text, badge_bg, badge_color = (
            "🎬 Video",
            ("#DBEAFE", "#263040"),
            ("#1D4ED8", "#60A5FA"),
        )
    elif ftype == "image":
        badge_text, badge_bg, badge_color = (
            "🖼 Image",
            ("#F3E8FF", "#352642"),
            ("#7E22CE", "#C084FC"),
        )
    else:
        badge_text, badge_bg, badge_color = (
            "📄 CSV",
            app.DS["panel_sub_bg"],
            app.DS["text_secondary"],
        )
    badge_lbl = ctk.CTkLabel(
        row_item,
        text=badge_text,
        font=ctk.CTkFont(family="Segoe UI", size=9, weight="bold"),
        fg_color=badge_bg,
        text_color=badge_color,
        corner_radius=4,
        width=58,
        height=22,
    )
    badge_lbl.pack(side="left", padx=(2, 6))

    # Detail label – count scenes / estimate credits
    detail_label = filename
    if is_pending:
        try:
            df_temp = pd.read_csv(full_path)
            status_s = df_temp["Status"].astype(str).str.strip().str.lower()
            p_cnt = len(df_temp[status_s != "done"])
            need_dl = len(df_temp[status_s == "rendered_need_download"])
            p_blocked = len(df_temp[status_s == "policy_blocked"])
            extra = []
            if need_dl > 0:
                extra.append(f"⚠️ {need_dl} chờ tải")
            if p_blocked > 0:
                extra.append(f"🚫 {p_blocked} chính sách")
            if extra:
                detail_label = f"{filename}  (còn {p_cnt}/{len(df_temp)} cảnh - {', '.join(extra)})"
            else:
                detail_label = f"{filename}  (còn {p_cnt}/{len(df_temp)} cảnh)"
        except Exception:
            pass
    else:
        # New file – show total scenes and credit estimate
        try:
            df_temp = pd.read_csv(full_path)
            total = len(df_temp)
            est = total * 10  # heuristic, can be tuned in config
            detail_label = f"{filename}  ({total} cảnh · ~{est} credits)"
        except Exception:
            pass

    cb = ctk.CTkCheckBox(
        row_item,
        text=detail_label,
        variable=var,
        font=ctk.CTkFont(family="Segoe UI", size=11),
        text_color=app.DS["text_primary"],
        fg_color=app.DS["primary"][0] if not is_pending else app.DS["warning"][0],
        hover_color=app.DS["primary_hover"][0] if not is_pending else app.DS["warning_hover"][0],
        border_color=app.DS["border_strong"],
        corner_radius=4,
        height=26,
    )
    cb.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=3)

    # Edit button (kept from original code)
    btn_edit = ctk.CTkButton(
        row_item,
        text="✏ Sửa CSV",
        command=lambda p=full_path: app._edit_csv(p),
        width=60,
        height=24,
    )
    btn_edit.pack(side="right", padx=4)

    # Store references for later cleanup
    app.bot_csv_widgets.append(row_item)
    app.bot_csv_vars.append(var)


def refresh_csv_tab(app, is_pending: bool):
    """Re‑populate the scrollable area for the *New* or *Pending* tab.
    This mirrors the original logic that lived in `gui.py` around line 4240.
    """
    # Determine which workspace we are looking at
    ws_folder_name = app._get_current_workspace_name()
    new_dirs, pend_dirs = app._get_workspace_dirs(ws_folder_name)
    new_file_pairs = app._collect_files(new_dirs)
    pend_file_pairs = app._collect_files(pend_dirs)

    tab_new_lbl = f"📁 File Mới ({len(new_file_pairs)})"
    tab_pend_lbl = f"⏳ File Dở Dang ({len(pend_file_pairs)})"

    if hasattr(app, "bot_source_tabs"):
        app.bot_source_tabs.configure(values=[tab_new_lbl, tab_pend_lbl])
        if app.bot_source_mode.get() == "pending":
            app.bot_source_tabs.set(tab_pend_lbl)
        else:
            app.bot_source_tabs.set(tab_new_lbl)

    # Clear old widgets
    for w in app.bot_csv_widgets:
        w.destroy()
    app.bot_csv_widgets.clear()
    app.bot_csv_vars.clear()
    if not hasattr(app, "bot_csv_full_paths"):
        app.bot_csv_full_paths = {}
    app.bot_csv_full_paths.clear()

    active_pairs = pend_file_pairs if is_pending else new_file_pairs
    if not active_pairs:
        empty_msg = (
            "  (Không có file nào đang dở dang trong workspace này)" if is_pending
            else f"  (Chưa có file CSV mới nào trong {ws_folder_name}/ — hãy tạo kịch bản ở Tab 1 hoặc dán kịch bản)"
        )
        lbl = ctk.CTkLabel(
            app.bot_csv_scroll_frame,
            text=empty_msg,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=("#94A3B8", "#64748B"),
        )
        lbl.pack(anchor="w", pady=4)
        app.bot_csv_widgets.append(lbl)
        return

    # Determine file type for each CSV (video / image / unknown)
    file_types = {}
    for fname, fpath in active_pairs:
        ft = app._get_csv_file_type(fpath)
        file_types[fpath] = ft
        file_types[fname] = ft

    for filename, full_path in active_pairs:
        _create_csv_row(app, filename, full_path, is_pending, file_types)
