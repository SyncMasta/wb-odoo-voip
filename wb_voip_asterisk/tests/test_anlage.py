from cryptography.fernet import Fernet

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged

from odoo.addons.wb_voip_asterisk.models.asterisk_adapter import AsteriskFehler

from .common import AMI_HOST, AMI_SECRET, CDR_PASSWORT, AsteriskCase


@tagged('wb_voip_asterisk', 'post_install', '-at_install')
class TestAnlageFelder(AsteriskCase):
    """PBX fields of the Asterisk adapter: system administration only, secrets as Fernet ciphertext."""

    def _neu(self, **werte):
        basis = {'name': 'Neu', 'ws_url': 'wss://neu.test/ws', 'sip_domain': 'neu.test'}
        return self.env['wb.voip.anlage'].create({**basis, **werte})

    def test_standardwerte(self):
        anlage = self._neu()
        self.assertEqual(anlage.asterisk_profil, 'freepbx')
        # TLS ist Standard (Bedingung für write=system), Port passend dazu
        self.assertEqual(anlage.asterisk_ami_port, 5039)
        self.assertTrue(anlage.asterisk_ami_tls)
        self.assertTrue(anlage.asterisk_cdr_tls)
        self.assertFalse(anlage.asterisk_geraetestatus)
        self.assertEqual(anlage.asterisk_cdr_datenbank, 'asteriskcdrdb')
        self.assertEqual(anlage.asterisk_cdr_tabelle, 'cdr')
        self.assertEqual(anlage.asterisk_tz, 'Europe/Berlin')
        self.assertFalse(anlage.asterisk_ami_secret_gesetzt)
        self.assertFalse(anlage.asterisk_cdr_passwort_gesetzt)

    def test_adapter_typ_und_modell(self):
        self.assertEqual(self.anlage.adapter_typ, 'asterisk')
        self.assertEqual(self.anlage._wb_voip_adapter()._name, 'wb.voip.asterisk')
        self.assertTrue(self.anlage._asterisk_aktiv())
        self.anlage.adapter_aktiv = False
        self.assertFalse(self.anlage._asterisk_aktiv())

    def test_secret_nur_schreibbar(self):
        schluessel = Fernet(self.voip_schluessel.encode())
        for feld, klartext in (('asterisk_ami_secret', AMI_SECRET), ('asterisk_cdr_passwort', CDR_PASSWORT)):
            with self.subTest(feld=feld):
                self.anlage.write({feld: klartext})
                self.assertFalse(self.anlage[feld])
                self.assertFalse(self.anlage.read([feld])[0][feld])
                self.assertTrue(self.anlage[f'{feld}_gesetzt'])
                enc = self.anlage.sudo()[f'{feld}_enc']
                self.assertTrue(enc)
                self.assertNotIn(klartext, enc)
                self.assertEqual(schluessel.decrypt(enc.encode()).decode(), klartext)
                self.assertEqual(self.anlage._asterisk_geheimnis(f'{feld}_enc'), klartext)
                self.anlage.write({feld: False})
                self.assertFalse(self.anlage.sudo()[f'{feld}_enc'])
                self.assertFalse(self.anlage[f'{feld}_gesetzt'])
                self.assertIsNone(self.anlage._asterisk_geheimnis(f'{feld}_enc'))

    def test_geheimnis_unlesbar(self):
        self.anlage.sudo().asterisk_ami_secret_enc = 'kaputt'
        with self.assertRaises(AsteriskFehler) as fehler:
            self.anlage._asterisk_geheimnis('asterisk_ami_secret_enc')
        self.assertNotIn('kaputt', str(fehler.exception))

    def test_geheimnis_nur_bekannte_felder(self):
        with self.assertRaises(ValueError):
            self.anlage._asterisk_geheimnis('turn_geheimnis_enc')

    def test_felder_nur_system(self):
        manager = self.anlage.with_user(self.user_manager)
        for feld in ('asterisk_ami_host', 'asterisk_ami_secret_enc', 'asterisk_cdr_passwort_enc',
                     'asterisk_cdr_host', 'asterisk_amtsleitungen', 'asterisk_geraetestatus'):
            with self.subTest(feld=feld), self.assertRaises(AccessError):
                manager.read([feld])
        with self.assertRaises(AccessError):
            manager.write({'asterisk_ami_host': 'anders.example.invalid'})
        with self.assertRaises(AccessError):
            manager.write({'asterisk_ami_secret': 'neu'})
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_a).read(['asterisk_ami_secret_enc'])

    def test_gesetzt_fuer_manager_lesbar(self):
        self.assertTrue(self.anlage.with_user(self.user_manager).asterisk_ami_secret_gesetzt)

    def test_host_wechsel_verwirft_secret(self):
        # Manager über sudo: beide Geheimnisse hängen am jeweiligen Host
        self.anlage.with_user(self.user_manager).sudo().write({'asterisk_ami_host': 'anders.example.invalid'})
        self.assertFalse(self.anlage.sudo().asterisk_ami_secret_enc)
        self.assertTrue(self.anlage.sudo().asterisk_cdr_passwort_enc)
        self.anlage.with_user(self.user_manager).sudo().write({'asterisk_cdr_host': 'anders.example.invalid'})
        self.assertFalse(self.anlage.sudo().asterisk_cdr_passwort_enc)
        # Systemverwaltung: Geheimnisse bleiben
        self.anlage.write({'asterisk_ami_secret': AMI_SECRET, 'asterisk_cdr_passwort': CDR_PASSWORT})
        self.anlage.write({'asterisk_ami_host': AMI_HOST, 'asterisk_cdr_host': 'cdr2.example.invalid'})
        self.assertTrue(self.anlage.sudo().asterisk_ami_secret_enc)
        self.assertTrue(self.anlage.sudo().asterisk_cdr_passwort_enc)

    def test_zielwechsel_verwirft_secret(self):
        """Port, TLS, CA and (CDR) type/database belong to the target as well (no TLS downgrade via sudo)."""
        manager = self.anlage.with_user(self.user_manager).sudo()
        faelle = [
            ({'asterisk_ami_tls': False}, 'asterisk_ami_secret_enc', 'asterisk_cdr_passwort_enc'),
            ({'asterisk_ami_port': 5039}, 'asterisk_ami_secret_enc', 'asterisk_cdr_passwort_enc'),
            ({'asterisk_ami_tls_ca': False}, 'asterisk_ami_secret_enc', 'asterisk_cdr_passwort_enc'),
            ({'asterisk_cdr_tls': False}, 'asterisk_cdr_passwort_enc', 'asterisk_ami_secret_enc'),
            ({'asterisk_cdr_port': 3307}, 'asterisk_cdr_passwort_enc', 'asterisk_ami_secret_enc'),
            ({'asterisk_cdr_typ': 'postgresql'}, 'asterisk_cdr_passwort_enc', 'asterisk_ami_secret_enc'),
            ({'asterisk_cdr_datenbank': 'andere'}, 'asterisk_cdr_passwort_enc', 'asterisk_ami_secret_enc'),
            # Ziel und neues Geheimnis zusammen über sudo: auch das neue wird verworfen (Absicht)
            ({'asterisk_ami_host': 'anders.example.invalid', 'asterisk_ami_secret': 'neu'},
             'asterisk_ami_secret_enc', 'asterisk_cdr_passwort_enc'),
        ]
        for werte, weg, bleibt in faelle:
            with self.subTest(werte=werte):
                self.anlage.write({'asterisk_ami_secret': AMI_SECRET, 'asterisk_cdr_passwort': CDR_PASSWORT})
                manager.write(werte)
                self.assertFalse(self.anlage.sudo()[weg])
                self.assertTrue(self.anlage.sudo()[bleibt])
        # andere Felder (z. B. Amtsleitungen) lassen beide Geheimnisse stehen
        self.anlage.write({'asterisk_ami_secret': AMI_SECRET, 'asterisk_cdr_passwort': CDR_PASSWORT})
        manager.write({'asterisk_amtsleitungen': 'trunk9', 'asterisk_cdr_tabelle': 'cdr'})
        self.assertTrue(self.anlage.sudo().asterisk_ami_secret_enc)
        self.assertTrue(self.anlage.sudo().asterisk_cdr_passwort_enc)
        # Systemverwaltung: Geheimnisse bleiben bei TLS- und Portwechsel
        self.anlage.write({'asterisk_ami_tls': True, 'asterisk_ami_port': 5038, 'asterisk_cdr_tls': True})
        self.assertTrue(self.anlage.sudo().asterisk_ami_secret_enc)
        self.assertTrue(self.anlage.sudo().asterisk_cdr_passwort_enc)

    def test_host_bereinigt(self):
        self.anlage.write({'asterisk_ami_host': '  pbx.example.invalid  ', 'asterisk_cdr_host': '   '})
        self.assertEqual(self.anlage.asterisk_ami_host, 'pbx.example.invalid')
        self.assertFalse(self.anlage.asterisk_cdr_host)

    def test_ungueltige_werte(self):
        faelle = [
            {'asterisk_ami_host': 'http://x'},
            {'asterisk_ami_host': 'a b'},
            {'asterisk_ami_host': 'x\r\nAction: Command'},
            {'asterisk_ami_host': 'benutzer@pbx.example.invalid'},
            {'asterisk_ami_host': 'fe80::1%x\r\nAction: Command'},
            {'asterisk_cdr_host': 'fe80::1%a b'},
            {'asterisk_cdr_host': 'cdr.example.invalid/db'},
            {'asterisk_ami_port': 0},
            {'asterisk_ami_port': 65536},
            {'asterisk_cdr_port': -1},
            {'asterisk_cdr_tabelle': 'cdr; drop'},
            {'asterisk_cdr_tabelle': 'a.b.c'},
            {'asterisk_cdr_datenbank': 'asterisk cdr'},
            {'asterisk_cdr_benutzer': "x' OR '1"},
            {'asterisk_cdr_benutzer': 'cdr leser'},
            {'asterisk_cdr_benutzer': 'cdr\rleser'},
            {'asterisk_cdr_benutzer': 'cdr\nleser'},
            {'asterisk_cdr_benutzer': 'cdr;leser'},
            {'asterisk_cdr_benutzer': 'a' * 81},
            {'asterisk_ami_benutzer': 'odoo\r\nAction: Command'},
            {'asterisk_amtsleitungen': 'trunk1\ntr unk'},
            {'asterisk_amtsleitungen': 'a' * 81},
            {'asterisk_ami_tls_ca': 'kein Zertifikat'},
        ]
        for werte in faelle:
            with self.subTest(werte=werte), self.assertRaises(ValidationError):
                with self.env.cr.savepoint():
                    self.anlage.write(werte)

    def test_gueltige_werte(self):
        self.anlage.write({
            'asterisk_ami_host': '192.168.1.10', 'asterisk_cdr_host': 'fd00::5', 'asterisk_ami_port': 5039,
            'asterisk_cdr_tabelle': 'public.cdr', 'asterisk_cdr_datenbank': 'asteriskcdrdb',
            'asterisk_cdr_benutzer': 'cdr_leser', 'asterisk_ami_benutzer': 'odoo-ami',
            'asterisk_amtsleitungen': 'trunk_1\n\n  sip.provider-2  \n',
        })
        self.assertEqual(self.anlage._asterisk_amt(), frozenset({'trunk_1', 'sip.provider-2'}))

    def test_cdr_benutzer_wie_ami_benutzer(self):
        for name in ('wbvoip-cdr', 'cdr.leser', 'cdr_leser@host', 'a' * 80):
            with self.subTest(name=name):
                self.anlage.write({'asterisk_cdr_benutzer': name})
                self.assertEqual(self.anlage.asterisk_cdr_benutzer, name)
        # Datenbank und Tabelle bleiben streng (kein Bindestrich)
        for werte in ({'asterisk_cdr_datenbank': 'cdr-db'}, {'asterisk_cdr_tabelle': 'cdr-tabelle'}):
            with self.subTest(werte=werte), self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.anlage.write(werte)

    def test_amt_leer(self):
        self.anlage.asterisk_amtsleitungen = False
        self.assertEqual(self.anlage._asterisk_amt(), frozenset())

    def test_cdr_port_onchange(self):
        anlage = self._neu(asterisk_cdr_typ='mysql')
        anlage.asterisk_cdr_typ = 'postgresql'
        anlage._onchange_asterisk_cdr_typ()
        self.assertEqual(anlage.asterisk_cdr_port, 5432)
        anlage.asterisk_cdr_typ = 'mysql'
        anlage._onchange_asterisk_cdr_typ()
        self.assertEqual(anlage.asterisk_cdr_port, 3306)

    def test_ami_port_onchange(self):
        anlage = self._neu()
        # TLS aus: 5039 (Standard mit TLS) wird zu 5038
        anlage.asterisk_ami_tls = False
        anlage._onchange_asterisk_ami_tls()
        self.assertEqual(anlage.asterisk_ami_port, 5038)
        anlage.asterisk_ami_tls = True
        anlage._onchange_asterisk_ami_tls()
        self.assertEqual(anlage.asterisk_ami_port, 5039)
        # eigener Port bleibt
        anlage.asterisk_ami_port = 15038
        anlage.asterisk_ami_tls = False
        anlage._onchange_asterisk_ami_tls()
        self.assertEqual(anlage.asterisk_ami_port, 15038)

    def test_formular_warnt_ohne_tls(self):
        arch = self.env['wb.voip.anlage'].get_view(view_type='form')['arch']
        for text, bedingung in (
                ('Without TLS the AMI login and all forwarding targets travel unprotected. Switch TLS on.',
                 "adapter_typ != 'asterisk' or asterisk_ami_tls"),
                ('Without TLS the CDR password can be intercepted (MySQL caching_sha2 fetches the server key '
                 'unprotected).', "adapter_typ != 'asterisk' or not asterisk_cdr_host or asterisk_cdr_tls")):
            with self.subTest(text=text):
                self.assertIn(text, arch)
                self.assertIn(bedingung, arch)

    def test_tz_nur_system(self):
        with self.assertRaises(AccessError):
            self.anlage.with_user(self.user_manager).write({'asterisk_tz': 'UTC'})
        self.anlage.write({'asterisk_tz': 'UTC'})
        self.assertEqual(self.anlage.asterisk_tz, 'UTC')

    def test_loopback_parameter(self):
        parameter = self.env['ir.config_parameter'].sudo()
        # AsteriskCase gibt Loopback für den Fake frei: hier vom ungesetzten Parameter aus prüfen
        parameter.set_param('wb_voip_asterisk.loopback_erlaubt', False)
        self.assertFalse(self.anlage._asterisk_loopback_erlaubt())
        parameter.set_param('wb_voip_asterisk.loopback_erlaubt', '1')
        self.assertTrue(self.anlage._asterisk_loopback_erlaubt())
        parameter.set_param('wb_voip_asterisk.loopback_erlaubt', 'ja')
        self.assertFalse(self.anlage._asterisk_loopback_erlaubt())
