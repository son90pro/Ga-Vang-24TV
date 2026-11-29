import json
import urllib.request
from datetime import datetime, timezone, timedelta

# Hai endpoint chính thức của hệ thống API gốc
FOOTBALL_API = "https://seo.alpro-api-service.com/v1/live-data"
BASKETBALL_API = "https://seo.alpro-api-service.com/v1/bb-live-data"
OUTPUT_M3U = "playlist.m3u"
GROUP_TITLE = "Gà Vàng 24H"


def fetch_json(url):
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Android 16; Mobile; rv:158.0) Gecko/158.0 Firefox/158.0",
                "Referer": "https://gavangtvs.com/"
            }
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as e:
        print(f"Lỗi kết nối {url}: {e}")
        return None


def format_match_time(timestamp):
    """Chuyển đổi timestamp sang định dạng HH:MM DD/MM (VD: 19:00 29/11)"""
    vn_tz = timezone(timedelta(hours=7))
    if timestamp:
        try:
            ts = int(float(timestamp))
            # Nếu timestamp ở dạng milliseconds (13 chữ số) thì chia 1000
            if ts > 10**11:
                ts = ts // 1000
            dt = datetime.fromtimestamp(ts, vn_tz)
            return dt.strftime("%H:%M %d/%m")
        except Exception:
            pass
    return datetime.now(vn_tz).strftime("%H:%M %d/%m")


def get_status_icon(item, time_str):
    """Chấm xanh 🟢 nếu đang live/đã đá, chấm đỏ 🔴 nếu sắp diễn ra"""
    status = str(item.get("status_name") or item.get("status") or item.get("state") or "").upper()
    if status in {"LIVE", "IN_PLAY", "1H", "2H", "HT", "ET", "PEN", "PLAYING", "1", "2", "3"}:
        return "🟢"
    if item.get("is_live") is True or item.get("live") is True:
        return "🟢"

    # Dự phòng so sánh thời gian hiện tại với giờ trận đấu
    vn_tz = timezone(timedelta(hours=7))
    now = datetime.now(vn_tz)
    try:
        match_dt = datetime.strptime(f"{time_str}/{now.year}", "%H:%M %d/%m/%Y").replace(tzinfo=vn_tz)
        if now >= match_dt:
            return "🟢"
    except Exception:
        pass

    return "🔴"


def extract_team_name(team_obj):
    """Bóc tách tên đội bóng từ chuỗi hoặc dict"""
    if not team_obj:
        return ""
    if isinstance(team_obj, str):
        return team_obj.strip()
    if isinstance(team_obj, dict):
        for k in ["name", "team_name", "title", "seo_name", "short_name", "common_name", "display_name", "club_name"]:
            val = team_obj.get(k)
            if isinstance(val, str) and val.strip():
                return val.strip()
        for val in team_obj.values():
            if isinstance(val, str) and len(val.strip()) > 1 and not val.startswith("http"):
                return val.strip()
    return ""


def extract_logo(item, home_raw, away_raw):
    """Trích xuất logo từ item hoặc các object đội bóng"""
    for obj in [home_raw, away_raw, item]:
        if isinstance(obj, dict):
            for k in ["logo", "image", "flag", "badge", "icon", "url"]:
                v = obj.get(k)
                if isinstance(v, str) and v.startswith("http"):
                    return v.strip()
        elif isinstance(obj, str) and obj.startswith("http"):
            return obj.strip()
    return ""


def extract_streams_and_casters(item, match_id, default_caster):
    """
    Trích xuất danh sách (caster, stream_url) từ API nếu có nhiều luồng,
    hoặc tạo mặc định từ match_id.
    """
    entries = []

    raw_streams = (
        item.get("streams")
        or item.get("play_urls")
        or item.get("links")
        or item.get("channels")
        or item.get("casters")
    )

    if isinstance(raw_streams, list) and raw_streams:
        for s in raw_streams:
            if isinstance(s, dict):
                caster = (
                    s.get("caster")
                    or s.get("commentator")
                    or s.get("blv")
                    or s.get("name")
                    or default_caster
                )
                url = (
                    s.get("url")
                    or s.get("m3u8")
                    or s.get("hls")
                    or s.get("flv")
                    or s.get("play_url")
                )
                if isinstance(url, str) and url.startswith("http"):
                    entries.append((str(caster).strip(), url.strip()))
            elif isinstance(s, str) and s.startswith("http"):
                entries.append((default_caster, s.strip()))

    if entries:
        return entries

    # Mặc định sinh link HLS (.m3u8) và FLV (.flv) theo match_id
    return [
        (default_caster, f"https://playback.livetl002.com/live/{match_id}.m3u8"),
        (default_caster, f"https://playback.livetl002.com/live/{match_id}.flv"),
    ]


def parse_matches(data):
    results = []
    if not data:
        return results

    match_list = []
    if isinstance(data, dict):
        for _, v in data.items():
            if isinstance(v, list):
                match_list = v
                break
    elif isinstance(data, list):
        match_list = data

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

        match_id = item.get("match_id") or item.get("id") or item.get("matchId")
        format_match_id = str(match_id).strip() if match_id else None
        if not format_match_id:
            continue

        home_raw = item.get("home") or item.get("home_team") or item.get("team1") or item.get("home_name") or item.get("home_info")
        away_raw = item.get("away") or item.get("away_team") or item.get("team2") or item.get("away_name") or item.get("away_info")

        home = extract_team_name(home_raw)
        away = extract_team_name(away_raw)

        if not home or not away:
            for tk in ["title", "name", "match_name", "slug", "home_title", "away_title"]:
                tv = item.get(tk)
                if isinstance(tv, str):
                    for sep in [" vs ", " VS ", " Vs ", " - "]:
                        if sep in tv:
                            parts = tv.split(sep)
                            if len(parts) >= 2:
                                if not home:
                                    home = parts[0].strip()
                                if not away:
                                    away = parts[1].strip()
                                break
                    if home and away:
                        break

        home = home or "Đội Nhà"
        away = away or "Đội Khách"
        logo = extract_logo(item, home_raw, away_raw)

        raw_time = item.get("start_time") or item.get("time") or item.get("match_time") or item.get("timestamp")
        time_str = format_match_time(raw_time)
        status_icon = get_status_icon(item, time_str)

        base_caster = (
            item.get("caster")
            or item.get("commentator")
            or item.get("blv")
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

    for m in matches:
        home = m["home"]
        away = m["away"]
        logo = m["logo"]
        time_str = m["time"]
        status_icon = m["status_icon"]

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


if __name__ == "__main__":
    generate_m3u()
    
