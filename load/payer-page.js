// Many payers open their pages at once. k6 run -e URL=http://127.0.0.1:28000 load/payer-page.js
import { check } from "k6";
import http from "k6/http";

const data = JSON.parse(open("./data.json"));
const url = __ENV.URL || "http://127.0.0.1:28000";

export const options = {
  scenarios: {
    payers: { executor: "constant-arrival-rate", rate: Number(__ENV.RATE || 50), timeUnit: "1s", duration: "40s", preAllocatedVUs: 50, maxVUs: 200 },
  },
  thresholds: { http_req_failed: ["rate==0"], http_req_duration: ["p(95)<500"], checks: ["rate==1"], dropped_iterations: ["count==0"] },
};

export default function () {
  const token = data.tokens[Math.floor(Math.random() * data.tokens.length)];
  // Payers come from different addresses, and the limit counts per address. The API must run with TRUSTED_PROXY_COUNT=1.
  const address = `198.18.${__VU % 250}.${__ITER % 250}`;
  const answer = http.get(`${url}/api/public/payments/${token}`, { headers: { "X-Forwarded-For": address }, tags: { name: "payer page" } });
  check(answer, { "shows the amount": (r) => r.status === 200 && r.json("amount_due") === "15.000" });
}
