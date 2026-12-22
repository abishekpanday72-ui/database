"""Bike Service Shop - data entry website.
Needs only Python 3.8+ (nothing else to install). Run: python server.py
All records are stored in records.db, next to this file.
"""
import json
import math
import os
import socket
import sqlite3
import threading
import webbrowser
from contextlib import closing
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "records.db")
PORT = int(os.environ.get("PORT", 8000))
FIELDS = ["customer_name", "service_date", "service_details", "bill_amount",
          "received_amount", "pending_amount", "payment_status"]


def connect():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def create_table():
    with closing(connect()) as con, con:
        con.execute("""CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_name TEXT NOT NULL,
            service_date TEXT NOT NULL,
            service_details TEXT NOT NULL,
            bill_amount REAL NOT NULL,
            received_amount REAL,
            pending_amount REAL NOT NULL,
            payment_status TEXT NOT NULL CHECK (payment_status IN ('Paid', 'Pending'))
        )""")
        received_column = next(
            column for column in con.execute("PRAGMA table_info(records)")
            if column["name"] == "received_amount"
        )
        if received_column["notnull"]:
            con.execute("""CREATE TABLE records_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_name TEXT NOT NULL,
                service_date TEXT NOT NULL,
                service_details TEXT NOT NULL,
                bill_amount REAL NOT NULL,
                received_amount REAL,
                pending_amount REAL NOT NULL,
                payment_status TEXT NOT NULL CHECK (payment_status IN ('Paid', 'Pending'))
            )""")
            con.execute("""INSERT INTO records_new
                (id, customer_name, service_date, service_details, bill_amount,
                 received_amount, pending_amount, payment_status)
                SELECT id, customer_name, service_date, service_details, bill_amount,
                       received_amount, pending_amount, payment_status
                FROM records""")
            con.execute("DROP TABLE records")
            con.execute("ALTER TABLE records_new RENAME TO records")


def check(data):
    """Return the values in FIELDS order, or raise ValueError with a message."""
    if not isinstance(data, dict):
        raise ValueError("Invalid data.")
    name = str(data.get("customer_name") or "").strip()
    details = str(data.get("service_details") or "").strip()
    if not name:
        raise ValueError("Enter the customer name.")
    try:
        day = date.fromisoformat(str(data.get("service_date"))).isoformat()
    except ValueError:
        raise ValueError("Enter a valid service date.")
    if not details:
        raise ValueError("Enter the service details.")
    amounts = []
    for key in FIELDS[3:6]:
        label = key.replace("_", " ")
        raw = data.get(key)
        if key == "received_amount" and (
            raw is None or isinstance(raw, str) and not raw.strip()
        ):
            amounts.append(None)
            continue
        try:
            value = float(raw)
        except (TypeError, ValueError):
            raise ValueError("Enter the %s." % label)
        if not math.isfinite(value) or value < 0:
            raise ValueError("Enter a valid %s." % label)
        amounts.append(round(value, 2))
    status = data.get("payment_status")
    if status not in ("Paid", "Pending"):
        raise ValueError("Choose the payment status.")
    return [name, day, details, *amounts, status]


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_values(self):
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise ValueError("Invalid data.")
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 < size <= 100000:
            raise ValueError("Invalid data.")
        return check(json.loads(self.rfile.read(size)))

    def record_id(self):
        start, _, tail = self.path.rpartition("/")
        ok = start == "/api/records" and tail.isascii() and tail.isdigit() and len(tail) < 16
        return int(tail) if ok else None

    def change(self, sql, values):
        with closing(connect()) as con, con:
            found = con.execute(sql, values).rowcount
        if found:
            self.send(200, {"ok": True})
        else:
            self.send(404, {"error": "This record no longer exists."})

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            with open(os.path.join(BASE, "index.html"), "rb") as f:
                self.send(200, f.read(), "text/html")
        elif path == "/api/records":
            with closing(connect()) as con:
                rows = con.execute("SELECT * FROM records ORDER BY service_date DESC, id DESC")
                self.send(200, [dict(r) for r in rows])
        else:
            self.send(404, {"error": "Not found."})

    def do_POST(self):
        if self.path != "/api/records":
            return self.send(404, {"error": "Not found."})
        try:
            values = self.read_values()
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        self.change("INSERT INTO records (%s) VALUES (?,?,?,?,?,?,?)" % ",".join(FIELDS), values)

    def do_PUT(self):
        rid = self.record_id()
        if rid is None:
            return self.send(404, {"error": "Not found."})
        try:
            values = self.read_values()
        except ValueError as e:
            return self.send(400, {"error": str(e)})
        self.change("UPDATE records SET %s WHERE id=?" % ",".join(f + "=?" for f in FIELDS),
                    values + [rid])

    def do_DELETE(self):
        rid = self.record_id()
        if rid is None:
            return self.send(404, {"error": "Not found."})
        self.change("DELETE FROM records WHERE id=?", [rid])

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, reuse would let two copies share one port.
    allow_reuse_address = os.name != "nt"


def wifi_address():
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
        try:
            s.connect(("192.168.1.1", 80))  # sends nothing; finds this computer's address
            return s.getsockname()[0]
        except OSError:
            return None


if __name__ == "__main__":
    create_table()
    url = "http://localhost:%d" % PORT
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        raise SystemExit("Port %d is in use. The website may already be running: %s" % (PORT, url))
    print("Bike Service Shop is running.")
    print("  On this computer:        " + url)
    ip = wifi_address()
    if ip:
        print("  On a phone (same Wi-Fi): http://%s:%d" % (ip, PORT))
    print("Keep this window open. Close it to stop the website.", flush=True)
    if not os.environ.get("NO_BROWSER"):
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
