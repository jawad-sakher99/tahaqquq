# Tahaqquq

Confirms CliQ transfers by matching a bank statement against the payments an organiser expects.

Built for student teams, events, courses and small sellers in Jordan who receive transfers in an ordinary bank
account and today check screenshots by hand.

- Only money in the bank statement makes a payment "paid". A screenshot or a claim never does.
- Only certain matches are confirmed automatically. Everything else goes to a person, with the reasons.
- Tahaqquq never holds, moves or refunds money.

**Status:** in development.

## Run it locally

You need Docker with Compose. From the project folder:

```sh
cp .env.example .env
docker compose up --build
```

| Address | What it is |
|---|---|
| http://localhost:25173 | Web app |
| http://localhost:28000/api/docs | API documentation |
| http://localhost:28025 | Mailpit, which catches every email the app sends |

Change a port in `.env` if another program uses it.

## License

[MIT](LICENSE)
