# Neotec SaaS Hub (`neotec_saas`) v1.0.0

Self-service SaaS for ERPNext in KSA/GCC. A customer signs up on the web, verifies their email,
names a company, pays (card / mada / Apple Pay / STC Pay through Moyasar, Tap, PayTabs or HyperPay,
from a wallet, or by bank transfer) and gets a working ERPNext with Saudi VAT and ZATCA defaults.

One app, four roles (set in **SaaS Settings → Platform Role**):

| Role | Where | What it does |
|---|---|---|
| Control Plane | your sales site (e.g. cloud.neotec.ai) | plans, signup, billing, wallet, gateways, provisioning, dunning |
| Dedicated Tenant | one site per customer | plan limits, suspension, read-only, SSO, usage reporting |
| Shared Pool | one site, many customer companies | all of the above + row-level tenant isolation |
| Standalone | any ERPNext site | ZATCA (Fatoora) only |

ZATCA Phase 1 (QR) and Phase 2 (CSR, compliance CSID, 6 automatic compliance checks, production CSID,
UBL 2.1, XAdES signing, PIH/ICV chain, clearance for B2B, reporting for B2C, retries) work on every role.

## Install

```bash
bench get-app https://github.com/jamunachi08/neotec_saas
bench --site <site> install-app neotec_saas
```

On Frappe Cloud, add the repo to the bench group and every customer site created from that group gets it.
Requires ERPNext v15 or v16.

## Quick start (control plane)

1. SaaS Settings → Platform Role = **Control Plane**; fill brand, portal URL, seller VAT/CR, root domain.
   Starter / Business / Enterprise plans and a Bank Transfer method are seeded.
2. Frappe Cloud tab: API key/secret, team, bench group (with `erpnext` + `neotec_saas`), cluster, site plan.
3. Add payment gateways (SaaS Payment Gateway). Use test mode first.
4. Optional shared hosting: create a pool site, set its role to **Shared Pool**, click *Generate Shared Secret*,
   then add a **SaaS Pool Site** on the control plane with that URL + secret.
5. Share `/saas` (pricing) or `/signup`. Customers manage everything at `/cloud`.

## ZATCA in three steps (any site)

1. Fatoora Device → pick company (seller data prefills), complete the address, choose environment.
2. Click **Connect to ZATCA**, paste the OTP from fatoora.zatca.gov.sa.
3. Submit invoices. B2B is cleared before submit completes; B2C is reported in the background.

Print format: **Fatoora Tax Invoice** (bilingual, QR).

## Development

```bash
python dev/gen_doctypes.py   # regenerate DocType JSON from dev/doctype_specs.py
python verify_tree.py        # structural guard (run before each commit)
```

## Languages and direction (v1.0.1)

- **Desk screens and messages** are translated to Arabic (`translations/ar.csv` for v15, `locale/ar.po` for the gettext loader).
  Users whose language is Arabic get the desk in RTL automatically.
- **Portal** (`/saas`, `/signup`, `/cloud`, `/cloudpay`): EN/عربي toggle, RTL/LTR set before first paint, choice saved
  in a cookie, sent as `Accept-Language` (server errors come back in that language) and saved to the customer and
  their ERP user.
- **Emails** follow the recipient's language: subject translated for them, their language first, correct direction.
- **Print formats** follow the invoice print language (Arabic = RTL, Arabic labels first). Numbers, VAT numbers,
  invoice numbers and dates stay left-to-right inside Arabic text.

Adding strings: wrap them in `_()` / `__()`, add the Arabic line to `dev/ar.tsv`, run `python dev/build_translations.py`
(it fails on any untranslated string or broken `{0}` placeholder). `verify_tree.py` runs it too.

## Changelog

- **1.0.1** Full Arabic translation (558 strings), RTL/LTR across portal, emails and print formats, language persistence.
- **1.0.0** Initial release.
