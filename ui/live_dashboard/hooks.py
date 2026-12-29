"""yt-dlp progress and postprocessor hook handlers for single and multi-worker dashboards."""
import os
import re
import time
from typing import Any

from ui.live_dashboard.ffmpeg_progress import resolve_ffmpeg_action_label
from ui.live_dashboard.models import WorkerSlot, _fmt_bytes, _fmt_eta, _fmt_speed


def _resolve_speed_str(dash: Any, d: dict, downloaded: float, now: float) -> str:
    speed_val = d.get("speed")
    if speed_val and speed_val > 0:
        dash._last_calc_speed = speed_val
        return _fmt_speed(speed_val)

    if d.get("_speed_str"):
        raw_s = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(d.get("_speed_str"))).strip()
        raw_s = raw_s.replace("KiB/s", " KB/s").replace("MiB/s", " MB/s").replace("GiB/s", " GB/s")
        raw_s = re.sub(r"\s+", " ", raw_s).strip()
        if raw_s:
            return raw_s

    if dash._last_time > 0 and now > dash._last_time:
        dt = now - dash._last_time
        db = downloaded - dash._last_bytes
        if dt >= 0.3 and db >= 0:
            dash._last_calc_speed = db / dt
            dash._last_bytes = downloaded
            dash._last_time = now
    else:
        dash._last_bytes = downloaded
        dash._last_time = now

    calc_spd = getattr(dash, "_last_calc_speed", 0.0)
    if calc_spd > 0:
        return _fmt_speed(calc_spd)

    item_start = getattr(dash, "_item_start_time", 0.0)
    if item_start > 0 and (now - item_start) > 0.2 and downloaded > 0:
        overall_spd = downloaded / (now - item_start)
        dash._last_calc_speed = overall_spd
        return _fmt_speed(overall_spd)

    return "--.- MB/s"


def _resolve_eta_str(dash: Any, d: dict, downloaded: float, total: float | None) -> str:
    eta_val = d.get("eta")
    if eta_val is not None and eta_val >= 0:
        return _fmt_eta(float(eta_val))
    if d.get("_eta_str"):
        raw_eta = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(d.get("_eta_str"))).strip()
        if raw_eta and raw_eta != "--:--":
            return raw_eta
    calc_spd = getattr(dash, "_last_calc_speed", 0.0)
    if calc_spd > 0 and total and total > downloaded:
        return _fmt_eta((total - downloaded) / calc_spd)
    return "--:--"


def _resolve_pct_and_size(d: dict, downloaded: float, total: float | None, is_estimate: bool) -> tuple[float, str]:
    pct = 0.0
    raw_pct = d.get("_percent_str")
    if raw_pct:
        clean_pct = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(raw_pct)).strip()
        m = re.search(r"([\d.]+)%", clean_pct)
        if m:
            try:
                pct = float(m.group(1))
            except ValueError:
                pct = 0.0

    if total and total > 0:
        calc_pct = (downloaded / total) * 100.0
        if pct <= 0.0 or calc_pct > pct:
            pct = calc_pct
        pfx = "~" if is_estimate else ""
        sz_str = f"{_fmt_bytes(downloaded)} / {pfx}{_fmt_bytes(total)}"
    elif pct > 0.0 and downloaded > 0:
        est_total = downloaded / (pct / 100.0)
        sz_str = f"{_fmt_bytes(downloaded)} / ~{_fmt_bytes(est_total)}"
    elif downloaded > 0:
        sz_str = f"{_fmt_bytes(downloaded)} / Unknown"
    else:
        sz_str = "- / -"

    return max(0.0, min(100.0, pct)), sz_str


def process_download_hook(dash: Any, d: dict) -> None:
    """Update sequential dashboard state from a yt-dlp progress hook dict."""
    dash.poll_live_keys()
    status = d.get("status")

    if status == "downloading":
        raw_fn = d.get("filename") or "media_stream"
        fn_base = os.path.basename(raw_fn)
        downloaded = d.get("downloaded_bytes", 0) or 0
        total = d.get("total_bytes")
        is_estimate = False
        if not total:
            total = d.get("total_bytes_estimate")
            if total:
                is_estimate = True
            elif d.get("info_dict"):
                total = d["info_dict"].get("filesize") or d["info_dict"].get("filesize_approx")
                if total:
                    is_estimate = True

        speed_str = _resolve_speed_str(dash, d, downloaded, time.time())
        eta_str = _resolve_eta_str(dash, d, downloaded, total)
        pct, sz_str = _resolve_pct_and_size(d, downloaded, total, is_estimate)
        vid_title = (d.get("info_dict") or {}).get("title")

        with dash._lock:
            dash._current_filename = fn_base
            if vid_title:
                dash._current_title = vid_title
                if 0 <= dash._current_item_idx - 1 < len(dash._queue):
                    dash._queue[dash._current_item_idx - 1]["title"] = vid_title
            dash._speed_str = speed_str
            dash._eta_str = eta_str
            dash._size_str = sz_str
            dash._percent = pct
            dash._stage = "download"
            dash._update_batch_eta(pct=pct)

    elif status == "finished":
        with dash._lock:
            dash._percent = 100.0
            dash._stage = "merge"
            dash._speed_str = "Finished"
            dash._eta_str = "00:00"

    dash.refresh()


def process_postprocessor_hook(dash: Any, d: dict) -> None:
    """Update sequential dashboard stage from a yt-dlp postprocessor hook dict."""
    dash.poll_live_keys()
    status = d.get("status")
    postprocessor = str(d.get("postprocessor", ""))
    is_merge_pp = any(
        k in postprocessor
        for k in ("Merger", "Fixup", "ExtractAudio", "VideoRemuxer", "Remuxer", "SplitChapters", "ModifyChapters")
    )
    with dash._lock:
        if status == "started":
            if is_merge_pp:
                label = resolve_ffmpeg_action_label(postprocessor)
                dash._stage = "merge"
                dash._percent = 100.0
                dash._merge_percent = 0.0
                dash._merge_label = label
                dash._speed_str = f"{label}..."
                dash._eta_str = "--:--"
                dash.add_log("[INFO]", f"{label} media streams (ffmpeg)...")
            elif any(k in postprocessor for k in ("Metadata", "Thumb", "EmbedSubtitle", "AtomicParsley")):
                dash._stage = "tag"
                dash._percent = 100.0
                dash._merge_percent = None
                dash._speed_str = "Tagging..."
                dash._eta_str = "00:00"
                dash.add_log("[INFO]", "Embedding metadata & artwork...")
        elif status == "finished":
            if is_merge_pp:
                dash._merge_percent = 100.0
            info = d.get("info_dict") or {}
            final_f = info.get("_filename") or info.get("filepath")
            if final_f:
                dash._current_filename = os.path.basename(final_f)
    dash.refresh()


def update_slot_progress(dash: Any, worker_id: int, d: dict) -> None:
    """Update a single worker slot from a yt-dlp progress hook dict."""
    status = d.get("status")
    with dash._lock:
        slot = dash._slots.setdefault(worker_id, WorkerSlot(worker_id=worker_id))
        if status == "downloading":
            downloaded = d.get("downloaded_bytes", 0) or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            spd = float(d.get("speed") or 0.0)
            if spd > 0:
                slot.speed_bytes = spd
                slot.speed_str = _fmt_speed(spd)
            eta = d.get("eta")
            if eta is not None and eta >= 0:
                slot.eta_str = _fmt_eta(float(eta))
            pct = 0.0
            if total and total > 0:
                pct = (downloaded / total) * 100.0
                slot.size_str = f"{_fmt_bytes(downloaded)} / {_fmt_bytes(total)}"
            elif d.get("_percent_str"):
                raw_p = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(d["_percent_str"]))
                m = re.search(r"([\d.]+)%", raw_p)
                if m:
                    pct = float(m.group(1))
                if downloaded > 0:
                    slot.size_str = f"{_fmt_bytes(downloaded)} / Unknown"
            slot.percent = max(0.0, min(100.0, pct))
            slot.stage = "download"
            vid_title = (d.get("info_dict") or {}).get("title")
            if vid_title:
                slot.title = str(vid_title)
                if 0 <= slot.item_index - 1 < len(dash._queue):
                    dash._queue[slot.item_index - 1]["title"] = str(vid_title)
        elif status == "finished":
            slot.percent = 100.0
            slot.speed_bytes = 0.0
            slot.speed_str = "Finished"
            slot.eta_str = "00:00"
            slot.stage = "merge"
    dash.refresh()


def update_slot_postprocessor(dash: Any, worker_id: int, d: dict) -> None:
    """Update worker slot stage during ffmpeg merge or metadata tagging."""
    pp = str(d.get("postprocessor", ""))
    status = d.get("status")
    is_merge_pp = any(
        k in pp
        for k in ("Merger", "Fixup", "ExtractAudio", "Remuxer", "SplitChapters", "ModifyChapters")
    )
    if status not in ("started", "finished"):
        return
    with dash._lock:
        slot = dash._slots.get(worker_id)
        if not slot:
            return
        if status == "started":
            if is_merge_pp:
                label = resolve_ffmpeg_action_label(pp)
                slot.stage = "merge"
                slot.merge_percent = 0.0
                slot.merge_label = label
                slot.speed_str = f"{label}..."
                slot.eta_str = "--:--"
                slot.percent = 100.0
            elif any(k in pp for k in ("Metadata", "Thumb", "EmbedSubtitle", "AtomicParsley")):
                slot.stage = "tag"
                slot.merge_percent = None
                slot.speed_str = "Tagging..."
                slot.eta_str = "00:00"
                slot.percent = 100.0
        elif status == "finished" and is_merge_pp:
            slot.merge_percent = 100.0
    dash.refresh()
