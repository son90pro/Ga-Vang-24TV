import html
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

UPDATE_CONTENT_API = "https://gavang1.org/wp-json/ba/v1/update-content"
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
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as e:
        print(f"Lỗi tải {url}: {e}")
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


def format_vn_time(ts_str, fallback_time_text=""):
    if ts_str:
        try:
            ts = int(float(ts_str))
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
        time_str = format_vn_time(ts_val, time_box_text)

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
            "time": time_str,
            "status_icon": status_icon,
        })

    return matches


def extract_streams_from_embed(embed_url):
    streams = []
    if not embed_url:
        return streams
    unescaped = html.unescape(embed_url).replace("\\/", "/")
    parsed = urllib.parse.urlparse(unescaped)
    qs = urllib.parse.parse_qs(parsed.query)
    if qs.get("hls"):
        u = normalize_url(qs["hls"][0])
        if u:
            streams.append(("hls", u))
    if qs.get("flv"):
        u = normalize_url(qs["flv"][0])
        if u:
            streams.append(("flv", u))
    return streams


def collect_match_streams_playwright(page, match_url):
    streams = []
    if not match_url:
        return streams

    seen_media = set()

    def handle_response(resp):
        url = resp.url
        if ".m3u8" in url or ".flv" in url:
            clean_u = normalize_url(url)
            if clean_u and clean_u not in seen_media:
                seen_media.add(clean_u)
                stype = "hls" if ".m3u8" in clean_u.lower() else "flv"
                streams.append(("BLV", stype, clean_u))

    page.on("response", handle_response)

    try:
        page.goto(match_url, wait_until="domcontentloaded", timeout=25000)
        try:
            page.wait_for_selector(".commentator-card", timeout=8000)
        except Exception:
            pass
        page.wait_for_timeout(1500)

        cards = page.locator(".commentator-card")
        count = cards.count()
        extracted_cards = []

        for i in range(count):
            card = cards.nth(i)
            caster = (card.get_attribute("data-stream-name") or "").strip()
            if not caster or "_BA_" in caster or "{{" in caster:
                txt = (card.inner_text() or "").strip()
                caster = txt.splitlines()[0].strip() if txt else f"BLV {i + 1}"
            if not caster or "_BA_" in caster:
                caster = f"BLV {i + 1}"

            embed_val = (card.get_attribute("data-embed") or "").strip()
            topic_id = (card.get_attribute("data-topic-id") or "").strip()

            found_here = extract_streams_from_embed(embed_val)
            if not found_here and "_" in topic_id:
                stream_id = topic_id.split("_", 1)[1].strip()
                if stream_id:
                    found_here = [
                        ("hls", f"https://playback.livetl005.com/live/{stream_id}.m3u8"),
                        ("flv", f"https://playback.livetl005.com/live/{stream_id}.flv"),
                    ]

            for stype, surl in found_here:
                key = (caster, stype, surl)
                if key not in seen_media:
                    seen_media.add(key)
                    extracted_cards.append((caster, stype, surl))

        if extracted_cards:
            return extracted_cards

    except Exception as e:
        print(f"Lỗi mở trận {match_url}: {e}")
    finally:
        page.remove_listener("response", handle_response)

    return streams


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

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            extra_http_headers={"Referer": REFERER_URL, "Origin": ORIGIN_URL},
        )
        page = context.new_page()

        for m in unique_matches:
            streams = collect_match_streams_playwright(page, m["match_url"])
            if not streams:
                continue

            matches_with_streams += 1
            for caster, stype, surl in streams:
                title = f'{m["status_icon"]} {m["time"]} {m["home"]} vs {m["away"]} [{caster}] ({stype})'
                extinf = f'#EXTINF:-1 tvg-logo="{m["logo"]}" group-title="{GROUP_TITLE}",{title}'
                m3u_lines.append(extinf)
                m3u_lines.append(f"#EXTVLCOPT:http-referrer={REFERER_URL}")
                m3u_lines.append(f"#EXTVLCOPT:http-origin={ORIGIN_URL}")
                m3u_lines.append(surl)
                m3u_lines.append("")
                total_channels += 1

        browser.close()

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {matches_with_streams}/{len(unique_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}!")


if __name__ == "__main__":
    generate_m3u()
    
