# Neotec SaaS Hub (`neotec_saas`) v1.1.0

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

## Website, theme and offers (v1.0.2)

- **SaaS Website** (single): colours, font, logo, favicon, corner roundness, announcement bar, hero text and image,
  feature cards, steps, FAQ, header/footer links, SEO text, custom CSS and extra head HTML - all in English and Arabic.
  Brand colour and logo can also be pushed to every customer ERP and used in emails.
- **SaaS Offer**: automatic promotions (percentage, amount or free months) by plan, billing cycle, dates and
  redemption cap. The best offer is applied automatically, a coupon can stack on top, plan cards show a badge and the
  struck-through price, and offers can feature in the announcement bar.

## Neotec AI (v1.1.0)

- **Gateway on the control plane**: tenants call it signed with their secret; it holds the provider key (Gemini,
  OpenAI, Anthropic's OpenAI-compatible endpoint, OpenRouter, or your own NeotecAI/vLLM server) and meters credits
  per plan (monthly allowance + purchased packs). Other Neotec apps on a site use the same layer:
  `from neotec_saas.neotec_ai.client import chat`.
- **Agents** (Neotec AI Agent): Business Copilot, Sales Assistant, VAT & ZATCA Accountant, Purchasing Clerk - each with
  instructions, tools, roles, draft permissions and starter questions; company knowledge in Neotec AI Knowledge.
- **Copilot panel** on every desk screen (Ctrl+Shift+A): answers from live data with the user's own permissions;
  prepares drafts that are saved only when the user clicks Create; every question, tool call and draft is logged
  in Neotec AI Log.
- **Document AI**: scan a supplier invoice (photo or text PDF) into a draft Purchase Invoice, with VAT-number and
  total checks.
- **AI actions** on forms: summarise, product descriptions (EN+AR), customer/supplier emails, next step, payment reminders.
- **AI onboarding**: the signup description becomes starter item groups, items and customer groups.
- **Daily AI brief** by email (opt-in).

## Free days (v1.1.0)

Plan trial days; 'Extra Free Days' offers for new signups; referral programme (bonus days for the newcomer, wallet
credit for the referrer on first payment); back-office Grant Free Days; one self-service trial extension.

## Changelog

- **1.1.0** Neotec AI layer and free-days features (see above); landing page AI section; account page AI credits,
  trial extension and referral link.
- **1.0.3** Security/billing fixes from the v1.0.2 review: plan changes only in good standing and no free upgrades;
  payments booked once under locking reads, overpayments to wallet; activation only when no other invoice is open;
  password applied only on OTP verification; shared-pool ownership read from the database on every save, tenant
  value forced server-side, company checked by stored value, users can't change their tenant; pools never reuse an
  existing company or another user; customer-managed settings locked; claim Administrator-only; shared secret moved
  to site_config; Frappe Cloud deactivation on suspension; daily plan re-assert and over-limit flag; signatures bound
  to the endpoint; ZATCA retry back-off covering 72 hours plus unsent-invoice alerts; more record types isolated;
  regression tests (`neotec_saas/tests/test_review_fixes.py`).
- **1.0.2** Editable website + colour theme (portal, emails, customer ERPs), automatic offers, payment methods and
  ERPNext modules per plan, hosting note per plan, Arabic legal name (signup, company, ZATCA XML), business type,
  Saudi units with ZATCA unit codes, PDF/A-3 with embedded XML, ZATCA Compliance Audit report, CR expiry reminders,
  daily usage log with documents-per-month.
- **1.0.1** Full Arabic translation (558 strings), RTL/LTR across portal, emails and print formats, language persistence.
- **1.0.0** Initial release.
