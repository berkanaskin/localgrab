#!/usr/bin/env python3
"""localgrab server: a small local bridge between the localgrab extension and yt-dlp.

Listens on 127.0.0.1 only. No dependencies besides yt-dlp itself.

Trust model (see SECURITY.md):
  * The Host header must be our own address, which stops DNS rebinding.
  * Every API call is a POST whose Origin must be the localgrab extension.
    Web pages cannot fake Origin, so no website can talk to this server.
    Other programs on this computer can: Origin is only a promise browsers keep.
  * Every call except /ping and /pair also needs the token handed out by /pair.
  * A finished file is served from an unguessable, per-job link.
  * Addresses must be http(s) and always reach yt-dlp after "--", so an address
    can never be read as a yt-dlp option. yt-dlp config files are ignored.
  * Cookies are only received when the user turned them on for that site. They live
    in the job folder while yt-dlp runs and are deleted as soon as it exits.
"""
import collections
import concurrent.futures
import hmac
import http.server
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse

VERSION = "1.1.0"
PORT = 8791
# Fixed by the "key" field in extension/manifest.json. Forks can add their own IDs, comma separated.
EXTENSION_IDS = {"hakeonckjjmigfecighgmobpmjjmnjke"} | {
    x.strip() for x in os.environ.get("LOCALGRAB_EXTENSION_IDS", "").split(",") if x.strip()}
MAX_BODY = 512 * 1024
MAX_PARALLEL = 3
MAX_WAITING = 50
KEEP_SECONDS = 2 * 86400  # finished files nobody picked up
ACTIVE = ("queued", "downloading", "merging")
WINDOWS = os.name == "nt"


def data_dir():
    override = os.environ.get("LOCALGRAB_DATA")
    if override:
        return os.path.abspath(override)
    home = os.path.expanduser("~")
    if WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(home, "Library", "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share")
    return os.path.join(base, "localgrab")


class BadRequest(ValueError):
    """The message is a short code. The extension translates it."""


# ---------------------------------------------------------------- input checks

def clean_url(value):
    if not isinstance(value, str) or not value or len(value) > 8192:
        raise BadRequest("bad_url")
    if any(ord(c) < 33 or ord(c) == 127 for c in value):
        raise BadRequest("bad_url")
    try:
        parts = urllib.parse.urlsplit(value)
        host = parts.hostname
    except ValueError:
        raise BadRequest("bad_url") from None
    if parts.scheme not in ("http", "https") or not host:
        raise BadRequest("bad_url")
    return value


def clean_referer(value, target):
    """What a browser would send: the full page only to its own site, just the origin to any other."""
    if not value:
        return None
    page, to = urllib.parse.urlsplit(clean_url(value)), urllib.parse.urlsplit(target)
    if page.scheme == "https" and to.scheme == "http":
        return None
    host = page.netloc.rpartition("@")[2]
    if (page.scheme, host.lower()) == (to.scheme, to.netloc.rpartition("@")[2].lower()):
        return urllib.parse.urlunsplit((page.scheme, host, page.path or "/", page.query, ""))
    return f"{page.scheme}://{host}/"


def clean_format(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}", value):
        raise BadRequest("bad_format")
    return value


def cookie_lines(cookies):
    """Turn chrome.cookies objects into a Netscape cookie file."""
    if not cookies:
        return None
    if not isinstance(cookies, list) or len(cookies) > 1000:
        raise BadRequest("bad_cookies")
    out = ["# Netscape HTTP Cookie File"]
    for c in cookies:
        if not isinstance(c, dict):
            raise BadRequest("bad_cookies")
        domain, path = str(c.get("domain", "")), str(c.get("path") or "/")
        name, value = str(c.get("name", "")), str(c.get("value", ""))
        if not domain or any(ch in field for field in (domain, path, name, value) for ch in "\t\r\n\0"):
            continue
        try:
            expires = int(float(c.get("expirationDate") or 0))
        except (TypeError, ValueError, OverflowError):
            expires = 0
        out.append("\t".join((
            ("#HttpOnly_" if c.get("httpOnly") else "") + domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            path, "TRUE" if c.get("secure") else "FALSE", str(expires), name, value)))
    return "\n".join(out) + "\n" if len(out) > 1 else None


RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}


def safe_filename(title, height, ext):
    name = re.sub(r'[\\/:*?"<>|~\x00-\x1f\x7f\ud800-\udfff\u200e\u200f\u202a-\u202e\u2066-\u2069]', "_", str(title or ""))
    name = re.sub(r"\s+", " ", name).strip(" .")[:140].strip(" .") or "video"
    if name.split(".")[0].lower() in RESERVED:
        name = "_" + name
    ext = re.sub(r"[^A-Za-z0-9]", "", ext or "")[:8] or "mp4"
    return f"{name} [{height}p].{ext}" if isinstance(height, int) and height > 0 else f"{name}.{ext}"


# ---------------------------------------------------------------- yt-dlp

def ytdlp_env():
    env = dict(os.environ)
    deno = os.path.join(os.path.expanduser("~"), ".deno", "bin")  # some sites need a JavaScript runtime
    if os.path.isdir(deno):
        env["PATH"] = env.get("PATH", "") + os.pathsep + deno
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def spawn(cmd):
    extra = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {"start_new_session": True}
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", env=ytdlp_env(), **extra)


def kill_tree(proc):
    if proc.poll() is not None:
        return
    if WINDOWS:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def ytdlp(*options, url):
    """The only place a yt-dlp command line is built. The address always comes last, after "--"."""
    python = sys.executable
    if WINDOWS and os.path.basename(python).lower() == "pythonw.exe":
        python = os.path.join(os.path.dirname(python), "python.exe")
    # --no-playlist does not stop channels or pages with several videos, the item limit does
    runner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "run_ytdlp.py")
    return [python, runner, "--ignore-config", "--no-playlist", "--playlist-items", "1",
            *options, "--", clean_url(url)]


def short_error(lines):
    """Last yt-dlp error, without addresses: query strings can carry private tokens."""
    errors = [x for x in lines if x.startswith("ERROR")] or list(lines)
    text = errors[-1] if errors else ""
    text = re.sub(r"^ERROR:\s*", "", text)
    return re.sub(r"https?://\S+", "[link]", text)[:300]


LOGIN = re.compile(r"\blog(ged)?[ -]?in\b|\bsign(ed)? in\b|--cookies\b|\bprivate video\b", re.I)


def wants_login(lines):
    return any(x.startswith("ERROR") and LOGIN.search(x) for x in lines)


# AAC sound first: Opus inside an mp4 is silent in many players and editors.
AUDIO = ("+bestaudio[ext=m4a]", "+bestaudio", "")


def format_choice(fmt):
    return "/".join(fmt + a for a in AUDIO) if fmt else "/".join(f"bestvideo*{a}" for a in AUDIO[:2]) + "/best"


CODEC_ORDER = {"av01": 0, "vp09": 1, "vp9": 1, "hev1": 2, "hvc1": 2, "avc1": 3}


def pick_formats(info):
    best = {}
    if info.get("entries"):  # a page with several videos: we take the first, like the download does
        info = info["entries"][0] or {}
    for f in info.get("formats") or []:
        height, fid = f.get("height"), f.get("format_id")
        if not height or (f.get("vcodec") or "none") == "none" or f.get("has_drm"):
            continue
        try:
            clean_format(fid)
        except BadRequest:
            continue
        rank = (CODEC_ORDER.get(str(f.get("vcodec")).split(".")[0], 9), -(f.get("tbr") or 0))
        if height not in best or rank < best[height][0]:
            best[height] = (rank, {"height": height, "format": fid,
                                   "size": f.get("filesize") or f.get("filesize_approx") or 0})
    return [best[h][1] for h in sorted(best, reverse=True)]


# ---------------------------------------------------------------- jobs

class Job:
    def __init__(self, root, url, title, fmt, referer, captured=False):
        self.id = secrets.token_hex(8)
        self.ticket = secrets.token_urlsafe(32)
        self.dir = os.path.join(root, self.id)
        self.url, self.fmt, self.referer = url, fmt, referer
        self.captured = captured  # a stream found on a page, not the page itself
        self.title = str(title or "")[:300]
        self.state, self.percent, self.error, self.code = "queued", None, "", ""
        self.file, self.filename, self.size = None, "", 0
        self.proc, self.created = None, time.time()

    def public(self):
        out = {"id": self.id, "title": self.filename or self.title or urllib.parse.urlsplit(self.url).hostname,
               "state": self.state, "percent": self.percent, "size": self.size, "error": self.error, "code": self.code}
        if self.state == "done":
            out["file"] = f"/file/{self.id}/{self.ticket}"
            out["filename"] = self.filename
        return out


class Manager:
    def __init__(self, root):
        self.root = os.path.join(root, "jobs")
        shutil.rmtree(self.root, ignore_errors=True)  # nothing survives a restart, cookies least of all
        os.makedirs(self.root, mode=0o700, exist_ok=True)
        self.jobs, self.lock = collections.OrderedDict(), threading.Lock()
        self.pool = concurrent.futures.ThreadPoolExecutor(MAX_PARALLEL)

    def add(self, url, title=None, fmt=None, referer=None, cookies=None):
        url = clean_url(url)
        fmt = clean_format(fmt)
        referer, captured = clean_referer(referer, url), bool(referer)
        jar = cookie_lines(cookies)
        with self.lock:
            self.sweep()
            for j in self.jobs.values():
                if j.url == url and j.fmt == fmt and j.state in ACTIVE:
                    return j, True
            if sum(j.state in ACTIVE for j in self.jobs.values()) >= MAX_WAITING:
                raise BadRequest("too_many")
            job = Job(self.root, url, title, fmt, referer, captured)
            self.jobs[job.id] = job
        self.pool.submit(self.run, job, jar)
        return job, False

    def sweep(self):
        for j in list(self.jobs.values()):
            if j.state not in ACTIVE and time.time() - j.created > KEEP_SECONDS:
                shutil.rmtree(j.dir, ignore_errors=True)
                del self.jobs[j.id]

    def command(self, job, jar_path):
        inside = job.dir.replace("%", "%%")  # yt-dlp reads these paths as templates
        opts = ["-f", format_choice(job.fmt), "--merge-output-format", "mp4", "--concurrent-fragments", "8", "--no-mtime",
                "-o", os.path.join(inside, "media.%(ext)s"),
                "--print-to-file", "after_move:%(.{title,height,filepath})j", os.path.join(inside, "meta.json"),
                "--newline", "--progress-template", "download:@@ %(progress._percent)s"]
        if job.referer:
            opts += ["--referer", job.referer]
        if jar_path:
            opts += ["--cookies", jar_path]
        return ytdlp(*opts, url=job.url)

    def run(self, job, jar):
        jar_path = None
        try:
            if job.state == "cancelled":
                return
            os.makedirs(job.dir, mode=0o700)
            if jar:
                jar_path = os.path.join(job.dir, "cookies.txt")
                with os.fdopen(os.open(jar_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                               encoding="utf-8", newline="\n") as f:
                    f.write(jar)
            with self.lock:  # cancel() takes the same lock, so a cancelled job never starts running
                if job.state == "cancelled":
                    return
                job.proc = spawn(self.command(job, jar_path))
                job.state = "downloading"
            tail = collections.deque(maxlen=30)
            with job.proc as proc:
                reader = threading.Thread(target=lambda: tail.extend(x.strip() for x in proc.stderr), daemon=True)
                reader.start()
                for line in proc.stdout:
                    if line.startswith("@@ "):
                        try:
                            job.percent = max(0.0, min(100.0, float(line[3:])))
                        except ValueError:
                            pass
                    elif line.startswith("[Merger]") and job.state == "downloading":
                        job.state = "merging"
                code = proc.wait()
                reader.join(5)
            if job.state == "cancelled":
                return
            if code == 0 and self.collect(job):
                job.state, job.percent = "done", 100
            else:
                job.code = "login" if not jar and wants_login(tail) else ""
                job.state, job.error = "error", short_error(tail)
        except Exception as e:  # a broken job must never take the worker down
            if job.state != "cancelled":
                job.state, job.error = "error", type(e).__name__
        finally:
            if jar_path:
                remove(jar_path)
            if job.state in ("cancelled", "error"):
                shutil.rmtree(job.dir, ignore_errors=True)

    @staticmethod
    def collect(job):
        try:
            with open(os.path.join(job.dir, "meta.json"), encoding="utf-8") as f:
                meta = json.loads(f.read().strip().splitlines()[-1])
        except (OSError, ValueError, IndexError):
            return False
        path = os.path.realpath(str(meta.get("filepath") or ""))
        if os.path.dirname(path) != os.path.realpath(job.dir) or not os.path.isfile(path):
            return False
        title = meta.get("title")
        if not title or title == "media" or (job.captured and job.title):
            title = job.title or title  # bare streams have no useful title of their own
        job.file, job.size = path, os.path.getsize(path)
        job.filename = safe_filename(title, meta.get("height"), os.path.splitext(path)[1])
        return True

    def get(self, jid):
        job = self.jobs.get(jid) if isinstance(jid, str) else None
        if not job:
            raise BadRequest("no_job")
        return job

    def cancel(self, jid):
        job = self.get(jid)
        with self.lock:
            if job.state not in ACTIVE:
                return
            job.state = "cancelled"
        if job.proc:
            kill_tree(job.proc)

    def delivered(self, jid, size):
        job = self.get(jid)
        if job.state != "done":
            return
        if size != job.size:
            raise BadRequest("size_mismatch")
        job.state = "delivered"
        shutil.rmtree(job.dir, ignore_errors=True)

    def clear(self):
        with self.lock:
            for j in list(self.jobs.values()):
                if j.state in ("delivered", "error", "cancelled"):
                    del self.jobs[j.id]

    def shutdown(self):
        for j in list(self.jobs.values()):
            if j.state in ACTIVE:
                self.cancel(j.id)
        self.pool.shutdown(wait=True, cancel_futures=True)
        shutil.rmtree(self.root, ignore_errors=True)


def remove(path):
    for _ in range(20):
        try:
            os.remove(path)
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.25)


def list_formats(url, cookies):
    jar, path = cookie_lines(cookies), None
    root = os.path.join(data_dir(), "jobs")
    try:
        opts = ["-J"]
        if jar:
            os.makedirs(root, mode=0o700, exist_ok=True)
            path = os.path.join(root, secrets.token_hex(8) + ".cookies")
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w",
                           encoding="utf-8", newline="\n") as f:
                f.write(jar)
            opts += ["--cookies", path]
        proc = spawn(ytdlp(*opts, url=url))
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            proc.communicate()
            raise BadRequest("timeout") from None
        if proc.returncode != 0:
            lines = err.strip().splitlines()
            if not jar and wants_login(lines):
                return {"ok": False, "error": "login"}
            return {"ok": False, "error": "ytdlp", "detail": short_error(lines)}
        return {"ok": True, "formats": pick_formats(json.loads(out))}
    finally:
        if path:
            remove(path)


# ---------------------------------------------------------------- http

def load_token(root):
    path = os.path.join(root, "token")
    try:
        with open(path, encoding="ascii") as f:
            token = f.read().strip()
        if len(token) >= 40:
            return token
    except OSError:
        pass
    os.makedirs(root, mode=0o700, exist_ok=True)
    token = secrets.token_urlsafe(32)
    remove(path)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
        f.write(token)
    return token


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = not WINDOWS  # on Windows this would let another program share the port

    def __init__(self, port, root):
        super().__init__(("127.0.0.1", port), Handler)
        port = self.server_address[1]
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.origins = {f"chrome-extension://{x}" for x in EXTENSION_IDS}
        self.token = load_token(root)
        self.manager = Manager(root)

    def handle_error(self, request, client_address):
        pass  # dropped connections are normal here


class Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = "localgrab", ""
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *args):
        pass  # addresses are private, nothing is logged

    def trusted(self):
        return ((self.headers.get("Host") or "").lower() in self.server.hosts
                and self.headers.get("Origin") in self.server.origins)

    def allow_extension(self):
        """Chrome can take back the extension's access to 127.0.0.1, then it needs CORS like any page."""
        if self.trusted():
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Vary", "Origin")

    def do_OPTIONS(self):
        if not self.trusted():
            return self.refuse()
        self.send_response(204)
        self.allow_extension()
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Localgrab-Token")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.end_headers()

    def reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.allow_extension()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if code >= 400:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(data)

    def refuse(self):
        self.reply(403, {"ok": False, "error": "forbidden"})

    def host_ok(self):
        return (self.headers.get("Host") or "").lower() in self.server.hosts

    def do_POST(self):
        if not self.trusted():
            return self.refuse()
        try:
            data = self.body()  # always read: leftovers would be taken for the next request
            if self.path == "/ping":
                return self.reply(200, {"ok": True, "version": VERSION, "ffmpeg": bool(shutil.which("ffmpeg"))})
            if self.path == "/pair":
                return self.reply(200, {"ok": True, "token": self.server.token})
            given = (self.headers.get("X-Localgrab-Token") or "").encode("utf-8", "replace")
            if not hmac.compare_digest(given, self.server.token.encode()):
                return self.reply(401, {"ok": False, "error": "pair"})
            self.reply(200, self.route(data))
        except BadRequest as e:
            self.reply(400, {"ok": False, "error": str(e)})

    def body(self):
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            raise BadRequest("bad_request")
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or int(length) > MAX_BODY:
            raise BadRequest("bad_request")
        try:
            data = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            raise BadRequest("bad_request") from None
        if not isinstance(data, dict):
            raise BadRequest("bad_request")
        return data

    def route(self, d):
        m = self.server.manager
        if self.path == "/jobs":
            return {"ok": True, "jobs": [j.public() for j in reversed(list(m.jobs.values()))]}
        if self.path == "/download":
            job, already = m.add(d.get("url"), d.get("title"), d.get("format"), d.get("referer"), d.get("cookies"))
            return {"ok": True, "id": job.id, "already": already}
        if self.path == "/formats":
            return list_formats(clean_url(d.get("url")), d.get("cookies"))
        if self.path == "/cancel":
            m.cancel(d.get("id"))
        elif self.path == "/delivered":
            m.delivered(d.get("id"), d.get("size"))
        elif self.path == "/clear":
            m.clear()
        else:
            raise BadRequest("bad_request")
        return {"ok": True}

    def do_GET(self):
        """Only finished files, only with the job's own ticket. Used by the browser's download manager."""
        found = re.fullmatch(r"/file/([0-9a-f]{16})/([A-Za-z0-9_\-]{20,100})", self.path)
        job = self.server.manager.jobs.get(found[1]) if found and self.host_ok() else None
        if not job or not hmac.compare_digest(found[2], job.ticket) or job.state != "done":
            return self.refuse()
        try:
            f = open(job.file, "rb")
        except OSError:
            return self.refuse()
        with f:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(job.size))
            self.send_header("Content-Disposition",
                             "attachment; filename*=UTF-8''" + urllib.parse.quote(job.filename, safe=""))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            shutil.copyfileobj(f, self.wfile, 1024 * 1024)


def main():
    if len(sys.argv) > 1:
        print(f"localgrab {VERSION}" if sys.argv[1] == "--version" else __doc__)
        return 0
    os.umask(0o077)
    try:
        server = Server(PORT, data_dir())
    except OSError as e:
        if sys.stderr:
            print(f"Port {PORT} is busy. Is localgrab already running? ({e})", file=sys.stderr)
        return 1
    if sys.stdout:
        print(f"localgrab {VERSION} is ready on 127.0.0.1:{PORT}. Press Ctrl+C to stop.")
        if not shutil.which("ffmpeg"):
            print("ffmpeg was not found. Install it, otherwise video and audio cannot be joined.")
    if not WINDOWS:
        signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        server.manager.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
