from django import forms

from core.forms import BootstrapMixin, DateInput
from procurement.models import PurchaseOrder, Vendor

from .models import BillLine, ClientPayment, Payment, VendorBill


class BillForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = VendorBill
        fields = ["vendor", "po", "bill_number", "bill_date", "due_date", "place_of_supply", "notes"]
        widgets = {"bill_date": DateInput(), "due_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, project, **kw):
        super().__init__(*a, **kw)
        self.project = project
        self.fields["po"].queryset = PurchaseOrder.objects.filter(project=project)
        self.fields["vendor"].queryset = Vendor.objects.exclude(status=Vendor.Status.BLOCKED)
        if not self.instance.pk and project.state:
            self.initial.setdefault("place_of_supply", project.state)

    def clean(self):
        d = super().clean()
        po, vendor = d.get("po"), d.get("vendor")
        if po and vendor and po.vendor_id != vendor.pk:
            raise forms.ValidationError("That purchase order is for a different vendor.")
        if vendor and d.get("bill_number"):
            dup = VendorBill.objects.filter(vendor=vendor, bill_number__iexact=d["bill_number"])
            if dup.exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError("This vendor's bill number is already recorded.")
        return d


_num = {"class": "form-control form-control-sm text-end", "step": "any"}
LineFormSet = forms.inlineformset_factory(
    VendorBill, BillLine, fields=["description", "hsn_sac", "quantity", "unit", "rate", "gst_rate", "split"],
    extra=3, can_delete=True, min_num=1, validate_min=True,
    widgets={"description": forms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "hsn_sac": forms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "unit": forms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "quantity": forms.NumberInput(attrs=_num), "rate": forms.NumberInput(attrs=_num),
             "gst_rate": forms.Select(attrs={"class": "form-select form-select-sm"}),
             "split": forms.Select(attrs={"class": "form-select form-select-sm"})},
)


class PaymentForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Payment
        fields = ["paid_on", "amount", "mode", "reference", "notes"]
        widgets = {"paid_on": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, balance, **kw):
        super().__init__(*a, **kw)
        self.balance = balance
        self.initial.setdefault("amount", balance)

    def clean_amount(self):
        a = self.cleaned_data["amount"]
        if a <= 0:
            raise forms.ValidationError("Enter an amount above zero.")
        if a > self.balance:
            raise forms.ValidationError(f"That is more than the balance due ({self.balance}).")
        return a


class ClientPaymentForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = ClientPayment
        fields = ["description", "invoice_number", "amount", "due_date", "received_amount", "received_on", "mode",
                  "reference", "notes"]
        widgets = {"due_date": DateInput(), "received_on": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["received_amount"].required = False

    def clean_received_amount(self):
        return self.cleaned_data.get("received_amount") or 0

    def clean(self):
        d = super().clean()
        if d.get("received_amount") and not d.get("received_on"):
            self.add_error("received_on", "When was it received?")
        return d
