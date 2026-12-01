from odoo.addons.wb_voip.tests.common import WbVoipCase

# Erfundene Werte: kein echter Host, keine echten Zugangsdaten
AMI_HOST = 'pbx.example.invalid'
CDR_HOST = 'cdr.example.invalid'
AMI_SECRET = 'geheim-123'
CDR_PASSWORT = 'cdr-geheim-456'


class AsteriskCase(WbVoipCase):
    """Base class: PBX with Asterisk access (AMI and CDR database), never real network."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.anlage.write({
            'adapter_typ': 'asterisk', 'adapter_aktiv': True,
            'asterisk_ami_host': AMI_HOST, 'asterisk_ami_benutzer': 'odoo',
            'asterisk_ami_secret': AMI_SECRET,
            'asterisk_cdr_typ': 'mysql', 'asterisk_cdr_host': CDR_HOST,
            'asterisk_cdr_benutzer': 'odoo_cdr', 'asterisk_cdr_passwort': CDR_PASSWORT,
            'asterisk_amtsleitungen': 'trunk1\nprovider-2\n',
        })
