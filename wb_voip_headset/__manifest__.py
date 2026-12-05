{
    'name': 'WB VoIP Headset',
    'version': '19.0.1.0.1',
    'category': 'Productivity/VoIP',
    'summary': 'USB headset buttons (hook, mute, flash) for the WB VoIP softphone via WebHID',
    'description': """
WB VoIP Headset
===============
Answer, hang up, mute and hold with the buttons of a USB headset (HID Telephony) and show ring,
off-hook and mute on the headset LEDs. Uses WebHID in Chrome and Edge.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'depends': ['wb_voip'],
    'data': [
        'views/res_users_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'wb_voip_headset/static/src/**/*',
        ],
        'web.assets_unit_tests': [
            'wb_voip_headset/static/tests/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
