"""Real-time FFmpeg postprocessor progress parser and yt-dlp hook installer."""
import itertools
import os
import re
import subprocess
import threading
import time
from typing import Any, Callable

from ui.live_dashboard.models import _fmt_eta

ProgressCallback = Callable[[float, str, str, str], None]

_DURATION_RE = re.compile(r"Duration:\s*(\d+:\d+:\d+(?:\.\d+)?)")
_TIME_RE = re.compile(r"time=\s*(\d+:\d+:\d+(?:\.\d+)?)")
_SPEED_RE = re.compile(r"speed=\s*([\d.]+)\s*x")

_HOOK_LOCK = threading.Lock()
_HOOK_INSTALLED = False
_ORIG_REAL_RUN_FFMPEG: Any = None


def parse_ffmpeg_time_seconds(text: str) -> float | None:
    """Parse an FFmpeg timestamp (HH:MM:SS.cc) into float seconds."""
    if not text:
        return None
    parts = text.strip().split(":")
    if len(parts) != 3:
        return None
    try:
        hrs = int(parts[0])
        mins = int(parts[1])
        secs = float(parts[2])
    except ValueError:
        return None
    total = hrs * 3600 + mins * 60 + secs
    return total if total >= 0 else None


def parse_ffmpeg_duration_line(line: str) -> float | None:
    """Extract duration in seconds from an FFmpeg stderr header line."""
    match = _DURATION_RE.search(line)
    if not match:
        return None
    return parse_ffmpeg_time_seconds(match.group(1))


def parse_ffmpeg_progress_line(
    line: str,
    total_duration: float,
) -> tuple[float, float | None, float | None] | None:
    """Extract (percent, speed_x, eta_seconds) from an FFmpeg progress status line."""
    if total_duration <= 0:
        return None
    t_match = _TIME_RE.search(line)
    if not t_match:
        return None
    elapsed = parse_ffmpeg_time_seconds(t_match.group(1))
    if elapsed is None:
        return None
    pct = max(0.0, min(100.0, (elapsed / total_duration) * 100.0))

    s_match = _SPEED_RE.search(line)
    speed_x: float | None = None
    eta_sec: float | None = None
    if s_match:
        try:
            speed_x = float(s_match.group(1))
        except ValueError:
            speed_x = None
        if speed_x and speed_x > 0 and total_duration > elapsed:
            eta_sec = (total_duration - elapsed) / speed_x
    return pct, speed_x, eta_sec


def resolve_ffmpeg_action_label(pp_name: str) -> str:
    """Map a yt-dlp postprocessor name to a concise human action label."""
    low = str(pp_name or "")
    if "ExtractAudio" in low:
        return "Converting"
    if any(k in low for k in ("Merger", "Remuxer", "Fixup")):
        return "Merging"
    if any(k in low for k in ("SplitChapters", "ModifyChapters")):
        return "Splitting"
    return "Processing"


def _build_ffmpeg_cmd(pp: Any, input_path_opts: Any, output_path_opts: Any, encode_arg: Any) -> list[str]:
    """Construct the FFmpeg CLI command matching yt-dlp's real_run_ffmpeg semantics."""
    cmd = [pp.executable, encode_arg("-y")]
    if pp.basename == "ffmpeg":
        cmd += [encode_arg("-loglevel"), encode_arg("repeat+info")]

    def _make_args(file_path: str, args: list[str], name: str, number: int) -> list[Any]:
        keys = [f"_{name}{number}", f"_{name}"]
        if name == "o":
            args += ["-movflags", "+faststart"]
            if number == 1:
                keys.append("")
        args += pp._configuration_args(pp.basename, keys)
        if name == "i":
            args.append("-i")
        return [encode_arg(a) for a in args] + [pp._ffmpeg_filename_argument(file_path)]

    for arg_type, path_opts in (("i", input_path_opts), ("o", output_path_opts)):
        cmd += itertools.chain.from_iterable(
            _make_args(path, list(opts), arg_type, i + 1)
            for i, (path, opts) in enumerate(path_opts) if path
        )
    return cmd


def _drain_ffmpeg_stderr(
    proc: subprocess.Popen[str],
    cb: ProgressCallback,
    action_label: str,
) -> str:
    """Read FFmpeg stderr incrementally on CR/LF boundaries and emit throttled progress."""
    stderr_lines: list[str] = []
    buf: list[str] = []
    total_duration = 0.0
    last_emit = 0.0

    def _handle_line(raw_line: str) -> None:
        nonlocal total_duration, last_emit
        if not raw_line:
            return
        stderr_lines.append(raw_line)
        dur = parse_ffmpeg_duration_line(raw_line)
        if dur and dur > total_duration:
            total_duration = dur
            return
        parsed = parse_ffmpeg_progress_line(raw_line, total_duration)
        if parsed is None:
            return
        now = time.monotonic()
        pct, speed_x, eta_sec = parsed
        if (now - last_emit) < 0.08 and pct < 100.0:
            return
        last_emit = now
        spd_str = f"{action_label} {speed_x:.1f}x" if speed_x is not None else f"{action_label}..."
        eta_str = _fmt_eta(eta_sec) if eta_sec is not None else "--:--"
        cb(pct, spd_str, eta_str, action_label)

    if proc.stderr is None:
        return ""
    while True:
        ch = proc.stderr.read(1)
        if not ch:
            if buf:
                _handle_line("".join(buf))
            break
        if ch in ("\r", "\n"):
            if buf:
                _handle_line("".join(buf))
                buf.clear()
        else:
            buf.append(ch)
    return "\n".join(stderr_lines)


def _run_ffmpeg_with_progress(
    self: Any,
    input_path_opts: Any,
    output_path_opts: Any,
    *,
    expected_retcodes: tuple[int, ...] = (0,),
) -> str:
    """Wrapper around FFmpegPostProcessor.real_run_ffmpeg reporting live progress."""
    dl = getattr(self, "_downloader", None)
    params = getattr(dl, "params", None)
    cb: ProgressCallback | None = params.get("_ffmpeg_progress_cb") if isinstance(params, dict) else None
    pp_name = type(self).__name__
    if cb is None or "Thumbnail" in pp_name or getattr(self, "basename", "") != "ffmpeg":
        return str(_ORIG_REAL_RUN_FFMPEG(self, input_path_opts, output_path_opts, expected_retcodes=expected_retcodes))

    from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessorError
    from yt_dlp.utils import encodeArgument, shell_quote, variadic

    self.check_version()
    oldest_mtime = min(os.stat(path).st_mtime for path, _ in input_path_opts if path)
    cmd = _build_ffmpeg_cmd(self, input_path_opts, output_path_opts, encodeArgument)
    self.write_debug(f"ffmpeg command line: {shell_quote(cmd)}")

    action_label = resolve_ffmpeg_action_label(pp_name)
    cb(0.0, f"{action_label}...", "--:--", action_label)

    proc = subprocess.Popen(
        cmd,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.PIPE,
        errors="replace",
    )
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    stderr_text = _drain_ffmpeg_stderr(proc, cb, action_label)
    if proc.stdout is not None:
        try:
            proc.stdout.read()
        except OSError:
            pass
    returncode = proc.wait()

    if returncode not in variadic(expected_retcodes):
        self.write_debug(stderr_text)
        err_lines = stderr_text.strip().splitlines()
        raise FFmpegPostProcessorError(err_lines[-1] if err_lines else f"ffmpeg exited with code {returncode}")

    for out_path, _ in output_path_opts:
        if out_path:
            self.try_utime(out_path, oldest_mtime, oldest_mtime)
    cb(100.0, f"{action_label} done", "00:00", action_label)
    return stderr_text


def install_ffmpeg_progress_hook() -> None:
    """Install thread-safe, idempotent wrapper on yt-dlp's FFmpegPostProcessor.real_run_ffmpeg."""
    global _HOOK_INSTALLED, _ORIG_REAL_RUN_FFMPEG
    with _HOOK_LOCK:
        if _HOOK_INSTALLED:
            return
        from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor

        _ORIG_REAL_RUN_FFMPEG = FFmpegPostProcessor.real_run_ffmpeg
        FFmpegPostProcessor.real_run_ffmpeg = _run_ffmpeg_with_progress
        _HOOK_INSTALLED = True
