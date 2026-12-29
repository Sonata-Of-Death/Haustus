"""Media post-processing and transcoding suite."""
import base64
import importlib
import importlib.util
import json
import os
import shutil
import subprocess
from typing import Any, Optional

from .logging_utils import get_logger

logger = get_logger(__name__)

MUTAGEN_AVAILABLE = importlib.util.find_spec("mutagen") is not None

_LAZY_MUTAGEN: dict[str, str] = {
    "FLAC": "mutagen.flac",
    "Picture": "mutagen.flac",
    "APIC": "mutagen.id3",
    "ID3": "mutagen.id3",
    "TALB": "mutagen.id3",
    "TCON": "mutagen.id3",
    "TIT2": "mutagen.id3",
    "TPE1": "mutagen.id3",
    "USLT": "mutagen.id3",
    "MP3": "mutagen.mp3",
    "MP4": "mutagen.mp4",
    "MP4Cover": "mutagen.mp4",
    "OggOpus": "mutagen.oggopus",
    "WAVE": "mutagen.wave",
}


def __getattr__(name: str) -> Any:
    mod_name = _LAZY_MUTAGEN.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    val = getattr(importlib.import_module(mod_name), name)
    globals()[name] = val
    return val


def _mutagen_cls(name: str) -> Any:
    if name in globals():
        return globals()[name]
    return __getattr__(name)


class MediaMaestro:
    """Media post-processing suite."""

    def __init__(self, ffmpeg_bin: Optional[str] = None, lazy: bool = False):
        self._ffmpeg: Optional[str] = ffmpeg_bin
        self._ffprobe: Optional[str] = None
        self._hw_accel: Optional[str] = None
        if not lazy:
            if self._ffmpeg is None:
                self._ffmpeg = self._find_ffmpeg()
            self._ffprobe = self._find_ffprobe()
            self._hw_accel = self._detect_hardware_encoder()

    @property
    def ffmpeg(self) -> str:
        if self._ffmpeg is None:
            self._ffmpeg = self._find_ffmpeg()
        return self._ffmpeg

    @ffmpeg.setter
    def ffmpeg(self, value: str) -> None:
        self._ffmpeg = value

    @property
    def ffprobe(self) -> str:
        if self._ffprobe is None:
            self._ffprobe = self._find_ffprobe()
        return self._ffprobe

    @ffprobe.setter
    def ffprobe(self, value: str) -> None:
        self._ffprobe = value

    @property
    def hw_accel(self) -> str:
        if self._hw_accel is None:
            self._hw_accel = self._detect_hardware_encoder()
        return self._hw_accel

    @hw_accel.setter
    def hw_accel(self, value: str) -> None:
        self._hw_accel = value

    def _find_ffmpeg(self) -> str:
        """Locate portable imageio-ffmpeg or system FFmpeg executable."""
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            logger.debug("Suppressed error in _find_ffmpeg", exc_info=True)
        return shutil.which("ffmpeg") or "ffmpeg"

    def _find_ffprobe(self) -> str:
        """Locate ffprobe executable."""
        return shutil.which("ffprobe") or "ffprobe"

    def _detect_hardware_encoder(self) -> str:
        """Detect available hardware encoders via FFmpeg probe."""
        try:
            res = subprocess.run(
                [self.ffmpeg, "-nostdin", "-encoders"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="ignore",
                timeout=30,
            )
            output = res.stdout.lower()
            if "hevc_nvenc" in output or "av1_nvenc" in output:
                return "nvenc"
            elif "hevc_videotoolbox" in output:
                return "videotoolbox"
            elif "hevc_vaapi" in output:
                return "vaapi"
            elif "hevc_qsv" in output:
                return "qsv"
        except Exception:
            logger.debug("Suppressed error in _detect_hardware_encoder", exc_info=True)
        return "software"


    def _build_transcode_cmd(
        self,
        input_path: str,
        output_path: str,
        target_codec: str,
        target_crf: int,
        preset: str,
        faststart: bool,
        hw_accel: str,
    ) -> list[str]:
        """Construct FFmpeg video transcode command for the specified acceleration backend."""
        cmd = [self.ffmpeg, "-nostdin", "-y"]
        if hw_accel != "software":
            cmd.extend(["-hwaccel", "auto"])
        cmd.extend(["-i", input_path])

        if hw_accel == "nvenc":
            enc = "av1_nvenc" if target_codec.lower() == "av1" else "hevc_nvenc"
            cmd.extend([
                "-c:v", enc,
                "-preset", preset,
                "-rc", "vbr",
                "-cq", str(target_crf),
                "-spatial_aq", "1",
                "-temporal_aq", "1",
            ])
        elif hw_accel == "videotoolbox":
            cmd.extend(["-c:v", "hevc_videotoolbox", "-q:v", "65"])
        elif hw_accel == "vaapi":
            cmd.extend([
                "-vaapi_device", "/dev/dri/renderD128",
                "-vf", "format=nv12,hwupload",
                "-c:v", "hevc_vaapi",
                "-qp", str(target_crf),
            ])
        elif hw_accel == "qsv":
            cmd.extend(["-c:v", "hevc_qsv", "-global_quality", str(target_crf)])
        else:
            if target_codec.lower() == "av1":
                cmd.extend([
                    "-c:v", "libsvtav1",
                    "-preset", "6",
                    "-crf", str(target_crf + 4),
                    "-pix_fmt", "yuv420p10le",
                ])
            else:
                cmd.extend([
                    "-c:v", "libx265",
                    "-preset", "medium",
                    "-crf", str(target_crf),
                    "-pix_fmt", "yuv420p",
                ])

        cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        if faststart:
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(output_path)
        return cmd

    def transcode_video(
        self,
        input_path: str,
        output_path: str,
        target_codec: str = "hevc",
        target_crf: int = 23,
        preset: str = "p7",
        faststart: bool = True
    ) -> bool:
        """Transcode video using ffmpeg with automatic software fallback."""
        if not os.path.isfile(input_path):
            return False

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        cmd = self._build_transcode_cmd(
            input_path, output_path, target_codec, target_crf, preset, faststart, self.hw_accel
        )
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
        except subprocess.TimeoutExpired:
            return False

        if res.returncode == 0 and os.path.isfile(output_path):
            return True

        if self.hw_accel != "software":
            fb_cmd = self._build_transcode_cmd(
                input_path, output_path, target_codec, target_crf, preset, faststart, "software"
            )
            try:
                fb_res = subprocess.run(fb_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
            except subprocess.TimeoutExpired:
                return False
            return fb_res.returncode == 0 and os.path.isfile(output_path)

        return False


    def normalize_audio(
        self,
        input_path: str,
        output_path: str,
        target_i: float = -16.0,
        target_tp: float = -1.5,
        target_lra: float = 11.0,
        trim_silence: bool = True,
        audio_format: str = "mp3",
        bitrate: str = "320"
    ) -> bool:
        """Normalize audio loudness to EBU R128."""
        if not os.path.isfile(input_path):
            return False

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        # First pass measures integrated loudness and true peak levels.
        pass1_cmd = [
            self.ffmpeg, "-nostdin", "-i", input_path,
            "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:print_format=json",
            "-f", "null", "-"
        ]
        try:
            p1 = subprocess.run(
                pass1_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="ignore", timeout=300
            )
        except subprocess.TimeoutExpired:
            return False
        stderr_txt = p1.stderr

        json_start = stderr_txt.rfind("{")
        json_end = stderr_txt.rfind("}")
        if json_start == -1 or json_end == -1:
            return False

        try:
            stats = json.loads(stderr_txt[json_start:json_end + 1])
        except Exception:
            logger.debug("Suppressed error in normalize_audio JSON parse", exc_info=True)
            return False

        af_filters = []
        if trim_silence:
            af_filters.append(
                "silenceremove=start_periods=1:start_duration=0.3:start_threshold=-50dB:"
                "stop_periods=1:stop_duration=0.5:stop_threshold=-50dB"
            )

        af_filters.append(
            f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}:"
            f"measured_I={stats.get('input_i', -24)}:measured_TP={stats.get('input_tp', -1)}:"
            f"measured_LRA={stats.get('input_lra', 7)}:measured_thresh={stats.get('input_thresh', -34)}:"
            f"offset={stats.get('target_offset', 0)}:linear=true"
        )
        filter_str = ",".join(af_filters)

        # Second pass applies measured linear normalization.
        pass2_cmd = [self.ffmpeg, "-nostdin", "-y", "-i", input_path, "-af", filter_str]
        pass2_cmd.extend(self._audio_codec_args(audio_format, bitrate))
        pass2_cmd.append(output_path)
        try:
            p2 = subprocess.run(pass2_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
        except subprocess.TimeoutExpired:
            return False
        return p2.returncode == 0 and os.path.isfile(output_path)

    def _audio_codec_args(self, audio_format: str, bitrate: str = "320") -> list[str]:
        """Build FFmpeg audio encoder flags for a target audio format."""
        fmt = str(audio_format or "mp3").strip().lower()
        br = f"{bitrate}k" if str(bitrate).lower() not in ("best", "0", "") else None
        if fmt == "mp3":
            return ["-c:a", "libmp3lame", "-b:a", br or "320k"]
        if fmt == "m4a":
            return ["-c:a", "aac", "-b:a", br or "256k"]
        if fmt == "flac":
            return ["-c:a", "flac"]
        if fmt == "wav":
            return ["-c:a", "pcm_s16le", "-rf64", "auto"]
        if fmt == "opus":
            return ["-c:a", "libopus", "-b:a", br or "160k"]
        return ["-c:a", "libmp3lame", "-b:a", br or "320k"]

    def extract_audio(
        self,
        input_path: str,
        output_path: str,
        audio_format: str = "mp3",
        bitrate: str = "320",
    ) -> bool:
        """Extract audio track from a media file into MP3/FLAC/M4A/OPUS/WAV."""
        if not os.path.isfile(input_path):
            return False
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        cmd = [self.ffmpeg, "-nostdin", "-y", "-i", input_path, "-vn"]
        cmd.extend(self._audio_codec_args(audio_format, bitrate))
        cmd.append(output_path)
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        except subprocess.TimeoutExpired:
            return False
        return res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0

    def convert_format(
        self,
        input_path: str,
        output_path: str,
        target_format: str,
    ) -> bool:
        """Convert video (mp4/mkv/webm) or audio (mp3/flac/m4a/opus/wav) container/codec."""
        if not os.path.isfile(input_path):
            return False
        fmt = str(target_format or "").strip().lower().lstrip(".")
        if not fmt:
            return False
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        if fmt in ("mp3", "m4a", "flac", "wav", "opus"):
            return self.extract_audio(input_path, output_path, audio_format=fmt, bitrate="320")

        cmd = [self.ffmpeg, "-nostdin", "-y", "-i", input_path]
        if fmt == "mp4":
            cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"])
        elif fmt == "mkv":
            cmd.extend(["-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k"])
        elif fmt == "webm":
            cmd.extend(["-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "4", "-crf", "30", "-b:v", "0", "-c:a", "libopus"])
        else:
            return False
        cmd.append(output_path)
        try:
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
        except subprocess.TimeoutExpired:
            return False
        return res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0

    def trim_media(
        self,
        input_path: str,
        output_path: str,
        start_time: str,
        end_time: str,
        stream_copy: bool = True,
    ) -> bool:
        """Trim media file between start_time and end_time using fast stream copy with re-encode fallback."""
        if not os.path.isfile(input_path):
            return False
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

        if stream_copy:
            copy_cmd = [
                self.ffmpeg, "-nostdin", "-y",
                "-ss", str(start_time).strip(),
                "-to", str(end_time).strip(),
                "-i", input_path,
                "-c", "copy",
                output_path,
            ]
            try:
                res = subprocess.run(copy_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
                if res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                    return True
            except subprocess.TimeoutExpired:
                return False

        enc_cmd = [
            self.ffmpeg, "-nostdin", "-y",
            "-i", input_path,
            "-ss", str(start_time).strip(),
            "-to", str(end_time).strip(),
            output_path,
        ]
        try:
            res = subprocess.run(enc_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
        except subprocess.TimeoutExpired:
            return False
        return res.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0


    def _tag_mp3_file(
        self,
        audio_path: str,
        title: str,
        artist: str,
        album: str,
        cover_image_path: Optional[str],
        lyrics: Optional[str],
    ) -> bool:
        """Write ID3v2.4 metadata tags to an MP3 file."""
        from mutagen.id3 import APIC, ID3, TALB, TCON, TIT2, TPE1, USLT
        from mutagen.mp3 import MP3

        audio = MP3(audio_path, ID3=ID3)
        try:
            audio.add_tags()
        except Exception:
            logger.debug("Suppressed error in _tag_mp3_file add_tags", exc_info=True)
        if audio.tags is None:
            return False
        audio.tags.add(TIT2(encoding=3, text=title))
        audio.tags.add(TPE1(encoding=3, text=artist))
        audio.tags.add(TALB(encoding=3, text=album))
        audio.tags.add(TCON(encoding=3, text="Media Master"))
        if lyrics:
            audio.tags.add(USLT(encoding=3, lang="eng", desc="Transcription", text=lyrics))
        if cover_image_path and os.path.isfile(cover_image_path):
            with open(cover_image_path, "rb") as img:
                img_data = img.read()
            mime = "image/png" if cover_image_path.lower().endswith(".png") else "image/jpeg"
            audio.tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover Art", data=img_data))
        audio.save(v2_version=4)
        return True

    def _tag_m4a_file(
        self, audio_path: str, title: str, artist: str, album: str, cover_image_path: Optional[str]
    ) -> bool:
        """Write MP4 atoms to an M4A/MP4 audio file."""
        from mutagen.mp4 import MP4, MP4Cover

        mp4 = MP4(audio_path)
        mp4["\xa9nam"] = [title]
        mp4["\xa9ART"] = [artist]
        mp4["\xa9alb"] = [album]
        mp4["\xa9gen"] = ["Media Master"]
        if cover_image_path and os.path.isfile(cover_image_path):
            with open(cover_image_path, "rb") as img:
                img_data = img.read()
            cov_fmt = MP4Cover.FORMAT_PNG if cover_image_path.lower().endswith(".png") else MP4Cover.FORMAT_JPEG
            mp4["covr"] = [MP4Cover(img_data, imageformat=cov_fmt)]
        mp4.save()
        return True

    def _tag_flac_file(
        self, audio_path: str, title: str, artist: str, album: str, cover_image_path: Optional[str]
    ) -> bool:
        """Write Vorbis comments and optional picture block to a FLAC file."""
        from mutagen.flac import FLAC, Picture

        flac = FLAC(audio_path)
        flac["title"] = title
        flac["artist"] = artist
        flac["album"] = album
        if cover_image_path and os.path.isfile(cover_image_path):
            pic = Picture()
            with open(cover_image_path, "rb") as img:
                pic.data = img.read()
            pic.type = 3
            pic.mime = "image/png" if cover_image_path.lower().endswith(".png") else "image/jpeg"
            flac.add_picture(pic)
        flac.save()
        return True

    def _tag_opus_file(
        self, audio_path: str, title: str, artist: str, album: str, cover_image_path: Optional[str]
    ) -> bool:
        """Write Vorbis comments and optional picture block to an Opus file."""
        ogg_opus_cls = _mutagen_cls("OggOpus")
        picture_cls = _mutagen_cls("Picture")

        audio = ogg_opus_cls(audio_path)
        audio["title"] = title
        audio["artist"] = artist
        audio["album"] = album
        if cover_image_path and os.path.isfile(cover_image_path):
            with open(cover_image_path, "rb") as img:
                img_data = img.read()
            pic = picture_cls()
            pic.type = 3
            pic.mime = "image/png" if cover_image_path.lower().endswith(".png") else "image/jpeg"
            pic.desc = "Cover Art"
            pic.data = img_data
            audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
        audio.save()
        return True

    def _tag_wav_file(
        self,
        audio_path: str,
        title: str,
        artist: str,
        album: str,
        cover_image_path: Optional[str],
        lyrics: Optional[str],
    ) -> bool:
        """Write ID3 tags and optional cover art to a WAV file."""
        from mutagen.id3 import APIC, TALB, TCON, TIT2, TPE1, USLT
        from mutagen.wave import WAVE

        wav = WAVE(audio_path)
        try:
            wav.add_tags()
        except Exception:
            logger.debug("WAVE tags already initialized", exc_info=True)
        if wav.tags is None:
            return False
        wav.tags.add(TIT2(encoding=3, text=title))
        wav.tags.add(TPE1(encoding=3, text=artist))
        wav.tags.add(TALB(encoding=3, text=album))
        wav.tags.add(TCON(encoding=3, text="Media Master"))
        if lyrics:
            wav.tags.add(USLT(encoding=3, lang="eng", desc="Transcription", text=lyrics))
        if cover_image_path and os.path.isfile(cover_image_path):
            with open(cover_image_path, "rb") as img:
                img_data = img.read()
            mime = "image/png" if cover_image_path.lower().endswith(".png") else "image/jpeg"
            wav.tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover Art", data=img_data))
        wav.save()
        return True

    def tag_audio_file(
        self,
        audio_path: str,
        title: str,
        artist: str,
        album: str = "Media Vault",
        cover_image_path: Optional[str] = None,
        lyrics: Optional[str] = None
    ) -> bool:
        """Inject metadata tags and artwork across MP3, M4A, FLAC, OPUS, and WAV."""
        if not os.path.isfile(audio_path):
            return False

        ext = os.path.splitext(audio_path)[1].lower()
        if not MUTAGEN_AVAILABLE:
            return False

        try:
            if ext == ".mp3":
                return self._tag_mp3_file(audio_path, title, artist, album, cover_image_path, lyrics)
            if ext in (".m4a", ".mp4"):
                return self._tag_m4a_file(audio_path, title, artist, album, cover_image_path)
            if ext == ".flac":
                return self._tag_flac_file(audio_path, title, artist, album, cover_image_path)
            if ext == ".opus":
                return self._tag_opus_file(audio_path, title, artist, album, cover_image_path)
            if ext == ".wav":
                return self._tag_wav_file(audio_path, title, artist, album, cover_image_path, lyrics)
            return False
        except Exception:
            logger.debug("Suppressed error in tag_audio_file", exc_info=True)
            return False

    def tag_mp4_video(
        self,
        video_path: str,
        title: str,
        artist: str,
        cover_image_path: Optional[str] = None
    ) -> bool:
        """Inject metadata and thumbnail atom into MP4 container."""
        if not MUTAGEN_AVAILABLE or not os.path.isfile(video_path):
            return False

        try:
            from mutagen.mp4 import MP4, MP4Cover

            mp4 = MP4(video_path)
            mp4["\xa9nam"] = [title]
            mp4["\xa9ART"] = [artist]
            mp4["\xa9alb"] = ["Social Media Archive"]

            if cover_image_path and os.path.isfile(cover_image_path):
                with open(cover_image_path, "rb") as img:
                    img_data = img.read()
                cov_fmt = MP4Cover.FORMAT_PNG if cover_image_path.lower().endswith(".png") else MP4Cover.FORMAT_JPEG
                mp4["covr"] = [MP4Cover(img_data, imageformat=cov_fmt)]

            mp4.save()
            return True
        except Exception:
            logger.debug("Suppressed error in tag_mp4_video", exc_info=True)
            return False
