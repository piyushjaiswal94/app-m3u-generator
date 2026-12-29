"""Research public-domain Wikimedia logos for built-in playlists.

Only exact channel title/redirect matches, with Wikidata country confirmation,
are accepted. Requests contain public channel names only. No video is downloaded.
"""
import datetime
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from build_logo_index import ROOT, PLAYLISTS, PROVIDERS, REGIONS, channel_key, extinf_name

COUNTRY_ITEMS = {
    "US":"Q30", "GB":"Q145", "CA":"Q16", "IN":"Q668", "DE":"Q183",
    "FR":"Q142", "IT":"Q38", "ES":"Q29", "KR":"Q884", "AT":"Q40",
    "CH":"Q39", "BR":"Q155", "MX":"Q96", "AR":"Q414", "CL":"Q298",
    "DK":"Q35", "NO":"Q20", "SE":"Q34", "AU":"Q408", "NZ":"Q664", "JP":"Q17",
    "AE":"Q878", "BE":"Q31", "EG":"Q79", "FI":"Q33", "IE":"Q27",
    "LU":"Q32", "NL":"Q55", "PH":"Q928", "PT":"Q45", "SA":"Q851",
    "SG":"Q334", "TH":"Q869",
}
CODES = set(COUNTRY_ITEMS)
CACHE = ROOT / "wiki_logo_matches.json"
UA = "GloriaIesuStudioLogoIndex/1.0 (https://github.com/piyushjaiswal94/app-m3u-generator)"


def query(host, params):
    params = dict(params, action="query", format="json")
    url = "https://" + host + "/w/api.php?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as response:
                data = json.load(response)
            if "error" in data:
                raise ValueError(data["error"].get("code", "API error"))
            time.sleep(0.6)
            return data
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def collect(existing):
    found = set()
    for path in sorted(PLAYLISTS.glob("*.m3u")):
        provider, _, region = path.stem.rpartition("_")
        if provider not in PROVIDERS:
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("#EXTINF") or re.search(r'tvg-logo="[^"]+"', line):
                continue
            country = region.upper() if region.upper() in CODES else None
            if country is None and region == "all":
                group = re.search(r'group-title="([^"]*)"', line)
                country = REGIONS.get(group.group(1).lower()) if group else None
            name = extinf_name(line)
            key = (country or "") + ":" + channel_key(name)
            if country and len(name) >= 4 and key not in existing:
                found.add((country, name, key))
    return sorted(found)


def main():
    existing = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    pending = collect(existing)
    # Spread requests over days and keep the daily workflow bounded.
    if not pending:
        print("No unmatched regional channel names")
        return
    offset = (datetime.date.today().toordinal() * 100) % len(pending)
    batch = (pending + pending)[offset:offset + min(100, len(pending))]
    candidates = []
    for start in range(0, len(batch), 20):
        group = batch[start:start + 20]
        titles = [name for _, name, _ in group]
        q = query("en.wikipedia.org", dict(titles="|".join(titles), redirects=1,
            prop="images|description|pageprops", imlimit=500))["query"]
        redirects = {x["from"]: x["to"] for kind in ("normalized", "redirects") for x in q.get(kind, [])}
        pages = {p["title"]: p for p in q["pages"].values()}
        for country, name, key in group:
            title = name
            for _ in range(8):
                if title not in redirects:
                    break
                title = redirects[title]
            page = pages.get(title, {})
            description = page.get("description", "").lower()
            entity = page.get("pageprops", {}).get("wikibase_item")
            if not entity or not any(x in description for x in ("television station", "television channel", "tv station", "television network")):
                continue
            files = [i["title"] for i in page.get("images", []) if "logo" in i["title"].lower()
                and (channel_key(title) in channel_key(i["title"]) or channel_key(name) in channel_key(i["title"]))]
            if files:
                files.sort(key=lambda f: (channel_key(name) not in channel_key(f), not f.lower().endswith(".svg"), f))
                candidates.append((country, name, key, entity, files[0]))
    if not candidates:
        print("No confirmed station logo candidates")
        return
    countries = {}
    entities = sorted({x[3] for x in candidates})
    for start in range(0, len(entities), 40):
        ids = entities[start:start + 40]
        url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(dict(
            action="wbgetentities", ids="|".join(ids), props="claims", format="json"))
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=30) as response:
            data = json.load(response)
        time.sleep(0.6)
        for entity, record in data["entities"].items():
            values = set()
            for claim in record.get("claims", {}).get("P17", []):
                value = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
                if isinstance(value, dict) and value.get("id"):
                    values.add(value["id"])
            countries[entity] = values
    confirmed = [x for x in candidates if COUNTRY_ITEMS[x[0]] in countries.get(x[3], set())]
    files = sorted({x[4] for x in confirmed})
    metadata = {}
    for start in range(0, len(files), 20):
        pages = query("en.wikipedia.org", dict(titles="|".join(files[start:start + 20]),
            prop="imageinfo", iiprop="url|size|extmetadata", iiurlwidth=256))["query"]["pages"].values()
        for page in pages:
            info = page.get("imageinfo", [{}])[0]
            license_name = info.get("extmetadata", {}).get("LicenseShortName", {}).get("value")
            if page.get("imagerepository") != "shared" or license_name != "Public domain":
                continue
            url = info.get("url") if info.get("size", 9999999) <= 200000 else info.get("thumburl")
            if url and url.startswith("https://"):
                metadata[page["title"]] = dict(url=url.split("?")[0], source=info.get("descriptionurl"), license=license_name)
    count = 0
    for country, name, key, entity, file in confirmed:
        if file in metadata:
            existing[key] = dict(metadata[file], name=name, country=country, wikidata=entity)
            count += 1
    if count:
        temp = CACHE.with_suffix(".tmp")
        temp.write_text(json.dumps(existing, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        temp.replace(CACHE)
    print("Researched", len(batch), "names; added", count, "confirmed logos")


if __name__ == "__main__":
    main()
