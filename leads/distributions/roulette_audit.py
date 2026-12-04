from collections import Counter

from .models import RouletteControlEvent


def snapshot_priorities(roulette):
    return [
        {
            'position': priority.position,
            'operator_id': priority.operator_id,
            'name': (
                priority.operator.get_full_name().strip() or priority.operator.username
                if priority.operator_id else ''
            ),
            'username': priority.operator.username if priority.operator_id else '',
        }
        for priority in roulette.priorities.select_related('operator').order_by('position')
    ]


def record_roulette_event(
    roulette, actor, action, before, after, *, source='crm',
):
    company = roulette.company
    return RouletteControlEvent.objects.create(
        roulette=roulette,
        actor_id=actor.pk if actor else None,
        actor_name=(
            (actor.get_full_name().strip() or actor.get_username())[:255]
            if actor else 'Sistema'
        ),
        actor_username=actor.get_username()[:150] if actor else '',
        company_name=company.name,
        central_name=company.central.name,
        action=action,
        source=source,
        version=roulette.version,
        before_state=before,
        after_state=after,
        visible_in_roulette_summary=True,
    )


def actor_label(event):
    if event.actor_name or event.actor_username:
        if event.actor_username and event.actor_username != event.actor_name:
            return '{} ({})'.format(event.actor_name or 'Autor', event.actor_username)
        return event.actor_name or event.actor_username
    if event.action == RouletteControlEvent.Action.MIGRATION_STOP:
        return 'Sistema (migração)'
    return 'Não registrado'


def source_label(event):
    if (event.action == RouletteControlEvent.Action.MIGRATION_STOP
            and event.source == RouletteControlEvent.Source.UNKNOWN):
        return 'Migração'
    return event.get_source_display()


def _operator_label(slot):
    if slot is None:
        return 'posição inexistente'
    if not slot.get('operator_id'):
        return 'slot vazio'
    name = slot.get('name') or slot.get('username') or 'Corretor'
    return '{} (ID {})'.format(name, slot['operator_id'])


def describe_event(event):
    if event.action == RouletteControlEvent.Action.START:
        return ['Estado: parada para ativa.']
    if event.action == RouletteControlEvent.Action.STOP:
        return ['Estado: ativa para parada.']
    if event.action == RouletteControlEvent.Action.MIGRATION_STOP:
        return ['Roleta encerrada automaticamente durante a migração.']
    if event.action == RouletteControlEvent.Action.SCHEDULE:
        before = (event.before_state or {}).get('schedule', {})
        after = (event.after_state or {}).get('schedule', {})
        old_time = '{}–{}'.format(
            before.get('starts_at') or 'sem início',
            before.get('ends_at') or 'sem parada',
        )
        new_time = '{}–{}'.format(
            after.get('starts_at') or 'sem início',
            after.get('ends_at') or 'sem parada',
        )
        old_days = ', '.join(
            str(day) for day in before.get('weekdays', [])
        ) or 'sem dias'
        new_days = ', '.join(
            str(day) for day in after.get('weekdays', [])
        ) or 'sem dias'
        return [
            'Agenda da Central: {} ({}) → {} ({}).'.format(
                old_time, old_days, new_time, new_days,
            ),
        ]
    if event.action == RouletteControlEvent.Action.TA_CONFIGURATION:
        before = (event.before_state or {}).get('minutes')
        after = (event.after_state or {}).get('minutes')
        return [
            'Tempo de atendimento: {} → {} minutos.'.format(
                before if before is not None else 'desativado',
                after if after is not None else 'desativado',
            ),
        ]
    if event.action != RouletteControlEvent.Action.PRIORITIES:
        return ['Detalhes não registrados.']

    before = event.before_state or {}
    after = event.after_state or {}
    old_slots = {slot['position']: slot for slot in before.get('priorities', [])}
    new_slots = {slot['position']: slot for slot in after.get('priorities', [])}
    old_counts = Counter(slot['operator_id'] for slot in old_slots.values() if slot.get('operator_id'))
    new_counts = Counter(slot['operator_id'] for slot in new_slots.values() if slot.get('operator_id'))
    old_people = {slot['operator_id']: slot for slot in old_slots.values() if slot.get('operator_id')}
    new_people = {slot['operator_id']: slot for slot in new_slots.values() if slot.get('operator_id')}
    lines = []
    for operator_id, count in (new_counts - old_counts).items():
        lines.append('Incluído: {} ({} posição(ões)).'.format(
            _operator_label(new_people[operator_id]), count,
        ))
    for operator_id, count in (old_counts - new_counts).items():
        lines.append('Removido: {} ({} posição(ões)).'.format(
            _operator_label(old_people[operator_id]), count,
        ))
    for position in sorted(old_slots.keys() | new_slots.keys()):
        old, new = old_slots.get(position), new_slots.get(position)
        if old is None or new is None or old.get('operator_id') != new.get('operator_id'):
            lines.append('P{}: {} → {}.'.format(
                position, _operator_label(old), _operator_label(new),
            ))
    old_next = before.get('next_position')
    new_next = after.get('next_position')
    if old_next != new_next:
        lines.append('Próxima posição: P{} → P{}.'.format(old_next, new_next))
    if not lines:
        lines.append('Prioridades salvas sem alteração de posições ou corretores.')
    return lines


def describe_event_for_summary(event):
    """Describe adjustments in plain language for the CRM history card."""
    if event.action == RouletteControlEvent.Action.START:
        return ['Roleta Iniciada']
    if event.action == RouletteControlEvent.Action.STOP:
        return ['Roleta Parada']
    if event.action == RouletteControlEvent.Action.MIGRATION_STOP:
        return ['A roleta foi parada durante uma atualização do sistema.']
    if event.action == RouletteControlEvent.Action.SCHEDULE:
        schedule = (event.after_state or {}).get('schedule', {})
        starts_at = schedule.get('starts_at')
        ends_at = schedule.get('ends_at')
        if not starts_at or not ends_at:
            return ['Agenda sem horário programado.']
        days = schedule.get('weekdays') or []
        return [
            'Agenda configurada: {}–{} em {:02d} dias da semana.'.format(
                starts_at[:5],
                ends_at[:5],
                len([day for day in days if type(day) is int and 0 <= day < 7]),
            ),
        ]
    if event.action == RouletteControlEvent.Action.TA_CONFIGURATION:
        before = (event.before_state or {}).get('minutes')
        after = (event.after_state or {}).get('minutes')
        if after is None:
            return ['Tempo de atendimento desativado.']
        if before is None:
            return [
                'Tempo de atendimento ativado: {} minutos para atender.'.format(after),
            ]
        return [
            'Tempo para atender alterado de {} para {} minutos.'.format(
                before, after,
            ),
        ]
    if event.action != RouletteControlEvent.Action.PRIORITIES:
        return ['Ajuste registrado.']

    before = event.before_state or {}
    after = event.after_state or {}
    old_slots = {
        slot['position']: slot for slot in before.get('priorities', [])
    }
    new_slots = {
        slot['position']: slot for slot in after.get('priorities', [])
    }
    lines = []
    for position in sorted(old_slots.keys() | new_slots.keys()):
        old = old_slots.get(position)
        new = new_slots.get(position)
        old_id = old.get('operator_id') if old else None
        new_id = new.get('operator_id') if new else None
        if old_id == new_id:
            continue
        old_person = _operator_label(old) if old_id else None
        new_person = _operator_label(new) if new_id else None
        if old_person is None and new_person:
            lines.append(
                'Inclusão: {} (Posição {}).'.format(new_person, position),
            )
        elif old_person and new_person is None:
            lines.append(
                'Remoção: {} da posição {}.'.format(old_person, position),
            )
        else:
            lines.append(
                'Troca na posição {}: {} saiu e {} entrou.'.format(
                    position, old_person, new_person,
                ),
            )
    return lines or ['Nenhuma mudança nos corretores ou nas posições.']
