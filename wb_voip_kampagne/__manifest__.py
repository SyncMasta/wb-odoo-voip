{
    'name': 'WB VoIP Campaigns',
    'version': '19.0.1.1.0',
    'category': 'Productivity/VoIP',
    'summary': 'Call lists with power and preview dialer for the WB VoIP softphone',
    'description': """
WB VoIP Campaigns
=================
Call lists built from CRM filters, handed out lead by lead to agents (power and preview dialer),
with call scripts, callbacks, consent checks and seller assignment.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'depends': ['wb_voip_skript'],
    'data': [
        'security/wb_voip_kampagne_security.xml',
        'security/ir.model.access.csv',
        'data/einwilligungsart_data.xml',
        'data/benutzer.xml',
        'data/wb_voip_kampagne_cron.xml',
        'views/crm_lead_views.xml',
        'views/menu.xml',
        'views/sperrliste_views.xml',
        'views/liste_views.xml',
        'views/statistik_views.xml',
        'views/res_users_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'wb_voip_kampagne/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'wb_voip_kampagne/static/tests/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
