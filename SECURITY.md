# Security

A program that listens on your computer and starts downloads is worth being careful with. This is what localgrab does and does not protect you from.

## What protects you

- **Only your computer.** The server listens on 127.0.0.1. Other devices on your network cannot reach it.
- **No website.** Every API call must be a POST whose `Origin` is the localgrab extension. Browsers set that header themselves, so a website cannot pretend to be the extension. The `Host` header is checked too, which stops DNS rebinding.
- **Addresses stay addresses.** Only `http` and `https` links are accepted, and they reach yt-dlp after `--`, so a crafted link cannot turn into a yt-dlp option. yt-dlp configuration files are ignored.
- **Page addresses stay private.** A video on another site only learns which site you came from, as in the browser, not the full address of the page.
- **No logs.** The server writes no log. Error messages have addresses removed.

## Cookies

Cookies are off until you turn on "Use my login" for a site. Chrome then asks for permission.

When it is on, a download from that site carries the cookies your browser would send to it. If the video itself sits on another site, that site's cookies are left out unless you turned its switch on too. A cookie set for one exact host is not sent to its subdomains. Cookies go to the server on your computer, are written to a file only your user can read, and that file is deleted when yt-dlp exits. If the computer loses power in between, the next start deletes it.

## What it cannot protect you from

- **Other programs on the same computer, including those of other user accounts.** Only browsers are honest about `Origin`. Any local program can claim to be the extension, start downloads, see the list and read finished files that are still waiting. The server never hands out cookies. Another account could also take the port before localgrab starts and receive what the extension sends, cookies included. Do not use localgrab on a computer you share with people you do not trust.
- **Other extensions with broad permissions.** They may be able to change request headers and reach the server the same way.
- Bugs in yt-dlp or ffmpeg. Run the installer again now and then to update yt-dlp.

## Reporting a problem

Please use "Report a vulnerability" in the Security tab of this repository instead of opening a public issue.
