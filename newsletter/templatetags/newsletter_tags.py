from django import template

from newsletter.tokens import make_form_timestamp_token

register = template.Library()


@register.simple_tag
def newsletter_form_ts() -> str:
    return make_form_timestamp_token()
