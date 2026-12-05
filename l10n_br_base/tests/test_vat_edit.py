# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree

from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval
from odoo.tools.view_validation import get_expression_field_names

CPF_1 = "12345678909"
CPF_1_FORMATTED = "123.456.789-09"
CPF_3 = "22233344405"
CPF_3_FORMATTED = "222.333.444-05"
CPF_4 = "11144477735"
CNPJ_1 = "14500536000180"
CNPJ_1_FORMATTED = "14.500.536/0001-80"
FOREIGN_VAT = "12-3456789"


@tagged("post_install", "-at_install")
class PartnerVatEditTest(TransactionCase):
    """The forms and the contacts list hide vat for partners in Brazil and
    show the editable vat_formatted_cnpj instead."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.br = cls.env.ref("base.br")
        cls.us = cls.env.ref("base.us")
        cls.state_sp = cls.env.ref("base.state_br_sp")
        cls.env.company.country_id = cls.br
        cls.partner_model = cls.env["res.partner"]

    def _person(self, **vals):
        return self.partner_model.create(
            dict({"name": "Person", "country_id": self.br.id}, **vals)
        )

    def _company(self, **vals):
        return self.partner_model.create(
            dict(
                {"name": "Company", "is_company": True, "country_id": self.br.id},
                **vals,
            )
        )

    def _br_company(self, **vals):
        return self.env["res.company"].create(
            dict({"name": "Test BR Company", "country_id": self.br.id}, **vals)
        )

    def _list_cell(self, partner, field_name):
        """The cell of partner in the column of field_name added by this
        module to the contacts list, with its attributes evaluated as the web
        client does."""
        arch = etree.fromstring(self.partner_model.get_view(view_type="list")["arch"])
        [column] = arch.xpath(
            "//field[@name='display_name']"
            f"/following-sibling::field[@name='{field_name}'][1]"
        )

        def evaluate(attribute):
            expression = column.get(attribute, "False")
            names = get_expression_field_names(expression)
            return safe_eval(expression, {name: partner[name] for name in names})

        hidden, read_only = evaluate("invisible"), evaluate("readonly")
        if hidden:
            return "hidden" if read_only else "hidden but editable"
        return "read-only" if read_only else "editable"

    def test_br_vat_editable_in_company_form(self):
        company_form = Form(self.env["res.company"])
        company_form.name = "Form Company"
        company_form.country_id = self.br
        company_form.vat_formatted_cnpj = CNPJ_1_FORMATTED
        company_form.state_id = self.state_sp
        company = company_form.save()
        self.assertEqual(company.vat, CNPJ_1)
        self.assertEqual(company.partner_id.vat, CNPJ_1)

    def test_company_change_country_keeps_vat(self):
        company = self._br_company(vat=CNPJ_1)
        with Form(company) as company_form:
            company_form.country_id = self.us
        self.assertEqual(company.vat, CNPJ_1)

    def test_br_vat_editable_in_partner_form(self):
        partner_form = Form(self.partner_model)
        partner_form.name = "Form Person"
        partner_form.country_id = self.br
        partner_form.vat_formatted_cnpj = CPF_1_FORMATTED
        partner = partner_form.save()
        self.assertEqual(partner.vat, CPF_1)
        self.assertEqual(partner.vat_formatted_cnpj, CPF_1_FORMATTED)

    def test_edit_br_vat_in_form(self):
        partner = self._person(vat=CPF_3)
        with Form(partner) as partner_form:
            partner_form.vat_formatted_cnpj = "111.444.777-35"
        self.assertEqual(partner.vat, CPF_4)

    def test_edit_br_vat_in_list(self):
        """For a partner in Brazil the list only sends vat_formatted_cnpj, as
        its vat is read-only there."""
        partner = self._person(vat=CPF_3)
        partner.write({"vat_formatted_cnpj": "111.444.777-35"})
        self.assertEqual(partner.vat, CPF_4)

    def test_change_country_keeps_vat(self):
        """Leaving Brazil empties vat_formatted_cnpj; that must not be
        copied to the vat."""
        partner = self._person(vat=CPF_3)
        with Form(partner) as partner_form:
            partner_form.country_id = self.us
            self.assertEqual(partner_form.vat, CPF_3)
        self.assertEqual(partner.vat, CPF_3)

    def test_clear_country_keeps_vat(self):
        partner = self._person(vat=CPF_3)
        with Form(partner) as partner_form:
            partner_form.country_id = self.env["res.country"]
        self.assertEqual(partner.vat, CPF_3)

    def test_change_country_recomputes_vat_formatted_cnpj(self):
        """With country_id back in @api.depends, changing country_id via ORM
        recomputes vat_formatted_cnpj without erasing vat."""
        partner = self._person(vat=CPF_3)
        self.assertEqual(partner.vat_formatted_cnpj, CPF_3_FORMATTED)
        partner.country_id = self.us
        self.assertFalse(partner.vat_formatted_cnpj)
        self.assertEqual(partner.vat, CPF_3)
        partner.country_id = self.br
        self.assertEqual(partner.vat_formatted_cnpj, CPF_3_FORMATTED)

    def test_vat_editable_in_list_where_shown(self):
        """In the list of a Brazilian company, a partner in Brazil shows its
        CPF/CNPJ in the CNPJ/CPF column, and the other partners their VAT in
        the VAT column; in other companies every partner uses the VAT column.
        Each column is editable exactly where it shows the value: the
        multi-edit only skips the rows where it is read-only, and a value
        typed in vat_formatted_cnpj of a foreign partner would be lost."""
        br_partner = self._person(vat=CPF_3)
        foreign_partner = self._company(country_id=self.us.id, vat=FOREIGN_VAT)
        us_company = self.env["res.company"].create(
            {"name": "US Company", "country_id": self.us.id}
        )
        in_brazil = {"vat_formatted_cnpj": "editable", "vat": "hidden"}
        elsewhere = {"vat_formatted_cnpj": "hidden", "vat": "editable"}
        for partner, expected in (
            (br_partner, in_brazil),
            (foreign_partner, elsewhere),
            (br_partner.with_company(us_company), elsewhere),
            (foreign_partner.with_company(us_company), elsewhere),
        ):
            with self.subTest(partner=partner.name, company=partner.env.company.name):
                cells = {name: self._list_cell(partner, name) for name in expected}
                self.assertEqual(cells, expected)
