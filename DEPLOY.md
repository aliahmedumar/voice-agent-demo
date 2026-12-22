# How it gets online

Every push to `main` runs the tests, builds the image, and starts the new version on the server that runs aliahmed.work. The page is served at https://aliahmed.work/voice/, so it needs no extra domain or certificate.

## One-time setup

**1. Add three repository secrets.** Open [Settings > Secrets and variables > Actions](https://github.com/aliahmedumar/voice-agent-demo/settings/secrets/actions) and use **New repository secret** for each:

| Name | Value |
|---|---|
| `DEEPGRAM_API_KEY` | From [console.deepgram.com](https://console.deepgram.com) |
| `GROQ_API_KEY` | From [console.groq.com/keys](https://console.groq.com/keys) |
| `VPS_SSH_KEY` | The same private key the `ali-portfolio` repository uses to deploy |

**2. Run it.** Open [Actions](https://github.com/aliahmedumar/voice-agent-demo/actions/workflows/deploy.yml), choose **Run workflow**, and wait for the green tick.

**3. Route `/voice/` to it.** This block belongs in the nginx server for aliahmed.work, which `ali-portfolio` deploys:

```nginx
location /voice/ {
    proxy_pass http://127.0.0.1:7860/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    # Caddy has already set the visitor's address. Appending to it would make
    # every visitor look like Caddy and share one call limit.
    proxy_set_header X-Forwarded-For $http_x_forwarded_for;
    proxy_read_timeout 300s;
}
```

## If something is wrong

| Problem | Cause |
|---|---|
| The deploy job warns "Not deployed" | A secret is missing. The warning names it |
| "This page is not allowed to start calls" | The address in the browser is not in `ALLOWED_ORIGINS` in `.github/workflows/deploy.yml` |
| A call ends after a few seconds | A key is wrong. On the server: `cd voice-agent && sudo docker compose logs --tail 50` |
| "The demo has used its calls for today" | Add `MAX_CALLS_PER_DAY=40` to the settings in `deploy.yml`, if your Groq limits allow it |
