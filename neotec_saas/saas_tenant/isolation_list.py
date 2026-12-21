"""Static lists used by hooks.py (no frappe import here)."""

# Masters without a Company link that must be separated between tenants in a
# shared-database pool. Transactions are separated by User Permission on Company.
GUARDED_DOCTYPES = [
	"Customer",
	"Supplier",
	"Item",
	"Item Group",
	"Item Price",
	"Price List",
	"Brand",
	"Customer Group",
	"Supplier Group",
	"Territory",
	"Sales Person",
	"Contact",
	"Address",
	"Lead",
	"Opportunity",
	"Project",
	"Task",
	"Terms and Conditions",
	"Payment Terms Template",
	"UOM",
	"Note",
	"ToDo",
	"Event",
	"File",
	"Report",
	"Dashboard Chart",
	"Number Card",
	"Kanban Board",
	"Email Template",
	"Letter Head",
	"User",
	"SaaS Team Member",
	"SaaS Access Profile",
]

PROTECTED_SINGLES = [
	"System Settings",
	"Accounts Settings",
	"Stock Settings",
	"Selling Settings",
	"Buying Settings",
	"Global Defaults",
	"Print Settings",
	"Website Settings",
	"Manufacturing Settings",
	"SaaS Settings",
	"Fatoora Settings",  # one ZATCA setup for the whole site: the operator manages it
]


def scrub(dt: str) -> str:
	return dt.lower().replace(" ", "_")
