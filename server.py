"""Local demonstration server. Standard library only; not a hardened public service."""
import json, os, sqlite3, uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('BRAIN_DB', str(ROOT/'results.sqlite3')))
QUESTIONS=json.loads((ROOT/'questions.json').read_text(encoding='utf-8'))
PROVINCES=set(json.loads((ROOT/'provinces.json').read_text(encoding='utf-8')))
VERSION='sassy-test-20-v2'
GLOBAL_MIN=1000
GROUP_MIN=30

def connect():
    conn=sqlite3.connect(DB, timeout=10)
    conn.row_factory=sqlite3.Row
    return conn

def init():
    with connect() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('''CREATE TABLE IF NOT EXISTS results (
          attempt TEXT PRIMARY KEY, version TEXT NOT NULL, age INTEGER,
          gender TEXT, province TEXT, score INTEGER NOT NULL, created TEXT NOT NULL)''')
        c.execute('CREATE INDEX IF NOT EXISTS age_idx ON results(version,age,score)')
        c.execute('CREATE INDEX IF NOT EXISTS prov_idx ON results(version,province,score)')

def valid_id(a):
    try: return isinstance(a,str) and str(uuid.UUID(a))==a
    except (ValueError,TypeError,AttributeError): return False

def validate(d):
    if not isinstance(d,dict) or d.get('consent') is not True or not valid_id(d.get('attempt')): raise ValueError('Invalid submission or consent')
    a=d.get('age'); g=d.get('gender',''); p=d.get('province',''); answers=d.get('answers')
    if a is not None and (type(a) is not int or not 18<=a<=100): raise ValueError('Invalid age')
    if not isinstance(g,str) or g not in ('','男','女','其他'): raise ValueError('Invalid gender')
    if not isinstance(p,str) or (p and p not in PROVINCES): raise ValueError('Invalid province')
    if a is None and not p: raise ValueError('Age or province required')
    if not isinstance(answers,list) or len(answers)!=len(QUESTIONS) or any(type(x) is not int or not 0<=x<4 for x in answers): raise ValueError('Invalid answers')
    return (d['attempt'],VERSION,a,g or None,p or None,sum(x==q['ans'] for x,q in zip(answers,QUESTIONS)),datetime.now(timezone.utc).isoformat())

def stats(c, attempt):
    row=c.execute('SELECT age,province,score FROM results WHERE attempt=? AND version=?',(attempt,VERSION)).fetchone()
    if row is None: return None
    total=c.execute('SELECT COUNT(*) FROM results WHERE version=?',(VERSION,)).fetchone()[0]
    def group(field):
        val=row[field]
        if val is None: return {'status':'missing'}
        if total<GLOBAL_MIN: return {'status':'global'}
        bins=[0]*(len(QUESTIONS)+1)
        for s,num in c.execute(f'SELECT score,COUNT(*) FROM results WHERE version=? AND {field}=? GROUP BY score',(VERSION,val)):
            bins[s]=num
        n=sum(bins)
        if n<GROUP_MIN: return {'status':'threshold'}
        return {'status':'ready','n':n,'bins':bins}
    return {'total':total,'score':row['score'],'age':group('age'),'province':group('province')}

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass  # Demo does not retain access logs.
    def output(self,obj,code=200):
        body=json.dumps(obj,ensure_ascii=False).encode();self.send_response(code);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def do_GET(self):
        p=urlsplit(self.path).path
        if p in ('/','/index.html'):
            b=(ROOT/'index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
        if p.startswith('/api/results/'):
            attempt=p.rsplit('/',1)[-1]
            if not valid_id(attempt): self.output({'error':'Invalid id'},400);return
            with connect() as c: result=stats(c,attempt)
            self.output(result or {'error':'Not found'},200 if result else 404);return
        self.output({'error':'Not found'},404)
    def do_POST(self):
        if urlsplit(self.path).path!='/api/results': self.output({'error':'Not found'},404);return
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=8192: raise ValueError('Invalid size')
            d=json.loads(self.rfile.read(size)); row=validate(d)
        except (ValueError,UnicodeError,TypeError) as e: self.output({'error':str(e)},400);return
        try:
            with connect() as c:
                c.execute('INSERT OR IGNORE INTO results VALUES (?,?,?,?,?,?,?)',row)
                result=stats(c,row[0])
            self.output(result)
        except sqlite3.Error: self.output({'error':'Database unavailable'},503)

if __name__=='__main__':
    init();host=os.environ.get('BRAIN_HOST','127.0.0.1');port=int(os.environ.get('BRAIN_PORT','8000'))
    print(f'Open http://{host}:{port} (local demo)')
    ThreadingHTTPServer((host,port),Handler).serve_forever()
