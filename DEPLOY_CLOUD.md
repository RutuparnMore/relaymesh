# Cloud Deployment Guide (Option 2: Unified Single-Origin Hosting)

Deploy RelayMesh using **Render or Railway** (single unified HTTPS URL serving React + FastAPI + WebSockets together) backed by **MongoDB Atlas**, **Upstash Redis**, and **Cloudflare R2**.

Why a single unified container? Because `HttpOnly; SameSite=Strict; Secure` Observer cookies and `/ws/chat` + `/ws/observer` WebSockets stay **same-origin** — zero CORS mismatches, zero split-domain cookie failures, and no custom domain required.

---

## 1. Provision the 3 Free-Tier Managed Services

### A. MongoDB Atlas (Database — ACID Replica Set)
1. Create a free M0 cluster on [MongoDB Atlas](https://www.mongodb.com/atlas).
2. Under **Database Access**, create a database user with `readWrite` on `cross_team_observer`.
3. Under **Network Access**, allow access from your cloud host (for initial testing on Render/Railway without static IPs, `0.0.0.0/0` — tighten with outbound static IPs later if on a paid tier).
4. Copy the driver connection string:
   ```text
   mongodb+srv://<user>:<password>@<cluster>.mongodb.net/cross_team_observer?retryWrites=true&w=majority
   ```
   Save this as `MONGODB_URI`.

### B. Upstash Redis (Real-Time Pub/Sub)
1. Create a Redis database on [Upstash](https://upstash.com/).
2. Copy the **TLS** connection URL (`rediss://...`):
   ```text
   rediss://default:<token>@<region>.upstash.io:6379
   ```
   Save this as `REDIS_URL`.

### C. Cloudflare R2 (Proof Artifact Object Storage)
1. In Cloudflare Dashboard → **R2**, create a bucket named e.g. `relaymesh-proofs` (keep it **private** — artifacts are served strictly via short-lived pre-signed URLs!).
2. Under **Manage R2 API Tokens**, create an API token with **Object Read & Write** scoped to `relaymesh-proofs`.
3. Record these 4 values:
   - `S3_ENDPOINT_URL`: `https://<cloudflare-account-id>.r2.cloudflarestorage.com`
   - `S3_ACCESS_KEY`: Access Key ID
   - `S3_SECRET_KEY`: Secret Access Key
   - `S3_BUCKET`: `relaymesh-proofs`
   - `S3_REGION`: `auto`

---

## 2. Push Code to a Private GitHub Repository

From `d:\cross-team-observer`:

```powershell
git init
git add .
git commit -m "Initial RelayMesh release"
git branch -M main
git remote add origin https://github.com/<your-org-or-user>/relaymesh.git
git push -u origin main
```

*(Verify `.gitignore` excludes `.env`, `backend/.env`, `backend/.venv`, `frontend/node_modules`, and `backend/data/` — no secrets get pushed.)*

---

## 3. Deploy on Render (Blueprint — Easiest)

1. Go to [Render](https://render.com/) → **New → Blueprint** and select your private `relaymesh` repo.
2. Render reads [render.yaml](render.yaml) automatically and auto-generates strong random values for:
   - `USER_JWT_SECRET`
   - `USER_MFA_ENCRYPTION_KEY`
   - `OBSERVER_JWT_SECRET`
   - `OBSERVER_MFA_ENCRYPTION_KEY`
   - `LOCAL_FILE_SIGNING_SECRET`
   - `ADMIN_SIGNUP_CODE` *(secret invite code required for Admin Sign Up on `/observer/login`)*
   - `EMPLOYEE_SIGNUP_CODE` *(secret invite code required for Employee Sign Up on `/workspace/login`)*
3. Fill in the prompted environment variables:
   - `MONGODB_URI`, `REDIS_URL`
   - `S3_ENDPOINT_URL`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET`
   - `CORS_ORIGINS`: leave blank or set to your Render URL once assigned (note: `RENDER_EXTERNAL_URL` is auto-allowed over HTTPS)
   - `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD`, `SEED_USER_PASSWORD` (temporary for initial seeding — clear `SEED_*_PASSWORD` after running Step 4!)
   - `ALLOWED_SIGNUP_EMAIL_DOMAINS` *(optional — e.g., `yourcompany.com` to restrict self-signup to employee emails; leave blank to allow any domain)*
4. Click **Apply** and wait for `/api/health` to turn green.

*(Alternative — **Railway**: New Project → Deploy from GitHub Repo → Railway auto-detects [railway.json](railway.json) and [Dockerfile](Dockerfile). Set the same env vars above plus generate 4 random 32-byte hex secrets using `openssl rand -hex 32`.)*

---

## 4. Seed Initial Data & Activate Admin 2FA

1. Open the **Shell** tab in Render (or `railway run`) and run the idempotent seed once:
   ```bash
   python -m app.seed
   ```
2. Verify `/api/health` in your browser shows:
   ```json
   {
     "status": "ok",
     "datastore": "mongodb",
     "transactions": true,
     "broker": "redis",
     "storage": "s3"
   }
   ```
3. Immediately remove `SEED_ADMIN_PASSWORD` and `SEED_USER_PASSWORD` from the Render/Railway env vars dashboard.
4. Visit `https://<your-app-url>/observer`, sign in with your admin email/password, and scan the QR code with Google Authenticator / Authy / Microsoft Authenticator / 1Password to lock in mandatory 2FA.
5. Share `https://<your-app-url>/workspace` with your engineering teams — no downloads needed!

---

## Notes & Troubleshooting
- **Cold starts on Render Free tier**: Free web services spin down after 15 minutes of inactivity and may take ~30–50s to wake on the first request. Use Starter ($7/mo) or Railway for always-on WebSockets and instant access.
- **Brute-force lockout scale**: `FailedAttemptGuard` is in-process; run a single web worker/replica (default on Render/Railway) or back it in Redis before scaling horizontally.
- **Backups**: Enable MongoDB Atlas automated snapshots and Cloudflare R2 versioning/lifecycle policies for compliance.
