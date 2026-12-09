/* Neotec SaaS Hub portal helpers: API, i18n (EN/AR + RTL), toast, modal */
(function () {
	const T = {
		en: {
			lang_switch: "العربية", login: "Log in", start_trial: "Start free trial", logout: "Log out", my_account: "My account",
			monthly: "Monthly", yearly: "Yearly", save2: "2 months free", per_month: "/ month", per_year: "/ year",
			excl_vat: "excl. 15% VAT", incl_vat: "incl. 15% VAT", choose: "Choose", free: "Free", users: "users", companies: "companies", storage: "GB",
			s1: "Create account", s2: "Verify email", s3: "Your company", s4: "Ready",
			full_name: "Full name", email: "Work email", mobile: "Mobile", password: "Password", pw_hint: "At least 8 characters",
			agree: "I agree to the terms and privacy policy", continue: "Continue", have_account: "Already have an account?",
			otp_title: "Check your email", otp_sent: "We sent a 6-digit code to", verify: "Verify", resend: "Resend code", resent: "A new code was sent",
			company_name: "Company name", company_name_ar: "Company name (Arabic)", business_type: "Business type",
			describe: "Describe your business (optional)", describe_ph: "e.g. Coffee shop with 2 branches in Riyadh selling coffee, pastries and beans",
			describe_hint: "Neotec AI uses this to prepare your first item groups and items. You can change everything later.",
			trial_days_msg: "Your free trial: {0} days. No card needed.", extend_trial: "Extend trial", extended: "Trial extended",
			ai_credits: "AI credits", buy_ai: "Buy AI credits", ai_left: "left this month", refer: "Invite a business",
			refer_s: "They get {0} extra free days; you get {1} in your wallet when they subscribe.", copy: "Copy link", copied: "Copied",
			referred: "Businesses joined with your link", packs: "Packs", subdomain: "Your ERP address", available: "Available", checking: "Checking…",
			vat: "VAT number (optional)", vat_hint: "15 digits, starts and ends with 3 – used for ZATCA", cr: "CR number (optional)", city: "City",
			plan: "Plan", cycle: "Billing", hosting: "Hosting", dedicated: "Dedicated database", dedicated_s: "Your own isolated database & site",
			shared: "Shared (economical)", shared_s: "Isolated company in a shared database", coupon: "Coupon (optional)",
			create: "Create my ERP", trial_note: "No card needed for the trial.", setting_up: "Setting up your ERP",
			setting_up_s: "This usually takes 2–6 minutes. You can close this page – we will email you.",
			open_erp: "Open my ERP", go_account: "Go to my account", pay_title: "Complete payment", pay_with: "Pay with",
			wallet: "Wallet", wallet_bal: "Wallet balance", topup: "Top up", amount: "Amount", pay: "Pay", pay_now: "Pay now",
			companies_h: "My companies", invoices: "Invoices", wallet_h: "Wallet", profile: "Profile", status: "Status",
			date: "Date", due: "Due", total: "Total", view: "View", change_plan: "Change plan", auto_renew: "Auto-renew",
			on: "On", off: "Off", trial_ends: "Trial ends", renews: "Renews", plan_l: "Plan", new_company: "Add company",
			save: "Save", saved: "Saved", bank_title: "Bank transfer details", bank_note: "Use the payment number as the transfer reference. Your ERP is activated once we confirm receipt.",
			paid_ok: "Payment received – thank you!", paid_pending: "Payment is being confirmed…", paid_fail: "Payment was not completed.",
			failed_setup: "Setup hit a problem. Our team has been notified.", close: "Close", upgrade_note: "Upgrades apply now (prorated). Downgrades apply at renewal.",
			type: "Type", balance: "Balance", remarks: "Remarks", nothing: "Nothing here yet.",
			modules: "Modules", modules_s: "Pick what you need. You can add more any time.", included: "Included", core: "Always included", not_in_plan: "Not in this plan", pick_n: "Pick up to {0} modules", users_l: "Users", users_inc: "{0} users included", extra_users: "Extra users", per_user: "per user", summary: "Your price", plan_price: "Plan", addons_l: "Users & add-ons", before_vat: "Before VAT", trial_free_addons: "Free during your trial", recommended: "Recommended", view_only_free: "Plus {0} view-only users free", buy_users: "Buy users", reduce_users: "Reduce users", seats_used: "{0} of {1} users in use", at_renewal: "at renewal", add_module: "Add", try_free: "Try free", remove: "Remove", removing: "Removed at renewal", trial_until: "Trial until", keep_it: "Keep it", prorated: "Charged now for the remaining {0} days, then with each renewal.", billed_later: "Free now during your trial; billed from your first invoice.", activated: "Done – active in your ERP now", team: "Team", add_user: "Add user", manage_team: "Manage users", first_name: "First name", last_name: "Last name", job_title: "Job title", language: "Language", access_profiles: "Choose at least one access", disable: "Disable", enable: "Enable", user_saved_wait: "Saved. All users are in use – buy more users and this user is activated automatically.", user_added: "User added – they will get an email to set a password.", more_in_erp: "Branch, warehouse and login-hour limits: My Team inside your ERP.", qty: "How many?", reduce_note: "Takes effect at your next renewal. Disable users first if you have more active users than the new total.",
		},
		ar: {
			lang_switch: "English", login: "تسجيل الدخول", start_trial: "ابدأ التجربة المجانية", logout: "تسجيل الخروج", my_account: "حسابي",
			monthly: "شهري", yearly: "سنوي", save2: "شهران مجاناً", per_month: "/ شهرياً", per_year: "/ سنوياً",
			excl_vat: "غير شامل ضريبة 15%", incl_vat: "شامل ضريبة 15%", choose: "اختر", free: "مجاني", users: "مستخدمين", companies: "شركات", storage: "جيجابايت",
			s1: "إنشاء الحساب", s2: "تأكيد البريد", s3: "بيانات الشركة", s4: "جاهز",
			full_name: "الاسم الكامل", email: "البريد الإلكتروني", mobile: "رقم الجوال", password: "كلمة المرور", pw_hint: "8 أحرف على الأقل",
			agree: "أوافق على الشروط وسياسة الخصوصية", continue: "متابعة", have_account: "لديك حساب؟",
			otp_title: "تحقق من بريدك", otp_sent: "أرسلنا رمزاً من 6 أرقام إلى", verify: "تحقق", resend: "إعادة الإرسال", resent: "تم إرسال رمز جديد",
			company_name: "اسم الشركة", company_name_ar: "اسم الشركة بالعربية", business_type: "نوع النشاط",
			describe: "صف نشاطك (اختياري)", describe_ph: "مثال: مقهى بفرعين في الرياض يبيع القهوة والمعجنات والبن",
			describe_hint: "يستخدم Neotec AI هذا الوصف لتجهيز أول مجموعات وأصناف لك، ويمكنك تعديل كل شيء لاحقاً.",
			trial_days_msg: "تجربتك المجانية: {0} يوماً. دون الحاجة لبطاقة.", extend_trial: "تمديد التجربة", extended: "تم تمديد التجربة",
			ai_credits: "رصيد الذكاء الاصطناعي", buy_ai: "شراء رصيد ذكاء اصطناعي", ai_left: "متبقٍ هذا الشهر", refer: "ادعُ منشأة",
			refer_s: "يحصلون على {0} يوماً مجانية إضافية، وتحصل على {1} في محفظتك عند اشتراكهم.", copy: "نسخ الرابط", copied: "تم النسخ",
			referred: "منشآت انضمت عبر رابطك", packs: "حزم", subdomain: "عنوان نظامك", available: "متاح", checking: "جارٍ التحقق…",
			vat: "الرقم الضريبي (اختياري)", vat_hint: "15 رقماً يبدأ وينتهي بالرقم 3 – للربط مع هيئة الزكاة", cr: "السجل التجاري (اختياري)", city: "المدينة",
			plan: "الباقة", cycle: "الفوترة", hosting: "الاستضافة", dedicated: "قاعدة بيانات مستقلة", dedicated_s: "موقع وقاعدة بيانات خاصة بك",
			shared: "مشتركة (اقتصادية)", shared_s: "شركة معزولة داخل قاعدة بيانات مشتركة", coupon: "كود الخصم (اختياري)",
			create: "أنشئ نظامي", trial_note: "لا حاجة لبطاقة خلال التجربة.", setting_up: "جارٍ تجهيز نظامك",
			setting_up_s: "يستغرق عادةً من 2 إلى 6 دقائق. يمكنك إغلاق الصفحة وسنرسل لك بريداً.",
			open_erp: "افتح نظامي", go_account: "اذهب إلى حسابي", pay_title: "إتمام الدفع", pay_with: "الدفع عبر",
			wallet: "المحفظة", wallet_bal: "رصيد المحفظة", topup: "شحن", amount: "المبلغ", pay: "ادفع", pay_now: "ادفع الآن",
			companies_h: "شركاتي", invoices: "الفواتير", wallet_h: "المحفظة", profile: "الملف الشخصي", status: "الحالة",
			date: "التاريخ", due: "الاستحقاق", total: "الإجمالي", view: "عرض", change_plan: "تغيير الباقة", auto_renew: "التجديد التلقائي",
			on: "مفعل", off: "متوقف", trial_ends: "تنتهي التجربة", renews: "يتجدد", plan_l: "الباقة", new_company: "إضافة شركة",
			save: "حفظ", saved: "تم الحفظ", bank_title: "بيانات التحويل البنكي", bank_note: "استخدم رقم الدفعة كمرجع للتحويل. يتم التفعيل بعد تأكيد الاستلام.",
			paid_ok: "تم استلام الدفعة – شكراً لك!", paid_pending: "جارٍ تأكيد الدفعة…", paid_fail: "لم تكتمل عملية الدفع.",
			failed_setup: "حدثت مشكلة أثناء التجهيز وتم إبلاغ فريقنا.", close: "إغلاق", upgrade_note: "الترقية فورية (بالتناسب) والتخفيض عند التجديد.",
			type: "النوع", balance: "الرصيد", remarks: "ملاحظات", nothing: "لا يوجد شيء بعد.",
			modules: "الوحدات", modules_s: "اختر ما تحتاجه، ويمكنك إضافة المزيد في أي وقت.", included: "مشمولة", core: "مشمولة دائماً", not_in_plan: "غير متاحة في هذه الباقة", pick_n: "اختر حتى {0} وحدات", users_l: "المستخدمون", users_inc: "{0} مستخدمين مشمولين", extra_users: "مستخدمون إضافيون", per_user: "لكل مستخدم", summary: "سعرك", plan_price: "الباقة", addons_l: "المستخدمون والإضافات", before_vat: "قبل الضريبة", trial_free_addons: "مجاناً خلال فترة التجربة", recommended: "مقترحة", view_only_free: "إضافة إلى {0} مستخدمين للعرض فقط مجاناً", buy_users: "شراء مستخدمين", reduce_users: "تقليل المستخدمين", seats_used: "{0} من {1} مستخدمين مستخدَمة", at_renewal: "عند التجديد", add_module: "إضافة", try_free: "جرّب مجاناً", remove: "إزالة", removing: "تُزال عند التجديد", trial_until: "تجربة حتى", keep_it: "الاحتفاظ بها", prorated: "يُحتسب الآن عن الأيام المتبقية ({0} يوماً) ثم مع كل تجديد.", billed_later: "مجاناً الآن خلال التجربة، ويُحتسب من أول فاتورة.", activated: "تم – مفعّل الآن في نظامك", team: "الفريق", add_user: "إضافة مستخدم", manage_team: "إدارة المستخدمين", first_name: "الاسم الأول", last_name: "اسم العائلة", job_title: "المسمى الوظيفي", language: "اللغة", access_profiles: "اختر صلاحية واحدة على الأقل", disable: "تعطيل", enable: "تفعيل", user_saved_wait: "تم الحفظ. جميع المستخدمين مستخدَمون – اشترِ مستخدمين إضافيين وسيُفعَّل هذا المستخدم تلقائياً.", user_added: "تمت إضافة المستخدم – سيصله بريد لتعيين كلمة المرور.", more_in_erp: "تقييد الفرع والمستودع وساعات الدخول: من صفحة فريقي داخل النظام.", qty: "العدد", reduce_note: "يسري عند التجديد القادم. عطّل بعض المستخدمين أولاً إذا كان عدد النشطين أكبر من الإجمالي الجديد.",
		},
	};

	const NS = (window.NS = window.NS || {});
	NS.lang = (() => {
		try { return localStorage.getItem("ns_lang") || (document.documentElement.lang === "ar" ? "ar" : "en"); } catch (e) { return "en"; }
	})();
	NS.t = (k) => (T[NS.lang] && T[NS.lang][k]) || T.en[k] || k;
	NS.applyLang = () => {
		document.documentElement.lang = NS.lang;
		document.documentElement.dir = NS.lang === "ar" ? "rtl" : "ltr";
		document.querySelectorAll("[data-i18n]").forEach((el) => (el.textContent = NS.t(el.dataset.i18n)));
		document.querySelectorAll("[data-i18n-ph]").forEach((el) => (el.placeholder = NS.t(el.dataset.i18nPh)));
		document.querySelectorAll("[data-en]").forEach((el) => {
			const v = el.dataset[NS.lang] || el.dataset.en;
			if (v) el.textContent = v;
		});
		document.dispatchEvent(new CustomEvent("ns:lang"));
	};
	NS.setCookie = () => { document.cookie = `preferred_language=${NS.lang};path=/;max-age=31536000;SameSite=Lax`; };
	NS.toggleLang = () => {
		NS.lang = NS.lang === "ar" ? "en" : "ar";
		try { localStorage.setItem("ns_lang", NS.lang); } catch (e) {}
		NS.setCookie();
		NS.applyLang();
		// logged-in customers: remember the choice for emails and the ERP itself
		if ((document.querySelector('meta[name="ns-csrf"]') || {}).content)
			NS.api("neotec_saas.saas_hub.api.account.update_profile", { language: NS.lang }).catch(() => {});
	};

	const csrf = () => (document.querySelector('meta[name="ns-csrf"]') || {}).content || (window.frappe && frappe.csrf_token) || "";
	const errText = (d) => {
		try {
			if (d._server_messages) {
				return JSON.parse(d._server_messages).map((m) => { try { return JSON.parse(m).message; } catch (e) { return m; } })
					.join(" ").replace(/<[^>]+>/g, "");
			}
		} catch (e) {}
		if (d.exception) return String(d.exception).split(":").slice(1).join(":").trim() || d.exception;
		return d.message || "Something went wrong";
	};
	NS.api = async (method, args = {}, http = "POST") => {
		let url = `/api/method/${method}`;
		const opt = { method: http, credentials: "same-origin", headers: { Accept: "application/json", "Accept-Language": NS.lang, "X-Frappe-CSRF-Token": csrf() } };
		if (http === "GET") url += "?" + new URLSearchParams(args).toString();
		else { opt.headers["Content-Type"] = "application/json"; opt.body = JSON.stringify(args); }
		const r = await fetch(url, opt);
		const d = await r.json().catch(() => ({}));
		if (!r.ok) throw new Error(errText(d));
		return d.message;
	};
	NS.money = (v, cur = "SAR") =>
		`${Number(v || 0).toLocaleString(NS.lang === "ar" ? "ar-SA-u-nu-latn" : "en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${cur === "SAR" ? (NS.lang === "ar" ? "ر.س" : "SAR") : cur}`;
	NS.esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
	NS.toast = (msg, ms = 3500) => {
		let el = document.querySelector(".ns-toast");
		if (!el) { el = document.createElement("div"); el.className = "ns-toast"; document.body.appendChild(el); }
		el.textContent = msg; el.classList.add("on");
		clearTimeout(el._t); el._t = setTimeout(() => el.classList.remove("on"), ms);
	};
	NS.modal = (html) => {
		let bg = document.querySelector(".ns-modal-bg");
		if (!bg) {
			bg = document.createElement("div"); bg.className = "ns-modal-bg";
			bg.addEventListener("click", (e) => e.target === bg && NS.closeModal());
			document.body.appendChild(bg);
		}
		bg.innerHTML = `<div class="ns-modal">${html}</div>`;
		bg.classList.add("on");
		return bg.querySelector(".ns-modal");
	};
	NS.closeModal = () => { const bg = document.querySelector(".ns-modal-bg"); if (bg) bg.classList.remove("on"); };
	NS.showErr = (el, e) => { if (!el) return NS.toast(e.message || e); el.textContent = e.message || e; el.style.display = "block"; };
	NS.hideErr = (el) => el && (el.style.display = "none");
	NS.busy = (btn, on) => { if (!btn) return; btn.disabled = on; if (on) { btn._t = btn.innerHTML; btn.innerHTML = "…"; } else if (btn._t) btn.innerHTML = btn._t; };

	document.addEventListener("DOMContentLoaded", () => {
		document.querySelectorAll("[data-lang-toggle]").forEach((b) => b.addEventListener("click", NS.toggleLang));
		NS.setCookie();
		NS.applyLang();
	});
})();
