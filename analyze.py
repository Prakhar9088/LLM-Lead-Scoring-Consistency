#!/usr/bin/env python3
"""Compute consistency metrics and charts from results/raw-runs.jsonl."""
import csv, json, statistics
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
CHARTS = RESULTS / "charts"
SETTINGS = ["jev_default", "opus5_default", "kimi_default", "kimi_temp0"]
LABELS = {"jev_default": "Jev 1.14\n(default)", "opus5_default": "Claude Opus 5\n(default)",
          "kimi_default": "Kimi K2.6\n(default)", "kimi_temp0": "Kimi K2.6\n(temperature 0)"}
SHORT = {"jev_default": "Jev 1.14", "opus5_default": "Claude Opus 5", "kimi_default": "Kimi K2.6 default", "kimi_temp0": "Kimi K2.6 temp 0"}
BUCKETS = ["clear_fit", "borderline", "clear_non_fit"]
WORKERS = 4


def majority(scores):
    c = Counter(scores)
    top = max(c.values())
    return min(s for s, n in c.items() if n == top)  # tie -> lower score


def pct(values, p):
    v = sorted(values)
    if not v:
        return None
    k = (len(v) - 1) * p
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def main():
    leads = {r["lead_id"]: r for r in csv.DictReader(open(HERE / "leads.csv", newline=""))}
    recs = [json.loads(l) for l in open(RESULTS / "raw-runs.jsonl")]
    full = [r for r in recs if r.get("phase") == "full"]
    attempts = len(full)
    ok = [r for r in full if r.get("success")]

    by_job = {}
    for r in ok:
        by_job[r["job_id"]] = r
    ok = list(by_job.values())

    scores = defaultdict(lambda: defaultdict(list))
    rounded = defaultdict(lambda: defaultdict(list))
    invalid = Counter()
    total = Counter()
    for r in ok:
        total[r["setting"]] += 1
        if r["parsed_score"] is None:
            invalid[r["setting"]] += 1
            continue
        scores[r["setting"]][r["lead_id"]].append(r["parsed_score"])
        if r["setting"] == "jev_default" and r.get("jev_rounded_score") is not None:
            rounded["jev_default"][r["lead_id"]].append(r["jev_rounded_score"])

    per_company = []
    summary = []
    maj = defaultdict(dict)
    for s in SETTINGS:
        rows = []
        for lid in sorted(leads):
            sc = scores[s].get(lid, [])
            if not sc:
                continue
            m = majority(sc)
            maj[s][lid] = m
            row = {"setting": s, "lead_id": lid, "company_name": leads[lid]["company_name"], "bucket": leads[lid]["mix_bucket"],
                   "n_valid": len(sc), "distinct_scores": len(set(sc)), "flipped": len(set(sc)) > 1,
                   "majority_score": m, "majority_match_share": sum(1 for x in sc if x == m) / len(sc),
                   "spread": max(sc) - min(sc), "std": statistics.pstdev(sc) if len(sc) > 1 else 0.0,
                   "score_counts": " ".join(f"{k}:{v}" for k, v in sorted(Counter(sc).items()))}
            if s == "jev_default":
                rc = rounded["jev_default"].get(lid, [])
                row["jev_rounded_distinct"] = len(set(rc)) if rc else None
                row["jev_rounded_flipped"] = (len(set(rc)) > 1) if rc else None
            rows.append(row)
        per_company.extend(rows)

        lat = [r["latency_ms"] for r in ok if r["setting"] == s]
        cost = sum(float(r.get("cost_usd") or 0) for r in full if r["setting"] == s)
        n_ok = sum(1 for r in ok if r["setting"] == s)
        out = {"setting": s, "label": SHORT[s], "companies": len(rows), "successful_calls": n_ok,
               "invalid_replies": invalid[s], "invalid_rate": invalid[s] / total[s] if total[s] else None}
        out["flip_rate"] = sum(r["flipped"] for r in rows) / len(rows)
        out["majority_match_share"] = statistics.mean(r["majority_match_share"] for r in rows)
        out["avg_spread"] = statistics.mean(r["spread"] for r in rows)
        out["max_spread"] = max(r["spread"] for r in rows)
        out["avg_std"] = statistics.mean(r["std"] for r in rows)
        for b in BUCKETS:
            br = [r for r in rows if r["bucket"] == b]
            out[f"flip_rate_{b}"] = sum(r["flipped"] for r in br) / len(br) if br else None
            out[f"majority_match_{b}"] = statistics.mean(r["majority_match_share"] for r in br) if br else None
        out["cost_usd_total"] = cost
        out["cost_per_1000_usd"] = cost / n_ok * 1000 if n_ok else None
        out["latency_median_ms"] = statistics.median(lat)
        out["latency_p95_ms"] = pct(lat, 0.95)
        out["seconds_per_1000_at_4_workers"] = statistics.mean(lat) * 1000 / WORKERS / 1000
        out["avg_input_tokens"] = statistics.mean(r["input_tokens"] for r in ok if r["setting"] == s and r["input_tokens"])
        out["avg_output_tokens"] = statistics.mean(r["output_tokens"] for r in ok if r["setting"] == s and r["output_tokens"] is not None)
        out["providers"] = ", ".join(sorted(set(str(r["provider"]) for r in ok if r["setting"] == s)))
        if s == "jev_default":
            out["jev_rounded_view_flip_rate"] = sum(1 for r in rows if r.get("jev_rounded_flipped")) / len(rows)
            fl = [r for r in ok if r["setting"] == s and r.get("jev_confidence") is not None]
            flipped_ids = {r["lead_id"] for r in rows if r["flipped"]}
            cf = [r["jev_confidence"] for r in fl if r["lead_id"] in flipped_ids]
            cn = [r["jev_confidence"] for r in fl if r["lead_id"] not in flipped_ids]
            out["jev_confidence_flipped_companies"] = statistics.mean(cf) if cf else None
            out["jev_confidence_stable_companies"] = statistics.mean(cn) if cn else None
        summary.append(out)

    agreement = []
    for i, a in enumerate(SETTINGS):
        for b in SETTINGS[i + 1:]:
            ids = [lid for lid in leads if lid in maj[a] and lid in maj[b]]
            same = sum(1 for lid in ids if maj[a][lid] == maj[b][lid])
            diff = statistics.mean(abs(maj[a][lid] - maj[b][lid]) for lid in ids)
            agreement.append({"setting_a": a, "setting_b": b, "companies": len(ids),
                              "same_majority_share": same / len(ids), "avg_abs_majority_diff": diff})

    sanity = []
    for s in SETTINGS:
        fit = [maj[s][l] for l in leads if leads[l]["mix_bucket"] == "clear_fit" and l in maj[s]]
        non = [maj[s][l] for l in leads if leads[l]["mix_bucket"] == "clear_non_fit" and l in maj[s]]
        sanity.append({"setting": s, "clear_fit_majority_avg": statistics.mean(fit), "clear_non_fit_majority_avg": statistics.mean(non),
                       "clear_fit_scored_4_or_5": sum(1 for x in fit if x >= 4) / len(fit),
                       "clear_non_fit_scored_1_or_2": sum(1 for x in non if x <= 2) / len(non)})

    def write_csv(path, rows):
        keys = []
        for r in rows:
            for k in r:
                if k not in keys:
                    keys.append(k)
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)

    write_csv(RESULTS / "summary.csv", summary)
    write_csv(RESULTS / "per-company.csv", per_company)
    write_csv(RESULTS / "agreement.csv", agreement)
    write_csv(RESULTS / "bucket-sanity.csv", sanity)

    spend = {}
    for r in recs:
        spend[r.get("phase")] = spend.get(r.get("phase"), 0.0) + float(r.get("cost_usd") or 0)
    spend["total"] = sum(v for k, v in spend.items())
    errors = [r for r in full if not r.get("success")]
    meta = {"full_attempts": attempts, "full_failed_attempts": len(errors), "full_successful_jobs": len(ok),
            "spend_by_phase_usd": {k: round(v, 6) for k, v in spend.items()},
            "retried_attempts": sum(1 for r in full if r.get("attempt", 1) > 1)}
    (RESULTS / "run-meta.json").write_text(json.dumps(meta, indent=2))

    # Chart 1: flip rate by setting, split by bucket
    fig, ax = plt.subplots(figsize=(10, 6))
    x = np.arange(len(SETTINGS))
    w = 0.2
    series = [("all", "All 50", "#3b5bdb")] + list(zip(BUCKETS, ["Clear fit (15)", "Borderline (20)", "Clear non-fit (15)"], ["#2f9e44", "#f08c00", "#c2255c"]))
    for i, (key, lab, col) in enumerate(series):
        vals = [(o["flip_rate"] if key == "all" else o[f"flip_rate_{key}"]) * 100 for o in summary]
        bars = ax.bar(x + (i - 1.5) * w, vals, w, label=lab, color=col)
        for b_, v in zip(bars, vals):
            ax.text(b_.get_x() + b_.get_width() / 2, v + 1, f"{v:.0f}%", ha="center", va="bottom", fontsize=9)
    ax.set_xticks(x)
    ax.set_xticklabels([LABELS[s] for s in SETTINGS], fontsize=11)
    ax.set_ylabel("Flip rate: companies with more than one score across 20 runs (%)")
    ax.set_ylim(0, 105)
    ax.set_title("Ask it 20 times: how often each model changed its ICP-fit score")
    ax.legend(loc="upper right", ncol=2)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(CHARTS / "chart1-flip-rate.png", dpi=150)
    plt.close(fig)

    # Chart 2: heatmap of spread per company
    order = []
    for b in BUCKETS:
        order += sorted([l for l in leads if leads[l]["mix_bucket"] == b])
    pc = {(r["setting"], r["lead_id"]): r for r in per_company}
    mat = np.array([[pc[(s, l)]["spread"] if (s, l) in pc else np.nan for s in SETTINGS] for l in order], dtype=float)
    fig, ax = plt.subplots(figsize=(8, 14))
    im = ax.imshow(mat, cmap="YlOrRd", vmin=0, vmax=4, aspect="auto")
    ax.set_xticks(range(len(SETTINGS)))
    ax.set_xticklabels([LABELS[s] for s in SETTINGS], fontsize=10)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([f"{leads[l]['company_name']}" for l in order], fontsize=8)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            if not np.isnan(mat[i, j]):
                ax.text(j, i, f"{int(mat[i, j])}", ha="center", va="center", fontsize=8,
                        color="white" if mat[i, j] >= 3 else "black")
    cuts = []
    c = 0
    for b in BUCKETS[:-1]:
        c += sum(1 for l in leads if leads[l]["mix_bucket"] == b)
        cuts.append(c - 0.5)
    for y in cuts:
        ax.axhline(y, color="black", linewidth=1.5)
    fig.colorbar(im, ax=ax, fraction=0.04, label="Score spread (max - min across 20 runs)")
    ax.set_title("Score spread per company (rows grouped: clear fit, borderline, clear non-fit)", pad=30)
    fig.tight_layout()
    fig.savefig(CHARTS / "chart2-spread-heatmap.png", dpi=150)
    plt.close(fig)

    # Chart 3: cost per 1,000 decisions
    fig, ax = plt.subplots(figsize=(8, 5))
    vals = [o["cost_per_1000_usd"] for o in summary]
    bars = ax.bar([SHORT[s] for s in SETTINGS], vals, color=["#3b5bdb", "#7048e8", "#0ca678", "#0ca678"])
    ax.set_yscale("log")
    for b_, v in zip(bars, vals):
        ax.text(b_.get_x() + b_.get_width() / 2, v * 1.1, "$" + f"{v:.3f}", ha="center", fontsize=10)
    ax.set_ylabel("Cost per 1,000 decisions (USD, log scale)")
    ax.set_title("Cost per 1,000 ICP-fit decisions")
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(CHARTS / "chart3-cost-per-1000.png", dpi=150)
    plt.close(fig)

    for o in summary:
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in o.items()}))
    print("AGREEMENT")
    for a in agreement:
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in a.items()}))
    print("SANITY")
    for a in sanity:
        print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in a.items()}))
    print("META", json.dumps(meta))
    print("FLIPPED COMPANIES")
    for s in SETTINGS:
        fl = [r for r in per_company if r["setting"] == s and r["flipped"]]
        print(SHORT[s], ":", "; ".join(f"{r['company_name']} [{r['bucket']}] {r['score_counts']}" for r in fl))


if __name__ == "__main__":
    main()
