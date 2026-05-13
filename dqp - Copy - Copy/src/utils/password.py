"""Password hashing utilities — single source of truth for the entire platform."""


import hashlib

import bcrypt

# bcrypt work factor — 12 is a good balance of security and speed (~200 ms).
_BCRYPT_ROUNDS: int = 12

# bcrypt hashes always start with "$2b$" (or "$2a$" / "$2y$").
_BCRYPT_PREFIX = ("$2b$", "$2a$", "$2y$")


def hash_password(plain: str) -> str:
    """Return a bcrypt hash of *plain*.  A fresh random salt is generated."""
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)).decode()


def verify_password(plain: str, stored_hash: str) -> bool:
    """
    Verify *plain* against *stored_hash*.

    Supports both bcrypt (current) and unsalted SHA-256 (legacy) hashes.
    Returns True on match, False on mismatch or any error.
    """
    if not plain or not stored_hash:
        return False
    try:
        if stored_hash.startswith(_BCRYPT_PREFIX):
            return bcrypt.checkpw(plain.encode(), stored_hash.encode())
        return hashlib.sha256(plain.encode()).hexdigest() == stored_hash
    except Exception:
        return False


def needs_rehash(stored_hash: str) -> bool:
    """Return True when *stored_hash* is a legacy SHA-256 hash."""
    return not stored_hash.startswith(_BCRYPT_PREFIX)
