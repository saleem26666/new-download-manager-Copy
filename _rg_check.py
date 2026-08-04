import sqlite3, os
p = os.path.join(os.path.expanduser("~"), ".idm_clone", "downloads.db")
c = sqlite3.connect(p)
c.row_factory = sqlite3.Row
for r in c.execute(
    """SELECT id,filename,status,downloaded,total_size,url,error_msg,meta,save_path
       FROM downloads
       WHERE url LIKE '%rapidgator%' OR lower(filename)='download'
       ORDER BY id DESC LIMIT 8"""
):
    d = dict(r)
    print("---", d["id"], d["status"], "dl=", d["downloaded"], "total=", d["total_size"])
    print("file:", d["filename"])
    print("path:", d["save_path"])
    print("url:", (d["url"] or "")[:120])
    print("err:", (d["error_msg"] or "")[:150])
    meta = d["meta"] or ""
    print("has_cookie:", "Cookie" in meta, "has_referer:", "Referer" in meta)
    # Check if saved file exists and sniff type
    fp = os.path.join(d["save_path"] or "", d["filename"] or "")
    if os.path.isfile(fp):
        sz = os.path.getsize(fp)
        with open(fp, "rb") as f:
            head = f.read(80)
        print("disk_size:", sz, "head:", head[:60])
    else:
        print("disk: missing")
