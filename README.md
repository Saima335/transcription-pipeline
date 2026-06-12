# Transcription Pipeline

Quick project for the assessment - a small script/API that takes audio in
and gives back a transcript with timestamps. Built with `faster-whisper`
so it runs locally without needing any cloud API keys.

## Setup

```bash
pip install -r requirements.txt
```

You'll also need `ffmpeg` installed and on your PATH (used for converting
audio formats and chunking long files):

```bash
# mac
brew install ffmpeg

# ubuntu/debian
sudo apt install ffmpeg
```

## Running it

Command line, single file:

```bash
python transcribe.py sample.mp3
python transcribe.py sample.wav --model small --output result.json
```

Try it without a real audio file (just to see the shape of the output):

```bash
python transcribe.py --mock
```

As an API:

```bash
uvicorn api:app --reload
```

Then:

```bash
curl -F "file=@sample.mp3" http://localhost:8000/transcribe
# -> {"job_id": "...", "status": "queued"}

curl http://localhost:8000/transcribe/<job_id>
# -> {"status": "done", "result": {...transcript with segments...}}
```

---

## Part 1 answers

### Q1 - Accepting audio input
`transcribe.py` takes a file path as an argument (or the API takes a file
upload). I didn't restrict this too tightly - I check the extension
against a small allow-list (`wav, mp3, m4a, flac, ogg, webm`) mostly to
catch obviously wrong files early, but the real work of "can we read this"
is left to ffmpeg, which handles basically anything.

### Q2 - Transcribing speech to text
Using `faster-whisper` (CTranslate2 implementation of Whisper). I picked
this over the regular `openai-whisper` package because it's noticeably
faster on CPU and uses less memory, which matters if this is ever going to
run on something that isn't a beefy GPU box. Default model is `base` -
good enough for a demo, but the model size is a CLI flag so it's easy to
bump to `small`/`medium` for better accuracy when accuracy matters more
than speed.

### Q3 - Timestamps per segment
faster-whisper already returns segment-level timestamps, so I just map
those into a simple JSON structure:

```json
{
  "start": 4.1,
  "end": 9.3,
  "text": "Just checking that the transcription pipeline"
}
```

This is the natural unit to show in something like a video player with
clickable transcript lines - click a line, jump to that timestamp.

### Q4 - Handling different audio formats
Honestly, the easiest way to deal with this is to not deal with it -
every input file gets piped through `ffmpeg` first and converted to mono
16kHz WAV, which is what Whisper-style models expect anyway. So whether
someone uploads an mp3, a voice memo m4a, or a webm from a browser
recording, by the time it hits the model it's all the same format. If
ffmpeg can decode it, we can transcribe it.

### Q5 - Long audio files
For anything short (a few minutes), I just run the whole file through
faster-whisper directly - it handles that fine on its own, and the
`vad_filter=True` option skips over silence which speeds things up.

For genuinely long files (think: an hour-long meeting recording), I added
`chunker.py` which splits the audio into ~10 minute chunks with a small
overlap between them. The reasons for chunking rather than just throwing
the whole file at the model:

- Memory stays predictable regardless of file length
- If the process crashes or gets killed partway through, you've only lost
  one chunk's worth of work, not the whole job
- Chunks can be transcribed in parallel by separate workers, which is a
  big win for turnaround time on long files
- It gives a natural progress indicator ("7 of 12 chunks done") for a UI

The small overlap (a couple seconds) between chunks is there so a word
that happens to fall exactly on a chunk boundary doesn't get cut in half
and lost. When stitching segments back together, timestamps just get the
chunk's start offset added back on so they're relative to the original
file again.

---

## Part 2 - System design (no code, just the thinking)

### Q6 - Concurrent uploads
The API endpoint itself should do as little work as possible - just accept
the file, save it somewhere durable (object storage, not local disk), write
a row to a jobs table with status `queued`, and return a job id
immediately. The actual transcription work goes onto a queue (SQS, Redis +
RQ/Celery, whatever fits the stack) and a pool of worker processes pull
jobs off that queue.

This decouples "how many people are uploading right now" from "how many
transcriptions we can run at once" - the queue just gets longer if uploads
spike, and workers chew through it at whatever rate they can sustain.
Worker count can scale horizontally (more machines/containers) independent
of the API layer.

For the demo API I used a background thread per request just to keep
things simple and runnable without extra infra, but that obviously
wouldn't hold up under real concurrent load - it's there to show the
shape of "upload returns fast, processing happens separately".

### Q7 - Storing audio and transcripts
- **Raw audio** goes into object storage (S3 or equivalent) under something
  like `audio/{job_id}/original.<ext>`. Not in a database - audio files are
  big and DBs aren't great at that.
- **Transcripts** (the JSON with segments) I'd store in a database -
  either as a JSON/JSONB column if using Postgres, or as a separate
  `segments` table (job_id, start, end, text) if I wanted to query/search
  within transcripts later (e.g. "find all segments mentioning X").
  A separate table feels nicer for anything beyond a toy project since it
  makes search and partial updates much easier.
- A `jobs` table ties it together: job id, status, original filename,
  storage path, timestamps (created/started/finished), and error message
  if it failed.

### Q8 - Retrying / recovering failed transcriptions
A few layers here:

- **Automatic retries for transient stuff** - if a worker crashes, the OS
  reboots, network blip while reading from storage, etc, the queue should
  put the job back for another worker to pick up (most queue systems do
  this if a worker doesn't ack within some timeout). Cap it at maybe 3
  attempts so a genuinely broken file doesn't loop forever.
- **Dead-letter queue** for jobs that fail repeatedly - after N retries,
  move it out of the main queue into a separate "needs human look" queue/
  table instead of silently dropping it or retrying forever.
- **Idempotency** - re-running a job for the same audio should just
  overwrite/replace the previous (failed) result rather than creating
  duplicates, so retries are safe.
- **Visibility** - the jobs table tracks status (`queued`, `processing`,
  `done`, `failed`) plus an error message, so it's easy to query "show me
  everything that's been failing" and either manually retrigger or dig
  into why (corrupt file? unsupported codec? model crashed on something
  specific?).

### Q9 - Exposing this as an API
Roughly the shape I already sketched in `api.py`, just scaled up:

- `POST /transcriptions` - upload a file (or give a pre-signed URL to
  upload directly to object storage, which scales better than streaming
  big files through the API server). Returns `{ "job_id": "..." }`.
- `GET /transcriptions/{job_id}` - returns status and, once done, the
  transcript (text + segments).
- `GET /transcriptions/{job_id}/segments?start=..&end=..` - optional, for
  pulling just a slice of a long transcript.
- Maybe `DELETE /transcriptions/{job_id}` for cleanup/GDPR-type requests.

For long transcriptions, polling the status endpoint is the simplest
option and works fine. If a more "live" feel is needed, a webhook
(client gives a callback URL, we POST to it when done) or websocket/
server-sent-events for progress updates would be the next step up.

Auth would be a standard API key or bearer token per client, with rate
limiting at the gateway level so one client can't flood the queue and
starve everyone else.

---

## A few other notes / things I'd do differently with more time

- Add proper logging and metrics (queue depth, average processing time per
  minute of audio, error rates) - useful for knowing when to scale workers.
- Language detection is automatic right now (Whisper does this itself),
  but for a product I'd probably let the user override it, since
  auto-detect can get confused on short clips or mixed-language audio.
- Didn't add tests given the time box, but `transcribe.py` is structured
  so the conversion, transcription, and CLI bits are separate functions -
  each would be straightforward to unit test (especially with the `--mock`
  path standing in for the actual model).