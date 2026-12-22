"""Sensitivity classification for questionnaire variables used by simulation.

The questionnaire plan's optional ``sensitive`` flag is authoritative when
present. When omitted, a conservative lexical rule protects obvious personal
or contact identifiers. Legitimate constructs whose names contain ambiguous
words (for example ``mobile_usage_frequency``) declare ``sensitive: false``;
unambiguous identifiers cannot be overridden by that declaration.
"""

from __future__ import annotations

import re

# Conservative inference for omitted flags. It deliberately contains every
# token of the v2.0.0 rule plus additional explicit identifier vocabulary.
INFERRED_SENSITIVE_PATTERN = re.compile(
    r"(?:^|_)(?:name|phone|mobile|email|e_mail|address|id_card|identity|contact"
    r"|enterprise_name|telephone|tel|wechat|weixin|wx|wxid|openid|open_id|qq|passport"
    r"|bank_account|bank_card|credit_card|social_security|id_number)(?:$|_)",
    re.IGNORECASE,
)

# Unambiguous personal identifiers/contact channels. A plan may not mark these
# non-sensitive. Channels/IDs are suffix anchored so marketing constructs such
# as ``email_marketing_exposure`` and ``mobile_usage_frequency`` remain
# declarable as non-sensitive, while account/contact variants such as
# ``customer_email``, ``mobile_no``, ``id_card_no`` and ``wx_id`` are hard.
_HARD_CHANNEL_OR_ID_PATTERN = re.compile(
    r"(?:^|_)(?:"
    r"email|e_mail|phone|telephone|tel|mobile|cellphone|wechat|weixin|wx|wxid|openid|open_id"
    r"|qq|id_card|identity_card|identity_number|identity_no|national_id|id_number|passport"
    r"|bank_account|bank_card|credit_card|debit_card|social_security|ssn|address|addr"
    r")(?:_number|_num|_no|_id|_account|_address|_addr|_line\d*|_detail|_code|_openid|_name)?$",
    re.IGNORECASE,
)
_HARD_NAME_PATTERN = re.compile(
    r"^(?:name|username|user_name|account_name|login_name)$"
    r"|(?:^|_)(?:full|real|first|last|middle|maiden|customer|client|patient|student"
    r"|employee|owner|applicant|respondent|household|contact|person|emergency|backup|primary"
    r"|signup|signin|display|legal)_name$",
    re.IGNORECASE,
)
_HARD_CONTACT_FIELD_PATTERN = re.compile(
    r"(?:^|_)(?:"
    r"contact_info|contact_information|contact_details|contact_detail|contact_email"
    r"|contact_phone|contact_tel|contact_number|contact_numbers|contact_no|contact_nos|contact_num|contact_nums|contact_wechat"
    r"|contact_weixin|contact_qq|contact_way|contact_method|contact_address|contact_addr"
    r"|contact_person|emergency_contact|backup_contact|primary_contact|enterprise_contact"
    r"|customer_contact|client_contact|business_contact|personal_contact|owner_contact"
    r"|store_contact|company_contact"
    r")$",
    re.IGNORECASE,
)


def is_potentially_sensitive_name(variable: str) -> bool:
    """Return the conservative default for a variable without explicit flag."""

    return bool(INFERRED_SENSITIVE_PATTERN.search(variable))


def is_hard_identifier_name(variable: str) -> bool:
    """Return whether a name denotes an unambiguous identifier/contact channel."""

    return bool(
        variable.lower() == "contact"
        or _HARD_CHANNEL_OR_ID_PATTERN.search(variable)
        or _HARD_NAME_PATTERN.search(variable)
        or _HARD_CONTACT_FIELD_PATTERN.search(variable)
    )


def classify_sensitivity(variable: str, explicit: bool | None) -> dict[str, object]:
    """Return classification, exclusion decision and any explicit conflict.

    ``sensitive: true`` always excludes. ``sensitive: false`` permits ordinary
    or ambiguous names but conflicts with hard identifiers. Omitted flags use
    the conservative lexical default.
    """

    if explicit is True:
        return {
            "variable": variable,
            "excluded": True,
            "classification": "explicit_sensitive",
            "basis": "questionnaire item sensitive=true",
            "conflict": None,
        }
    if explicit is False:
        if is_hard_identifier_name(variable):
            return {
                "variable": variable,
                "excluded": True,
                "classification": "explicit_non_sensitive_conflict",
                "basis": "unambiguous personal identifier cannot be declared non-sensitive",
                "conflict": "sensitive=false conflicts with protected identifier name",
            }
        return {
            "variable": variable,
            "excluded": False,
            "classification": "explicit_non_sensitive",
            "basis": "questionnaire item sensitive=false",
            "conflict": None,
        }
    # Default exclusion is the union of the conservative vocabulary and every
    # hard-identifier rule. Omitting the flag must never be weaker than the
    # identifiers that cannot be declared non-sensitive.
    inferred = is_potentially_sensitive_name(variable) or is_hard_identifier_name(variable)
    return {
        "variable": variable,
        "excluded": inferred,
        "classification": "inferred_sensitive" if inferred else "inferred_non_sensitive",
        "basis": "conservative name rule; omit flag only when the default is acceptable",
        "conflict": None,
    }
