"""Runs the real server and the real yt-dlp against a small site on this machine. No internet needed.

    python -m unittest discover -s tests -v
"""
import http.client
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import localgrab  # noqa: E402

EXTENSION = "chrome-extension://" + next(iter(localgrab.EXTENSION_IDS))
VIDEO = b"\x00\x00\x00\x18ftypmp42" + os.urandom(300_000)


class Site(http.server.BaseHTTPRequestHandler):
    """A site with one video, one endless video and one that needs a login cookie."""
    seen = []

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.answer(False)

    def do_GET(self):
        self.answer(True)

    def answer(self, body):
        Site.seen.append((self.path, dict(self.headers)))
        if self.path.startswith("/private") and "session=abc" not in (self.headers.get("Cookie") or ""):
            self.send_error(403)
            return
        if self.path == "/several":
            page = b"<title>Several</title>" + b"".join(
                b'<video><source src="/part%d.mp4" type="video/mp4"></video>' % n for n in (1, 2, 3))
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page if body else b"")
            return
        slow = self.path.startswith("/slow")
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(len(VIDEO) * (1000 if slow else 1)))
        self.end_headers()
        if not body:
            return
        try:
            self.wfile.write(VIDEO)
            while slow:
                self.wfile.write(VIDEO[:1000])
                time.sleep(0.05)
        except OSError:
            pass


class ServerCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        os.environ["LOCALGRAB_DATA"] = cls.tmp.name
        cls.server = localgrab.Server(0, cls.tmp.name)
        cls.site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        cls.site.daemon_threads = True
        for s in (cls.server, cls.site):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]
        cls.web = f"http://127.0.0.1:{cls.site.server_address[1]}"
        cls.token = cls.request("/pair")[1]["token"]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.server.manager.shutdown()
        cls.site.shutdown()
        cls.site.server_close()
        cls.tmp.cleanup()

    @classmethod
    def request(cls, path, body=None, method="POST", **headers):
        given = {"Host": f"127.0.0.1:{cls.port}", "Origin": EXTENSION, "Content-Type": "application/json",
                 "X-Localgrab-Token": getattr(cls, "token", "")}
        given.update({k.replace("_", "-"): v for k, v in headers.items()})
        c = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=120)
        c.putrequest(method, path, skip_host=True)
        data = body if isinstance(body, bytes) else json.dumps(body or {}).encode()
        for k, v in given.items():
            if v is not None:
                c.putheader(k, v)
        c.putheader("Content-Length", str(len(data)))
        c.endheaders(data)
        r = c.getresponse()
        raw = r.read()
        c.close()
        kind = r.getheader("Content-Type")
        return r.status, json.loads(raw) if kind == "application/json" else raw, dict(r.getheaders())

    def wait(self, jid, *states):
        for _ in range(600):
            job = next(j for j in self.request("/jobs")[1]["jobs"] if j["id"] == jid)
            if job["state"] in states:
                return job
            time.sleep(0.1)
        self.fail(f"still {job['state']}, expected {states}")

    def folder(self, jid):
        return os.path.join(self.server.manager.root, jid)

    # ---- who may talk to the server

    def test_other_origins_are_refused(self):
        for origin in ("https://example.com", "null", None, "chrome-extension://" + "a" * 32, EXTENSION + ".evil.com"):
            for path in ("/ping", "/pair", "/jobs", "/download"):
                with self.subTest(origin=origin, path=path):
                    status, body, _ = self.request(path, {"url": self.web + "/v.mp4"}, Origin=origin)
                    self.assertEqual((status, body["error"]), (403, "forbidden"))

    def test_rebound_host_is_refused(self):
        for host in ("evil.example", f"evil.example:{self.port}", "127.0.0.1", None):
            with self.subTest(host=host):
                self.assertEqual(self.request("/pair", Host=host)[0], 403)

    def test_token_is_required(self):
        for token in (None, "", "x" * 43, "\u00e9".encode().decode("latin-1")):
            with self.subTest(token=token):
                self.assertEqual(self.request("/jobs", X_Localgrab_Token=token)[0], 401)

    def test_api_does_not_answer_get(self):
        for path in ("/", "/ping", "/pair", "/jobs", "/file/", "/file/../token"):
            self.assertEqual(self.request(path, method="GET")[0], 403)

    def test_one_connection_carries_many_calls(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Origin": EXTENSION, "Content-Type": "application/json", "X-Localgrab-Token": self.token}
        for path in ("/pair", "/ping", "/jobs", "/ping", "/pair", "/jobs"):
            c.request("POST", path, b"{}", headers)
            r = c.getresponse()
            self.assertEqual((r.status, json.loads(r.read())["ok"]), (200, True), path)
        c.close()

    def test_cors_is_for_the_extension_only(self):
        for method in ("POST", "OPTIONS"):
            headers = self.request("/pair", method=method)[2]
            self.assertEqual(headers["Access-Control-Allow-Origin"], EXTENSION)
            for wrong in ({"Origin": "https://example.com"}, {"Origin": None}, {"Host": "evil.example"}):
                status, _, headers = self.request("/pair", method=method, **wrong)
                self.assertEqual(status, 403)
                self.assertFalse([h for h in headers if h.lower().startswith("access-control")])

    # ---- what may reach yt-dlp

    def test_bad_addresses(self):
        for url in ("--version", "--exec=calc", "-o/tmp/x", "file:///etc/passwd", "ftp://a/b", "ytsearch:cats",
                    "http://", "javascript:alert(1)", "http://a/b\n--exec", "http://a b", "", None, 5, ["http://a"],
                    "http://a/" + "x" * 9000, "http://[::1"):
            with self.subTest(url=url):
                for path in ("/download", "/formats"):
                    self.assertEqual(self.request(path, {"url": url})[1], {"ok": False, "error": "bad_url"})
                if url:
                    self.assertEqual(self.request("/download", {"url": self.web, "referer": url})[1]["error"], "bad_url")

    def test_bad_formats(self):
        for fmt in ("--exec", "best[height>1]", "a/b", "a+b", "x" * 99, "", 5, {}):
            with self.subTest(fmt=fmt):
                self.assertEqual(self.request("/download", {"url": self.web, "format": fmt})[1]["error"], "bad_format")

    def test_address_comes_after_the_separator(self):
        job = localgrab.Job(self.tmp.name, "https://example.com/--exec", "t", "137", None)
        command = self.server.manager.command(job, None)
        self.assertEqual(command[-2:], ["--", "https://example.com/--exec"])
        self.assertIn("--ignore-config", command)

    def test_broken_bodies(self):
        self.assertEqual(self.request("/jobs", b"{")[0], 400)
        self.assertEqual(self.request("/jobs", b"[]")[0], 400)
        self.assertEqual(self.request("/jobs", b"[" * 100_000)[0], 400)
        self.assertEqual(self.request("/jobs", Content_Type="text/plain")[0], 400)
        self.assertEqual(self.request("/nothing")[0], 400)
        self.assertEqual(self.request("/cancel", {"id": {}})[1]["error"], "no_job")

    def test_file_names(self):
        name = localgrab.safe_filename
        self.assertEqual(name("../../a:b*c?", None, "mp4"), "_.._a_b_c_.mp4")
        self.assertEqual(name("con", None, "mp4"), "_con.mp4")
        self.assertEqual(name("con.x", 720, "mp4"), "_con.x [720p].mp4")
        self.assertEqual(name("  ...  ", None, "m/p 4"), "video.mp4")
        self.assertEqual(name("Gökyüzü 空", 1080, "mkv"), "Gökyüzü 空 [1080p].mkv")
        self.assertEqual(name("a\u202egpj", None, "mp4"), "a_gpj.mp4")
        self.assertEqual(name("a\ud83d", None, "mp4"), "a_.mp4")
        self.assertLess(len(name("x" * 999, 2160, "mp4")), 170)

    def test_cookie_file(self):
        base = {"domain": ".a.com", "path": "/", "name": "n", "value": "v"}
        self.assertEqual(localgrab.cookie_lines([{**base, "secure": True, "expirationDate": 9.7, "httpOnly": True}]),
                         "# Netscape HTTP Cookie File\n#HttpOnly_.a.com\tTRUE\t/\tTRUE\t9\tn\tv\n")
        self.assertIsNone(localgrab.cookie_lines([{**base, "value": "v\n.b.com\tTRUE"}]))
        for bad in ("text", ["text"], [base] * 1001):
            with self.assertRaises(localgrab.BadRequest):
                localgrab.cookie_lines(bad)

    def test_a_cookie_stays_with_its_host(self):
        code = ("import sys, run_ytdlp; from yt_dlp.cookies import YoutubeDLCookieJar as Jar\n"
                "jar = Jar(sys.argv[1]); jar.load(ignore_discard=True, ignore_expires=True)\n"
                "for u in sys.argv[2:]: print(jar.get_cookie_header(u) or '-')")
        path = os.path.join(self.tmp.name, "jar.txt")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(localgrab.cookie_lines([{"domain": "a.com", "path": "/", "name": "host", "value": "1"},
                                            {"domain": ".a.com", "path": "/", "name": "all", "value": "2"}]))
        out = subprocess.run([sys.executable, "-c", code, path, "https://a.com/", "https://cdn.a.com/", "https://b.com/"],
                             cwd=os.path.join(ROOT, "server"), capture_output=True, text=True, check=True).stdout.split("\n")
        os.remove(path)
        self.assertEqual((set(out[0].split("; ")), out[1:3]), ({"host=1", "all=2"}, ["all=2", "-"]))

    def test_referer_is_what_a_browser_would_send(self):
        page = "https://me:pw@a.com/watch?id=secret#t=5"
        for target, wanted in (("https://a.com/v.mp4", "https://a.com/watch?id=secret"),
                               ("https://cdn.b.com/v.mp4", "https://a.com/"), ("http://a.com/v.mp4", None)):
            self.assertEqual(localgrab.clean_referer(page, target), wanted)

    def test_errors_do_not_leak_addresses(self):
        text = localgrab.short_error(["WARNING: x", "ERROR: [generic] https://a.com/v?token=secret failed"])
        self.assertEqual(text, "[generic] [link] failed")

    def test_a_login_wall_is_recognised(self):
        for text in ("ERROR: [vimeo] 1: The web client only works when logged-in. Use --cookies",
                     "ERROR: [youtube] a: Sign in to confirm your age", "ERROR: [x] 1: Private video"):
            self.assertTrue(localgrab.wants_login([text]), text)
        for text in ("ERROR: [generic] HTTP Error 404: Not Found", "WARNING: log in for more formats",
                     "ERROR: Unable to download: blogging in progress"):
            self.assertFalse(localgrab.wants_login([text]), text)

    def test_sound_that_plays_everywhere_comes_first(self):
        self.assertEqual(localgrab.format_choice("137"), "137+bestaudio[ext=m4a]/137+bestaudio/137")
        self.assertEqual(localgrab.format_choice(None), "bestvideo*+bestaudio[ext=m4a]/bestvideo*+bestaudio/best")

    def test_formats_skip_drm(self):
        info = {"formats": [
            {"format_id": "1", "height": 1080, "vcodec": "avc1", "has_drm": True},
            {"format_id": "2", "height": 720, "vcodec": "avc1", "tbr": 9},
            {"format_id": "3", "height": 720, "vcodec": "av01.0", "tbr": 1, "filesize": 5},
            {"format_id": "--x", "height": 480, "vcodec": "avc1"},
            {"format_id": "4", "vcodec": "none"}]}
        wanted = [{"height": 720, "format": "3", "size": 5}]
        self.assertEqual(localgrab.pick_formats(info), wanted)
        self.assertEqual(localgrab.pick_formats({"entries": [info]}), wanted)
        self.assertEqual(localgrab.pick_formats({"entries": [None]}), [])

    # ---- whole downloads

    def test_download_and_delivery(self):
        reply = self.request("/download", {"url": self.web + "/clip.mp4", "title": "My: clip", "referer": self.web + "/page"})[1]
        job = self.wait(reply["id"], "done", "error")
        self.assertEqual((job["state"], job["filename"], job["size"]), ("done", "My_ clip.mp4", len(VIDEO)))
        status, data, headers = self.request(job["file"], method="GET", Origin=None, X_Localgrab_Token=None)
        self.assertEqual((status, data), (200, VIDEO))
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertTrue(any(h.get("Referer") == self.web + "/page" for p, h in Site.seen if p == "/clip.mp4"))
        self.assertEqual(self.request(job["file"][:-3] + "aaa", method="GET")[0], 403)
        self.assertEqual(self.request(job["file"], method="GET", Host="evil.example")[0], 403)
        self.assertEqual(self.request("/delivered", {"id": job["id"], "size": 1})[1]["error"], "size_mismatch")
        self.assertTrue(os.path.isdir(self.folder(job["id"])))
        self.assertTrue(self.request("/delivered", {"id": job["id"], "size": len(VIDEO)})[1]["ok"])
        self.assertFalse(os.path.exists(self.folder(job["id"])))
        self.assertEqual(self.request(job["file"], method="GET")[0], 403)
        self.request("/clear")
        self.assertNotIn(job["id"], [j["id"] for j in self.request("/jobs")[1]["jobs"]])

    def test_a_page_with_several_videos_gives_the_first(self):
        job = self.wait(self.request("/download", {"url": self.web + "/several"})[1]["id"], "done", "error")
        self.assertEqual(job["state"], "done", job["error"])
        self.assertIn("(1)", job["filename"])
        asked = {p for p, _ in Site.seen if p.startswith("/part")}
        self.assertEqual(asked, {"/part1.mp4"})

    def test_cookies_are_used_and_deleted(self):
        url = self.web + "/private.mp4"
        refused = self.request("/download", {"url": url})[1]
        self.assertEqual(self.wait(refused["id"], "done", "error")["state"], "error")
        cookie = {"domain": "127.0.0.1", "path": "/", "name": "session", "value": "abc"}
        allowed = self.request("/download", {"url": url, "cookies": [cookie]})[1]
        self.assertEqual(self.wait(allowed["id"], "done", "error")["state"], "done")
        for _ in range(50):
            left = [f for _, _, files in os.walk(self.tmp.name) for f in files if "cookie" in f]
            if not left:
                break
            time.sleep(0.1)
        self.assertEqual(left, [])

    def test_cancel_stops_and_cleans(self):
        reply = self.request("/download", {"url": self.web + "/slow.mp4"})[1]
        self.assertTrue(self.request("/download", {"url": self.web + "/slow.mp4"})[1]["already"])
        self.wait(reply["id"], "downloading")
        self.request("/cancel", {"id": reply["id"]})
        self.assertEqual(self.wait(reply["id"], "cancelled")["state"], "cancelled")
        for _ in range(100):
            if not os.path.exists(self.folder(reply["id"])):
                break
            time.sleep(0.1)
        self.assertFalse(os.path.exists(self.folder(reply["id"])))
        self.assertIsNotNone(self.server.manager.jobs[reply["id"]].proc.poll())

    def test_formats_of_a_plain_file(self):
        reply = self.request("/formats", {"url": self.web + "/clip.mp4"})[1]
        self.assertEqual(reply, {"ok": True, "formats": []})
        self.assertFalse(self.request("/formats", {"url": self.web + "/private.mp4"})[1]["ok"])


class ExtensionCase(unittest.TestCase):
    def read(self, *parts):
        with open(os.path.join(ROOT, "extension", *parts), encoding="utf-8") as f:
            return f.read()

    def test_server_knows_the_extension(self):
        import base64
        import hashlib
        key = base64.b64decode(json.loads(self.read("manifest.json"))["key"])
        wanted = "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(key).hexdigest()[:32])
        self.assertIn(wanted, localgrab.EXTENSION_IDS)

    def test_versions_match(self):
        self.assertEqual(json.loads(self.read("manifest.json"))["version"], localgrab.VERSION)

    def test_every_text_exists_in_every_language(self):
        import re
        used = set(re.findall(r'data-i18n[a-z-]*="(\w+)"', self.read("popup.html")))
        used |= set(re.findall(r'\bt\("(\w+)"', self.read("popup.js")))
        languages = {x: json.loads(self.read("_locales", x, "messages.json"))
                     for x in os.listdir(os.path.join(ROOT, "extension", "_locales"))}
        for name, texts in languages.items():
            self.assertEqual(set(texts), set(languages["en"]), name)
            self.assertEqual(used - set(texts), set(), name)

    def test_no_html_from_strings(self):
        code = self.read("popup.js") + self.read("background.js") + self.read("api.js")
        for word in ("innerHTML", "insertAdjacentHTML", "eval(", "new Function", "document.write"):
            self.assertNotIn(word, code)


if __name__ == "__main__":
    unittest.main()
