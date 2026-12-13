"""A private certificate authority for the shop's own Wi-Fi.

Phone browsers only allow the camera on secure (https) pages. The shop PC makes
its own certificate authority once, and each phone trusts it once. Nothing is
sent to the internet. If the PC's address changes, a new server certificate is
issued from the same authority, so phones don't need to do anything again.
"""
import datetime as dt
import ipaddress
import os
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_KEY = "shop-ca.key"
CA_CRT = "shop-ca.crt"
SRV_KEY = "server.key"
SRV_CRT = "server.crt"


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _write_key(path, key):
    with open(path, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _write_cert(path, cert):
    with open(path, "wb") as f:
        f.write(cert.public_bytes(serialization.Encoding.PEM))


def ensure_ca(folder):
    os.makedirs(folder, exist_ok=True)
    kp, cp = os.path.join(folder, CA_KEY), os.path.join(folder, CA_CRT)
    if os.path.exists(kp) and os.path.exists(cp):
        key = serialization.load_pem_private_key(open(kp, "rb").read(), None)
        return key, x509.load_pem_x509_certificate(open(cp, "rb").read())
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, f"Cloth Shop Local CA {os.urandom(3).hex()}"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Cloth Shop (this shop only)"),
    ])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - dt.timedelta(days=1))
        .not_valid_after(_now() + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                     content_commitment=False, key_encipherment=False, data_encipherment=False,
                                     key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write_key(kp, key)
    _write_cert(cp, cert)
    return key, cert


def _covers(cert, ips, names):
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False
    have_ips = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
    have_names = set(san.get_values_for_type(x509.DNSName))
    fresh = cert.not_valid_after_utc - _now() > dt.timedelta(days=30)
    return fresh and set(ips) <= have_ips and set(names) <= have_names


def ensure_server_cert(folder, ips):
    """Returns (certfile, keyfile) valid for every given IP plus localhost."""
    ca_key, ca_cert = ensure_ca(folder)
    ips = sorted(set(ips) | {"127.0.0.1"})
    host = socket.gethostname() or "localhost"
    names = sorted({"localhost", host, host + ".local"})
    kp, cp = os.path.join(folder, SRV_KEY), os.path.join(folder, SRV_CRT)
    if os.path.exists(kp) and os.path.exists(cp):
        cert = x509.load_pem_x509_certificate(open(cp, "rb").read())
        if _covers(cert, ips, names) and cert.issuer == ca_cert.subject:
            return cp, kp
    key = ec.generate_private_key(ec.SECP256R1())
    san = [x509.DNSName(n) for n in names] + [x509.IPAddress(ipaddress.ip_address(i)) for i in ips]
    cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ips[0])]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_now() - dt.timedelta(days=1))
        # Apple devices refuse server certificates valid for more than 825 days.
        .not_valid_after(_now() + dt.timedelta(days=800))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=False, key_cert_sign=False,
                                     crl_sign=False, content_commitment=False, data_encipherment=False,
                                     key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    _write_key(kp, key)
    _write_cert(cp, cert)
    return cp, kp
