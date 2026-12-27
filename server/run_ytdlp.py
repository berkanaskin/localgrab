"""Starts yt-dlp with one stricter rule: a cookie set for exactly one host stays with that host.

Browsers work that way. Python's default would also send it to every subdomain.
"""
import http.cookiejar
import sys


class HostOnlyPolicy(http.cookiejar.DefaultCookiePolicy):
    def __init__(self, *args, **options):
        options.setdefault("strict_ns_domain", self.DomainStrictNonDomain)
        super().__init__(*args, **options)


http.cookiejar.DefaultCookiePolicy = HostOnlyPolicy  # used by every cookie jar yt-dlp creates

if __name__ == "__main__":
    import yt_dlp
    sys.exit(yt_dlp.main())
