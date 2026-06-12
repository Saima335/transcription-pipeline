import os
import subprocess
import tempfile


def get_duration(audio_path):
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        audio_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    return float(result.stdout.strip())


def split_audio(audio_path, chunk_length_sec=600, overlap_sec=2):
    duration = get_duration(audio_path)
    chunks = []

    start = 0.0
    tmp_dir = tempfile.mkdtemp(prefix="audio_chunks_")

    idx = 0
    while start < duration:
        chunk_path = os.path.join(tmp_dir, f"chunk_{idx:03d}.wav")

        cmd = [
            "ffmpeg", "-y",
            "-i", audio_path,
            "-ss", str(start),
            "-t", str(chunk_length_sec + overlap_sec),
            "-ac", "1", "-ar", "16000",
            chunk_path,
        ]
        subprocess.run(cmd, capture_output=True)

        chunks.append((chunk_path, start))

        start += chunk_length_sec
        idx += 1

    return chunks