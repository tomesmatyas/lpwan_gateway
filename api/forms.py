from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.forms.models import BaseInlineFormSet, inlineformset_factory

from .models import (
    Device,
    DeviceProfile,
    FieldMapping,
    MQTTOutput,
)


class BootstrapModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-control"


class DeviceForm(BootstrapModelForm):
    device_id = forms.CharField(
        max_length=120,
        help_text="U UDP musí odpovídat lowercase hex ID vyčtenému ze segmentu v profilu.",
    )

    class Meta:
        model = Device
        fields = ("name", "device_id", "mac_address", "profile")


class DeviceProfileForm(BootstrapModelForm):
    class Meta:
        model = DeviceProfile
        fields = ("name", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}


class FieldMappingForm(BootstrapModelForm):
    byte_length = forms.IntegerField(min_value=1)

    class Meta:
        model = FieldMapping
        fields = (
            "segment_type",
            "field_name",
            "start_byte",
            "byte_length",
            "data_type",
            "multiplier",
        )


class LayoutSegmentForm(BootstrapModelForm):
    byte_length = forms.IntegerField(min_value=1, label="Délka segmentu (bajty)")

    class Meta:
        model = FieldMapping
        fields = (
            "segment_type",
            "field_name",
            "byte_length",
            "data_type",
            "multiplier",
        )
        labels = {
            "segment_type": "Úloha segmentu",
            "field_name": "Název segmentu",
            "data_type": "Číselný typ",
            "multiplier": "Násobitel",
        }

    def clean(self):
        cleaned_data = super().clean()
        segment_type = cleaned_data.get("segment_type")
        if segment_type == FieldMapping.SegmentType.VALUE:
            if not cleaned_data.get("field_name", "").strip():
                self.add_error("field_name", "U měřené hodnoty zadej název.")
            else:
                cleaned_data["field_name"] = cleaned_data["field_name"].strip()
        elif segment_type in {
            FieldMapping.SegmentType.DEVICE_ID,
            FieldMapping.SegmentType.IGNORE,
        }:
            cleaned_data["field_name"] = cleaned_data.get("field_name", "").strip()
            cleaned_data["data_type"] = FieldMapping.DataType.UNSIGNED_INT
            cleaned_data["multiplier"] = 1
        return cleaned_data


class BaseLayoutSegmentFormSet(BaseInlineFormSet):
    @transaction.atomic
    def save_layout(self):
        offset = 0
        for form in self.forms:
            segment = form.cleaned_data
            if segment.get("DELETE", False):
                if form.instance.pk:
                    form.instance.delete()
                continue
            if not segment:
                continue
            mapping = form.save(commit=False)
            mapping.profile = self.instance
            mapping.start_byte = offset
            mapping.save()
            offset += mapping.byte_length

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        active_segments = [
            form.cleaned_data
            for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get("DELETE", False)
        ]
        device_id_segments = sum(
            segment.get("segment_type") == FieldMapping.SegmentType.DEVICE_ID
            for segment in active_segments
        )
        if device_id_segments != 1:
            raise ValidationError("Rozložení musí obsahovat právě jeden segment ID zařízení.")


LayoutSegmentFormSet = inlineformset_factory(
    DeviceProfile,
    FieldMapping,
    form=LayoutSegmentForm,
    formset=BaseLayoutSegmentFormSet,
    extra=0,
    can_delete=True,
    max_num=64,
    validate_max=True,
)


class ProfileProtocolForm(BootstrapModelForm):
    class Meta:
        model = DeviceProfile
        fields = ("input_protocol", "output_protocol")
        labels = {
            "input_protocol": "Vstupní protokol",
            "output_protocol": "Výstupní protokol",
        }


class MQTTOutputForm(BootstrapModelForm):
    broker_port = forms.IntegerField(min_value=1, max_value=65535)
    qos = forms.TypedChoiceField(
        choices=((0, "0"), (1, "1"), (2, "2")),
        coerce=int,
    )
    password = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False),
        help_text="Nech prázdné, pokud chceš zachovat uložené heslo.",
    )

    class Meta:
        model = MQTTOutput
        fields = (
            "enabled",
            "broker_host",
            "broker_port",
            "topic",
            "qos",
            "username",
            "password",
            "use_tls",
        )

    def clean_password(self):
        password = self.cleaned_data["password"]
        if not password and self.instance.pk:
            return self.instance.password
        return password

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("enabled") and not cleaned_data.get("broker_host"):
            self.add_error("broker_host", "Pro zapnutý MQTT výstup je nutná adresa brokeru.")
        return cleaned_data
