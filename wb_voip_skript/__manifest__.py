{
    'name': 'WB VoIP Call Scripts',
    'version': '19.0.1.2.1',
    'category': 'Productivity/VoIP',
    'summary': 'Guided call scripts for the WB VoIP softphone',
    'description': """
WB VoIP Call Scripts
====================
Editable call scripts (steps, answer options, branching) that guide a conversation in the
WB VoIP softphone and write the result back to the opportunity.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'images': ['static/description/banner.png', 'static/description/skript-gespraech.png',
               'static/description/skript-editor.png'],
    'depends': ['wb_voip_crm'],
    'data': [
        'security/wb_voip_skript_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'data/wb_voip_aktion_data.xml',
        'views/antwort_views.xml',
        'views/crm_lead_views.xml',
        'views/res_partner_views.xml',
        'views/wb_voip_aktion_views.xml',
        'views/skript_views.xml',
        'views/auswertung_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'wb_voip_skript/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'wb_voip_skript/static/tests/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
