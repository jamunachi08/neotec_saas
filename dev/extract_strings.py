"""Collect every translatable string in the app -> dev/strings.json (sorted, unique)."""
import json, os, re
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, "neotec_saas")
out = set()
py_re = re.compile(r'(?<![A-Za-z_])_\(\s*(["\'])((?:\\.|(?!\1).)*?)\1\s*[,)]', re.S)
js_re = re.compile(r'__\(\s*(["\'`])((?:\\.|(?!\1).)*?)\1\s*[,)]', re.S)
for dp, _d, fns in os.walk(APP):
    for fn in fns:
        p = os.path.join(dp, fn)
        if fn.endswith(".py") or (fn.endswith(".html") and "emails" in dp):
            for m in py_re.finditer(open(p, encoding="utf-8").read()):
                out.add(m.group(2))
        if fn.endswith(".js"):
            for m in js_re.finditer(open(p, encoding="utf-8").read()):
                out.add(m.group(2))
        if fn.endswith(".json"):
            d = json.load(open(p, encoding="utf-8"))
            if d.get("doctype") == "DocType":
                out.add(d["name"])
                for f in d["fields"]:
                    for k in ("label", "description"):
                        if f.get(k): out.add(f[k])
                    if f["fieldtype"] == "Select" and f.get("options"):
                        out.update(o for o in f["options"].split("\n") if o.strip())
            elif d.get("doctype") == "Workspace":
                out.add(d["label"])
                for l in d["links"]: out.add(l["label"])
            elif d.get("doctype") == "Page":
                out.add(d["title"])
            elif d.get("doctype") == "Print Format":
                out.add(d["name"])
# install.py custom field labels / options
src = open(os.path.join(APP, "install.py"), encoding="utf-8").read()
out.update(re.findall(r'"label": "([^"]+)"', src))
for o in re.findall(r'"options": "([^"]*\\n[^"]*)"', src):
    out.update(x for x in o.split("\\n") if x.strip())
out.update(["SaaS Admin", "SaaS Customer", "Fatoora Manager", "Tenant Admin", "Cash", "Credit", "Bank Transfer", "Bank Card", "Not Defined"])
out = sorted(s for s in out if s.strip() and not s.startswith("VATEX") and not re.fullmatch(r"[\d\s]+|https?://.*|en|ar|PCE", s))
json.dump(out, open(os.path.join(ROOT, "dev", "strings.json"), "w"), ensure_ascii=False, indent=0)
print(len(out))
