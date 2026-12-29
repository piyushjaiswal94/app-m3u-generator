"""Refresh channel-ID logo URLs using online artwork checks. No image files are saved."""
import collections
import concurrent.futures
import hashlib
import io
import json
import re
import time
import urllib.request

from PIL import Image
from build_logo_index import PLAYLISTS, PROVIDERS, channel_key, extinf_name

INDEX = PLAYLISTS / "logo-index"
CACHE = PLAYLISTS / "logo-check-cache.json"
TARGETS = {"plutotv", "plex", "roku", "tubi"}
LOGO_HINT = re.compile(r"logo|infohud|colorlogo", re.I)


def attribute(line, name):
    match = re.search(r'\b' + re.escape(name) + r'="([^"]*)"', line)
    return match.group(1).strip() if match else ""


def inspect_url(url):
    """Return a conservative logo score, or None for unreachable/non-images."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "LiveTV-Logo-Refresh/1.0"})
        with urllib.request.urlopen(req, timeout=8) as response:
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            return None
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 16_000_000:
                return None
            image.thumbnail((128, 128))
            rgba = image.convert("RGBA")
            pixels = list(rgba.getdata())
            visible = [(r, g, b, a) for r, g, b, a in pixels if a >= 64]
            if not visible:
                return None
            transparent = 1 - len(visible) / len(pixels)
            chromatic = sum(max(r, g, b) - min(r, g, b) >= 45 for r, g, b, a in visible) / len(visible)
            white = sum(min(r, g, b) >= 215 for r, g, b, a in visible) / len(visible)
            # Photos and posters rarely have transparency. Avoid replacing a logo
            # with opaque artwork even if the artwork is colorful.
            logo_like = transparent >= .08
            return (logo_like, round(chromatic, 3), round(white, 3), bool(LOGO_HINT.search(url)))
    except Exception:
        return None


def main():
    records = []
    candidates = collections.defaultdict(set)
    for path in sorted(PLAYLISTS.glob("*.m3u")):
        provider = path.stem.split("_")[0]
        if provider not in PROVIDERS:
            continue
        index_path = INDEX / (path.stem + ".json")
        index = json.loads(index_path.read_text()) if index_path.exists() else {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("#EXTINF"):
                continue
            name = channel_key(extinf_name(line))
            cid = attribute(line, "tvg-id").lower()
            logo = attribute(line, "tvg-logo")
            if not name or not cid:
                continue
            records.append((path.stem, provider, name, cid, logo, index))
            # Only exact, distinctive channel names may share artwork.
            for url in (logo, index.get(name, "")):
                if url.startswith("https://"):
                    candidates[name].add(url)

    urls = set()
    for stem, provider, name, cid, logo, index in records:
        if provider not in TARGETS:
            continue
        urls.update(url for url in (logo, index.get(name, ""), *candidates[name])
                    if url.startswith("https://"))
    print("Checking", len(urls), "unique online images", flush=True)
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}
    now = int(time.time())
    def digest(url):
        return hashlib.sha256(url.encode()).hexdigest()
    scores = {}
    pending = []
    for url in sorted(urls):
        item = cache.get(digest(url))
        if item and now - item[0] < (7 * 86400 if item[1] is not None else 86400):
            scores[url] = item[1]
        else:
            pending.append(url)
    print("Checking", len(pending), "uncached images", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        for count, (url, score) in enumerate(zip(pending, pool.map(inspect_url, pending)), 1):
            scores[url] = score
            cache[digest(url)] = [now, score]
            if count % 1000 == 0:
                print("Checked", count, "of", len(pending), flush=True)
    active = {digest(url) for url in urls}
    CACHE.write_text(json.dumps({k: v for k, v in cache.items() if k in active},
                                sort_keys=True, separators=(",", ":")) + "\n")
    updated = 0
    files = {}
    for stem, provider, name, cid, logo, index in records:
        if provider not in TARGETS:
            continue
        current = scores.get(logo)
        # Cross-provider matches require a distinctive exact name. Never use
        # fuzzy matching or select opaque posters as replacement logos.
        options = {index.get(name, "")}
        if len(name) >= 8:
            options.update(candidates[name])
        valid = [(url, scores.get(url)) for url in options if url.startswith("https://")]
        valid = [(url, score) for url, score in valid if score and score[0]]
        if not valid:
            continue
        best_url, best = max(valid, key=lambda item: (item[1][1], item[1][3], -item[1][2], item[0]))
        # Keep valid provider art unless a transparent, more colorful mark
        # provides a meaningful improvement.
        if current and current[0] and best[1] < current[1] + .15:
            continue
        if best_url == logo:
            continue
        if stem not in files:
            path = INDEX / (stem + ".json")
            files[stem] = (path, json.loads(path.read_text()) if path.exists() else {})
        files[stem][1]["id:" + cid] = best_url
        updated += 1
    for path, index in files.values():
        path.write_text(json.dumps(index, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n")
    print("Updated", updated, "channel ID entries in", len(files), "indexes")


if __name__ == "__main__":
    main()
