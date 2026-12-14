#!/usr/bin/env python3
"""Ask it 20 times: run the consistency test.

Usage:
  python run.py --smoke        smoke test (about 25 calls)
  python run.py --full         full run: 50 companies x 20 runs x 4 settings

The OpenRouter key is read from the environment variable OPENROUTER_API_KEY,
or from a .env file given by --env-file (default: .env in this folder).
The key is never printed, logged or written anywhere.
"""
import argparse, csv, json, os, random, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

from prompts import CHAT_SYSTEM, chat_user, jev_payload

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RAW = RESULTS / "raw-runs.jsonl"
SPEND = RESULTS / "spend.json"
HARD_CAP_USD = 8.00

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
JEV_URL = "https://openrouter.ai/api/alpha/decisions"

# setting -> config. Prices are USD per token (OpenRouter public model list, Dec 2026).
SETTINGS = {
    "jev_default":  {"model": "typesafe/jev-1.14",     "api": "decisions", "provider": "TypeSafe",  "temperature": None, "pin": 0.042e-6, "pout": 0.0},
    "opus5_default": {"model": "anthropic/claude-opus-5", "api": "chat",    "provider": "Anthropic", "temperature": None, "pin": 5e-6,     "pout": 25e-6},
    "kimi_default": {"model": "moonshotai/kimi-k2.6",  "api": "chat",      "provider": "CoreWeave", "temperature": None, "pin": 0.65e-6,  "pout": 3.41e-6},
    "kimi_temp0":   {"model": "moonshotai/kimi-k2.6",  "api": "chat",      "provider": "CoreWeave", "temperature": 0,    "pin": 0.65e-6,  "pout": 3.41e-6},
}
MAX_TOKENS = 10
REASONING_ON_BUDGET = 4000  # only for the smoke-test probe with reasoning left at default


def load_key(env_file):
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key and env_file and Path(env_file).exists():
        for line in Path(env_file).read_text().splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].strip()
            if line.startswith("OPENROUTER_API_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
                break
    if not key:
        sys.exit("OPENROUTER_API_KEY not found (set it, or pass --env-file).")
    return key


def load_leads():
    with open(HERE / "leads.csv", newline="") as f:
        return list(csv.DictReader(f))


def build_body(setting, lead, reasoning_off=True):
    cfg = SETTINGS[setting]
    if cfg["api"] == "decisions":
        body = jev_payload(lead)
        body["provider"] = {"only": [cfg["provider"]], "allow_fallbacks": False}
        return body
    body = {
        "model": cfg["model"],
        "messages": [
            {"role": "system", "content": CHAT_SYSTEM},
            {"role": "user", "content": chat_user(lead)},
        ],
        "max_tokens": MAX_TOKENS,
        "provider": {"only": [cfg["provider"]], "allow_fallbacks": False},
        "usage": {"include": True},
    }
    if reasoning_off:
        body["reasoning"] = {"effort": "none"}
    else:
        body["max_tokens"] = REASONING_ON_BUDGET
    if cfg["temperature"] is not None:
        body["temperature"] = cfg["temperature"]
    # Guard: never send sampling parameters to Opus 5.
    if cfg["model"].startswith("anthropic/"):
        for k in ("temperature", "top_p", "top_k"):
            assert k not in body, f"{k} must not be sent to Opus 5"
    return body


def parse_chat(resp):
    try:
        choice = resp["choices"][0]
        content = choice["message"].get("content")
    except (KeyError, IndexError, TypeError):
        return None, "no choices/message"
    if content is None:
        return None, "empty content"
    text = str(content).strip()
    if len(text) == 1 and text in "12345":
        return int(text), None
    return None, f"not a single digit 1-5: {text[:80]!r}"


def parse_jev(resp):
    ans = (resp.get("answers") or {}).get("icp_fit")
    if not ans:
        return None, "missing answer", {}
    if ans.get("type") == "refusal":
        return None, "refusal", {}
    if ans.get("type") != "score":
        return None, f"unexpected type {ans.get('type')}", {}
    probs = ans.get("probabilities") or {}
    extra = {"jev_raw_score": ans.get("score"), "jev_probabilities": probs, "jev_confidence": ans.get("confidence")}
    if probs:
        best = max(float(v) for v in probs.values())
        level = min(int(k) for k, v in probs.items() if float(v) == best)  # tie -> lower level
    elif ans.get("score") is not None:
        level = int(round(float(ans["score"])))
    else:
        return None, "no score", extra
    extra["jev_rounded_score"] = int(round(float(ans["score"]))) + 1 if ans.get("score") is not None else None
    return level + 1, None, extra


class Ledger:
    """Tracks spend across smoke and full runs and enforces the hard cap."""
    def __init__(self):
        self.lock = threading.Lock()
        self.total = 0.0
        self.max_input = 600
        if SPEND.exists():
            d = json.loads(SPEND.read_text())
            self.total = d.get("total_usd", 0.0)
            self.max_input = d.get("max_input_tokens", 600)
        self.stopped = False

    def save(self):
        SPEND.write_text(json.dumps({"total_usd": round(self.total, 8), "max_input_tokens": self.max_input,
                                     "hard_cap_usd": HARD_CAP_USD}, indent=2))

    def estimate_next(self, setting, reasoning_off=True):
        cfg = SETTINGS[setting]
        out_tokens = MAX_TOKENS if reasoning_off else REASONING_ON_BUDGET
        return (self.max_input * 1.5) * cfg["pin"] + out_tokens * cfg["pout"]

    def reserve_ok(self, setting, reasoning_off=True):
        with self.lock:
            if self.stopped:
                return False
            if self.total + self.estimate_next(setting, reasoning_off) > HARD_CAP_USD:
                self.stopped = True
                return False
            return True

    def add(self, cost, input_tokens):
        with self.lock:
            self.total += float(cost or 0.0)
            if input_tokens:
                self.max_input = max(self.max_input, int(input_tokens))
            self.save()
            return self.total


LOG_LOCK = threading.Lock()


def log(rec):
    with LOG_LOCK:
        with open(RAW, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def call(session, key, ledger, job, reasoning_off=True, phase="full"):
    """Run one job with retries. Returns the record of the final attempt, or None if the cap stopped it."""
    setting, lead = job["setting"], job["lead"]
    cfg = SETTINGS[setting]
    url = JEV_URL if cfg["api"] == "decisions" else CHAT_URL
    body = build_body(setting, lead, reasoning_off)
    delays = [2, 4, 8, 16]
    attempt = 0
    while True:
        attempt += 1
        if not ledger.reserve_ok(setting, reasoning_off):
            print(f"HARD CAP: stopping before job {job['job_id']} (spent ${ledger.total:.4f} of ${HARD_CAP_USD:.2f})")
            return None
        t0 = time.perf_counter()
        status, resp_json, err, retry_after = None, None, None, None
        try:
            r = session.post(url, json=body, timeout=120,
                             headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            status = r.status_code
            retry_after = r.headers.get("Retry-After")
            try:
                resp_json = r.json()
            except ValueError:
                resp_json = {"non_json_body": r.text[:2000]}
        except requests.RequestException as e:
            err = type(e).__name__
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        usage = (resp_json or {}).get("usage") or {}
        cost = usage.get("cost")
        in_tok = usage.get("input_tokens", usage.get("prompt_tokens"))
        out_tok = usage.get("output_tokens", usage.get("completion_tokens"))
        rtok = ((usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
        if cost is None and status == 200:
            cost = (in_tok or 0) * cfg["pin"] + (out_tok or 0) * cfg["pout"]
        total = ledger.add(cost or 0.0, in_tok)

        ok_http = status == 200 and not (isinstance(resp_json, dict) and resp_json.get("error"))
        parsed, invalid_reason, extra = None, None, {}
        if ok_http:
            if cfg["api"] == "decisions":
                parsed, invalid_reason, extra = parse_jev(resp_json)
            else:
                parsed, invalid_reason = parse_chat(resp_json)
        rec = {
            "phase": phase, "job_id": job["job_id"], "setting": setting, "model": cfg["model"],
            "provider": (resp_json or {}).get("provider"), "lead_id": lead["lead_id"],
            "run_number": job["run_number"], "attempt": attempt,
            "timestamp": datetime.now(timezone.utc).isoformat(), "latency_ms": latency_ms,
            "http_status": status, "error": err,
            "request_params": {"temperature": body.get("temperature"), "reasoning": body.get("reasoning"),
                               "max_tokens": body.get("max_tokens"), "provider": body.get("provider")},
            "raw_response": resp_json, "parsed_score": parsed, "invalid_reason": invalid_reason,
            "input_tokens": in_tok, "output_tokens": out_tok, "reasoning_tokens": rtok,
            "cost_usd": cost, "cumulative_cost_usd": round(total, 8), "success": bool(ok_http),
            **extra,
        }
        log(rec)
        if ok_http:
            return rec
        retryable = err is not None or status == 429 or (status is not None and status >= 500)
        if retryable and attempt <= len(delays):
            wait = delays[attempt - 1]
            if retry_after:
                try:
                    wait = max(wait, float(retry_after))
                except ValueError:
                    pass
            time.sleep(wait)
            continue
        return rec


def done_jobs():
    done = set()
    if RAW.exists():
        for line in RAW.read_text().splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("phase") == "full" and d.get("success"):
                done.add(d["job_id"])
    return done


def run_jobs(session, key, ledger, jobs, workers, phase):
    results = []
    stop = threading.Event()

    def work(job):
        if stop.is_set():
            return None
        rec = call(session, key, ledger, job, phase=phase)
        if rec is None:
            stop.set()
        return rec

    with ThreadPoolExecutor(max_workers=workers) as ex:
        for rec in ex.map(work, jobs):
            if rec is not None:
                results.append(rec)
    return results, stop.is_set()


def smoke(session, key, ledger, leads):
    by_id = {l["lead_id"]: l for l in leads}
    plan = []
    for lid in ("L01", "L31"):
        for s in SETTINGS:
            plan.append((s, by_id[lid], True))
    for lid in ("L47", "L48", "L50"):
        for s in ("kimi_default", "kimi_temp0"):
            for _ in range(2):
                plan.append((s, by_id[lid], True))
    for s in ("opus5_default", "kimi_default"):
        for lid in ("L01", "L31"):
            plan.append((s, by_id[lid], False))
    out = []
    for i, (s, lead, roff) in enumerate(plan, 1):
        job = {"job_id": f"smoke-{i:02d}", "setting": s, "lead": lead, "run_number": 0}
        rec = call(session, key, ledger, job, reasoning_off=roff, phase="smoke" if roff else "smoke_reasoning_on")
        if rec is None:
            break
        out.append(rec)
        print(f"{job['job_id']} {s:13s} {lead['lead_id']} reasoning_off={roff} status={rec['http_status']} "
              f"provider={rec['provider']} score={rec['parsed_score']} invalid={rec['invalid_reason']} "
              f"in={rec['input_tokens']} out={rec['output_tokens']} rtok={rec['reasoning_tokens']} "
              f"cost={rec['cost_usd']} {rec['latency_ms']}ms")
        if rec["http_status"] in (400, 401, 402, 403):
            print("   error body:", json.dumps(rec["raw_response"])[:500])
    print(f"smoke calls: {len(out)}; total spend so far ${ledger.total:.4f}")


def full(session, key, ledger, leads, runs, workers, seed):
    jobs = []
    for s in SETTINGS:
        for lead in leads:
            for n in range(1, runs + 1):
                jobs.append({"job_id": f"{s}|{lead['lead_id']}|{n:02d}", "setting": s, "lead": lead, "run_number": n})
    random.Random(seed).shuffle(jobs)
    with open(RESULTS / "job-order.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order", "job_id", "setting", "lead_id", "run_number"])
        for i, j in enumerate(jobs, 1):
            w.writerow([i, j["job_id"], j["setting"], j["lead"]["lead_id"], j["run_number"]])
    done = done_jobs()
    todo = [j for j in jobs if j["job_id"] not in done]
    print(f"full run: {len(jobs)} jobs, {len(done)} already done, {len(todo)} to do; spend so far ${ledger.total:.4f}")
    t0 = time.time()
    results, stopped = run_jobs(session, key, ledger, todo, workers, "full")
    ok = sum(1 for r in results if r["success"])
    bad = [r for r in results if not r["success"]]
    print(f"finished {len(results)} jobs in {time.time()-t0:.0f}s: {ok} ok, {len(bad)} failed; stopped_by_cap={stopped}")
    for r in bad[:20]:
        print("  failed:", r["job_id"], r["http_status"], r["error"], json.dumps(r["raw_response"])[:200])
    print(f"total spend so far ${ledger.total:.4f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--seed", type=int, default=20261214)
    ap.add_argument("--env-file", default=str(HERE / ".env"))
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "charts").mkdir(exist_ok=True)
    key = load_key(a.env_file)
    ledger = Ledger()
    leads = load_leads()
    session = requests.Session()
    if a.smoke:
        smoke(session, key, ledger, leads)
    elif a.full:
        full(session, key, ledger, leads, a.runs, min(a.workers, 8), a.seed)
    else:
        ap.error("pass --smoke or --full")


if __name__ == "__main__":
    main()
