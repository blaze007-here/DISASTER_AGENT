import html
import json
import os
import re
import smtplib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

RESEND_API_URL = "https://api.resend.com/emails"
BREVO_API_URL = "https://api.brevo.com/v3/smtp/email"
SENDGRID_API_URL = "https://api.sendgrid.com/v3/mail/send"

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PLACEHOLDER_EMAILS = {"user@example.com", "emailll", ""}


def _get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def is_valid_recipient(email_addr: str) -> bool:
    cleaned = (email_addr or "").strip()
    if cleaned.lower() in PLACEHOLDER_EMAILS:
        return False
    return bool(EMAIL_REGEX.match(cleaned))


def build_alert_subject(state: dict[str, Any]) -> str:
    weather = state.get("weather_report") or {}
    location = weather.get("location") or {}
    risk = state.get("risk_report") or {}
    plan = state.get("emergency_plan") or {}

    risk_level = str(risk.get("risk_level", "unknown")).upper()
    loc_name = location.get("name") or f"{state.get('latitude')}, {state.get('longitude')}"
    prefix = "EMERGENCY WEATHER ALERT" if plan.get("action_required") else "Disaster Monitoring Report"
    return f"[{risk_level}] {prefix} - {loc_name}"


def build_alert_message(state: dict[str, Any]) -> str:
    weather = state.get("weather_report") or {}
    location = weather.get("location") or {}
    current = weather.get("current") or {}
    alerts = weather.get("alerts") or []
    risk = state.get("risk_report") or {}
    plan = state.get("emergency_plan") or {}

    lat = location.get("latitude", state.get("latitude"))
    lon = location.get("longitude", state.get("longitude"))
    loc_name = location.get("name") or "Unknown Location"
    country = location.get("country") or state.get("country") or "N/A"
    observed_at = current.get("observed_at_utc") or datetime.now(timezone.utc).isoformat()

    risk_level = str(risk.get("risk_level", "low")).upper()
    risk_type = risk.get("risk_type", "none")
    explanation = risk.get("explanation", "No risk explanation available.")

    lines = [
        "=" * 56,
        "DISASTER MONITORING GRAPH - NOTIFICATION REPORT",
        "=" * 56,
        f"Location: {loc_name}, {country} ({lat}, {lon})",
        f"Observed At (UTC): {observed_at}",
        f"Recipient: {state.get('user_contact', 'N/A')}",
        "",
        "--- NODE 1: WEATHER REPORT ---",
        f"Condition: {current.get('condition', 'N/A')} - {current.get('description', 'N/A')}",
        f"Temperature: {current.get('temperature_c', 'N/A')} °C (Feels like: {current.get('feels_like_c', 'N/A')} °C)",
        f"Wind Speed: {current.get('wind_speed_mps', 'N/A')} m/s",
        f"Humidity: {current.get('humidity_percent', 'N/A')}%",
        f"Visibility: {current.get('visibility_m', 'N/A')} m",
    ]

    if weather.get("source") == "demo":
        lines.append("Note: Demo fallback weather data used (OpenWeather API unavailable).")

    if alerts:
        lines.append("Weather Alerts:")
        for alert in alerts:
            lines.append(
                f"  - [{str(alert.get('severity', 'info')).upper()}] "
                f"{alert.get('type', 'alert')}: {alert.get('details', '')}"
            )
    else:
        lines.append("Weather Alerts: None detected.")

    lines.extend([
        "",
        "--- NODE 2: RISK EVALUATOR ---",
        f"Determined Status: {risk_level}",
        f"Triggered Hazards: {risk_type}",
        f"Analysis: {explanation}",
    ])

    hazards = risk.get("hazards") or {}
    if hazards:
        lines.append("Hazard Breakdown:")
        for hazard_name, details in hazards.items():
            status_label = "TRIGGERED" if details.get("triggered") else "clear"
            lines.append(f"  - {hazard_name}: {status_label} (score: {details.get('score', 0)})")

    lines.extend([
        "",
        "--- NODE 3 & 4: ACTION & COMMS ---",
        f"Evacuation Required: {'YES' if plan.get('action_required') else 'NO'}",
        f"Directive: {plan.get('reason', 'No directive available.')}",
    ])

    shelters = plan.get("shelters") or []
    if shelters:
        lines.append("")
        lines.append("Nearby Shelters:")
        for idx, shelter in enumerate(shelters, start=1):
            lines.append(f"  {idx}. {shelter.get('name', 'Unnamed Shelter')}")
            if shelter.get("address"):
                lines.append(f"     Address: {shelter['address']}")
            if shelter.get("maps_url"):
                lines.append(f"     Google Maps: {shelter['maps_url']}")

    routes = plan.get("routes") or []
    if routes:
        lines.append("")
        lines.append(f"Suggested Evacuation Routes (to {routes[0].get('destination', 'shelter')}):")
        for idx, route in enumerate(routes, start=1):
            lines.append(
                f"  - Route {idx}: via {route.get('via', 'N/A')} | "
                f"{route.get('distance', 'N/A')} | {route.get('duration', 'N/A')}"
            )
    elif plan.get("route_error"):
        lines.append(f"Routes Unavailable: {plan['route_error']}")

    steps = plan.get("precautionary_steps") or []
    if steps:
        lines.append("")
        lines.append("Precautionary Steps:")
        for step in steps:
            lines.append(f"  - {step}")

    lines.append("")
    lines.append("=" * 56)
    return "\n".join(lines)


def build_alert_html(state: dict[str, Any]) -> str:
    esc = html.escape
    weather = state.get("weather_report") or {}
    location = weather.get("location") or {}
    current = weather.get("current") or {}
    alerts = weather.get("alerts") or []
    risk = state.get("risk_report") or {}
    plan = state.get("emergency_plan") or {}

    lat = location.get("latitude", state.get("latitude"))
    lon = location.get("longitude", state.get("longitude"))
    loc_name = location.get("name") or "Unknown Location"
    country = location.get("country") or state.get("country") or "N/A"
    observed_at = current.get("observed_at_utc") or datetime.now(timezone.utc).isoformat()

    risk_level = str(risk.get("risk_level", "low")).upper()
    risk_color = "#10b981"
    if risk_level in {"HIGH", "SEVERE"}:
        risk_color = "#f43f5e"
    elif risk_level == "MODERATE":
        risk_color = "#f59e0b"

    alerts_html = "<p style='color:#94a3b8;margin:6px 0;'>None detected.</p>"
    if alerts:
        items = "".join(
            f"<li><strong>[{esc(str(a.get('severity', 'info')).upper())}] "
            f"{esc(str(a.get('type', 'alert')))}:</strong> {esc(str(a.get('details', '')))}</li>"
            for a in alerts
        )
        alerts_html = f"<ul style='margin:6px 0;padding-left:18px;color:#fda4af;'>{items}</ul>"

    shelters_html = ""
    shelters = plan.get("shelters") or []
    if shelters:
        shelter_items = []
        for idx, s in enumerate(shelters, start=1):
            addr = f"<div style='color:#94a3b8;font-size:12px;'>{esc(str(s.get('address', '')))}</div>" if s.get("address") else ""
            link = (
                f"<div><a href='{esc(str(s['maps_url']))}' style='color:#38bdf8;font-size:12px;'>Open route in Google Maps</a></div>"
                if s.get("maps_url") else ""
            )
            shelter_items.append(
                f"<li style='margin-bottom:8px;'><strong>{idx}. {esc(str(s.get('name', 'Shelter')))}</strong>{addr}{link}</li>"
            )
        shelters_html = f"<h4 style='margin:12px 0 6px;color:#cbd5e1;'>Nearby Shelters</h4><ul style='margin:0;padding-left:18px;'>{''.join(shelter_items)}</ul>"

    routes_html = ""
    routes = plan.get("routes") or []
    if routes:
        route_items = "".join(
            f"<li>Route {idx}: via {esc(str(r.get('via', 'N/A')))} &middot; "
            f"{esc(str(r.get('distance', 'N/A')))} &middot; {esc(str(r.get('duration', 'N/A')))}</li>"
            for idx, r in enumerate(routes, start=1)
        )
        routes_html = (
            f"<h4 style='margin:12px 0 6px;color:#cbd5e1;'>Evacuation Routes (to {esc(str(routes[0].get('destination', 'shelter')))})</h4>"
            f"<ul style='margin:0;padding-left:18px;'>{route_items}</ul>"
        )
    elif plan.get("route_error"):
        routes_html = f"<p style='color:#fbbf24;font-size:12px;'>Routes unavailable: {esc(str(plan['route_error']))}</p>"

    steps_html = ""
    steps = plan.get("precautionary_steps") or []
    if steps:
        step_items = "".join(f"<li>{esc(str(step))}</li>" for step in steps)
        steps_html = f"<h4 style='margin:12px 0 6px;color:#cbd5e1;'>Precautionary Steps</h4><ul style='margin:0;padding-left:18px;'>{step_items}</ul>"

    return f"""<!DOCTYPE html>
<html>
<body style="margin:0;padding:20px;background:#0f172a;color:#e2e8f0;font-family:Arial,Helvetica,sans-serif;">
  <div style="max-width:640px;margin:0 auto;background:#020617;border:1px solid #1e293b;border-radius:12px;padding:24px;">
    <h2 style="margin:0 0 8px;color:#f43f5e;">DISASTER MONITORING GRAPH</h2>
    <p style="margin:0 0 16px;color:#94a3b8;font-size:13px;">
      Location: <strong>{esc(str(loc_name))}, {esc(str(country))}</strong> ({esc(str(lat))}, {esc(str(lon))})<br/>
      Observed At (UTC): {esc(str(observed_at))}
    </p>

    <div style="background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:16px;margin-bottom:14px;">
      <h3 style="margin:0 0 8px;color:#34d399;font-size:13px;text-transform:uppercase;">Node 1: Weather Report</h3>
      <p style="margin:4px 0;font-size:20px;font-weight:bold;">{esc(str(current.get('temperature_c', 'N/A')))} &deg;C</p>
      <p style="margin:4px 0;color:#94a3b8;">{esc(str(current.get('condition', 'N/A')))} - {esc(str(current.get('description', 'N/A')))}</p>
      <p style="margin:8px 0 4px;font-size:13px;">
        Feels like: <strong>{esc(str(current.get('feels_like_c', 'N/A')))} &deg;C</strong> &middot;
        Wind: <strong>{esc(str(current.get('wind_speed_mps', 'N/A')))} m/s</strong> &middot;
        Humidity: <strong>{esc(str(current.get('humidity_percent', 'N/A')))}%</strong> &middot;
        Visibility: <strong>{esc(str(current.get('visibility_m', 'N/A')))} m</strong>
      </p>
      <h4 style="margin:10px 0 4px;color:#cbd5e1;font-size:13px;">Weather Alerts</h4>
      {alerts_html}
    </div>

    <div style="background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:16px;margin-bottom:14px;">
      <h3 style="margin:0 0 8px;color:#fbbf24;font-size:13px;text-transform:uppercase;">Node 2: Risk Evaluator</h3>
      <div style="display:inline-block;padding:6px 14px;border-radius:6px;background:{risk_color};color:#020617;font-weight:bold;font-size:14px;">
        {esc(risk_level)}
      </div>
      <p style="margin:10px 0 0;font-size:13px;color:#cbd5e1;">{esc(str(risk.get('explanation', 'No risk explanation available.')))}</p>
    </div>

    <div style="background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:16px;">
      <h3 style="margin:0 0 8px;color:#fb7185;font-size:13px;text-transform:uppercase;">Node 3 &amp; 4: Action &amp; Comms</h3>
      <p style="margin:4px 0;font-size:13px;"><strong>Directive:</strong> {esc(str(plan.get('reason', 'No directive available.')))}</p>
      {shelters_html}
      {routes_html}
      {steps_html}
    </div>
  </div>
</body>
</html>"""


def _post_json(url: str, headers: dict[str, str], payload: dict[str, Any], provider: str) -> None:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            **headers,
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Disaster-Agent/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 400:
                body = resp.read().decode("utf-8", errors="replace")
                raise RuntimeError(f"{provider} API {resp.status}: {body}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{provider} API {exc.code}: {body}") from exc


def _send_via_resend(receiver: str, subject: str, text_body: str, html_body: str) -> None:
    api_key = _get_env("RESEND_API_KEY")
    from_email = _get_env("RESEND_FROM_EMAIL") or "Disaster Agent <onboarding@resend.dev>"
    _post_json(
        RESEND_API_URL,
        {"Authorization": f"Bearer {api_key}"},
        {"from": from_email, "to": [receiver], "subject": subject, "text": text_body, "html": html_body},
        "Resend",
    )


def _send_via_brevo(receiver: str, subject: str, text_body: str, html_body: str) -> None:
    api_key = _get_env("BREVO_API_KEY")
    sender_email = _get_env("BREVO_FROM_EMAIL") or _get_env("EMAIL_ADDRESS")
    if not sender_email:
        raise RuntimeError("BREVO_FROM_EMAIL or EMAIL_ADDRESS must be set for Brevo.")
    _post_json(
        BREVO_API_URL,
        {"api-key": api_key},
        {
            "sender": {"name": "Disaster Monitoring Agent", "email": sender_email},
            "to": [{"email": receiver}],
            "subject": subject,
            "textContent": text_body,
            "htmlContent": html_body,
        },
        "Brevo",
    )


def _send_via_sendgrid(receiver: str, subject: str, text_body: str, html_body: str) -> None:
    api_key = _get_env("SENDGRID_API_KEY")
    sender_email = _get_env("SENDGRID_FROM_EMAIL") or _get_env("EMAIL_ADDRESS")
    if not sender_email:
        raise RuntimeError("SENDGRID_FROM_EMAIL or EMAIL_ADDRESS must be set for SendGrid.")
    _post_json(
        SENDGRID_API_URL,
        {"Authorization": f"Bearer {api_key}"},
        {
            "personalizations": [{"to": [{"email": receiver}]}],
            "from": {"email": sender_email, "name": "Disaster Monitoring Agent"},
            "subject": subject,
            "content": [
                {"type": "text/plain", "value": text_body},
                {"type": "text/html", "value": html_body},
            ],
        },
        "SendGrid",
    )


def _send_via_smtp(receiver: str, subject: str, text_body: str, html_body: str) -> None:
    sender_email = _get_env("EMAIL_ADDRESS")
    sender_password = _get_env("EMAIL_PASSWORD")
    smtp_host = _get_env("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(_get_env("SMTP_PORT", "587"))

    email = EmailMessage()
    email["From"] = sender_email
    email["To"] = receiver
    email["Subject"] = subject
    email.set_content(text_body)
    email.add_alternative(html_body, subtype="html")

    if smtp_port == 465:
        with smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=10) as smtp:
            smtp.login(sender_email, sender_password)
            smtp.send_message(email)
    else:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as smtp:
            smtp.starttls()
            smtp.login(sender_email, sender_password)
            smtp.send_message(email)


def send_notifications(state: dict[str, Any]) -> str:
    receiver = str(state.get("user_contact", "")).strip()
    if not is_valid_recipient(receiver):
        return (
            "Notification skipped: please enter a valid recipient email address "
            "(placeholder 'user@example.com' is not sent)."
        )

    subject = build_alert_subject(state)
    text_body = build_alert_message(state)
    html_body = build_alert_html(state)

    providers = []
    if _get_env("RESEND_API_KEY"):
        providers.append(("Resend", _send_via_resend))
    if _get_env("BREVO_API_KEY"):
        providers.append(("Brevo", _send_via_brevo))
    if _get_env("SENDGRID_API_KEY"):
        providers.append(("SendGrid", _send_via_sendgrid))
    if _get_env("EMAIL_ADDRESS") and _get_env("EMAIL_PASSWORD") and _get_env("EMAIL_ADDRESS").lower() != "emailll":
        providers.append(("SMTP", _send_via_smtp))

    if not providers:
        return (
            f"Notification not sent to {receiver}: no email provider configured. "
            "Set RESEND_API_KEY (recommended for Vercel), BREVO_API_KEY, SENDGRID_API_KEY, "
            "or EMAIL_ADDRESS + EMAIL_PASSWORD (for local SMTP)."
        )

    errors = []
    for provider_name, sender_fn in providers:
        try:
            sender_fn(receiver, subject, text_body, html_body)
            return f"Notification successfully sent to {receiver} via {provider_name}."
        except Exception as exc:
            errors.append(f"{provider_name}: {exc}")

    return f"Notification failed for {receiver}: {'; '.join(errors)}"
