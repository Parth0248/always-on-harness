"""Render the walkthrough, timed transcript, captions, and upload thumbnail."""
import argparse
from functools import lru_cache
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import textwrap
import wave

from PIL import Image, ImageDraw, ImageFont
from piper_tts import PiperVoice, SynthesisConfig


SIZE = (1920, 1080)
FPS = 24
BG, PANEL, LINE = "#151715", "#1c1f1c", "#363a33"
TEXT, MUTED, ACCENT, GREEN = "#f4efe1", "#b0b5a8", "#f4a277", "#b7d5a7"
BROWSER_BOX = (64, 142, 1472, 934)
ROOT = Path(__file__).resolve().parents[1]
STORY = ROOT / "scripts" / "video_story.json"


@lru_cache
def font(kind, size):
    names = {"main": "segoeui.ttf", "bold": "segoeuib.ttf", "mono": "consola.ttf"}
    if os.name == "nt":
        path = Path(os.environ["WINDIR"]) / "Fonts" / names[kind]
    else:
        names = {"main": "DejaVuSans.ttf", "bold": "DejaVuSans-Bold.ttf", "mono": "DejaVuSansMono.ttf"}
        path = Path("/usr/share/fonts/truetype/dejavu") / names[kind]
    return ImageFont.truetype(str(path), size)


def add(draw, x, y, words, kind="main", size=30, color=TEXT):
    draw.text((x, y), words, font=font(kind, size), fill=color)


def wrap(draw, words, kind, size, width):
    line = ""
    for word in words.split():
        proposed = (line + " " + word).strip()
        if line and draw.textlength(proposed, font=font(kind, size)) > width:
            yield line
            line = word
        else:
            line = proposed
    if line:
        yield line


def browser_image(canvas, image, area):
    x1, y1, x2, y2 = area
    screenshot = Image.open(image).convert("RGB")
    screenshot.thumbnail((x2 - x1, y2 - y1), Image.Resampling.LANCZOS)
    canvas.paste(screenshot, (x1, y1))


def chapter_slide(scene, index, count, footage):
    canvas = Image.new("RGB", SIZE, BG)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((64, 42, 113, 91), fill=ACCENT)
    add(draw, 78, 50, "R", "mono", 31, BG)
    add(draw, 133, 55, "RELAY / ALWAYS-ON HARNESS", "mono", 23, MUTED)
    add(draw, 1656, 56, f"{index + 1:02d} / {count:02d}", "mono", 23, MUTED)
    draw.line((64, 107, 1856, 107), fill=LINE, width=2)
    draw.rectangle((64, 105, 64 + round(1792 * (index + 1) / count), 109), fill=ACCENT)
    draw.line((64, 958, 1856, 958), fill=LINE, width=2)
    style = scene["type"]
    headline = scene["headline"]
    if style in ("screen", "motion"):
        x1, y1, x2, y2 = BROWSER_BOX
        draw.rounded_rectangle((x1 - 2, y1 - 2, x2 + 2, y2 + 2), radius=9, outline=LINE, width=2)
        if style == "screen":
            browser_image(canvas, footage / scene["file"], BROWSER_BOX)
        else:
            draw.rectangle(BROWSER_BOX, fill=PANEL)
        x, y = 1515, 179
        for line in wrap(draw, headline[0], "bold", 39, 335):
            add(draw, x, y, line, "bold", 39)
            y += 49
        y += 30
        for note in scene["notes"]:
            draw.line((x, y - 7, 1854, y - 7), fill=LINE, width=2)
            for line in wrap(draw, note, "main", 25, 330):
                add(draw, x, y + 5, line, size=25, color=MUTED)
                y += 34
            y += 22
    elif style == "flow":
        add(draw, 90, 164, headline[0], "bold", 78)
        layout = [
            (90, 390, "INBOX", "Messages and timer events"),
            (460, 390, "WORKER", "Claims an event"),
            (830, 390, "RUNNER", "Returns a structured plan"),
            (1200, 390, "APPROVAL", "Owner decides on exports"),
            (1570, 390, "OUTBOX", "Replies and receipts"),
            (90, 650, "TIMERS", "Wake the worker by queuing an event"),
            (830, 650, "MEMORY", "Add saved notes to each turn"),
        ]
        for x, y, title, note in layout:
            draw.rounded_rectangle((x, y, x + 270, y + 150), radius=12, fill=PANEL, outline=LINE, width=2)
            add(draw, x + 21, y + 18, title, "mono", 25, ACCENT)
            for i, line in enumerate(wrap(draw, note, "main", 23, 230)):
                add(draw, x + 21, y + 66 + 28 * i, line, size=23, color=MUTED)
        for x in (360, 730, 1100, 1470):
            add(draw, x + 27, 436, "→", "main", 38, GREEN)
        for x in (90, 830):
            add(draw, x + 111, 551, "↑", "main", 39, GREEN)
        add(draw, 1200, 660, "SQLite stores the durable state.", "main", 32, GREEN)
    elif style == "setup":
        add(draw, 92, 176, headline[0], "bold", 75)
        commands = [
            ("LOCAL", "python -m harness", "Open http://127.0.0.1:8765"),
            ("CONTAINER", "docker compose up -d --build", "Persistent volume + restart policy"),
            ("REMOTE CONSOLE", "ssh -L 8765:127.0.0.1:8765 user@server", "Open the console through the tunnel"),
        ]
        for i, (label, command, context) in enumerate(commands):
            y = 348 + 180 * i
            draw.rounded_rectangle((92, y, 1828, y + 142), radius=12, fill=PANEL, outline=LINE, width=2)
            add(draw, 121, y + 20, label, "mono", 21, ACCENT)
            add(draw, 119, y + 66, command, "mono", 32)
            add(draw, 1200, y + 70, context, size=27, color=MUTED)
    else:
        add(draw, 93, 198, scene["caption"], "mono", 31, ACCENT)
        for i, line in enumerate(headline):
            add(draw, 86, 291 + 148 * i, line, "bold", 124)
        for i, note in enumerate(scene["notes"]):
            add(draw, 96, 650 + 58 * i, note, "mono" if style == "end" else "main", 31, MUTED)
        if style == "title":
            src = (1215, 295, 1860, 663)
            draw.rounded_rectangle((1212, 292, 1863, 667), radius=10, outline=LINE, width=3)
            browser_image(canvas, footage / "03-inbox-reply.png", src)
            add(draw, 1216, 697, "A live run of Relay", "mono", 23, GREEN)
    return canvas


def ffmpeg(*args, cwd=None):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, args)],
                   check=True, cwd=cwd)


def probe_duration(filename):
    result = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(filename),
    ], text=True)
    return float(result.strip())


def timestamp(seconds, millis=False):
    total = round(seconds * 1000) if millis else math.floor(seconds) * 1000
    minutes, remainder = divmod(total, 60000)
    hours, minutes = divmod(minutes, 60)
    seconds, fraction = divmod(remainder, 1000)
    if millis:
        return f"{hours:02}:{minutes:02}:{seconds:02},{fraction:03}"
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes:02}:{seconds:02}"


def cues(line, start, end):
    rows = textwrap.wrap(line, width=51, break_long_words=False, break_on_hyphens=False)
    groups = ["\n".join(rows[index:index + 2]) for index in range(0, len(rows), 2)]
    length = sum(len(group) for group in groups)
    position = start
    for group in groups:
        next_position = position + (end - start) * len(group) / length
        yield position, next_position, group
        position = next_position


def synthesize(voice, lines, path, minimum):
    rate = voice.config.sample_rate
    markers = []
    position = 0.32
    with wave.open(str(path), "wb") as track:
        track.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        track.writeframes(bytes(round(position * rate) * 2))
        for line in lines:
            spoken = line.replace("SQLite", "sequel lite").replace("Markdown", "Mark down")
            spoken = spoken.replace("Python module harness", "Python dash m harness")
            capture = io.BytesIO()
            with wave.open(capture, "wb") as segment:
                voice.synthesize_wav(spoken, segment, SynthesisConfig(length_scale=1.02, volume=0.82))
            capture.seek(0)
            with wave.open(capture, "rb") as segment:
                duration = segment.getnframes() / rate
                track.writeframes(segment.readframes(segment.getnframes()))
            markers.extend(cues(line, position, position + duration))
            track.writeframes(bytes(round(0.24 * rate) * 2))
            position += duration + 0.24
        duration = math.ceil(max(minimum, position + 0.48) * FPS) / FPS
        track.writeframes(bytes(round((duration - position) * rate) * 2))
    return duration, markers


def encode_scene(slide, narration, output, duration, motion=None):
    args = ["-loop", "1", "-framerate", str(FPS), "-i", slide, "-i", narration]
    if motion:
        x1, y1, x2, y2 = BROWSER_BOX
        filters = (
            f"[2:v]scale={x2-x1}:{y2-y1},fps={FPS},tpad=stop_mode=clone:stop_duration=60[footage];"
            f"[0:v][footage]overlay={x1}:{y1}[out]"
        )
        args += ["-i", motion, "-filter_complex_threads", "2", "-filter_complex", filters, "-map", "[out]"]
    else:
        args += ["-map", "0:v:0"]
    args += ["-map", "1:a:0", "-t", f"{duration:.6f}", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "19", "-pix_fmt", "yuv420p", "-threads", "4", "-c:a", "aac", "-ar", "48000",
             "-b:a", "128k", output]
    ffmpeg(*args)


def render(args):
    args.output.mkdir(parents=True, exist_ok=True)
    args.work.mkdir(parents=True, exist_ok=True)
    story = json.loads(STORY.read_text(encoding="utf-8"))
    voice = PiperVoice.load(args.voice)
    recording = args.footage / "browser-demo.webm"
    recording_duration = probe_duration(recording)
    timecode = 0.0
    transcript = ["# Relay video transcript", "", "The walkthrough uses synthetic narration and real browser captures.", ""]
    chapters = []
    subtitles = []
    segment_names = []

    for index, scene in enumerate(story):
        prefix = f"segment-{index + 1:02}"
        slide = args.work / (prefix + ".png")
        narration = args.work / (prefix + ".wav")
        output = args.work / (prefix + ".mp4")
        chapter_slide(scene, index, len(story), args.footage).save(slide)
        motion = recording if scene["type"] == "motion" else None
        duration, markers = synthesize(voice, scene["lines"], narration, recording_duration if motion else 0)
        encode_scene(slide, narration, output, duration, motion)
        chapters.append(f'{timestamp(timecode)} {scene["title"]}')
        transcript += [f'## {timestamp(timecode)} {scene["title"]}', "", " ".join(scene["lines"]), ""]
        for start, end, words in markers:
            subtitles.append(f"{len(subtitles) + 1}\n{timestamp(timecode + start, True)} --> "
                             f"{timestamp(timecode + end, True)}\n{words}\n")
        timecode += duration
        segment_names.append(output.name)
        print(f"{chapters[-1]} ({duration:.1f}s)", flush=True)

    captions = args.output / "relay-captions.srt"
    captions.write_text("\n".join(subtitles), encoding="utf-8")
    (args.output / "transcript.md").write_text("\n".join(transcript), encoding="utf-8")
    (args.output / "chapters.txt").write_text("\n".join(chapters) + "\n", encoding="utf-8")
    shutil.copyfile(captions, args.work / "captions.srt")
    (args.work / "segments.txt").write_text("".join(f"file '{name}'\n" for name in segment_names), encoding="ascii")
    ffmpeg("-f", "concat", "-safe", "1", "-i", "segments.txt", "-c", "copy", "joined.mp4", cwd=args.work)
    style = ("FontName=DejaVu Sans,FontSize=9,PrimaryColour=&H00F4EFE1,"
             "OutlineColour=&H00151715,Outline=1,Shadow=0,MarginV=9")
    ffmpeg("-i", "joined.mp4", "-vf", f"subtitles=captions.srt:force_style='{style}'", "-c:v", "libx264",
           "-preset", "veryfast", "-crf", "20", "-threads", "4", "-c:a", "copy", "-movflags", "+faststart",
           args.output / "relay-walkthrough.mp4", cwd=args.work)
    ffmpeg("-i", recording, "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", args.output / "browser-demo.mp4")
    shutil.copyfile(args.footage / "project-handoff.md", args.output / "project-handoff.md")

    thumbnail = chapter_slide(story[0], 0, len(story), args.footage).resize((1280, 720), Image.Resampling.LANCZOS)
    thumbnail.save(args.output / "thumbnail.jpg", quality=92, optimize=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", type=Path, required=True)
    parser.add_argument("--footage", type=Path, required=True)
    parser.add_argument("--work", type=Path, default=ROOT / ".build" / "video")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    for name in ("voice", "footage", "work", "output"):
        setattr(args, name, getattr(args, name).resolve())
    render(args)


if __name__ == "__main__":
    main()
