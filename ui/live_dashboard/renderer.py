"""Rich layout builders for the live download dashboard and full-screen log overlay."""
import textwrap
import time
from typing import Any

from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from core.constants import (
    A7_BRASS,
    A7_DANGER,
    A7_HAIRLINE,
    A7_MUTED,
    A7_OK,
    A7_SIGNAL,
    A7_TEXT,
)
from ui.live_dashboard.models import _fmt_eta, _fmt_speed
from ui.theme import BOX_STYLES, make_progress_bar


def compute_layout_budget(height: int) -> tuple[int, int]:
    """Return (queue_rows, log_rows) guaranteeing total frame height fits inside terminal."""
    usable = max(6, height - 13)
    if height >= 32:
        log_rows = 6
        queue_rows = min(8, max(5, usable - log_rows - 2))
    elif height >= 28:
        log_rows = 5
        queue_rows = min(7, max(4, usable - log_rows - 2))
    elif height >= 24:
        log_rows = 4
        queue_rows = min(6, max(4, usable - log_rows - 2))
    else:
        if height < 22:
            return 2, 1
        log_rows = 2 if height <= 22 else 3
        queue_rows = 4
    return queue_rows, log_rows


def log_view_size(height: int) -> int:
    """Compute number of visible log lines suited to current terminal height."""
    if height >= 30:
        return 5
    if height >= 26:
        return 4
    return 3


def build_header_panel(dash: Any, b_box: Any) -> Panel:
    head_table = Table.grid(expand=True)
    head_table.add_column(justify="left", ratio=1)
    head_table.add_column(justify="right", width=26)

    run_state = ("Paused [P]", f"bold {A7_SIGNAL}") if dash._paused else ("Running", f"bold {A7_TEXT}")
    crumb = Text.assemble(
        ("HAUSTUS", f"bold {A7_SIGNAL}"),
        ("  >  ", f"dim {A7_MUTED}"),
        ("Download", f"dim {A7_MUTED}"),
        ("  >  ", f"dim {A7_MUTED}"),
        run_state,
    )
    chips = Text.assemble(
        ("DONE ", f"dim {A7_MUTED}"),
        (f"{dash._done_count}  ", f"bold {A7_OK}"),
        ("SKIP ", f"dim {A7_MUTED}"),
        (f"{dash._skip_count}  ", f"dim {A7_MUTED}"),
        ("FAIL ", f"dim {A7_MUTED}"),
        (f"{dash._fail_count}", f"bold {A7_DANGER}" if dash._fail_count > 0 else f"dim {A7_MUTED}"),
    )
    head_table.add_row(crumb, chips)
    return Panel(head_table, box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_batch_panel(dash: Any, w: int, b_box: Any) -> Panel:
    cur = dash._current_item_idx
    tot = max(1, dash._total_items)
    single_merging = (
        tot == 1
        and dash._worker_count == 1
        and dash._stage == "merge"
        and dash._merge_percent is not None
    )
    if single_merging:
        batch_pct = float(dash._merge_percent)
        cur_disp = 1
    elif dash._worker_count > 1:
        completed = dash._done_count + dash._skip_count + dash._fail_count
        active_frac = sum((s.percent / 100.0) for s in dash._slots.values() if s.active)
        batch_pct = ((completed + active_frac) / tot) * 100.0 if tot > 0 else 0.0
        cur_disp = min(tot, completed + (1 if active_frac > 0 else 0))
        if dash._batch_start_time > 0 and batch_pct > 1.0:
            elapsed_b = time.time() - dash._batch_start_time
            rem_b = max(0.0, (elapsed_b / (batch_pct / 100.0)) - elapsed_b)
            dash._batch_eta_str = _fmt_eta(rem_b)
    else:
        batch_pct = ((cur - 1 + (dash._percent / 100.0)) / tot) * 100.0 if tot > 0 else 0.0
        cur_disp = cur
    batch_pct = max(0.0, min(100.0, batch_pct))

    b_width = max(16, w - 24)
    batch_table = Table.grid(expand=True)
    batch_table.add_column(ratio=1)
    batch_table.add_row(make_progress_bar(batch_pct, width=b_width))

    prefix_lbl = str(getattr(dash, "_merge_label", "Merging")).upper() if single_merging else "BATCH"
    batch_title = f"{prefix_lbl}   {cur_disp} of {tot}   {batch_pct:.0f}%"
    if tot > 1 and getattr(dash, "_batch_eta_str", "--:--") != "--:--":
        batch_title += f"   [Total ETA: {dash._batch_eta_str}]"

    return Panel(batch_table, title=batch_title, title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_active_slots_panel(dash: Any, w: int, h: int, b_box: Any) -> Panel:
    """Render up to 4 concurrent worker progress cards in parallel mode."""
    max_cards = max(1, min(4, (h - 14) // 2))
    slots = [dash._slots[k] for k in sorted(dash._slots.keys())][:max_cards]
    active_cnt = sum(1 for s in dash._slots.values() if s.active)
    total_spd = sum(s.speed_bytes for s in dash._slots.values() if s.active)
    spd_lbl = _fmt_speed(total_spd) if total_spd > 0 else "--.- MB/s"

    grid = Table.grid(expand=True, padding=(0, 0))
    grid.add_column(ratio=1)
    bar_w = max(14, min(28, w - 58))
    title_w = max(18, w - 42)
    for slot in slots:
        if not slot.active:
            grid.add_row(Text(f"[W{slot.worker_id}] Idle - waiting for next item", style=f"dim {A7_MUTED}"))
            grid.add_row("")
            continue
        disp_t = slot.title if len(slot.title) <= title_w else slot.title[: title_w - 3] + "..."
        top = Text.assemble(
            (f"[W{slot.worker_id}] ", f"bold {A7_SIGNAL}"),
            (f"{disp_t}  ", f"bold {A7_TEXT}"),
            (f"[{slot.mode} {slot.quality} {slot.platform}]  ", f"{A7_BRASS}"),
            (f"[{slot.stage.capitalize()}]", f"bold {A7_OK}" if slot.stage in ("merge", "tag") else f"dim {A7_MUTED}"),
        )
        slot_pct = slot.merge_percent if (slot.stage == "merge" and slot.merge_percent is not None) else slot.percent
        bar = make_progress_bar(slot_pct, width=bar_w)
        bot = Text.assemble(
            ("     ", ""),
            bar,
            (f"   {slot.speed_str:<11}", f"bold {A7_TEXT}"),
            (f" ETA {slot.eta_str:<6}", f"dim {A7_MUTED}"),
            (f" {slot.size_str}", f"dim {A7_TEXT}"),
        )
        grid.add_row(top)
        grid.add_row(bot)

    title = f"ACTIVE DOWNLOADS  [{active_cnt}/{dash._worker_count} workers · Total: {spd_lbl}]"
    return Panel(grid, title=title, title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_current_panel(
    dash: Any,
    w: int,
    is_narrow: bool,
    is_short: bool,
    cur: int,
    tot: int,
    b_box: Any,
) -> Panel:
    c_table = Table.grid(expand=True, padding=(0, 0))
    c_table.add_column(ratio=1)

    disp_title = dash._current_title or dash._current_filename or f"Item {cur:02d}"
    max_title_len = 34 if not is_narrow else (w - 10)
    if len(disp_title) > max_title_len:
        disp_title = disp_title[: max_title_len - 3] + "..."
    c_table.add_row(Text(disp_title, style=f"bold {A7_TEXT}"))

    mode_tag = f"[{dash._mode}]" if dash._mode else "[VIDEO]"
    info_t = Text.assemble(
        (f"{mode_tag} ", f"bold {A7_BRASS}"),
        (f"{dash._quality or 'best'}  ", f"{A7_SIGNAL}"),
        (dash._platform or "", f"dim {A7_MUTED}"),
    )
    c_table.add_row(info_t)
    if not is_short:
        c_table.add_row("")

    item_bar_w = 20 if not is_narrow else max(16, w - 20)
    display_pct = (
        dash._merge_percent
        if (dash._stage == "merge" and getattr(dash, "_merge_percent", None) is not None)
        else dash._percent
    )
    c_table.add_row(make_progress_bar(display_pct, width=item_bar_w))

    if tot > 1 and getattr(dash, "_batch_eta_str", "--:--") != "--:--":
        metrics_t = Text.assemble(
            ("Speed  ", f"dim {A7_MUTED}"),
            (f"{dash._speed_str:<11}", f"bold {A7_TEXT}"),
            ("  ETA ", f"dim {A7_MUTED}"),
            (f"{dash._eta_str:<7}", f"bold {A7_TEXT}"),
            ("  Total ETA ", f"dim {A7_MUTED}"),
            (dash._batch_eta_str, f"bold {A7_SIGNAL}"),
        )
    else:
        metrics_t = Text.assemble(
            ("Speed  ", f"dim {A7_MUTED}"),
            (f"{dash._speed_str:<12}", f"bold {A7_TEXT}"),
            ("  ETA   ", f"dim {A7_MUTED}"),
            (dash._eta_str, f"bold {A7_TEXT}"),
        )
    c_table.add_row(metrics_t)
    c_table.add_row(Text.assemble(("Size   ", f"dim {A7_MUTED}"), (dash._size_str, f"{A7_TEXT}")))

    stg = (dash._stage or "download").lower()
    x_dl = "x" if stg in ("download", "merge", "tag", "done") else " "
    x_mg = "x" if stg in ("merge", "tag", "done") else " "
    x_tg = "x" if stg in ("tag", "done") else " "
    merge_sep = " Merge  " if (is_short and w >= 55) else " Merge\n       "
    stage_t = Text.assemble(
        ("Stage  ", f"dim {A7_MUTED}"),
        (f"[{x_dl}]", f"bold {A7_OK}" if x_dl == "x" else f"dim {A7_MUTED}"),
        (" Download ", f"{A7_TEXT}" if x_dl == "x" else f"dim {A7_MUTED}"),
        (f"[{x_mg}]", f"bold {A7_OK}" if x_mg == "x" else f"dim {A7_MUTED}"),
        (merge_sep, f"{A7_TEXT}" if x_mg == "x" else f"dim {A7_MUTED}"),
        (f"[{x_tg}]", f"bold {A7_OK}" if x_tg == "x" else f"dim {A7_MUTED}"),
        (" Tag", f"{A7_TEXT}" if x_tg == "x" else f"dim {A7_MUTED}"),
    )
    c_table.add_row(stage_t)
    return Panel(c_table, title="CURRENT", title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_queue_panel(dash: Any, cur: int, queue_budget: int, b_box: Any) -> Panel:
    q_table = Table.grid(expand=True, padding=(0, 0))
    q_table.add_column(ratio=1)

    q_len = len(dash._queue)
    cur_q_idx = max(0, min(q_len - 1, cur - 1)) if q_len > 0 else 0
    start_q = max(0, min(cur_q_idx - 3, q_len - queue_budget))
    end_q = min(q_len, start_q + queue_budget)

    visible_queue = dash._queue[start_q:end_q] if dash._queue else []
    status_styles = {
        "DONE": ("[DONE] ", f"bold {A7_OK}", f"dim {A7_TEXT}"),
        "SKIP": ("[SKIP] ", f"dim {A7_MUTED}", f"dim {A7_MUTED}"),
        "FAIL": ("[FAIL] ", f"bold {A7_DANGER}", f"dim {A7_DANGER}"),
        "RUN": ("[RUN ] ", f"bold {A7_SIGNAL}", f"bold {A7_TEXT}"),
    }
    if not visible_queue:
        q_table.add_row(Text(f"[RUN ] Item {cur:02d}", style=f"bold {A7_SIGNAL}"))
        for _ in range(queue_budget - 1):
            q_table.add_row("")
    else:
        for it in visible_queue:
            st = it.get("status", "WAIT")
            t_str = it.get("title") or it.get("url") or "Item"
            if len(t_str) > 26:
                t_str = t_str[:23] + "..."
            prefix, p_style, t_style = status_styles.get(st, ("[WAIT] ", f"dim {A7_MUTED}", f"dim {A7_MUTED}"))
            row_t = Text()
            row_t.append(prefix, style=p_style)
            row_t.append(t_str, style=t_style)
            q_table.add_row(row_t)
        for _ in range(queue_budget - len(visible_queue)):
            q_table.add_row("")

    return Panel(q_table, title="QUEUE", title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_log_panel(dash: Any, w: int, log_budget: int, b_box: Any) -> Panel:
    log_table = Table.grid(expand=True, padding=(0, 0))
    log_table.add_column(ratio=1)
    total_logs = len(dash._logs)
    if total_logs == 0:
        disp_logs = [("[INFO]", "Ready to process stream")]
        log_title = "LOG"
    else:
        disp_logs, s_idx, e_idx = dash._get_visible_logs(log_budget)
        if total_logs > log_budget:
            mode_lbl = "LIVE" if dash._log_offset == 0 else "SCROLLED · End: Latest"
            log_title = f"LOG  [{s_idx}-{e_idx}/{total_logs} · {mode_lbl} · L: Full]"
        else:
            log_title = f"LOG  [{total_logs} · L: Full]"

    padded_logs = list(disp_logs)
    while len(padded_logs) < log_budget:
        padded_logs.insert(0, ("", ""))

    max_log_len = max(16, w - 16)
    for tag, msg in padded_logs:
        if not tag and not msg:
            log_table.add_row("")
            continue
        tag_style = (
            f"bold {A7_OK}" if ("OK" in tag or "DONE" in tag) else
            (f"bold {A7_DANGER}" if "FAIL" in tag else (f"bold {A7_SIGNAL}" if "WARN" in tag else f"bold {A7_BRASS}"))
        )
        disp_msg = msg if len(msg) <= max_log_len else msg[: max_log_len - 3] + "..."
        lt = Text()
        lt.append(f"{tag:<7} ", style=tag_style)
        lt.append(disp_msg, style=f"dim {A7_TEXT}")
        log_table.add_row(lt)

    return Panel(log_table, title=log_title, title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))


def build_full_log_overlay(dash: Any, w: int, h: int, p_head: Panel, b_box: Any) -> Table:
    """Render non-blocking full-screen wrapped log viewer while downloads keep running."""
    cur = dash._current_item_idx
    tot = max(1, dash._total_items)
    item_pct = (
        dash._merge_percent
        if (dash._stage == "merge" and getattr(dash, "_merge_percent", None) is not None)
        else dash._percent
    )
    if tot == 1 and dash._stage == "merge" and getattr(dash, "_merge_percent", None) is not None:
        batch_pct = max(0.0, min(100.0, float(dash._merge_percent)))
    else:
        batch_pct = max(0.0, min(100.0, ((cur - 1 + (dash._percent / 100.0)) / tot) * 100.0))
    compact_status = Text.assemble(
        (f"BATCH {cur}/{tot} ({batch_pct:.0f}%)  ", f"bold {A7_SIGNAL}"),
        (f"Item: {item_pct:.0f}%  ", f"bold {A7_TEXT}"),
        (f"{dash._speed_str}  ", f"{A7_BRASS}"),
        (f"ETA {dash._eta_str}", f"dim {A7_MUTED}"),
    )
    p_mini = Panel(compact_status, box=b_box, border_style=A7_HAIRLINE, padding=(0, 1))

    msg_width = max(24, w - 18)
    wrapped_rows: list[tuple[str, str, bool]] = []
    for idx, (tag, msg) in enumerate(dash._logs, 1):
        parts = textwrap.wrap(str(msg), width=msg_width) or [""]
        for line_i, part in enumerate(parts):
            lbl = f"{idx:>3} {tag:<6}" if line_i == 0 else " " * 10
            wrapped_rows.append((lbl, part, line_i == 0))

    body_rows = max(4, h - 11)
    total_rows = len(wrapped_rows)
    max_off = max(0, total_rows - body_rows)
    dash._overlay_offset = max(0, min(max_off, dash._overlay_offset))
    end_r = total_rows - dash._overlay_offset
    start_r = max(0, end_r - body_rows)
    slice_rows = wrapped_rows[start_r:end_r]

    log_grid = Table.grid(expand=True, padding=(0, 0))
    log_grid.add_column(ratio=1)
    if not slice_rows:
        log_grid.add_row(Text("No log entries recorded yet.", style=f"dim {A7_MUTED}"))
    else:
        for lbl, part, is_head in slice_rows:
            row_t = Text()
            if is_head:
                t_style = f"bold {A7_OK}" if ("OK" in lbl or "DONE" in lbl) else (
                    f"bold {A7_DANGER}" if "FAIL" in lbl else (
                        f"bold {A7_SIGNAL}" if "WARN" in lbl else f"bold {A7_BRASS}"
                    )
                )
                row_t.append(f"{lbl} ", style=t_style)
            else:
                row_t.append(f"{lbl} ", style=f"dim {A7_MUTED}")
            row_t.append(part, style=f"{A7_TEXT}")
            log_grid.add_row(row_t)
    for _ in range(body_rows - len(slice_rows)):
        log_grid.add_row("")

    mode_lbl = "LIVE" if dash._overlay_offset == 0 else "SCROLLED"
    title = f"LIVE LOGS (FULL VIEW)  [{len(dash._logs)} entries · {mode_lbl} · Downloading continues]"
    p_full = Panel(log_grid, title=title, title_align="left", box=b_box, border_style=A7_SIGNAL, padding=(0, 1))
    p_foot = Panel(
        Text("[Up/Down] Scroll  [PgUp/PgDn] Page  [Home/End] Jump  [L/Esc] Return to Dashboard", style=f"dim {A7_MUTED}"),
        box=b_box,
        border_style=A7_HAIRLINE,
        padding=(0, 1),
    )
    screen = Table.grid(expand=True)
    screen.add_column(ratio=1)
    screen.add_row(p_head)
    screen.add_row(p_mini)
    screen.add_row(p_full)
    screen.add_row(p_foot)
    return screen


def build_dashboard_screen(dash: Any) -> Table:
    """Assemble full Rich layout table for the current dashboard frame."""
    w = dash.console.width
    h = dash.console.height
    is_narrow = w < 76
    is_short = h < 25
    b_box = BOX_STYLES["normal"]
    queue_budget, log_budget = compute_layout_budget(h)

    p_head = build_header_panel(dash, b_box)
    if dash._log_overlay_open:
        return build_full_log_overlay(dash, w, h, p_head, b_box)

    cur = dash._current_item_idx
    tot = max(1, dash._total_items)
    p_batch = build_batch_panel(dash, w, b_box)

    if dash._worker_count > 1:
        mid_grid: Any = build_active_slots_panel(dash, w, h, b_box)
    else:
        p_current = build_current_panel(dash, w, is_narrow, is_short, cur, tot, b_box)
        if not is_narrow:
            p_queue = build_queue_panel(dash, cur, queue_budget, b_box)
            mid_grid = Table.grid(expand=True)
            mid_grid.add_column(ratio=1)
            mid_grid.add_column(ratio=1)
            mid_grid.add_row(p_queue, p_current)
        else:
            mid_grid = p_current

    p_log = build_log_panel(dash, w, log_budget, b_box)
    foot_txt = (
        "[P] Pause  [S] Skip  [O] Open  [L] Log  [Up/Down] Scroll  [Ctrl+C] Stop after current item"
        if w >= 98
        else "[P] Pause [S] Skip [O] Open [L] Log [Up/Down] Scroll [Ctrl+C] Stop"
    )
    p_foot = Panel(Text(foot_txt, style=f"dim {A7_MUTED}"), box=b_box, border_style=A7_HAIRLINE, padding=(0, 1))

    screen = Table.grid(expand=True)
    screen.add_column(ratio=1)
    screen.add_row(p_head)
    screen.add_row(p_batch)
    screen.add_row(mid_grid)
    screen.add_row(p_log)
    screen.add_row(p_foot)
    return screen
