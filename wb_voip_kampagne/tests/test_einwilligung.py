import datetime

from dateutil.relativedelta import relativedelta
from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import mute_logger

from .common import KampagneCase

NACHWEIS = 'wb.voip.kampagne.einwilligung_nachweis'


class TestEinwilligung(KampagneCase):

    def test_b2b_bei_privatperson_abgelehnt(self):
        privat = self.env['res.partner'].create({'name': 'Privat Person'})
        with self.assertRaises(ValidationError):
            self._lead('+49 170 1110001', 'b2b_mutmasslich', partner_id=privat.id)
        with self.assertRaises(ValidationError):
            self._lead('+49 170 1110002', 'bestandskunde', partner_id=privat.id)
        # ohne Kontakt und ohne Firmenname ebenfalls
        with self.assertRaises(ValidationError):
            self._lead('+49 170 1110003', 'b2b_mutmasslich')
        # nachträgliches Umstellen wird auch geprüft
        lead = self._lead('+49 170 1110004', 'ausdruecklich', partner_id=privat.id)
        with self.assertRaises(ValidationError):
            lead.wb_voip_einwilligung = 'bestandskunde'

    def test_b2b_bei_ansprechpartner_einer_firma_ok(self):
        firma = self.env['res.partner'].create({'name': 'Muster GmbH', 'is_company': True})
        person = self.env['res.partner'].create({'name': 'Anna Muster', 'parent_id': firma.id})
        mit_person = self._lead('+49 170 1110005', 'b2b_mutmasslich', partner_id=person.id)
        mit_firma = self._lead('+49 170 1110006', 'bestandskunde', partner_id=firma.id)
        mit_name = self._lead('+49 170 1110007', 'b2b_mutmasslich', partner_name='Beispiel AG')
        for lead in (mit_person, mit_firma, mit_name):
            self.assertTrue(lead._wb_voip_einwilligung_ok({'b2b_mutmasslich', 'bestandskunde'}))

    def test_einwilligung_ok_nur_erlaubte_art(self):
        lead = self._lead('+49 170 1110008', 'ausdruecklich')
        self.assertTrue(lead._wb_voip_einwilligung_ok({'ausdruecklich'}))
        self.assertFalse(lead._wb_voip_einwilligung_ok({'bestandskunde', 'b2b_mutmasslich'}))
        keine = self._lead('+49 170 1110009', 'keine')
        self.assertFalse(keine._wb_voip_einwilligung_ok({'ausdruecklich'}))
        b2b = self._lead('+49 170 1110010', 'b2b_mutmasslich', partner_name='Beispiel AG')
        self.assertFalse(b2b._wb_voip_einwilligung_ok({'ausdruecklich'}))
        self.assertTrue(b2b._wb_voip_einwilligung_ok({'ausdruecklich', 'b2b_mutmasslich'}))

    def test_einwilligung_datum_wird_gesetzt(self):
        lead = self._lead('+49 170 1110011', 'ausdruecklich')
        self.assertTrue(lead.wb_voip_einwilligung_datum)
        spaeter = self._lead('+49 170 1110012', 'keine')
        self.assertFalse(spaeter.wb_voip_einwilligung_datum)
        spaeter.wb_voip_einwilligung = 'ausdruecklich'
        self.assertTrue(spaeter.wb_voip_einwilligung_datum)

    def test_nummer_e164_wird_berechnet(self):
        lead = self._lead('0170 1234567')
        self.assertEqual(lead.wb_voip_nummer_e164, '+491701234567')
        lead.phone = False
        self.assertFalse(lead.wb_voip_nummer_e164)

    def test_sperre_setzen_nimmt_maximum(self):
        Sperre = self.env['wb.voip.kampagne.nummer']
        jetzt = fields.Datetime.now()
        spaet = jetzt + datetime.timedelta(days=3)
        frueh = jetzt + datetime.timedelta(hours=1)
        Sperre._sperre_setzen('+491701110013', spaet)
        Sperre._sperre_setzen('+491701110013', frueh)
        zeile = Sperre.search([('nummer_e164', '=', '+491701110013')])
        self.assertEqual(len(zeile), 1)
        self.assertEqual(zeile.nicht_vor, spaet)
        spaeter = spaet + datetime.timedelta(days=1)
        Sperre._sperre_setzen('+491701110013', spaeter)
        self.assertEqual(Sperre.search([('nummer_e164', '=', '+491701110013')]).nicht_vor, spaeter)
        # Agenten dürfen lesen, nicht schreiben
        self.assertTrue(Sperre.with_user(self.agent1).search_count([('nummer_e164', '=', '+491701110013')]))
        with self.assertRaises(AccessError):
            Sperre.with_user(self.agent1).create({
                'nummer_e164': '+491701110014', 'nicht_vor': spaet})

    def test_sperrliste_eindeutig_je_firma(self):
        Liste = self.env['wb.voip.kampagne.sperrliste']
        Liste.create({'nummer_e164': '+491701110015', 'grund': 'Widerspruch'})
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'), self.cr.savepoint():
            Liste.create({'nummer_e164': '+491701110015'})
        andere = self.env['res.company'].create({'name': 'Andere Firma'})
        anderer = Liste.create({'nummer_e164': '+491701110015', 'company_id': andere.id})
        self.assertTrue(anderer)
        self.assertTrue(Liste._ist_gesperrt('+491701110015'))
        self.assertFalse(Liste._ist_gesperrt('+491701110016'))
        self.assertFalse(Liste._ist_gesperrt(False))
        # Agent: nur lesen
        with self.assertRaises(AccessError):
            Liste.with_user(self.agent1).create({'nummer_e164': '+491701110017'})
        self.assertTrue(Liste.with_user(self.manager).create({'nummer_e164': '+491701110017'}))

    def test_nachweis_bleibt_nach_loeschen(self):
        lead = self._lead('+49 170 1110018', 'ausdruecklich',
                          wb_voip_einwilligung_text='Ja, anrufen', wb_voip_einwilligung_quelle='Formular')
        datum = lead.wb_voip_einwilligung_datum
        nummer = lead.wb_voip_nummer_e164
        Nachweis = self.env[NACHWEIS]
        vorher = Nachweis.search_count([])
        lead.unlink()
        neu = Nachweis.search([], order='id desc', limit=1)
        self.assertEqual(Nachweis.search_count([]), vorher + 1)
        self.assertEqual(neu.art, 'ausdruecklich')
        self.assertEqual(neu.text, 'Ja, anrufen')
        self.assertEqual(neu.quelle, 'Formular')
        self.assertEqual(neu.loeschen_ab, datum + relativedelta(years=5))
        self.assertEqual(len(neu.nummer_hash), 64)
        salz = self.env['ir.config_parameter'].sudo().get_param('database.uuid')
        import hashlib
        self.assertEqual(neu.nummer_hash, hashlib.sha256(f'{salz}{nummer}'.encode()).hexdigest())
        # Kein Klartext der Nummer in irgendeinem Feld
        for feld in ('nummer_hash', 'text', 'quelle'):
            self.assertNotIn('1701110018', neu[feld] or '')
        # ohne Einwilligung kein Nachweis
        keine = self._lead('+49 170 1110019', 'keine')
        vorher = Nachweis.search_count([])
        keine.unlink()
        self.assertEqual(Nachweis.search_count([]), vorher)

    def test_nachweis_cron_loescht_nach_5_jahren(self):
        Nachweis = self.env[NACHWEIS]
        alt = self._lead('+49 170 1110020', 'ausdruecklich',
                         wb_voip_einwilligung_datum=fields.Datetime.now() - relativedelta(years=5, days=2))
        jung = self._lead('+49 170 1110021', 'ausdruecklich',
                          wb_voip_einwilligung_datum=fields.Datetime.now() - relativedelta(years=4))
        vorher = Nachweis.search_count([])
        (alt | jung).unlink()
        self.assertEqual(Nachweis.search_count([]), vorher + 2)
        Nachweis._cron_loeschen()
        self.assertEqual(Nachweis.search_count([]), vorher + 1)
        self.assertTrue(Nachweis.search([('loeschen_ab', '>', fields.Datetime.now())]))
        self.assertFalse(Nachweis.search([('loeschen_ab', '<', fields.Datetime.now())]))

    def test_nachweis_nur_manager_lesbar(self):
        lead = self._lead('+49 170 1110022', 'ausdruecklich', wb_voip_einwilligung_nachweis='{"roh": 1}')
        Nachweis = self.env[NACHWEIS]
        lead.unlink()
        with self.assertRaises(AccessError):
            Nachweis.with_user(self.agent1).search([])
        self.assertTrue(Nachweis.with_user(self.manager).search([]))
        with self.assertRaises(AccessError):
            Nachweis.with_user(self.manager).search([], limit=1).write({'quelle': 'x'})
        # Rohdaten am Vorgang: nur Manager (die Vorgänge gehören den Benutzern, nur das Feld ist gesperrt)
        eigenes = self._lead('+49 170 1110023', 'ausdruecklich', user_id=self.agent1.id,
                             wb_voip_einwilligung_nachweis='{"roh": 2}')
        self.assertEqual(eigenes.with_user(self.agent1).name, eigenes.name)
        with self.assertRaises(AccessError):
            eigenes.with_user(self.agent1).read(['wb_voip_einwilligung_nachweis'])
        vom_manager = self._lead('+49 170 1110024', 'ausdruecklich', user_id=self.manager.id,
                                 wb_voip_einwilligung_nachweis='{"roh": 3}')
        self.assertEqual(vom_manager.with_user(self.manager).wb_voip_einwilligung_nachweis, '{"roh": 3}')

    def test_sperre_und_sperrliste_fuer_andere_firma(self):
        firma_b = self.env['res.company'].create({'name': 'Firma B'})
        Liste = self.env['wb.voip.kampagne.sperrliste']
        Sperre = self.env['wb.voip.kampagne.nummer']
        Liste.create({'nummer_e164': '+491701110030', 'company_id': firma_b.id})
        # Kontext Firma A (aktuelle), Prüfung gezielt für B
        self.assertFalse(Liste._ist_gesperrt('+491701110030'))
        self.assertTrue(Liste._ist_gesperrt('+491701110030', company=firma_b))
        # auch für einen Benutzer, der Firma B nicht sehen darf
        self.assertTrue(Liste.with_user(self.agent1)._ist_gesperrt('+491701110030', company=firma_b))
        bis = fields.Datetime.now() + datetime.timedelta(days=1)
        Sperre._sperre_setzen('+491701110031', bis, company=firma_b)
        zeile = Sperre.sudo().search([('nummer_e164', '=', '+491701110031')])
        self.assertEqual(zeile.company_id, firma_b)
        self.assertEqual(len(zeile), 1)

    def test_sperrliste_normalisiert_nummer(self):
        Liste = self.env['wb.voip.kampagne.sperrliste']
        eintrag = Liste.create({'nummer_e164': '0170 1110032'})
        self.assertEqual(eintrag.nummer_e164, '+491701110032')
        self.assertTrue(Liste._ist_gesperrt('+491701110032'))
        eintrag.write({'nummer_e164': '0170 1110033'})
        self.assertEqual(eintrag.nummer_e164, '+491701110033')
        eintrag.write({'grund': 'Test'})
        self.assertEqual(eintrag.nummer_e164, '+491701110033')
        with self.assertRaises(ValidationError):
            Liste.create({'nummer_e164': 'abc'})
        with self.assertRaises(ValidationError):
            eintrag.write({'nummer_e164': '12'})

    def test_erstkontakt_nur_server(self):
        lead = self._lead('+49 170 1110034', user_id=self.agent1.id)
        with self.assertRaises(UserError):
            lead.with_user(self.agent1).write({'wb_voip_erstkontakt_id': self.agent1.id})
        with self.assertRaises(UserError):
            self.env['crm.lead'].with_user(self.agent1).create({
                'name': 'X', 'type': 'opportunity', 'user_id': self.agent1.id,
                'wb_voip_erstkontakt_id': self.agent1.id})
        # Server (sudo) darf
        lead.sudo().write({'wb_voip_erstkontakt_id': self.agent1.id})
        self.assertEqual(lead.wb_voip_erstkontakt_id, self.agent1)
