"""Build small, per-playlist logo lookup files from iptv-org metadata.

Only unique exact name/alias matches are included. Indexes cover both missing
and existing playlist logos so clients can recover from broken image URLs.
No image files are stored.
"""
import argparse
import collections
import json
import re
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
PLAYLISTS = ROOT / "playlists"
REGIONS = {
    "united states": "US", "united kingdom": "GB", "canada": "CA",
    "india": "IN", "germany": "DE", "france": "FR", "italy": "IT",
    "spain": "ES", "south korea": "KR", "austria": "AT", "switzerland": "CH",
    "brazil": "BR", "mexico": "MX", "argentina": "AR", "chile": "CL",
    "denmark": "DK", "norway": "NO", "sweden": "SE", "australia": "AU",
    "new zealand": "NZ", "japan": "JP",
    "united arab emirates": "AE", "belgium": "BE", "egypt": "EG", "finland": "FI",
    "ireland": "IE", "luxembourg": "LU", "netherlands": "NL", "philippines": "PH",
    "portugal": "PT", "saudi arabia": "SA", "singapore": "SG", "thailand": "TH",
}
REGION_CODES = set(REGIONS.values())
PROVIDERS = ("samsungtvplus", "plutotv", "plex", "roku", "tubi")


def extinf_name(line):
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == "," and not quoted:
            return line[index + 1:].strip()
    return ""


def normalized(name):
    return " ".join(name.split()).lower()


def channel_key(name):
    return "".join(char for char in normalized(name) if char.isalnum())


def read_data(path, url):
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    with urlopen(url, timeout=60) as response:
        return json.load(response)


def build(channels, logos):
    by_name = collections.defaultdict(set)
    for channel in channels:
        if channel.get("closed") or channel.get("is_nsfw"):
            continue
        for name in [channel["name"], *channel.get("alt_names", [])]:
            if name:
                by_name[channel_key(name)].add((channel["country"], channel["id"]))
    by_id = collections.defaultdict(list)
    for logo in logos:
        if logo.get("in_use") and logo.get("url", "").startswith("https://"):
            by_id[logo["channel"]].append(logo)
    curated_path = ROOT / "samsung_us_commons_logos.json"
    curated = json.loads(curated_path.read_text(encoding="utf-8")) if curated_path.exists() else {}
    curated = {channel_key(name): item["url"] for name, item in curated.items()
               if item.get("license") == "Public domain" and item.get("url", "").startswith("https://")}
    wiki_path = ROOT / "wiki_logo_matches.json"
    wiki = json.loads(wiki_path.read_text(encoding="utf-8")) if wiki_path.exists() else {}
    output = {}
    for path in PLAYLISTS.glob("*.m3u"):
        match = re.fullmatch(r"(" + "|".join(PROVIDERS) + r")_([a-z]+)", path.stem)
        if not match:
            continue
        region = match.group(2).upper()
        entries = {}
        conflicting_ids = set()
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("#EXTINF") or "," not in line:
                continue
            name = channel_key(extinf_name(line))
            id_match = re.search(r'\btvg-id="([^"]+)"', line)
            logo_match = re.search(r'\btvg-logo="([^"]+)"', line)
            channel_id = id_match.group(1).strip().lower() if id_match else ""
            source_logo = logo_match.group(1).strip() if logo_match else ""
            # Channel IDs preserve provider identity when names collide.
            if channel_id and source_logo.startswith("https://") and channel_id not in conflicting_ids:
                id_key = "id:" + channel_id
                if id_key in entries and entries[id_key] != source_logo:
                    entries.pop(id_key)
                    conflicting_ids.add(channel_id)
                else:
                    entries[id_key] = source_logo
            country = region if region in REGION_CODES else None
            group = re.search(r'group-title="([^"]*)"', line)
            if not country and group:
                country = REGIONS.get(normalized(group.group(1)))
            wiki_match = wiki.get((country or "") + ":" + name, {})
            if wiki_match.get("license") == "Public domain" and wiki_match.get("url", "").startswith("https://"):
                entries[name] = wiki_match["url"]
            if match.group(1) == "samsungtvplus" and country == "US" and name in curated:
                entries[name] = curated[name]
            if name in entries:
                continue
            candidates = by_name.get(name, set())
            if country:
                candidates = {item for item in candidates if item[0] == country}
            if len(candidates) != 1:
                continue
            channel_id = next(iter(candidates))[1]
            choices = by_id.get(channel_id, [])
            if not choices:
                continue
            best = min(choices, key=lambda logo: (
                logo.get("format") not in ("PNG", "WebP", "SVG"),
                not (64 <= (logo.get("width") or 0) <= 512),
                abs((logo.get("width") or 0) - 256),
                logo["url"],
            ))
            entries[name] = best["url"]
        output[path.stem] = entries
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--channels")
    parser.add_argument("--logos")
    args = parser.parse_args()
    channels = read_data(args.channels, "https://iptv-org.github.io/api/channels.json")
    logos = read_data(args.logos, "https://iptv-org.github.io/api/logos.json")
    output = build(channels, logos)
    target = PLAYLISTS / "logo-index"
    target.mkdir(exist_ok=True)
    for name, entries in output.items():
        (target / (name + ".json")).write_text(
            json.dumps(entries, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    print("Generated", len(output), "logo indexes")


if __name__ == "__main__":
    main()
