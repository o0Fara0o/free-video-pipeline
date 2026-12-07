"""Uploads out/video.mp4 to YouTube (resumable). Skips cleanly when OAuth secrets are missing."""
import os, sys, json, requests
cid, cs, rt = (os.getenv(k) for k in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN"))
if not (cid and cs and rt):
    print("YouTube upload SKIPPED: set YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN secrets (see README)"); sys.exit(0)
t = requests.post("https://oauth2.googleapis.com/token", data=dict(client_id=cid, client_secret=cs, refresh_token=rt, grant_type="refresh_token"), timeout=30).json()
if "access_token" not in t: print("token error:", {k: v for k, v in t.items() if k != "access_token"}); sys.exit(1)
m = json.load(open("out/meta.json"))
body = {"snippet": {"title": m["title"], "description": m["description"], "tags": m["tags"], "categoryId": "27", "defaultLanguage": "fa", "defaultAudioLanguage": "fa"},
        "status": {"privacyStatus": os.getenv("YT_PRIVACY", "private"), "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
h = {"Authorization": "Bearer " + t["access_token"]}
i = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", timeout=60,
                  headers={**h, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4"}, json=body)
if i.status_code != 200: print("init failed", i.status_code, i.text[:400]); sys.exit(1)
r = requests.put(i.headers["Location"], data=open("out/video.mp4", "rb"), headers={"Content-Type": "video/mp4"}, timeout=600)
print("upload", r.status_code, r.text[:300]); sys.exit(0 if r.status_code in (200, 201) else 1)
