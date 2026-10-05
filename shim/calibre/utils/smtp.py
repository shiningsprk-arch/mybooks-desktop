# -*- coding: utf-8 -*-
"""calibre.utils.smtp：sendmail（smtplib clean-room 重写）。

mybooks 用法：sendmail(opts, data) 形态（opts 携带账号/收件人/主题）。
真 calibre sendmail(from_, to, msg, ...) 参数繁杂；mybooks 只经 share-email
通道调用——Phase 2 按调用点核对签名，这里给可运行的最小实现。
"""
import smtplib
from email.message import EmailMessage


def sendmail(opts, data, *args, **kwargs):
    """opts: dict(from_, to=[..], subject, body, host, port, username, password, tls)。"""
    msg = EmailMessage()
    msg["From"] = opts.get("from_", opts.get("from", ""))
    msg["To"] = ", ".join(opts.get("to", []))
    msg["Subject"] = opts.get("subject", "")
    msg.set_content(opts.get("body", ""))
    host = opts["host"]
    port = int(opts.get("port", 25))
    if opts.get("tls"):
        server = smtplib.SMTP(host, port, timeout=60)
        server.starttls()
    else:
        server = smtplib.SMTP(host, port, timeout=60)
    try:
        if opts.get("username"):
            server.login(opts["username"], opts.get("password", ""))
        server.send_message(msg)
    finally:
        server.quit()
    return []
