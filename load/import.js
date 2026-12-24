// Uploads a statement of 10,000 rows and waits until it is imported and matched. k6 run load/import.js
import { check, sleep } from "k6";
import http from "k6/http";
import { Trend } from "k6/metrics";

const data = JSON.parse(open("./data.json"));
const base = `${__ENV.URL || "http://127.0.0.1:28000"}/api/organisations/${data.organisation}`;
const json = { headers: { Cookie: `tq_access=${data.access}; tq_csrf=k6`, "X-CSRF-Token": "k6", "Content-Type": "application/json" } };
const form = { headers: { Cookie: json.headers.Cookie, "X-CSRF-Token": "k6" } };

const imported = new Trend("import_seconds");
const matched = new Trend("matching_seconds");

export const options = {
  iterations: 1,
  thresholds: { checks: ["rate==1"], import_seconds: ["max<30"], matching_seconds: ["max<60"] },
};

export default function () {
  const upload = http.post(`${base}/imports`, { file: http.file(data.statement, "statement.csv", "text/csv") }, form);
  check(upload, { "uploaded with a mapping": (r) => r.status === 201 && r.json("suggested_mapping") !== null });
  const id = upload.json("import.id");
  const mapping = upload.json("suggested_mapping");
  const preview = http.post(`${base}/imports/${id}/preview`, JSON.stringify({ mapping }), json);
  check(preview, { "every row is new": (r) => r.json("valid_rows") === 10000 });

  const started = Date.now();
  http.post(`${base}/imports/${id}/start`, JSON.stringify({ mapping, save_layout_as: null }), json);
  let state;
  do {
    sleep(0.5);
    state = http.get(`${base}/imports/${id}`, json).json();
  } while (["queued", "running"].includes(state.status) && Date.now() - started < 60000);
  imported.add((Date.now() - started) / 1000);
  check(state, { "imported every row": (s) => s.status === "done" && s.imported_rows === 10000 });

  let paid;
  do {
    sleep(0.5);
    paid = http.get(`${base}/dashboard`, json).json("counts.paid");
  } while (paid < 1000 && Date.now() - started < 90000);
  matched.add((Date.now() - started) / 1000);
  check(paid, { "confirmed all 1,000 payments": (p) => p === 1000 });
}
