# past earnings dates of the stocks in the tests, to check what a report inside the holding time does to the tested rules
import json,urllib.request,http.cookiejar,time,urllib.parse
from concurrent.futures import ThreadPoolExecutor
UA="Mozilla/5.0"; jar=http.cookiejar.CookieJar(); op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)); op.addheaders=[("User-Agent",UA)]
try: op.open("https://fc.yahoo.com",timeout=10).read()
except urllib.error.HTTPError: pass
q=urllib.parse.quote(op.open("https://query1.finance.yahoo.com/v1/test/getcrumb",timeout=10).read().decode())
def one(t):
    for k in range(4):
        try:
            body={"size":100,"query":{"operator":"and","operands":[{"operator":"eq","operands":["ticker",t]},{"operator":"eq","operands":["eventtype","2"]}]},"sortField":"startdatetime","sortType":"DESC","entityIdType":"earnings","includeFields":["startdatetime","timeZoneShortName","epsactual"]}
            r=urllib.request.Request("https://query1.finance.yahoo.com/v1/finance/visualization?lang=en-US&region=US&crumb="+q,data=json.dumps(body).encode(),headers={"User-Agent":UA,"Content-Type":"application/json"})
            d=json.load(op.open(r,timeout=20))["finance"]["result"][0]["documents"][0]; return t,[x[0] for x in d["rows"]]
        except Exception as e: err=f"{type(e).__name__} {str(e)[:80]}"; time.sleep(2+4*k)
    return t,err
S=json.load(open("syms.json")); s=time.time()
with ThreadPoolExecutor(4) as ex: R=dict(ex.map(one,S))
ok={k:v for k,v in R.items() if isinstance(v,list)}; print("OK  asked",len(S),"got",len(ok),"with dates",sum(bool(v) for v in ok.values()),"rows",sum(map(len,ok.values())),round(time.time()-s),"s"); print("BAD",[(k,v) for k,v in R.items() if not isinstance(v,list)][:5]); print("OK  sample",{k:(len(ok[k]),ok[k][:2],ok[k][-2:]) for k in("AAPL","NVDA","AMD") if k in ok})
json.dump(ok,open("hist.json","w"))
