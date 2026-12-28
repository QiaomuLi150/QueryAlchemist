"""Summarise the network audit logs ($NET_AUDIT_DIR/*.jsonl): every connect and lookup made by any Python process of a run. usage: analyze_net.py DIR OUT.json"""
import collections, glob, json, sys
ev = []
for f in glob.glob(sys.argv[1] + "/*.jsonl"):
    for l in open(f):
        try: ev.append(json.loads(l))
        except Exception: pass
unix = [e for e in ev if e["kind"] == "connect" and e.get("family") == "unix"]
inet = [e for e in ev if e["kind"] == "connect" and e.get("family", "").startswith("inet")]
look = [e for e in ev if e["kind"] == "lookup"]
loop = lambda h: h in ("127.0.0.1", "::1", "localhost") or h.startswith("127.")
ports = collections.Counter((e["host"], e["port"]) for e in inet)
model_ports = {8006, 8011, 8001, 8002}
out = {"processes_logged": len({e["pid"] for e in ev}), "events": len(ev), "unix_socket_connects": len(unix), "inet_connects": len(inet),
       "inet_connects_to_non_loopback_hosts": [{"host": h, "port": p, "n": n} for (h, p), n in ports.items() if not loop(h)],
       "inet_connects_to_known_model_or_embedding_ports(8006,8011,8001,8002)": [{"host": h, "port": p, "n": n} for (h, p), n in ports.items() if p in model_ports],
       "loopback_ports_contacted": len({p for (h, p) in ports if loop(h)}), "name_lookups": dict(collections.Counter(e["host"] for e in look)),
       "interpreters": dict(collections.Counter(e["argv0"] for e in ev))}
json.dump(out, open(sys.argv[2], "w"), indent=1)
print(json.dumps(out, indent=1)[:1800])
