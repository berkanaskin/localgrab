# localgrab

[Türkçe](README.tr.md)

A small Chrome extension that saves videos with [yt-dlp](https://github.com/yt-dlp/yt-dlp). You click a button, a program on your own computer does the download, and the file lands in Chrome's normal download list.

<img src="docs/popup.png" width="360" alt="The localgrab popup: a download button, a quality button, two switches and a list of finished downloads">

- Best quality with one click, or pick a resolution. Files are mp4 whenever the site allows it.
- Finds streams on pages where the page address does not work, if you allow it.
- Can use your login for a site, only if you turn it on for that site.
- Nothing leaves your computer except the requests to the site you download from. No account, no analytics, no log.

## Use it for videos you may download

Your own uploads, videos with a licence that allows it, or videos you have permission for. Copyright law and the rules of each site still apply, and following them is up to you. localgrab does not get around DRM.

## Install

You need Chrome 123 or newer (or another Chromium browser), [Python](https://www.python.org/downloads/) 3.10 or newer and [ffmpeg](https://ffmpeg.org/download.html). Some sites also need [Deno](https://deno.com).

1. Download "Source code (zip)" from the [latest release](https://github.com/berkanaskin/localgrab/releases/latest), unpack it and put the folder somewhere it can stay.
2. Run the installer from inside the folder.

   Windows (PowerShell):
   ```powershell
   powershell -ExecutionPolicy Bypass -File install.ps1
   ```
   macOS or Linux:
   ```sh
   sh install.sh
   ```
   It creates a Python environment in the folder, installs yt-dlp there and starts localgrab when you sign in. It does not need administrator rights.
3. Open `chrome://extensions`, turn on **Developer mode**, choose **Load unpacked** and pick the `extension` folder.

It has been tried by hand on Windows 11. On macOS and Linux the tests and the installer run automatically on every change, but nobody has used it there day to day yet. Reports are welcome.

To update later, copy the files of a newer release over the folder, run the installer again and press the reload arrow on the localgrab card in `chrome://extensions`.

## When something does not work

- **A site that used to work stopped.** Run the installer again. It updates yt-dlp, which is the fix most of the time.
- **"localgrab is not running".** Run the installer again, or start it by hand to see the message: `.venv\Scripts\python server\localgrab.py` (on macOS and Linux `.venv/bin/python server/localgrab.py`).
- **The site asks you to sign in.** Open the page of the video, turn on "Use my login" and try again.
- **The page has several videos.** You get the first one. Open the page of the video you want, or paste its link.
- **One large site fails while others work.** Install [Deno](https://deno.com), then run the installer again.
- **Video without sound, or an error about merging.** ffmpeg is missing or not on your PATH.

## Remove

1. Run the uninstaller from inside the folder: `powershell -ExecutionPolicy Bypass -File uninstall.ps1` (on macOS and Linux `sh install.sh uninstall`).
2. Remove the extension in Chrome.
3. Delete the folder.

## How it works

The extension sends the page address to a Python server on `127.0.0.1:8791`. The server is small and has no dependencies besides yt-dlp. It runs yt-dlp in a temporary folder, the extension hands the finished file to Chrome, and the temporary copy is deleted. [SECURITY.md](SECURITY.md) explains who can talk to the server and what happens to cookies. Read it before you use localgrab on a computer you share with others.

To run the tests after installing: `.venv\Scripts\python -m unittest discover -s tests` (on macOS and Linux `.venv/bin/python`).

If you change the `key` in `extension/manifest.json`, the extension gets a new ID. Put that ID in `EXTENSION_IDS` in `server/localgrab.py`.

## Licence

[MIT](LICENSE). yt-dlp and ffmpeg are separate projects with their own licences. localgrab is not connected to them or to any video site.
