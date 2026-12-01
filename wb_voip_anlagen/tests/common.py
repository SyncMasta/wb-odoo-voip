from datetime import datetime

from odoo import fields, models
from odoo.orm import model_classes
from odoo.tests import TransactionCase

from odoo.addons.wb_voip.tests.common import WbVoipCase

from ..tools import cache

TEST_TYP = 'test'
TEST_MODELL = 'wb.voip.adapter.test'


class FakeAnlage:
    """In-memory PBX behind the test adapter: extensions, forwarding, DND, voicemail, call groups.

    ``peers``: ``(kennung, name, interne Nummer)``; ``zugaenge``: voicemail access per user id;
    ``fehler``: exception raised by the calls (all, or only those in ``fehler_bei``); ``aufrufe``:
    every contract call as ``(methode, werte)``.
    """

    def __init__(self):
        self.faehigkeiten = {'weiterleitung', 'anrufschutz', 'anrufbeantworter', 'geraete', 'anrufliste',
                             'intern'}
        self.peers = [(7, 'Tel100', '100'), (8, 'Tel101', '101')]
        self.fw = {7: None, 8: None}
        self.dnd = {7: False, 8: False}
        self.zugaenge = {}
        self.ab = {}
        self.gruppen = []
        self.fehler = None
        self.fehler_bei = set()
        self.aufrufe = []

    def ab_fuer(self, zugang):
        return self.ab.setdefault(zugang, {'an': False, 'sofort': True, 'nach_rufzeit': False, 'sekunden': '60'})

    def anzahl(self, methode):
        return sum(1 for name, _werte in self.aufrufe if name == methode)

    def letzte(self, methode):
        return [werte for name, werte in self.aufrufe if name == methode][-1]

    def aufruf(self, methode, **werte):
        self.aufrufe.append((methode, werte))
        if self.fehler and (not self.fehler_bei or methode in self.fehler_bei):
            raise self.fehler


class WbVoipAdapterTest(models.AbstractModel):
    """Test adapter: answers from the ``FakeAnlage`` in ``FAKE``; without one only ``_faehigkeiten``.

    ``_register = False`` keeps the class out of the module's model list: it never reaches a registry on
    its own, only ``adapter_registrieren`` adds it, and only while a test class runs.
    """

    _register = False
    _module = 'wb_voip_anlagen'
    _name = TEST_MODELL
    _inherit = ['wb.voip.adapter']
    _description = 'PBX adapter (test)'

    FAEHIGKEITEN = frozenset()
    FAKE = None

    def _fake_holen(self):
        fake = type(self).FAKE
        if fake is None:
            raise NotImplementedError
        return fake

    def _faehigkeiten(self, anlage):
        fake = type(self).FAKE
        return set(type(self).FAEHIGKEITEN) if fake is None else set(fake.faehigkeiten)

    def _verbindung_testen(self, anlage):
        self._fake_holen().aufruf('_verbindung_testen')
        return 'ok'

    def _nebenstelle_kennung(self, anlage, nebenstelle):
        fake = self._fake_holen()
        fake.aufruf('_nebenstelle_kennung', nebenstelle=nebenstelle)
        nebenstelle = (nebenstelle or '').strip()
        for kennung, name, intern in fake.peers:
            if nebenstelle and nebenstelle in (intern, name):
                return kennung
        return None

    def _interne_nummer(self, anlage, kennung):
        fake = self._fake_holen()
        fake.aufruf('_interne_nummer', kennung=kennung)
        return next((intern for k, _name, intern in fake.peers if k == kennung), None)

    def _ist_intern(self, anlage, nummer):
        fake = self._fake_holen()
        fake.aufruf('_ist_intern', nummer=nummer)
        nummer = (nummer or '').strip()
        return nummer if any(intern == nummer for _k, _name, intern in fake.peers) else None

    def _weiterleitung_lesen(self, anlage, kennung):
        fake = self._fake_holen()
        fake.aufruf('_weiterleitung_lesen', kennung=kennung)
        return fake.fw.get(kennung)

    def _weiterleitung_setzen(self, anlage, kennung, ziel):
        fake = self._fake_holen()
        fake.aufruf('_weiterleitung_setzen', kennung=kennung, ziel=ziel)
        fake.fw[kennung] = ziel or None

    def _anrufschutz_lesen(self, anlage, kennung):
        fake = self._fake_holen()
        fake.aufruf('_anrufschutz_lesen', kennung=kennung)
        return bool(fake.dnd.get(kennung))

    def _anrufschutz_setzen(self, anlage, kennung, an):
        fake = self._fake_holen()
        fake.aufruf('_anrufschutz_setzen', kennung=kennung, an=an)
        fake.dnd[kennung] = an

    def _ab_zugang(self, user):
        fake = self._fake_holen()
        fake.aufruf('_ab_zugang', user=user.id)
        return fake.zugaenge.get(user.id)

    def _ab_lesen(self, anlage, zugang):
        fake = self._fake_holen()
        fake.aufruf('_ab_lesen', zugang=zugang)
        return dict(fake.ab_fuer(zugang))

    def _ab_setzen(self, anlage, zugang, an, modus, sekunden, daten=None):
        fake = self._fake_holen()
        fake.aufruf('_ab_setzen', zugang=zugang, an=an, modus=modus, sekunden=sekunden)
        ab = fake.ab_fuer(zugang)
        ab['an'] = an
        if an:
            ab['sofort'] = modus != 'nach_rufzeit'
            ab['nach_rufzeit'] = modus == 'nach_rufzeit'
            if modus == 'nach_rufzeit':
                ab['sekunden'] = str(int(sekunden))

    def _geraete(self, anlage):
        fake = self._fake_holen()
        fake.aufruf('_geraete')
        return [{'peer_name': name, 'name': name, 'nebenstelle': intern} for _k, name, intern in fake.peers]

    def _anrufgruppen(self, anlage, von_utc, bis_utc):
        fake = self._fake_holen()
        fake.aufruf('_anrufgruppen', anlage=anlage.id, von=von_utc, bis=bis_utc)
        ergebnis = fake.gruppen(anlage, von_utc, bis_utc) if callable(fake.gruppen) else fake.gruppen
        # Gruppen ohne lesbaren Beginn (kaputte Daten) reicht der Test-Adapter unverändert weiter
        return [dict(g) for g in ergebnis if not isinstance(g.get('beginn'), datetime)
                or von_utc <= g['beginn'] <= bis_utc]


class WbVoipAnlageTest(models.Model):
    """Announces the test adapter in ``adapter_typ``, as a real adapter module does."""

    _register = False
    _module = 'wb_voip_anlagen'
    _inherit = ['wb.voip.anlage']
    _name = 'wb.voip.anlage'

    adapter_typ = fields.Selection(selection_add=[(TEST_TYP, 'Test')], ondelete={TEST_TYP: 'set null'})

    def _wb_voip_adapter_modell(self):
        return {**super()._wb_voip_adapter_modell(), TEST_TYP: TEST_MODELL}


def adapter_registrieren(cls):
    """Add the test adapter and the selection value to the registry of test class ``cls``.

    The clean-up is registered first: if the set-up fails halfway, Odoo still restores the registry.
    """
    registry = cls.registry
    anlage_cls = registry['wb.voip.anlage']
    alte_basen = anlage_cls._base_classes__
    adapter_cls = registry['wb.voip.adapter']

    def zurueck():
        # sicher auch bei halb durchgeführtem Aufbau: nur zurücknehmen, was da ist
        WbVoipAdapterTest.FAKE = None
        registry.models.pop(TEST_MODELL, None)
        adapter_cls._inherit_children.discard(TEST_MODELL)
        anlage_cls._base_classes__ = alte_basen
        anlage_cls._setup_done__ = False
        registry._setup_models__(cls.cr, ['wb.voip.anlage'])
    cls.addClassCleanup(zurueck)
    model_classes.add_to_registry(registry, WbVoipAdapterTest)
    model_classes.add_to_registry(registry, WbVoipAnlageTest)
    registry._setup_models__(cls.cr, [TEST_MODELL, 'wb.voip.anlage'])


class AdapterCase(TransactionCase):
    """Registers the test adapter and the selection value for the test class, and removes both afterwards.

    The classes are not part of the module (see ``_register``), so a production database never
    contains the test adapter.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        adapter_registrieren(cls)
        cls.anlage = cls.env['wb.voip.anlage'].create({
            'name': 'Adapter PBX', 'sip_domain': 'adapter.example.test', 'ws_url': 'wss://adapter.example.test/ws'})


class FakeAdapterCase(WbVoipCase):
    """WB VoIP users on a PBX with the test adapter (switched on) and a fresh ``FakeAnlage`` per test."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        adapter_registrieren(cls)
        cls.anlage.write({'adapter_typ': TEST_TYP, 'adapter_aktiv': True})

    def setUp(self):
        super().setUp()
        cache.cache_leeren()
        self.addCleanup(cache.cache_leeren)
        self.fake = FakeAnlage()
        WbVoipAdapterTest.FAKE = self.fake
        self.addCleanup(setattr, WbVoipAdapterTest, 'FAKE', None)
