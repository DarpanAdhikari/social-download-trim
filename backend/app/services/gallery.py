"""Gallery-dl integration for photo carousels and image posts."""
import uuid
from pathlib import Path
from typing import Optional, Callable
from dataclasses import dataclass

import gallery_dl.job
import gallery_dl.extractor
from gallery_dl.extractor import find
from gallery_dl.exception import ExtractionError
from gallery_dl.job import Message

from ..core.config import settings
from ..core.security import UrlError, normalize_url
from . import media


@dataclass
class GalleryItem:
    """A single item in a gallery (photo or video)."""
    index: int
    media_id: str
    url: str
    display_url: str
    width: int
    height: int
    width_original: int
    height_original: int
    is_video: bool
    video_url: Optional[str] = None
    caption: Optional[str] = None
    date: Optional[str] = None
    post_url: Optional[str] = None
    filename: Optional[str] = None
    extension: Optional[str] = None


@dataclass
class GalleryInfo:
    """Metadata about a gallery/post."""
    post_id: str
    shortcode: str
    post_url: str
    type: str  # 'post', 'reel', 'carousel', 'story', 'highlight', 'image', 'video'
    title: str
    username: str
    fullname: str
    description: str
    date: Optional[str]
    likes: int
    items: list[GalleryItem]
    platform: str
    is_gallery: bool = True


class _MetadataCollector(gallery_dl.job.UrlJob):
    """Custom job that collects metadata instead of downloading."""
    
    def __init__(self, url: str):
        super().__init__(url)
        self.collected_items: list[tuple] = []  # (msg, url, kwdict)
        self.post_metadata: dict = {}
        self._depth = 0
    
    def dispatch(self, extractor):
        """Collect items instead of processing them."""
        for msg, url, kwdict in extractor.items():
            self.collected_items.append((msg, url, kwdict))
            
            # Handle delegation (Message.Queue)
            if msg == Message.Queue and '_extractor' in kwdict:
                cls = kwdict['_extractor']
                sub_extr = cls.from_url(url)
                if sub_extr:
                    sub_job = self.__class__(url)
                    sub_job.extractor = sub_extr
                    sub_job._depth = self._depth + 1
                    sub_job.run()
                    # Merge collected items
                    self.collected_items.extend(sub_job.collected_items)
                    self.post_metadata.update(sub_job.post_metadata)
            
            # Capture post-level metadata (Message.Directory)
            if msg == Message.Directory:
                self.post_metadata.update(kwdict)
        
        return None


def _extract_gallery_items(collector: _MetadataCollector) -> list[GalleryItem]:
    """Extract gallery items from collected metadata."""
    items = []
    post_meta = collector.post_metadata
    
    # Get post info for username/author
    author = post_meta.get("author", {})
    username = post_meta.get("username") or post_meta.get("user") or author.get("uniqueId") or ""
    fullname = post_meta.get("fullname") or author.get("nickname") or ""
    
    # Process collected items (Message.Url)
    for msg, url, kwdict in collector.collected_items:
        if msg != Message.Url:
            continue
        
        # Determine if video or image
        is_video = False
        video_url = None
        display_url = kwdict.get("display_url") or kwdict.get("thumbnail") or url
        width = kwdict.get("width", 0)
        height = kwdict.get("height", 0)
        width_original = kwdict.get("width_original", width)
        height_original = kwdict.get("height_original", height)
        filename = kwdict.get("filename")
        extension = kwdict.get("extension")
        
        # Check for video_url in kwdict
        if kwdict.get("video_url"):
            is_video = True
            video_url = kwdict["video_url"]
            display_url = kwdict.get("display_url", url)
        elif kwdict.get("type") == "video":
            is_video = True
            video_url = url
        elif kwdict.get("type") == "audio":
            # Skip audio-only items (music)
            continue
        
        item = GalleryItem(
            index=len(items) + 1,
            media_id=kwdict.get("media_id", kwdict.get("id", kwdict.get("file_id", ""))),
            url=url,
            display_url=display_url,
            width=width,
            height=height,
            width_original=width_original,
            height_original=height_original,
            is_video=is_video,
            video_url=video_url,
            caption=post_meta.get("description") or post_meta.get("desc"),
            date=kwdict.get("date") or post_meta.get("date"),
            post_url=post_meta.get("post_url"),
            filename=filename,
            extension=extension,
        )
        items.append(item)
    
    # Special handling for TikTok image posts (imagePost structure)
    if not items and "imagePost" in post_meta:
        images = post_meta["imagePost"].get("images", [])
        for idx, img in enumerate(images, 1):
            url_list = img.get("imageURL", {}).get("urlList", [])
            if url_list:
                items.append(GalleryItem(
                    index=idx,
                    media_id=f"{post_meta.get('id', '')}_img{idx}",
                    url=url_list[0],
                    display_url=url_list[0],
                    width=img.get("imageWidth", 0),
                    height=img.get("imageHeight", 0),
                    width_original=img.get("imageWidth", 0),
                    height_original=img.get("imageHeight", 0),
                    is_video=False,
                    caption=post_meta.get("description") or post_meta.get("desc"),
                    date=post_meta.get("date"),
                    post_url=post_meta.get("post_url"),
                ))
    
    # Special handling for TikTok video posts (video in post_meta)
    if not items and post_meta.get("video"):
        video = post_meta["video"]
        play_addr = video.get("playAddr") or video.get("downloadAddr")
        if play_addr:
            items.append(GalleryItem(
                index=1,
                media_id=post_meta.get("id", ""),
                url=play_addr,
                display_url=video.get("cover", play_addr),
                width=video.get("width", 0),
                height=video.get("height", 0),
                width_original=video.get("width", 0),
                height_original=video.get("height", 0),
                is_video=True,
                video_url=play_addr,
                caption=post_meta.get("description") or post_meta.get("desc"),
                date=post_meta.get("date"),
                post_url=post_meta.get("post_url"),
            ))
    
    return items


def resolve_gallery(raw_url: str) -> GalleryInfo:
    """
    Resolve a URL to gallery info using gallery-dl.
    Supports Instagram posts/carousels, TikTok photo posts, Twitter images, etc.
    """
    url = normalize_url(raw_url)
    
    # Find the appropriate gallery-dl extractor
    extractor_cls = find(url)
    if not extractor_cls:
        raise UrlError("This website is not supported for gallery extraction.")
    
    # Use our custom metadata collector job
    collector = _MetadataCollector(url)
    collector.run()
    
    if not collector.collected_items and not collector.post_metadata:
        raise UrlError("Could not extract gallery information.")
    
    post_meta = collector.post_metadata
    items = _extract_gallery_items(collector)
    
    if not items:
        raise UrlError("No media items found in this post.")
    
    # Get author info
    author = post_meta.get("author", {})
    username = post_meta.get("username") or post_meta.get("user") or author.get("uniqueId") or ""
    fullname = post_meta.get("fullname") or author.get("nickname") or ""
    
    platform = extractor_cls.category.capitalize()
    if extractor_cls.category == "instagram":
        platform = "Instagram"
    elif extractor_cls.category == "tiktok":
        platform = "TikTok"
    elif extractor_cls.category == "twitter":
        platform = "Twitter/X"
    elif extractor_cls.category == "reddit":
        platform = "Reddit"
    elif extractor_cls.category == "pinterest":
        platform = "Pinterest"
    elif extractor_cls.category == "facebook":
        platform = "Facebook"
    
    return GalleryInfo(
        post_id=post_meta.get("post_id", post_meta.get("id", "")),
        shortcode=post_meta.get("post_shortcode", post_meta.get("code", post_meta.get("id", ""))),
        post_url=post_meta.get("post_url") or url,
        type=post_meta.get("type", post_meta.get("post_type", "post")),
        title=post_meta.get("title") or (post_meta.get("description") or "")[:100] or f"Post by {username or 'unknown'}",
        username=username,
        fullname=fullname,
        description=post_meta.get("description", post_meta.get("desc", "")),
        date=post_meta.get("date"),
        likes=post_meta.get("likes", post_meta.get("stats", {}).get("diggCount", 0)),
        items=items,
        platform=platform,
    )


def download_gallery(
    gallery: GalleryInfo,
    workdir: Path,
    progress: Optional[Callable[[dict], None]] = None,
    selected_indices: Optional[list[int]] = None,
) -> list[Path]:
    """
    Download all items in a gallery.
    Returns list of downloaded file paths.
    """
    workdir.mkdir(parents=True, exist_ok=True)
    downloaded = []

    items_to_download = gallery.items
    if selected_indices:
        items_to_download = [gallery.items[i - 1] for i in selected_indices if 1 <= i <= len(gallery.items)]

    total = len(items_to_download)
    for idx, item in enumerate(items_to_download):
        if progress:
            progress({
                "stage": "downloading",
                "pct": round((idx / total) * 100, 1) if total > 0 else 100,
                "current": idx + 1,
                "total": total,
                "item": item.media_id,
            })

        stem = workdir / Path(item.filename or f"{gallery.shortcode}_{item.index:02d}").name
        try:
            filepath = media.fetch_to_file(
                (item.video_url or item.url) if item.is_video else item.url,
                stem,
                default_ext=".mp4" if item.is_video else ".jpg",
            )
            downloaded.append(filepath)
        except Exception as exc:
            print(f"Failed to download {item.url}: {exc}")
            continue
    
    if progress:
        progress({"stage": "done", "pct": 100.0})
    
    return downloaded


def is_gallery_url(raw_url: str) -> bool:
    """Check if a URL is supported by gallery-dl."""
    url = normalize_url(raw_url, expand=False)
    try:
        extractor_cls = find(url)
        if not extractor_cls:
            return False
        gallery_categories = {
            "instagram", "tiktok", "twitter", "reddit", 
            "pinterest", "facebook", "tumblr", "flickr"
        }
        return extractor_cls.category in gallery_categories
    except Exception:
        return False


def is_photo_post(raw_url: str) -> bool:
    """
    Check if a URL is a photo-only post (no video).
    This helps decide between yt-dlp (video) and gallery-dl (photos).
    """
    url = normalize_url(raw_url, expand=False)
    try:
        extractor_cls = find(url)
        if not extractor_cls:
            return False
        
        # Quick check based on URL patterns
        if extractor_cls.category == "tiktok":
            # TikTok photo posts have /photo/ in URL
            if "/photo/" in url:
                return True
        
        if extractor_cls.category == "instagram":
            # Instagram posts (not reels) are often carousels with photos
            if extractor_cls.subcategory == "post":
                return True
            # Reels are videos - use yt-dlp
            if extractor_cls.subcategory == "reel":
                return False
        
        return False
    except Exception:
        return False