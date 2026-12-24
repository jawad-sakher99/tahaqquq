import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { existsSync, openSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const BACKEND = path.join(ROOT, "backend");
const SITE = path.join(ROOT, "frontend", "dist");
const PYTHON =
  process.env.E2E_PYTHON ??
  path.join(BACKEND, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const POSTGRES = process.env.E2E_POSTGRES ?? "postgresql://tahaqquq:tahaqquq@127.0.0.1:25432";

function python(args: string[], env: NodeJS.ProcessEnv = process.env) {
  const result = spawnSync(PYTHON, args, { cwd: BACKEND, env, encoding: "utf8" });
  if (result.status !== 0) throw new Error(`${PYTHON} ${args.join(" ")}\n${result.stderr || result.error}`);
}

const admin = (...statements: string[]) =>
  python([
    "-c",
    "import sys, psycopg\nwith psycopg.connect(sys.argv[1], autocommit=True) as c:\n    [c.execute(s) for s in sys.argv[2:]]",
    `${POSTGRES}/postgres`,
    ...statements,
  ]);

/** One process with the API, the worker and the built web app, on a new database. Returns what stops and removes it. */
export async function startServer(options: { port: number; database: string; demo?: boolean }) {
  const { port, database, demo = false } = options;
  if (!existsSync(path.join(SITE, "index.html")))
    throw new Error("Build the web app first, see e2e/README.md");
  const url = `http://localhost:${port}`;
  if (await fetch(`${url}/api/health/live`).catch(() => null)) throw new Error(`Port ${port} is in use`);
  const env = {
    ...process.env,
    ENVIRONMENT: "development",
    DATABASE_URL: `${POSTGRES}/${database}`,
    SECRET_KEY: "end-to-end-tests-only-0123456789abcdef",
    PUBLIC_URL: url,
    STATIC_DIR: SITE,
    WORKER_EMBEDDED: "true",
    DEMO_MODE: String(demo),
    SMTP_HOST: "127.0.0.1",
    SMTP_PORT: "21025",
    // Each test signs in from its own invented address, so the sign-in limits never mix tests.
    TRUSTED_PROXY_COUNT: "1",
    WEBHOOK_ALLOW_PRIVATE: "true",
    METRICS_PORT: "0",
    LOG_LEVEL: "WARNING",
    PYTHONUTF8: "1",
  };
  const drop = `DROP DATABASE IF EXISTS "${database}" WITH (FORCE)`;
  admin(drop, `CREATE DATABASE "${database}"`);
  let server: ChildProcess | undefined;
  const stop = async () => {
    if (server && server.exitCode === null) {
      const gone = new Promise((done) => server?.once("exit", done));
      server.kill();
      await gone;
    }
    admin(drop);
  };
  try {
    python(["-m", "alembic", "upgrade", "head"], env);
    const log = openSync(path.join(import.meta.dirname, `server-${port}.log`), "w");
    server = spawn(
      PYTHON,
      ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(port), "--no-access-log"],
      { cwd: BACKEND, env, stdio: ["ignore", log, log] },
    );
    for (let attempt = 0; ; attempt += 1) {
      if ((await fetch(`${url}/api/health/ready`).catch(() => null))?.ok) return stop;
      if (server.exitCode !== null || attempt > 120)
        throw new Error(`The server did not start, see e2e/server-${port}.log`);
      await new Promise((next) => setTimeout(next, 500));
    }
  } catch (error) {
    await stop();
    throw error;
  }
}
