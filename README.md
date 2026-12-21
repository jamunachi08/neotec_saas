# Neotec SaaS Hub (`neotec_saas`) v1.3.0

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

ZATCA Phase 1 (QR) and Phase 2 work on every role. The engine is the same as the standalone
**Neotec Fatoora v1.4.4** app (module **SaaS Fatoora**, package `neotec_saas.saas_fatoora`), so install one or the
other on a site, never both: neotec_saas refuses to install where neotec_fatoora is installed, and the reverse.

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

## ZATCA (Fatoora engine v1.4.4, any site)

Three steps: **Fatoora Device** → pick the company (seller data prefills) and complete the national address →
**Connect to ZATCA** with the OTP from fatoora.zatca.gov.sa → submit invoices. The app makes the key, CSR,
compliance CSID, passes the six compliance checks and gets the production CSID by itself.

- **Every invoice**: Sales, POS and self-billed Purchase Invoices are signed on submit (UBL 2.1, XAdES, 9-tag QR,
  PIH/ICV chain). B2B is cleared before submit completes; B2C is reported. Credit/debit notes with original-invoice
  references, advance payment invoices (386) and their deduction, export, third-party, nominal and summary invoices,
  supply dates, discounts and charges with ZATCA reason codes. PDF/A-3 with the XML embedded.
- **Never lose an invoice**: retries (10, 10, 20, 40, then every 60 minutes for 3 days), cleared or reported
  invoices cannot be cancelled, sending can be paused without breaking the chain, a pre-submit **Check ZATCA**
  button and a plain-language reason on every unsynced invoice.
- **Tax setup**: **Create KSA Tax Templates** (Fatoora Settings > Setup or Company > ZATCA) builds 15 sales,
  6 purchase and 9 item tax templates with ZATCA categories and VATEX reasons; Output/Input VAT accounts per company.
- **Data quality**: Saudi national address (building, additional number, district, postal code), customer type
  (VAT business, non-VAT business, individual, foreign) with the right buyer IDs, supplier CR/VAT checks.
- **Self-billing, retention, cashier devices**: self-billed purchase invoices cleared with the supplier as seller;
  retention on sales invoices with an automatic journal entry; several devices per POS profile by cashier.
- **Monitoring**: **ZATCA Monitor** page, hourly health check, daily digest, API log, certificate-expiry alerts.
- **Reports**: KSA VAT Return (boxes 1-16), ZATCA Compliance Audit, ZATCA Error Analysis, ZATCA Missing Invoices,
  ZATCA VAT Reconciliation, Retention Register.
- **Print formats**: Fatoora Tax Invoice (bilingual, QR, default for Sales Invoice), Fatoora Self-Billed Invoice.

In a Shared Pool, Fatoora Settings is read-only for customers (one ZATCA setup per site, managed by the operator);
devices, invoices and logs are separated by company like every other transaction.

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
  `from neotec_saas.saas_ai.client import chat`.
- **Agents** (SaaS AI Agent): Business Copilot, Sales Assistant, VAT & ZATCA Accountant, Purchasing Clerk - each with
  instructions, tools, roles, draft permissions and starter questions; company knowledge in SaaS AI Knowledge.
- **Copilot panel** on every desk screen (Ctrl+Shift+A): answers from live data with the user's own permissions;
  prepares drafts that are saved only when the user clicks Create; every question, tool call and draft is logged
  in SaaS AI Log.
- **Document AI**: scan a supplier invoice (photo or text PDF) into a draft Purchase Invoice, with VAT-number and
  total checks.
- **AI actions** on forms: summarise, product descriptions (EN+AR), customer/supplier emails, next step, payment reminders.
- **AI onboarding**: the signup description becomes starter item groups, items and customer groups.
- **Daily AI brief** by email (opt-in).

## Free days (v1.1.0)

Plan trial days; 'Extra Free Days' offers for new signups; referral programme (bonus days for the newcomer, wallet
credit for the referrer on first payment); back-office Grant Free Days; one self-service trial extension.

## Users, modules and access (v1.2.0)

- **Module catalog** (SaaS App Module): each sellable module switches on ERPNext modules, can depend on others, can need
  a Frappe app (e.g. hrms), is core / included / add-on per plan, has monthly and yearly add-on prices and a free trial.
  Ten modules are seeded (Accounting & VAT core, Sales, Purchasing, Inventory, POS, Projects, Assets, Service,
  Manufacturing, HR & Payroll).
- **Plans**: users included (default 2), price per extra user, optional cap, free view-only users, included modules,
  sell other modules as add-ons, customer picks modules at signup, pick-N plans.
- **Signup**: the customer picks modules (dependencies added automatically, recommendations by business type) and
  extra users, with a live price; everything chosen during the trial is free and billed from the first invoice.
- **Account page**: buy users or modules online (prorated now, then on every renewal), try a module free once, reduce
  users or remove modules at renewal, manage the team without opening the ERP. Paid changes are pushed to the ERP
  right after payment; users waiting for a seat are activated automatically.
- **Access profiles** (SaaS Access Profile): role bundles defined by the provider (16 seeded: Company Administrator,
  Accountant, Cashier, Storekeeper, Auditor view-only, ...), offered only when their module is on, with the limits the
  customer may set (company, branch, warehouse, cost center, territory, POS profile) and segregation-of-duties
  conflicts. Customers can add their own profiles from roles available on their plan.
- **Team members** (SaaS Team Member, My Team page): the customer enters name, email, mobile, language, job title,
  access profiles, limits, access end date (temporary users), login hours and IPs. Each member is synced to a Frappe
  User with exactly those roles, module blocks and User Permissions. Members beyond the seat limit wait and are
  activated when seats are bought. Inactive users are flagged so seats can be freed. Neotec AI can suggest the
  least-privilege profiles from a plain job description (suggestion only). Excel import through Data Import.
- **Back office**: Grant Users / Modules on a subscription; plan, module or profile edits are pushed to customers.

## Changelog

- **1.3.0** ZATCA engine updated to **Neotec Fatoora v1.4.4**: Fatoora Settings, VAT accounts, ready-made KSA tax
  templates, invoice scenarios (export, 386 advances, summary, third party, nominal), self-billing, retention, KSA VAT
  Return, ZATCA Monitor, error/missing/reconciliation reports, pre-submit check, sync reasons, damaged-XML repair.
  The engine moved from module "Fatoora" to **SaaS Fatoora** (`neotec_saas.saas_fatoora`) because neotec_fatoora also
  has a module "Fatoora" and the two broke each other on a shared bench; a patch removes the old module record.
  neotec_saas now refuses to install on a site that has neotec_fatoora. Tenant onboarding gives the placeholder
  device an additional number and never fails company setup because of it.
  Also includes the AI fix: installs next to the neotec_ai app. The built-in AI moved from module "Neotec AI" to
  "SaaS AI" (package `neotec_saas.saas_ai`; DocTypes SaaS AI Agent, SaaS AI Agent Role, SaaS AI Knowledge, SaaS AI
  Log), because "Neotec AI" and "Neotec AI Log" belong to neotec_ai and made install fail with
  `No module named 'neotec_ai.neotec_ai.doctype.neotec_ai_knowledge'`. Sites already on 1.1.0-1.2.1 keep their
  agents, knowledge and logs: a pre-sync patch renames the tables in place.
- **1.2.1** /saas and /signup no longer show a lasting 404 after a site is switched to Control Plane: switching role clears Frappe's website cache (and seeds the module catalog and access profiles), and on other roles these pages redirect home instead of returning 404.
- **1.2.0** Users, modules and access (see above): module catalog, seat purchases, access profiles, team members.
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
