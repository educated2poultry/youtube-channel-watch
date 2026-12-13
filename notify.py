"""Optional SMTP notifications; credentials come only from server environment."""
import os
import smtplib
import ssl
from email.message import EmailMessage


def configured():
    return all(os.environ.get(k) for k in ('SMTP_HOST', 'ALERT_FROM', 'ALERT_TO'))


def send_alerts(alerts):
    message = EmailMessage()
    message['From'] = os.environ['ALERT_FROM']
    message['To'] = os.environ['ALERT_TO']
    message['Subject'] = f'YouTube watch: {len(alerts)} availability alerts need review'
    paragraphs = ['These are availability changes, not confirmed copyright strikes.']
    for alert in alerts:
        paragraphs.append(f"{alert['title']}\n{alert['url']}\n{alert['message']}\n{alert['reason']}")
        for match in alert.get('matches', []):
            paragraphs.append(f"Same-title candidate in {match['channel']}: {match['url']}")
    message.set_content('\n\n'.join(paragraphs))
    port = int(os.environ.get('SMTP_PORT', '587'))
    context = ssl.create_default_context()
    factory = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    kwargs = {'context': context} if port == 465 else {}
    with factory(os.environ['SMTP_HOST'], port, timeout=30, **kwargs) as smtp:
        if port != 465:
            smtp.starttls(context=context)
        if os.environ.get('SMTP_USER'):
            smtp.login(os.environ['SMTP_USER'], os.environ.get('SMTP_PASSWORD', ''))
        refused = smtp.send_message(message)
        if refused:
            raise RuntimeError('Some email recipients were rejected.')
