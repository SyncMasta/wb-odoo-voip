{
    'name': 'WB VoIP Asterisk / FreePBX',
    'version': '19.0.1.0.2',
    'category': 'Productivity/VoIP',
    'summary': 'Quick keys, devices and call list reconciliation for Asterisk and FreePBX PBXs',
    'description': """
WB VoIP Asterisk / FreePBX
==========================
Connects WB VoIP to an Asterisk or FreePBX PBX: call forwarding and do not disturb via the
Asterisk Manager Interface (AstDB keys of the standard feature codes), devices from the PJSIP
endpoints and the reconciliation with the call list from the CDR database (MySQL/MariaDB or
PostgreSQL, read-only user). Access data is stored encrypted only. Keys, devices and the
extension per user live in WB VoIP PBX adapters (wb_voip_anlagen).
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    # braucht wb_voip_anlagen ab 19.0.1.0.1 (gemeinsames Laden der Geräte) und wb_voip ab 19.0.10.2.0
    # (Netzprüfung wb_voip.tools.netz); Odoo prüft keine Versionen
    'depends': ['wb_voip_anlagen'],
    # Keine eigenen Python-Abhängigkeiten. PyMySQL ist bewusst nicht aufgeführt: optional, nur für eine
    # CDR-Datenbank unter MySQL/MariaDB
    'data': [
        'views/wb_voip_anlage_views.xml',
    ],
    'images': ['static/description/banner.png'],
    'installable': True,
    'application': False,
    'auto_install': False,
}
