from django import forms

from .models import Device, DeviceProfile, FieldMapping, MQTTOutput


class BootstrapModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs["class"] = "form-check-input"
            else:
                field.widget.attrs["class"] = "form-control"


class DeviceForm(BootstrapModelForm):
    class Meta:
        model = Device
        fields = ("name", "device_id", "mac_address", "profile")


class DeviceProfileForm(BootstrapModelForm):
    class Meta:
        model = DeviceProfile
        fields = ("name", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}


class FieldMappingForm(BootstrapModelForm):
    byte_length = forms.IntegerField(min_value=1, max_value=8)

    class Meta:
        model = FieldMapping
        fields = ("field_name", "start_byte", "byte_length", "data_type", "multiplier")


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
