from unittest.mock import patch

from odoo.addons.wb_voip.tests.common import WbVoipCase
from odoo.addons.wb_voip_anlagen.tools import cache
from odoo.addons.wb_voip_asterisk.models import asterisk_adapter

from .fake_ami import FakeAmi

# Erfundene Werte: kein echter Host, keine echten Zugangsdaten
AMI_HOST = 'pbx.example.invalid'
CDR_HOST = 'cdr.example.invalid'
AMI_BENUTZER = 'odoo'
AMI_SECRET = 'geheim-123'
CDR_PASSWORT = 'cdr-geheim-456'
# Endpunkte der Fake-Anlage: zwei Nebenstellen, ein benannter Endpunkt, eine Amtsleitung
ENDPUNKTE = ('1001', '1002', 'TelA', 'amt1')


class AsteriskCase(WbVoipCase):
    """Base class: PBX with Asterisk access; the AMI is a local fake (``FakeAmi``), never a real PBX."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fake = FakeAmi(AMI_BENUTZER, AMI_SECRET).start()
        cls.addClassCleanup(cls.fake.stop)
        cls.anlage.write({
            'adapter_typ': 'asterisk', 'adapter_aktiv': True,
            # Der Fake spricht ohne TLS (TLS prüft test_ami eigens); Standard ist TLS an
            'asterisk_ami_host': 'localhost', 'asterisk_ami_port': cls.fake.port, 'asterisk_ami_tls': False,
            'asterisk_cdr_tls': False,
            'asterisk_ami_benutzer': AMI_BENUTZER, 'asterisk_ami_secret': AMI_SECRET,
            'asterisk_cdr_typ': 'mysql', 'asterisk_cdr_host': CDR_HOST,
            'asterisk_cdr_benutzer': 'odoo_cdr', 'asterisk_cdr_passwort': CDR_PASSWORT,
            'asterisk_amtsleitungen': 'amt1\n',
        })
        cls.api = cls.env['wb.voip.asterisk']

    def setUp(self):
        super().setUp()
        # Der Fake läuft auf 127.0.0.1: nur in den Tests freigegeben
        self.env['ir.config_parameter'].sudo().set_param('wb_voip_asterisk.loopback_erlaubt', '1')
        fake = self.fake
        with fake.sperre:
            fake.astdb.clear()
            fake.endpunkte[:] = list(ENDPUNKTE)
            fake.rechte = {'system', 'call'}
            fake.aufrufe.clear()
            fake.roh = b''
            fake.globale.clear()
            fake.stoerungen.clear()
        cache.cache_leeren()
        self.addCleanup(cache.cache_leeren)
        asterisk_adapter._LAMPE_GEWARNT.clear()

    def aktionen(self):
        """Names of all actions the fake received (``Challenge``, ``Login`` … included)."""
        return self.fake.aktionen()

    def anzahl(self, aktion):
        return self.aktionen().count(aktion)

    def lampen_an(self, an=True, profil='freepbx'):
        self.anlage.write({'asterisk_profil': profil, 'asterisk_geraetestatus': an})


class AsteriskTastenCase(AsteriskCase):
    """User A with extension 1001 on the Asterisk PBX, own test keys, valid licence, no key cache."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a.write({'wb_voip_sip_benutzer': '1001', 'wb_voip_nebenstelle': '1001'})
        Taste = cls.env['wb.voip.taste']
        Taste.search([]).write({'active': False})
        cls.taste_handy = Taste.create({
            'name': '→ Handy', 'art': 'weiterleitung', 'ziel': '+49 152 28817386', 'sequence': 1})
        cls.taste_dnd = Taste.create({'name': 'Nicht stören', 'art': 'anrufschutz', 'sequence': 2})
        cls.taste_ab = Taste.create({'name': 'AB', 'art': 'anrufbeantworter', 'sequence': 3})

    def setUp(self):
        super().setUp()
        self._lizenz_gueltig()
        # Zwischenspeicher der Tasten aus: die Tests ändern die Anlage zwischen zwei Abfragen
        patcher = patch.object(cache, 'TASTEN_CACHE_SEKUNDEN', 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    def als(self, benutzer=None):
        return self.env['res.users'].with_user(benutzer or self.user_a)

    @staticmethod
    def aktiv(zustand):
        return {t['name']: t['aktiv'] for t in zustand['tasten']}

    def zustand(self, benutzer=None):
        return self.als(benutzer).wb_voip_tasten_zustand()

    def schalten(self, taste, an=None, benutzer=None):
        return self.als(benutzer).wb_voip_taste_schalten(taste.id, an)
