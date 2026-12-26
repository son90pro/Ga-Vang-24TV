import html
import json
import os
import re
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DEFAULT_DOMAIN_CANDIDATES = (
    "https://gavangtv2026f.com",
    "https://gavang.watch",
    "https://gavangtvze.com",
    "https://gavang.uk.net",
    "https://gavangtvzb.com",
)

BASE_SITE_URL = DEFAULT_DOMAIN_CANDIDATES[0]
FB_CONTENT_APIS = (
    f"{BASE_SITE_URL}/app/uploads/match-content/update-content.json",
    f"{BASE_SITE_URL}/wp-json/ba/v1/update-content",
)
BB_CONTENT_APIS = (
    f"{BASE_SITE_URL}/app/uploads/match-content/update-bb-content.json",
)
LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/live-data"
BB_LIVE_DATA_API = "https://seo.alpro-api-service.com/v1/bb-live-data"
PLAYBACK_HOST = os.environ.get("GAVANG_PLAYBACK_HOST", "https://playback.livetl005.com").rstrip("/")

OUTPUT_M3U = "playlist.m3u"
GROUP_FOOTBALL = "Gà Vàng 24H - Bóng Đá"
GROUP_BASKETBALL = "Gà Vàng 24H - Bóng Rổ"
REFERER_URL = f"{BASE_SITE_URL}/"
ORIGIN_URL = BASE_SITE_URL
VN_TZ = timezone(timedelta(hours=7))

TIMESTAMP_OFFSET_HOURS = 4
ALLOWED_PROTOCOLS = ("hls", "flv")

BASKETBALL_LIVE_STATUSES = {
    "Q1", "Q2", "Q2 ENDED", "Q3", "Q4", "OT", "OVER TIME", "LIVE", "IN_PLAY", "PLAYING", "HT"
}
FOOTBALL_LIVE_STATUSES = {"1H", "2H", "HT", "ET", "PEN", "LIVE", "IN_PLAY", "PLAYING", "PS"}
END_STATUSES = {"FT", "FINISHED", "ENDED", "CANC", "CANCELLED", "POST", "ABD"}


def fetch_text(url, quiet_404=False, referer=None, origin=None):
    if not url:
        return ""
    ref = referer if referer is not None else REFERER_URL
    org = origin if origin is not None else ORIGIN_URL
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                "Accept": "application/json,text/plain,*/*",
                "Referer": ref,
                "Origin": org,
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if quiet_404 and e.code == 404:
            return ""
        print(f"Lỗi tải {url}: {e}", flush=True)
        return ""
    except Exception as e:
        print(f"Lỗi tải {url}: {e}", flush=True)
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
    if u.startswith("/"):
        return urllib.parse.urljoin(REFERER_URL, u)
    return u


def _normalize_domain_entry(entry):
    s = (entry or "").strip().strip('"').strip("'").rstrip("/")
    if not s:
        return ""
    if not s.startswith(("http://", "https://")):
        s = "https://" + s
    parsed = urllib.parse.urlparse(s)
    if not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def get_domain_candidates():
    candidates = []
    seen = set()

    def add_cand(raw):
        d = _normalize_domain_entry(raw)
        if d and d not in seen:
            seen.add(d)
            candidates.append(d)

    add_cand(os.environ.get("GAVANG_BASE_URL", ""))
    for part in re.split(r"[,\s;]+", os.environ.get("GAVANG_DOMAINS", "")):
        add_cand(part)
    for raw in DEFAULT_DOMAIN_CANDIDATES:
        add_cand(raw)
    return candidates


def resolve_base_domain(candidates):
    for base in candidates:
        base = _normalize_domain_entry(base)
        if not base:
            continue
        for path in (
            "/app/uploads/match-content/update-content.json",
            "/wp-json/ba/v1/update-content",
            "/app/uploads/match-content/update-bb-content.json",
        ):
            raw = fetch_text(f"{base}{path}", quiet_404=True, referer=f"{base}/", origin=base)
            if raw and ("live_content" in raw or "match-card" in raw):
                return base
    return candidates[0] if candidates else DEFAULT_DOMAIN_CANDIDATES[0]


def apply_resolved_domain():
    global BASE_SITE_URL, FB_CONTENT_APIS, BB_CONTENT_APIS, REFERER_URL, ORIGIN_URL

    resolved = resolve_base_domain(get_domain_candidates())
    BASE_SITE_URL = resolved
    REFERER_URL = f"{resolved}/"
    ORIGIN_URL = resolved
    FB_CONTENT_APIS = (
        f"{resolved}/app/uploads/match-content/update-content.json",
        f"{resolved}/wp-json/ba/v1/update-content",
    )
    BB_CONTENT_APIS = (
        f"{resolved}/app/uploads/match-content/update-bb-content.json",
    )
    print(f"Đang sử dụng tên miền: {BASE_SITE_URL}", flush=True)


def resolve_vn_datetime(ts_str="", fallback_time_text=""):
    now_vn = datetime.now(VN_TZ)
    if fallback_time_text:
        m = re.search(r"(\d{1,2}):(\d{2})\s*[•·\-|]?\s*(\d{1,2})/(\d{1,2})", fallback_time_text)
        if m:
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

    if ts_str:
        try:
            ts = int(float(ts_str))
            if ts > 10**11:
                ts //= 1000
            if ts > 10**8:
                dt = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(VN_TZ)
                return dt + timedelta(hours=TIMESTAMP_OFFSET_HOURS)
        except Exception:
            pass
    return None


def is_in_target_window_vn(dt_vn, is_live):
    if is_live or not dt_vn:
        return True
    now_vn = datetime.now(VN_TZ)
    start_today = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
    end_tomorrow = start_today + timedelta(days=2)
    return start_today <= dt_vn < end_tomorrow


def fetch_status_maps():
    fb_map, bb_map, bb_ids = {}, {}, set()

    raw_fb = fetch_text(LIVE_DATA_API, quiet_404=True)
    if raw_fb:
        try:
            data_fb = json.loads(raw_fb)
            for row in (data_fb.get("live_data") or []):
                if isinstance(row, dict):
                    mid = str(row.get("match_id") or "").strip()
                    if mid:
                        fb_map[mid] = str(row.get("status_name") or row.get("status") or "").strip().upper()
        except Exception:
            pass

    raw_bb = fetch_text(BB_LIVE_DATA_API, quiet_404=True)
    if raw_bb:
        try:
            data_bb = json.loads(raw_bb)
            for row in (data_bb.get("bb_live_data") or []):
                if isinstance(row, dict):
                    mid = str(row.get("match_id") or "").strip()
                    if mid:
                        bb_ids.add(mid)
                        bb_map[mid] = str(row.get("status_name") or row.get("status") or "").strip().upper()
        except Exception:
            pass

    return fb_map, bb_map, bb_ids


def extract_live_content_from_api(api_url):
    raw = fetch_text(api_url, quiet_404=True)
    if not raw:
        return ""
    try:
        payload = json.loads(raw)
        if isinstance(payload, dict):
            lc = payload.get("live_content")
            if isinstance(lc, str) and "match-card" in lc:
                return lc
    except Exception:
        pass
    return raw if "match-card" in raw else ""


def parse_streamer_ids(block):
    m = re.search(r'data-streamer-ids=["\']([^"\']+)["\']', block)
    if not m:
        return []
    raw_ids = html.unescape(m.group(1)).strip()
    try:
        arr = json.loads(raw_ids)
        if isinstance(arr, list):
            return [str(x).strip() for x in arr if str(x).strip()]
    except Exception:
        pass
    return [x.strip(' "\'[]') for x in raw_ids.split(",") if x.strip(' "\'[]')]


def parse_matches_from_api_html(html_content, fb_map, bb_map, bb_ids, forced_sport=None):
    matches = []
    if not html_content:
        return matches

    card_starts = [m.start() for m in re.finditer(r"<div\b[^>]*\bmatch-card\b[^>]*>", html_content)]
    if not card_starts:
        return matches

    blocks = [
        html_content[card_starts[i]:card_starts[i + 1] if i + 1 < len(card_starts) else len(html_content)]
        for i in range(len(card_starts))
    ]

    for block in blocks:
        m_id = re.search(r'data-match-id=["\']([^"\']+)["\']', block)
        if not m_id:
            continue
        match_id = m_id.group(1).strip()

        m_sport = re.search(r'data-sport=["\']([^"\']+)["\']', block, re.I)
        sport_raw = (m_sport.group(1) if m_sport else "").lower()
        is_basketball = (
            forced_sport == "basketball"
            or match_id in bb_ids
            or "basket" in sport_raw
            or sport_raw == "bb"
        )

        if is_basketball:
            status = bb_map.get(match_id, "")
            if status in END_STATUSES or re.search(r"\bbals-finished-match\b", block):
                continue
            is_live = status in BASKETBALL_LIVE_STATUSES or bool(
                re.search(r"\bbals-live-match\b|\bQ[1-4]\b|\bOT\b|bg-gradient-red|\bLIVE\b", block, re.I)
            )
        else:
            status = fb_map.get(match_id, "")
            if status in END_STATUSES or re.search(r"\bbals-finished-match\b", block):
                continue
            is_live = status in FOOTBALL_LIVE_STATUSES or bool(
                re.search(r"\bbals-live-match\b|bg-gradient-red|\bLIVE\b|phút|\d+'", block, re.I)
            )

        m_accent = re.search(r'data-accent=["\']([^"\']+)["\']', block, re.I)
        accent_val = (m_accent.group(1) if m_accent else "").lower()
        is_hot = accent_val in {"hot", "featured"} or bool(re.search(r"\bhot\b|nổi bật|featured", block, re.I))

        m_ts = re.search(r'data-match-time=["\']([^"\']*)["\']', block)
        ts_val = m_ts.group(1).strip() if m_ts else ""

        m_time_box = re.search(r'class=["\'][^"\']*bals-match-time[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        time_box_text = clean_text(m_time_box.group(1)) if m_time_box else ""

        dt_vn = resolve_vn_datetime(ts_val, time_box_text)
        time_str = dt_vn.strftime("%H:%M %d/%m") if dt_vn else datetime.now(VN_TZ).strftime("%H:%M %d/%m")
        if not is_in_target_window_vn(dt_vn, is_live):
            continue

        m_home = re.search(r'class=["\'][^"\']*bals-home-team-name[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        m_away = re.search(r'class=["\'][^"\']*bals-away-team-name[^"\']*["\'][^>]*>(.*?)</div>', block, re.S)
        home = clean_text(m_home.group(1)) if m_home else "Đội Nhà"
        away = clean_text(m_away.group(1)) if m_away else "Đội Khách"

        logo = ""
        for img_tag in re.findall(r"<img\b[^>]*>", block, re.I):
            if "competition/" in img_tag.lower() or 'alt="League"' in img_tag:
                continue
            m_dsrc = re.search(r'data-src=["\']([^"\']+)["\']', img_tag, re.I)
            m_src = re.search(r'\bsrc=["\']([^"\']+)["\']', img_tag, re.I)
            cand = normalize_url(m_dsrc.group(1) if m_dsrc else (m_src.group(1) if m_src else ""))
            if cand and ("/team/" in cand or cand.startswith("http")):
                logo = cand
                break

        streamer_ids = parse_streamer_ids(block)
        matches.append({
            "match_id": match_id,
            "home": home or "Đội Nhà",
            "away": away or "Đội Khách",
            "logo": logo,
            "time": time_str,
            "dt_sort": dt_vn.timestamp() if dt_vn else 0,
            "status_icon": "🟢" if is_live else "🔴",
            "is_live": is_live,
            "is_hot": is_hot,
            "is_basketball": is_basketball,
            "streamer_ids": streamer_ids,
        })

    return matches


def generate_m3u():
    apply_resolved_domain()

    blobs = []
    for api_url in FB_CONTENT_APIS:
        fb_html = extract_live_content_from_api(api_url)
        if fb_html:
            print(f"Đã lấy API bóng đá: {api_url}", flush=True)
            blobs.append((fb_html, "football"))
            break

    for api_url in BB_CONTENT_APIS:
        bb_html = extract_live_content_from_api(api_url)
        if bb_html:
            print(f"Đã lấy API bóng rổ: {api_url}", flush=True)
            blobs.append((bb_html, "basketball"))
            break

    if not blobs:
        print("Không lấy được dữ liệu từ API update-content.", flush=True)
        return

    fb_map, bb_map, bb_ids = fetch_status_maps()
    all_matches = []
    for html_blob, sport in blobs:
        all_matches.extend(parse_matches_from_api_html(html_blob, fb_map, bb_map, bb_ids, forced_sport=sport))

    seen_ids = set()
    unique_matches = []
    for m in all_matches:
        if m["match_id"] not in seen_ids:
            seen_ids.add(m["match_id"])
            unique_matches.append(m)

    unique_matches.sort(key=lambda x: (0 if (x["is_hot"] or x["is_live"]) else 1, x["dt_sort"]))
    print(f"Tìm thấy {len(unique_matches)} trận phù hợp khung thời gian.", flush=True)

    m3u_lines = ["#EXTM3U", ""]
    total_channels = 0
    matches_with_streams = 0

    for m in unique_matches:
        sids = m.get("streamer_ids") or []
        if not sids:
            continue

        # Giữ tối đa 1 luồng chính (stream_id đầu tiên) để tránh luồng phụ số 2+
        primary_sid = sids[0]
        group_name = GROUP_BASKETBALL if m["is_basketball"] else GROUP_FOOTBALL
        hot_prefix = "🔥 " if m["is_hot"] else ""

        for stype in ALLOWED_PROTOCOLS:
            ext = "m3u8" if stype == "hls" else "flv"
            surl = f"{PLAYBACK_HOST}/live/{primary_sid}.{ext}"
            title = f'{hot_prefix}{m["status_icon"]} {m["time"]} {m["home"]} vs {m["away"]} [BLV 1] ({stype.upper()})'
            m3u_lines.append(f'#EXTINF:-1 tvg-logo="{m["logo"]}" group-title="{group_name}",{title}')
            m3u_lines.append(f"#EXTVLCOPT:http-referrer={REFERER_URL}")
            m3u_lines.append(f"#EXTVLCOPT:http-origin={ORIGIN_URL}")
            m3u_lines.append(surl)
            m3u_lines.append("")
            total_channels += 1

        matches_with_streams += 1

    if total_channels == 0:
        print("Không tạo được luồng nào từ API, giữ nguyên playlist hiện tại.", flush=True)
        return

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(
        f"Đã cập nhật {matches_with_streams}/{len(unique_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}.",
        flush=True,
    )


if __name__ == "__main__":
    try:
        generate_m3u()
    except Exception:
        print("Lỗi nghiêm trọng khi chạy update_playlist.py:", flush=True)
        traceback.print_exc()
