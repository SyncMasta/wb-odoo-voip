{
    'name': 'WB VoIP PBX adapters',
    'version': '19.0.1.0.0',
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
    'depends': ['wb_voip'],
    'external_dependencies': {'python': ['phonenumbers']},
    'data': [],
    'installable': True,
    'application': False,
    'auto_install': False,
}
