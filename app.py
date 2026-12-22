from pathlib import Path
import os, json, uuid, shutil, urllib.parse
import httpx
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

BASE=Path(__file__).parent
DATA=Path(os.getenv("DATA_DIR","/tmp/apnasur-data"))
DATA.mkdir(parents=True,exist_ok=True)
ACE=os.getenv("ACESTEP_API_URL","").rstrip("/")
KEY=os.getenv("ACESTEP_API_KEY","")
app=FastAPI(title="ApnaSur AI Music Studio")
app.mount("/static",StaticFiles(directory=BASE/"static"),name="static")
def headers(): return {"Authorization":f"Bearer {KEY}"} if KEY else {}
@app.get("/")
def home(): return FileResponse(BASE/"static"/"index.html")
@app.get("/api/status")
async def status():
 if not ACE: return {"generation":"not_configured","engine":"ACE-Step 1.5","message":"Add ACESTEP_API_URL in Render environment variables to connect the generation server."}
 try:
  async with httpx.AsyncClient(timeout=8) as c: r=await c.get(ACE+"/health",headers=headers()); r.raise_for_status()
  return {"generation":"connected","engine":"ACE-Step 1.5"}
 except Exception: return {"generation":"unreachable","engine":"ACE-Step 1.5"}
@app.post("/api/project")
async def project(lyrics:str=Form(...),genre:str=Form("Pop"),language:str=Form("Hindi"),mood:str=Form("Emotional"),tempo:int=Form(100),direction:str=Form(""),delivery:str=Form("Natural"),voice:UploadFile=File(...)):
 if not lyrics.strip(): raise HTTPException(400,"Add your lyrics.")
 ext=Path(voice.filename or "voice.wav").suffix.lower()
 if ext not in {".wav",".mp3",".m4a",".ogg",".flac",".webm"}: raise HTTPException(400,"Use WAV, MP3, M4A, OGG, FLAC or WEBM.")
 pid=uuid.uuid4().hex[:12]; name=pid+ext
 with (DATA/name).open("wb") as f: shutil.copyfileobj(voice.file,f)
 meta={"id":pid,"lyrics":lyrics,"genre":genre,"language":language,"mood":mood,"tempo":tempo,"direction":direction,"delivery":delivery,"voice_file":name}
 (DATA/(pid+".json")).write_text(json.dumps(meta,ensure_ascii=False),encoding="utf-8")
 return {"project_id":pid,"status":"saved"}
@app.post("/api/generate/{pid}")
async def generate(pid:str):
 if not ACE: raise HTTPException(503,"AI engine is not connected. Configure ACESTEP_API_URL in Render.")
 p=DATA/(pid+".json")
 if not p.exists(): raise HTTPException(404,"Project not found.")
 m=json.loads(p.read_text(encoding="utf-8"))
 prompt=f"{m['genre']} song, {m['mood']} mood, {m['language']} vocals, {m['tempo']} BPM, {m['delivery']} delivery. {m['direction']}"
 fields={"prompt":prompt,"lyrics":m["lyrics"],"bpm":str(m["tempo"]),"audio_format":"mp3","inference_steps":"8","batch_size":"1","task_type":"text2music"}
 try:
  async with httpx.AsyncClient(timeout=120) as c:
   with (DATA/m["voice_file"]).open("rb") as f: r=await c.post(ACE+"/release_task",data=fields,files={"reference_audio":(m["voice_file"],f,"application/octet-stream")},headers=headers())
   r.raise_for_status(); payload=r.json()
 except httpx.HTTPError as e: raise HTTPException(502,f"ACE-Step request failed: {e}")
 task=(payload.get("data") or {}).get("task_id")
 if not task: raise HTTPException(502,payload.get("error","Engine returned no task ID."))
 m["task_id"]=task; (DATA/(pid+".json")).write_text(json.dumps(m,ensure_ascii=False),encoding="utf-8")
 return {"task_id":task,"voice_note":"Reference audio is supplied for guidance; exact voice cloning is not guaranteed."}
@app.get("/api/generation/{task}")
async def generation(task:str):
 if not ACE: raise HTTPException(503,"AI engine not configured.")
 try:
  async with httpx.AsyncClient(timeout=30) as c: r=await c.post(ACE+"/query_result",json={"task_id_list":[task]},headers=headers()); r.raise_for_status(); data=r.json().get("data") or []
 except httpx.HTTPError as e: raise HTTPException(502,str(e))
 if not data: return {"status":"generating","message":"Waiting for engine…"}
 item=data[0]; state=item.get("status",0)
 if state==0: return {"status":"generating","message":"Generating your song…"}
 if state==2: return {"status":"failed","message":item.get("error","Generation failed.")}
 result=item.get("result") or "[]"
 try: audio=json.loads(result) if isinstance(result,str) else result; path=audio[0]["file"]
 except Exception: raise HTTPException(502,"Engine returned no audio file.")
 url=urllib.parse.urljoin(ACE+"/",path.lstrip("/"))
 try:
  async with httpx.AsyncClient(timeout=180) as c: r=await c.get(url,headers=headers()); r.raise_for_status(); (DATA/(task+".mp3")).write_bytes(r.content)
 except httpx.HTTPError as e: raise HTTPException(502,f"Audio download failed: {e}")
 return {"status":"completed","audio_url":"/api/audio/"+task}
@app.get("/api/audio/{task}")
def audio(task:str):
 f=DATA/(task+".mp3")
 if not f.exists(): raise HTTPException(404,"Audio not ready.")
 return FileResponse(f,filename="apnasur-song.mp3",media_type="audio/mpeg")
@app.get("/api/download/{pid}")
def brief(pid:str):
 f=DATA/(pid+".json")
 if not f.exists(): raise HTTPException(404,"Project not found.")
 return FileResponse(f,filename="apnasur-project.json",media_type="application/json")
