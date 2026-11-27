"""Small web-search tool with bounded results and no additional API key."""

import html
import re
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

import requests


class SearchError(Exception):
    pass


def valid_web_url(url):
    if not isinstance(url, str) or len(url) > 4096 or any(c.isspace() for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return parsed.scheme in {"https", "http"} and bool(parsed.hostname) and not parsed.username and not parsed.password
    except ValueError:
        return False


def clean_text(value, limit):
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", value or "")).split())[:limit]


def web_search(query):
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 400:
        raise SearchError("Use a search query between 1 and 400 characters.")
    query = query.strip()
    try:
        with requests.get(
            "https://www.bing.com/search",
            params={"q": query, "format": "rss"},
            timeout=(5, 10), stream=True,
        ) as response:
            response.raise_for_status()
            chunks = []
            size = 0
            for chunk in response.iter_content(chunk_size=16384):
                size += len(chunk)
                if size > 1024 * 1024:
                    raise SearchError("Search returned an oversized response. Try a more specific query.")
                chunks.append(chunk)
        root = ET.fromstring(b"".join(chunks))
    except requests.Timeout:
        raise SearchError("Web search timed out. Please try again.") from None
    except (requests.RequestException, ET.ParseError):
        raise SearchError("Web search is unavailable. Please try again later.") from None

    results = []
    seen = set()
    for item in root.findall("./channel/item"):
        url = (item.findtext("link") or "").strip()
        if not valid_web_url(url) or url in seen:
            continue
        seen.add(url)
        results.append({
            "title": clean_text(item.findtext("title"), 180) or urlsplit(url).hostname,
            "url": url,
            "snippet": clean_text(item.findtext("description"), 900),
        })
        if len(results) == 5:
            break
    if not results:
        raise SearchError("No web results were found. Try a different search query.")
    return results
