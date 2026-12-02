{
    'name': 'WB VoIP PBX adapters',
    'version': '19.0.1.0.1',
    'category': 'Productivity/VoIP',
    'summary': 'PBX-neutral quick keys and call list reconciliation for WB VoIP',
    'description': """
WB VoIP PBX adapters
====================
PBX-neutral layer of WB VoIP: quick keys (call forwarding, do not disturb, voicemail) and the reconciliation
of the PBX call list. The PBX specific part lives in adapter modules that implement the contract
``wb.voip.adapter``.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    # braucht wb_voip ab 19.0.9.2.0 (Kennziffern mit # im SIP-Ziel als %23); Odoo prüft keine Versionen
    'depends': ['wb_voip'],
    'external_dependencies': {'python': ['phonenumbers']},
    'data': [
        'security/ir.model.access.csv',
        'data/tasten_data.xml',
        'data/kennziffern_vorlagen.xml',
        'data/ir_cron.xml',
        'views/wb_voip_anlage_views.xml',
        'views/wb_voip_taste_views.xml',
        'views/wb_voip_geraet_views.xml',
        'views/res_users_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'wb_voip_anlagen/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'wb_voip_anlagen/static/tests/**/*',
        ],
    },
    # Übernimmt bei der Erstinstallation den Bestand von wb_voip_ansitel 19.0.2.x (hooks.py)
    'pre_init_hook': 'pre_init_hook',
    'post_init_hook': 'post_init_hook',
    'installable': True,
    'application': False,
    'auto_install': False,
}
