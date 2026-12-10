"""Build a public dashboard feed from the three brand sources."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

HANDLE = "thelittlefindsbyme"
CHANNEL = "UCMKMaXGnhiBlIHepdCFawMA"
URLS = {
    "Instagram": f"https://www.instagram.com/{HANDLE}/",
    "YouTube": f"https://www.youtube.com/@{HANDLE}",
    "Linktree": f"https://linktr.ee/{HANDLE}",
}
FEED = Path(__file__).with_name("feed.json")


class Metadata(HTMLParser):
    def __init__(self, document):
        super().__init__()
        self.meta = {}
        self.feed(document)

    def handle_starttag(self, tag, attrs):
        if tag == "meta":
            attrs = dict(attrs)
            if attrs.get("property", "").startswith("og:"):
                self.meta[attrs["property"]] = attrs.get("content", "")


def instagram(document):
    meta = Metadata(document).meta
    if urlsplit(meta.get("og:url", "")).path.strip("/") != HANDLE:
        raise ValueError("Profile identity missing")
    counts = re.search(r"([\d,]+) Followers,\s*([\d,]+) Following,\s*([\d,]+) Posts?\b",
                       meta.get("og:description", ""), re.I)
    if not counts:
        raise ValueError("Public profile counts missing")
    followers, following, posts = [int(value.replace(",", "")) for value in counts.groups()]
    return [{
        "id": "instagram-profile", "kind": "Profile", "title": "Instagram profile",
        "url": URLS["Instagram"], "summary": f"{posts:,} {'post' if posts == 1 else 'posts'} · {followers:,} followers · {following:,} following",
    }]


def youtube(document):
    root = ET.fromstring(document)
    atom = "{http://www.w3.org/2005/Atom}"
    yt = "{http://www.youtube.com/xml/schemas/2015}"
    media = "{http://search.yahoo.com/mrss/}"
    if root.tag != atom + "feed" or root.findtext(yt + "channelId") not in (CHANNEL, CHANNEL[2:]):
        raise ValueError("Channel identity missing")
    records = []
    for entry in root.findall(atom + "entry"):
        video_id = entry.findtext(yt + "videoId", "")
        if not re.fullmatch(r"[\w-]{11}", video_id, re.ASCII):
            raise ValueError("Invalid public video ID")
        stats = entry.find(f"{media}group/{media}community/{media}statistics")
        views = stats.get("views", "") if stats is not None else ""
        records.append({
            "id": f"youtube-{video_id}", "kind": "Video",
            "title": entry.findtext(atom + "title") or "YouTube video",
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "published": entry.findtext(atom + "published"),
            "summary": f"{int(views):,} public views" if views.isdecimal() else "Public upload",
        })
    return records


def linktree(document):
    match = re.search(r'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', document, re.S)
    if not match:
        raise ValueError("Public link data missing")
    page = json.loads(match[1])["props"]["pageProps"]
    if page["username"].lower() != HANDLE or any(page.get(key) for key in (
        "hasPagePassword", "hasSensitiveContent", "isPreview", "isDraftSession",
    )):
        raise ValueError("Visible profile identity could not be verified")
    entries = page["links"]
    if not isinstance(entries, list):
        raise ValueError("Unexpected link data")
    records = []
    for entry in entries:
        if entry.get("type") != "CLASSIC" or entry.get("locked") or not entry.get("url"):
            continue
        title = " ".join(entry.get("title", "").split())
        number = re.search(r"\bFind\s*#(\d+)\b", title, re.I)
        if not number or not title:
            continue
        # Use the public list and omit affiliate redirect and tracking identifiers.
        records.append({
            "id": f"find-{int(number[1])}", "kind": "Product", "title": title,
            "url": URLS["Linktree"], "summary": "Listed on Shop My Finds · advertised price",
        })
    return records


def retrieve(url):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.8"})
    for attempt in range(3):
        try:
            with urlopen(req, timeout=20) as response:
                if urlsplit(response.url).hostname != urlsplit(url).hostname:
                    raise ValueError("Unexpected source redirect")
                data = response.read(6_000_001)
            break
        except (URLError, TimeoutError) as error:
            temporary = not isinstance(error, HTTPError) or error.code in (429, 500, 502, 503, 504)
            if attempt == 2 or not temporary:
                raise
            sleep(2 ** attempt)
    if len(data) > 6_000_000:
        raise ValueError("Source response too large")
    return data.decode("utf-8")


def refresh(read=retrieve):
    state = json.loads(FEED.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    events = []
    checks = (
        ("Instagram", URLS["Instagram"], instagram),
        ("YouTube", f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}", youtube),
        ("Linktree", URLS["Linktree"], linktree),
    )
    failed = False
    for source, url, parse in checks:
        status = state["sources"].setdefault(source, {"url": URLS[source], "lastSuccess": None})
        status["lastAttempt"] = now
        try:
            found = {item["id"]: item for item in parse(read(url))}
        except (OSError, ValueError, TypeError, KeyError, ET.ParseError) as error:
            status["error"] = (
                f"Public source returned HTTP {error.code}." if isinstance(error, HTTPError)
                else "Public source unavailable or its response could not be verified."
            )
            detail = str(error) if type(error) is ValueError else status["error"]
            print(f"{source} failed: {detail}", file=sys.stderr)
            failed = True
            continue
        status.update(lastSuccess=now, error=None, count=len(found))
        old = {item["id"]: item for item in state["records"] if item["source"] == source}
        state["records"] = [item for item in state["records"] if item["source"] != source]
        for record_id, item in found.items():
            item["source"] = source
            prior = old.get(record_id)
            changed = prior is None or any(prior.get(field) != value for field, value in item.items())
            item["updated"] = now if changed else prior["updated"]
            state["records"].append(item)
            if changed:
                events.append({"title": item["title"], "source": source, "date": now,
                               "type": "Added" if prior is None else "Updated", "url": item["url"]})
        for record_id, item in old.items():
            # YouTube's feed is a recent window. Retain seen uploads as history.
            if record_id not in found:
                if source == "YouTube":
                    state["records"].append(item)
                else:
                    events.append({"title": item["title"], "source": source, "date": now,
                                   "type": "Removed", "url": item["url"]})
    state["lastAttempt"] = now
    state["lastSuccess"] = state["lastSuccess"] if failed else now
    state["events"] = (events + state["events"])[:60]
    temp = FEED.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(FEED)
    return failed


if __name__ == "__main__":
    sys.exit(1 if refresh() else 0)
