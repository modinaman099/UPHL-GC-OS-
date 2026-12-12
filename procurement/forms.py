from django import forms

from core.forms import BootstrapMixin, DateInput, ExtraFieldsMixin

from .models import BOQLine, Quote, Vendor


class VendorForm(ExtraFieldsMixin, BootstrapMixin, forms.ModelForm):
    extra_entity = "vendor"

    class Meta:
        model = Vendor
        fields = ["name", "vendor_type", "supplies", "contact_person", "phone", "email", "address", "city", "state",
                  "gstin", "pan", "status", "found_on", "why_suits", "notes"]
        widgets = {"found_on": DateInput()}


class QuoteForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Quote
        fields = ["source", "vendor", "seller_name", "unit_price", "price_includes_gst", "gst_rate",
                  "delivery_included", "delivery_charge", "lead_time_days", "quoted_on", "source_link",
                  "approximate", "notes"]
        widgets = {"quoted_on": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["vendor"].queryset = Vendor.objects.exclude(status=Vendor.Status.BLOCKED)
        self.fields["unit_price"].label = "Price per unit"

    def clean(self):
        d = super().clean()
        if not d.get("vendor") and not d.get("seller_name"):
            raise forms.ValidationError("Choose a vendor or type the seller's name.")
        return d


LineFormSet = forms.modelformset_factory(
    BOQLine, fields=["description", "unit", "quantity", "rate", "gst_rate"], extra=0, can_delete=True,
    widgets={f: forms.TextInput(attrs={"class": "form-control form-control-sm"}) for f in ["description", "unit"]}
    | {f: forms.NumberInput(attrs={"class": "form-control form-control-sm text-end", "step": "any"})
       for f in ["quantity", "rate", "gst_rate"]},
)
