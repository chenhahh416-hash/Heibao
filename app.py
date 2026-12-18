import json
import os
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import UUID
from wsgiref.simple_server import make_server

HTML = Path(__file__).parent.joinpath("index.html").read_bytes()
PG = os.environ.get("DATABASE_URL")
def connect():
    if PG:
        import psycopg
        return psycopg.connect(PG)
    return sqlite3.connect(os.environ["LOCAL_TEST_DB"], timeout=10)

def execute(conn, sql, args=()):
    return conn.execute(sql.replace("?", "%s") if PG else sql, args)

def init():
    serial = "BIGSERIAL" if PG else "INTEGER"
    with closing(connect()) as c, c:
        execute(c, f"CREATE TABLE IF NOT EXISTS discs (seq {serial} PRIMARY KEY, token TEXT NOT NULL UNIQUE, payload TEXT NOT NULL)")

def entry(row):
    return {**json.loads(row[1]), "id": str(row[0]+8).zfill(3)}

def handle(env):
    path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
    if path == "/" and method == "GET":
        return "200 OK", "text/html; charset=utf-8", HTML
    if path != "/api/discs": return "404 Not Found", None, {}
    with closing(connect()) as c, c:
        if method == "GET":
            rows = execute(c, "SELECT seq,payload FROM discs ORDER BY seq")
            return "200 OK", None, [entry(row) for row in rows]
        if method != "POST": return "405 Method Not Allowed", None, {}
        if env.get("CONTENT_TYPE","").split(";")[0] != "application/json":
            return "415 Unsupported Media Type", None, {}
        try:
            length=int(env.get("CONTENT_LENGTH") or 0)
            if not 0 < length <= 20000: raise ValueError()
            data=json.loads(env["wsgi.input"].read(length))
            token=str(UUID(data["key"]))
            payload={k:data[k].strip() for k in ("name","alias","side","body","date")}
            parent=data.get("parent")
            if not (payload["side"] in ("A","B") and 0<len(payload["name"])<=60 and 0<len(payload["body"])<=2000 and len(payload["alias"])<=40):raise ValueError()
            if payload["date"]:date.fromisoformat(payload["date"])
            if parent is not None:
                number=int(parent)
                if not 1<=number<2**53 or str(number).zfill(3)!=parent:raise ValueError()
                if number>8 and not execute(c,"SELECT 1 FROM discs WHERE seq=?", (number-8,)).fetchone():raise ValueError()
            payload["parent"]=parent
        except (ValueError,TypeError,KeyError,AttributeError):return "400 Bad Request",None,{}
        execute(c,"INSERT INTO discs(token,payload) VALUES(?,?) ON CONFLICT(token) DO NOTHING",(token,json.dumps(payload)))
        row=execute(c,"SELECT seq,payload FROM discs WHERE token=?",(token,)).fetchone()
        if json.loads(row[1])!=payload:return "409 Conflict",None,{}
        return "201 Created", None, entry(row)

def application(env,start):
    try:status,mime,value=handle(env)
    except Exception:status,mime,value="503 Service Unavailable",None,{"error":"Archive unavailable"}
    raw=value if mime else json.dumps(value).encode()
    start(status,[("Content-Type",mime or "application/json"),("Cache-Control","no-store"),("Content-Length",str(len(raw)))])
    return [raw]

if __name__ == "__main__":
    init()
    if "LOCAL_TEST_DB" in os.environ:
        make_server("127.0.0.1",int(os.environ.get("PORT","8765")),application).serve_forever()
