"""
Generate a fresh VAPID keypair for Web Push notifications — no network call,
no extra dependency beyond `cryptography` (already required by python-jose).

Run:
    python scripts/generate_vapid_keys.py

Paste the output into backend/.env (VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY)
and into mobile-pwa/index.html (the VAPID_PUBLIC_KEY constant).
"""
import base64
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def main():
    priv_key = ec.generate_private_key(ec.SECP256R1())
    pub_key = priv_key.public_key()

    priv_bytes = priv_key.private_numbers().private_value.to_bytes(32, "big")
    pub_bytes = pub_key.public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )

    print("VAPID_PUBLIC_KEY=" + b64url(pub_bytes))
    print("VAPID_PRIVATE_KEY=" + b64url(priv_bytes))


if __name__ == "__main__":
    main()
