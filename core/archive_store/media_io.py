"""Binary media download and multi-format audio metadata tagging."""
import base64
import os
import time

import requests

from core.instances import config_mgr
from core.ui_bridge import emit


def download_file(
    url: str,
    save_path: str,
    session: requests.Session,
    progress_callback=None,
    speed_limit_bytes: int | None = None,
) -> bool:
    """Download binary file with progress updates and optional bandwidth pacing."""
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
    }
    if "tiktok" in str(url or "").lower():
        headers["Referer"] = "https://www.tiktok.com/"

    eff_limit = speed_limit_bytes if speed_limit_bytes is not None else config_mgr.get_speed_limit_bytes()
    try:
        resp = session.get(url, headers=headers, stream=True, timeout=30)
        if resp.status_code != 200:
            emit(f"[bold yellow]    [!] Failed download (HTTP {resp.status_code})[/bold yellow]")
            return False

        total_bytes = None
        try:
            headers_dict = getattr(resp, "headers", None)
            if headers_dict and hasattr(headers_dict, "get"):
                cl = headers_dict.get("Content-Length")
                if cl:
                    total_bytes = int(cl)
        except (ValueError, TypeError):
            total_bytes = None

        downloaded = 0
        start_t = time.time()
        last_hook_t = start_t
        with open(save_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=16384):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                now = time.time()
                if eff_limit and eff_limit > 0:
                    expected_t = downloaded / float(eff_limit)
                    elapsed_t = now - start_t
                    if expected_t > elapsed_t:
                        time.sleep(min(2.0, expected_t - elapsed_t))
                        now = time.time()
                if progress_callback and (now - last_hook_t >= 0.1 or (total_bytes and downloaded >= total_bytes)):
                    dt = now - start_t
                    speed = downloaded / dt if dt > 0 else 0
                    eta = (total_bytes - downloaded) / speed if (total_bytes and speed > 0 and total_bytes > downloaded) else None
                    progress_callback({
                        "status": "downloading",
                        "downloaded_bytes": downloaded,
                        "total_bytes": total_bytes,
                        "speed": speed,
                        "eta": eta,
                        "filename": save_path,
                    })
                    last_hook_t = now

        if progress_callback:
            progress_callback({
                "status": "finished",
                "filename": save_path,
                "downloaded_bytes": downloaded,
                "total_bytes": downloaded,
            })
        return True
    except Exception as e:
        emit(f"[bold red]    [-] File download error: {e}[/bold red]")
        return False


def _load_cover_art(file_path: str, cover_url: str | None) -> tuple[bytes | None, str | None]:
    """Load cover art bytes from local path, HTTP URL, or sibling thumbnail file."""
    cover_bytes = None
    if cover_url:
        if os.path.isfile(cover_url):
            try:
                with open(cover_url, "rb") as cf:
                    cover_bytes = cf.read()
            except Exception:
                cover_bytes = None
        elif str(cover_url).startswith(("http://", "https://")):
            try:
                r = requests.get(cover_url, timeout=12)
                if r.status_code == 200:
                    cover_bytes = r.content
            except Exception:
                cover_bytes = None

    sibling_thumb = None
    if not cover_bytes:
        base_no_ext = os.path.splitext(file_path)[0]
        for img_ext in (".jpg", ".jpeg", ".png", ".webp"):
            candidate = base_no_ext + img_ext
            if os.path.isfile(candidate) and os.path.getsize(candidate) > 100:
                try:
                    with open(candidate, "rb") as cf:
                        cover_bytes = cf.read()
                    sibling_thumb = candidate
                    break
                except Exception:
                    pass
    return cover_bytes, sibling_thumb


def _tag_mp3(
    file_path: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    date: str | None,
    comment: str | None,
    cover_bytes: bytes | None,
    mime_type: str,
) -> None:
    try:
        from mutagen.id3 import APIC, COMM, ID3, TALB, TDRC, TIT2, TPE1, ID3NoHeaderError
        try:
            id3 = ID3(file_path)
        except ID3NoHeaderError:
            id3 = ID3()
        if title:
            id3["TIT2"] = TIT2(encoding=3, text=str(title))
        if artist:
            id3["TPE1"] = TPE1(encoding=3, text=str(artist))
        if album:
            id3["TALB"] = TALB(encoding=3, text=str(album))
        if date:
            id3["TDRC"] = TDRC(encoding=3, text=str(date)[:10])
        if comment:
            id3["COMM"] = COMM(encoding=3, lang="eng", desc="Comment", text=str(comment))
        if cover_bytes:
            id3.delall("APIC")
            id3.add(APIC(encoding=3, mime=mime_type, type=3, desc="Cover", data=cover_bytes))
        id3.save(file_path, v2_version=4)
    except Exception:
        pass


def _tag_mp4(
    file_path: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    date: str | None,
    comment: str | None,
    cover_bytes: bytes | None,
    mime_type: str,
) -> None:
    try:
        from mutagen.mp4 import MP4, MP4Cover
        mp4 = MP4(file_path)
        if title:
            mp4["\xa9nam"] = [str(title)]
        if artist:
            mp4["\xa9ART"] = [str(artist)]
        if album:
            mp4["\xa9alb"] = [str(album)]
        if date:
            mp4["\xa9day"] = [str(date)[:10]]
        if comment:
            mp4["\xa9cmt"] = [str(comment)]
        if cover_bytes:
            fmt = MP4Cover.FORMAT_PNG if mime_type == "image/png" else MP4Cover.FORMAT_JPEG
            mp4["covr"] = [MP4Cover(cover_bytes, imageformat=fmt)]
        mp4.save()
    except Exception:
        pass


def _build_flac_picture(cover_bytes: bytes, mime_type: str):
    from mutagen.flac import Picture
    pic = Picture()
    pic.type = 3
    pic.mime = mime_type
    pic.desc = "Cover"
    pic.data = cover_bytes
    return pic


def _tag_flac(
    file_path: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    date: str | None,
    comment: str | None,
    cover_bytes: bytes | None,
    mime_type: str,
) -> None:
    try:
        from mutagen.flac import FLAC
        flac = FLAC(file_path)
        if title:
            flac["title"] = str(title)
        if artist:
            flac["artist"] = str(artist)
        if album:
            flac["album"] = str(album)
        if date:
            flac["date"] = str(date)[:10]
        if comment:
            flac["comment"] = str(comment)
        if cover_bytes:
            flac.clear_pictures()
            flac.add_picture(_build_flac_picture(cover_bytes, mime_type))
        flac.save()
    except Exception:
        pass


def _tag_ogg(
    file_path: str,
    ext: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    date: str | None,
    comment: str | None,
    cover_bytes: bytes | None,
    mime_type: str,
) -> None:
    try:
        audio: object
        if ext == ".opus":
            from mutagen.oggopus import OggOpus
            audio = OggOpus(file_path)
        else:
            from mutagen.oggvorbis import OggVorbis
            audio = OggVorbis(file_path)
        if title:
            audio["title"] = [str(title)]
        if artist:
            audio["artist"] = [str(artist)]
        if album:
            audio["album"] = [str(album)]
        if date:
            audio["date"] = [str(date)[:10]]
        if comment:
            audio["comment"] = [str(comment)]
        if cover_bytes:
            pic = _build_flac_picture(cover_bytes, mime_type)
            audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        audio.save()
    except Exception:
        pass


def _tag_wav(
    file_path: str,
    title: str | None,
    artist: str | None,
    album: str | None,
    date: str | None,
    comment: str | None,
    cover_bytes: bytes | None,
    mime_type: str,
) -> None:
    try:
        from mutagen.id3 import APIC, COMM, TALB, TDRC, TIT2, TPE1
        from mutagen.wave import WAVE

        wav = WAVE(file_path)
        try:
            wav.add_tags()
        except Exception:
            pass
        if wav.tags is None:
            return
        if title:
            wav.tags["TIT2"] = TIT2(encoding=3, text=str(title))
        if artist:
            wav.tags["TPE1"] = TPE1(encoding=3, text=str(artist))
        if album:
            wav.tags["TALB"] = TALB(encoding=3, text=str(album))
        if date:
            wav.tags["TDRC"] = TDRC(encoding=3, text=str(date)[:10])
        if comment:
            wav.tags["COMM"] = COMM(encoding=3, lang="eng", desc="Comment", text=str(comment))
        if cover_bytes:
            wav.tags.delall("APIC")
            wav.tags.add(APIC(encoding=3, mime=mime_type, type=3, desc="Cover", data=cover_bytes))
        wav.save()
    except Exception:
        pass


def tag_audio_metadata(
    file_path: str,
    title: str | None = None,
    artist: str | None = None,
    album: str | None = None,
    date: str | None = None,
    cover_url: str | None = None,
    comment: str | None = None,
) -> None:
    """Tag audio file with metadata and cover art."""
    if not file_path or not os.path.isfile(file_path):
        return
    ext = os.path.splitext(file_path)[1].lower()
    cover_bytes, sibling_thumb = _load_cover_art(file_path, cover_url)
    mime_type = "image/png" if (cover_bytes and cover_bytes.startswith(b"\x89PNG")) else "image/jpeg"

    try:
        if ext == ".mp3":
            _tag_mp3(file_path, title, artist, album, date, comment, cover_bytes, mime_type)
        elif ext in (".m4a", ".mp4"):
            _tag_mp4(file_path, title, artist, album, date, comment, cover_bytes, mime_type)
        elif ext == ".flac":
            _tag_flac(file_path, title, artist, album, date, comment, cover_bytes, mime_type)
        elif ext in (".ogg", ".opus"):
            _tag_ogg(file_path, ext, title, artist, album, date, comment, cover_bytes, mime_type)
        elif ext == ".wav":
            _tag_wav(file_path, title, artist, album, date, comment, cover_bytes, mime_type)
    except Exception:
        pass

    if sibling_thumb and os.path.isfile(sibling_thumb):
        try:
            os.remove(sibling_thumb)
        except Exception:
            pass
