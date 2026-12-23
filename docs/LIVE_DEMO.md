# Live demo

`render.yaml` describes one free Render web service that runs the API, the worker and the web app (`infra/docker/single.Dockerfile`).
With `DEMO_MODE=true` visitors open one shared account without a password. Its organisation is synthetic, and a job deletes and rebuilds it
every night at 00:00 Jordan time, or at the next start if the service was asleep. What the demo refuses, and why, is in
`backend/app/services/demo.py`.

## Set it up

1. Create an empty PostgreSQL database for the demo only. Render's own free database expires after 30 days, so use another provider if the
   demo should stay. Copy the **direct** connection string, not the pooled one: live updates need `LISTEN`, which transaction pooling breaks.
2. In Render choose **New > Blueprint**, connect this repository, and paste the connection string as `DATABASE_URL`. Keep the **Free** plan.
3. Open the service address. After about 15 minutes without visitors a free service sleeps, and the next visit takes about a minute.

The start command migrates the database first, because a pre-deploy command needs a paid plan. A free service cannot send email through the
usual SMTP ports, and the demo never sends any.

## Check `TRUSTED_PROXY_COUNT` after the first deploy

The rate limits need the visitor's real address. Render adds to `X-Forwarded-For` but does not document how many entries, so `3` comes from
other users' reports. Run this in Git Bash with your address:

```bash
for i in $(seq 1 31); do
  curl -s -o /dev/null -w "%{http_code}\n" -X POST -H "X-Forwarded-For: 203.0.113.$i" https://YOUR-SERVICE.onrender.com/api/auth/demo
done
```

- The last answer must be `429` (start at the beginning of an hour, because the limit counts per clock hour). If all are `200`, the invented
  addresses were believed: lower the number.
- Right after that, open the demo from another network, such as a phone on mobile data. If it is refused too, everyone shares one address:
  raise the number.
