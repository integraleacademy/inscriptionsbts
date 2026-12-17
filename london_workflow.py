"""One view of the existing trip, signature and document records. No extra state."""
from decimal import Decimal, InvalidOperation


def euros(raw):
    try:
        value = Decimal(str(raw).replace(' ', '').replace(',', '.'))
        if value.is_finite():
            return f'{value:,.2f}'.removesuffix('.00').replace(',', ' ').replace('.', ',') + ' €'
    except InvalidOperation:
        pass
    return 'À préciser'


def travel_status(trip, end):
    expires = (trip or {}).get('passeport_expiration') or ''
    passport = bool(trip and trip.get('passeport'))
    warning = passport and (not expires or not end or expires < end)
    items = [
        ('passeport', 'Passeport', passport and not warning),
        ('immigration', 'Formalités d’entrée', bool(trip and trip['immigration'])),
        ('billet', 'Billet réservé', bool(trip and trip['billet'])),
        ('hebergement', 'Hébergement réservé', bool(trip and trip['hebergement'])),
    ]
    return dict(items_to_check=items, count=sum(ok for _, _, ok in items),
                passport_warning=warning, expires=expires)


def london_workflow(conn, trip, mobility):
    versions = mobility['versions']
    latest = versions[0] if versions else {}
    sig = latest.get('signature') or {}
    active = bool(sig.get('active'))
    archived = bool(latest.get('signed_id'))
    cancelled = bool(trip and trip['statut'] == 'annulee')
    transmitted = bool(trip and trip['convention'] == 'Transmise OPCO')
    manual = not active and not archived and bool(trip and trip['convention'] in ('Signée', 'Transmise OPCO'))
    signed = archived or manual
    agreed = bool(trip and trip['opco'])
    auto = mobility['automatic']
    stay = latest['signing_snapshot'] if active or archived else auto['values']
    travel = travel_status(trip, stay['mobility_end'])
    attachments = []
    if trip:
        archived_ids = {v.get(key) for v in versions for key in ('pdf_id', 'docx_id', 'signed_id')}
        attachments = [dict(doc) for doc in conn.execute(
            '''SELECT id, categorie, nom_original, created_at FROM voyage_londres_documents
               WHERE inscription_id=? ORDER BY created_at DESC''', (trip['id'],)) if doc['id'] not in archived_ids]
    copies = [doc for doc in attachments if doc['categorie'] == 'Convention signée']
    people = sig.get('recipients', []) if active or (archived and sig.get('status') == 'completed') else auto['recipients']
    received = sum(p.get('status') == 'signed' for p in people)
    if signed:
        convention = 'Signée' if archived else 'Signée · suivi manuel'
    elif active:
        convention = ('À vérifier' if sig.get('error') else
                      f'{received} sur {len(people)} signatures' if sig['status'] == 'ongoing' else sig['label'])
    elif cancelled:
        convention = 'En pause'
    elif sig:
        convention = sig['label']
    elif copies:
        convention = 'Copie à vérifier'
    elif not auto['ready']:
        convention = 'À compléter'
    elif not mobility['signing']['configured']:
        convention = 'Service à configurer'
    else:
        convention = 'À envoyer'
    funding = ('Accord reçu' if agreed and transmitted else 'Transmission à vérifier' if agreed else
               'Accord en attente' if transmitted else 'À transmettre' if signed else 'Après signature')
    departure = 'À vérifier' if travel['passport_warning'] else f"{travel['count']} sur 4 vérifiés"
    current = ('convention' if cancelled or not signed else 'opco' if not (transmitted and agreed)
               else 'sejour' if travel['count'] < 4 else 'facture')
    count = len(attachments) + sum(2 + bool(v.get('signed_id')) for v in versions)
    steps = [
        ('convention', 'Convention', convention, signed),
        ('opco', 'Financement OPCO', funding, agreed and transmitted),
        ('sejour', 'Départ', departure, travel['count'] == 4),
        ('facture', 'Facture Qonto', 'Consulter la facture' if cancelled else 'À vérifier', False),
        ('documents', 'Documents', f"{count} fichier{'s' if count > 1 else ''}", False),
    ]
    return dict(steps=steps, current=current, stay=stay, budget=euros(stay.get('mobility_cost')),
                cancelled=cancelled, signed=signed, manual=manual, transmitted=transmitted,
                agreed=agreed, people=people, received=received, travel=travel, copies=copies,
                attachments=attachments, count=count)


def annotate_participants(conn, rows):
    """Show the current Yousign stage without exposing recipients or querying external services."""
    from london_mobility import DEFAULT_MOBILITY_END
    from london_mobility_signatures import ACTIVE, LABELS

    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    recent = {}
    if {'london_mobility_versions', 'london_mobility_signatures'} <= tables:
        recent = {item['candidate_id']: dict(item) for item in conn.execute('''
            SELECT v.candidate_id, v.signed_id IS NOT NULL AS archived, s.status,
                   json_extract(v.snapshot,'$.mobility_end') AS trip_end,
                   json_extract(s.payload,'$.error') IS NOT NULL AS issue
            FROM london_mobility_versions v
            LEFT JOIN london_mobility_signatures s ON s.id=(
                SELECT id FROM london_mobility_signatures
                WHERE candidate_id=v.candidate_id AND version_id=v.id ORDER BY created_at DESC LIMIT 1)
            WHERE v.id=(SELECT id FROM london_mobility_versions
                        WHERE candidate_id=v.candidate_id ORDER BY created_at DESC LIMIT 1)
        ''')}
    settings = {}
    if 'london_mobility_settings' in tables:
        settings = dict(conn.execute("SELECT candidate_id, json_extract(payload,'$.mobility_end') FROM london_mobility_settings"))
    for row in rows:
        last = recent.get(row['candidat_id'], {})
        state = last.get('status')
        active = state in ACTIVE
        archived = last.get('archived')
        signed = archived or (not active and row['convention'] in ('Signée','Transmise OPCO'))
        end = last.get('trip_end') if active or archived else settings.get(row['candidat_id'], DEFAULT_MOBILITY_END)
        travel = travel_status(row, end)
        row['travel_count'] = travel['count']
        row['passport_alert'] = travel['passport_warning']
        if row['statut'] == 'annulee':
            action = 'Annulation à vérifier' if active else 'Inscription annulée'
        elif active:
            action = 'Signature à vérifier' if last['issue'] else LABELS.get(state, 'Signature à vérifier')
        elif not signed:
            action = LABELS.get(state, 'Convention à préparer')
        elif row['convention'] != 'Transmise OPCO':
            action = 'Transmission OPCO à vérifier' if row['opco'] else 'À transmettre à l’OPCO'
        elif not row['opco']:
            action = 'Accord OPCO en attente'
        elif travel['passport_warning']:
            action = 'Passeport à vérifier'
        elif travel['count'] < 4:
            action = 'Départ à préparer'
        else:
            action = 'Consulter la facturation'
        row['london_action'] = action
        row['needs_convention'] = not (signed or active)
        row['signing_active'] = active
        row['signed_copy'] = bool(archived)
