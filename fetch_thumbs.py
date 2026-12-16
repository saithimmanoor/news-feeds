#!/usr/bin/env python3
"""Make small thumbnails for the stories in headlines.json and write them to thumbs.json.

The News Desk page can only show images embedded in the page itself (data: URIs),
and the morning refresh cannot download images from news sites. So this step,
which runs on GitHub's runners with normal internet access, does the downloading
and shrinking, and the refresh copies the few thumbnails it needs from thumbs.json.

Image source per story: the image the feed gave ("image" in headlines.json); if none,
the article page's og:image / twitter:image, within a time budget.
A story whose image fails is simply left out. Needs Pillow.
"""
import base64, html, io, json, re, sys, time, datetime as dt
import urllib.parse, urllib.request
from PIL import Image

UA = "Mozilla/5.0 (compatible; PersonalNewsDesk/1.0; personal RSS reader)"
W, H = 240, 160            # 3:2, shown at about 120x80 CSS px (sharp on 2x screens)
QUALITY = 55
MAX_IMAGE_BYTES = 6_000_000
MAX_PAGE_BYTES = 400_000
OG_BUDGET_SECONDS = 240    # total time allowed for article-page lookups
TIMEOUT = 10

OG_RE = re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image(?::secure_url)?|twitter:image(?::src)?)["\'][^>]*>', re.I)
CONTENT_RE = re.compile(r'content=["\']([^"\']+)["\']', re.I)


def get(url, limit, accept):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read(limit + 1)


def og_image(page_url):
    data = get(page_url, MAX_PAGE_BYTES, "text/html,*/*").decode('utf-8', 'replace')
    for tag in OG_RE.findall(data):
        m = CONTENT_RE.search(tag)
        if m:
            url = urllib.parse.urljoin(page_url, html.unescape(m.group(1).strip()))
            if url.startswith('http'):
                return url
    return ''


def thumb(img_url):
    data = get(img_url, MAX_IMAGE_BYTES, "image/webp,image/jpeg,image/png,image/*")
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("image too large")
    im = Image.open(io.BytesIO(data))
    im.draft('RGB', (W * 2, H * 2))          # fast JPEG downscale on decode
    im = im.convert('RGB')
    w, h = im.size
    if w < 100 or h < 60:
        raise ValueError(f"image too small ({w}x{h})")
    # centre-crop to 3:2, then shrink
    if w / h > W / H:
        nw = int(h * W / H); box = ((w - nw) // 2, 0, (w - nw) // 2 + nw, h)
    else:
        nh = int(w * H / W); box = (0, (h - nh) // 4, w, (h - nh) // 4 + nh)  # keep the upper part (faces, headlines)
    im = im.crop(box).resize((W, H), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, 'WEBP', quality=QUALITY, method=6)
    return "data:image/webp;base64," + base64.b64encode(out.getvalue()).decode('ascii')


def main(in_path, out_path):
    src = json.load(open(in_path, encoding='utf-8'))
    thumbs, stats = {}, {"items": 0, "feed_image": 0, "og_image": 0, "no_image": 0, "failed": 0}
    og_spent = 0.0
    for it in src.get('items', []):
        url = it.get('url', '')
        if not url.startswith('http') or url in thumbs:
            continue
        stats["items"] += 1
        img = it.get('image', '')
        how = "feed_image"
        if not img and og_spent < OG_BUDGET_SECONDS:
            t0 = time.monotonic()
            try:
                img = og_image(url)
            except Exception:
                img = ''
            og_spent += time.monotonic() - t0
            how = "og_image"
        if not img:
            stats["no_image"] += 1
            continue
        try:
            thumbs[url] = thumb(img)
            stats[how] += 1
        except Exception:
            stats["failed"] += 1
    now = dt.datetime.now(dt.timezone.utc)
    json.dump({"generated_utc": now.isoformat(timespec='seconds'),
               "headlines_generated_utc": src.get('generated_utc', ''),
               "size": [W, H], "stats": stats, "thumbs": thumbs},
              open(out_path, 'w', encoding='utf-8'), separators=(',', ':'))
    print(f"{len(thumbs)} thumbnails for {stats['items']} stories: {stats}")


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'headlines.json',
         sys.argv[2] if len(sys.argv) > 2 else 'thumbs.json')
