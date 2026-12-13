#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端测试：发放 -> 查询 -> 登记 -> 台账 -> 导出，全部用标准库。"""
import json, urllib.request, urllib.error

BASE = "http://127.0.0.1:8791"

def req(path, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    r = urllib.request.Request(BASE + path, data=body, method=method,
                               headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())

def main():
    print("=" * 50)
    ok = 0; total = 0
    def check(label, cond):
        nonlocal ok, total
        total += 1
        if cond: ok += 1; print("✅", label)
        else: print("❌", label)

    s, cfg = req("/api/config")
    check("GET /api/config", s == 200 and len(cfg["departments"]) == 9)

    # 发放
    s, d = req("/api/issue", "POST", {"name": "测试员工", "department": "人资"})
    check("发放专属码", s == 200 and d.get("ok") and d["code"].startswith("PP"))
    code = d.get("code", "")
    print("   专属码:", code, "登记链接:", d.get("register_url"))
    check("二维码链接含专属码", code in d.get("register_url", ""))

    # 重复发放应拒绝
    s, d2 = req("/api/issue", "POST", {"name": "测试员工", "department": "人资"})
    check("重复发放被拒绝", s == 409)

    # 登记：错误姓名
    s, d3 = req("/api/register", "POST", {"code": code, "name": "错误姓名"})
    check("姓名不匹配被拒绝", s == 403)

    # 登记：正确
    s, d4 = req("/api/register", "POST", {"code": code, "name": "测试员工",
                "department": "人资", "shop": "测试店铺", "price": "15元",
                "order_image": "order.jpg", "payment_image": "pay.jpg"})
    check("登记成功", s == 200 and d4.get("ok"))

    # 重复登记应拒绝
    s, d5 = req("/api/register", "POST", {"code": code, "name": "测试员工"})
    check("重复登记被拒绝", s == 409)

    # 台账
    s, rec = req("/api/records")
    check("发放台账有记录", s == 200 and any(r["code"] == code for r in rec["records"]))
    s, vau = req("/api/vouchers")
    check("凭证台账有记录", s == 200 and any(v["code"] == code for v in vau["vouchers"]))
    s, st = req("/api/stats")
    check("统计数据正确", s == 200 and st["issued"] >= 1 and st["registered"] >= 1)

    # 导出 CSV
    try:
        with urllib.request.urlopen(BASE + "/api/export/codes", timeout=8) as resp:
            csv = resp.read().decode("utf-8-sig")
        check("CSV 导出含 BOM 与数据", "专属码" in csv and code in csv)
    except Exception as e:
        check("CSV 导出", False)

    # 静态页面
    for page in ["/", "/register", "/ledger", "/qr.js", "/style.css"]:
        try:
            with urllib.request.urlopen(BASE + page, timeout=8) as resp:
                check("页面可访问 " + page, resp.status == 200 and len(resp.read()) > 100)
        except Exception:
            check("页面可访问 " + page, False)

    print("=" * 50)
    print(f"结果: {ok}/{total} 通过")
    if ok != total: raise SystemExit(1)

if __name__ == "__main__":
    main()
