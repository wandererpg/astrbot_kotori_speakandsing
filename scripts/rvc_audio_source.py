"""Multi-source audio downloader for NetEase Cloud Music IDs and Bilibili BV/av IDs."""

import json
import os
import re
import subprocess
import tempfile
import requests

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
_BILI_HEADERS = {
    "User-Agent": _UA,
    "Referer": "https://www.bilibili.com/",
}
_AUDIO_MAGIC = (
    b"ID3",
    b"\xff\xfb",
    b"\xff\xfa",
    b"\xff\xf3",
    b"\xff\xf2",
    b"fLaC",
    b"OggS",
    b"RIFF",
)
_MIN_BYTES_DIRECT = 1_000_000
_MIN_BYTES_ANY = 64 * 1024

_BV_PATTERN = re.compile(r"BV[0-9A-Za-z]{10}", re.IGNORECASE)
_AV_PATTERN = re.compile(r"(?:^|[^0-9A-Za-z])av(\d+)", re.IGNORECASE)


def _log(msg: str) -> None:
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(msg.encode("gbk", "replace").decode("gbk", "replace"), flush=True)


def _measure_seconds_ffprobe(content: bytes) -> float:
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as tf:
            tf.write(content)
            tmp_path = tf.name
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                tmp_path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return float(res.stdout.strip()) if res.returncode == 0 and res.stdout.strip() else 0.0
    except Exception:
        return 0.0
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _looks_like_audio(content: bytes, min_seconds: float = 40.0) -> bool:
    if len(content) < _MIN_BYTES_ANY:
        return False
    is_audio = content[:4].startswith(_AUDIO_MAGIC) or content[4:8] == b"ftyp"
    if not is_audio:
        return False
    if len(content) >= _MIN_BYTES_DIRECT:
        return True
    seconds = _measure_seconds_ffprobe(content)
    if seconds >= min_seconds:
        _log(f"[audio_source] Short audio accepted ({seconds:.1f}s, {len(content)/1024:.0f} KB)")
        return True
    _log(f"[audio_source] Rejected short/preview clip ({seconds:.1f}s, {len(content)/1024:.0f} KB)")
    return False


def _get_bytes(url: str, timeout: int = 60, headers: dict | None = None) -> bytes:
    merged = {"User-Agent": _UA}
    if headers:
        merged.update(headers)
    resp = requests.get(url, headers=merged, timeout=timeout, allow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.content


def _get_json(url: str, timeout: int = 30):
    resp = requests.get(url, headers={"User-Agent": _UA}, timeout=timeout, allow_redirects=True)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    return resp.json()


def _pick_url(payload) -> str:
    if not payload:
        return ""
    if isinstance(payload, str):
        return payload if payload.startswith("http") else ""
    if isinstance(payload, list):
        for item in payload:
            found = _pick_url(item)
            if found:
                return found
        return ""
    if isinstance(payload, dict):
        for key in ("url", "music_url", "src", "play_url"):
            val = payload.get(key)
            if isinstance(val, str) and val.startswith("http"):
                return val
        for key in ("data", "result", "song", "songs"):
            if key in payload:
                found = _pick_url(payload[key])
                if found:
                    return found
    return ""


def _source_meting_qijieya(song_id: str) -> bytes:
    return _get_bytes(
        f"https://api.qijieya.cn/meting/?server=netease&type=url&id={song_id}", timeout=120
    )


def _source_gdstudio(song_id: str) -> bytes:
    payload = _get_json(
        f"https://music-api.gdstudio.xyz/api.php?types=url&source=netease&id={song_id}&br=320"
    )
    link = _pick_url(payload)
    if not link:
        raise RuntimeError("No direct URL: " + json.dumps(payload, ensure_ascii=False)[:120])
    return _get_bytes(link, timeout=120)


def _source_91vrchat(song_id: str) -> bytes:
    return _get_bytes(
        f"https://biliplayer.91vrchat.com/player/?url=https://music.163.com/song?id={song_id}",
        timeout=90,
    )


def _source_meting(song_id: str) -> bytes:
    return _get_bytes(
        f"https://api.injahow.cn/meting/?server=netease&type=url&id={song_id}", timeout=90
    )


def _source_outer(song_id: str) -> bytes:
    return _get_bytes(
        f"https://music.163.com/song/media/outer/url?id={song_id}.mp3", timeout=90
    )


def _source_vkeys(song_id: str) -> bytes:
    payload = _get_json(f"https://api.vkeys.cn/v2/music/netease?id={song_id}")
    link = _pick_url(payload)
    if not link:
        raise RuntimeError("No direct URL: " + json.dumps(payload, ensure_ascii=False)[:120])
    return _get_bytes(link, timeout=90)


_NETEASE_SOURCES = (
    ("meting-qijieya", _source_meting_qijieya),
    ("gdstudio", _source_gdstudio),
    ("91vrchat", _source_91vrchat),
    ("meting", _source_meting),
    ("outer", _source_outer),
    ("vkeys", _source_vkeys),
)


def _bili_get(url: str, params: dict, timeout: int = 30):
    resp = requests.get(url, params=params, headers=_BILI_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}")
    payload = resp.json()
    if payload.get("code") != 0:
        raise RuntimeError(f"code={payload.get('code')} {str(payload.get('message'))[:60]}")
    return payload.get("data") or {}


def _bili_download_audio(bvid: str) -> bytes:
    params = {"bvid": bvid} if bvid.lower().startswith("bv") else {"aid": bvid[2:]}
    info = _bili_get("https://api.bilibili.com/x/web-interface/view", params)
    real_bvid = info.get("bvid")
    cid = info.get("cid")
    if not real_bvid or not cid:
        raise RuntimeError("Bilibili video info missing bvid/cid")

    problems = []
    try:
        data = _bili_get(
            "https://api.bilibili.com/x/player/playurl",
            {"bvid": real_bvid, "cid": int(cid), "fnval": 16, "fnver": 0, "fourk": 1},
        )
        audios = (data.get("dash") or {}).get("audio") or []
        if not audios:
            raise RuntimeError("No dash audio streams")
        best = max(audios, key=lambda item: item.get("bandwidth") or 0)
        url = best.get("baseUrl") or best.get("base_url")
        if not url:
            raise RuntimeError("Missing dash audio URL")
        content = _get_bytes(url, timeout=180, headers=_BILI_HEADERS)
        if _looks_like_audio(content, min_seconds=5.0):
            _log(f"[audio_source] Bilibili dash hit ({best.get('bandwidth')} bps, {len(content)/1024/1024:.1f} MB)")
            return content
        problems.append(f"dash: invalid audio ({len(content)} bytes)")
    except Exception as err:
        problems.append(f"dash: {err}")

    try:
        data = _bili_get(
            "https://api.bilibili.com/x/player/playurl",
            {"bvid": real_bvid, "cid": int(cid), "fnval": 0, "fnver": 0, "fourk": 0},
        )
        durl = data.get("durl") or []
        if not durl:
            raise RuntimeError("No durl segments")
        content = _get_bytes(durl[0]["url"], timeout=180, headers=_BILI_HEADERS)
        if _looks_like_audio(content, min_seconds=5.0):
            _log(f"[audio_source] Bilibili durl hit ({len(content)/1024/1024:.1f} MB)")
            return content
        problems.append(f"durl: invalid audio ({len(content)} bytes)")
    except Exception as err:
        problems.append(f"durl: {err}")

    raise RuntimeError("Bilibili audio download failed -> " + " | ".join(problems))


def extract_bilibili_id(text: str) -> str | None:
    text = str(text or "").strip()
    m = _BV_PATTERN.search(text)
    if m:
        return "BV" + m.group(0)[2:]
    m = _AV_PATTERN.search(text)
    if m:
        return "av" + m.group(1)
    return None


def normalize_song_id(raw: str) -> str:
    s = str(raw or "").strip()
    if not s:
        raise ValueError("Empty song identifier")
    if os.path.isfile(s):
        return s
    bili_id = extract_bilibili_id(s)
    if bili_id:
        return bili_id
    if s.startswith("http"):
        m = re.search(r"[?&]id=(\d+)", s)
        if m:
            return m.group(1)
        raise ValueError(f"Unrecognized music URL: {s}")
    if s.isdigit():
        return s
    raise ValueError(f"Unrecognized song identifier: {s!r}")


def fetch_song_audio(song_id: str) -> bytes:
    song_id = normalize_song_id(song_id)
    if os.path.isfile(song_id):
        with open(song_id, "rb") as f:
            return f.read()

    if song_id.lower().startswith(("bv", "av")):
        _log(f"[audio_source] Downloading Bilibili audio: {song_id}")
        return _bili_download_audio(song_id)

    _log(f"[audio_source] Downloading NetEase song: {song_id}")
    problems = []
    for name, fetcher in _NETEASE_SOURCES:
        try:
            content = fetcher(song_id)
        except Exception as err:
            problems.append(f"{name}: {err}")
            _log(f"[audio_source] Source {name} failed: {err}")
            continue
        if not _looks_like_audio(content, min_seconds=40.0):
            problems.append(f"{name}: invalid/preview ({len(content)} bytes)")
            continue
        _log(f"[audio_source] Source {name} hit ({len(content)/1024/1024:.2f} MB)")
        return content

    raise RuntimeError("All NetEase download sources failed -> " + " | ".join(problems))
