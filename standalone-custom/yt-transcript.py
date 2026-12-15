#!/usr/bin/env python3
import sys
import re
import subprocess
import platform
import urllib.request
import json
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    CouldNotRetrieveTranscript,
)

DEFAULT_LANGS = ["en"]
YOUTUBE_URL_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:youtube\.com/(?:watch\?.*v=|shorts/|live/|embed/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})"
)
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def extract_video_id(text):
    if not text:
        return None
    match = YOUTUBE_URL_RE.search(text)
    if match:
        return match.group(1)
    stripped = text.strip()
    if VIDEO_ID_RE.match(stripped):
        return stripped
    return None


def fetch_metadata(video_id):
    """
    Fetch video title and channel via YouTube oEmbed (no API key needed).
    Returns a dict with 'title', 'author', 'url', or empty dict on failure.
    """
    try:
        url = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode())
            return {
                "title":   data.get("title", "Unknown title"),
                "author":  data.get("author_name", "Unknown channel"),
                "url":     f"https://www.youtube.com/watch?v={video_id}",
            }
    except Exception:
        return {
            "title":  "Unknown title",
            "author": "Unknown channel",
            "url":    f"https://www.youtube.com/watch?v={video_id}",
        }


def format_metadata(meta, reason):
    """Format a metadata block to append to the transcript."""
    return (
        f"\n\n---\n"
        f"Note: {reason}\n"
        f"Title:   {meta['title']}\n"
        f"Channel: {meta['author']}\n"
        f"URL:     {meta['url']}\n"
        f"---"
    )


def read_clipboard():
    system = platform.system()
    try:
        if system == "Darwin":
            result = subprocess.run("pbpaste", capture_output=True, check=True)
            return result.stdout.decode("utf-8", errors="replace")
        elif system == "Linux":
            for cmd in [["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"], ["wl-paste"]]:
                try:
                    result = subprocess.run(cmd, capture_output=True, check=True)
                    return result.stdout.decode("utf-8", errors="replace")
                except FileNotFoundError:
                    continue
            return None
        elif system == "Windows":
            result = subprocess.run(
                ["powershell", "-command", "Get-Clipboard"],
                capture_output=True, check=True
            )
            return result.stdout.decode("utf-8", errors="replace")
    except Exception:
        return None


def copy_to_clipboard(text):
    system = platform.system()
    try:
        if system == "Darwin":
            subprocess.run("pbcopy", input=text.encode(), check=True)
            return True
        elif system == "Linux":
            for cmd in [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"], ["wl-copy"]]:
                try:
                    subprocess.run(cmd, input=text.encode(), check=True)
                    return True
                except FileNotFoundError:
                    continue
            return False
        elif system == "Windows":
            subprocess.run(
                ["powershell", "-command", "$input | Set-Clipboard"],
                input=text.encode("utf-8"), check=True
            )
            return True
    except Exception:
        return False
    return False


def pick_transcript(transcript_list, preferred):
    """Return (transcript, was_translated)."""
    available = sorted(transcript_list, key=lambda t: t.is_generated)  # manual first

    def same_lang(a, b):
        return a == b or a.split("-")[0] == b.split("-")[0]

    # 1. A real transcript in a preferred language (manual beats auto)
    for code in preferred:
        for t in available:
            if same_lang(t.language_code, code):
                return t, False

    # 2. Auto-translate an available transcript into a preferred language
    for code in preferred:
        for t in available:
            if t.is_translatable and any(
                same_lang(l.language_code, code) for l in t.translation_languages
            ):
                return t.translate(code), True

    # 3. Nothing matches: old behaviour (first manual, else first generated)
    if available:
        return available[0], False
    raise NoTranscriptFound(video_id=None, requested_language_codes=[], transcript_data=[])


def fetch_transcript(video_id, lang=None, timestamps=False):
    """
    Fetch transcript. Returns (text, metadata_block_or_None).
    metadata_block is appended when transcript is auto-generated/translated.
    """
    api = YouTubeTranscriptApi()
    preferred = [l.strip() for l in lang.split(",")] if lang else DEFAULT_LANGS

    chosen, translated = pick_transcript(api.list(video_id), preferred)
    kind = "translated" if translated else ("auto-generated" if chosen.is_generated else "manual")
    print(f"  Language: {chosen.language} ({chosen.language_code}, {kind})", file=sys.stderr)

    meta_block = None
    if chosen.is_generated:
        meta = fetch_metadata(video_id)
        meta_block = format_metadata(
            meta, "Transcript is auto-generated or machine-translated and may contain errors."
        )

    transcript = chosen.fetch()

    if timestamps:
        lines = []
        for seg in transcript:
            m, s = divmod(int(seg.start), 60)
            lines.append(f"[{m:02d}:{s:02d}] {seg.text}")
        text = "\n".join(lines)
    else:
        text = " ".join(seg.text for seg in transcript)

    return text, meta_block


def resolve_input(positional):
    if positional:
        raw = positional[0]
        video_id = extract_video_id(raw)
        if video_id:
            return video_id, f"argument: {raw}"
        if raw.startswith("http") or "youtube" in raw or "youtu.be" in raw:
            return None, f"⚠ Could not extract a YouTube video ID from URL: {raw}"
        return None, f"⚠ '{raw}' is not a valid YouTube URL or video ID."

    print("No URL provided. Checking clipboard...", file=sys.stderr)
    clipboard = read_clipboard()

    if clipboard is None:
        return None, (
            "⚠ Could not read clipboard.\n"
            "  On Linux, install one of: xclip, xsel, or wl-clipboard.\n"
            "  Usage: yt-transcript <url_or_id>"
        )

    clipboard = clipboard.strip()
    if not clipboard:
        return None, "⚠ Clipboard is empty. Copy a YouTube URL and try again."

    video_id = extract_video_id(clipboard)
    if video_id:
        print(f"  Found YouTube URL in clipboard: {clipboard[:80]}", file=sys.stderr)
        return video_id, f"clipboard"

    preview = clipboard[:80].replace("\n", " ")
    return None, (
        f"⚠ Clipboard does not contain a YouTube URL.\n"
        f"  Clipboard preview: \"{preview}\"\n"
        f"  Usage: yt-transcript <url_or_id>"
    )


def main():
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    positional = [a for a in sys.argv[1:] if not a.startswith("--")]

    timestamps = "--timestamps" in flags
    no_copy    = "--no-copy"    in flags

    lang = None
    for f in flags:
        if f.startswith("--lang="):
            lang = f.split("=", 1)[1]

    if "--help" in flags or "-h" in flags:
        print(
            "Usage: yt-transcript [url_or_id] [--lang=CODE] [--timestamps] [--no-copy]\n"
            "\n"
            "  url_or_id      YouTube URL, youtu.be link, or 11-char video ID.\n"
            "                 If omitted, the clipboard is checked automatically.\n"
            "\n"
            "  --lang=CODE    Language code(s) to prefer, comma-separated (e.g. ru,en).\n"
            "                 Default: auto-detect (manual transcripts preferred).\n"
            "  --timestamps   Prefix each line with [MM:SS].\n"
            "  --no-copy      Print transcript but do not copy to clipboard.\n"
        )
        sys.exit(0)

    video_id, source = resolve_input(positional)
    if not video_id:
        print(source, file=sys.stderr)
        sys.exit(1)

    try:
        output, meta_block = fetch_transcript(video_id, lang=lang, timestamps=timestamps)

    except VideoUnavailable:
        print(f"⚠ Video '{video_id}' is unavailable or private.", file=sys.stderr)
        # Still append metadata so the user knows what they had
        meta = fetch_metadata(video_id)
        print(format_metadata(meta, "Video unavailable or private."), file=sys.stderr)
        sys.exit(1)

    except TranscriptsDisabled:
        meta = fetch_metadata(video_id)
        block = format_metadata(meta, "Transcripts are disabled for this video.")
        print(f"⚠ Transcripts are disabled for '{video_id}'.", file=sys.stderr)
        print(block)
        if not no_copy:
            copy_to_clipboard(block)
        sys.exit(1)

    except NoTranscriptFound:
        meta = fetch_metadata(video_id)
        block = format_metadata(meta, "No transcript found in any language.")
        print(f"⚠ No transcript found for '{video_id}'.", file=sys.stderr)
        print(block)
        if not no_copy:
            ok = copy_to_clipboard(block)
            if ok:
                print("✓ Metadata copied to clipboard.", file=sys.stderr)
        sys.exit(1)

    except CouldNotRetrieveTranscript as e:
        print(f"⚠ Could not retrieve transcript: {e}", file=sys.stderr)
        sys.exit(1)

    except Exception as e:
        print(f"⚠ Unexpected error: {e}", file=sys.stderr)
        sys.exit(1)

    # Combine transcript + optional metadata block
    full_output = output + (meta_block if meta_block else "")
    print(full_output)

    if not no_copy:
        ok = copy_to_clipboard(full_output)
        if ok:
            print("\n✓ Transcript copied to clipboard.", file=sys.stderr)
        else:
            print(
                "\n⚠ Could not copy to clipboard.\n"
                "  On Linux, install one of: xclip, xsel, or wl-clipboard.",
                file=sys.stderr,
            )


if __name__ == "__main__":
    main()
