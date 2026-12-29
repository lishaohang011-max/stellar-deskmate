"""Mutual local authentication before sending the native desktop environment."""
import hashlib
import hmac


def proof(secret,profile,challenge,role):
    message=f'{role}\0{profile}\0{challenge}'.encode('utf-8')
    return hmac.new(secret.encode('utf-8'),message,hashlib.sha256).hexdigest()
