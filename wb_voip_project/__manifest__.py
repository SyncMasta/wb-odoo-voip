{
    'name': 'WB VoIP Project',
    'version': '19.0.1.0.0',
    'category': 'Productivity/VoIP',
    'summary': 'Favourite groups of the softphone with the customers of projects',
    'description': """
WB VoIP Project
===============
Bridge between WB VoIP and Project: dynamic favourite groups with the customers of projects and
of their tasks.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'depends': ['wb_voip', 'project'],
    'data': [
        'views/wb_voip_favorit_gruppe_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
