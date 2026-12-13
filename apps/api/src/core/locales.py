"""Locales the API accepts as a stored preference.

`en-XA` is the pseudo-locale (BCP 47 private-use region, as Android and
Chromium use it). ponytail: a fixed tuple; the request-locale work derives it
from the shipped message catalogs so adding a language needs no code change.
"""

SUPPORTED_LOCALES: tuple[str, ...] = ("en", "en-XA")
