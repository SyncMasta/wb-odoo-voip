{
    'name': 'WB VoIP HR',
    'version': '19.0.1.0.0',
    'category': 'Productivity/VoIP',
    'summary': 'Favourite groups of the softphone by department',
    'description': """
WB VoIP HR
==========
Bridge between WB VoIP and Employees: dynamic favourite groups with the colleagues of one or
more departments.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'depends': ['wb_voip', 'hr'],
    'data': [
        'views/wb_voip_favorit_gruppe_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
