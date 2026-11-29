import html
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UPDATE_CONTENT_API = "https://gavang1.org/wp-json/ba/v1/update-content"
MATCH_DETAILS_API = "https://seo.alpro-api-service.com/v1/match-details"
LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/live-data"
BB_LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/bb-live-data"

OUTPUT_M3U = "playlist.m3u"
GROUP_TITLE = "Gà Vàng 24H"
REFERER_URL = "https://gavang1.org/"
ORIGIN_URL = "https://gavang1.org"
VN_TZ = timezone(timedelta(hours=7))


def fetch_text(url):
    if not url:
        return ""
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                "Referer": REFERER_URL,
                "Origin": ORIGIN_URL,
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return ""


def clean_text(raw):
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    return re.sub(r"\s+", " ", text).strip()


def normalize_url(url):
    if not url:
        return ""
    u = html.unescape(url.strip()).replace("\\/", "/")
    if u.startswith("data:image/"):
        return ""
    if u.startswith("//"):
        return "https:" + u
    return u


def format_vn_time(ts_val=None, fallback_time_text=""):
    if ts_val:
        try:
            ts = int(float(ts_val))
            if ts > 10**11:
                ts //= 1000
            if ts > 10**8:
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(VN_TZ).strftime("%H:%M %d/%m")
        except Exception:
            pass

    if fallback_time_text:
        m = re.search(r"(\d{1,2}:\d{2})\s*[•·\-|]?\s*(\d{1,2}/\d{1,2})", fallback_time_text)
        if m:
            hh, mm = m.group(1).split(":")
            return f"{int(hh):02d}:{int(mm):02d} {m.group(2)}"

    return datetime.now(VN_TZ).strftime("%H:%M %d/%m")


def fetch_match_details(match_id):
    if not match_id:
        return {}
    raw = fetch_text(f"{MATCH_DETAILS_API}?uuid={urllib.parse.quote(match_id)}&lang=en")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def fetch_live_status_map():
    status_map = {}
    for api_url in (LIVE_DATA_API, BB_LIVE_DATA_API):
        raw = fetch_text(api_url)
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        rows = data.get("live_data") if isinstance(data, dict) else []
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            mid = str(row.get("match_id") or "").strip()
            if mid:
                status_map[mid] = str(row.get("status_name") or row.get("status") or "").strip().upper()
    return status_map


def extract_streams_from_embed_str(embed_str):
    found = []
    if not embed_str:
        return found
    unescaped = html.unescape(embed_str).replace("\\/", "/")
    parsed = urllib.parse.urlparse(unescaped)
    qs = urllib.parse.parse_qs(parsed.query)
    if qs.get("hls"):
        u = normalize_url(qs["hls"][0])
        if u:
            found.append(("hls", u))
    if qs.get("flv"):
        u = normalize_url(qs["flv"][0])
        if u:
            found.append(("flv", u))
    return found


def parse_streams_from_page_html(page_html, link_index=1):
    results = []
    if not page_html:
        return results

    cards = re.findall(
        r'<div\b[^>]*class=["\'][^"\']*commentator-card[^"\']*["\'][^>]*>.*?</div>',
        page_html,
        re.S | re.I,
    )
    for card in cards:
        m_name = re.search(r'data-stream-name=["\']([^"\']+)["\']', card, re.I)
        if m_name:
            caster = html.unescape(m_name.group(1)).strip()
        else:
            m_span = re.search(
                r'<span\b[^>]*class=["\'][^"\']*text-white[^"\']*["\'][^>]*>(.*?)</span>',
                card,
                re.S | re.I,
            )
            caster = clean_text(m_span.group(1)) if m_span else ""

        if not caster or "_BA_" in caster or "{{" in caster:
            caster = f"Link {link_index}"

        m_embed = re.search(r'data-embed=["\']([^"\']+)["\']', card, re.I)
        if m_embed:
            for stype, surl in extract_streams_from_embed_str(m_embed.group(1)):
                results.append((caster, stype, surl))

    if results:
        return results

    # Dự phòng: tìm trực tiếp hls=/flv= hoặc link .m3u8/.flv trong HTML trang /link/
    for m_q in re.finditer(r"(?:[?&]|%3F|%26)(hls|flv)=([^&\"'<>\\]+)", page_html, re.I):
        stype = m_q.group(1).lower()
        surl = normalize_url(urllib.parse.unquote(m_q.group(2)))
        if surl:
            results.append((f"Link {link_index}", stype, surl))

    if results:
        return results

    for m_m3u8 in re.finditer(r'https?://[^\s"\'<>\\]+\.m3u8(?:\?[^\s"\'<>\\]*)?', page_html, re.I):
        results.append((f"Link {link_index}", "hls", normalize_url(m_m3u8.group(0))))
    for m_flv in re.finditer(r'https?://[^\s"\'<>\\]+\.flv(?:\?[^\s"\'<>\\]*)?', page_html, re.I):
        results.append((f"Link {link_index}", "flv", normalize_url(m_flv.group(0))))

    return results


def collect_match_streams(match_url):
    streams = []
    if not match_url:
        return streams

    base_url = match_url.rstrip("/")
    match_html = fetch_text(base_url + "/")

    # Lấy các link .../link/2/, .../link/3/... từ trang trận
    link_urls = []
    for m_lnk in re.findall(r'href=["\']([^"\']+/link/\d+/?)["\']', match_html or "", re.I):
        full_u = normalize_url(m_lnk)
        if full_u and full_u not in link_urls:
            link_urls.append(full_u)

    if not link_urls and base_url:
        for i in range(1, 7):
            link_urls.append(f"{base_url}/link/{i}/")

    seen_pairs = set()
    for idx, lurl in enumerate(link_urls, start=1):
        lhtml = fetch_text(lurl)
        if not lhtml:
            continue
        for caster, stype, surl in parse_streams_from_page_html(lhtml, link_index=idx):
            key = (caster, stype, surl)
            if key not in seen_pairs:
                seen_pairs.add(key)
                streams.append((caster, stype, surl))

    return streams


def parse_matches_from_html(html_content, status_map):
    matches = []
    if not html_content:
        return matches

    card_starts = [m.start() for m in re.finditer(r"<div\b[^>]*\bmatch-card\b[^>]*>", html_content)]
    if not card_starts:
        return matches

    blocks = []
    for i, start in enumerate(card_starts):
        end = card_starts[i + 1] if i + 1 < len(card_starts) else len(html_content)
        blocks.append(html_content[start:end])

    for block in blocks:
        m_id = re.search(r'data-match-id=["\']([^"\']+)["\']', block)
        if not m_id:
            continue
        match_id = m_id.group(1).strip()

        status = status_map.get(match_id, "")
        if status in {"FT", "FINISHED", "ENDED", "CANC", "CANCELLED"}:
            continue

        m_href = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\']', block, re.I)
        match_url = normalize_url(m_href.group(1)) if m_href else ""

        m_ts = re.search(r'data-match-time=["\']([^"\']*)["\']', block)
        ts_val = m_ts.group(1).strip() if m_ts else ""

        m_time_box = re.search(r'class=["\'][^"\']*bals-match-time[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        time_box_text = clean_text(m_time_box.group(1)) if m_time_box else ""

        home = ""
        away = ""
        m_home = re.search(r'class=["\'][^"\']*bals-home-team-name[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        m_away = re.search(r'class=["\'][^"\']*bals-away-team-name[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        if m_home:
            home = clean_text(m_home.group(1))
        if m_away:
            away = clean_text(m_away.group(1))

        if not home or not away:
            m_title = re.search(r'data-title=["\']([^"\']+)["\']', block)
            if m_title:
                title_clean = html.unescape(m_title.group(1)).replace("\\/", "/")
                title_clean = re.split(r"\s+luc\s+\d{1,2}:\d{2}", title_clean, flags=re.I)[0]
                parts = re.split(r"\s+vs\s+|\s+-\s+", title_clean, flags=re.I)
                if len(parts) >= 2:
                    home = home or parts[0].strip()
                    away = away or parts[1].strip()

        home = home or "Đội Nhà"
        away = away or "Đội Khách"

        logo = ""
        imgs = re.findall(r"<img\b[^>]*>", block, re.I)
        for img_tag in imgs:
            if "competition/" in img_tag.lower() or 'alt="League"' in img_tag:
                continue
            m_dsrc = re.search(r'data-src=["\']([^"\']+)["\']', img_tag, re.I)
            m_src = re.search(r'\bsrc=["\']([^"\']+)["\']', img_tag, re.I)
            candidate = normalize_url(m_dsrc.group(1) if m_dsrc else (m_src.group(1) if m_src else ""))
            if candidate and ("/team/" in candidate or candidate.startswith("http")):
                logo = candidate
                break

        is_live = status in {"1H", "2H", "HT", "ET", "PEN", "LIVE", "IN_PLAY", "PLAYING", "PS"} or bool(
            re.search(r"bg-gradient-red|LIVE|phút|\d+'", block, re.I)
        )
        status_icon = "🟢" if is_live else "🔴"

        matches.append({
            "match_id": match_id,
            "match_url": match_url,
            "home": home,
            "away": away,
            "logo": logo,
            "ts_val": ts_val,
            "time_box_text": time_box_text,
            "status_icon": status_icon,
        })

    return matches


def generate_m3u():
    raw_content = fetch_text(UPDATE_CONTENT_API)
    if not raw_content:
        print("Không lấy được dữ liệu từ update-content.")
        return

    try:
        payload = json.loads(raw_content)
        live_html = payload.get("live_content", "") if isinstance(payload, dict) else raw_content
    except Exception:
        live_html = raw_content

    status_map = fetch_live_status_map()
    matches = parse_matches_from_html(live_html, status_map)

    seen_ids = set()
    unique_matches = []
    for m in matches:
        if m["match_id"] not in seen_ids:
            seen_ids.add(m["match_id"])
            unique_matches.append(m)

    m3u_lines = ["#EXTM3U", ""]
    total_channels = 0
    matches_with_streams = 0

    for m in unique_matches:
        mid = m["match_id"]
        details = fetch_match_details(mid)
        detail_ts = details.get("match_time") or details.get("kick_off_timestamp") or m["ts_val"]
        time_str = format_vn_time(detail_ts, m["time_box_text"])

        streams = collect_match_streams(m["match_url"])
        if not streams:
            continue

        matches_with_streams += 1
        for caster, stype, surl in streams:
            title = f'{m["status_icon"]} {time_str} {m["home"]} vs {m["away"]} [{caster}] ({stype})'
            extinf = f'#EXTINF:-1 tvg-logo="{m["logo"]}" group-title="{GROUP_TITLE}",{title}'
            m3u_lines.append(extinf)
            m3u_lines.append(f"#EXTVLCOPT:http-referrer={REFERER_URL}")
            m3u_lines.append(f"#EXTVLCOPT:http-origin={ORIGIN_URL}")
            m3u_lines.append(surl)
            m3u_lines.append("")
            total_channels += 1

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {matches_with_streams}/{len(unique_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}!")


if __name__ == "__main__":
    generate_m3u()
    
