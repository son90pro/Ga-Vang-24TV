import json
import re
import urllib.request
from datetime import datetime, timezone, timedelta

FOOTBALL_API = "https://seo.alpro-api-service.com/v1/live-data"
BASKETBALL_API = "https://seo.alpro-api-service.com/v1/bb-live-data"
ODDS_API = "https://seo.alpro-api-service.com/v1/live-odds"

OUTPUT_M3U = "playlist.m3u"
GROUP_TITLE = "Gà Vàng 24H"
VN_TZ = timezone(timedelta(hours=7))


def fetch_json(url):
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                "Referer": "https://gavangtvs.com/",
                "Origin": "https://gavangtvs.com",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as e:
        print(f"Lỗi kết nối {url}: {e}")
        return None


def normalize_url(val):
    if not isinstance(val, str):
        return ""
    s = val.strip()
    if not s:
        return ""
    if s.startswith("//"):
        return "https:" + s
    if s.startswith("http://") or s.startswith("https://"):
        return s
    if s.startswith("/"):
        return "https://gavangtvs.com" + s
    return ""


def parse_vn_datetime(raw_time):
    """
    Chuyển timestamp hoặc chuỗi ngày giờ về chuẩn múi giờ Việt Nam (UTC+7).
    """
    if raw_time is None or raw_time == "":
        return None

    # Timestamp (seconds hoặc milliseconds)
    if isinstance(raw_time, (int, float)) or (
        isinstance(raw_time, str) and re.fullmatch(r"\s*\d+(\.\d+)?\s*", raw_time)
    ):
        try:
            ts = float(raw_time)
            if ts > 10**11:
                ts /= 1000.0
            if ts > 10**8:
                return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(VN_TZ)
        except Exception:
            pass

    if isinstance(raw_time, str):
        s = raw_time.strip()
        if not s:
            return None

        # Chuẩn hóa ISO string (có Z hoặc +00:00...)
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                # Nếu API không ghi múi giờ, mặc định là UTC rồi đổi sang +07:00
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(VN_TZ)
        except Exception:
            pass

        now_vn = datetime.now(VN_TZ)
        fmts = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%H:%M %d/%m/%Y",
            "%H:%M %d/%m",
        ]
        for fmt in fmts:
            try:
                dt = datetime.strptime(s, fmt)
                if "%Y" not in fmt:
                    dt = dt.replace(year=now_vn.year)
                # Nếu định dạng không có timezone, coi là UTC rồi +7h
                return dt.replace(tzinfo=timezone.utc).astimezone(VN_TZ)
            except Exception:
                continue

    return None


def format_match_time(raw_time):
    dt = parse_vn_datetime(raw_time)
    if dt:
        return dt.strftime("%H:%M %d/%m")
    return datetime.now(VN_TZ).strftime("%H:%M %d/%m")


def get_status_icon(item, raw_time):
    status = str(
        item.get("status_name")
        or item.get("status")
        or item.get("state")
        or item.get("match_status")
        or ""
    ).upper()

    if status in {"LIVE", "IN_PLAY", "1H", "2H", "HT", "ET", "PEN", "PLAYING", "1", "2", "3", "RUNNING"}:
        return "🟢"
    if item.get("is_live") is True or item.get("live") is True:
        return "🟢"

    dt = parse_vn_datetime(raw_time)
    if dt and datetime.now(VN_TZ) >= dt:
        return "🟢"

    return "🔴"


def extract_team_name(team_obj):
    if not team_obj:
        return ""
    if isinstance(team_obj, str):
        s = team_obj.strip()
        return "" if s.startswith("http") else s
    if isinstance(team_obj, dict):
        keys = [
            "name", "team_name", "title", "display_name", "common_name",
            "short_name", "club_name", "seo_name", "name_vi", "vn_name", "name_en", "en_name"
        ]
        for k in keys:
            val = team_obj.get(k)
            if isinstance(val, str) and val.strip() and not val.strip().startswith("http"):
                return val.strip()
        for val in team_obj.values():
            if isinstance(val, str):
                s = val.strip()
                if len(s) > 1 and not s.startswith("http") and not re.fullmatch(r"\d+", s):
                    return s
    return ""


def extract_teams(item):
    home_keys = [
        "home", "home_team", "homeTeam", "team1", "home_info", "homeInfo",
        "host", "home_club", "home_name", "homeName", "home_team_name"
    ]
    away_keys = [
        "away", "away_team", "awayTeam", "team2", "away_info", "awayInfo",
        "guest", "away_club", "away_name", "awayName", "away_team_name"
    ]

    home_raw = next((item.get(k) for k in home_keys if item.get(k)), None)
    away_raw = next((item.get(k) for k in away_keys if item.get(k)), None)

    if (not home_raw or not away_raw) and isinstance(item.get("teams"), (list, dict)):
        teams = item["teams"]
        if isinstance(teams, list) and len(teams) >= 2:
            home_raw = home_raw or teams[0]
            away_raw = away_raw or teams[1]
        elif isinstance(teams, dict):
            home_raw = home_raw or teams.get("home") or teams.get("team1")
            away_raw = away_raw or teams.get("away") or teams.get("team2")

    home = extract_team_name(home_raw)
    away = extract_team_name(away_raw)

    if not home or not away:
        for tk in ["title", "name", "match_name", "matchTitle", "subject", "label", "slug"]:
            tv = item.get(tk)
            if isinstance(tv, str) and tv.strip():
                for sep in [" vs ", " VS ", " Vs ", " v ", " - ", " – ", " — "]:
                    if sep in tv:
                        parts = [p.strip() for p in tv.split(sep) if p.strip()]
                        if len(parts) >= 2:
                            if not home:
                                home = parts[0]
                            if not away:
                                away = parts[1]
                            break
                if home and away:
                    break

    return home or "Đội Nhà", away or "Đội Khách", home_raw, away_raw


def extract_logo(item, home_raw, away_raw):
    logo_keys = ["logo", "image", "img", "flag", "badge", "icon", "avatar", "thumb", "thumbnail", "url"]
    direct_keys = [
        "home_logo", "homeLogo", "home_icon", "homeIcon", "home_flag", "home_image", "team1_logo",
        "away_logo", "awayLogo", "away_icon", "awayIcon", "away_flag", "away_image", "team2_logo",
        "match_logo", "cover"
    ]

    for obj in [home_raw, away_raw]:
        if isinstance(obj, dict):
            for k in logo_keys:
                u = normalize_url(obj.get(k))
                if u:
                    return u
        elif isinstance(obj, str):
            u = normalize_url(obj)
            if u:
                return u

    for k in direct_keys:
        u = normalize_url(item.get(k))
        if u:
            return u

    for k in logo_keys:
        u = normalize_url(item.get(k))
        if u:
            return u

    return ""


def collect_match_dicts(node, found=None):
    """Dò đệ quy để tìm mọi dict chứa match_id / id trận đấu."""
    if found is None:
        found = []
    if isinstance(node, list):
        for elem in node:
            collect_match_dicts(elem, found)
    elif isinstance(node, dict):
        has_id = any(k in node for k in ("match_id", "matchId", "event_id"))
        has_match_fields = any(
            k in node for k in ("home", "home_team", "away", "away_team", "start_time", "match_time", "title", "name")
        )
        if has_id or (has_match_fields and "id" in node):
            found.append(node)
        for v in node.values():
            if isinstance(v, (dict, list)):
                collect_match_dicts(v, found)
    return found


def build_odds_map(odds_data):
    """Tạo dict tra cứu nhanh theo match_id từ /v1/live-odds."""
    odds_map = {}
    if not isinstance(odds_data, dict):
        return odds_map
    items = odds_data.get("live_odds")
    if not isinstance(items, list):
        return odds_map

    for entry in items:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("match_id") or "").strip()
        if not mid:
            continue
        raw_odds = entry.get("odds")
        parsed_odds = {}
        if isinstance(raw_odds, str) and raw_odds.strip():
            try:
                parsed_odds = json.loads(raw_odds)
            except Exception:
                parsed_odds = {}
        elif isinstance(raw_odds, dict):
            parsed_odds = raw_odds
        odds_map[mid] = parsed_odds
    return odds_map


def parse_matches(data, odds_map):
    results = []
    match_list = collect_match_dicts(data)
    if not match_list:
        return results

    default_casters = [
        "CRIS", "Siêu", "KAYTI", "A Long", "Khang Hi",
        "Wem By", "Titan", "Naruto", "Đoàn Dự", "Rio"
    ]

    for idx, item in enumerate(match_list):
        status = str(item.get("status_name") or item.get("status") or "").upper()
        if status in {"FT", "FINISHED", "ENDED"}:
            continue

        match_id = item.get("match_id") or item.get("id") or item.get("matchId") or item.get("event_id")
        format_match_id = str(match_id).strip() if match_id else None
        if not format_match_id:
            continue

        home, away, home_raw, away_raw = extract_teams(item)
        logo = extract_logo(item, home_raw, away_raw)

        raw_time = (
            item.get("start_time")
            or item.get("startTime")
            or item.get("match_time")
            or item.get("matchTime")
            or item.get("timestamp")
            or item.get("time")
            or item.get("kickoff")
        )
        time_str = format_match_time(raw_time)
        status_icon = get_status_icon(item, raw_time)

        caster = str(
            item.get("caster")
            or item.get("commentator")
            or item.get("blv")
            or item.get("caster_name")
            or default_casters[idx % len(default_casters)]
        ).strip()

        results.append({
            "match_id": format_match_id,
            "home": home,
            "away": away,
            "logo": logo,
            "caster": caster,
            "time": time_str,
            "status_icon": status_icon,
            "has_odds": format_match_id in odds_map,
        })

    return results


def generate_m3u():
    football_data = fetch_json(FOOTBALL_API)
    basketball_data = fetch_json(BASKETBALL_API)
    odds_data = fetch_json(ODDS_API)

    # Debug mẫu cấu trúc dữ liệu đầu tiên để dễ kiểm tra nếu còn thiếu field
    if isinstance(football_data, dict):
        print("Top keys FOOTBALL_API:", list(football_data.keys()))
        sample_matches = collect_match_dicts(football_data)
        if sample_matches:
            print("Sample match keys:", list(sample_matches[0].keys()))
            print("Sample match preview:", json.dumps(sample_matches[0], ensure_ascii=False)[:600])

    odds_map = build_odds_map(odds_data)
    print(f"Đã tải {len(odds_map)} mã trận từ /v1/live-odds.")

    matches = []
    matches.extend(parse_matches(football_data, odds_map))
    matches.extend(parse_matches(basketball_data, odds_map))

    seen_ids = set()
    unique_matches = []
    for m in matches:
        if m["match_id"] not in seen_ids:
            seen_ids.add(m["match_id"])
            unique_matches.append(m)

    m3u_lines = ["#EXTM3U", ""]
    total_channels = 0

    for m in unique_matches:
        m_id = m["match_id"]
        home = m["home"]
        away = m["away"]
        logo = m["logo"]
        caster = m["caster"]
        time_str = m["time"]
        status_icon = m["status_icon"]

        streams = [
            ("hls", f"https://playback.livetl002.com/live/{m_id}.m3u8"),
            ("flv", f"https://playback.livetl002.com/live/{m_id}.flv"),
        ]

        for stype, surl in streams:
            title = f"{status_icon} {time_str} {home} vs {away} [{caster}] ({stype})"
            extinf_line = f'#EXTINF:-1 tvg-logo="{logo}" group-title="{GROUP_TITLE}",{title}'
            m3u_lines.append(extinf_line)
            m3u_lines.append(surl)
            m3u_lines.append("")
            total_channels += 1

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {len(unique_matches)} trận ({total_channels} luồng) vào file {OUTPUT_M3U}!")


if __name__ == "__main__":
    generate_m3u()
    = []
    match_list = find_match_list(data)
    if not match_list:
        return results

    default_casters = [
        "CRIS", "Siêu", "KAYTI", "A Long", "Khang Hi",
        "Wem By", "Titan", "Naruto", "Đoàn Dự", "Rio"
    ]

    for idx, item in enumerate(match_list):
        if not isinstance(item, dict):
            continue

        status = str(item.get("status_name") or item.get("status") or "").upper()
        if status in {"FT", "FINISHED", "ENDED"}:
            continue

        match_id = item.get("match_id") or item.get("id") or item.get("matchId") or item.get("event_id")
        format_match_id = str(match_id).strip() if match_id else None
        if not format_match_id:
            continue

        home, away, home_raw, away_raw = extract_teams(item)
        logo = extract_logo(item, home_raw, away_raw)

        raw_time = (
            item.get("start_time")
            or item.get("startTime")
            or item.get("match_time")
            or item.get("matchTime")
            or item.get("timestamp")
            or item.get("time")
            or item.get("kickoff")
        )
        time_str = format_match_time(raw_time)
        status_icon = get_status_icon(item, raw_time)

        base_caster = (
            item.get("caster")
            or item.get("commentator")
            or item.get("blv")
            or item.get("caster_name")
            or default_casters[idx % len(default_casters)]
        )

        stream_entries = extract_streams_and_casters(item, format_match_id, str(base_caster).strip())

        results.append({
            "match_id": format_match_id,
            "home": home,
            "away": away,
            "logo": logo,
            "time": time_str,
            "status_icon": status_icon,
            "streams": stream_entries,
        })

    return results


def generate_m3u():
    football_data = fetch_json(FOOTBALL_API)
    basketball_data = fetch_json(BASKETBALL_API)

    matches = []
    matches.extend(parse_matches(football_data))
    matches.extend(parse_matches(basketball_data))

    m3u_lines = ["#EXTM3U", ""]
    total_channels = 0
    missing_info_count = 0

    for m in matches:
        home = m["home"]
        away = m["away"]
        logo = m["logo"]
        time_str = m["time"]
        status_icon = m["status_icon"]

        if home == "Đội Nhà" or away == "Đội Khách" or not logo:
            missing_info_count += 1

        for caster, surl in m["streams"]:
            ext_tag = "hls" if ".m3u8" in surl.lower() else ("flv" if ".flv" in surl.lower() else "live")
            title = f"{status_icon} {time_str} {home} vs {away} [{caster}] ({ext_tag})"
            extinf_line = f'#EXTINF:-1 tvg-logo="{logo}" group-title="{GROUP_TITLE}",{title}'

            m3u_lines.append(extinf_line)
            m3u_lines.append(surl)
            m3u_lines.append("")
            total_channels += 1

    with open(OUTPUT_M3U, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines).strip() + "\n")

    print(f"Đã cập nhật thành công {len(matches)} trận ({total_channels} luồng) vào file {OUTPUT_M3U}!")
    if missing_info_count:
        print(f"Cảnh báo: có {missing_info_count} trận thiếu tên đội hoặc logo.")


if __name__ == "__main__":
    generate_m3u()
    
