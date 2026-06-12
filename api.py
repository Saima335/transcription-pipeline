import os
import uuid
import threading
import tempfile

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import JSONResponse

from transcribe import convert_to_wav, transcribe

app = FastAPI(title="Transcription Pipeline API")

JOBS = {}

UPLOAD_DIR = tempfile.mkdtemp(prefix="uploads_")


def run_job(job_id, file_path, model_size="base"):
    JOBS[job_id]["status"] = "processing"
    try:
        wav_path = convert_to_wav(file_path)
        try:
            result = transcribe(wav_path, model_size=model_size)
        finally:
            os.remove(wav_path)

        JOBS[job_id]["status"] = "done"
        JOBS[job_id]["result"] = result

    except Exception as e:
        JOBS[job_id]["status"] = "failed"
        JOBS[job_id]["error"] = str(e)

    finally:
        # clean up the uploaded file once we're done with it either way
        if os.path.exists(file_path):
            os.remove(file_path)


@app.post("/transcribe")
async def submit_transcription(file: UploadFile = File(...)):
    ext = os.path.splitext(file.filename)[1].lower()
    allowed = [".wav", ".mp3", ".m4a", ".flac", ".ogg", ".webm"]

    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type {ext}")

    job_id = str(uuid.uuid4())
    saved_path = os.path.join(UPLOAD_DIR, f"{job_id}{ext}")

    with open(saved_path, "wb") as f:
        f.write(await file.read())

    JOBS[job_id] = {"status": "queued", "result": None, "error": None}

    # kick off processing in the background so the request doesn't hang
    thread = threading.Thread(target=run_job, args=(job_id, saved_path))
    thread.start()

    return {"job_id": job_id, "status": "queued"}


@app.get("/transcribe/{job_id}")
async def get_transcription(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="job not found")

    return JSONResponse(job)