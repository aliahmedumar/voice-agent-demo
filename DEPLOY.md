# Put the demo online

These steps match the server that already runs aliahmed.work: Caddy in Docker handles HTTPS and passes requests to nginx on port 8088. The result is https://voice.aliahmed.work.

Browsers allow the microphone only on HTTPS pages, so the plain IP address will not work.

## 1. Point the subdomain at the server

In the DNS settings of `aliahmed.work`, add a record:

| Type | Name | Value |
|---|---|---|
| A | `voice` | the same IP address as `aliahmed.work` |

## 2. Start the app

On the server:

```bash
git clone https://github.com/aliahmedumar/voice-agent-demo.git
cd voice-agent-demo
cp .env.example .env
nano .env
```

In `.env`, fill in:

```
DEEPGRAM_API_KEY=your key
GROQ_API_KEY=your key
ALLOWED_ORIGINS=https://voice.aliahmed.work
TRUST_PROXY=1
```

Save with Ctrl+O, Enter, then Ctrl+X. Start it:

```bash
docker compose up -d --build
curl http://127.0.0.1:7860/health
```

You should see `{"status":"ok"}`.

## 3. Connect nginx

```bash
sudo cp deploy/nginx.conf /etc/nginx/sites-available/voice-agent
sudo ln -s /etc/nginx/sites-available/voice-agent /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

## 4. Connect Caddy

Open the Caddyfile and find the `aliahmed.work` block. Add a second block that uses the same `reverse_proxy` line:

```
voice.aliahmed.work {
    reverse_proxy <copy the address from the aliahmed.work block>
}
```

Reload Caddy, using the name `docker ps` shows for its container:

```bash
docker exec <caddy container> caddy reload --config /etc/caddy/Caddyfile
```

## 5. Check it

Open https://voice.aliahmed.work and start a call.

| Problem | Cause |
|---|---|
| "This page is not allowed to start calls" | `ALLOWED_ORIGINS` does not match the address in the browser exactly |
| Call ends at once | Wrong key. Run `docker compose logs --tail 50` |
| "The demo has used its calls for today" | Raise `MAX_CALLS_PER_DAY` in `.env`, then `docker compose up -d` |

To update later: `git pull && docker compose up -d --build`.
