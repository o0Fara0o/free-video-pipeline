# free-video-pipeline
Daily Persian "5 surprising facts" Shorts, fully on free tiers.

**Manager/worker layout (GitHub Actions):** `plan` (Gemini writes the episode) -> `media` x7 (Gemini images + Wikimedia/NASA/Pexels photos & clips) and `tts` x7 (Gemini 3.8 Flash TTS, one key rotation each) in parallel -> `assemble` (fast-cut edit, captions, music) -> optional YouTube upload.

Secrets: `GEMINI_API_KEYS` (one per line), optional `PEXELS_API_KEY`, and for upload `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`.
Variable `YT_PRIVACY` (private|unlisted|public, default private).

## YouTube setup (one time)
1. Google Cloud Console: new project, enable **YouTube Data API v3**.
2. OAuth consent screen: External, add yourself as a test user, then **Publish app** (otherwise the refresh token expires in 7 days).
3. Credentials: OAuth client ID, type **Desktop app**; download `client_secret.json`.
4. On your computer run `python tools/get_refresh_token.py client_secret.json`, sign in, copy the printed refresh token.
5. Add the three secrets above. Note: API projects that are not audited may have uploads locked to private by YouTube.
