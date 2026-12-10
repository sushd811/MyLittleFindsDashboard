"""Build a public dashboard feed from the three brand sources."""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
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


class SourceNeedsAuthorization(ValueError):
    """The scheduled runner needs access from the source account owner."""


def instagram(read):
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not token:
        raise SourceNeedsAuthorization("Instagram refresh needs authorization from the account owner.")
    fields = "username,followers_count,follows_count,media_count"
    url = f"https://graph.instagram.com/v27.0/me?fields={fields}"
    try:
        profile = json.loads(read(url, bearer=token))
    except HTTPError as error:
        if error.code in (400, 401, 403):
            raise SourceNeedsAuthorization("Instagram rejected the connection. Check or renew Meta authorization.") from None
        raise
    if not isinstance(profile, dict) or str(profile.get("username", "")).lower() != HANDLE:
        raise ValueError("Instagram did not identify the configured profile")
    counts = [profile.get(field) for field in ("followers_count", "follows_count", "media_count")]
    if any(type(count) is not int or count < 0 for count in counts):
        raise ValueError("Instagram did not supply valid public profile counts")
    followers, following, posts = counts
    return [{
        "id": "instagram-profile", "kind": "Profile", "title": "Instagram profile",
        "url": URLS["Instagram"],
        "summary": f"{posts:,} {'post' if posts == 1 else 'posts'} · {followers:,} followers · {following:,} following",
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


def linktree():
    raise SourceNeedsAuthorization("Linktree refresh needs an authorized connection. The last verified listings are shown.")


def retrieve(url, *, bearer=None):
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en-US,en;q=0.8"})
    if bearer:
        req.add_unredirected_header("Authorization", f"Bearer {bearer}")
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
        ("Instagram", lambda: instagram(read)),
        ("YouTube", lambda: youtube(read(f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL}"))),
        ("Linktree", linktree),
    )
    failed = False
    for source, get_records in checks:
        status = state["sources"].setdefault(source, {"url": URLS[source], "lastSuccess": None})
        status["lastAttempt"] = now
        try:
            found = {item["id"]: item for item in get_records()}
        except SourceNeedsAuthorization as error:
            status["error"] = str(error)
            print(f"{source}: {error}", file=sys.stderr)
            failed = True
            continue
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
