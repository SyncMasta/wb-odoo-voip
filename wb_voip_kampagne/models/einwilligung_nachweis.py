import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

# Löschen in Stapeln wie in wb_voip_skript, im Cron mit Commit je Stapel
LOESCH_STAPEL = 1000


class WbVoipKampagneEinwilligungNachweis(models.Model):
    """Minimal proof of a consent that stays after the opportunity is deleted (number only as hash)."""

    _name = 'wb.voip.kampagne.einwilligung_nachweis'
    _description = 'Consent evidence'
    _order = 'datum desc, id desc'

    company_id = fields.Many2one(
        'res.company', string='Company', required=True, index=True, readonly=True)
    nummer_hash = fields.Char(string='Number hash', readonly=True, index=True)
    art = fields.Selection(
        [('ausdruecklich', 'Explicit consent'), ('bestandskunde', 'Existing customer'),
         ('b2b_mutmasslich', 'Presumed B2B interest')], string='Type', required=True, readonly=True)
    datum = fields.Datetime(string='Consent date', required=True, readonly=True)
    text = fields.Text(string='Consent wording', readonly=True)
    quelle = fields.Char(string='Source', readonly=True)
    loeschen_ab = fields.Datetime(string='Delete after', required=True, readonly=True, index=True)

    @api.model
    def _cron_loeschen(self):
        """Delete the evidence whose retention period has ended, in batches.

        Commits per batch only when running as cron (``ir.cron._commit_progress``); outside a cron
        (tests, shell) everything stays in the caller's transaction.
        """
        im_cron = bool(self.env.context.get('ir_cron_progress_id'))
        # sudo: Cron des Servers über alle Firmen; löscht nur, was die Frist überschritten hat
        modell = self.sudo()
        domain = [('loeschen_ab', '<', fields.Datetime.now())]
        geloescht = 0
        while True:
            stapel = modell.search(domain, limit=LOESCH_STAPEL, order='id')
            if not stapel:
                break
            anzahl = len(stapel)
            stapel.unlink()
            geloescht += anzahl
            if im_cron:
                rest = modell.search_count(domain)
                if self.env['ir.cron']._commit_progress(anzahl, remaining=rest) <= 0:
                    break
        if geloescht:
            _logger.info("Einwilligungs-Nachweis: %s abgelaufene Nachweise gelöscht", geloescht)
