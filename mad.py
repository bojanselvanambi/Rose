"""Read-only Kotak Neo market data and an intraday cross-sectional baseline."""
import argparse
import csv
import getpass
import http.client
import json
import math
import os
from datetime import date, datetime, timedelta
from pathlib import Path
import statistics
import time
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DATA = Path(__file__).resolve().parent / "data" / "india"
MINUTE = timedelta(minutes=1)


class Neo:
    def __init__(self, key):
        if not key or not key.isascii() or any(c.isspace() for c in key):
            raise ValueError("A Neo consumer key is required")
        self.key = key

    def get(self, path):
        for attempt in range(4):
            conn = http.client.HTTPSConnection("mis.kotaksecurities.com", timeout=12)
            try:
                conn.request("GET", path, headers={"Authorization":self.key,
                             "Content-Type":"application/x-www-form-urlencoded"})
                response = conn.getresponse()
                if response.status == 200:
                    return json.loads(response.read())
                if response.status not in (429,500,502,503,504) or attempt == 3:
                    raise ValueError(f"Neo returned HTTP {response.status}. Check API access and request.")
            except (TimeoutError, ConnectionError, http.client.RemoteDisconnected):
                if attempt == 3:
                    raise
            finally:
                conn.close()
            time.sleep(2**attempt)

    def quotes(self, tokens):
        names = ",".join("nse_cm|" + token for token in tokens)
        data = self.get("/script-details/1.0/quotes/neosymbol/" + names + "/all")
        if not isinstance(data,list) or len(data) != len(tokens):
            raise ValueError("Incomplete quote batch")
        if {str(q["exchange_token"]) for q in data} != set(tokens):
            raise ValueError("Unexpected instruments")
        if any(q["exchange"] != "nse_cm" for q in data):
            raise ValueError("Unexpected exchange")
        return data

    def candles(self, token, start, end):
        query = urlencode(dict(neosymbol="nse_cm|"+token,interval="1min",fromdate=start,todate=end))
        body = self.get("/market-data/1.0/historical/details?" + query)
        if body.get("status") != "success" or body.get("interval") != "1min":
            raise ValueError("Neo rejected the candle request")
        return body["data"]["candles"]


def check_bar(row):
    stamp = datetime.fromisoformat(row[0])
    if stamp.tzinfo is None or stamp.second or stamp.microsecond:
        raise ValueError("Expected timezone-aware minute starts")
    op, high, low, close, volume = map(float,row[1:6])
    if not all(map(math.isfinite,(op,high,low,close,volume))) or volume < 0:
        raise ValueError("Invalid OHLCV")
    if not 0 < low <= min(op,close) <= max(op,close) <= high:
        raise ValueError("Inconsistent OHLC")
    return stamp.astimezone(IST), (op,high,low,close,volume)


def history(client, tokens, start, end):
    if not start <= end < datetime.now(IST).date():
        raise ValueError("Use completed dates in chronological order")
    result = {}
    for token in tokens:
        current = start
        bars = {}
        while current <= end:
            last = min(current + timedelta(days=29),end)
            for row in client.candles(token,current,last):
                stamp, bar = check_bar(row)
                if not current <= stamp.date() <= last or stamp in bars:
                    raise ValueError("Out-of-range or duplicate candle")
                bars[stamp] = bar
            current = last + timedelta(days=1)
            time.sleep(.3)
        if not bars:
            raise ValueError("Missing history for " + token)
        result[token] = bars
    return result


def snapshot(q, received):
    def best(side):
        levels = (q.get("depth") or {}).get(side) or []
        return (levels[0]["price"],levels[0]["quantity"]) if levels else (None,None)
    bid,bsize = best("buy")
    ask,asize = best("sell")
    raw = str(q.get("lstup_time",""))
    age = received.timestamp()-int(raw) if raw.isdecimal() and int(raw)>0 else None
    valid = age is not None and -1 <= age <= 5 and all(
        v is not None and math.isfinite(float(v)) and float(v)>0 for v in (bid,ask,bsize,asize)
    ) and float(ask) > float(bid)
    return dict(received=received.isoformat(), token=str(q["exchange_token"]),symbol=q["display_symbol"],
                exchange_time=raw,age_seconds=age,valid_book=valid,bid=bid,ask=ask,
                bid_qty=bsize,ask_qty=asize,ltp=q.get("ltp"),day_volume=q.get("last_volume"),
                day_vwap=q.get("avg_cost"),depth=q.get("depth"))


def capture(client, tokens, samples, folder):
    with (folder/"quotes.jsonl").open("x") as output:
        for _ in range(samples):
            start = time.monotonic()
            batch = client.quotes(tokens)
            received = datetime.now(IST)
            for q in batch:
                item = snapshot(q,received)
                output.write(json.dumps(item,allow_nan=False)+"\n")
                print(item["symbol"], item["ltp"], "book valid" if item["valid_book"] else "stale or unavailable")
            output.flush()
            time.sleep(max(0,1-(time.monotonic()-start)))


def replay(bars, cost_bp):
    """Every 15 minutes rank prior returns, allow a minute to act, hold 15 minutes."""
    stamps = sorted(set().union(*(set(series) for series in bars.values())))
    for start in stamps:
        offset = start.hour*60 + start.minute - 555
        if start.weekday()>=5 or offset<0 or offset%15 or offset+31>375:
            continue
        signal = []
        for token, series in bars.items():
            past = [series.get(start+i*MINUTE) for i in range(15)]
            if any(b is None or b[4]<=0 for b in past):
                break
            signal.append((past[-1][3]/past[0][0]-1, token))
        if len(signal) != len(bars) or len({r for r,_ in signal}) < 2:
            continue
        signal.sort()
        chosen = signal[0][1]
        entry = start+16*MINUTE
        exit_minute = entry+14*MINUTE
        outcomes = {}
        for _,token in signal:
            path = [bars[token].get(entry+i*MINUTE) for i in range(15)]
            if all(b and b[4]>0 for b in path):
                outcomes[token] = path[-1][3]/path[0][0]-1-cost_bp/10000
        yield dict(decision=(start+15*MINUTE).isoformat(),token=chosen,entry=entry.isoformat(),
                   exit=(exit_minute+MINUTE).isoformat(),net=outcomes.get(chosen),
                   equal_weight=statistics.fmean(outcomes.values()) if len(outcomes)==len(bars) else None)


def write_csv(path, header, rows):
    with path.open("x",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def analyze(folder, bars, bp):
    if len(bars)<2 or not math.isfinite(bp) or bp<0:
        raise ValueError("Provide at least two tokens and a nonnegative round-trip cost")
    rows = list(replay(bars,bp))
    header = ["decision","token","entry","exit","net","equal_weight"]
    write_csv(folder/"baseline.csv",header,([r[k] for k in header] for r in rows))
    paired = [r for r in rows if r["equal_weight"] is not None]
    print(f"{len(paired)}/{len(rows)} complete comparisons at {bp:g} bp round trip")
    if paired:
        print("Mean simulated net return per trade",format(statistics.fmean(r["net"] for r in paired),".4%"))
        print("Mean equal-weight return",format(statistics.fmean(r["equal_weight"] for r in paired),".4%"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode",choices=["quotes","history","replay"])
    parser.add_argument("--tokens",nargs="+",default=["1333","2885"])
    parser.add_argument("--samples",type=int,default=1)
    parser.add_argument("--start",type=date.fromisoformat)
    parser.add_argument("--end",type=date.fromisoformat)
    parser.add_argument("--file",type=Path)
    parser.add_argument("--cost-bp",type=float)
    args = parser.parse_args()
    if (len(set(args.tokens))!=len(args.tokens) or len(args.tokens)>50 or args.samples<1
            or any(not t.isascii() or not t.isdecimal() for t in args.tokens)):
        parser.error("Use 1–50 distinct numeric NSE tokens and positive sample count")
    if args.mode=="history" and not (args.start and args.end):
        parser.error("Supply --start and --end")
    if args.mode=="replay" and (not args.file or args.cost_bp is None):
        parser.error("Supply --file and --cost-bp")
    folder = DATA / datetime.now(IST).strftime("%Y%m%d-%H%M%S-%f")
    folder.mkdir(parents=True)
    print(folder)
    if args.mode=="replay":
        bars = {}
        with args.file.open(newline="") as src:
            for row in csv.DictReader(src):
                stamp, bar = check_bar([row[k] for k in ("timestamp","open","high","low","close","volume")])
                series = bars.setdefault(row["token"],{})
                if stamp in series:
                    raise ValueError("Duplicate candle")
                series[stamp] = bar
        (folder/"settings.json").write_text(json.dumps(dict(file=str(args.file),cost_bp=args.cost_bp)))
        analyze(folder,bars,args.cost_bp)
        return
    client = Neo(os.getenv("KOTAK_CONSUMER_KEY") or getpass.getpass("Neo consumer key (hidden): ").strip())
    if args.mode=="quotes":
        capture(client,args.tokens,args.samples,folder)
    else:
        bars = history(client,args.tokens,args.start,args.end)
        write_csv(folder/"candles.csv",["token","timestamp","open","high","low","close","volume"],
                  ([token,d.isoformat(),*bar] for token, series in bars.items() for d,bar in sorted(series.items())))
        print(sum(map(len,bars.values())),"candles")


if __name__ == "__main__":
    try:
        main()
    except (ValueError,KeyError,OSError,http.client.HTTPException,EOFError) as exc:
        raise SystemExit(f"Rose stopped: {exc}") from None
