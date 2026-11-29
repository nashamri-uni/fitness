"""History inputs whose digits follow the page language across browser locales."""
from django import forms


LATIN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫", "01234567890123456789.")


def latin_number(value):
    return value.translate(LATIN_DIGITS) if isinstance(value, str) else value


class TrainingNumberInput(forms.TextInput):
    def __init__(self, *, decimal=False):
        super().__init__({"inputmode": "decimal" if decimal else "numeric", "data-history-number": ""})

    def value_from_datadict(self, data, files, name):
        return latin_number(super().value_from_datadict(data, files, name))

    def format_value(self, value):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        return super().format_value(value)
