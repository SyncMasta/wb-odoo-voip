"""Steerable fake provider for the job flow tests (no network).

The fake is registered only inside a test: it adds the adapter codes ``fake`` (transcription) and
``fake_zf`` (summary) to the selection of ``wb.voip.transkript.anbieter.code`` and maps them in
``_adapter_modell`` to the base adapter models, whose methods it patches with its own answers.
Real adapters are separate models; the fake deliberately runs through the base classes so that
their defaults (format, duration, key helper) are exercised too.
"""
from unittest.mock import patch

from odoo.addons.wb_voip_transkript.models.adapter import TranskriptFehler

ADAPTER = 'wb.voip.transkript.adapter'
ZUSAMMENFASSER = 'wb.voip.zusammenfassung.adapter'
CODE = 'fake'
CODE_ZUSAMMENFASSER = 'fake_zf'


class FakeTranskriptAdapter:
    """Answers of the fake provider; lists are consumed in order, empty lists give the default."""

    _name = 'wb.voip.transkript.adapter.test'

    def __init__(self):
        self.faehigkeiten = {'kanaele', 'webhook', 'loeschen'}
        # str (extern_id) oder Ausnahme; leer → 'fake-<auftrag_id>'
        self.senden_folge = []
        # 'wartet'/'fertig' oder Ausnahme; leer → 'fertig'
        self.status_folge = []
        self.ergebnis = {
            'sprache': 'de',
            'segmente': [
                {'spur': '0', 'start': 0.0, 'ende': 2.5, 'text': 'Guten Tag'},
                {'spur': '1', 'start': 2.6, 'ende': 4.0, 'text': 'Hallo'},
            ],
            'text': 'Guten Tag Hallo',
        }
        # Antwort des Zusammenfassers: dict oder Ausnahme
        self.zusammenfassung = {
            'zusammenfassung_html': '<p>Kurz besprochen</p>',
            'aufgaben': [{'titel': 'Angebot senden', 'notiz': '', 'faellig_in_tagen': 3, 'fuer': 'ich'}],
            'themen': ['Angebot'],
        }
        # Ausnahme für _loeschen oder None
        self.loeschen_fehler = None
        self.aufrufe = {'senden': [], 'status': [], 'ergebnis': [], 'loeschen': [], 'zusammenfassen': []}

    def starten(self, case):
        """Install the fake for ``case`` (patches end with the test)."""
        env = case.env
        Anbieter = type(env['wb.voip.transkript.anbieter'])
        Adapter = type(env[ADAPTER])
        Zusammenfasser = type(env[ZUSAMMENFASSER])
        feld = Anbieter._fields['code']
        codes = {CODE: 'Fake', CODE_ZUSAMMENFASSER: 'Fake summary'}
        fake = self

        def _senden(adapter, auftrag, spuren, mimetype):
            # wie ein echter Adapter: Schlüssel zuerst (wirft TranskriptFehler bei unlesbarem Schlüssel)
            adapter._schluessel(auftrag.anbieter_id)
            fake.aufrufe['senden'].append((auftrag.id, spuren, mimetype))
            antwort = fake.senden_folge.pop(0) if fake.senden_folge else 'fake-%d' % auftrag.id
            if isinstance(antwort, Exception):
                raise antwort
            return antwort

        def _status(adapter, auftrag):
            fake.aufrufe['status'].append(auftrag.id)
            antwort = fake.status_folge.pop(0) if fake.status_folge else 'fertig'
            if isinstance(antwort, Exception):
                raise antwort
            return antwort

        def _ergebnis(adapter, auftrag):
            fake.aufrufe['ergebnis'].append(auftrag.id)
            return dict(fake.ergebnis)

        def _loeschen(adapter, auftrag):
            fake.aufrufe['loeschen'].append(auftrag.extern_id)
            if fake.loeschen_fehler:
                raise fake.loeschen_fehler

        def _webhook_pruefen(adapter, anbieter, anfrage):
            daten = anfrage.get_json_data() if anfrage.httprequest.mimetype == 'application/json' else {}
            kennung = daten.get('id') if isinstance(daten, dict) else None
            return kennung if isinstance(kennung, str) else None

        def _zusammenfassen(adapter, anbieter, text, kontext):
            fake.aufrufe['zusammenfassen'].append((text, kontext))
            if isinstance(fake.zusammenfassung, Exception):
                raise fake.zusammenfassung
            return adapter._antwort_pruefen(fake.zusammenfassung)

        patches = [
            patch.object(feld, 'selection', list(codes.items())),
            # _selection prüft die Werte beim Schreiben
            patch.object(feld, '_selection', codes),
            patch.object(Anbieter, '_adapter_modell',
                         lambda anbieter: {CODE: ADAPTER, CODE_ZUSAMMENFASSER: ZUSAMMENFASSER}),
            patch.object(Adapter, '_faehigkeiten', lambda adapter, anbieter: frozenset(fake.faehigkeiten)),
            patch.object(Adapter, '_senden', _senden),
            patch.object(Adapter, '_status', _status),
            patch.object(Adapter, '_ergebnis', _ergebnis),
            patch.object(Adapter, '_loeschen', _loeschen),
            patch.object(Adapter, '_webhook_pruefen', _webhook_pruefen),
            patch.object(Zusammenfasser, '_zusammenfassen', _zusammenfassen),
        ]
        for patcher in patches:
            patcher.start()
            case.addCleanup(patcher.stop)
        return self


def voruebergehend(text='HTTP 503'):
    return TranskriptFehler('voruebergehend', text)


def dauerhaft(text='HTTP 401'):
    return TranskriptFehler('dauerhaft', text)
