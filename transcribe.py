import argparse
import json
import os
import subprocess
import sys
import tempfile


SUPPORTED_FORMATS = [".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm"]


def convert_to_wav(input_path, target_sr=16000):
    fd, out_path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)

    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-ac", "1",            # mono
        "-ar", str(target_sr), # 16kHz
        "-vn",                 # drop any video stream if present
        out_path,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed to convert {input_path}:\n{result.stderr}")

    return out_path


def transcribe(audio_path, model_size="base", language=None):
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")

    segments, info = model.transcribe(
        audio_path,
        language=language,   # None = auto-detect
        vad_filter=True,     # skips silence, helps a lot with long files
    )

    output_segments = []
    full_text_parts = []

    for seg in segments:
        output_segments.append({
            "start": round(seg.start, 2),
            "end": round(seg.end, 2),
            "text": seg.text.strip(),
        })
        full_text_parts.append(seg.text.strip())

    return {
        "language": info.language,
        "duration": round(info.duration, 2),
        "text": " ".join(full_text_parts),
        "segments": output_segments,
    }


def mock_result():
    return {
        "language": "en",
        "duration": 12.4,
        "text": "Hi, this is a quick test recording. Just checking that the "
                "transcription pipeline picks up timestamps correctly.",
        "segments": [
            {"start": 0.0, "end": 4.1, "text": "Hi, this is a quick test recording."},
            {"start": 4.1, "end": 9.3, "text": "Just checking that the transcription pipeline"},
            {"start": 9.3, "end": 12.4, "text": "picks up timestamps correctly."},
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Transcribe an audio file with timestamps.")
    parser.add_argument("audio_file", nargs="?", help="Path to the audio file (wav, mp3, etc.)")
    parser.add_argument("--model", default="base", help="Whisper model size (tiny/base/small/medium)")
    parser.add_argument("--language", default=None, help="Force a language code (e.g. en). Default: auto-detect")
    parser.add_argument("--output", default=None, help="Where to save the JSON result. Prints to stdout if not set.")
    parser.add_argument("--mock", action="store_true", help="Skip real transcription, return sample output")

    args = parser.parse_args()

    if args.mock:
        result = mock_result()
    else:
        if not args.audio_file:
            parser.error("audio_file is required unless --mock is used")

        if not os.path.exists(args.audio_file):
            print(f"File not found: {args.audio_file}")
            sys.exit(1)

        ext = os.path.splitext(args.audio_file)[1].lower()

        converted_path = convert_to_wav(args.audio_file)
        try:
            result = transcribe(converted_path, model_size=args.model, language=args.language)
        finally:
            os.remove(converted_path)

        result["source_file"] = args.audio_file
        result["source_format"] = ext

    output_json = json.dumps(result, indent=2)

    if args.output:
        with open(args.output, "w") as f:
            f.write(output_json)
        print(f"Wrote transcript to {args.output}")
    else:
        print(output_json)


if __name__ == "__main__":
    main()