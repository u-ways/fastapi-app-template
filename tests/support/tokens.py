"""Locally generated signing keys, a JWKS builder and a token minter for authentication tests."""

import json
import time
from dataclasses import dataclass
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from app import DISTRIBUTION

ISSUER = "https://issuer.test/default"
AUDIENCE = DISTRIBUTION
JWKS_URL = "https://issuer.test/default/jwks"
DISCOVERY_URL = "https://issuer.test/default/.well-known/openid-configuration"


@dataclass(frozen=True)
class SigningKey:
    """A private key with its key id and algorithm."""

    kid: str
    algorithm: str
    private: rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey

    def jwk(self) -> dict[str, Any]:
        """The public key as a JWK."""
        public = self.private.public_key()
        if isinstance(public, rsa.RSAPublicKey):
            data = json.loads(RSAAlgorithm.to_jwk(public))
        else:
            data = json.loads(ECAlgorithm.to_jwk(public))
        data.update({"kid": self.kid, "alg": self.algorithm, "use": "sig"})
        return dict(data)


RSA_KEY = SigningKey("rsa-1", "RS256", rsa.generate_private_key(public_exponent=65537, key_size=2048))
EC_KEY = SigningKey("ec-1", "ES256", ec.generate_private_key(ec.SECP256R1()))
ROTATED_KEY = SigningKey("rsa-2", "RS256", rsa.generate_private_key(public_exponent=65537, key_size=2048))


def jwks(*keys: SigningKey) -> dict[str, Any]:
    """A JWKS document holding the public keys."""
    return {"keys": [key.jwk() for key in keys]}


def mint(key: SigningKey = RSA_KEY, kid: str | None = None, **overrides: Any) -> str:
    """Mint a token signed by `key`, valid for five minutes unless claims are overridden."""
    now = int(time.time())
    claims: dict[str, Any] = {"iss": ISSUER, "aud": AUDIENCE, "sub": "client-a", "iat": now, "exp": now + 300}
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key.private, algorithm=key.algorithm, headers={"kid": kid or key.kid})
