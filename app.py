from pathlib import Path
import os, json, uuid, shutil
import httpx
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE = Path(__file__).parent
DATA = Path(os.getenv("DATA_DIR", "/tmp/apnasur-data"))
DATA.mkdir(parents=True, exist_ok=True)
ACE = os.getenv("ACESTEP_API_URL", "https://api.acemusic.ai").rstrip("/")
KEY = os.getenv("ACESTEP_API_KEY", "").strip()
app = FastAPI(title="ApnaSur AI Music Studio")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

def auth_headers():
    if not KEY:
        raise HTTPException(503, "Add ACESTEP_API_KEY in Render Environment to connect the cloud API.")
    return {"Authorization": f"Bearer {KEY}"}

def api_error(response):
    try:
        payload = response.json()
        message = (payload.get("error") or {}).get("message") or payload.get("detail") or str(payload)
    except Exception:
        message = response.text[:500] or f"Cloud API returned HTTP {response.status_code}"
    return message

@app.get("/")
def home():
    return FileResponse(BASE / "static" / "index.html")

@app.get("/api/status")
async def status():
    if not KEY:
        return {"generation": "not_configured", "engine": "ACE Music Cloud API", "message": "API key not configured"}
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(ACE + "/v1/tasks?limit=1", headers=auth_headers())
        if r.is_success:
            return {"generation": "connected", "engine": "ACE Music Cloud API"}
        return {"generation": "unreachable", "engine": "ACE Music Cloud API", "message": api_error(r)}
    except httpx.HTTPError as exc:
        return {"generation": "unreachable", "engine": "ACE Music Cloud API", "message": str(exc)}

@app.post("/api/project")
async def project(
    lyrics: str = Form(...), genre: str = Form("Pop"), language: str = Form("Hindi"),
    mood: str = Form("Emotional"), tempo: int = Form(100), direction: str = Form(""),
    delivery: str = Form("Natural / expressive"), voice: UploadFile | None = File(None)
):
    lyrics = lyrics.strip()
    if not lyrics:
        raise HTTPException(400, "Add your lyrics.")
    if len(lyrics) > 5000:
        raise HTTPException(400, "Lyrics must be 5,000 characters or fewer for this API.")
    pid = uuid.uuid4().hex[:12]
    voice_name = None
    if voice and voice.filename:
        ext = Path(voice.filename).suffix.lower()
        if ext not in {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"}:
            raise HTTPException(400, "Use WAV, MP3, M4A, OGG or FLAC.")
        voice_name = pid + ext
        with (DATA / voice_name).open("wb") as f:
            shutil.copyfileobj(voice.file, f)
    meta = {
        "id": pid, "lyrics": lyrics, "genre": genre, "language": language,
        "mood": mood, "tempo": tempo, "direction": direction,
        "delivery": delivery, "voice_file": voice_name
    }
    (DATA / (pid + ".json")).write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return {"project_id": pid, "status": "saved"}

@app.post("/api/generate/{pid}")
async def generate(pid: str):
    p = DATA / (pid + ".json")
    if not p.exists():
        raise HTTPException(404, "Project not found.")
    m = json.loads(p.read_text(encoding="utf-8"))
    caption = (
        f"{m['genre']} song, {m['mood']} mood, {m['language']} lyrics, "
        f"around {m['tempo']} BPM, {m['delivery']} vocal delivery. "
        f"{m['direction']}".strip()
    )[:2000]
    body = {
        "capability": "song_generate",
        "params": {
            "model": os.getenv("ACE_MUSIC_MODEL", "acemusic1.0"),
            "caption": caption,
            "lyrics": m["lyrics"],
            "formats": ["mp3"]
        }
    }
    task_key = str(uuid.uuid4())
    try:
        async with httpx.AsyncClient(timeout=300) as client:
            r = await client.post(
                ACE + "/v1/tasks", headers={**auth_headers(), "Idempotency-Key": task_key},
                json=body
            )
        if not r.is_success:
            raise HTTPException(r.status_code, api_error(r))
        payload = r.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Cloud API request failed: {exc}")
    task_id = payload.get("task_id")
    if not task_id:
        raise HTTPException(502, "Cloud API returned no task ID.")
    m["task_id"] = task_id
    (DATA / (pid + ".json")).write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    return {
        "task_id": task_id,
        "voice_note": "This cloud API generates vocals from lyrics and style prompts. It does not clone the uploaded voice; your reference recording is kept only with this project and is not sent to the provider."
    }

@app.get("/api/generation/{task}")
async def generation(task: str):
    if not KEY:
        raise HTTPException(503, "Cloud API key not configured.")
    try:
        async with httpx.AsyncClient(timeout=45) as client:
            r = await client.get(ACE + "/v1/tasks/" + task, headers=auth_headers())
        if not r.is_success:
            raise HTTPException(r.status_code, api_error(r))
        data = r.json()
    except httpx.HTTPError as exc:
        raise HTTPException(502, str(exc))
    state = data.get("status")
    if state in {"queued", "running", "streaming"}:
        return {"status": "generating", "message": f"Song status: {state}…"}
    if state == "failed":
        err = data.get("error") or {}
        return {"status": "failed", "message": err.get("message", "Generation failed.")}
    if state != "succeeded":
        return {"status": "generating", "message": "Waiting for the cloud API…"}
    songs = (data.get("result") or {}).get("songs") or []
    if not songs:
        raise HTTPException(502, "Cloud API completed but returned no song.")
    song_url = songs[0].get("url") or songs[0].get("audio_url")
    if not song_url:
        raise HTTPException(502, "Cloud API returned no downloadable audio URL.")
    try:
        async with httpx.AsyncClient(timeout=180, follow_redirects=True) as client:
            audio_response = await client.get(song_url)
            audio_response.raise_for_status()
        (DATA / (task + ".mp3")).write_bytes(audio_response.content)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"Audio download failed: {exc}")
    return {"status": "completed", "audio_url": "/api/audio/" + task, "price_usd": data.get("price_usd")}

@app.get("/api/audio/{task}")
def audio(task: str):
    f = DATA / (task + ".mp3")
    if not f.exists():
        raise HTTPException(404, "Audio not ready.")
    return FileResponse(f, filename="apnasur-song.mp3", media_type="audio/mpeg")

@app.get("/api/download/{pid}")
def brief(pid: str):
    f = DATA / (pid + ".json")
    if not f.exists():
        raise HTTPException(404, "Project not found.")
    return FileResponse(f, filename="apnasur-project.json", media_type="application/json")
