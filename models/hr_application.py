from odoo import api, fields, models
from odoo.exceptions import UserError
import logging
import base64
_logger = logging.getLogger(__name__)



class Applicant(models.Model):
    _inherit = "hr.applicant"


    offer_status = fields.Selection([
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
    ], string='Offer Status', default='pending', tracking=True)

 


    offer_letter_type = fields.Selection([
        ('direct', 'Direct Offer Letter'),
        ('elcot', 'ELCOT Offer Letter'),
        ('election', 'Election Commission Offer Letter'),   # ✅ ADD THIS

    ], string="Offer Letter Type", help="Select the type of offer letter to send")



    def _create_or_update_portal_user(self, phone_number):
        """Create or update portal user with login credentials"""
        user_obj = self.env['res.users'].sudo()
        existing_user = user_obj.search([('login', '=', self.email_from)], limit=1)

        if self.partner_id:
            partner = self.partner_id
            partner.sudo().write({'phone': phone_number, 'mobile': phone_number})
        else:
            partner_vals = {
                'name': self.partner_name or self.name or 'New Applicant',
                'email': self.email_from,
                'phone': phone_number,
                'mobile': phone_number,
            }
            partner = self.env['res.partner'].sudo().create(partner_vals)
            self.sudo().partner_id = partner  # ✅ assign immediately

        if not existing_user:
            # Create portal user
            new_user = user_obj.create({
                'name': partner.name,
                'login': self.email_from,
                'password': phone_number,
                'partner_id': partner.id,
                'groups_id': [(6, 0, [self.env.ref('base.group_portal').id])],
                'active': True,
            })
            _logger.info(f"✅ Created portal user: {new_user.login}")
        else:
            # Update existing user
            existing_user.sudo().write({'password': phone_number, 'active': True})
            if existing_user.partner_id:
                existing_user.partner_id.sudo().write({'phone': phone_number, 'mobile': phone_number})
            _logger.info(f"✅ Updated portal user: {existing_user.login}")

        # ✅ final check
        if not self.partner_id:
            raise UserError("❌ Partner not found. Please refresh and try again.")
        


    def _generate_offer_letter_attachment(self):
        """Generate offer letter PDF based on offer_letter_type and return attachment ID"""
        self.ensure_one()

        if not self.offer_letter_type:
            raise UserError("Please select an Offer Letter Type before generating the document.")

        try:
            # Pick report based on offer type
            if self.offer_letter_type == 'elcot':
                report_xml_id = 'api.report_job_offer_letter_elcot'
                filename = f'ELCOT_Offer_Letter_{self.partner_name or "Candidate"}.pdf'

            elif self.offer_letter_type == 'election':   # ✅ NEW TYPE
                report_xml_id = 'api.report_job_offer_letter_election'
                filename = f'Election_Offer_Letter_{self.partner_name or "Candidate"}.pdf'

            else:
                report_xml_id = 'api.report_job_offer_letter_direct'
                filename = f'Direct_Offer_Letter_{self.partner_name or "Candidate"}.pdf'

            report = self.env.ref(report_xml_id, raise_if_not_found=False)
            if not report:
                raise UserError(f"Report '{report_xml_id}' not found. Please check XML IDs.")

            # Generate PDF
            pdf_content, _ = self.env['ir.actions.report']._render_qweb_pdf(
                report_xml_id,
                res_ids=[self.id]
            )

            if not pdf_content:
                raise UserError("Failed to generate PDF content.")

            # Remove old attachments of same name
            existing = self.env['ir.attachment'].search([
                ('res_model', '=', 'hr.applicant'),
                ('res_id', '=', self.id),
                ('name', '=', filename)
            ])
            if existing:
                existing.unlink()

            # Create new attachment
            attachment = self.env['ir.attachment'].create({
                'name': filename,
                'type': 'binary',
                'datas': base64.b64encode(pdf_content),
                'res_model': 'hr.applicant',
                'res_id': self.id,
                'mimetype': 'application/pdf',
            })

            return attachment.id

        except Exception as e:
            _logger.error(f"❌ PDF GENERATION FAILED: {str(e)}", exc_info=True)
            raise UserError(f"Failed to generate offer letter PDF: {str(e)}")




    # def action_quotation_send(self):
    #     self.ensure_one()

    #     if not self.offer_letter_type:
    #         raise UserError("Please select an Offer Letter Type before sending.")

    #     phone_number = self.partner_phone or self.partner_mobile
    #     if not phone_number:
    #         raise UserError("Applicant phone number missing.")

    #     # ✅ Select Template by Offer Letter Type
    #     if self.offer_letter_type == 'elcot':
    #         template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer_elcot', raise_if_not_found=False)

    #     elif self.offer_letter_type == 'election':
    #         template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer_election', raise_if_not_found=False)  # ✅ Make sure this email template exists

    #     else:  # direct
    #         template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer', raise_if_not_found=False)

    #     if not template:
    #         raise UserError("❌ Email template for selected offer letter type is missing. Please configure it.")

    #     # ✅ Generate PDF & Attach
    #     attachment_id = self._generate_offer_letter_attachment()
    #     if not attachment_id:
    #         raise UserError("Failed to generate PDF.")

    #     ctx = {
    #         'default_model': 'hr.applicant',
    #         'default_res_id': self.id,
    #         'default_use_template': True,
    #         'default_template_id': template.id,
    #         'default_composition_mode': 'comment',
    #         'default_partner_ids': [self.partner_id.id],
    #         'default_attachment_ids': [(6, 0, [attachment_id])],
    #         'force_email': True,
    #     }

    #     return {
    #         'type': 'ir.actions.act_window',
    #         'view_mode': 'form',
    #         'res_model': 'mail.compose.message',
    #         'views': [(False, 'form')],
    #         'target': 'new',
    #         'context': ctx,
    #     }



        
    def action_quotation_send(self):
        """Send Offer Letter Email with Token + PDF Attachment"""
        self.ensure_one()

        # ✅ Validate: Offer Type
        if not self.offer_letter_type:
            raise UserError("Please select an Offer Letter Type before sending.")

        # ✅ Validate phone number (used for login password)
        phone_number = self.partner_phone or self.partner_mobile
        if not phone_number:
            raise UserError("Applicant phone number missing.")
        

        # 🔹 Reset offer status if already accepted/rejected
        if self.offer_status in ['accepted', 'rejected']:
            self.write({'offer_status': 'pending'})
            _logger.info("🔄 Offer status reset to pending")

        # ✅ Update mail sent date
        self.write({'offer_mail_sent_date': fields.Date.today()})
        _logger.info(f"✅ Offer mail sent date updated to: {fields.Date.today()}")

        # ✅ Generate Secure Token (Always do before sending mail)
        token = self.generate_offer_token()
        _logger.info(f"🔐 OFFER TOKEN GENERATED: {token[:12]}...")

        # ✅ Select correct mail template
        if self.offer_letter_type == 'elcot':
            template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer_elcot', raise_if_not_found=False)
        elif self.offer_letter_type == 'election':
            template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer_election', raise_if_not_found=False)
        else:
            template = self.env.ref('hr_job_offer_letter.email_template_applicant_job_offer', raise_if_not_found=False)

        if not template:
            raise UserError("Email template for this offer type is missing.")

        # ✅ Generate and Attach Offer Letter PDF
        attachment_id = self._generate_offer_letter_attachment()
        if not attachment_id:
            raise UserError("Offer letter PDF generation failed. Please check print report configuration.")

        # ✅ Prepare Context for Mail Wizard
        ctx = {
            'default_model': 'hr.applicant',
            'default_res_id': self.id,
            'default_use_template': True,
            'default_template_id': template.id,
            'default_composition_mode': 'comment',
            'default_partner_ids': [self.partner_id.id],
            'default_attachment_ids': [(6, 0, [attachment_id])],
            'force_email': True,
        }

        _logger.info("✅ Opening Mail Wizard with Token + PDF Attachment")

        return {
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'mail.compose.message',
            'views': [(False, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def write(self, vals):
        result = super().write(vals)
        if vals.get('offer_status') == 'accepted':
            for applicant in self:
                try:
                    applicant._trigger_offer_acceptance()
                except Exception as e:
                    _logger.error(
                        "offer acceptance trigger failed for applicant %s: %s",
                        applicant.id, e, exc_info=True
                    )
        return result

    def _trigger_offer_acceptance(self):
        """Run the same logic as accept_job_offer when offer_status is set to 'accepted'."""
        self.ensure_one()

        phone = self.partner_phone or self.partner_mobile or '123456'

        # 1. Create / update portal user
        self._create_or_update_portal_user(phone)

        # 2. Create hr.user.registration if not already present
        Registration = self.env['hr.user.registration'].sudo()
        registration = Registration.search([('email', '=', self.email_from)], limit=1)
        if not registration:
            Registration.create({
                'name': self.partner_name or self.name,
                'email': self.email_from,
                'phone': phone,
                'designation': self.job_id.id if self.job_id else False,
                'department_id': self.department_id.id if self.department_id else False,
                'reporting_officer_id': self.reporting_officer.id if self.reporting_officer else False,
                'project_id': (
                    self.department_id.parent_id.id
                    if self.department_id and self.department_id.parent_id else False
                ),
                'employee_type': getattr(self, 'employee_type', '') or '',
                'state': 'pending_data',
            })
            _logger.info("hr.user.registration created for applicant %s", self.id)

        # 3. Send login credentials email
        template = self.env.ref(
            'hr_job_offer_letter.email_template_offer_accepted',
            raise_if_not_found=False
        )
        if template:
            template.sudo().send_mail(self.id, force_send=True)
            _logger.info("Login credentials email sent to %s", self.email_from)

        # 4. Chatter note
        self.message_post(
            body="<b>Offer Accepted</b><br/>Status changed manually. Login credentials sent.",
            message_type='notification'
        )

