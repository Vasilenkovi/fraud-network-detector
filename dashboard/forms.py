from datetime import timedelta

from django import forms
from django.utils import timezone

from api.models import FraudAlert

SCHEMES = {
    "shared_device": "Общее устройство",
    "fast_chain": "Быстрая цепочка переводов",
    "cycle_transfer": "Кольцевые переводы",
}
RISK_LEVELS = {
    "critical": ("Критический", 0.9, 1),
    "high": ("Высокий", 0.7, 0.9),
    "medium": ("Средний", 0.4, 0.7),
    "low": ("Низкий", 0, 0.4),
}
RISK_CHOICES = [(key, value[0]) for key, value in RISK_LEVELS.items()] + [
    ("unknown", "Не рассчитан"),
]
STATUS_CHOICES = [("", "Все статусы"), *FraudAlert.Status.choices]


class InvestigationFilters(forms.Form):
    q = forms.CharField(label="Поиск", max_length=128, required=False, widget=forms.TextInput(
        attrs={"placeholder": "ID группы, причина или участник"},
    ))
    scheme = forms.ChoiceField(label="Тип схемы", required=False, choices=[
        ("", "Все схемы"), *SCHEMES.items(),
    ])
    status = forms.ChoiceField(label="Статус", required=False, choices=STATUS_CHOICES)
    risk_min = forms.IntegerField(label="Риск от, %", min_value=0, max_value=100, required=False)
    sort = forms.ChoiceField(label="Сортировка", required=False, choices=[
        ("time", "Сначала новые"), ("risk", "По убыванию риска"),
    ])


class PeriodFilters(forms.Form):
    start = forms.DateField(label="С даты", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label="По дату", required=False, widget=forms.DateInput(attrs={"type": "date"}))

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        if start and end and start > end:
            self.add_error("end", "Дата окончания должна быть не раньше начала.")
        return data


class AnalyticsFilters(PeriodFilters):
    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        end = data["end"] or timezone.localdate()
        start = data["start"] or end - timedelta(days=13)
        if start > end or (end - start).days > 89:
            self.add_error("end", "Выберите период от 1 до 90 дней.")
        else:
            data.update(start=start, end=end)
        return data


class TransactionFilters(PeriodFilters):
    q = forms.CharField(label="Поиск", max_length=128, required=False, widget=forms.TextInput(
        attrs={"placeholder": "ID события, клиент или счёт"},
    ))
    status = forms.ChoiceField(label="Статус расследования", required=False, choices=[
        *STATUS_CHOICES, ("unlinked", "Без расследования"),
    ])
    risk = forms.ChoiceField(label="Риск расследования", required=False, choices=[
        ("", "Все уровни"), *RISK_CHOICES,
    ])
    amount_min = forms.DecimalField(label="Сумма от", min_value=0, max_digits=16, decimal_places=2, required=False)
    amount_max = forms.DecimalField(label="Сумма до", min_value=0, max_digits=16, decimal_places=2, required=False)
    operation = forms.ChoiceField(label="Тип операции", required=False, choices=[
        ("", "Все операции"), ("transfer", "Перевод"),
    ])

    def clean(self):
        data = super().clean()
        minimum, maximum = data.get("amount_min"), data.get("amount_max")
        if minimum is not None and maximum is not None and minimum > maximum:
            self.add_error("amount_max", "Верхняя граница должна быть не меньше нижней.")
        return data


class DecisionForm(forms.Form):
    status = forms.ChoiceField(choices=[
        (FraudAlert.Status.CONFIRMED, "Подтвердить"), (FraudAlert.Status.REJECTED, "Отклонить"),
    ])
    comment = forms.CharField(
        label="Комментарий", required=False, max_length=5000, widget=forms.Textarea(attrs={"rows": 2}),
    )

    def clean(self):
        data = super().clean()
        if data.get("status") == FraudAlert.Status.REJECTED and not data.get("comment"):
            self.add_error("comment", "Укажите причину отклонения.")
        return data
