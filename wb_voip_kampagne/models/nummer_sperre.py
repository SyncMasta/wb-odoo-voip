import datetime

from odoo import api, fields, models
from odoo.tools import SQL


class WbVoipKampagneNummer(models.Model):
    """Per-number call block (e.g. after attempts): no call before ``nicht_vor``."""

    _name = 'wb.voip.kampagne.nummer'
    _description = 'Number call block'
    _rec_name = 'nummer_e164'

    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, default=lambda self: self.env.company)
    nummer_e164 = fields.Char(string='Phone number (E.164)', required=True, readonly=True)
    nicht_vor = fields.Datetime(string='Not before', required=True, readonly=True)

    _nummer_je_firma = models.UniqueIndex('(company_id, nummer_e164)', "This number already has a block.")

    @api.model
    def _sperre_setzen(self, nummer_e164: str, bis: datetime.datetime, company=None) -> None:
        """Block the number until ``bis``; an existing later block stays.

        One atomic statement: two agents setting blocks at the same time cannot shorten each other.
        """
        if not nummer_e164 or not bis:
            return
        self.flush_model()
        self.env.cr.execute(SQL(
            """
            INSERT INTO %(tabelle)s (company_id, nummer_e164, nicht_vor, create_uid, create_date,
                                     write_uid, write_date)
            VALUES (%(firma)s, %(nummer)s, %(bis)s, %(uid)s, NOW() AT TIME ZONE 'UTC',
                    %(uid)s, NOW() AT TIME ZONE 'UTC')
            ON CONFLICT (company_id, nummer_e164) DO UPDATE
               SET nicht_vor = GREATEST(%(tabelle)s.nicht_vor, EXCLUDED.nicht_vor),
                   write_uid = EXCLUDED.write_uid, write_date = EXCLUDED.write_date
            """,
            tabelle=SQL.identifier(self._table), firma=(company or self.env.company).id, nummer=nummer_e164,
            bis=bis, uid=self.env.uid))
        self.invalidate_model(['nicht_vor'])
