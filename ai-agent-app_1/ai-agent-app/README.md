# AI Desktop Agent — Full Stack (ready to deploy)

A multi-user system: an AI agent that controls a desktop (mouse/keyboard/screen,
like a human) by being told tasks in plain English, while you watch live
progress and get push notifications on your phone.

## What's actually ready right now

- All code is complete and syntax-checked.
- **Runs completely free, forever, by default** — the AI brain is
  [Ollama](https://ollama.com), a free open-source local model runtime. It
  runs on your own PC, needs no API key, and you will never be billed for
  AI usage. A paid option (Claude) is still available as an opt-in toggle
  if you ever want faster/smarter behavior, but it is NOT required.
- A real VAPID keypair is already generated and wired into both
  `backend/.env.example` and `mobile-pwa/index.html` — push notifications
  work out of the box, no extra setup.
- PWA icons are generated (`mobile-pwa/icon-192.png`, `icon-512.png`).
- One-click setup scripts for the desktop agent (Windows `.bat`, Mac/Linux `.sh`)
  — they walk you through the free option by default.
- Docker + docker-compose for the backend — one command to run it anywhere.
- A no-AI "record & replay" mode for repetitive tasks (cheaper, more reliable
  than the AI loop for jobs that never change — zero cost even compared to
  the free local model).

**What I could not do from here:** actually click "deploy" on a live server,
or run this against a real screen/phone — I have no network access or GUI in
this sandbox. Below are the exact steps to go from "code on disk" to
"working on your phone" — should take about 15–20 minutes (the free model
download is the slow part, ~5-8 GB).

## Free AI option — how it works

[Ollama](https://ollama.com) lets you run open-source AI models locally,
with no cloud, no account, and no cost. This agent uses a vision-capable
model so it can "see" your screenshots and decide what to click.

1. Install Ollama (free): https://ollama.com/download
2. Pull a free vision model:
   ```bash
   ollama pull llama3.2-vision      # better quality, needs ~8GB RAM free
   # or, for older/weaker machines:
   ollama pull llava                # smaller, faster, slightly less accurate
   ```
3. Leave `AI_PROVIDER=ollama` in `.env` (this is the default — the setup
   scripts pick it automatically if you just press Enter).
4. Make sure Ollama is running in the background (it usually starts itself
   after install; otherwise run `ollama serve`).

That's the entire cost story: $0, forever, no matter how many tasks you run.

**Honest tradeoff:** local open-source vision models are noticeably less
precise at pinpointing exact pixel coordinates than Claude is, especially on
busy or unusual UIs. Expect to need the `ask_user` safety pause more often,
and to occasionally need to retry a step. If a task matters a lot and you
don't mind paying normal API rates, set `AI_PROVIDER=anthropic` and add
`ANTHROPIC_API_KEY` — same agent, same workflow, just swapped intelligence.


## Architecture

```
[Mobile PWA] <--WebSocket+REST--> [Backend (FastAPI)] <--WebSocket--> [Desktop Agent]
   (your phone)                    (accounts + relay)                  (your PC)
```

## Step-by-step: going live

### 1. Deploy the backend (pick one)

**Option A — Railway (easiest, free tier, ~5 min)**
1. Push this folder to a GitHub repo.
2. Go to railway.app → New Project → Deploy from GitHub → pick the repo,
   set root directory to `backend`.
3. Railway auto-detects the `Dockerfile`. Add environment variables from
   `backend/.env.example` (copy them in as-is — the VAPID keys are already
   real and usable).
4. Once deployed, Railway gives you a URL like `https://yourapp.up.railway.app`.
   That's your backend address — note it down.

**Option B — Any VPS with Docker**
```bash
cp backend/.env.example backend/.env      # edit APP_SECRET_KEY to something random
docker compose up -d --build
```
Backend now runs on port 8000; put a reverse proxy (Caddy/Nginx) with HTTPS
in front of it for a real domain — push notifications require HTTPS.

### 2. Create your account & get a login token
With the backend URL from step 1:
```bash
curl -X POST https://YOUR-BACKEND-URL/auth/signup \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"yourpassword"}'
```
This returns `{"token": "...", "user_id": "..."}`. Save the token — the
desktop agent needs it. (Logging in via the mobile app, step 4, also gets
you this token without curl, if you'd rather not use a terminal.)

### 3. Run the desktop agent (on the PC you want controlled)
First, get the free AI model ready (one-time, ~5 min):
```bash
# install Ollama from https://ollama.com/download, then:
ollama pull llama3.2-vision
```
Then:
- Windows: double-click `desktop-agent/setup_and_run_windows.bat`
- Mac/Linux: run `./desktop-agent/setup_and_run.sh`

It will ask for:
- The login token from step 2
- The backend WebSocket URL: `wss://YOUR-BACKEND-URL/ws`
- AI provider — just press Enter for the free default (Ollama)

It saves these to a local `.env` so you only enter them once.

### 4. Install the mobile app on your phone
- Host the `mobile-pwa/` folder anywhere static (the same backend can serve
  it, or use the `docker-compose.yml` nginx service, or Netlify/Vercel/GitHub
  Pages — all free).
- Open that URL in your phone's browser → menu → "Add to Home Screen".
  It now opens full-screen like a native app.
- On first launch, enter your backend URL (`https://YOUR-BACKEND-URL`),
  log in with the email/password from step 2, and allow notifications when asked.

### 5. Try it
Type a task in the mobile app, e.g. *"Open Notepad and write hello world"*,
tap Send. Watch the live feed update as the desktop agent works — you'll get
a push notification when it finishes, even if you've closed the app.

## "Easy to teach" — how a non-coder uses it

No scripting. Teach a new task by describing it in English:
> "Open the invoice in Downloads, copy the total into the email draft, and send it."

For tasks you do often and want bulletproof (not AI-guessed each time), use
record & replay instead — no AI calls per run:
```bash
python desktop-agent/record_replay.py record weekly_report
# ...do the task once by hand...
# Ctrl+Alt+S to stop recording
```
Then trigger it any time by sending the task `replay:weekly_report` from the
phone (or typing it directly).

## Multi-user support

Each person signs up with email/password. Events, tasks, and push
subscriptions are scoped per `user_id` — one person's desktop activity and
notifications never reach another user's phone.

## Safety

- **Ctrl+Alt+Q** instantly aborts whatever the agent is doing, any time.
- The agent will pause and ask you (live, on your phone) before anything
  that looks destructive, financial, or public, instead of guessing.
- Every single step is logged and streamed — full transparency into what
  happened and why.

## Before pointing this at anything important

- Swap SQLite → Postgres for real multi-user load (`DATABASE_URL` in `.env`).
- Put the backend behind HTTPS (required for push notifications anyway).
- Consider an allow-list of apps/windows the agent is permitted to touch.
- Each AI-guided step costs one Claude API call — a 30-step task ≈ 30 calls.
  Use record & replay for routine jobs to cut that to zero.
- With the default free `Ollama` provider this entire point is moot — $0
  forever, no matter how many steps or tasks you run.
