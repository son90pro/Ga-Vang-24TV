import html
import json
import os
import re
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright

DEFAULT_DOMAIN_CANDIDATES = (
    "https://gavang.watch",
    "https://gavangtv2026f.com",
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

OUTPUT_M3U = "playlist.m3u"
GROUP_FOOTBALL = "Gà Vàng 24H - Bóng Đá"
GROUP_BASKETBALL = "Gà Vàng 24H - Bóng Rổ"
REFERER_URL = f"{BASE_SITE_URL}/"
ORIGIN_URL = BASE_SITE_URL
VN_TZ = timezone(timedelta(hours=7))

TIMESTAMP_OFFSET_HOURS = 4
ALLOWED_PROTOCOLS = ("hls", "flv")

VI_CASTER_HINTS = (
    "cris", "cá mập", "siêu quậy", "kayti", "a long", "khang hi",
    "wem by", "titan", "naruto", "đoàn dự", "rio", "blv", "tiếng việt",
    "việt", "bình luận", "sơn", "hải", "minh", "tuấn", "nam", "huy",
    "quân", "khoa", "đạt", "phong", "linh", "hoàng", "dũng", "thắng",
    "tùng", "long", "phúc", "giàng a dân", "cá", "gà", "meomeo"
)
STRICT_NON_VI = {"en", "eng", "english", "clean", "raw", "no caster", "n/a", "off-air", "offline"}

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


def _extract_domains_from_text(text):
    found = []
    if not text:
        return found
    for m in re.finditer(r"https?://([a-z0-9.-]*gavang[a-z0-9.-]*)", text, re.I):
        d = _normalize_domain_entry(m.group(0))
        if d and d not in found:
            found.append(d)
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "gavang" in line.lower():
            d = _normalize_domain_entry(line.split()[0])
            if d and d not in found:
                found.append(d)
    return found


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

    seed_url = (os.environ.get("GAVANG_SEED_URL", "") or "").strip()
    if seed_url:
        seed_text = fetch_text(seed_url, quiet_404=True, referer="", origin="")
        for d in _extract_domains_from_text(seed_text):
            add_cand(d)

    for raw in DEFAULT_DOMAIN_CANDIDATES:
        add_cand(raw)

    return candidates


def _probe_domain_has_matches(root):
    probes = (
        f"{root}/app/uploads/match-content/update-content.json",
        f"{root}/wp-json/ba/v1/update-content",
        f"{root}/app/uploads/match-content/update-bb-content.json",
    )
    for p_url in probes:
        raw = fetch_text(p_url, quiet_404=True, referer=f"{root}/", origin=root)
        if raw and ("match-card" in raw or "live_content" in raw):
            return True
    return False


def resolve_base_domain(candidates):
    seen_probed = set()
    queue = list(candidates)
    fallback_alive = None

    while queue:
        base = _normalize_domain_entry(queue.pop(0))
        if not base or base in seen_probed:
            continue
        seen_probed.add(base)

        root = base
        body = ""
        reachable = False
        try:
            req = urllib.request.Request(
                f"{base}/",
                headers={
                    "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                },
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                reachable = True
                parsed = urllib.parse.urlparse(resp.geturl() or base)
                if parsed.scheme and parsed.netloc:
                    root = f"{parsed.scheme}://{parsed.netloc}"
                body = resp.read(65536).decode("utf-8", errors="replace")
        except Exception:
            pass

        if reachable and fallback_alive is None:
            fallback_alive = root

        probe = fetch_text(
            f"{root}/app/uploads/match-content/update-content.json",
            quiet_404=True,
            referer=f"{root}/",
            origin=root,
        )
        if probe and "live_content" in probe and "match-card" in probe:
            return root

        if _probe_domain_has_matches(root):
            return root

        for found_root in _extract_domains_from_text(body):
            if found_root not in seen_probed:
                queue.insert(0, found_root)

    if fallback_alive:
        return fallback_alive
    return candidates[0] if candidates else DEFAULT_DOMAIN_CANDIDATES[0]


def apply_resolved_domain():
    global BASE_SITE_URL, FB_CONTENT_APIS, BB_CONTENT_APIS, REFERER_URL, ORIGIN_URL

    candidates = get_domain_candidates()
    resolved = resolve_base_domain(candidates)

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


def is_secondary_stream_label(name):
    n = re.sub(r"\s+", " ", (name or "").strip().lower())
    if not n:
        return False
    if re.search(r"(?:^|\s|[-_#])([2-9]|\d{2,})$", n):
        return True
    if re.search(r"\b(?:luồng|link|server|sv|cam|kênh|stream)\s*(?:số\s*)?([2-9]|\d{2,})\b", n):
        return True
    return False


def caster_priority_score(name):
    n = (name or "").strip().lower()
    if not n or "_ba_" in n or "{{" in n or n in STRICT_NON_VI:
        return 0
    if re.search(r"[àáạảãâầấậẩẫăằắặẳẵèéẹẻẽêềếệểễìíịỉĩòóọỏõôồốộổỗơờớợởỡùúụủũưừứựửữỳýỵỷỹđ]", n):
        return 2
    if any(h in n for h in VI_CASTER_HINTS):
        return 2
    return 1


def fetch_status_maps():
    fb_map = {}
    bb_map = {}
    bb_ids = set()

    raw_fb = fetch_text(LIVE_DATA_API, quiet_404=True)
    if raw_fb:
        try:
            data_fb = json.loads(raw_fb)
            rows_fb = data_fb.get("live_data") if isinstance(data_fb, dict) else []
            if isinstance(rows_fb, list):
                for row in rows_fb:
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
            rows_bb = data_bb.get("bb_live_data") if isinstance(data_bb, dict) else []
            if isinstance(rows_bb, list):
                for row in rows_bb:
                    if isinstance(row, dict):
                        mid = str(row.get("match_id") or "").strip()
                        if mid:
                            bb_ids.add(mid)
                            bb_map[mid] = str(row.get("status_name") or row.get("status") or "").strip().upper()
        except Exception:
            pass

    return fb_map, bb_map, bb_ids


def extract_live_content_from_api(api_url, quiet_404=False):
    raw = fetch_text(api_url, quiet_404=quiet_404)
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


def extract_html_blobs():
    blobs = []

    for api_url in FB_CONTENT_APIS:
        fb_html = extract_live_content_from_api(api_url, quiet_404=True)
        if fb_html:
            blobs.append((fb_html, "football"))
            break

    for api_url in BB_CONTENT_APIS:
        bb_html = extract_live_content_from_api(api_url, quiet_404=True)
        if bb_html:
            blobs.append((bb_html, "basketball"))
            break

    home_html = fetch_text(f"{BASE_SITE_URL}/", quiet_404=True)
    if home_html and "match-card" in home_html:
        blobs.append((home_html, None))

    return blobs


def extract_html_blobs_playwright(page):
    blobs = []
    captured_json_html = []

    def handle_response(resp):
        try:
            ct = (resp.headers.get("content-type") or "").lower()
            if "json" in ct or "update-content" in resp.url:
                txt = resp.text()
                if "match-card" in txt:
                    captured_json_html.append((resp.url, txt))
        except Exception:
            pass

    page.on("response", handle_response)
    try:
        page.goto(f"{BASE_SITE_URL}/", wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(1500)
        content = page.content()
        if "match-card" in content:
            blobs.append((content, None))
    except Exception as e:
        print(f"Lỗi fallback Playwright trang chủ: {e}", flush=True)
    finally:
        page.remove_listener("response", handle_response)

    for url, raw in captured_json_html:
        sport = "basketball" if "bb-content" in url else "football"
        try:
            payload = json.loads(raw)
            lc = payload.get("live_content") if isinstance(payload, dict) else ""
            if isinstance(lc, str) and "match-card" in lc:
                blobs.append((lc, sport))
                continue
        except Exception:
            pass
        blobs.append((raw, sport))

    return blobs


def parse_matches_from_html(html_content, fb_map, bb_map, bb_ids, forced_sport=None):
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

        m_sport = re.search(r'data-sport=["\']([^"\']+)["\']', block, re.I)
        sport_raw = (m_sport.group(1) if m_sport else "").lower()

        if forced_sport == "basketball":
            is_basketball = True
        elif forced_sport == "football":
            is_basketball = "basket" in sport_raw or sport_raw == "bb"
        else:
            is_basketball = (
                match_id in bb_ids
                or "basket" in sport_raw
                or sport_raw == "bb"
            )

        if is_basketball:
            status = bb_map.get(match_id, "")
            if status in END_STATUSES or re.search(r"\bbals-finished-match\b", block):
                continue
            is_live = (
                status in BASKETBALL_LIVE_STATUSES
                or bool(re.search(r"\bbals-live-match\b|\bQ[1-4]\b|\bOT\b|bg-gradient-red|\bLIVE\b", block, re.I))
            )
        else:
            status = fb_map.get(match_id, "")
            if status in END_STATUSES or re.search(r"\bbals-finished-match\b", block):
                continue
            is_live = (
                status in FOOTBALL_LIVE_STATUSES
                or bool(re.search(r"\bbals-live-match\b|bg-gradient-red|\bLIVE\b|phút|\d+'", block, re.I))
            )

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

        dt_vn = resolve_vn_datetime(ts_val, time_box_text)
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

        status_icon = "🟢" if is_live else "🔴"

        if not is_in_target_window_vn(dt_vn, is_live):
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


def select_primary_hls_flv(items):
    if not items:
        return []

    primary_candidates = [x for x in items if not x.get("is_secondary")]
    pool = primary_candidates if primary_candidates else items

    pool.sort(key=lambda x: (-x["score"], x["order"], 0 if x["stype"] == "hls" else 1))

    picked = []
    seen_types = set()
    for item in pool:
        st = item["stype"]
        if st in ALLOWED_PROTOCOLS and st not in seen_types:
            seen_types.add(st)
            picked.append(item)
        if len(seen_types) == len(ALLOWED_PROTOCOLS):
            break

    picked.sort(key=lambda x: 0 if x["stype"] == "hls" else 1)
    return picked


def collect_match_streams_playwright(page, match_obj, debug_idx=0):
    match_url = match_obj.get("match_url", "")
    match_id = match_obj.get("match_id", "")
    if not match_url:
        return []

    items = []
    seen_local = set()
    captured_media = []
    captured_hints = []
    order_counter = 0

    def add_stream(caster, stype, surl):
        nonlocal order_counter
        stype = (stype or "").lower()
        if stype not in ALLOWED_PROTOCOLS:
            return
        clean_u = normalize_url(surl)
        if not clean_u:
            return
        caster_clean = re.sub(r"\s+", " ", (caster or "").strip())
        score = caster_priority_score(caster_clean)
        if score == 0 and caster_clean.lower() in STRICT_NON_VI:
            return
        if not caster_clean or "_ba_" in caster_clean.lower() or "{{" in caster_clean:
            caster_clean = "BLV"
            score = 1

        secondary = is_secondary_stream_label(caster_clean)
        sid = extract_stream_id_from_url(clean_u)
        key = f"{sid or clean_u}|{stype}"
        if key in seen_local:
            return
        seen_local.add(key)

        items.append({
            "caster": caster_clean,
            "stype": stype,
            "surl": clean_u,
            "sid": sid,
            "score": score,
            "is_secondary": secondary,
            "order": order_counter,
        })
        order_counter += 1

    def handle_response(resp):
        u = resp.url
        ul = u.lower()
        if ".m3u8" in ul or ".flv" in ul:
            clean_u = normalize_url(u)
            if clean_u and clean_u not in captured_media:
                captured_media.append(clean_u)
        elif any(k in ul for k in ("stream", "play", "embed", "live", "token", "m3u8")):
            if u not in captured_hints and len(captured_hints) < 15:
                captured_hints.append(u)
        try:
            ct = (resp.headers.get("content-type") or "").lower()
            if "json" in ct or "text" in ct:
                body = resp.text()
                for m_u in re.findall(r"https?://[^\"'\\\s<>]+?\.(?:m3u8|flv)(?:\?[^\"'\\\s<>]*)?", body, re.I):
                    clean_u = normalize_url(m_u)
                    if clean_u and clean_u not in captured_media:
                        captured_media.append(clean_u)
        except Exception:
            pass

    page.on("response", handle_response)

    count = 0
    try:
        page.goto(match_url, wait_until="domcontentloaded", timeout=15000)
        try:
            page.wait_for_selector(".commentator-card, [data-embed], iframe", timeout=4500)
        except Exception:
            pass
        page.wait_for_timeout(1200)

        cards = page.locator(".commentator-card")
        count = cards.count()

        for i in range(count):
            card = cards.nth(i)
            caster = (card.get_attribute("data-stream-name") or "").strip()
            if not caster or "_BA_" in caster or "{{" in caster:
                txt = (card.inner_text() or "").strip()
                caster = txt.splitlines()[0].strip() if txt else ""

            embed_val = (
                card.get_attribute("data-embed")
                or card.get_attribute("data-url")
                or card.get_attribute("data-src")
                or ""
            ).strip()
            topic_id = (card.get_attribute("data-topic-id") or "").strip()

            proto_map = extract_streams_from_embed(embed_val)
            if not proto_map and "_" in topic_id:
                stream_id = topic_id.split("_", 1)[1].strip()
                if stream_id:
                    proto_map["hls"] = f"https://playback.livetl005.com/live/{stream_id}.m3u8"
                    proto_map["flv"] = f"https://playback.livetl005.com/live/{stream_id}.flv"

            for stype in ALLOWED_PROTOCOLS:
                if proto_map.get(stype):
                    add_stream(caster or f"BLV {i + 1}", stype, proto_map[stype])

        if not items:
            iframe_srcs = page.evaluate(
                "() => Array.from(document.querySelectorAll('iframe')).map(el => el.src || el.dataset.src || '')"
            )
            for src in iframe_srcs or []:
                proto_map = extract_streams_from_embed(src)
                for stype in ALLOWED_PROTOCOLS:
                    if proto_map.get(stype):
                        add_stream("BLV", stype, proto_map[stype])

        if not items:
            page_html = page.content()
            for m_q in re.finditer(r"(?:[?&]|%3F|%26)(hls|flv)=([^&\"'<>\\]+)", page_html, re.I):
                add_stream("BLV", m_q.group(1).lower(), urllib.parse.unquote(m_q.group(2)))

            for m_raw in re.finditer(r"https?://[^\s\"'<>\\]+\.(?:m3u8|flv)(?:\?[^\s\"'<>\\]*)?", page_html, re.I):
                raw_u = m_raw.group(0)
                stype = "hls" if ".m3u8" in raw_u.lower() else "flv"
                add_stream("BLV", stype, raw_u)

            for media_u in captured_media:
                stype = "hls" if ".m3u8" in media_u.lower() else "flv"
                add_stream("BLV", stype, media_u)

        if debug_idx < 3 and not items:
            title_txt = ""
            try:
                title_txt = (page.title() or "").strip()[:80]
            except Exception:
                pass
            print(
                f"[DEBUG #{debug_idx}] {match_id} url={page.url} title={title_txt!r} "
                f"cards={count} media={len(captured_media)} hints={captured_hints[:3]}",
                flush=True,
            )

    except Exception as e:
        print(f"Lỗi mở trận {match_url} ({match_id}): {e}", flush=True)
    finally:
        page.remove_listener("response", handle_response)

    return select_primary_hls_flv(items)


def generate_m3u():
    apply_resolved_domain()
    print(f"Bắt đầu lấy dữ liệu từ {BASE_SITE_URL}...", flush=True)

    blobs = extract_html_blobs()
    fb_map, bb_map, bb_ids = fetch_status_maps()
    all_matches = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            extra_http_headers={"Referer": REFERER_URL, "Origin": ORIGIN_URL},
        )
        context.route(
            "**/*",
            lambda route: route.abort()
            if route.request.resource_type in {"image", "media", "font"}
            else route.continue_(),
        )
        page = context.new_page()

        if not blobs:
            print("HTTP tĩnh chưa có danh sách trận, thử fallback Playwright...", flush=True)
            blobs = extract_html_blobs_playwright(page)

        for html_blob, forced_sport in blobs:
            all_matches.extend(
                parse_matches_from_html(html_blob, fb_map, bb_map, bb_ids, forced_sport=forced_sport)
            )

        seen_match_ids = set()
        unique_matches = []
        for m in all_matches:
            if m["match_id"] not in seen_match_ids:
                seen_match_ids.add(m["match_id"])
                unique_matches.append(m)

        unique_matches.sort(key=lambda x: (0 if (x["is_hot"] or x["is_live"]) else 1, x["dt_sort"]))
        print(f"Tìm thấy {len(unique_matches)} trận phù hợp khung thời gian.", flush=True)

        m3u_lines = ["#EXTM3U", ""]
        total_channels = 0
        matches_with_streams = 0
        seen_global_lines = set()

        for idx, m in enumerate(unique_matches):
            if m.get("match_url"):
                p_old = urllib.parse.urlparse(m["match_url"])
                if p_old.netloc and f"{p_old.scheme}://{p_old.netloc}" != BASE_SITE_URL:
                    m["match_url"] = urllib.parse.urljoin(
                        REFERER_URL,
                        p_old.path + (f"?{p_old.query}" if p_old.query else ""),
                    )

            streams = collect_match_streams_playwright(page, m, debug_idx=idx)
            if not streams:
                continue

            added_for_match = 0
            group_name = GROUP_BASKETBALL if m["is_basketball"] else GROUP_FOOTBALL
            hot_prefix = "🔥 " if m["is_hot"] else ""

            for item in streams:
                global_key = f"{m['match_id']}|{item['surl']}|{item['stype']}"
                if global_key in seen_global_lines:
                    continue
                seen_global_lines.add(global_key)

                proto_tag = f" ({item['stype'].upper()})"
                title = f'{hot_prefix}{m["status_icon"]} {m["time"]} {m["home"]} vs {m["away"]} [{item["caster"]}]{proto_tag}'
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

    if total_channels == 0:
        print("Không lấy được luồng nào, giữ nguyên file playlist hiện tại.", flush=True)
        return

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(
        f"Đã cập nhật thành công {matches_with_streams}/{len(unique_matches)} trận ({total_channels} luồng) vào {OUTPUT_M3U}!",
        flush=True,
    )


if __name__ == "__main__":
    try:
        generate_m3u()
    except Exception:
        print("Lỗi nghiêm trọng khi chạy update_playlist.py:", flush=True)
        traceback.print_exc()
