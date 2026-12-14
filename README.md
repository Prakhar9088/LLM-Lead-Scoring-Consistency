# Ask it 20 times

If you ask an AI model the same lead-scoring question 20 times about the same company, does it give the same score every time? If the score flips between runs, a lead's place on the list depends partly on luck.

This repo asks three models the same ICP-fit question (score 1 to 5) about the same 50 companies, 20 times each, and measures how often each model changes its answer.

By Prakhar Srivastava.

## Key findings

- **Jev and Claude Opus 5 were about equally steady.** Jev changed its score on 7 of 50 companies and Opus 5 on 6. Jev cost $0.031 per 1,000 decisions against $3.61 for Opus 5 (about 115 times less), with a median response of 85 ms against 697 ms.
- **Kimi K2.6 at its default setting was the least consistent.** It changed its score on 31 of 50 companies. Lennox and Driven Brands got every score from 1 to 5 across 20 runs of the same question.
- **Temperature 0 helped Kimi a lot, but did not make it stable.** Flips fell from 31 companies to 11, all of them borderline.
- **No setting ever flipped on a clear non-fit,** and every setting scored all 15 clear fits 4 or 5 and all 15 clear non-fits 1 or 2. The flips happened on the companies where fit is a judgement call.
- **The models agree with each other less than they agree with themselves.** Any two settings gave the same majority score on only 64% to 70% of companies.
- **How you read Jev's output matters.** Taking its most likely level gives 14% flips; rounding its weighted score gives 2%. See the notes below.

![Flip rate by setting](results/charts/chart1-flip-rate.png)

## Models and settings

All calls go through OpenRouter with one API key.

| Setting | Model | Endpoint | Temperature |
| --- | --- | --- | --- |
| Jev default | `typesafe/jev-1.14` | Decisions API, `POST /api/alpha/decisions` | default (Jev has no temperature setting) |
| Claude Opus 5 default | `anthropic/claude-opus-5` | Chat completions | default only |
| Kimi K2.6 default | `moonshotai/kimi-k2.6` | Chat completions | default |
| Kimi K2.6 temperature 0 | `moonshotai/kimi-k2.6` | Chat completions | `temperature: 0` |

**Claude Opus 5 has no temperature control.** Anthropic's API returns a 400 error for any non-default `temperature`, `top_p` or `top_k` on Claude 4.7 and later models, including Opus 5 ([Anthropic migration notes, API version 2026-10-21](https://platform.claude.com/docs/en/api/migration-2026-10-21)). So Opus 5 was tested only at its default. That is a constraint of the model, not a design choice. The script never sends sampling parameters to Opus 5.

Reasoning is turned off for Opus 5 and Kimi (`"reasoning": {"effort": "none"}`), so both answer directly, like Jev. Each model is pinned to one provider: TypeSafe for Jev, Anthropic for Opus 5, CoreWeave for Kimi K2.6.

**Kimi temperature 0 check.** Moonshot's own API fixes Kimi K2.6's temperature, so before the full run the smoke test checked that CoreWeave really applies it. CoreWeave rejected `temperature: -1` with "Expected temperature to be at least 0", and `temperature: 2` produced garbled output, so the parameter is applied. `temperature: 0` was accepted.

## The seller and the ICP

The seller is "FieldRoute", a made-up company that sells field service management software. The full ICP is in `prompts.py` and goes into every prompt unchanged.

## The data

`leads.csv` has 50 companies: 15 clear fits, 15 clear non-fits and 20 borderline cases. Borderline companies are where answers are most likely to flip.

Each row has the company name, website, industry, employee range, HQ country and a one-sentence description, plus source URLs. The models see only those six fields. The `mix_bucket` and `bucket_reason` columns are our own labels, used only in the analysis.

Sources:
- [Wikidata](https://www.wikidata.org/), whose structured data is released under [CC0](https://www.wikidata.org/wiki/Wikidata:Licensing).
- English Wikipedia infoboxes for employee counts. Wikipedia text is CC BY-SA 4.0.
- SEC EDGAR 10-K filings for employee counts and business descriptions where Wikipedia had none.

Descriptions are short sentences rewritten from the linked sources. No LinkedIn or paid database was used.

## Results

Run on 15 December 2026 (IST). 4,000 calls, all successful, no retries.

| Setting | Flip rate | Majority-match share | Avg spread (max) | Invalid replies | Cost per 1,000 | Median latency | p95 latency |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Jev 1.14 default | 14% (7/50) | 97.1% | 0.16 (2) | 0% | $0.031 | 85 ms | 166 ms |
| Claude Opus 5 default | 12% (6/50) | 96.9% | 0.12 (1) | 0% | $3.614 | 697 ms | 1,464 ms |
| Kimi K2.6 default | 62% (31/50) | 83.9% | 1.02 (4) | 1.7% (17) | $0.109 | 403 ms | 757 ms |
| Kimi K2.6 temperature 0 | 22% (11/50) | 95.9% | 0.24 (2) | 0% | $0.110 | 403 ms | 717 ms |

Flip rate by bucket:

| Setting | Clear fit (15) | Borderline (20) | Clear non-fit (15) |
| --- | --- | --- | --- |
| Jev 1.14 default | 7% | 30% | 0% |
| Claude Opus 5 default | 13% | 20% | 0% |
| Kimi K2.6 default | 80% | 95% | 0% |
| Kimi K2.6 temperature 0 | 0% | 55% | 0% |

Agreement on majority scores (share of the 50 companies where both settings gave the same majority score):

| Pair | Same majority | Avg absolute difference |
| --- | --- | --- |
| Jev vs Opus 5 | 64% | 0.46 |
| Jev vs Kimi default | 64% | 0.52 |
| Jev vs Kimi temperature 0 | 68% | 0.46 |
| Opus 5 vs Kimi default | 70% | 0.38 |
| Opus 5 vs Kimi temperature 0 | 64% | 0.40 |
| Kimi default vs Kimi temperature 0 | 90% | 0.10 |

Sanity check: every setting scored all 15 clear fits 4 or 5 and all 15 clear non-fits 1 or 2 (majority score). Details in `results/bucket-sanity.csv`.

### Score spread per company

![Score spread heatmap](results/charts/chart2-spread-heatmap.png)

### Cost per 1,000 decisions

![Cost per 1,000 decisions](results/charts/chart3-cost-per-1000.png)

### Companies whose score changed

Score counts out of 20 runs, for example `2:12 3:6 4:2` means twelve 2s, six 3s and two 4s. Every company under every setting is in `results/per-company.csv`.

**Jev 1.14 (7 companies):** Frontdoor `2:12 3:6 4:2`, Otis Worldwide `1:8 2:12`, Leslie's `1:13 2:7`, UniFirst `1:17 2:3`, Aramark `2:1 3:19`, Sunrun `4:1 5:19`, Culligan (clear fit) `4:1 5:19`.

**Claude Opus 5 (6 companies):** Johnson Controls `1:8 2:12`, WM `2:6 3:14`, Clean Harbors `3:12 4:8`, Ryder System `2:13 3:7`, SERVPRO (clear fit) `4:19 5:1`, Mr. Rooter Plumbing (clear fit) `4:19 5:1`.

**Kimi K2.6 temperature 0 (11 companies):** Driven Brands `2:1 3:5 4:14`, Lennox `2:14 3:6`, WM `1:12 2:8`, Clean Harbors `2:14 3:6`, Otis Worldwide `4:6 5:14`, Aramark `2:17 3:3`, Frontdoor `3:2 4:18`, Carrier `2:1 3:19`, Rentokil Initial `1:19 2:1`, UniFirst `1:19 2:1`, Leslie's `3:19 4:1`.

**Kimi K2.6 default (31 companies), the widest swings:** Lennox `1:3 2:3 3:5 4:5 5:2`, Driven Brands `1:1 2:2 3:3 4:11 5:1`, Aramark `1:7 2:6 3:5 4:2`, Carrier `1:3 2:2 3:13 4:2`, Frontdoor `1:1 3:1 4:13 5:4`, Sunrun `1:1 3:1 4:14 5:3`. It also flipped on 12 of the 15 clear fits, between 4 and 5.

### Notes on reading the results

- **Jev's score depends on how you turn it into a whole number.** Jev returns a probability for each level and a probability-weighted `score` on a 0 to 4 scale. The main rule takes the most likely level and adds 1. With that rule, Jev flipped on 7 companies (14%). If instead you round `score` + 1, Jev flipped on 1 company (2%). Jev's raw output moved a little on 41 of 50 companies, but usually not enough to change the most likely level. Both views are in `results/per-company.csv`.
- **Kimi default sometimes broke the "only a digit" format.** 17 of its 1,000 replies added an explanation or gave "4.5". They were counted as invalid and left out of the consistency metrics. Kimi at temperature 0 had none.
- **Prompt caching lowered Kimi's cost.** Almost all Kimi calls were served partly from cache, so Kimi cost about $0.11 per 1,000 instead of the roughly $0.30 estimated without caching.
- **This measures consistency, not accuracy.** There is no ground truth for ICP fit.

## Limitations

- One prompt, one ICP, one list of 50 well-known companies.
- The ICP and the bucket labels are subjective.
- Temperature 0 is not fully deterministic on every provider.
- Public, well-known companies may be steadier for models than unknown small businesses.
- Results are tied to the model versions and the date of the run.

## Run it yourself

```bash
pip install -r requirements.txt
cp .env.example .env        # put your OpenRouter key in .env
python run.py --smoke       # about 25 calls
python run.py --full        # 4,000 calls
python analyze.py           # metrics and charts
```

`run.py` enforces a hard $8 spend cap in code, logs every attempt to `results/raw-runs.jsonl`, and can resume a stopped run without paying twice. The key is never printed or logged, and `.env` is git-ignored.

## License

MIT. See `LICENSE`.
