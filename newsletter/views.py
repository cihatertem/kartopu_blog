from django.conf import settings
from django.contrib import messages
from django.core import signing
from django.shortcuts import redirect, render
from django.utils import timezone
from django_ratelimit.decorators import ratelimit

from core.helpers import get_safe_referer
from core.models import SiteSettings

from .forms import NewsletterEmailForm
from .models import Subscriber, SubscriberStatus
from .services import send_subscribe_confirmation, send_unsubscribe_confirmation
from .tokens import is_form_timestamp_valid, parse_token


@ratelimit(key="ip", rate="3/m", block=True)
def subscribe_request(request):
    if not SiteSettings.get_settings().is_newsletter_enabled:
        messages.error(request, "Bülten aboneliği şu anda kapalıdır.")
        return redirect("/")

    if request.method != "POST":
        return redirect("/")

    raw_name = request.POST.get("name", "")
    if raw_name:
        messages.success(
            request,
            "Aboneliğiniz alınmıştır. Lütfen gelen kutunuzu kontrol edin.",
        )
        return redirect(get_safe_referer(request))

    if not is_form_timestamp_valid(request.POST.get("ts")):
        messages.error(
            request,
            "İsteğiniz doğrulanamadı. Lütfen birkaç saniye bekleyip tekrar deneyin.",
        )
        return redirect(get_safe_referer(request))

    form = NewsletterEmailForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Lütfen geçerli bir e-posta adresi girin.")
        return redirect(get_safe_referer(request))

    email = form.cleaned_data["email"].lower()
    subscriber, created = Subscriber.objects.get_or_create(email=email)

    if subscriber.status == SubscriberStatus.ACTIVE:
        messages.info(request, "Bu adres zaten aktif bir abonelikte.")
        return redirect(get_safe_referer(request))

    if created or subscriber.status != SubscriberStatus.PENDING:
        subscriber.status = SubscriberStatus.PENDING
        subscriber.subscribed_at = timezone.now()
        subscriber.unsubscribed_at = None
        subscriber.save(update_fields=["status", "subscribed_at", "unsubscribed_at"])

    send_subscribe_confirmation(email)
    messages.success(
        request,
        "Aboneliğinizi onaylamak için e-posta gönderildi."
        " Lütfen gelen kutunuzu kontrol edin.",
    )
    return redirect(get_safe_referer(request))


@ratelimit(key="ip", rate="3/m", block=True)
def unsubscribe_request(request):
    if request.method != "POST":
        return redirect("/")

    form = NewsletterEmailForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Lütfen geçerli bir e-posta adresi girin.")
        return redirect(get_safe_referer(request))

    email = form.cleaned_data["email"].lower()
    subscriber = Subscriber.objects.filter(email=email).first()

    if subscriber:
        send_unsubscribe_confirmation(email)

    messages.success(
        request,
        "Eğer bu e-posta kayıtlıysa iptal onayı gönderildi."
        " Lütfen gelen kutunuzu kontrol edin.",
    )
    return redirect(get_safe_referer(request))


def _render_error(request, title: str, message: str):
    return render(
        request,
        "newsletter/confirm_result.html",
        {
            "title": title,
            "message": message,
        },
        status=400,
    )


def _handle_subscription_action(email: str, action: str) -> tuple[str, str]:
    subscriber, _ = Subscriber.objects.get_or_create(email=email)

    if action == "subscribe":
        subscriber.activate()
        title = "Abonelik Onaylandı"
        message = "Newsletter aboneliğiniz başarıyla aktif edildi."
    else:
        subscriber.unsubscribe()
        title = "Abonelik İptal Edildi"
        message = "Newsletter aboneliğiniz iptal edildi."

    return title, message


def confirm_subscription(request, token: str):
    max_age = getattr(settings, "NEWSLETTER_TOKEN_MAX_AGE", 60 * 60 * 24 * 7)
    try:
        payload = parse_token(token, max_age=max_age)
    except signing.SignatureExpired:
        return _render_error(
            request,
            "Link Süresi Doldu",
            "Onay linkinin süresi dolmuş. Lütfen yeniden deneyin.",
        )
    except signing.BadSignature:
        return _render_error(
            request, "Geçersiz Bağlantı", "Bu onay bağlantısı geçersiz veya bozuk."
        )

    email = payload.get("email")
    action = payload.get("action")

    if not email or action not in {"subscribe", "unsubscribe"}:
        return _render_error(
            request, "Geçersiz Talep", "Talep bilgileri eksik veya hatalı."
        )

    title, message = _handle_subscription_action(email, action)

    return render(
        request,
        "newsletter/confirm_result.html",
        {
            "title": title,
            "message": message,
        },
    )
