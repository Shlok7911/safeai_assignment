# Morning briefing

An operations lead has ten minutes. This is the page they open first: thirty days of usage for eight services, reduced to the thing that changed.

The three numbers are about that service, for the last seven days against the seven before.

- **Error rate.** Did a larger share of requests fail?
- **Typical p95.** Did it get slower? This is a request-weighted average of each day's p95, not a true percentile. Days with no p95 are left out, not treated as 0 ms.
- **Requests.** Did volume move with it? If the rate jumped and the volume did not, it is not a traffic spike.

Search is the service the page calls out on this file. The chart is the whole selected range, with the latest window shaded. The table under it is that same latest window, one row per service. Choosing a service switches the table to one row per day. The date range moves both windows. Search only filters the all-services table.

Both default windows start on a Saturday, so the weekend dip in traffic sits on both sides of the comparison.

## Run it

```
python run.py
```

Open http://127.0.0.1:8000

The first run installs the Python packages if FastAPI is missing, installs the TypeScript compiler, and builds the page. Python 3.11+ and Node are required.

## Tests

```
python -m pip install -r requirements.txt
python -m pytest
```

## What was wrong with the file

241 rows, 30 days, eight services. Four things would have distorted a total. One more was only out of order.

- **payments-api on 12 Oct was pasted twice**, the same request count, errors, latency, and cost. The duplicate is dropped, so that day is counted once.
- **search on 9 Oct has a cost of -130.28 USD.** That is left out of every spend figure. The requests and errors on that row still count. A negative daily cost is not usable as spend, and flipping the sign would be a guess (the size does look like a normal search day).
- **Two p95 values are null** (media-resize on 5 Oct, auth-api on 15 Oct). They are skipped when averaging latency. They are not stored as 0 ms.
- **"Payments-API" on 19 Oct is not a capitalization of payments-api.** payments-api already has its own row that day (95,398 requests, 183 ms). web-gateway is the only service missing, so this row is renamed to web-gateway. The rename only happens when exactly one service is missing; a partial day is left alone and called out instead. This is the edit I am least sure about. The data notes on the page say so.
- **The ledger row for 25 Oct is filed in the middle of the 26 Oct rows.** It is a real row, kept, and sorted into place.

Cleaning goes from 241 rows to 240. The notes are in the API response and behind "How these numbers were cleaned" on the page.

## Stack

Python (FastAPI) serves `GET /api/briefing` and the page. The page is TypeScript with no framework. One process, one command.

## What I would change

The latency number is a request-weighted average of daily p95s. A bad hour can hide inside a calm daily p95, and averaging those days flattens it again. I would want latency histograms, or at least an hourly p95, so the number on this page is the one an on-call would trust. The service rename above is a close second: I would rather park an unmatched name on its own line and make a person confirm it than guess, even when web-gateway is the only hole that day.
