#!/usr/bin/env python3
"""Openmusic-compatible server backed by YouTube Music (via ytmusicapi).

Implements the endpoint/return-type spec from
https://github.com/OatsCG/openmusic-Server-Specs (MIT).

IDs are persistent and stateless:
  TrackID    = YouTube videoId
  PlaybackID = videoId + 'c' (clean) / 'e' (explicit)
  AlbumID    = YouTube Music browseId (MPREb_...)
  ArtistID   = YouTube channelId (UC...)
"""
import difflib
import subprocess
import threading
import sys
import urllib.request
import json
import os
import re
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from ytmusicapi import YTMusic

yt = YTMusic()
_cache = {}
_locks = {}
CACHE_TTL = 600


def cached(key, fn, ttl=CACHE_TTL):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    lock = _locks.setdefault(key, threading.Lock())
    with lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        val = fn()
        _cache[key] = (time.time(), val)
        return val


def artwork(thumbs):
    """Demo server returns the lh3.googleusercontent.com token only."""
    if not thumbs:
        return ""
    url = thumbs[-1].get("url", "")
    m = re.match(r"https://(?:lh3|yt3)\.googleusercontent\.com/([^=]+)", url)
    return m.group(1) if m else url


def parse_count(s):
    if not s:
        return 0
    if isinstance(s, (int, float)):
        return int(s)
    s = str(s).replace(",", "").strip()
    m = re.match(r"([\d.]+)\s*([KMB])?", s, re.I)
    if not m:
        return 0
    n = float(m.group(1))
    mult = {"K": 1e3, "M": 1e6, "B": 1e9}.get((m.group(2) or "").upper(), 1)
    return int(n * mult)


def artist_obj(a, thumbs=None, subscribers=0):
    return {
        "ArtistID": a.get("id") or a.get("browseId") or "",
        "Name": a.get("name") or a.get("artist") or "",
        "Profile_Photo": artwork(thumbs) if thumbs else "",
        "Subscribers": parse_count(subscribers),
    }


def album_obj(al, fallback_artist=None):
    artists = [artist_obj(a) for a in al.get("artists") or []]
    if not artists and fallback_artist:
        artists = [fallback_artist]
    return {
        "AlbumID": al.get("browseId") or al.get("id") or "",
        "Title": al.get("title") or al.get("name") or "",
        "Artwork": artwork(al.get("thumbnails")),
        "AlbumType": al.get("type") or "Album",
        "Year": int(al.get("year") or 0),
        "Artists": artists,
    }


def duration_seconds(t):
    if t.get("duration_seconds"):
        return int(t["duration_seconds"])
    d = t.get("duration") or ""
    parts = str(d).split(":")
    try:
        secs = 0
        for p in parts:
            secs = secs * 60 + int(p)
        return secs
    except ValueError:
        return 0


def track_obj(t, index=0, album=None):
    vid = t.get("videoId") or ""
    artists = [artist_obj(a) for a in t.get("artists") or []]
    if album is None:
        al = t.get("album") or {}
        if al.get("id"):
            album = album_obj(
                {"browseId": al["id"], "title": al.get("name"),
                 "thumbnails": t.get("thumbnails"), "type": "Album"},
                fallback_artist=artists[0] if artists else None)
        else:
            album = {
                "AlbumID": "single:" + vid,
                "Title": t.get("title") or "",
                "Artwork": artwork(t.get("thumbnails")),
                "AlbumType": "Single",
                "Year": 0,
                "Artists": artists,
            }
    explicit = bool(t.get("isExplicit"))
    return {
        "TrackID": vid,
        "Title": t.get("title") or "",
        "Playback_Clean": (vid + "c") if vid else None,
        "Playback_Explicit": (vid + "e") if (vid and explicit) else None,
        "Length": duration_seconds(t),
        "Index": index,
        "Views": parse_count(t.get("views")),
        "Album": album,
        "Features": [],
    }


def do_search(q):
    def run():
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=3) as ex:
            f_songs = ex.submit(yt.search, q, filter="songs", limit=20)
            f_albums = ex.submit(yt.search, q, filter="albums", limit=10)
            f_artists = ex.submit(yt.search, q, filter="artists", limit=10)
            songs, albums, artists = (f_songs.result(), f_albums.result(),
                                      f_artists.result())
        return {
            "Tracks": [track_obj(t, i) for i, t in enumerate(songs)
                       if t.get("videoId")],
            "Albums": [album_obj(a) for a in albums
                       if (a.get("type") or "Album") != "Single"],
            "Singles": [album_obj(a) for a in albums
                        if (a.get("type") or "") == "Single"],
            "Artists": [artist_obj(
                {"id": a.get("browseId"), "name": a.get("artist")},
                thumbs=a.get("thumbnails"),
                subscribers=a.get("subscribers")) for a in artists],
        }
    return cached(("search", q), run, ttl=3600)


def do_album(album_id):
    if album_id.startswith("single:"):
        vid = album_id.split(":", 1)[1]
        song = cached(("song", vid), lambda: yt.get_song(vid))
        d = song.get("videoDetails", {})
        t = {"videoId": vid, "title": d.get("title"),
             "duration_seconds": int(d.get("lengthSeconds") or 0),
             "artists": [{"name": d.get("author"), "id": d.get("channelId")}],
             "thumbnails": d.get("thumbnail", {}).get("thumbnails"),
             "views": d.get("viewCount")}
        alb = track_obj(t)["Album"]
        alb["Tracks"] = [track_obj(t, 0, album=dict(alb))]
        alb["Features"] = []
        return alb

    def run():
        al = yt.get_album(album_id)
        base = album_obj({**al, "browseId": album_id})
        inner = dict(base)
        base["Tracks"] = [track_obj(t, i, album=inner)
                          for i, t in enumerate(al.get("tracks") or [])
                          if t.get("videoId")]
        base["Features"] = []
        return base
    return cached(("album", album_id), run)


def do_artist(artist_id):
    def run():
        ar = yt.get_artist(artist_id)
        me = artist_obj({"id": artist_id, "name": ar.get("name")},
                        thumbs=ar.get("thumbnails"),
                        subscribers=ar.get("subscribers"))
        def shelf(key):
            sec = ar.get(key) or {}
            return [album_obj({**a, "artists": [{"name": ar.get("name"),
                                                 "id": artist_id}]})
                    for a in sec.get("results") or []]
        songs = (ar.get("songs") or {}).get("results") or []
        return {
            **me,
            "Albums": shelf("albums"),
            "Singles": shelf("singles"),
            "Tracks": [track_obj(t, i) for i, t in enumerate(songs)
                       if t.get("videoId")],
        }
    return cached(("artist", artist_id), run)


EXPLORE_SHELVES = [
    ("New releases", "new album releases 2026"),
    ("Top in: Pop", "pop album"),
    ("Top in: Rock", "rock album"),
    ("Top in: Hip-Hop", "hip hop album"),
    ("Top in: R&B", "r&b album"),
    ("Top in: Electronic", "electronic dance album"),
    ("Top in: Jazz", "jazz album"),
    ("Top in: Classical", "classical album"),
    ("Top in: Mandopop", "mandopop album"),
    ("Top in: K-Pop", "k-pop album"),
    ("Vibes: Chill", "chill vibes album"),
    ("Vibes: Focus", "focus study album"),
    ("Vibes: Workout", "workout energy album"),
    ("Vibes: Night Drive", "night drive album"),
]


def do_explore():
    def run():
        from concurrent.futures import ThreadPoolExecutor
        def shelf(item):
            title, query = item
            try:
                results = yt.search(query, filter="albums", limit=12)
            except Exception as e:
                print("explore shelf failed:", title, e, flush=True)
                return None
            albums = [album_obj(a) for a in results
                      if a.get("browseId")]
            return {"Title": title, "Albums": albums} if albums else None
        with ThreadPoolExecutor(max_workers=7) as ex:
            shelves = [x for x in ex.map(shelf, EXPLORE_SHELVES) if x]
        return {"Shelves": shelves}
    return cached(("explore",), run, ttl=3600)


def do_exact(song, album, artist):
    q = " ".join(x for x in [song, artist] if x)
    results = cached(("exact", q),
                     lambda: yt.search(q, filter="songs", limit=5))
    tracks = []
    for i, t in enumerate(results):
        if not t.get("videoId"):
            continue
        obj = track_obj(t, i)
        obj["titleScore"] = difflib.SequenceMatcher(
            None, song.lower(), obj["Title"].lower()).ratio()
        obj["albumScore"] = difflib.SequenceMatcher(
            None, album.lower(), obj["Album"]["Title"].lower()).ratio()
        names = ", ".join(a["Name"] for a in obj["Album"]["Artists"])
        obj["artistScore"] = difflib.SequenceMatcher(
            None, artist.lower(), names.lower()).ratio()
        tracks.append(obj)
    return {"Tracks": tracks}


def _extract_client(vid, client, proxy=None):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "socket_timeout": 10,
            "js_runtimes": {"node": {}},
            "extractor_args": {"youtube": {"player_client": [client]}}}
    if proxy:
        opts["proxy"] = proxy
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(
            "https://www.youtube.com/watch?v=" + vid, download=False)
    fmts = [f for f in info.get("formats") or []
            if f.get("url") and f.get("acodec") not in (None, "none")]
    if not fmts:
        raise RuntimeError("no formats for " + client)
    # Prefer low-bitrate m4a: volunteer-node bandwidth is the bottleneck,
    # 48-64kbps downloads ~2-3x faster than 128kbps with acceptable quality.
    fmts.sort(key=lambda f: (f.get("vcodec") in (None, "none"),
                             f.get("ext") == "m4a",
                             -abs((f.get("abr") or 128) - 64)))
    print("stream client ok:", client, fmts[-1].get("format_id"),
          fmts[-1].get("ext"), flush=True)
    return (fmts[-1]["url"],
            fmts[-1].get("http_headers")
            or info.get("http_headers") or {})


def extractor_service_url(vid):
    base = os.environ.get("EXTRACTOR_URL", "").rstrip("/")
    if not base:
        raise RuntimeError("no extractor service configured")
    req = urllib.request.Request(base + "/streams/" + vid)
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    streams = [a for a in data.get("audioStreams") or [] if a.get("url")]
    if not streams:
        raise RuntimeError("extractor service returned no streams")
    streams.sort(key=lambda a: ("M4A" in str(a.get("format", "")),
                                a.get("bitrate") or 0))
    print("stream extractor-service ok:", streams[-1].get("format"),
          flush=True)
    return streams[-1]["url"], {}


def extract_audio_url(vid):
    last = None
    if os.environ.get("USE_VPNGATE"):
        for port in (7890, 7891, 7892, 7891, 7892):
            client = "visionos"
            try:
                url, hdrs = _extract_client(
                    vid, client, proxy=f"socks5h://127.0.0.1:{port}")
                return url, hdrs, port
            except Exception as e:
                last = e
                print("stream vpngate client failed:", client,
                      str(e)[:100], flush=True)
    try:
        url, hdrs = extractor_service_url(vid)
        return url, hdrs, None
    except Exception as e:
        last = e
        print("stream extractor-service failed:", str(e)[:120],
              flush=True)
    for client in ("visionos", "web_embedded", "visionos",
                   "web_embedded", "mweb", "tv"):
        try:
            return _extract_client(vid, client)
        except Exception as e:
            last = e
            print("stream client failed:", client, str(e)[:100],
                  flush=True)
            time.sleep(1)
    raise last


def _warm():
    while True:
        try:
            do_explore()
        except Exception as e:
            print("warm explore failed:", e, flush=True)
        time.sleep(1800)


class CurlResponse:
    def __init__(self, proc, status, headers):
        self.proc = proc
        self.status = status
        self.headers = headers
    def read(self, n=-1):
        return self.proc.stdout.read(n)
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        self.proc.kill()


def curl_proxy_open(url, headers, port=7890):
    cmd = ["curl", "-sS", "--max-time", "300", "-x",
           f"socks5h://127.0.0.1:{port}", "-D", "-"]
    for k, v in headers.items():
        cmd += ["-H", f"{k}: {v}"]
    cmd.append(url)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL)
    status = 0
    hdrs = {}
    while True:
        line = proc.stdout.readline().decode("latin-1").strip()
        if not line:
            break
        if line.startswith("HTTP/"):
            status = int(line.split()[1])
            hdrs = {}
        elif ":" in line:
            k, v = line.split(":", 1)
            hdrs[k.strip()] = v.strip()
    if status >= 400:
        proc.kill()
        raise urllib.error.HTTPError(url, status, "curl proxy", hdrs, None)
    return CurlResponse(proc, status, hdrs)


AUDIO_DIR = "/tmp/audio"
_downloading = set()
_dl_lock = threading.Lock()


def audio_path(vid):
    return os.path.join(AUDIO_DIR, vid + ".m4a")


def download_audio(vid):
    """Download full audio via the same proxy into a disk cache."""
    path = audio_path(vid)
    if os.path.exists(path) and os.path.getsize(path) > 100000:
        return path
    with _dl_lock:
        if vid in _downloading:
            return None
        _downloading.add(vid)
    try:
        os.makedirs(AUDIO_DIR, exist_ok=True)
        url, fmt_headers, proxy_port = cached(
            ("stream", vid), lambda: extract_audio_url(vid), ttl=18000)
        tmp = path + ".part"
        cmd = ["curl", "-sS", "--max-time", "300", "-o", tmp]
        if proxy_port:
            cmd += ["-x", f"socks5h://127.0.0.1:{proxy_port}"]
        for k, v in fmt_headers.items():
            cmd += ["-H", f"{k}: {v}"]
        cmd.append(url)
        subprocess.run(cmd, check=True, capture_output=True)
        if os.path.getsize(tmp) > 100000:
            os.rename(tmp, path)
            print("audio cached", vid, os.path.getsize(path), flush=True)
            return path
    except Exception as e:
        print("audio download failed", vid, str(e)[:120], flush=True)
    finally:
        with _dl_lock:
            _downloading.discard(vid)
    return None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, fmt, *args):
        print("%s %s" % (self.command, self.path), flush=True)

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve_file(self, path):
        size = os.path.getsize(path)
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        if rng.startswith("bytes="):
            try:
                s, _, e = rng[6:].partition("-")
                start = int(s) if s else 0
                end = int(e) if e else size - 1
            except ValueError:
                pass
        end = min(end, size - 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", "audio/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if rng:
            self.send_header("Content-Range",
                             f"bytes {start}-{end}/{size}")
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def proxy_stream(self, vid):
        path = audio_path(vid)
        if os.path.exists(path) and os.path.getsize(path) > 100000:
            return self.serve_file(path)
        # Wait for the full download so playback is smooth and the
        # player sees a complete file with correct duration.
        import time as _time
        deadline = _time.time() + 90
        while _time.time() < deadline:
            if download_audio(vid):
                return self.serve_file(path)
            if os.path.exists(path) and os.path.getsize(path) > 100000:
                return self.serve_file(path)
            _time.sleep(2)
        for attempt in range(2):
            url, fmt_headers, proxy_port = cached(("stream", vid),
                                      lambda: extract_audio_url(vid), ttl=18000)
            headers = dict(fmt_headers)
            headers.setdefault("User-Agent", "Mozilla/5.0")
            if self.headers.get("Range"):
                headers["Range"] = self.headers["Range"]
            req = urllib.request.Request(url, headers=headers)
            try:
                if proxy_port:
                    r = curl_proxy_open(url, headers, proxy_port)
                else:
                    r = urllib.request.urlopen(req, timeout=30)
                break
            except urllib.error.HTTPError as e:
                print("stream proxy HTTP", e.code, "attempt", attempt,
                      flush=True)
                _cache.pop(("stream", vid), None)
                if attempt == 1:
                    self.pipe_ytdlp(vid)
                    return
        with r:
            self.send_response(r.status)
            for h in ("Content-Type", "Content-Length", "Content-Range",
                      "Accept-Ranges"):
                if r.headers.get(h):
                    self.send_header(h, r.headers[h])
            self.end_headers()
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def pipe_ytdlp(self, vid):
        """Fallback: let yt-dlp's own downloader fetch and pipe audio."""
        for client in ("visionos", "web_embedded", "mweb", "tv",
                       "web_safari", "android_vr"):
            proc = subprocess.Popen(
                [sys.executable, "-m", "yt_dlp", "--no-warnings",
                 "--proxy", "socks5h://127.0.0.1:7890",
                 "--js-runtimes", "node",
                 "--extractor-args",
                 "youtube:player_client=" + client,
                 "-f", "bestaudio/best", "-o", "-",
                 "https://www.youtube.com/watch?v=" + vid],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            first = proc.stdout.read(65536)
            if first:
                print("stream pipe ok:", client, flush=True)
                self.send_response(200)
                self.send_header("Content-Type", "audio/mp4")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(first)
                while True:
                    chunk = proc.stdout.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                proc.wait()
                return
            err = proc.stderr.read().decode(errors="replace")
            print("stream pipe failed:", client, err[-200:], flush=True)
            proc.wait()
        raise RuntimeError("yt-dlp pipe failed for all clients")

    def do_GET(self):
        u = urlparse(self.path)
        p = parse_qs(u.query)
        q = lambda k: (p.get(k) or [""])[0]
        try:
            if u.path == "/status":
                self.send_json({
                    "online": True,
                    "title": "Nova Studio Openmusic",
                    "body": "Personal Openmusic-compatible server backed by YouTube Music.",
                    "footer": "",
                    "om_verify": "",
                })
            elif u.path == "/search":
                self.send_json(do_search(q("q")))
            elif u.path == "/quick":
                res = cached(("quick", q("q")),
                             lambda: yt.search(q("q"), filter="songs",
                                               limit=5))
                self.send_json({"Tracks": [track_obj(t, i)
                                           for i, t in enumerate(res[:5])
                                           if t.get("videoId")]})
            elif u.path == "/album":
                self.send_json(do_album(q("id")))
            elif u.path == "/artist":
                self.send_json(do_artist(q("id")))
            elif u.path == "/playback":
                pid = q("id")
                vid = pid[:-1] if pid.endswith(("c", "e")) else pid
                host = self.headers.get("Host", "")
                self.send_json({"PlaybackID": pid, "YT_Video_ID": vid,
                                "YT_Audio_ID": vid,
                                "Playback_Audio_URL":
                                    "https://%s/stream/%s.m4a" % (host, vid)})
                threading.Thread(target=download_audio, args=(vid,),
                                 daemon=True).start()
            elif u.path == "/exact":
                self.send_json(do_exact(q("song"), q("album"), q("artist")))
            elif u.path == "/explore":
                self.send_json(do_explore())
            elif u.path == "/stream":
                self.proxy_stream(q("id"))
            elif u.path.startswith("/stream/"):
                self.proxy_stream(u.path.split("/")[2].rsplit(".", 1)[0])
            elif u.path in ("/playlistinfo", "/playlisttracks"):
                out = {"name": "", "description": "", "artwork": "",
                       "playlistID": q("id")}
                if u.path == "/playlisttracks":
                    out["tracks"] = []
                self.send_json(out)
            else:
                self.send_json({"error": "not found"}, 404)
        except Exception as e:  # keep the app from hanging on upstream errors
            print("ERROR", u.path, repr(e), flush=True)
            self.send_json({"error": str(e)}, 502)


if __name__ == "__main__":
    threading.Thread(target=lambda: _warm(), daemon=True).start()
    port = int(os.environ.get("PORT", "6969"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
