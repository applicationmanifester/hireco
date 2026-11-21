#!/usr/bin/env python3
"""
Generate VAPID keys for Web Push notifications.
Run: python generate_vapid.py
"""
import base64
import secrets
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization


def generate_vapid_keys():
    """Generate VAPID key pair for Web Push."""
    # Generate private key
    private_key = ec.generate_private_key(ec.SECP256R1())
    
    # Get public key
    public_key = private_key.public_key()
    
    # Serialize private key (PKCS8)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )
    
    # Serialize public key (uncompressed point)
    public_bytes = public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint
    )
    
    # VAPID uses base64url encoding without padding
    def b64url(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).decode().rstrip('=')
    
    # Private key for VAPID (just the raw 32 bytes)
    private_numbers = private_key.private_numbers()
    private_raw = private_numbers.private_value.to_bytes(32, 'big')
    
    # Public key for VAPID (65 bytes: 0x04 + 32 bytes X + 32 bytes Y)
    # The X962 format is already 0x04 + X + Y
    
    vapid_private = b64url(private_raw)
    vapid_public = b64url(public_bytes)
    
    return vapid_private, vapid_public


def main():
    print("Generating VAPID keys for Web Push notifications...\n")
    
    private_key, public_key = generate_vapid_keys()
    
    print("=" * 60)
    print("VAPID KEYS (save these securely!)")
    print("=" * 60)
    print(f"\nVAPID_PRIVATE_KEY={private_key}")
    print(f"\nVAPID_PUBLIC_KEY={public_key}")
    print("\n" + "=" * 60)
    print("Add to your .env file:")
    print("=" * 60)
    print(f"HIRECO_VAPID_PRIVATE_KEY={private_key}")
    print(f"HIRECO_VAPID_PUBLIC_KEY={public_key}")
    print("\n" + "=" * 60)
    print("For frontend (app.js / base.html), use the PUBLIC key:")
    print(f"applicationServerKey: urlBase64ToUint8Array('{public_key}')")
    print("=" * 60)
    
    # Also save to .env file
    env_path = ".env"
    try:
        with open(env_path, "a") as f:
            f.write(f"\n# VAPID Keys for Web Push\n")
            f.write(f"HIRECO_VAPID_PRIVATE_KEY={private_key}\n")
            f.write(f"HIRECO_VAPID_PUBLIC_KEY={public_key}\n")
        print(f"\n✅ Keys appended to {env_path}")
    except Exception as e:
        print(f"\n⚠️ Could not write to .env: {e}")


if __name__ == "__main__":
    try:
        from cryptography.hazmat.primitives.asymmetric import ec
    except ImportError:
        print("Installing cryptography...")
        import subprocess
        subprocess.check_call(["pip", "install", "cryptography"])
        from cryptography.hazmat.primitives.asymmetric import ec
    
    main()