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
GROUP_FOOTBALL = "Gà Vàng 24H - Bóng Đá"
GROUP_BASKETBALL = "Gà Vàng 24H - Bóng Rổ"
REFERER_URL = "https://gavang1.org/"
ORIGIN_URL = "https://gavang1.org"
VN_TZ = timezone(timedelta(hours=7))

# Chỉ lấy luồng "hls" để tránh nhân đôi danh sách; đổi thành ("hls", "flv") nếu muốn lấy cả hai
ALLOWED_PROTOCOLS = ("hls",)

# Từ khóa nhận diện BLV / luồng tiếng Việt
VI_CASTER_HINTS = (
    "cris", "cá mập", "siêu quậy", "kayti", "a long", "khang hi",
    "wem by", "titan", "naruto", "đoàn dự", "rio", "blv", "tiếng việt",
    "việt", "bình luận", "sơn", "hải", "minh", "tuấn", "nam", "huy",
    "quân", "khoa", "đạt", "phong", "linh", "hoàng", "dũng", "thắng"
)
NON_VI_EXACT = {"en", "eng", "english", "vn-en", "clean", "raw", "no caster", "n/a"}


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


def parse_match_datetime_vn(ts_str, fallback_time_text=""):
    """Trả về datetime theo giờ VN (UTC+7) nếu phân tích được."""
    if ts_str:
        try:
            ts = int(float(ts_str))
            if ts > 10**11:
                ts //= 1000
            if ts > 10**8:
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(VN_TZ)
        except Exception:
            pass

    if fallback_time_text:
        m = re.search(r"(\d{1,2}):(\d{2})\s*[•·\-|]?\s*(\d{1,2})/(\d{1,2})", fallback_time_text)
        if m:
            now_vn = datetime.now(VN_TZ)
            hh, mm = int(m.group(1)), int(m.group(2))
            dd, mo = int(m.group(3)), int(m.group(4))
            yy = now_vn.year
            if now_vn.month == 12 and mo == 1:
                yy += 1
            elif now_vn.month == 1 and mo == 12:
                yy -= 1
            try:
                return datetime(yy, mo, dd, hh, mm, tzinfo=VN_TZ)
            except Exception:
                pass

    return None


def is_today_or_tomorrow_vn(dt_vn, is_live):
    """Lấy các trận đang diễn ra hoặc diễn ra trong hôm nay & ngày mai (UTC+7)."""
    if is_live:
        return True
    if not dt_vn:
        return True
    now_vn = datetime.now(VN_TZ)
    start_today = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
    end_tomorrow = start_today + timedelta(days=2)
    return start_today <= dt_vn < end_tomorrow


def is_vietnamese_caster(name):
    n = (name or "").strip().lower()
    if not n or n in NON_VI_EXACT:
        return False
    # Có dấu tiếng Việt hoặc nằm trong danh sách hint / tên BLV tiếng Việt
    if re.search(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", n):
        return True
    return any(h in n for h in VI_CASTER_HINTS)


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
        if status in {"FT", "FINISHED", "ENDED", "CANC", "CANCELLED", "POST"}:
            continue

        # Xác định môn thể thao: bóng rổ vs bóng đá
        m_sport = re.search(r'data-sport=["\']([^"\']+)["\']', block, re.I)
        sport_raw = (m_sport.group(1) if m_sport else "").lower()
        is_basketball = (
            "basket" in sport_raw
            or "bb" in sport_raw
            or bool(re.search(r"basketball|nba|cba|euroleague|bóng rổ", block, re.I))
        )

        # Kiểm tra trận Hot
        m_accent = re.search(r'data-accent=["\']([^"\']+)["\']', block, re.I)
        accent_val = (m_accent.group(1) if m_accent else "").lower()
        is_hot = (
            accent_val in {"hot", "featured"}
            or bool(re.search(r"\bhot\b|nổi bật|featured", block, re.I))
        )

        m_href = re.search(r'<a\b[^>]*href=["\']([^"\']+)["\']', block, re.I)
        match_url = normalize_url(m_href.group(1)) if m_href else ""

        m_ts = re.search(r'data-match-time=["\']([^"\']*)["\']', block)
        ts_val = m_ts.group(1).strip() if m_ts else ""

        m_time_box = re.search(r'class=["\'][^"\']*bals-match-time[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        time_box_text = clean_text(m_time_box.group(1)) if m_time_box else ""

        dt_vn = parse_match_datetime_vn(ts_val, time_box_text)
        time_str = dt_vn.strftime("%H:%M %d/%m") if dt_vn else datetime.now(VN_TZ).strftime("%H:%M %d/%m")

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

        is_live = status in {"1H", "2H", "HT", "ET", "PEN", "LIVE", "IN_PLAY", "PLAYING", "PS", "Q1", "Q2", "Q3", "Q4", "OT"} or bool(
            re.search(r"bg-gradient-red|LIVE|phút|\d+'", block, re.I)
        )
        status_icon = "🟢" if is_live else "🔴"

        if not is_today_or_tomorrow_vn(dt_vn, is_live):
            continue

        matches.append({
            "match_id": match_id,
            "match_url": match_url,
            "home": home,
            "away": away,
            "logo": logo,
            "time": time_str,
            "dt_sort": dt_vn.timestamp() if dt_vn else 0,
            "status_icon": status_icon,
            "is_live": is_live,
            "is_hot": is_hot,
            "is_basketball": is_basketball,
        })

    # Ưu tiên trận Hot và trận đang Live lên trước
    matches.sort(key=lambda x: (0 if (x["is_hot"] or x["is_live"]) else 1, x["dt_sort"]))
    return matches


def extract_stream_id_from_url(url):
    m = re.search(r"/live/([^/?#]+?)(?:\.m3u8|\.flv)?(?:[?#]|$)", url or "", re.I)
    return m.group(1).strip() if m else ""


def extract_streams_from_embed(embed_url):
    found = {}
    if not embed_url:
        return found
    unescaped = html.unescape(embed_url).replace("\\/", "/")
    parsed = urllib.parse.urlparse(unescaped)
    qs = urllib.parse.parse_qs(parsed.query)
    if qs.get("hls"):
        u = normalize_url(qs["hls"][0])
        if u:
            found["hls"] = u
    if qs.get("flv"):
        u = normalize_url(qs["flv"][0])
        if u:
            found["flv"] = u
    return found


def collect_match_streams_playwright(page, match_url):
    """
    Trả về danh sách các luồng đã khử trùng lặp:
    [(caster, stype, surl, stream_id, is_vi), ...]
    """
    if not match_url:
        return []

    raw_items = []
    seen_stream_keys = set()

    def add_item(caster, stype, surl):
        stype = (stype or "").lower()
        if stype not in ALLOWED_PROTOCOLS:
            return
        clean_u = normalize_url(surl)
        if not clean_u:
            return
        sid = extract_stream_id_from_url(clean_u)
        caster_clean = re.sub(r"\s+", " ", (caster or "").strip())
        if not caster_clean or "_BA_" in caster_clean or "{{" in caster_clean:
            return

        # Khử trùng theo stream_id + protocol (nếu có stream_id), hoặc theo URL
        dedup_key = f"{sid}:{stype}" if sid else clean_u
        if dedup_key in seen_stream_keys:
            return
        seen_stream_keys.add(dedup_key)

        raw_items.append({
            "caster": caster_clean,
            "stype": stype,
            "surl": clean_u,
            "sid": sid,
            "is_vi": is_vietnamese_caster(caster_clean),
        })

    try:
        page.goto(match_url, wait_until="domcontentloaded", timeout=25000)
        try:
            page.wait_for_selector(".commentator-card", timeout=8000)
        except Exception:
            pass
        page.wait_for_timeout(1500)

        cards = page.locator(".commentator-card")
        count = cards.count()

        for i in range(count):
            card = cards.nth(i)
            caster = (card.get_attribute("data-stream-name") or "").strip()
            if not caster or "_BA_" in caster or "{{" in caster:
                txt = (card.inner_text() or "").strip()
                caster = txt.splitlines()[0].strip() if txt else ""

            embed_val = (card.get_attribute("data-embed") or "").strip()
            topic_id = (card.get_attribute("data-topic-id") or "").strip()

            proto_map = extract_streams_from_embed(embed_val)
            if not proto_map and "_" in topic_id:
                stream_id = topic_id.split("_", 1)[1].strip()
                if stream_id:
                    proto_map["hls"] = f"https://playback.livetl005.com/live/{stream_id}.m3u8"
                    proto_map["flv"] = f"https://playback.livetl005.com/live/{stream_id}.flv"

            for stype in ALLOWED_PROTOCOLS:
                if proto_map.get(stype):
                    add_item(caster, stype, proto_map[stype])

    except Exception as e:
        print(f"Lỗi mở trận {match_url}: {e}")

    # Chỉ giữ các luồng có BLV tiếng Việt nếu có ít nhất 1 luồng tiếng Việt
    vi_items = [x for x in raw_items if x["is_vi"]]
    return vi_items if vi_items else []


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

    seen_match_ids = set()
    unique_matches = []
    for m in matches:
        if m["match_id"] not in seen_match_ids:
            seen_match_ids.add(m["match_id"])
            unique_matches.append(m)

    # Ưu tiên tối đa các trận Hot / Live trước để không bị trễ thời gian trên CI
    hot_or_live = [m for m in unique_matches if m["is_hot"] or m["is_live"]]
    other_matches = [m for m in unique_matches if not (m["is_hot"] or m["is_live"])]
    ordered_matches = hot_or_live + other_matches

    m3u_lines = ["#EXTM3U", ""]
    total_channels = 0
    matches_with_streams = 0
    seen_global_streams = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            extra_http_headers={"Referer": REFERER_URL, "Origin": ORIGIN_URL},
        )
        page = context.new_page()

        for m in ordered_matches:
            streams = collect_match_streams_playwright(page, m["match_url"])
            if not streams:
                continue

            added_for_match = 0
            group_name = GROUP_BASKETBALL if m["is_basketball"] else GROUP_FOOTBALL
            hot_prefix = "🔥 " if m["is_hot"] else ""

            for item in streams:
                global_key = f"{item['sid']}:{item['stype']}" if item["sid"] else item["surl"]
                if global_key in seen_global_streams:
                    continue
                seen_global_streams.add(global_key)

                title = f'{hot_prefix}{m["status_icon"]} {m["time"]} {m["home"]} vs {m["away"]} [{item["caster"]}]'
                extinf = f'#EXTINF:-1 tvg-logo="{m["logo"]}" group-title="{group_name}",{title}'
                m3u_lines.append(extinf)
                m3u_lines.append(f"#EXTVLCOPT:http-referrer={REFERER_URL}")
                m3u_lines.append(f"#EXTVLCOPT:http-origin={ORIGIN_URL}")
                m3u_lines.append(item["surl"])
                m3u_lines.append("")
                total_channels += 1
                added_for_match += 1

            if added_for_match > 0:
                matches_with_streams += 1

        browser.close()

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {matches_with_streams}/{len(ordered_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}!")


if __name__ == "__main__":
    generate_m3u()
    
