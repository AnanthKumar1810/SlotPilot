# Disposable Render demo

The [Blueprint](../render.yaml) deploys the Docker gateway and a private PostgreSQL 16 database in Singapore. Use only fictional data. The web service can sleep after 15 idle minutes. The free database expires after 30 days and has no backups. This demo uses the database owner for startup and runtime. For separate database roles use the [dedicated Docker deployment](README.md).

## First deployment

1. Create a dedicated free-tier Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey). Keep billing disabled for this project. The free tier has quotas and submitted content may be used for product improvement.
2. In [Render](https://dashboard.render.com/blueprints), create a Blueprint from AnanthKumar1810/SlotPilot. Select the reviewer-readiness branch and render.yaml. Check both resources show the Free plan. If a free database is unavailable, stop before creating paid resources.
3. Set AGENT_MODEL_KEY only in Render's secret field. The service uses gemini-3.1-flash-lite with the OpenAI-compatible chat completions endpoint. Keep the two generated tokens private. API_TOKEN belongs to the organizer and DEMO_PRIYA_TOKEN belongs to Priya. They seed a new empty database once. Replacing the environment values alone does not rotate database credentials.
4. Wait for a healthy deploy. Copy the actual HTTPS origin from Render. Check /ready and /docs. A public deployment still requires external verification. Services use manual deployments after setup.

## External verification from PowerShell

Use an empty seeded demo and run from a separate computer. These checks create and cancel appointments. A restart must be performed through the hosting dashboard at the prompt. Wait for /ready to return HTTP 200 before resuming.

```powershell
py -3.12 -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
$env:BASE_URL = (Read-Host "Render HTTPS origin").TrimEnd('/')
$env:AGENT_MODEL = "gemini-3.1-flash-lite"
$env:AGENT_EXPLICIT_ROUTING = "0"
try {
  $env:API_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Organizer token" -AsSecureString)).Password
  $env:PRIYA_TOKEN = [System.Net.NetworkCredential]::new("", (Read-Host "Priya token" -AsSecureString)).Password
  & $python -m deploy.verify
  if ($LASTEXITCODE) { throw "Gateway check failed" }
  & $python evaluation/conversational_eval.py --empty-demo --pause-for-restart --output conversation.json
  if ($LASTEXITCODE) { throw "Inspect conversation.json" }
  & $python live_model_check.py --api-url $env:BASE_URL --agent-url $env:BASE_URL
  if ($LASTEXITCODE) { throw "Model check failed" }
} finally {
  Remove-Item Env:API_TOKEN, Env:PRIYA_TOKEN -ErrorAction SilentlyContinue
}
```

Compare model requests in the AI Studio usage dashboard against the run time. The evaluator records the operator's model label. It cannot prove which provider was used.

## Optional Telugu-English voice input

Run `python -m deploy.voice demo.wav` on your computer with BASE_URL set. The client uploads a short synthetic WAV to Gnani Prisma v3 for Telugu transliteration. It prompts privately for a separate Gnani key. Check your provider credits before use. The voice client sends no appointment request until you review the transcript and type SEND. Use `--session UUID` to continue a conversation. Sending an affirmative transcript can approve the previous proposal. Confirm the exact appointment and guests first.

This is recorded voice input with text replies. It has been tested with simulated provider responses. Live provider support and quotas must be verified separately.
