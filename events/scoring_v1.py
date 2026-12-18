"""Versioned classroom rules. Keep stable for the historical data migration."""

WEIGHTS = {"shared_device": 0.55, "fast_chain": 0.75, "cycle_transfer": 0.90}

ROLE_LABELS = {
    "device_user": "Пользователь общего устройства",
    "initiator": "Инициатор перевода",
    "transit": "Промежуточный участник",
    "recipient": "Получатель",
    "organizer": "Организатор",
    "victim": "Пострадавший",
}
