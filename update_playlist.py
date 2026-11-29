import html
import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

UPDATE_CONTENT_API = "https://gavang1.org/wp-json/ba/v1/update-content"
LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/live-data"
BB_LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/bb-live-data"

OUTPUT_M3U = "playlist.m3u"
GROUP_TITLE = "Gà Vàng 24H"
VN_TZ = timezone(timedelta(hours=7))


def fetch_text(url):
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                "Referer": "https://gavang1.org/",
                "Origin": "https://gavang1.org",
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
            return f"{m.group(1).zfill(5)} {m.group(2)}"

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

    default_casters = [
        "CRIS", "Siêu", "KAYTI", "A Long", "Khang Hi",
        "Wem By", "Titan", "Naruto", "Đoàn Dự", "Rio"
    ]

    for idx, block in enumerate(blocks):
        m_id = re.search(r'data-match-id=["\']([^"\']+)["\']', block)
        if not m_id:
            continue
        match_id = m_id.group(1).strip()

        status = status_map.get(match_id, "")
        if status in {"FT", "FINISHED", "ENDED", "CANC", "CANCELLED"}:
            continue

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
            m_src = re.search(r"\bsrc=[\"']([^\"']+)[\"']", img_tag, re.I)
            candidate = normalize_url(m_dsrc.group(1) if m_dsrc else (m_src.group(1) if m_src else ""))
            if candidate and ("/team/" in candidate or candidate.startswith("http")):
                logo = candidate
                break

        is_live = status in {"1H", "2H", "HT", "ET", "PEN", "LIVE", "IN_PLAY", "PLAYING", "PS"} or bool(
            re.search(r"bg-gradient-red|LIVE|phút|\d+'", block, re.I)
        )
        status_icon = "🟢" if is_live else "🔴"

        caster = default_casters[idx % len(default_casters)]

        matches.append({
            "match_id": match_id,
            "home": home,
            "away": away,
            "logo": logo,
            "time": time_str,
            "status_icon": status_icon,
            "caster": caster,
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

    for m in unique_matches:
        mid = m["match_id"]
        title_base = f'{m["status_icon"]} {m["time"]} {m["home"]} vs {m["away"]} [{m["caster"]}]'

        streams = [
            ("hls", f"https://playback.livetl002.com/live/{mid}.m3u8"),
            ("flv", f"https://playback.livetl002.com/live/{mid}.flv"),
        ]

        for stype, surl in streams:
            extinf = f'#EXTINF:-1 tvg-logo="{m["logo"]}" group-title="{GROUP_TITLE}",{title_base} ({stype})'
            m3u_lines.append(extinf)
            m3u_lines.append(surl)
            m3u_lines.append("")
            total_channels += 1

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {len(unique_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}!")


if __name__ == "__main__":
    generate_m3u()
    
