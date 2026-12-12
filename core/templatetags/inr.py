from django import template

from core import formatting

register = template.Library()
register.filter("inr", formatting.inr)
register.filter("inr_short", formatting.inr_short)
