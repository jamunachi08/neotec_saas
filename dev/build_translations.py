"""Build translations/ar.csv + locale/main.pot + locale/ar.po from dev/ar.tsv.
Fails if any extracted string is untranslated (codes/brands are allowed to stay as-is)."""
import csv, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE); APP = os.path.join(ROOT, "neotec_saas")
subprocess.run([sys.executable, os.path.join(HERE, "extract_strings.py")], check=True, stdout=subprocess.DEVNULL)
strings = json.load(open(os.path.join(HERE, "strings.json"), encoding="utf-8"))
ar = {}
for line in open(os.path.join(HERE, "ar.tsv"), encoding="utf-8"):
    if line.strip():
        en, tr = line.rstrip("\n").split("\t")
        ar[en] = tr
KEEP = {"AA", "ABL", "ADR", "CG", "DL", "FC", "IN", "PC", "SH", "TAC", "CRN", "CSR", "GCC", "HyperPay", "ICV", "IQA", "MLS", "MOM", "Moyasar", "NAT", "OTH", "PAS", "PayTabs", "SAG", "TIN", "Tap", "UUID", "http", "https", "Frappe Cloud", "Frappe Cloud API", "Almarai", "Cairo", "Tajawal", "IBM Plex Sans Arabic", "Noto Kufi Arabic"}
missing = [s for s in strings if s not in ar and s not in KEEP]
if missing:
    print("UNTRANSLATED:"); print("\n".join(missing)); sys.exit(1)
import re
for en, tr in ar.items():  # placeholders must survive translation
    if sorted(re.findall(r"\{\d\}", en)) != sorted(re.findall(r"\{\d\}", tr)):
        print("PLACEHOLDER MISMATCH:", en); sys.exit(1)
os.makedirs(os.path.join(APP, "translations"), exist_ok=True)
with open(os.path.join(APP, "translations", "ar.csv"), "w", encoding="utf-8", newline="") as fh:
    w = csv.writer(fh, quoting=csv.QUOTE_ALL)
    for en in sorted(ar):
        w.writerow([en, ar[en], ""])
def q(s): return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
head = 'msgid ""\nmsgstr ""\n"Project-Id-Version: neotec_saas 1.3.0\\n"\n"Content-Type: text/plain; charset=UTF-8\\n"\n"Content-Transfer-Encoding: 8bit\\n"\n'
os.makedirs(os.path.join(APP, "locale"), exist_ok=True)
with open(os.path.join(APP, "locale", "main.pot"), "w", encoding="utf-8") as fh:
    fh.write(head + "\n" + "".join(f"msgid {q(s)}\nmsgstr \"\"\n\n" for s in sorted(ar)))
with open(os.path.join(APP, "locale", "ar.po"), "w", encoding="utf-8") as fh:
    fh.write(head + '"Language: ar\\n"\n"Plural-Forms: nplurals=6; plural=(n==0 ? 0 : n==1 ? 1 : n==2 ? 2 : n%100>=3 && n%100<=10 ? 3 : n%100>=11 ? 4 : 5);\\n"\n\n')
    fh.write("".join(f"msgid {q(s)}\nmsgstr {q(ar[s])}\n\n" for s in sorted(ar)))
print(f"OK: {len(ar)} Arabic translations, {len(strings)} strings extracted, {len([s for s in strings if s in KEEP])} kept as codes")
