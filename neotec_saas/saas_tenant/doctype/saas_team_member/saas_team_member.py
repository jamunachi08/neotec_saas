from frappe.model.document import Document


class SaaSTeamMember(Document):
	def validate(self):
		from neotec_saas.saas_tenant.team import validate_member

		validate_member(self)

	def on_update(self):
		from neotec_saas.saas_tenant.team import sync_user

		sync_user(self)

	def on_trash(self):
		from neotec_saas.saas_tenant.team import on_member_trash

		on_member_trash(self)
