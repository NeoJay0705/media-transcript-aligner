# media-transcript-aligner

A small local web app. Paste a YouTube URL; it downloads the audio, transcribes it on the GPU
(faster-whisper large-v3), restores punctuation, splits the text into sentences with padded
playback ranges, and shows a sentence list where you can play any sentence on its own
(stop after the sentence, repeat it, or play continuously).

The service is single-user and binds to `127.0.0.1` only. Translation is not implemented yet.

## Requirements

- Linux with an NVIDIA GPU and a driver that supports CUDA 12.8 (PyTorch is pinned to the cu128
  wheels; Blackwell GPUs need them).
- [uv](https://docs.astral.sh/uv/) (Python 3.12 is managed by uv).
- `ffmpeg` on `PATH` (used by yt-dlp and by the tests).
- [deno](https://deno.com/), a JavaScript runtime that yt-dlp needs to resolve YouTube.
  Install it into your home directory without touching shell profiles:

  ```bash
  curl -fsSL https://deno.land/install.sh | sh -s -- --no-modify-path
  ```

  `scripts/env.sh` (used by `scripts/run.sh`) adds `~/.deno/bin` (or `$DENO_INSTALL/bin`) to
  `PATH`, so nothing else is needed.

## Setup

```bash
uv sync
uv run playwright install chromium   # only needed to run the browser tests
```

## Run

```bash
scripts/run.sh
```

Then open <http://127.0.0.1:8000>.

| Variable       | Meaning                                   | Default      |
|----------------|-------------------------------------------|--------------|
| `MTA_PORT`     | TCP port                                  | `8000`       |
| `MTA_DATA_DIR` | Directory for the database and audio files | `./data`     |

The server always binds to `127.0.0.1`; the host is not configurable. Example:

```bash
MTA_PORT=8123 MTA_DATA_DIR=~/mta-data scripts/run.sh
```

Only one server may use a data directory at a time (it is protected by `data/.lock`).

## Remote use

The server is not reachable from other machines by design. Forward the port instead.

- **SSH**: on your own machine run

  ```bash
  ssh -L 8000:127.0.0.1:8000 <host>
  ```

  and open <http://localhost:8000> in your local browser (use the same port numbers if you set
  `MTA_PORT`).
- **VS Code Remote**: forward port 8000 in the *Ports* panel and open the forwarded address.

## Updating yt-dlp

YouTube changes often; when downloads start failing, update yt-dlp:

```bash
uv lock --upgrade-package yt-dlp && uv sync
```

## Data and cache

Everything the app stores lives in the data directory (`data/` by default, git-ignored):

```
data/
├── .lock                 single-server lock
├── app.db                SQLite: videos, sentences, translations
└── videos/<youtube_id>/
    └── audio.m4a         downloaded audio (about 60 MB per hour)
```

- The home page lists every video with its size and last-opened time, and the total space used.
  **刪除** removes the database rows and the `videos/<id>/` directory of a video (after a
  confirmation). Videos that are being processed cannot be deleted.
- Failed jobs delete their own files. On start-up the server removes directories under
  `videos/` that have no database row, and marks interrupted jobs as failed.
- Nothing expires automatically; delete what you no longer need from the home page.

Model files are shared by all videos and are **not** managed by the app. They are downloaded on
first use into the Hugging Face cache, about 5 GB in total:

| Model                                             | Location                                                            |
|---------------------------------------------------|---------------------------------------------------------------------|
| `Systran/faster-whisper-large-v3`                 | `~/.cache/huggingface/hub/models--Systran--faster-whisper-large-v3` |
| `oliverguhr/fullstop-punctuation-multilang-large` | `~/.cache/huggingface/hub/models--oliverguhr--fullstop-punctuation-multilang-large` |

To reclaim the space, delete those two directories (they are downloaded again the next time a
video is processed):

```bash
rm -rf ~/.cache/huggingface/hub/models--Systran--faster-whisper-large-v3 \
       ~/.cache/huggingface/hub/models--oliverguhr--fullstop-punctuation-multilang-large
```

## Tests

```bash
uv run pytest                              # default suite (no GPU needed; includes browser tests)
uv run pytest -m e2e                       # browser tests only (headless Chromium via Playwright)
source scripts/env.sh && uv run pytest -m gpu   # real GPU, models and network
```

The browser tests start their own server on a free port with a fake processing pipeline and a
temporary data directory; they never touch `data/`.

Lint: `uv run ruff check . && uv run ruff format --check .` and
`npx @biomejs/biome@2.4.0 lint app/static`.
