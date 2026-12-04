def mark_last_initial_delivery(roulette, priority_rows):
    for row in priority_rows:
        row.is_last_initial_delivery = False
    if roulette is None:
        return

    attempts = roulette.attempts.filter(
        result="assigned",
        transfer_log__event_kind="movement",
        transfer_log__source="roulette",
        transfer_log__transfer_type="operator",
    )
    if roulette.delivery_marker_reset_at:
        attempts = attempts.filter(
            created_at__gt=roulette.delivery_marker_reset_at,
        )
    last = attempts.order_by("-id").first()
    if last is None or last.operator_id is None:
        return

    matches = [
        row for row in priority_rows
        if row.operator_id == last.operator_id
    ]
    if last.priorities_revision == roulette.priorities_revision:
        matches = [row for row in matches if row.position == last.position]
    if len(matches) == 1:
        matches[0].is_last_initial_delivery = True
