# Reproduce the walkthrough

The walkthrough combines the playable browser test, screenshots from its actual requests, a separate screenshot from a live Claude SDK check, and original synthetic narration. The release includes the final 1080p video, an uninterrupted silent browser replay, a timestamped transcript, timed captions, an upload thumbnail, and demo evidence.

## Capture browser footage

Install the browser requirements described in the README and Playwright's recording support.

```sh
python -m playwright install ffmpeg
python scripts/demo.py --capture .build/footage --record
python scripts/demo.py --capture .build/footage --claude-smoke
```

The second command needs SDK authentication because it captures the Claude reply. Both scripts use temporary data and synthetic requests. Each run saves its evidence under the specified capture folder.

## Render the video and transcript

Install FFmpeg with `libx264` and the `subtitles` filter, FFprobe, and the Python dependencies in `requirements-video.txt`. Use the Lessac medium voice from the Piper voice repository. Keep the ONNX model and its matching configuration together. The recipe uses Segoe UI and Consolas on Windows, and DejaVu fonts on Linux.

- [Lessac medium voice and configuration](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium)
- [Piper TTS](https://github.com/OHF-Voice/piper1-gpl)

```sh
python -m pip install -r requirements-video.txt
python scripts/render_video.py --voice /path/to/en_US-lessac-medium.onnx --footage .build/footage
```

The narration source is [video_story.json](../scripts/video_story.json). The renderer stores the outputs in `dist`. It times the caption cues from the narrated WAV segments and produces both open captions in the video and a separate SRT file. `chapters.txt` can be pasted into the video description.
