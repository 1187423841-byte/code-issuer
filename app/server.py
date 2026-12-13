#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
专属码发放系统（独立版）
纯 Python 标准库实现，零第三方依赖。
功能：发放专属码 -> 写入发放台账 -> 可选 DING Webhook 通知 -> 员工扫码登记 -> 凭证台账 -> 导出 CSV
"""

import os
import json
import csv
import io
import re
import sys
import sqlite3
import secrets
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, quote, unquote
from datetime import datetime, timedelta
import mimetypes

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")
DB_PATH = os.path.join(DATA_DIR, "issuer.db")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

os.makedirs(DATA_DIR, exist_ok=True)


# ----------------------------- 配置 -----------------------------
DEFAULT_CONFIG = {
    "base_url": "http://127.0.0.1:8791",
    "activity_name": "圣诞宣发帖 · 下午茶兑换",
    "reward_name": "圣诞下午茶（15元）",
    "code_prefix": "PP",
    "code_length": 4,
    "code_valid_days": 7,
    "departments": ["人资", "行政", "人发", "信管", "财务", "法务", "总经办", "爆靓-杭州", "爆靓-直播"],
    "ding_webhook": "",
    "ding_enabled": False,
    "ding_template": (
        "🎄 叮咚～圣诞小惊喜到啦！\n\n"
        "🎉 恭喜你，完成了圣诞活动任务~\n"
        "请接收您的圣诞活动下午茶一份（15元）🎁\n\n"
        "──────────────\n"
        "🔑 您的专属码：{code}\n\n"
        "📱 领取二维码 / 登记入口（点开即可填写）：\n{register_url}\n"
        "（二维码图片随后单独发给你，扫码也能进登记页～）\n\n"
        "📝 登记三步走：\n"
        "① 填姓名、部门、店铺、价格\n"
        "② 上传订单截图、付款截图\n"
        "③ 提交，等下午茶开动\n\n"
        "⏰ 专属码发放一周内有效，请于 {expire_date} 前完成登记～\n"
        "──────────────\n"
        "❄️ 圣诞快乐，好好享受这份下午茶吧！"
    ),
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print("[WARN] config.json 读取失败，使用默认配置:", e)
    return cfg


CONFIG = load_config()


# ----------------------------- 数据库 -----------------------------
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = db()
    c = conn.cursor()
    c.execute("""
    CREATE TABLE IF NOT EXISTS codes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE NOT NULL,
        name TEXT NOT NULL,
        department TEXT NOT NULL,
        created_at TEXT NOT NULL,
        expire_at TEXT NOT NULL,
        notify_status TEXT DEFAULT '未发送',
        remark TEXT DEFAULT ''
    )
    """)
    c.execute("""
    CREATE TABLE IF NOT EXISTS vouchers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT NOT NULL,
        name TEXT NOT NULL,
        department TEXT NOT NULL,
        shop TEXT DEFAULT '',
        price TEXT DEFAULT '',
        order_image TEXT DEFAULT '',
        payment_image TEXT DEFAULT '',
        submitted_at TEXT NOT NULL,
        UNIQUE(code, name)
    )
    """)
    conn.commit()
    conn.close()


init_db()


# ----------------------------- 工具函数 -----------------------------
def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def gen_code(conn):
    prefix = CONFIG.get("code_prefix", "PP")
    length = int(CONFIG.get("code_length", 4))
    alphabet = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # 去掉易混淆 I/O
    while True:
        code = prefix + "".join(secrets.choice(alphabet) for _ in range(length))
        if conn.execute("SELECT 1 FROM codes WHERE code=?", (code,)).fetchone() is None:
            return code


def json_response(handler, data, status=200):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Headers", "Content-Type")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.end_headers()
    handler.wfile.write(body)


def parse_body(handler):
    length = int(handler.headers.get("Content-Length", 0))
    raw = handler.rfile.read(length) if length else b""
    ctype = handler.headers.get("Content-Type", "")
    if "application/json" in ctype:
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}
    # form-urlencoded / multipart 简易解析
    text = raw.decode("utf-8", errors="ignore")
    result = {}
    if "multipart/form-data" in ctype:
        boundary = re.search(r"boundary=(.+)", ctype)
        if boundary:
            bnd = boundary.group(1).strip('"')
            for part in text.split("--" + bnd):
                if "Content-Disposition" in part:
                    m = re.search(r'name="([^"]+)"', part)
                    if m:
                        value = part.split("\r\n\r\n", 1)[-1].rsplit("\r\n", 1)[0]
                        result[m.group(1)] = value.strip()
    else:
        for pair in text.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                result[unquote(k)] = unquote(v)
    return result


def send_ding(code, name, department, register_url, expire_date):
    """可选 DING Webhook 通知（钉钉群机器人 / 自定义机器人）"""
    if not CONFIG.get("ding_enabled") or not CONFIG.get("ding_webhook"):
        return "未启用"
    text = CONFIG["ding_template"].format(
        code=code, name=name, department=department,
        register_url=register_url, expire_date=expire_date,
    )
    payload = json.dumps({"msgtype": "text", "text": {"content": text}}).encode("utf-8")
    req = urllib.request.Request(
        CONFIG["ding_webhook"], data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            return "已发送" if result.get("errcode") == 0 else "失败:%s" % result.get("errmsg")
    except Exception as e:
        return "失败:%s" % e


# ----------------------------- 路由 -----------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("[%s] %s" % (self.command, self.path))

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        # ---- API ----
        if path == "/api/config":
            cfg = {
                "activity_name": CONFIG["activity_name"],
                "reward_name": CONFIG["reward_name"],
                "departments": CONFIG["departments"],
                "code_valid_days": CONFIG["code_valid_days"],
            }
            return json_response(self, cfg)

        if path == "/api/records":
            conn = db()
            rows = conn.execute("SELECT * FROM codes ORDER BY id DESC").fetchall()
            conn.close()
            return json_response(self, {"records": [dict(r) for r in rows]})

        if path == "/api/vouchers":
            conn = db()
            rows = conn.execute("SELECT * FROM vouchers ORDER BY id DESC").fetchall()
            conn.close()
            return json_response(self, {"vouchers": [dict(r) for r in rows]})

        if path in ("/api/export/codes", "/api/export/vouchers"):
            conn = db()
            if path.endswith("codes"):
                rows = conn.execute("SELECT code,name,department,created_at,expire_at,notify_status,remark FROM codes ORDER BY id DESC").fetchall()
                headers = ["专属码", "姓名", "所属部门", "发放时间", "有效期至", "通知状态", "备注"]
                filename = "发放台账"
            else:
                rows = conn.execute("SELECT code,name,department,shop,price,order_image,payment_image,submitted_at FROM vouchers ORDER BY id DESC").fetchall()
                headers = ["专属码", "姓名", "所属部门", "店铺", "价格", "订单截图", "付款截图", "提交时间"]
                filename = "凭证收集汇总台账"
            conn.close()
            out = io.StringIO()
            w = csv.writer(out)
            w.writerow(headers)
            for r in rows:
                w.writerow(list(r))
            data = ("\ufeff" + out.getvalue()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''%s.csv" % quote(filename))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path == "/api/stats":
            conn = db()
            code_count = conn.execute("SELECT COUNT(*) FROM codes").fetchone()[0]
            issued = conn.execute("SELECT COUNT(*) FROM vouchers").fetchone()[0]
            conn.close()
            return json_response(self, {"issued": code_count, "registered": issued})

        # ---- 静态页面 ----
        if path in ("/", "/index.html"):
            return self.serve_file(os.path.join(STATIC_DIR, "index.html"))
        if path in ("/register", "/register.html"):
            return self.serve_file(os.path.join(STATIC_DIR, "register.html"))
        if path in ("/ledger", "/ledger.html"):
            return self.serve_file(os.path.join(STATIC_DIR, "ledger.html"))
        if path == "/qr.js":
            return self.serve_file(os.path.join(STATIC_DIR, "qr.js"))
        if path == "/style.css":
            return self.serve_file(os.path.join(STATIC_DIR, "style.css"))
        if path.startswith("/api/"):
            return json_response(self, {"error": "not found"}, 404)
        return self.serve_file(os.path.join(STATIC_DIR, path.lstrip("/")))

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/issue":
            data = parse_body(self)
            name = (data.get("name") or "").strip()
            department = (data.get("department") or "").strip()
            remark = (data.get("remark") or "").strip()
            if not name or not department:
                return json_response(self, {"ok": False, "error": "姓名和部门必填"}, 400)
            conn = db()
            if conn.execute("SELECT 1 FROM codes WHERE name=? AND department=?", (name, department)).fetchone():
                conn.close()
                return json_response(self, {"ok": False, "error": "该姓名+部门已发放过专属码"}, 409)
            code = gen_code(conn)
            created = datetime.now()
            expire = created + timedelta(days=int(CONFIG["code_valid_days"]))
            created_s = created.strftime("%Y-%m-%d %H:%M:%S")
            expire_s = expire.strftime("%Y-%m-%d")
            # base_url 为本地/默认地址时，按实际请求的 Host 动态生成登记链接，
            # 这样部署到任意公网域名（含反向代理）后二维码自动指向正确地址
            base = CONFIG.get("base_url", "").rstrip("/")
            if not base or base.startswith(("http://127.0.0.1", "http://localhost")):
                host = self.headers.get("Host", "")
                if host:
                    proto = self.headers.get("X-Forwarded-Proto", "http").split(",")[0].strip()
                    base = "%s://%s" % (proto, host)
            register_url = "%s/register?code=%s" % (base, code)
            notify = send_ding(code, name, department, register_url, expire_s)
            conn.execute(
                "INSERT INTO codes(code,name,department,created_at,expire_at,notify_status,remark) VALUES(?,?,?,?,?,?,?)",
                (code, name, department, created_s, expire.strftime("%Y-%m-%d %H:%M:%S"), notify, remark),
            )
            conn.commit()
            conn.close()
            return json_response(self, {
                "ok": True, "code": code, "name": name, "department": department,
                "register_url": register_url, "expire_date": expire_s,
                "notify_status": notify, "created_at": created_s,
            })

        if path == "/api/register":
            data = parse_body(self)
            code = (data.get("code") or "").strip()
            name = (data.get("name") or "").strip()
            department = (data.get("department") or "").strip()
            shop = (data.get("shop") or "").strip()
            price = (data.get("price") or "").strip()
            if not code or not name:
                return json_response(self, {"ok": False, "error": "专属码和姓名必填"}, 400)
            conn = db()
            row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
            if not row:
                conn.close()
                return json_response(self, {"ok": False, "error": "专属码无效"}, 404)
            if datetime.now() > datetime.strptime(row["expire_at"], "%Y-%m-%d %H:%M:%S"):
                conn.close()
                return json_response(self, {"ok": False, "error": "专属码已过期"}, 410)
            if row["name"] != name:
                conn.close()
                return json_response(self, {"ok": False, "error": "姓名与专属码不匹配"}, 403)
            try:
                conn.execute(
                    "INSERT INTO vouchers(code,name,department,shop,price,order_image,payment_image,submitted_at) VALUES(?,?,?,?,?,?,?,?)",
                    (code, name, department, shop, price,
                     data.get("order_image", ""), data.get("payment_image", ""), now_str()),
                )
                conn.commit()
            except sqlite3.IntegrityError:
                conn.close()
                return json_response(self, {"ok": False, "error": "该专属码已登记，请勿重复提交"}, 409)
            conn.close()
            return json_response(self, {"ok": True, "message": "登记成功，请等待下午茶发放"})

        return json_response(self, {"error": "not found"}, 404)

    def serve_file(self, filepath):
        if not os.path.isfile(filepath):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b"404 Not Found")
            return
        ctype = mimetypes.guess_type(filepath)[0] or "application/octet-stream"
        with open(filepath, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith("text/") or "javascript" in ctype else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    port = int(os.environ.get("PORT", 8791))
    host = os.environ.get("HOST", "0.0.0.0")
    print("=" * 56)
    print("  专属码发放系统（独立版）")
    print("  活动：%s" % CONFIG["activity_name"])
    print("  访问地址：http://127.0.0.1:%d" % port)
    print("  发放端：/   登记端：/register   台账：/ledger")
    print("  数据库：%s" % DB_PATH)
    print("=" * 56)
    server = ThreadingHTTPServer((host, port), BaseHTTPRequestHandler)
    server.RequestHandlerClass = Handler
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
        server.shutdown()


if __name__ == "__main__":
    main()
