"""Extra smoke check: does the pinned Kimi provider (CoreWeave) validate/apply temperature?
Sends one deliberately invalid temperature (-1) and one very high one (2), plus default and 0 with logprobs.
Logs to results/raw-runs.jsonl with phase smoke_temp_probe and counts against the $8 cap via run.Ledger."""
import json, time, requests, csv
from pathlib import Path
import run
from run import Ledger, build_body, log, RESULTS
from datetime import datetime, timezone

key = run.load_key(str(run.HERE / '.env'))
ledger = Ledger()
leads = {l['lead_id']: l for l in run.load_leads()}
lead = leads['L48']
cases = [('invalid_neg', -1), ('high_2', 2), ('zero', 0), ('default', None), ('zero', 0), ('default', None)]
for i, (name, temp) in enumerate(cases, 1):
    body = build_body('kimi_temp0', lead, reasoning_off=True)
    if temp is None:
        body.pop('temperature', None)
    else:
        body['temperature'] = temp
    body['logprobs'] = True
    body['top_logprobs'] = 5
    if not ledger.reserve_ok('kimi_temp0'):
        print('cap'); break
    t0 = time.perf_counter()
    r = requests.post(run.CHAT_URL, json=body, headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'}, timeout=120)
    lat = round((time.perf_counter()-t0)*1000, 1)
    try: j = r.json()
    except ValueError: j = {'non_json_body': r.text[:1000]}
    usage = j.get('usage') or {}
    total = ledger.add(usage.get('cost') or 0.0, usage.get('prompt_tokens'))
    content, lp = None, None
    try:
        ch = j['choices'][0]; content = ch['message'].get('content'); lp = ch.get('logprobs')
    except Exception: pass
    top = None
    if lp and lp.get('content'):
        top = [(t['token'], round(t['logprob'], 4)) for t in lp['content'][0].get('top_logprobs', [])]
    log({'phase': 'smoke_temp_probe', 'job_id': f'probe-{i:02d}', 'setting': f'kimi_{name}', 'model': body['model'],
         'provider': j.get('provider'), 'lead_id': lead['lead_id'], 'run_number': 0, 'attempt': 1,
         'timestamp': datetime.now(timezone.utc).isoformat(), 'latency_ms': lat, 'http_status': r.status_code,
         'request_params': {'temperature': body.get('temperature'), 'logprobs': True}, 'raw_response': j,
         'parsed_score': content, 'cost_usd': usage.get('cost'), 'cumulative_cost_usd': round(total, 8),
         'success': r.status_code == 200})
    err = j.get('error') if isinstance(j, dict) else None
    print(f'probe-{i:02d} temp={temp} status={r.status_code} provider={j.get("provider")} content={content!r} top={top} err={json.dumps(err)[:300] if err else None} cost={usage.get("cost")}')
print('total spend', round(ledger.total, 5))
