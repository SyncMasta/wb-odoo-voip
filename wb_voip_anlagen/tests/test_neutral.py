import os
import re

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path

MODUL = 'wb_voip_anlagen'
# Nur der einmalige Umzug aus dem Ansitel-Modul darf es beim Namen nennen (Datenübernahme)
UMZUG = {'hooks.py', os.path.join('tests', 'test_umzug.py'), os.path.join('tests', 'test_neutral.py')}
XML_KOMMENTAR = re.compile(r'<!--.*?-->', re.S)
PY_KOMMENTAR = re.compile(r'#.*$', re.M)


@tagged('wb_voip_anlagen', 'post_install', '-at_install')
class TestNeutral(TransactionCase):
    """The PBX-neutral layer knows no PBX type: no "ansitel" outside the migration and comments."""

    def test_kein_ansitel(self):
        wurzel = os.path.dirname(file_path(f'{MODUL}/__manifest__.py'))
        treffer = []
        for ordner, _unter, dateien in os.walk(wurzel):
            if '__pycache__' in ordner:
                continue
            for name in dateien:
                pfad = os.path.join(ordner, name)
                relativ = os.path.relpath(pfad, wurzel)
                if relativ in UMZUG or not name.endswith(('.py', '.xml', '.js', '.csv', '.po', '.pot', '.scss')):
                    continue
                with open(pfad, encoding='utf-8') as datei:
                    text = datei.read()
                if name.endswith('.xml'):
                    text = XML_KOMMENTAR.sub('', text)
                elif name.endswith('.py'):
                    text = PY_KOMMENTAR.sub('', text)
                elif name.endswith(('.po', '.pot')):
                    # Übersetzungs-Kommentare (#. #: …) nennen Dateien und Herkunft
                    text = '\n'.join(z for z in text.splitlines() if not z.startswith('#'))
                if re.search('ansitel', text, re.I):
                    treffer.append(relativ)
        self.assertEqual(treffer, [])
