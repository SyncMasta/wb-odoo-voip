{
    'name': 'WB VoIP Transcripts CRM',
    'version': '19.0.1.0.0',
    'category': 'Productivity/VoIP',
    'summary': 'AI-transcribed calls and tasks on the CRM opportunity',
    'description': """
WB VoIP Transcripts CRM
=======================
Bridge between WB VoIP Transcripts and CRM: the opportunity shows the transcribed calls
(smart button) and receives the tasks suggested from them.
""",
    'author': 'WISSEN BERATUNG (Tobias Wissen)',
    'website': 'https://www.wissen-beratung.de',
    'license': 'OPL-1',
    'depends': ['wb_voip_transkript', 'wb_voip_crm'],
    'data': [
        'views/crm_lead_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': True,
}
