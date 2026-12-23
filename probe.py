import json,urllib.request,http.cookiejar,time,urllib.parse
UA="Mozilla/5.0"
def session():
    jar=http.cookiejar.CookieJar(); op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar)); op.addheaders=[("User-Agent",UA)]
    try: op.open("https://fc.yahoo.com",timeout=10).read()
    except urllib.error.HTTPError: pass
    return op, op.open("https://query1.finance.yahoo.com/v1/test/getcrumb",timeout=10).read().decode()
def tr(n,f):
    s=time.time()
    try: r=f(); print("OK ",n,round(time.time()-s,2),"s |",r)
    except Exception as e: r=None; print("BAD",n,round(time.time()-s,2),"s |",type(e).__name__,str(e)[:110])
    return r
S=[None]
def a(): S[0]=session(); return "crumb of %d letters"%len(S[0][1])
for k in range(3):
    tr("yahoo crumb",a)
    if S[0]: break
    time.sleep(15)
if S[0]:
    op,c=S[0]; q=urllib.parse.quote(c)
    names=[l.split("|")[0].replace(".","-") for l in open("tools/strong-dip-finder/data/sp500.txt",encoding="utf-8") if l.strip() and l[0]!="#"]
    def many():
        out={}
        for i in range(0,len(names),150):
            for x in json.load(op.open("https://query1.finance.yahoo.com/v7/finance/quote?symbols=%s&crumb=%s"%(",".join(names[i:i+150]),q),timeout=15))["quoteResponse"]["result"]: out[x["symbol"]]=(x.get("earningsTimestampStart"),x.get("isEarningsDateEstimate"))
        return len(names),len(out),"with a date:",sum(v[0] is not None for v in out.values()),"in the future:",sum((v[0] or 0)>time.time() for v in out.values()),"estimated:",sum(bool(v[1]) for v in out.values()),list(out.items())[:3]
    tr("yahoo 500 dates",many)
H={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36","Accept":"application/json, text/plain, */*","Accept-Language":"en-US,en;q=0.9"}
tr("nasdaq calendar",lambda:len(json.load(urllib.request.urlopen(urllib.request.Request("https://api.nasdaq.com/api/calendar/earnings?date=2027-01-27",headers=H),timeout=12))["data"]["rows"]))
tr("nasdaq TSLA",lambda:json.dumps(json.load(urllib.request.urlopen(urllib.request.Request("https://api.nasdaq.com/api/analyst/TSLA/earnings-date",headers=H),timeout=12))["data"])[:300])
tr("yahoo news",lambda:len(json.load(urllib.request.urlopen(urllib.request.Request("https://query1.finance.yahoo.com/v1/finance/search?q=TSLA&newsCount=10",headers={"User-Agent":UA}),timeout=12))["news"]))
