from django import forms

from core.forms import BootstrapMixin, DateInput, ExtraFieldsMixin

from .models import Tender, VaultDocument


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class TenderForm(ExtraFieldsMixin, BootstrapMixin, forms.ModelForm):
    extra_entity = "tender"

    class Meta:
        model = Tender
        fields = ["title", "organisation", "reference_no", "state", "location", "estimated_value", "scope",
                  "tender_fee", "emd", "security_deposit", "closing_at", "duration", "eligibility", "link",
                  "why_suits"]
        widgets = {"closing_at": DateTimeInput()}
        help_texts = {"estimated_value": "In rupees", "tender_fee": "In rupees", "emd": "Earnest money deposit, in rupees"}


class AnalysisForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Tender
        fields = ["analysis"]
        widgets = {"analysis": forms.Textarea(attrs={"rows": 6})}


class DecisionForm(BootstrapMixin, forms.Form):
    comment = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False,
                              help_text="Required when rejecting.")


class SubmitForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Tender
        fields = ["submitted_at", "submission_ref"]
        widgets = {"submitted_at": DateTimeInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["submitted_at"].required = True


class WonForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Tender
        fields = ["loa_date"]
        widgets = {"loa_date": DateInput()}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["loa_date"].required = True


class LostForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Tender
        fields = ["lost_reason"]
        widgets = {"lost_reason": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["lost_reason"].required = True


class VaultForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = VaultDocument
        fields = ["title", "category", "year", "expiry_date", "tags", "notes"]
        widgets = {"expiry_date": DateInput()}
