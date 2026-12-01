from odoo.tests import tagged

from odoo.addons.wb_voip_ansitel.models import ansitel_api

from .common import PEERS
from .test_tasten import TastenCase

HINWEIS_UNBEKANNT = 'Internal extension unknown – please ask the system administrators.'


@tagged('wb_voip_ansitel', 'post_install', '-at_install')
class TestInterneWeiterleitung(TastenCase):
    """Internal forwarding over the REST interface: only the internal number of a peer, one peer list.

    The PBX-neutral checks are tested in ``wb_voip_anlagen`` against the test adapter.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # ohne Handy-Taste: deren Hinweis („Mein Handy“ fehlt) stünde sonst vor dem eigenen
        cls.taste_mein.active = False
        cls.taste_intern = cls.env['wb.voip.taste'].create({
            'name': '→ Zentrale', 'art': 'weiterleitung', 'ziel_art': 'intern', 'ziel': '101',
            'sequence': 5})

    # --- Lesen und Schalten ---

    def test_peer_nebenstelle_schalten(self):
        zustand = self.zustand()
        self.assertIs(self.aktiv(zustand)['→ Zentrale'], False)
        zustand = self.schalten(self.taste_intern)
        # unverändert gewählt, keine 00-/E.164-Umwandlung
        self.assertEqual(self.fake.letzte('setcallfordwardingonpeer')['destination'], '101')
        self.assertEqual(self.fake.fw[7], '101')
        self.assertIs(self.aktiv(zustand)['→ Zentrale'], True)
        self.assertFalse(zustand['fremde_weiterleitung'])
        self.assertTrue(zustand['umgeleitet'])
        zustand = self.schalten(self.taste_intern)
        self.assertIsNone(self.fake.fw[7])
        self.assertIs(self.aktiv(zustand)['→ Zentrale'], False)

    def test_unbekannte_nebenstelle(self):
        self.taste_intern.write({'ziel': '555'})
        zustand = self.zustand()
        self.assertIsNone(self.aktiv(zustand)['→ Zentrale'])
        self.assertEqual(zustand['fehler'], HINWEIS_UNBEKANNT)
        zustand = self.schalten(self.taste_intern)
        self.assertEqual(zustand['fehler'], HINWEIS_UNBEKANNT)
        self.assertEqual(self.fake.anzahl('setcallfordwardingonpeer'), 0)
        self.assertIsNone(self.aktiv(zustand)['→ Zentrale'])

    # --- Abgleich nur über die interne Nummer, eine Peer-Liste je Anlage ---

    def test_numerischer_geraetename_kein_internes_ziel(self):
        # Gerätename 555 mit interner Nummer 105: nur 105 ist ein internes Ziel
        self.fake.peers = PEERS['data'] + [{'pk_peerId': 9, 'peerInternalCallerId': '105', 'peerName': '555'}]
        self.fake.fw[9] = None
        self.taste_intern.write({'ziel': '555'})
        zustand = self.schalten(self.taste_intern)
        self.assertEqual(zustand['fehler'], HINWEIS_UNBEKANNT)
        self.assertEqual(self.fake.anzahl('setcallfordwardingonpeer'), 0)
        self.taste_intern.write({'ziel': '105'})
        self.schalten(self.taste_intern)
        self.assertEqual(self.fake.fw[7], '105')

    def test_eigene_interne_nummer_als_fremder_geraetename(self):
        # A pflegt den Gerätenamen Tel100 (interne Nummer 100); ein anderer Peer heißt „100“
        self.fake.peers = [{'pk_peerId': 9, 'peerInternalCallerId': '109', 'peerName': '100'}] + PEERS['data']
        self.fake.fw[9] = None
        self.user_a.write({'wb_voip_nebenstelle': 'Tel100'})
        self.taste_intern.write({'ziel': '100'})
        zustand = self.schalten(self.taste_intern)
        self.assertIn('own extension', zustand['fehler'])
        self.assertEqual(self.fake.anzahl('setcallfordwardingonpeer'), 0)

    def test_eine_peer_liste_je_anlage(self):
        self.anlage.write({'interne_ziele': '600'})
        self.env['wb.voip.taste'].create({
            'name': '→ Gruppe', 'art': 'weiterleitung', 'ziel_art': 'intern', 'ziel': '600', 'sequence': 6})
        zustand = self.zustand()
        self.assertFalse(zustand['fehler'])
        self.assertEqual(self.fake.anzahl('getpeer'), 1)
        self.schalten(self.taste_intern)
        self.assertEqual(self.fake.anzahl('getpeer'), 1)

    def test_rufgruppe_ohne_getpeer(self):
        self.anlage.write({'interne_ziele': '600'})
        ansitel_api.cache_leeren()  # kalter Zwischenspeicher
        Users = self.env['res.users']
        self.assertFalse(Users._wb_voip_intern_pruefen(self.anlage, '100', '600'))
        self.assertEqual(self.fake.anzahl('getpeer'), 0)
        self.assertEqual(Users._wb_voip_intern_pruefen(self.anlage, '600', '600'),
                         'Your own extension cannot be the call forwarding target.')
        self.assertEqual(self.fake.anzahl('getpeer'), 0)
        self.assertFalse(Users._wb_voip_intern_pruefen(self.anlage, '100', '101'))
        self.assertEqual(self.fake.anzahl('getpeer'), 1)
