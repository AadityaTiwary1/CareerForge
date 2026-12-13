"""A versioned personal library. Credentials are only used in this process."""
import json
import os
import sqlite3
import threading
from contextlib import closing
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import load_dotenv
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
SETTINGS = "00000000-0000-0000-0000-000000000001"
CONFLICT = "This item changed in another window. Copy any unsaved text, then refresh."
lock = threading.RLock()
account = ContextVar("account", default=None)
email = ContextVar("email", default="")


def secret(key):
    value = os.getenv(key, "").strip()
    return "" if value.startswith("YOUR_") else value


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return str(uuid4())


def check(condition, message, status=400):
    if not condition:
        raise HTTPException(status, message)


class Store:
    def __init__(self, local=None):
        key = secret("SUPABASE_SECRET_KEY") if local is None else ""
        self.cloud = bool(key)
        if self.cloud:
            url = os.environ["SUPABASE_URL"].rstrip("/")
            if not url.startswith("https://"):
                raise RuntimeError("Use an HTTPS Supabase project URL.")
            headers = {"apikey": key}
            if key.startswith("eyJ"):
                headers["Authorization"] = "Bearer " + key
            self.client = httpx.Client(base_url=url, headers=headers, timeout=35)
        else:
            self.root = Path(local or os.getenv("CF_DATA_DIR", ROOT / ".data"))
            self.root.mkdir(parents=True, exist_ok=True)
            self.db = self.root / "library.sqlite3"
            with closing(self.connect()) as con:
                con.executescript("""
                    create table if not exists records(
                      id text primary key,kind text,data text,rev integer,created text,updated text);
                    create table if not exists versions(
                      owner text references records(id) on delete cascade,
                      rev integer,doc text,source text,saved text,primary key(owner,doc,rev));
                """)

    def connect(self):
        con = sqlite3.connect(self.db, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("pragma foreign_keys=on")
        return con

    def request(self, method, path, **kwargs):
        try:
            r = self.client.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise HTTPException(503, "Supabase is unreachable. Check your connection and project URL.")
        check(r.status_code != 409, CONFLICT, 409)
        check(r.status_code != 429, "Supabase is busy. Retry in a minute.", 429)
        check(r.is_success, f"Supabase returned {r.status_code}. Check the project, server key, bucket and schema.sql.", 502)
        return r

    def pages(self, table, **query):
        output = []
        while True:
            r = self.request("GET", "/rest/v1/cf_" + table,
                             params={**query, "limit": 100, "offset": len(output)})
            items = r.json()
            output.extend(items)
            if len(items) < 100:
                return output

    def rows(self, item=None, *, kind=None, summary=False):
        if self.cloud:
            query = {"order": "updated.desc,id", "data->>account": self.owner_filter()}
            if item:
                query["id"] = "eq." + item
            if kind:
                query["kind"] = "eq." + kind
            return self.pages("index" if summary else "records", **query)
        with closing(self.connect()) as con:
            rows = con.execute("select * from records where (? is null or id=?) and (? is null or kind=?) "
                               "and json_extract(data,'$.account') is ? order by updated desc,id",
                               (item, item, kind, kind, account.get()))
            return [{**r, "data": json.loads(r["data"])} for r in rows]

    @staticmethod
    def owner_filter():
        return "eq." + account.get() if account.get() else "is.null"

    def link_legacy(self):
        """Only a server-designated, verified identity may receive the pre-auth library."""
        owner = account.get()
        if not owner or not self.cloud or not email.get() or (
            email.get().casefold() != secret("CF_LEGACY_OWNER_EMAIL").casefold()
        ):
            return
        with lock:
            rows = self.pages("records", order="id", **{"data->>account":"is.null"})
            for row in rows:
                # Keep original IDs, file paths and historical sources. Never change a claimed record.
                self.request("PATCH", "/rest/v1/cf_records",
                             params={"id":"eq."+row["id"], "rev":f"eq.{row['rev']}", "data->>account":"is.null"},
                             json={"data":{**row["data"],"account":owner}})

    def get(self, item, kind=None):
        rows = self.rows(item)
        check(rows and (not kind or rows[0]["kind"] == kind), "Item not found.", 404)
        return rows[0]

    def history(self, item, doc):
        if not self.rows(item):
            return []
        if self.cloud:
            return self.pages("versions", owner="eq." + item, doc="eq." + doc, order="rev.desc")
        with closing(self.connect()) as con:
            return [dict(r) for r in con.execute(
                "select * from versions where owner=? and doc=? order by rev desc", (item, doc))]

    def create(self, kind, data, item=None, stamp=None):
        check(bool(account.get()), "Sign in to create records.", 401)
        data = {**data, "account": account.get()}
        t = stamp or now()
        row = dict(id=item or uid(), kind=kind, data=data, rev=1, created=t, updated=t)
        if self.cloud:
            self.request("POST", "/rest/v1/cf_records", json=row)
        else:
            with closing(self.connect()) as con, con:
                con.execute("insert into records values(:id,:kind,:data,:rev,:created,:updated)",
                            {**row, "data": json.dumps(data)})
        return row

    def save(self, row, data):
        check(account.get() and row["data"].get("account") == account.get(), "Item not found.", 404)
        data = {**data, "account": account.get()}
        key, rev = row["id"], row["rev"]
        patch = dict(data=data, rev=rev + 1, updated=now())
        if self.cloud:
            result = self.request("PATCH", "/rest/v1/cf_records",
                                  params={"id": "eq." + key, "rev": f"eq.{rev}", "data->>account":self.owner_filter()},
                                  headers={"Prefer": "return=representation"}, json=patch)
            check(result.json(), CONFLICT, 409)
        else:
            with closing(self.connect()) as con, con:
                result = con.execute("update records set data=?,rev=rev+1,updated=? where id=? and rev=? "
                                     "and json_extract(data,'$.account')=?",
                                     (json.dumps(data), patch["updated"], key, rev, account.get()))
                check(result.rowcount, CONFLICT, 409)
                for doc in ("resume", "letter"):
                    source = row["data"].get(doc)
                    if source and source != data.get(doc):
                        con.execute("insert into versions values(?,?,?,?,?)", (key, rev, doc, source, row["updated"]))
        return {**row, **patch}

    def put(self, path, body, mime):
        if self.cloud:
            self.request("POST", "/storage/v1/object/" + path, content=body,
                         headers={"Content-Type": mime, "x-upsert": "true"})
        else:
            dest = self.root / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(body)

    def read(self, path):
        if self.cloud:
            return self.request("GET", "/storage/v1/object/authenticated/" + path).content
        dest = self.root / path
        check(dest.is_file(), "Stored file is missing. Try compiling again.", 404)
        return dest.read_bytes()

    def remove_file(self, path):
        if self.cloud:
            bucket, key = path.split("/", 1)
            self.request("DELETE", "/storage/v1/object/" + bucket, json={"prefixes": [key]})
        else:
            (self.root / path).unlink(missing_ok=True)

    def delete(self, row):
        check(account.get() and row["data"].get("account") == account.get(), "Item not found.", 404)
        key = row["id"]
        if self.cloud:
            res = self.request("DELETE", "/rest/v1/cf_records",
                               params={"id": "eq." + key, "rev": "eq." + str(row["rev"]), "data->>account":self.owner_filter()},
                               headers={"Prefer": "return=representation"})
            check(res.json(), CONFLICT, 409)
        else:
            with closing(self.connect()) as con, con:
                r = con.execute("delete from records where id=? and rev=? and json_extract(data,'$.account')=?",
                                (key, row["rev"], account.get()))
                check(r.rowcount, CONFLICT, 409)
        for path in attachments(row):
            self.remove_file(path)


def attachments(row):
    data = row["data"]
    if data.get("original"):
        yield data["original"]
    for output in data.get("builds", {}).values():
        if output.get("path"):
            yield output["path"]


def copy_library(local, target):
    import mimetypes
    check(target.cloud and not local.cloud, "Configure SUPABASE_SECRET_KEY before copying.")
    rows = [r for r in local.rows() if not r["data"].get("sample")]
    check(any(r["kind"] != "settings" for r in rows), "No personal records in local storage.")
    check(not target.rows(), "The destination is not empty. Migration stopped without changes.")
    versions = []
    for row in rows:
        data = row["data"]
        if row["kind"] == "settings" and data.get("samples"):
            data.update(samples=False, name="", default="")
        for doc in ("resume", "letter"):
            if doc in data:
                versions.extend(local.history(row["id"], doc))
        for path in attachments(row):
            target.put(path, local.read(path), mimetypes.guess_type(path)[0] or "application/octet-stream")
    target.request("POST", "/rest/v1/rpc/cf_import", json={"records": rows, "versions": versions})
    check({r["id"] for r in rows} == {r["id"] for r in target.rows()}, "Verify the destination library.")
    return len(rows)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--copy-to-supabase", required=True, action="store_true")
    parser.parse_args()
    try:
        count = copy_library(Store(os.getenv("CF_DATA_DIR", ROOT / ".data")), Store())
        print(f"Copied {count} records. The local library is unchanged.")
    except HTTPException as exc:
        raise SystemExit(exc.detail)

