from django import forms

from core.forms import BootstrapMixin, ExtraFieldsMixin

from .models import Drawing, MaterialItem


class DrawingForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Drawing
        fields = ["title", "number", "notes"]


class ItemForm(ExtraFieldsMixin, BootstrapMixin, forms.ModelForm):
    extra_entity = "material_item"

    class Meta:
        model = MaterialItem
        fields = ["code", "category", "description", "specification", "brand", "unit", "quantity", "kind",
                  "work_phase", "hsn", "notes"]


class ImportForm(BootstrapMixin, forms.Form):
    file = forms.FileField(help_text="Excel (.xlsx) in the template's format. Max 5 MB.")

    def clean_file(self):
        f = self.cleaned_data["file"]
        if f.size > 5 * 1024**2 or not f.name.lower().endswith((".xlsx", ".xlsm")):
            raise forms.ValidationError("Please upload an .xlsx file under 5 MB.")
        return f
