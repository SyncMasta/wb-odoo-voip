{
    'name': 'WB VoIP Transcripts',
    'version': '19.0.1.1.1',
    'category': 'Productivity/VoIP',
    'summary': 'Call recording with consent, transcription and summary for the WB VoIP softphone',
    'description': """
WB VoIP Transcripts
===================
Records calls in the WB VoIP softphone only with documented consent, has them transcribed and
summarised by a configurable provider and stores the result at the call log.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    # braucht wb_voip ab 19.0.10.3.0 (Lizenzcode VTRS, Haken vor Mehrparteien, Netzprüfung wb_voip.tools.netz);
    # Odoo prüft keine Versionen
    'depends': ['wb_voip', 'wb_license_client'],
    'data': [
        'security/wb_voip_transkript_security.xml',
        'security/ir.model.access.csv',
        'views/anbieter_views.xml',
        'views/auftrag_views.xml',
        'views/wb_voip_protokoll_views.xml',
        'views/res_partner_views.xml',
        'views/res_users_views.xml',
        'views/res_config_settings_views.xml',
        'views/einstellungen_assistent_views.xml',
        'views/menu.xml',
        'data/ansage_data.xml',
        'data/ir_cron.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'wb_voip_transkript/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'wb_voip_transkript/static/tests/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
