# YT grabber (YouTube video downloader app)

A small desktop GUI (Python + tkinter) for [yt-dlp](https://github.com/yt-dlp/yt-dlp): paste a YouTube link, get an MP3 or MP4.

Worth installing if you are tired of 
(or don't trust) using standard shady yt-to-mp3
websites. Works locally and has a simple user-friendly GUI. Can be easily extended to be a standalone app, but I didn't feel the need to make it, as I am comfortable starting apps from my terminal. Feel free to clone and change any part of the code to your liking. This code is MIT licensed, so you can freely reuse or modify it.

Of course, you should not download copyrighted content.
## Requirements

Linux with:

- **Python 3 + tkinter**: `sudo apt install python3-tk`
- **ffmpeg**: `sudo apt install ffmpeg`
- **yt-dlp**, the official binary (the apt/snap packages are often too old for YouTube):
  ```bash
  mkdir -p ~/.local/bin
  curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o ~/.local/bin/yt-dlp
  chmod a+rx ~/.local/bin/yt-dlp
  ```
- **Deno**, which yt-dlp needs to handle YouTube's JavaScript challenges:

  ```bash
  curl -fsSL https://deno.land/install.sh | sh
  ```

The app looks for these in `~/.local/bin` and `~/.deno/bin` as well as your `PATH`, so it also works when you start it from the app menu.

## Run

```bash
python3 yt_grabber.py
```

### Optional: add to the app menu

Create `~/.local/share/applications/yt-grabber.desktop`, replacing the path with where you saved the file:

```ini
[Desktop Entry]
Type=Application
Name=YT grabber
Comment=Download YouTube links as MP3 or MP4
Exec=/usr/bin/python3 "/path/to/yt_grabber.py"
Icon=folder-download
Terminal=false
Categories=AudioVideo;
StartupWMClass=Yt-grabber
```

## Usage

1. Paste a link (or click **Paste**).
2. Choose **MP3 (audio)** or **MP4 (video)**. Tick **Whole playlist** if the link is a playlist and you want all of it.
3. Click **Download** or press Enter.

The status line and log show progress. **Cancel** stops the download, and **Open folder** opens the save folder.

## Default folders

MP3 files are saved to `~/Music` and MP4 files to `~/Videos`. You can change these defaults with `MUSIC_DIR` and `VIDEOS_DIR` at the top of `yt_grabber.py`, or pick any folder in the app with **Browse…**.

## Updating

YouTube changes often. If downloads start failing, update yt-dlp and Deno:

```bash
~/.local/bin/yt-dlp -U; ~/.deno/bin/deno upgrade
```

## License

[MIT](LICENSE)
