# ApnaSur AI Music Studio

FastAPI website for original lyrics and an uploaded voice reference. Deploy on Render using the included render.yaml Blueprint.

## Render
1. In Render choose **New + → Blueprint**.
2. Connect this GitHub repository and apply the Blueprint.
3. The web service installs requirements and runs `uvicorn app:app --host 0.0.0.0 --port $PORT`.
4. Add `ACESTEP_API_URL` (and optional `ACESTEP_API_KEY`) in the service environment after you have a reachable ACE-Step API server.

## AI engine and voice note
The app includes an adapter for an ACE-Step-style asynchronous API (`/release_task`, `/query_result`). Hosting this website does not host the model. Real generation requires a separate compatible inference endpoint. Uploaded reference audio is supplied for guidance; this adapter does not guarantee exact voice cloning. Only upload voice recordings you own or have permission to use.

## Storage
The default `/tmp` storage is ephemeral on Render free instances. Files may disappear after restart or redeploy. Use a persistent disk or object storage for durable projects; persistent disks may require a paid Render plan.
