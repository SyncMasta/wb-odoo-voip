"""Which fields of opportunities and contacts a script question may write its answer to."""

MODELLE = ('crm.lead', 'res.partner')

# Feldarten je Fragetyp; Mehrfachauswahl wird als Text geschrieben
FELDARTEN = {
    'text': frozenset({'char', 'text'}),
    'zahl': frozenset({'integer', 'float', 'monetary'}),
    'datum': frozenset({'date'}),
    'janein': frozenset({'boolean'}),
    'auswahl': frozenset({'char', 'selection', 'many2one'}),
    'mehrfach': frozenset({'char', 'text'}),
}

# Technische, rechte- oder firmenbezogene Felder: nie aus einem Gespräch beschreiben
GESPERRT = frozenset({
    'id', 'display_name', 'company_id', 'user_id', 'active',
    # Struktur von Kontakten und Vorgängen (Firma/Person, Hierarchie, Stufe, Team, Wahrscheinlichkeit)
    'is_company', 'company_type', 'type', 'parent_id', 'commercial_partner_id',
    'probability', 'automated_probability', 'stage_id', 'team_id', 'won_status', 'lost_reason_id',
})
GESPERRT_ANFANG = ('password', 'message_', 'activity_', 'create_', 'write_')
GESPERRT_ENDE = ('_token',)
# Einzige erlaubte Verknüpfungen (Auswahl eines Landes bzw. Bundeslandes)
ERLAUBTE_VERKNUEPFUNG = frozenset({'res.country', 'res.country.state'})


def erlaubt(env, modell, feld, typ=None):
    """Return whether answers may be written to field ``feld`` of ``modell``.

    Allowed are stored, writable fields without ``groups`` outside the block list; relations only as
    Many2one to countries/states. With ``typ`` (question type) the field type must match as well.
    """
    if modell not in MODELLE or modell not in env or not isinstance(feld, str):
        return False
    if (feld in GESPERRT or feld.startswith(GESPERRT_ANFANG) or feld.endswith(GESPERRT_ENDE)
            or feld.startswith('_')):
        return False
    definition = env[modell]._fields.get(feld)
    if definition is None or not definition.store or definition.readonly or definition.groups:
        return False
    if definition.relational and not (
            definition.type == 'many2one' and definition.comodel_name in ERLAUBTE_VERKNUEPFUNG):
        return False
    if definition.type not in set().union(*FELDARTEN.values()):
        return False
    if typ is not None:
        return definition.type in FELDARTEN.get(typ, ())
    return True
