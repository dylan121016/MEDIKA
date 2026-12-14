# parallel, resumable ranged download. usage: pdl.py URL DEST [conns]
import sys, os, json, threading, urllib.request, time
url, dest = sys.argv[1], sys.argv[2]; N = int(sys.argv[3]) if len(sys.argv) > 3 else 16
CH = 32 * 1024 * 1024
def head():
    r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=0-0"}))
    return int(r.headers["Content-Range"].split("/")[1]), r.geturl()
size, final = head()
part, state = dest + ".part", dest + ".state"
done = set(json.load(open(state))) if os.path.exists(state) and os.path.exists(part) else set()
if not os.path.exists(part):
    with open(part, "wb") as f: f.truncate(size)
chunks = [i for i in range(0, size, CH) if i not in done]
lock = threading.Lock(); got = [len(done) * CH]
def work():
    f = open(part, "r+b")
    while True:
        with lock:
            if not chunks: return
            off = chunks.pop(0)
        end = min(off + CH, size) - 1
        for attempt in range(20):
            try:
                r = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": f"bytes={off}-{end}"}), timeout=60)
                data = r.read()
                if len(data) != end - off + 1: raise IOError("short")
                f.seek(off); f.write(data); f.flush()
                with lock:
                    done.add(off); got[0] += len(data); json.dump(sorted(done), open(state, "w"))
                break
            except Exception as e:
                time.sleep(min(30, 2 ** attempt))
        else:
            with lock: chunks.append(off)
ts = [threading.Thread(target=work, daemon=True) for _ in range(N)]
[t.start() for t in ts]
t0, g0 = time.time(), got[0]
while any(t.is_alive() for t in ts):
    time.sleep(20)
    print(f"{os.path.basename(dest)} {got[0]/size*100:.1f}% {(got[0]-g0)/(time.time()-t0)/1e6:.1f} MB/s", flush=True)
if len(done) * CH >= size:
    os.rename(part, dest); os.remove(state); print("DONE", dest, flush=True)
else: sys.exit("incomplete")
