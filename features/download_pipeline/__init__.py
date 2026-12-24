"""Modular batch download pipeline package."""
from features.download_pipeline.cookie_policy import (
    detect_url_platform,
    resolve_batch_cookie_file,
    resolve_effective_policy,
)
from features.download_pipeline.dispatch import dispatch_platform_url
from features.download_pipeline.dry_run import run_dry_run_preview
from features.download_pipeline.post_pipeline import run_media_post_pipeline
from features.download_pipeline.runner import download_urls
from features.download_pipeline.worker import build_ydl_options, resolve_ydl_outtmpl

__all__ = [
    "build_ydl_options",
    "detect_url_platform",
    "dispatch_platform_url",
    "download_urls",
    "resolve_batch_cookie_file",
    "resolve_effective_policy",
    "resolve_ydl_outtmpl",
    "run_dry_run_preview",
    "run_media_post_pipeline",
]
