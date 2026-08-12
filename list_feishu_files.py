#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Refresh Feishu user token, then list drive files."""
import json, os, sys, time, urllib.request

BASE = "C:/Programs/PersonalAssistant/hermes/hermes-agent"
sys.path.insert(0, os.path.join(BASE, "tools"))

from feishu_oauth_helper import _refresh, _save  # noqa: E402

TOKEN_FILE = "C:/Programs/PersonalAssistant/feishu_user_token.json"
APP_ID = os.environ["FEISHU_APP_ID"]
APP_SECRET = os.environ["FEISHU_APP_SECRET"]
DOMAIN = os.environ.get("FEISHU_DOMAIN", "feishu")

with open(TOKEN_FILE, "r", encoding="utf-8") as f:
    data = json.load(f)

rt = data.get("refresh_token", "")
print("refresh_token available:", bool(rt))

try:
    payload = _refresh(rt, APP_ID, APP_SECRET, DOMAIN)
except Exception as exc:
    print("REFRESH FAILED:", exc)
    sys.exit(1)

print("refresh code:", payload.get("code"), "msg:", payload.get("msg"))
if payload.get("code") not in (0, None):
    sys.exit(1)

# merge identity fields (refresh response omits them)
merged = dict(data)
merged.update({k: v for k, v in payload.items() if v})
merged.setdefault("open_id", data.get("open_id"))
merged.setdefault("user_id", data.get("user_id"))
merged.setdefault("union_id", data.get("union_id"))
_save(TOKEN_FILE, merged)

token = merged["user_access_token"]

def api(url):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))

# 1) root folder (我的空间) listing
print("\n===== 根目录/我的空间 =====")
r = api("https://open.feishu.cn/open-apis/drive/v1/files?page_size=50")
print("code:", r.get("code"), "msg:", r.get("msg"))
files = (r.get("data") or {}).get("files") or []
print("files:", len(files), "has_more:", (r.get("data") or {}).get("has_more"))
for x in files:
    print(" -", x.get("type"), "|", x.get("name"), "|", x.get("token"), "|", x.get("modified_time"))

# 2) search drive for files created/uploaded (search API)
print("\n===== drive search =====")
try:
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/drive/v1/files/search",
        data=json.dumps({"page_size": 50}).encode("utf-8"),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        sr = json.loads(resp.read().decode("utf-8"))
    print("code:", sr.get("code"), "msg:", sr.get("msg"))
    sf = (sr.get("data") or {}).get("files") or []
    print("files:", len(sf))
    for x in sf:
        print(" -", x.get("type"), "|", x.get("name"), "|", x.get("token"))
except Exception as exc:
    print("search failed:", exc)
